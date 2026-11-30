"""Simulated TPA queries: reuse verified case data, ask the doctor for what's missing, draft a formal response."""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Case, GeneratedDocument, TPAQuery, utcnow
from ..requirements import get_format, spoken_label
from . import case_state
from .validation import document_checklist

HOSPITAL_NAME = "Shanti Surgical & Multispeciality Hospital, Pune (fictional)"


@dataclass(frozen=True)
class QueryKind:
    id: str
    canned_text: str
    pattern: str
    field_keys: tuple[str, ...]
    document_ids: tuple[str, ...]


QUERY_KINDS = [
    QueryKind(
        "justification",
        "Please provide additional clinical justification for surgical intervention.",
        r"justif|surgical intervention|need for surgery|why surgery|indication",
        ("provisional_diagnosis", "clinical_findings", "investigation_findings", "medical_justification"),
        ("usg_report",),
    ),
    QueryKind(
        "cbc",
        "Please share CBC report and WBC count.",
        r"\bcbc\b|\bwbc\b|blood count|haemogram|hemogram|\btlc\b",
        ("lab_findings",),
        ("cbc_report",),
    ),
    QueryKind(
        "pre_existing",
        "Clarify whether the condition is related to any pre-existing disease.",
        r"pre-?existing|\bped\b|past history|previous (?:illness|disease)|purani bimari|related to any",
        ("past_history", "symptom_duration"),
        (),
    ),
]
_GENERAL = QueryKind("general", "", "", ("provisional_diagnosis", "medical_justification"), ())

CANNED_QUERIES = [{"id": k.id, "text": k.canned_text} for k in QUERY_KINDS]

_HAVE_PHRASES = {
    "provisional_diagnosis": "the diagnosis",
    "clinical_findings": "the examination findings",
    "investigation_findings": "the ultrasound report",
    "lab_findings": "the CBC values",
    "past_history": "the doctor's statement on past history",
    "symptom_duration": "the symptom duration",
}


def classify_query(text: str) -> QueryKind:
    for kind in QUERY_KINDS:
        if re.search(kind.pattern, text, re.I):
            return kind
    return _GENERAL


def register_query(db: Session, case: Case, text: str, *, actor: str = "coordinator") -> TPAQuery:
    kind = classify_query(text)
    q = TPAQuery(case_id=case.id, query_text=text.strip(), kind=kind.id, status="open", required_field_keys=list(kind.field_keys), required_document_ids=list(kind.document_ids))
    db.add(q)
    db.flush()
    case_state.audit(db, case.id, actor, "tpa_query_registered", field_key=kind.id, new=text.strip(), source=f"query {q.id}")
    case_state.emit(db, "case_updated", case_id=case.id)
    return q


@dataclass
class QueryEvaluation:
    query: TPAQuery
    have: list[str]
    unverified: list[str]
    missing_docs: list[str]
    drafted: bool
    doctor_question_id: int | None
    reply: str
    reply_hi: str


def evaluate(db: Session, case: Case, q: TPAQuery, *, actor: str = "agent") -> QueryEvaluation:
    """Draft the response if every needed field is doctor-confirmed; otherwise queue a doctor question."""
    from . import doctor_queue

    have, unverified = [], []
    for key in q.required_field_keys:
        f = case.field(key)
        if f and f.value and f.verification_status == "doctor_confirmed":
            have.append(key)
        else:
            unverified.append(key)
    checklist = {d.id: d for d in document_checklist(case, get_format(case.insurer_id))}
    missing_docs = [d for d in q.required_document_ids if d in checklist and not checklist[d].attached]
    have_text = _have_sentence(case, have)
    doc_names = ", ".join(checklist[d].label for d in missing_docs)

    if not unverified and not missing_docs:
        draft = draft_response(db, case, q)
        case_state.refresh_status(db, case)
        return QueryEvaluation(
            q, have, [], [], True, None,
            f"{have_text} I've drafted a response to the TPA citing these sources. It's ready for your review; nothing is sent automatically.",
            f"मेरे पास {len(have)} डॉक्टर-कन्फ़र्म्ड जानकारियाँ हैं। मैंने TPA के लिए जवाब का ड्राफ़्ट बना दिया है, आप रिव्यू कर लीजिए।",
        ) if draft else QueryEvaluation(q, have, [], [], False, None, "", "")

    question = doctor_queue.queue_question(db, case, unverified, tpa_query_id=q.id, actor=actor) if unverified else None
    q.status = "awaiting_doctor" if question else "open"
    case_state.audit(db, case.id, actor, "tpa_query_needs_info", field_key=",".join(unverified + missing_docs), source=f"query {q.id}")
    case_state.refresh_status(db, case)
    parts = [have_text] if have else []
    labels = [spoken_label(k) for k in unverified]
    if question:
        parts.append(f"To answer this I still need doctor-confirmed {', '.join(labels)}. I've asked {doctor_queue.doctor_name(case)} and will draft the response once they confirm.")
    if missing_docs:
        parts.append(f"Also, the {doc_names} is not attached yet; tell me once it's in.")
    hi = f"इस क्वेरी के जवाब के लिए डॉक्टर से {', '.join(labels)} कन्फ़र्म करवाना है। मैंने डॉक्टर से पूछ लिया है।" if question else ""
    if missing_docs:
        hi += f" {doc_names} अभी अटैच नहीं है।"
    return QueryEvaluation(q, have, unverified, missing_docs, False, question.id if question else None, " ".join(parts).strip(), hi.strip())


