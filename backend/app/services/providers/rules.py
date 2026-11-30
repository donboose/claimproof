"""Rule-based "demo brain": intent detection, value extraction and document extraction without any LLM."""

from __future__ import annotations

import re

from ...schemas import CoordinatorPlan, DoctorParse, ExtractedValue, StatedValue
from .. import nlu

# Order matters: the first matching intent wins.
_INTENT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("download_file", re.compile(r"^(?!.*\b(?:generate|prepare|create|make|build|bana\w*|taiyar)\b)(?:.*?)(?:\bdownload\w*\b|\bdown ?load\b|डाउनलोड|\b(?:pdf|package|form)\b.*\b(?:save kar\w*|download)\b)", re.I)),
    ("tpa_query", re.compile(
        r"\btpa\b.*\b(?:ask|asking|asked|wants?|want|query|queried|raised|requested|requesting|needs?|ne)\b"
        r"|\b(?:insurer|insurance company)\b.*\b(?:asking|asked|wants|query|raised|requested)\b"
        r"|query (?:aayi|aaya|aa gayi|hai)|\btpa query\b|tpa ne|टीपीए", re.I)),
    ("fetch_records", re.compile(r"\b(?:load|attach|add|use)\b.*\bsample\b.*\b(?:documents?|docs?|files?|reports?)\b|sample documents? (?:load|lagao)", re.I)),
    ("mark_document_attached", re.compile(
        r"\b(?:mark|marked)\b.*\battached\b|\b(?:report|card|proof|notes?)\b\s+(?:is|has been|are)?\s*(?:now\s+)?(?:attached|uploaded|received|on file|available)\b"
        r"|attach (?:kar|ho) (?:diya|gaya|gayi)|(?:report|card)\s+(?:aa gayi|mil gayi|aa gaya)", re.I)),
    ("fetch_records", re.compile(
        r"\b(?:fetch|pull|get|load|read|bring|import|check|open)\b.*\b(?:records?|reports?|notes|documents?|docs|files|papers|his)\b"
        r"|\b(?:records?|reports?|documents?|papers)\b.*\b(?:nikal\w*|mangw?a\w*|la\s?do|le aao|padh\w*|dekh\w*|fetch|pull)\b|रिपोर्ट.*(?:निकाल|मंगा|पढ़)|रिकॉर्ड", re.I)),
    ("generate_package", re.compile(
        r"\b(?:generate|prepare|create|make|build|draft|produce|bana\w*|taiyar)\b.*\b(?:form|package|pdf|pre-?auth(?:ori[sz]ation)?\s*(?:form|draft|request)?|draft)\b"
        r"|\b(?:form|package|pdf)\b.*\b(?:bana\w*|taiyar|generate)\b|फॉर्म.*बना", re.I)),
    ("approve", re.compile(
        r"\b(?:i\s+)?approve[ds]?\b|\bmark (?:it |the case )?(?:as )?approved\b|\bapproval\b.*\b(?:done|give|mark)|manzoor|मंज़ूर|अप्रूव", re.I)),
    ("list_doctor_followups", re.compile(
        r"\bwhich doctors?\b|\bdoctor(?:s)? (?:do i need to |should i |to )?follow[- ]?up\b|\bfollow[- ]?up with\b|kaun se doctor|kis doctor|doctors? pending", re.I)),
    ("ask_doctor", re.compile(
        r"\b(?:ask|contact|call|message|ping|notify|send(?: it)? to|remind)\b.*\bdoctor\b|doctor se (?:pooch|puch|baat)|doctor ko (?:bhej|call|message|pooch)"
        r"|डॉक्टर से (?:पूछ|बात)|\bcontact (?:him|her|them) again\b", re.I)),
    ("list_pending_cases", re.compile(
        r"\b(?:which|what|list|show|kaun ?se|kitne)\b.*\bcases?\b.*\b(?:pending|incomplete|open|still|baaki|bache)\b|\bpending cases\b|\ball cases\b", re.I)),
    ("check_status", re.compile(
        r"\bready\b|\bstatus\b|\bpending\b|\bmissing\b|\bincomplete\b|what'?s left|what is left|kya bacha|kya baaki|baaki kya|incomplete kyun|kitna hua"
        r"|\bsummary\b|\bprogress\b|tayyar hai|taiyar hai|तैयार|क्या बचा|बाकी", re.I)),
    ("create_case", re.compile(
        r"\b(?:create|new|open|start|register|banao|bana do|shuru|kholo)\b.*\b(?:case|claim|pre-?auth)\b|\bcashless case\b|\bcase (?:banao|bana do|kholo|create)\b|केस बना", re.I)),
    ("answer_question", re.compile(
        r"^\s*(?:does|do|did|is|was|has|have|had|what|what's|whats|when|who|whom|whose|since when|how long|how much|kya|kab se|kaun|kitna)\b.*\b(?:patient|bed|he|she|him|her|mareez|unko|usko|uska|uski)\b"
        r"|\b(?:history|hypertension|diabet\w*|comorbid\w*|allerg\w*)\b.*\?|\?\s*$", re.I)),
    ("find_patient", re.compile(
        r"\b(?:the one|the patient|the lady|the man|the gentleman|the woman|the guy|that patient|patient|someone)\b.*\b(?:with|who|having|whose|from)\b"
        r"|\b(?:wala|wali|vala|vali|waala|waali)\b|\b(?:find|search|look up|which|where is|who is)\b.*\b(?:patient|lady|man)\b|\b(?:\w+'s) patient\b|मरीज़", re.I)),
    ("help", re.compile(r"^(?:hi|hello|hey|namaste|help|what can you do)\b|madad", re.I)),
]

