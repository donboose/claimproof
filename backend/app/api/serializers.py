"""JSON views of cases for the UI."""

from __future__ import annotations

from ..seed.patients import BY_BED

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AuditLog, Case, ConversationTurn, DoctorQuestion, GeneratedDocument, TPAQuery
from ..requirements import CATEGORY_LABELS, CATEGORY_ORDER, get_format
from ..schemas import FieldOut
from ..services import case_state
from ..services.validation import check_readiness


def case_summary(db: Session, case: Case) -> dict[str, Any]:
    r = check_readiness(case)
    dx = case.field("provisional_diagnosis")
    fmt = get_format(case.insurer_id)
    return {
        "id": case.id,
        "bed_number": case.bed_number,
        "patient_name": case.patient_name,
        "diagnosis": dx.value if dx else None,
        "status": case.status,
        "insurer_id": case.insurer_id,
        "insurer_name": fmt.name if fmt else None,
        "pending_items": len(r.missing_mandatory) + len(r.needs_doctor_confirmation) + len(r.missing_documents),
        "pending_questions": case_state.pending_question_count(db, case.id),
        "required_total": r.required_total,
        "required_verified": r.required_verified,
        "updated_at": case.updated_at,
        "estimated_cost": _int((case.field("estimated_cost_total").value if case.field("estimated_cost_total") else None)),
        "stay_days": _int((case.field("expected_length_of_stay_days").value if case.field("expected_length_of_stay_days") else None)),
        "doctor": (case.field("treating_doctor").value if case.field("treating_doctor") and case.field("treating_doctor").value else (BY_BED[case.bed_number].doctor if case.bed_number in BY_BED else None)),
        "ward": BY_BED[case.bed_number].ward if case.bed_number in BY_BED else None,
    }


def _int(v: str | None) -> int | None:
    import re

    d = re.sub(r"[^\d]", "", v or "")
    return int(d) if d else None


def question_view(q: DoctorQuestion, case: Case | None = None) -> dict[str, Any]:
    view = {
        "id": q.id,
        "case_id": q.case_id,
        "field_keys": q.field_keys,
        "confirm_keys": q.confirm_keys,
        "purpose": q.purpose,
        "question_text": q.question_text,
        "status": q.status,
        "answer_transcript": q.answer_transcript,
        "proposed_values": q.proposed_values or {},
        "readback_text": q.readback_text,
        "asked_at": q.asked_at,
        "resolved_at": q.resolved_at,
    }
    if case is not None:
        view["confirm_items"] = [
            {"key": k, "label": case.field(k).label, "value": case.field(k).value, "source_type": case.field(k).source_type, "snippet": (case.field(k).source_ref or {}).get("snippet")}
            for k in q.confirm_keys
            if case.field(k) is not None
        ]
        view["field_labels"] = {k: case.field(k).label for k in set(q.field_keys) | set((q.proposed_values or {}).keys()) if case.field(k)}
        view["case"] = {
            "id": case.id,
            "bed_number": case.bed_number,
            "patient_name": case.patient_name,
            "age": case.age,
            "gender": case.gender,
            "diagnosis": (case.field("provisional_diagnosis").value if case.field("provisional_diagnosis") else None),
            "doctor": (case.field("treating_doctor").value if case.field("treating_doctor") else None),
        }
    return view


def case_detail(db: Session, case: Case) -> dict[str, Any]:
    r = check_readiness(case)
    fmt = get_format(case.insurer_id)
    groups = []
    for cat in CATEGORY_ORDER:
        fields = [FieldOut.model_validate(f, from_attributes=True).model_dump() for f in case.fields if f.category == cat and (f.in_format or f.value or not fmt)]
        groups.append({"category": cat, "label": CATEGORY_LABELS[cat], "fields": fields})
    questions = db.scalars(select(DoctorQuestion).where(DoctorQuestion.case_id == case.id).order_by(DoctorQuestion.id.desc())).all()
    queries = db.scalars(select(TPAQuery).where(TPAQuery.case_id == case.id).order_by(TPAQuery.id.desc())).all()
    generated = db.scalars(select(GeneratedDocument).where(GeneratedDocument.case_id == case.id).order_by(GeneratedDocument.id.desc())).all()
    return {
        **case_summary(db, case),
        "age": case.age,
        "gender": case.gender,
        "policy_number": case.policy_number,
        "format": {"id": fmt.id, "name": fmt.name, "kind": fmt.kind, "form_title": fmt.form_title, "disclaimer": fmt.disclaimer} if fmt else None,
        "package_generated_at": case.package_generated_at,
        "approved_at": case.approved_at,
        "created_at": case.created_at,
        "field_groups": groups,
        "readiness": r.to_dict(),
        "documents": [
            {"id": d.id, "filename": d.filename, "doc_type": d.doc_type, "uploaded_at": d.uploaded_at, "note": d.extraction_note, "chars": len(d.extracted_text)}
            for d in case.documents
        ],
        "questions": [question_view(q) for q in questions if q.status != "superseded"],
        "tpa_queries": [
            {"id": q.id, "query_text": q.query_text, "kind": q.kind, "status": q.status, "required_field_keys": q.required_field_keys, "response_draft": q.response_draft, "created_at": q.created_at}
            for q in queries
        ],
        "generated": [{"id": g.id, "kind": g.kind, "filename": g.filename, "created_at": g.created_at, "bytes": len(g.content)} for g in generated],
    }


def audit_view(db: Session, case_id: int) -> list[dict[str, Any]]:
    rows = db.scalars(select(AuditLog).where(AuditLog.case_id == case_id).order_by(AuditLog.id.desc())).all()
    return [
        {"id": a.id, "actor": a.actor, "action": a.action, "field_key": a.field_key, "old_value": a.old_value, "new_value": a.new_value, "source": a.source, "timestamp": a.timestamp}
        for a in rows
    ]


def conversation_view(db: Session, case_id: int | None, limit: int = 60) -> list[dict[str, Any]]:
    stmt = select(ConversationTurn).where(ConversationTurn.channel == "coordinator")
    if case_id:
        stmt = stmt.where((ConversationTurn.case_id == case_id) | (ConversationTurn.case_id.is_(None)))
    rows = list(reversed(db.scalars(stmt.order_by(ConversationTurn.id.desc()).limit(limit)).all()))
    return [
        {"id": t.id, "case_id": t.case_id, "speaker": t.speaker, "language": t.language_detected, "transcript": t.transcript, "reply": t.agent_reply, "created_at": t.created_at}
        for t in rows
    ]
