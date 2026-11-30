"""Doctor questions: plan only what is genuinely missing, read answers back, save only after a spoken 'yes'."""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Case, ConversationTurn, DoctorQuestion, PendingAction, utcnow
from ..requirements import get_format, spoken_label
from ..schemas import DoctorReply
from . import case_state, nlu
from .providers.llm import get_llm
from .providers.rules import extract_doctor_values, extract_document_rules

OPEN_STATUSES = ("pending", "answered_awaiting_confirmation")

ASK_PHRASES = {
    "symptom_duration": ("since when the patient has had these symptoms", "मरीज़ को ये तकलीफ़ कब से है"),
    "medical_justification": ("which clinical findings justify surgery", "सर्जरी किन क्लिनिकल फ़ाइंडिंग्स की वजह से ज़रूरी है"),
    "past_history": ("whether the patient has any pre-existing disease, such as diabetes or hypertension", "क्या मरीज़ को पहले से कोई बीमारी है, जैसे डायबिटीज़ या बीपी"),
    "lab_findings": ("the total WBC count from the CBC", "CBC में टोटल WBC काउंट कितना है"),
    "icd10_code": ("the ICD-10 code", "ICD-10 कोड"),
    "provisional_diagnosis": ("the provisional diagnosis", "प्रोविज़नल डायग्नोसिस"),
}


def doctor_name(case: Case) -> str:
    f = case.field("treating_doctor")
    if f and f.value:
        return f.value.split(",")[0].strip()
    return "Doctor"


def _short_doctor(case: Case) -> str:
    name = doctor_name(case)
    parts = name.replace("Dr.", "").split()
    return f"Dr. {parts[-1]}" if name.startswith("Dr") and parts else name


def _context_line(case: Case) -> str:
    dx = case.field("provisional_diagnosis")
    bits = [f"bed {case.bed_number}" if case.bed_number else f"case {case.id}"]
    if case.patient_name:
        bits.append(case.patient_name)
    if dx and dx.value:
        bits.append(re.sub(r"^\?\s*", "", re.sub(r"\s*\(provisional\)", "", dx.value)).lower())
    return ", ".join(bits)


def open_question(db: Session, case_id: int) -> DoctorQuestion | None:
    return db.scalars(
        select(DoctorQuestion).where(DoctorQuestion.case_id == case_id, DoctorQuestion.status.in_(OPEN_STATUSES)).order_by(DoctorQuestion.id.desc())
    ).first()


def find_existing_value(db: Session, case: Case, key: str) -> tuple[str, str, dict] | None:
    """Look for a value already present in uploaded documents or earlier coordinator turns.

    Returns (value, source_type, source_ref) so the question can become a confirmation instead.
    """
    for doc in case.documents:
        for ev in extract_document_rules(doc.extracted_text, doc.doc_type):
            if ev.key == key and nlu.ground(ev.snippet, doc.extracted_text):
                return ev.value, "document", {"document_id": doc.id, "document_name": doc.filename, "snippet": ev.snippet}
    turns = db.scalars(
        select(ConversationTurn).where(ConversationTurn.case_id == case.id, ConversationTurn.channel == "coordinator").order_by(ConversationTurn.id)
    ).all()
    for turn in turns:
        if key == "symptom_duration" and not nlu.SYMPTOM_CONTEXT.search(turn.transcript):
            continue
        for sv in extract_doctor_values(turn.transcript, [key]):
            if sv.key == key and (key != "symptom_duration" or nlu.SYMPTOM_CONTEXT.search(sv.snippet)):
                return sv.value, "coordinator_voice", {"turn_id": turn.id, "snippet": sv.snippet}
    return None