_DOC_ALIASES: list[tuple[str, re.Pattern[str]]] = [
    ("cbc_report", re.compile(r"\bcbc\b|blood count|haemogram|hemogram", re.I)),
    ("usg_report", re.compile(r"\busg\b|ultrasound|sonography", re.I)),
    ("policy_card", re.compile(r"policy card|e-?card|insurance card|tpa card", re.I)),
    ("id_proof", re.compile(r"\bid proof\b|aadhaar|pan card|\bid\b|identity", re.I)),
    ("clinical_notes", re.compile(r"clinical notes?|doctor'?s notes?|case sheet", re.I)),
]

_CORRECTION = re.compile(r"\bactually\b|\bnot\b.*\bbut\b|\bcorrection\b|\bchange (?:it|that|the)\b|\bgalat\b|\bnahi\b|\bnahin\b|\bsorry\b|\binstead\b|\bupdate\b", re.I)


def classify_intent(text: str) -> str:
    yn = nlu.yes_no(text)
    if yn in ("yes", "no") and len(text.split()) <= 5:
        return yn
    for intent, pattern in _INTENT_RULES:
        if pattern.search(text):
            return intent
    return "unknown"


def match_document_id(text: str) -> str | None:
    for doc_id, pattern in _DOC_ALIASES:
        if pattern.search(text):
            return doc_id
    return None


class RuleBasedLLM:
    name = "rules"
    model = "rule-based"

    def parse_coordinator(self, text: str, context: dict | None = None) -> CoordinatorPlan:
        intent = classify_intent(text)
        values, icd = nlu.extract_coordinator_fields(text)
        bed = nlu.extract_bed(text)
        if intent in ("unknown", "help") and values:
            intent = "provide_info"
        if intent == "find_patient" and bed:
            intent = "check_status"
        plan = CoordinatorPlan(
            intent=intent,  # type: ignore[arg-type]
            bed_number=bed,
            fields=[StatedValue(key=v.key, value=v.value, snippet=v.snippet) for v in values] if intent in ("create_case", "provide_info") else [],
            is_correction=bool(_CORRECTION.search(text)),
            icd10_suggestion=icd,
        )
        if intent == "tpa_query":
            plan.tpa_query_text = _strip_tpa_preamble(text)
        if intent == "mark_document_attached":
            plan.document_id = match_document_id(text)
        if not bed and intent in ("find_patient", "create_case", "check_status", "ask_doctor", "fetch_records", "generate_package", "approve", "download_file"):
            plan.patient_query = text  # the patient search ignores words that match nobody, so a plain "is it ready?" finds no one
        return plan

    def parse_doctor(self, text: str, ask_keys: list[str], awaiting_confirmation: bool, context: dict | None = None) -> DoctorParse:
        values = extract_doctor_values(text, ask_keys)
        yn = nlu.yes_no(text)
        if yn == "skip" and not values:
            return DoctorParse(decision="skip")
        corrective = bool(_CORRECTION.search(text)) or yn == "no"
        if values:
            decision = "correction" if (awaiting_confirmation or corrective) else "answer"
            return DoctorParse(decision=decision, values=values)  # type: ignore[arg-type]
        if yn in ("yes", "no"):
            return DoctorParse(decision=yn)  # type: ignore[arg-type]
        return DoctorParse(decision="unclear")

    def extract_document(self, text: str, doc_type: str) -> list[ExtractedValue]:
        return extract_document_rules(text, doc_type)

    def answer_question(self, question: str, facts: str, language: str = "en") -> None:
        return None  # keyless questions are answered from the matching case fields (services/patient_qa.py)


