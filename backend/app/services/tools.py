"""Controlled agent tools — the ONLY way the conversational agent changes case state.

Each tool validates its inputs, routes the write through case_state (which enforces verification rules
and writes the audit log) and returns a plain dict the agent turns into a spoken reply.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Admission, Case, DoctorQuestion, GeneratedDocument, TPAQuery
from ..requirements import FIELD_CATALOG, all_formats, get_format, match_insurer
from . import case_state, doctor_queue, documents, nlu, pdf_gen, tpa_queries
from .case_state import CaseStateError
from .validation import check_readiness

ACTIVE_STATUSES = ("draft", "collecting", "ready_for_review", "query_raised", "query_response_ready")


class ToolError(ValueError):
    pass


@dataclass
class ToolContext:
    actor: str = "agent"
    channel: str = "coordinator"
    turn_id: int | None = None
    transcript: str = ""


def _case(db: Session, case_id: int | None) -> Case:
    if case_id is None:
        raise ToolError("No case selected. Say for example 'create a cashless case for bed 204'.")
    try:
        return case_state.get_case(db, case_id)
    except CaseStateError as exc:
        raise ToolError(str(exc)) from exc


def find_case_by_bed(db: Session, bed: str) -> Case | None:
    return db.scalars(select(Case).where(Case.bed_number == bed).order_by(Case.id.desc())).first()


# ---------------------------------------------------------------- tools

def create_case(db: Session, ctx: ToolContext, *, bed_number: str, insurer_id: str | None = None) -> dict[str, Any]:
    bed = (bed_number or "").strip()
    if not bed.isdigit() or len(bed) > 4:
        raise ToolError("Bed number should be digits, e.g. 204.")
    existing = find_case_by_bed(db, bed)
    if existing and existing.status in ACTIVE_STATUSES:
        return {"case_id": existing.id, "existing": True, "admission": None}
    if insurer_id and get_format(insurer_id) is None:
        raise ToolError(f"Unknown insurer format {insurer_id}.")
    case = Case(bed_number=bed, status="draft")
    db.add(case)
    db.flush()
    case_state.init_case_fields(db, case)
    if insurer_id:
        case_state.apply_format(db, case, insurer_id, actor=ctx.actor)
    case_state.audit(db, case.id, ctx.actor, "case_created", new=f"bed {bed}", source=_turn_source(ctx))
    adm = db.scalars(select(Admission).where(Admission.bed_number == bed, Admission.active.is_(True)).order_by(Admission.id.desc())).first()
    if adm:
        ref = {"document_name": "Admission register (mock HIS)", "snippet": f"Bed {bed} | {adm.patient_name} | {adm.age}/{adm.gender[0]} | {adm.ip_number}"}
        for key, value in [("bed_number", bed), ("patient_name", adm.patient_name), ("age", str(adm.age)), ("gender", adm.gender), ("admission_date", case_state.fmt_dt(adm.admitted_at)[:10])]:
            case_state.set_field(db, case, key, value, source_type="document", source_ref=ref, actor="system")
    else:
        case_state.set_field(db, case, "bed_number", bed, source_type="coordinator_voice", source_ref={"turn_id": ctx.turn_id, "snippet": f"bed {bed}"}, actor=ctx.actor)
    case_state.emit(db, "case_created", case_id=case.id)
    return {"case_id": case.id, "existing": False, "admission": {"name": adm.patient_name, "age": adm.age, "gender": adm.gender} if adm else None}


def set_field(
    db: Session,
    ctx: ToolContext,
    *,
    case_id: int,
    key: str,
    value: str,
    snippet: str,
    source_type: str = "coordinator_voice",
    allow_overwrite_confirmed: bool = False,
) -> dict[str, Any]:
    """Set a stated value. The snippet must actually appear in what the speaker said."""
    case = _case(db, case_id)
    if key not in FIELD_CATALOG:
        raise ToolError(f"Unknown field {key}.")
    if source_type in ("coordinator_voice", "doctor_voice") and not nlu.ground(snippet, ctx.transcript):
        raise ToolError(f"Value for {key} is not grounded in what was said; not saved.")
    if key == "insurer_name":
        fmt = match_insurer(value) or next((f for f in all_formats().values() if f.name == value), None)
        if fmt is None:
            raise ToolError("Unknown insurer. Demo formats: Suraksha Insurance (mock), Acme Health TPA (mock).")
        value = fmt.name
        if case.insurer_id != fmt.id:
            case_state.apply_format(db, case, fmt.id, actor=ctx.actor)
    ref = {"turn_id": ctx.turn_id, "snippet": snippet}
    try:
        change = case_state.set_field(db, case, key, value, source_type=source_type, source_ref=ref, actor=ctx.actor, allow_overwrite_confirmed=allow_overwrite_confirmed)
    except case_state.NeedsConfirmation as exc:
        return {"needs_confirmation": True, "key": key, "old": exc.old, "new": exc.new, "snippet": snippet}
    if key == "policy_number" and not case.insurer_id:
        prefix = value.split("-")[0].upper()
        guess = next((f for f in all_formats().values() if prefix in f.policy_prefixes), None)
        if guess:
            return {"changed": change.changed, "key": key, "value": value, "insurer_hint": guess.name}
    return {"changed": change.changed, "key": key, "value": value}


def attach_document(db: Session, ctx: ToolContext, *, case_id: int, filename: str, content: bytes, content_type: str) -> dict[str, Any]:
    case = _case(db, case_id)
    if not filename or len(filename) > 200:
        raise ToolError("Invalid file name.")
    try:
        result = documents.attach_document(db, case, filename, content, content_type, actor=ctx.actor if ctx.actor != "agent" else "coordinator")
    except CaseStateError as exc:
        raise ToolError(str(exc)) from exc
    return {"document_id": result.document.id, "doc_type": result.document.doc_type, "filled": result.filled, "skipped": result.skipped, "discarded": result.discarded, "note": result.note}


def mark_document_attached(db: Session, ctx: ToolContext, *, case_id: int, document_id: str) -> dict[str, Any]:
    case = _case(db, case_id)
    fmt = get_format(case.insurer_id)
    valid = {d.id: d.label for d in fmt.required_documents} if fmt else {}
    if document_id not in valid:
        raise ToolError("I don't know that document for this insurer format.")
    case_state.mark_document_attached(db, case, document_id, actor="coordinator", note=f"marked attached by coordinator ({_turn_source(ctx)})")
    return {"document_id": document_id, "label": valid[document_id]}


def get_case_summary(db: Session, ctx: ToolContext, *, case_id: int) -> dict[str, Any]:
    case = _case(db, case_id)
    r = check_readiness(case)
    return {"case_id": case.id, "bed": case.bed_number, "patient": case.patient_name, "status": case.status, "readiness": r.to_dict()}


def list_missing(db: Session, ctx: ToolContext, *, case_id: int) -> dict[str, Any]:
    case = _case(db, case_id)
    r = check_readiness(case)
    return {"missing_fields": r.missing_mandatory, "needs_doctor_confirmation": r.needs_doctor_confirmation, "missing_documents": r.missing_documents}


def queue_doctor_question(db: Session, ctx: ToolContext, *, case_id: int, field_keys: list[str] | None = None) -> dict[str, Any]:
    case = _case(db, case_id)
    if field_keys:
        bad = [k for k in field_keys if k not in FIELD_CATALOG or not FIELD_CATALOG[k].requires_doctor_confirmation]
        if bad:
            raise ToolError(f"Doctor questions are only for clinical fields: {bad}")
    q = doctor_queue.queue_question(db, case, field_keys, actor=ctx.actor)
    if q is None:
        return {"question_id": None}
    return {"question_id": q.id, "ask": q.field_keys, "confirm": q.confirm_keys, "text": q.question_text, "doctor": doctor_queue.doctor_name(case)}


def record_doctor_answer(db: Session, ctx: ToolContext, *, question_id: int, transcript: str, language: str = "auto") -> dict[str, Any]:
    q = db.get(DoctorQuestion, question_id)
    if q is None:
        raise ToolError("Question not found.")
    reply = doctor_queue.record_answer(db, q, transcript, language=language)
    return reply.model_dump()


def confirm_field(db: Session, ctx: ToolContext, *, case_id: int, key: str, confirmed_by: str) -> dict[str, Any]:
    if ctx.actor != "doctor":
        raise ToolError("Only the doctor can confirm clinical fields.")
    case = _case(db, case_id)
    try:
        change = case_state.confirm_field(db, case, key, actor="doctor", confirmed_by=confirmed_by, via=_turn_source(ctx))
    except CaseStateError as exc:
        raise ToolError(str(exc)) from exc
    return {"key": key, "status": change.status}


def check_readiness_tool(db: Session, ctx: ToolContext, *, case_id: int) -> dict[str, Any]:
    case = _case(db, case_id)
    case_state.refresh_status(db, case)
    return check_readiness(case).to_dict()


def generate_preauth_package(db: Session, ctx: ToolContext, *, case_id: int, confirmed: bool) -> dict[str, Any]:
    """Sensitive: needs an explicit spoken confirmation, and the case must be ready."""
    if not confirmed:
        raise ToolError("Generating the package needs an explicit confirmation.")
    case = _case(db, case_id)
    r = check_readiness(case)
    if not r.ready:
        raise ToolError("The case isn't ready: " + r.summary)
    files = pdf_gen.build_package(case)
    for old in db.scalars(select(GeneratedDocument).where(GeneratedDocument.case_id == case.id, GeneratedDocument.kind.in_(("preauth_form", "checklist", "appendix", "package")))).all():
        db.delete(old)
    kinds = ["preauth_form", "checklist", "appendix", "package"]
    stored = []
    for kind, (name, content) in zip(kinds, files.items()):
        doc = GeneratedDocument(case_id=case.id, kind=kind, filename=name, content=content)
        db.add(doc)
        stored.append(name)
    case_state.mark_package_generated(db, case, stored[-1])
    case_state.refresh_status(db, case)
    return {"files": stored, "bytes": len(files[stored[-1]])}


DOWNLOAD_KINDS = ("package", "tpa_response")
_TPA_WORDS = re.compile(r"\btpa\b|\bquery\b|\bresponse\b|\breply\b|\bletter\b|जवाब|टीपीए", re.I)


def download_kind(text: str) -> str:
    """Which generated file a spoken download request means: the TPA response letter if it says so, else the pre-auth package."""
    return "tpa_response" if _TPA_WORDS.search(text or "") else "package"


def find_download(db: Session, ctx: ToolContext, *, case_id: int, kind: str = "package") -> dict[str, Any]:
    """Read-only: the latest generated file of this kind, as a URL the browser can save. Nothing is generated here."""
    case = _case(db, case_id)
    if kind not in DOWNLOAD_KINDS:
        kind = "package"
    g = db.scalars(select(GeneratedDocument).where(GeneratedDocument.case_id == case.id, GeneratedDocument.kind == kind).order_by(GeneratedDocument.id.desc())).first()
    if g is None:
        if kind == "tpa_response":
            raise ToolError(f"There is no TPA response letter for bed {case.bed_number} yet. Tell me the TPA's query and I'll draft one.")
        if check_readiness(case).ready:
            raise ToolError(f"The pre-auth package for bed {case.bed_number} hasn't been generated yet. Say 'generate the pre-auth form' first.")
        raise ToolError(f"There is no package for bed {case.bed_number} yet, and the case isn't ready to generate one: " + check_readiness(case).summary)
    url = f"/api/cases/{case.id}/package" if kind == "package" else f"/api/cases/{case.id}/files/{g.id}"
    label = "pre-auth package" if kind == "package" else "TPA response letter"
    return {"ok": True, "url": url, "filename": g.filename, "kind": kind, "label": label, "bed": case.bed_number}


def approve_case(db: Session, ctx: ToolContext, *, case_id: int, confirmed: bool) -> dict[str, Any]:
    if not confirmed:
        raise ToolError("Approval needs an explicit confirmation.")
    case = _case(db, case_id)
    r = check_readiness(case)
    if not r.ready:
        raise ToolError("The case isn't ready for approval: " + r.summary)
    if case.package_generated_at is None:
        raise ToolError("Generate the pre-auth draft package first, then approve it.")
    case_state.approve(db, case)
    case_state.refresh_status(db, case)
    return {"status": case.status}


def register_tpa_query(db: Session, ctx: ToolContext, *, case_id: int, text: str) -> dict[str, Any]:
    case = _case(db, case_id)
    if len(text.strip()) < 3:
        raise ToolError("The TPA query text is empty.")
    q = tpa_queries.register_query(db, case, text, actor="coordinator")
    return {"query_id": q.id, "kind": q.kind}


def draft_tpa_response(db: Session, ctx: ToolContext, *, query_id: int) -> dict[str, Any]:
    q = db.get(TPAQuery, query_id)
    if q is None:
        raise ToolError("TPA query not found.")
    case = _case(db, q.case_id)
    ev = tpa_queries.evaluate(db, case, q, actor=ctx.actor)
    return {"query_id": q.id, "drafted": ev.drafted, "have": ev.have, "unverified": ev.unverified, "missing_docs": ev.missing_docs, "doctor_question_id": ev.doctor_question_id, "reply": ev.reply, "reply_hi": ev.reply_hi}


def list_pending_cases(db: Session, ctx: ToolContext) -> dict[str, Any]:
    cases = db.scalars(select(Case).where(Case.status != "approved_by_coordinator").order_by(Case.bed_number)).all()
    out = []
    for c in cases:
        r = check_readiness(c)
        pending = len(r.missing_mandatory) + len(r.needs_doctor_confirmation) + len(r.missing_documents)
        dx = c.field("provisional_diagnosis")
        out.append({"case_id": c.id, "bed": c.bed_number, "status": c.status, "pending_items": pending, "diagnosis": dx.value if dx else None})
    return {"cases": out}


def list_doctor_followups(db: Session, ctx: ToolContext) -> dict[str, Any]:
    qs = db.scalars(
        select(DoctorQuestion).where(DoctorQuestion.status.in_(("pending", "answered_awaiting_confirmation", "skipped"))).order_by(DoctorQuestion.asked_at)
    ).all()
    out = []
    for q in qs:
        case = db.get(Case, q.case_id)
        if case is None:
            continue
        out.append({"question_id": q.id, "case_id": case.id, "bed": case.bed_number, "doctor": doctor_queue.doctor_name(case), "status": q.status, "items": len(q.field_keys) + len(q.confirm_keys), "keys": q.field_keys})
    return {"followups": out}


def _turn_source(ctx: ToolContext) -> str:
    return f"{ctx.channel} turn {ctx.turn_id}" if ctx.turn_id else ctx.channel