def plan_keys(db: Session, case: Case, field_keys: list[str] | None = None) -> tuple[list[str], list[str]]:
    """(ask_keys, confirm_keys). Values found in documents/conversation are filled first and moved to confirm."""
    clinical_in_scope = [f for f in case.fields if f.requires_doctor_confirmation and (f.in_format or (field_keys and f.key in field_keys))]
    if field_keys:
        candidates = [f for f in clinical_in_scope if f.key in field_keys]
    else:
        candidates = [f for f in clinical_in_scope if f.mandatory or f.value]
    ask, confirm = [], []
    for f in candidates:
        if f.verification_status == "doctor_confirmed":
            continue
        if f.value:
            confirm.append(f.key)
            continue
        found = find_existing_value(db, case, f.key)
        if found:
            value, src, ref = found
            case_state.set_field(db, case, f.key, value, source_type=src, source_ref=ref, actor="agent")
            confirm.append(f.key)
        elif f.mandatory or (field_keys and f.key in field_keys):
            ask.append(f.key)
    return ask, confirm


def build_question_text(case: Case, ask: list[str], confirm: list[str], lang: str = "en") -> str:
    doc = _short_doctor(case)
    ctx = _context_line(case)
    if lang == "hi":
        parts = [f"{doc}, ClaimProof से — {ctx}।"]
        if ask:
            parts.append("कैशलेस प्री-ऑथ के लिए बताइए: " + "; ".join(ASK_PHRASES.get(k, (k, k))[1] for k in ask) + "।")
        if confirm:
            parts.append(f"फिर मैं नोट्स के {len(confirm)} क्लिनिकल फ़ील्ड कन्फ़र्मेशन के लिए पढ़ूँगी।")
        return " ".join(parts)
    parts = [f"{doc}, this is ClaimProof for {ctx}."]
    icd_note = ""
    if "icd10_code" in ask:
        icd = case.field("icd10_code")
        if icd and icd.suggestion:
            icd_note = f" I have a suggested ICD-10 code {icd.suggestion}; it needs your confirmation."
    if ask:
        phrases = [ASK_PHRASES.get(k, (f"the {spoken_label(k)}", ""))[0] for k in ask]
        parts.append("For the cashless pre-authorisation, please tell me " + _join(phrases) + "." + icd_note)
    if confirm and not ask and len(confirm) <= 2:
        for k in confirm:
            f = case.field(k)
            assert f is not None
            src = _source_phrase(f.source_type, f.source_ref)
            parts.append(f"{src} {spoken_label(k)} as '{f.value}'. Can you confirm?")
    elif confirm:
        parts.append(f"{'After that, ' if ask else ''}I'll read back {len(confirm)} clinical fields from the notes for your confirmation.")
    return " ".join(parts)


def _source_phrase(source_type: str | None, ref: dict | None) -> str:
    if source_type == "document":
        name = (ref or {}).get("document_name", "the document")
        kind = "clinical note" if "note" in name.lower() else "report" if "report" in name.lower() or "usg" in name.lower() else "document"
        return f"The {kind} records"
    if source_type == "coordinator_voice":
        return "The coordinator noted"
    return "I have"


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def queue_question(db: Session, case: Case, field_keys: list[str] | None = None, *, tpa_query_id: int | None = None, actor: str = "agent") -> DoctorQuestion | None:
    """Create (or refresh) the doctor question for a case. Returns None when nothing needs the doctor."""
    fmt = get_format(case.insurer_id)
    icd = case.field("icd10_code")
    if fmt and fmt.field_spec("icd10_code") and icd and not icd.value:
        dx = case.field("provisional_diagnosis")
        suggestion = nlu.icd_suggestion(dx.value if dx else None)
        if suggestion:
            case_state.set_suggestion(db, case, "icd10_code", suggestion, reason="dictionary suggestion from diagnosis (not a value)")
    ask, confirm = plan_keys(db, case, field_keys)
    if not ask and not confirm:
        return None
    existing = open_question(db, case.id)
    if existing:
        existing.status = "superseded"
        existing.resolved_at = utcnow()
    for skipped in db.scalars(select(DoctorQuestion).where(DoctorQuestion.case_id == case.id, DoctorQuestion.status == "skipped")).all():
        skipped.status = "superseded"
        skipped.resolved_at = utcnow()
    q = DoctorQuestion(
        case_id=case.id,
        field_keys=ask,
        confirm_keys=confirm,
        purpose="tpa_query" if tpa_query_id else "collect",
        question_text=build_question_text(case, ask, confirm),
        status="pending",
        tpa_query_id=tpa_query_id,
    )
    db.add(q)
    db.flush()
    case_state.audit(db, case.id, actor, "doctor_question_queued", field_key=",".join(ask + confirm), new=q.question_text, source=f"question {q.id}")
    case_state.emit(db, "doctor_question", case_id=case.id, question_id=q.id)
    return q