def _report_name(title: str) -> str:
    """'ULTRASOUND ABDOMEN & PELVIS' -> 'USG abdomen'; 'CT ABDOMEN (CONTRAST)' -> 'CT abdomen (contrast)'."""
    t = re.sub(r"\s+", " ", title).strip()
    t = re.sub(r"^ULTRASOUND\s+", "USG ", t, flags=re.I)
    t = re.sub(r"\s*&\s*PELVIS$", "", t, flags=re.I) if re.search(r"ABDOMEN", t, re.I) else t
    words = t.split(" ")
    keep = {"USG", "CT", "MRI", "KUB", "ECG", "CBC", "X-RAY", "LFT"}
    out = [w if w.upper() in keep else w.lower() for w in words]
    s = " ".join(out).replace("X-RAY", "X-ray")
    return s[0].upper() + s[1:]


def _strip_tpa_preamble(text: str) -> str:
    t = re.sub(r"^\s*(?:the\s+)?(?:tpa|insurer|insurance company)\s+(?:is\s+)?(?:asking|asked|wants|has raised a query|raised a query|requested)\s+(?:for\s+)?", "", text, flags=re.I)
    t = t.strip().rstrip(".")
    return t[0].upper() + t[1:] if t else text


def extract_doctor_values(text: str, ask_keys: list[str]) -> list[StatedValue]:
    """Clinical values the doctor stated. Only explicit statements; each carries the doctor's own words."""
    out: list[StatedValue] = []
    dur = nlu.extract_duration(text)
    if dur:
        migration = nlu.extract_migration(text)
        value = dur.value + ("; pain migrated to right lower abdomen" if migration else "")
        snippet = dur.snippet if not migration else f"{dur.snippet} … {migration}"
        out.append(StatedValue(key="symptom_duration", value=value, snippet=snippet))
    just = nlu.extract_justification(text)
    if just:
        out.append(StatedValue(key="medical_justification", value=just.value, snippet=just.snippet))
    hist = nlu.extract_past_history(text)
    if hist and ("past_history" in ask_keys or re.search(r"history|pre-?existing|bimari|known case|k/?c/?o|diabet|hypertens", text, re.I)):
        out.append(StatedValue(key="past_history", value=hist.value, snippet=hist.snippet))
    wbc = nlu.extract_wbc(text)
    if wbc:
        out.append(StatedValue(key="lab_findings", value=wbc.value, snippet=wbc.snippet))
    icd = nlu.extract_icd(text) if "icd10_code" in ask_keys else None
    if icd:
        out.append(StatedValue(key="icd10_code", value=icd.value, snippet=icd.snippet))
    if "provisional_diagnosis" in ask_keys or re.search(r"diagnosis|impression", text, re.I):
        dx = nlu.extract_diagnosis(text)
        if dx:
            out.append(StatedValue(key="provisional_diagnosis", value=dx[0].value, snippet=dx[0].snippet))
    return out


# ---------------------------------------------------------------- document extraction (regex over known formats)

def _line(text: str, pattern: str) -> re.Match[str] | None:
    return re.search(pattern, text, re.I | re.M)


