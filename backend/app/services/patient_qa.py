"""Answer the coordinator's questions about a patient ("does the patient in 112 have hypertension?") from that patient's own record only.

The model may phrase the answer, but its evidence must be found word for word in the facts; the source and verification status are added here, not by the model.
Without a model (or when its evidence doesn't check out) the answer is read straight from the matching case fields and hospital records.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Admission, Case
from ..requirements import spoken_label
from . import hospital_records, nlu
from .providers.llm import get_llm
from .providers.rules import extract_document_rules

_STATUS = {
    "doctor_confirmed": "confirmed by the doctor",
    "extracted_unverified": "from the documents, not yet confirmed by the doctor",
    "stated_unverified": "as you stated it, not yet confirmed by the doctor",
    "disputed": "disputed",
}
_STATUS_HI = {"doctor_confirmed": "डॉक्टर द्वारा कन्फ़र्म", "extracted_unverified": "डॉक्यूमेंट से, अभी डॉक्टर ने कन्फ़र्म नहीं किया", "stated_unverified": "आपके बताए अनुसार, अभी अनवेरिफ़ाइड", "disputed": "विवादित"}

# Question words -> the case fields they are about (keyless mode, and a cross-check on the model's keys).
_TOPICS: list[tuple[re.Pattern[str], list[str]]] = [
    (re.compile(r"hypertension|\bbp\b|blood pressure|diabet|sugar|thyroid|asthma|allerg|comorbid|disease|illness|history|pre-?existing|bimari|बीमारी|शुगर", re.I), ["past_history"]),
    (re.compile(r"since when|how long|duration|kab se|कब से", re.I), ["symptom_duration"]),
    (re.compile(r"diagnos|what does .* have|what is wrong|kya hua|condition", re.I), ["provisional_diagnosis"]),
    (re.compile(r"symptom|complain|takleef|तकलीफ़", re.I), ["presenting_symptoms"]),
    (re.compile(r"finding|examination|o/e", re.I), ["clinical_findings"]),
    (re.compile(r"report|usg|ultrasound|scan|\bct\b|mri|x-?ray|biopsy|angiograph", re.I), ["investigation_findings"]),
    (re.compile(r"\bcbc\b|blood (?:test|count)|haemoglobin|hemoglobin|wbc", re.I), ["lab_findings"]),
    (re.compile(r"surgery|operation|procedure|treatment|plan", re.I), ["procedure_name", "proposed_treatment"]),
    (re.compile(r"why .*surgery|justif", re.I), ["medical_justification"]),
    (re.compile(r"doctor|consultant|surgeon|treating", re.I), ["treating_doctor"]),
    (re.compile(r"policy", re.I), ["policy_number"]),
    (re.compile(r"insurer|insurance|\btpa\b", re.I), ["insurer_name"]),
    (re.compile(r"cost|estimate|amount|kitna|kharcha|खर्च", re.I), ["estimated_cost_total"]),
    (re.compile(r"\bstay\b|how many days|kitne din", re.I), ["expected_length_of_stay_days"]),
    (re.compile(r"\bage\b|how old|umar|उम्र", re.I), ["age"]),
    (re.compile(r"room", re.I), ["room_category"]),
]


_YES_NO_START = re.compile(r"^\s*(?:no|yes|nahi|nahin|haan|ha|नहीं|हाँ|हां)\b[\s,.।]", re.I)


@dataclass
class Answer:
    en: str
    hi: str
    unanswered_keys: list[str] = field(default_factory=list)  # asked about but not recorded: the doctor could be asked


def _facts(case: Case | None, bed: str, adm: Admission | None) -> tuple[str, dict[str, str], dict[str, str]]:
    """Facts text for the model, plus where each line came from (for naming the source of a quoted snippet)."""
    blocks: list[str] = []
    field_lines: dict[str, str] = {}
    docs: dict[str, str] = {}
    if adm:
        blocks.append(f"Admission register: bed {bed}, {adm.patient_name}, {adm.age} {adm.gender}, IP {adm.ip_number}")
    if case is not None:
        for f in case.fields:
            if f.value:
                line = f"{f.key} ({spoken_label(f.key)}): {f.value} [{_STATUS.get(f.verification_status, f.verification_status)}]"
                field_lines[f.key] = line
                blocks.append(line)
            elif f.mandatory:
                blocks.append(f"{f.key} ({spoken_label(f.key)}): NOT RECORDED")
        for d in case.documents:
            docs[d.filename] = d.extracted_text
    for _key, (name, text) in (hospital_records.on_file(bed) or {}).items():
        docs.setdefault(name, text)
    for name, text in docs.items():
        blocks.append(f"--- Document: {name} ---\n{text.strip()}")
    return "\n".join(blocks), field_lines, docs


def _topic_keys(question: str) -> list[str]:
    keys: list[str] = []
    for pattern, ks in _TOPICS:
        if pattern.search(question):
            keys += [k for k in ks if k not in keys]
    return keys


def _source_of(snippet: str, case: Case | None, docs: dict[str, str]) -> tuple[str, str]:
    """Where the quoted evidence really is: a case field (with its verification status) or a named document."""
    if case is not None:
        for f in case.fields:
            if f.value and nlu.ground(snippet, f.value):
                return f"{spoken_label(f.key)}, {_STATUS.get(f.verification_status, '')}", _STATUS_HI.get(f.verification_status, "")
    for name, text in docs.items():
        if nlu.ground(snippet, text):
            return f"the document {name}, not yet confirmed by the doctor", f"डॉक्यूमेंट {name} से, अभी डॉक्टर ने कन्फ़र्म नहीं किया"
    return "", ""


def _from_fields(case: Case | None, bed: str, keys: list[str]) -> Answer:
    """Deterministic answer: read the asked fields from the case, else from the hospital records."""
    found_en, found_hi, missing = [], [], []
    record_values: dict[str, tuple[str, str]] = {}
    for _k, (name, text) in (hospital_records.on_file(bed) or {}).items():
        from .documents import classify

        for ev in extract_document_rules(text, classify(name, text)):
            record_values.setdefault(ev.key, (ev.value, name))
    for key in keys:
        f = case.field(key) if case is not None else None
        label = spoken_label(key)
        if f is not None and f.value:
            found_en.append(f"{label.capitalize()}: {f.value} ({_STATUS.get(f.verification_status, f.verification_status)}).")
            found_hi.append(f"{label}: {f.value} ({_STATUS_HI.get(f.verification_status, '')})।")
        elif key in record_values:
            value, name = record_values[key]
            found_en.append(f"{label.capitalize()}: {value} (from {name}, not yet confirmed by the doctor).")
            found_hi.append(f"{label}: {value} ({name} से, अभी कन्फ़र्म नहीं)।")
        else:
            missing.append(key)
    en, hi = " ".join(found_en), " ".join(found_hi)
    if missing:
        names = ", ".join(spoken_label(k) for k in missing)
        en += f" {names.capitalize()} is not recorded for bed {bed}, in the case or in the hospital records."
        hi += f" बेड {bed} के लिए {names} कहीं दर्ज नहीं है।"
    return Answer(en.strip(), hi.strip(), missing)


def answer(db: Session, question: str, bed: str, case: Case | None, language: str = "en") -> Answer:
    adm = db.scalars(select(Admission).where(Admission.bed_number == bed).order_by(Admission.id.desc())).first()
    facts, _lines, docs = _facts(case, bed, adm)
    keys = _topic_keys(question)
    res = get_llm().answer_question(question, facts, language)
    if res is not None:
        asked = keys or res.keys
        if res.found and res.snippet and nlu.ground(res.snippet, facts):
            src_en, src_hi = _source_of(res.snippet, case, docs)
            text = res.answer.strip()
            return Answer(f"{text} (Source: {src_en}.)" if src_en else text, f"{text} (स्रोत: {src_hi})" if src_hi else text)
        if not res.found:
            missing = [k for k in asked if not (case is not None and case.field(k) and case.field(k).value)]  # type: ignore[union-attr]
            if asked:
                direct = _from_fields(case, bed, asked)
                if len(direct.unanswered_keys) < len(asked):
                    return direct  # the record does hold the asked field: read it out rather than trust "not recorded"
                if language != "hi":
                    return direct
            text = res.answer.strip()
            if not text or _YES_NO_START.match(text):
                # Silence in the record is not a "no": say only that it isn't recorded.
                what = ", ".join(spoken_label(k) for k in missing) if missing else "That"
                text = f"{what[0].upper() + what[1:]} is not recorded for bed {bed}." if language != "hi" else f"बेड {bed} के लिए यह जानकारी दर्ज नहीं है।"
            return Answer(text, text, missing)
        # The model claimed an answer it could not quote from the record: don't repeat it; read the fields instead.
    if not keys:
        return Answer(
            f"I couldn't tell what you'd like to know about bed {bed}. Ask about history, diagnosis, findings, reports, the doctor, the policy or the estimate.",
            f"बेड {bed} के बारे में क्या जानना है? हिस्ट्री, डायग्नोसिस, रिपोर्ट, डॉक्टर, पॉलिसी या खर्च के बारे में पूछिए।",
        )
    return _from_fields(case, bed, keys)