# ---------------------------------------------------------------- answering

def _readback(case: Case, q: DoctorQuestion, lang: str) -> str:
    proposed = q.proposed_values or {}
    if q.purpose == "correction":
        k, v = next(iter(proposed.items()))
        f = case.field(k)
        label = spoken_label(k)
        old = f.value if f else ""
        if lang == "hi":
            return f"मैं {label} को ‘{old}’ से बदलकर ‘{v}’ कर रही हूँ। क्या यह सही है?"
        return f"I'll update {label} from '{old}' to '{v}'. Is that correct?"
    said = [f"{spoken_label(k)} as '{v}'" for k, v in proposed.items()]
    extra = [k for k in q.confirm_keys if k not in proposed]
    if lang == "hi":
        parts = []
        if said:
            parts.append("मैं " + " और ".join(said).replace(" as ", " ") + " रिकॉर्ड कर रही हूँ।")
        if extra:
            parts.append(f"स्क्रीन पर दिख रहे नोट्स के {len(extra)} क्लिनिकल फ़ील्ड भी आपके कन्फ़र्मेशन से सेव होंगे।")
        parts.append("क्या यह सही है?")
        return " ".join(parts)
    parts = []
    if said:
        parts.append("I'll record " + _join(said) + ".")
    if extra:
        parts.append(f"I'll also mark the {len(extra)} clinical field{'s' if len(extra) != 1 else ''} from the notes, shown on your screen, as confirmed by you.")
    parts.append("Is that correct?")
    return " ".join(parts)


def _missing_text(case: Case, keys: list[str], lang: str) -> str:
    phrases = [ASK_PHRASES.get(k, (k, k))[1 if lang == "hi" else 0] for k in keys]
    if lang == "hi":
        return "माफ़ कीजिए, मुझे " + "; ".join(phrases) + " समझ नहीं आया। फिर से बताइए?"
    return "Sorry, I didn't catch " + _join(phrases) + ". Could you say that again?"


def _record_turn(db: Session, case: Case, transcript: str, lang: str) -> ConversationTurn:
    turn = ConversationTurn(case_id=case.id, channel="doctor", speaker=doctor_name(case), language_detected=lang, transcript=transcript)
    db.add(turn)
    db.flush()
    return turn


def _merge_duration(old: str | None, new: str) -> str:
    """Keep the migration note when the doctor only corrects the duration part."""
    if old and ";" in old and ";" not in new:
        return f"{new};{old.split(';', 1)[1]}"
    return new