def extract_document_rules(text: str, doc_type: str) -> list[ExtractedValue]:
    out: list[ExtractedValue] = []

    def add(key: str, value: str, snippet: str) -> None:
        value, snippet = value.strip().rstrip("."), snippet.strip()
        if value and snippet and all(v.key != key for v in out):
            out.append(ExtractedValue(key=key, value=value, snippet=snippet))

    if m := _line(text, r"^\s*(?:pt|patient|member name)\s*:\s*([A-Z][a-zA-Z.]+(?: [A-Z][a-zA-Z.]+){0,3})"):
        add("patient_name", m.group(1), m.group(0))
    if m := _line(text, r"(?:^|\s)(\d{1,3})\s*/\s*([MF])\b"):
        add("age", m.group(1), m.group(0))
        add("gender", "Male" if m.group(2).upper() == "M" else "Female", m.group(0))
    if m := _line(text, r"\bbed\s*(?:no\.?)?\s*:\s*(\d{2,4})"):
        add("bed_number", m.group(1), m.group(0))

    if doc_type == "policy_card":
        if m := _line(text, r"policy (?:number|no\.?)\s*:\s*([A-Z0-9\-/]+)"):
            add("policy_number", m.group(1), m.group(0))
        from ...requirements import match_insurer

        fmt = match_insurer(text)
        if fmt:
            first = next((ln for ln in text.splitlines() if fmt.aliases[0] in ln.lower()), "")
            alias_idx = first.lower().find(fmt.aliases[0])
            if alias_idx >= 0:
                add("insurer_name", fmt.name, first[alias_idx: alias_idx + len(fmt.aliases[1] if len(fmt.aliases) > 1 else fmt.aliases[0])])
        return out

    if doc_type == "clinical_note":
        if m := _line(text, r"^\s*(?:treating|consultant|under)\s*:\s*(Dr\.?.+)$"):
            value = m.group(1).replace("Gen Surgery", "General Surgery")
            add("treating_doctor", value, m.group(0))
        if m := _line(text, r"^\s*(?:c/o|complaints?|chief complaints?)\s*:?\s*(.+)$"):
            value = m.group(1).replace("->", "→").replace("RIF", "right iliac fossa (RIF)")
            add("presenting_symptoms", value[0].upper() + value[1:], m.group(0))
        if m := _line(text, r"^\s*(?:o/e|on examination|examination)\s*:\s*(.+)$"):
            add("clinical_findings", m.group(1), m.group(0))
        if m := _line(text, r"^\s*(?:imp|impression|diagnosis|provisional diagnosis)\s*:\s*(.+)$"):
            raw = m.group(1).strip()
            value = re.sub(r"^\?\s*", "", raw)
            value = value + " (provisional)" if raw.startswith("?") else value
            add("provisional_diagnosis", value, m.group(0))
        if m := _line(text, r"^\s*(?:adv|advised|investigations?)\s*:\s*(.+)$"):
            value = re.sub(r"\s*\((?:sample )?sent\)", "", m.group(1))
            add("investigations_done", value, m.group(0))
        if m := _line(text, r"^\s*(?:plan|treatment plan|proposed)\s*:\s*(.+)$"):
            plan = m.group(1)
            add("proposed_treatment", plan.replace("Lap ", "Laparoscopic ").replace("GA", "general anaesthesia"), m.group(0))
            # The procedure is the first sentence of the plan, before "under <anaesthesia>": "Left modified radical mastectomy".
            head = re.split(r"\s+under\s+|\.\s", plan, maxsplit=1)[0].strip().rstrip(".")
            if head and len(head.split()) <= 9:
                name = re.sub(r"^lap\.?\s", "Laparoscopic ", head, flags=re.I)
                add("procedure_name", name[0].upper() + name[1:], head)
        if m := _line(text, r"\b(?:history|h/o|k/c/o|past history)\s*:\s*(.+)$"):
            add("past_history", m.group(1), m.group(0))
        return out

    if doc_type == "investigation_report":
        is_cbc = re.search(r"\bcbc\b|complete blood count|haemogram|hemogram", text, re.I)
        title = _line(text, r"^\s*([A-Z0-9][A-Z0-9 &()\-,/]*?)\s+REPORT\b.*$")
        name = _report_name(title.group(1)) if title and not is_cbc else None
        findings = _line(text, r"^\s*findings\s*:\s*(.+)$")
        impression = _line(text, r"^\s*impression\s*:\s*(.+)$")
        if name and findings:
            value = f"{name}: " + findings.group(1).rstrip(".")
            if impression:
                value += f". Impression: {impression.group(1).rstrip('.')}"
            add("investigation_findings", value, findings.group(0))
        elif name and impression:
            add("investigation_findings", f"{name} impression: " + impression.group(1), impression.group(0))
        if name and title:
            add("investigations_done", name, title.group(0))
        if is_cbc:
            parts, snippets = [], []
            for pattern, label in [(r"total wbc count\s*:\s*([\d,]+\s*/cumm(?:\s*\(H\))?)", "Total WBC"), (r"neutrophils\s*:\s*([\d.]+\s*%(?:\s*\(H\))?)", "Neutrophils"), (r"ha?emoglobin\s*:\s*([\d.]+\s*g/dl)", "Hb")]:
                if m := _line(text, pattern):
                    parts.append(f"{label} {m.group(1)}")
                    snippets.append(m.group(0))
            if parts:
                add("lab_findings", "CBC: " + ", ".join(parts), snippets[0])
    return out