def _have_sentence(case: Case, have: list[str]) -> str:
    if not have:
        return ""
    bits = []
    for key in have:
        f = case.field(key)
        if key == "medical_justification" and f and f.value:
            findings = [p.strip().removesuffix(" present") for p in f.value.split(",") if p.strip()]
            findings = [p[0].lower() + p[1:] for p in findings]
            joined = findings[0] if len(findings) == 1 else ", ".join(findings[:-1]) + " and " + findings[-1]
            bits.append(f"doctor-confirmed findings of {joined}")
        else:
            bits.append(_HAVE_PHRASES.get(key, (f.label.lower() if f else key)))
    if len(bits) == 1:
        return f"I have {bits[0]}."
    return f"I have {', '.join(bits[:-1])} and {bits[-1]}."


def reevaluate_open_queries(db: Session, case: Case) -> None:
    for q in db.scalars(select(TPAQuery).where(TPAQuery.case_id == case.id, TPAQuery.status.in_(("open", "awaiting_doctor")))).all():
        result = evaluate(db, case, q, actor="system")
        if result.drafted:
            from .doctor_queue import notify

            notify(db, case, f"TPA response for bed {case.bed_number} is drafted and ready for your review.", kind="success")


def _source_note(case: Case, key: str) -> str:
    f = case.field(key)
    if f is None:
        return ""
    ref = f.source_ref or {}
    when = case_state.fmt_dt(f.confirmed_at)
    if f.source_type == "document":
        origin = f"from {ref.get('document_name', 'document')}"
    elif f.source_type == "doctor_voice":
        origin = "doctor's voice statement"
    else:
        origin = "coordinator statement"
    return f"[Source: {origin}; confirmed by {f.confirmed_by} on {when}]"


def response_letter_text(case: Case, q: TPAQuery) -> str:
    fmt = get_format(case.insurer_id)
    insurer = fmt.name if fmt else "the insurer / TPA"
    policy = case.policy_number or "—"
    lines = [
        HOSPITAL_NAME,
        "Insurance desk — cashless pre-authorisation",
        f"Date: {case_state.fmt_dt(utcnow())[:10]}",
        "",
        f"To: Pre-authorisation team, {insurer}",
        f"Subject: Response to query — {case.patient_name or 'patient'}, policy {policy}, bed {case.bed_number}",
        "",
        f"Query received: “{q.query_text}”",
        "",
        "With reference to the above query, we submit the following from the patient's records:",
    ]
    n = 0
    for key in q.required_field_keys:
        f = case.field(key)
        if not f or f.verification_status != "doctor_confirmed":
            continue
        n += 1
        lines.append(f"{n}. {f.label}: {f.value} {_source_note(case, key)}")
    proc = case.field("procedure_name")
    if q.kind == "justification" and proc and proc.verification_status == "doctor_confirmed":
        lines += ["", f"In view of the above, the treating doctor has advised {proc.value}."]
    checklist = {d.id: d for d in document_checklist(case, fmt)}
    enclosed = [checklist[d].label for d in q.required_document_ids if d in checklist and checklist[d].attached]
    if enclosed:
        lines += ["", "Enclosures: " + ", ".join(enclosed) + "."]
    lines += [
        "",
        "This is a draft prepared by ClaimProof for coordinator review. ClaimProof does not make coverage decisions and this letter does not guarantee approval.",
        "",
        "For the hospital insurance desk",
    ]
    return "\n".join(lines)


def draft_response(db: Session, case: Case, q: TPAQuery) -> str | None:
    """Build the letter from verified fields only and store it (text + PDF)."""
    if any(not (case.field(k) and case.field(k).verification_status == "doctor_confirmed") for k in q.required_field_keys):  # type: ignore[union-attr]
        return None
    text = response_letter_text(case, q)
    q.response_draft = text
    q.status = "response_ready"
    q.responded_at = utcnow()
    from .pdf_gen import tpa_letter_pdf

    pdf = tpa_letter_pdf(text)
    db.add(GeneratedDocument(case_id=case.id, kind="tpa_response", filename=f"tpa_response_bed{case.bed_number}_q{q.id}.pdf", content=pdf))
    case_state.audit(db, case.id, "agent", "tpa_response_drafted", field_key=q.kind, new=f"query {q.id}", source="verified fields only")
    case_state.emit(db, "case_updated", case_id=case.id)
    return text