def record_answer(db: Session, q: DoctorQuestion, transcript: str, *, language: str = "auto") -> DoctorReply:
    case = case_state.get_case(db, q.case_id)
    lang = nlu.detect_language(transcript) if language == "auto" else language
    turn = _record_turn(db, case, transcript, lang)
    awaiting = q.status == "answered_awaiting_confirmation"
    parse = get_llm().parse_doctor(transcript, q.field_keys or [], awaiting, {"case_id": case.id})
    # Ground every value against the doctor's actual words; drop anything not stated.
    values = [v for v in parse.values if case.field(v.key) is not None and nlu.ground(v.snippet.split(" … ")[0], transcript)]

    if q.status in ("confirmed", "superseded"):
        if values:
            return _start_correction(db, case, q, values, transcript, turn, lang)
        reply = "Thank you, that's already saved." if lang == "en" else "धन्यवाद, यह पहले ही सेव हो चुका है।"
        return _reply(db, turn, reply, lang, q, done=True)

    if parse.decision == "skip":
        return _skip(db, case, q, transcript, turn, lang)

    if awaiting and parse.decision == "yes":
        return _confirm(db, case, q, turn, lang)

    if awaiting and parse.decision == "no" and not values:
        q.status = "pending"
        reply = "Okay. Please tell me the correct details." if lang == "en" else "ठीक है, कृपया सही जानकारी बताइए।"
        return _reply(db, turn, reply, lang, q)

    if values:
        proposed = dict(q.proposed_values or {})
        snippets = dict(q.proposed_snippets or {})
        for v in values:
            value = _merge_duration(proposed.get(v.key), v.value) if (v.key == "symptom_duration" and awaiting) else v.value
            proposed[v.key] = value
            snippets[v.key] = {"turn_id": turn.id, "snippet": v.snippet}
        q.proposed_values = proposed
        q.proposed_snippets = snippets
        q.answer_transcript = transcript if not q.answer_transcript else f"{q.answer_transcript}\n{transcript}"
        q.answer_turn_id = turn.id
        q.status = "answered_awaiting_confirmation"
        case_state.audit(db, case.id, "doctor", "doctor_answer_parsed", field_key=",".join(q.proposed_values), new=str(q.proposed_values), source=f"turn {turn.id}: “{transcript}”")
        missing = [k for k in q.field_keys if k not in q.proposed_values]
        reply = _readback(case, q, lang)
        if missing:
            note = _missing_text(case, missing, lang).replace("Could you say that again?", "You can add it now, or say yes to save these.")
            reply = f"{note} {reply}" if lang == "en" else f"{reply} ({note})"
        q.readback_text = reply
        case_state.emit(db, "doctor_question", case_id=case.id, question_id=q.id)
        return _reply(db, turn, reply, lang, q)

    if not awaiting and not q.field_keys and parse.decision == "yes":
        return _confirm(db, case, q, turn, lang)

    if awaiting:
        reply = ("Please say 'yes' to save, or tell me what to change. " + (q.readback_text or "")) if lang == "en" else "सेव करने के लिए ‘हाँ’ कहिए, या बताइए क्या बदलना है।"
    else:
        reply = _missing_text(case, q.field_keys or [], lang) if q.field_keys else ("Please say yes to confirm, or skip." if lang == "en" else "कन्फ़र्म करने के लिए ‘हाँ’ कहिए।")
    return _reply(db, turn, reply, lang, q)


def _start_correction(db: Session, case: Case, original: DoctorQuestion, values, transcript: str, turn: ConversationTurn, lang: str) -> DoctorReply:
    v = values[0]
    f = case.field(v.key)
    value = _merge_duration(f.value if f else None, v.value) if v.key == "symptom_duration" else v.value
    q = DoctorQuestion(
        case_id=case.id,
        field_keys=[v.key],
        confirm_keys=[],
        purpose="correction",
        question_text=f"Correction to {spoken_label(v.key)}",
        status="answered_awaiting_confirmation",
        answer_transcript=transcript,
        answer_turn_id=turn.id,
        proposed_values={v.key: value},
        proposed_snippets={v.key: {"turn_id": turn.id, "snippet": v.snippet}},
    )
    db.add(q)
    db.flush()
    q.readback_text = _readback(case, q, lang)
    case_state.audit(db, case.id, "doctor", "doctor_correction_proposed", field_key=v.key, old=f.value if f else None, new=value, source=f"turn {turn.id}: “{transcript}”")
    case_state.emit(db, "doctor_question", case_id=case.id, question_id=q.id)
    return _reply(db, turn, q.readback_text, lang, q)


def _confirm(db: Session, case: Case, q: DoctorQuestion, turn: ConversationTurn, lang: str) -> DoctorReply:
    who = doctor_name(case)
    via = f"doctor console voice confirmation, turn {turn.id}"
    changed: list[str] = []
    for key, value in (q.proposed_values or {}).items():
        ref = (q.proposed_snippets or {}).get(key) or {"turn_id": q.answer_turn_id or turn.id, "snippet": q.answer_transcript or ""}
        ref = {**ref, "confirmed_turn_id": turn.id}
        case_state.set_field(db, case, key, value, source_type="doctor_voice", source_ref=ref, actor="doctor", allow_overwrite_confirmed=True)
        f = case.field(key)
        if f is not None and f.requires_doctor_confirmation:  # a non-clinical value the doctor mentioned (e.g. stay) is recorded in their words, nothing to confirm
            case_state.confirm_field(db, case, key, actor="doctor", confirmed_by=who, via=via)
        changed.append(key)
    for key in q.confirm_keys or []:
        f = case.field(key)
        if f and f.value and f.requires_doctor_confirmation and f.verification_status != "doctor_confirmed":
            case_state.confirm_field(db, case, key, actor="doctor", confirmed_by=who, via=via)
            changed.append(key)
    q.status = "confirmed"
    q.resolved_at = utcnow()
    case_state.audit(db, case.id, "doctor", "doctor_question_confirmed", field_key=",".join(changed), source=via)

    remaining = [k for k in q.field_keys if k not in (q.proposed_values or {}) and q.purpose != "correction"]
    follow = queue_question(db, case, remaining, tpa_query_id=q.tpa_query_id) if remaining else None

    from . import tpa_queries  # local import: tpa_queries depends on this module

    tpa_queries.reevaluate_open_queries(db, case)
    case_state.refresh_status(db, case)
    bed = f"bed {case.bed_number}" if case.bed_number else f"case {case.id}"
    n = len(changed)
    notify(db, case, f"{_short_doctor(case)} confirmed {n} clinical field{'s' if n != 1 else ''} for {bed}.", kind="success")
    if follow:
        reply = ("Saved, thank you. One more thing: " + follow.question_text) if lang == "en" else "सेव हो गया, धन्यवाद। एक और बात: " + build_question_text(case, follow.field_keys, follow.confirm_keys, "hi")
        return _reply(db, turn, reply, lang, follow)
    reply = "Saved and confirmed. Thank you, Doctor." if lang == "en" else "सेव और कन्फ़र्म हो गया। धन्यवाद डॉक्टर।"
    return _reply(db, turn, reply, lang, q, done=True)


def _skip(db: Session, case: Case, q: DoctorQuestion, transcript: str, turn: ConversationTurn, lang: str) -> DoctorReply:
    q.status = "skipped"
    q.answer_transcript = transcript
    case_state.audit(db, case.id, "doctor", "doctor_question_skipped", field_key=",".join(q.field_keys + q.confirm_keys), source=f"turn {turn.id}")
    n = len(q.field_keys) + len(q.confirm_keys)
    bed = f"Bed {case.bed_number}" if case.bed_number else f"Case {case.id}"
    message = f"{bed} is waiting for {'one clinical confirmation' if n == 1 else f'{n} clinical confirmations'}. Would you like me to contact the doctor again?"
    notify(db, case, message, kind="warning")
    db.add(PendingAction(channel="coordinator", case_id=case.id, action="contact_doctor_again", payload={"case_id": case.id}, prompt=message))
    reply = "No problem, I'll keep it pending and remind the desk." if lang == "en" else "कोई बात नहीं, मैं इसे पेंडिंग रखूँगी।"
    return _reply(db, turn, reply, lang, q, done=True)


def notify(db: Session, case: Case, message: str, *, kind: str = "info") -> None:
    """Coordinator-facing notification: a conversation entry plus a live toast."""
    db.add(ConversationTurn(case_id=case.id, channel="coordinator", speaker="system", language_detected="en", transcript="", agent_reply=message))
    case_state.emit(db, "notification", case_id=case.id, message=message, kind=kind)


def _reply(db: Session, turn: ConversationTurn, text: str, lang: str, q: DoctorQuestion | None, *, done: bool = False) -> DoctorReply:
    turn.agent_reply = text
    db.flush()
    return DoctorReply(
        reply=text,
        speak=text,
        language="hi-IN" if lang == "hi" else "en-IN",
        question_id=q.id if q else None,
        status=q.status if q else None,
        proposed_values=dict(q.proposed_values or {}) if q else {},
        done=done,
    )
