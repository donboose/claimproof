"""Field state machine, verification rules and audit logging.

This module is the only place that writes CaseField values. The safety rules live here in code:
- a field value must come from a document, a coordinator statement, a doctor statement, or manual coordinator entry;
- a clinical field becomes `doctor_confirmed` only through `confirm_field(..., actor="doctor")`;
- overwriting a doctor-confirmed value needs an explicit `allow_overwrite_confirmed=True` (granted after a spoken "yes");
- every change is written to the audit log.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import AuditLog, Case, CaseField, DoctorQuestion, TPAQuery, utcnow
from ..requirements import FIELD_CATALOG, get_format
from .events import broadcaster

SOURCE_TYPES = {"document", "coordinator_voice", "doctor_voice", "manual"}
ACTORS = {"coordinator", "doctor", "system", "agent"}
STATUSES = {"missing", "extracted_unverified", "stated_unverified", "doctor_confirmed", "disputed"}
CASE_STATUSES = ("draft", "collecting", "ready_for_review", "approved_by_coordinator", "query_raised", "query_response_ready")

# Case columns mirrored from fields so lists and lookups stay cheap.
_MIRRORED = {"bed_number", "patient_name", "gender", "policy_number"}


class CaseStateError(ValueError):
    """Raised when a requested change violates a verification rule."""


class NeedsConfirmation(CaseStateError):
    """Raised when a change touches a doctor-confirmed value and no explicit confirmation was given."""

    def __init__(self, key: str, old: str | None, new: str) -> None:
        super().__init__(f"{key} is doctor-confirmed; changing it needs explicit confirmation")
        self.key, self.old, self.new = key, old, new


@dataclass
class FieldChange:
    key: str
    old: str | None
    new: str | None
    status: str
    changed: bool


# ---------- events: queue on the session, publish only after a successful commit ----------

def emit(db: Session, event_type: str, **data: Any) -> None:
    db.info.setdefault("pending_events", []).append((event_type, data))


@event.listens_for(SessionLocal, "after_commit")
def _publish_after_commit(session: Session) -> None:
    for event_type, data in session.info.pop("pending_events", []):
        broadcaster.publish(event_type, **data)


@event.listens_for(SessionLocal, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    session.info.pop("pending_events", None)


# ---------- audit ----------

def audit(
    db: Session,
    case_id: int | None,
    actor: str,
    action: str,
    *,
    field_key: str | None = None,
    old: str | None = None,
    new: str | None = None,
    source: str | None = None,
) -> AuditLog:
    if actor not in ACTORS:
        raise CaseStateError(f"unknown actor {actor!r}")
    entry = AuditLog(case_id=case_id, actor=actor, action=action, field_key=field_key, old_value=old, new_value=new, source=source)
    db.add(entry)
    return entry


def describe_source(source_type: str | None, source_ref: dict[str, Any] | None) -> str:
    ref = source_ref or {}
    if source_type == "document":
        return f"document:{ref.get('document_name') or ref.get('document_id', '?')} — “{ref.get('snippet', '')}”"
    if source_type in ("coordinator_voice", "doctor_voice"):
        return f"{source_type}:turn {ref.get('turn_id', '?')} — “{ref.get('snippet', '')}”"
    return source_type or "unknown"


# ---------- case lifecycle ----------

def init_case_fields(db: Session, case: Case) -> None:
    existing = {f.key for f in case.fields}
    for key, fdef in FIELD_CATALOG.items():
        if key in existing:
            continue
        case.fields.append(
            CaseField(
                key=key,
                label=fdef.label,
                category=fdef.category,
                requires_doctor_confirmation=fdef.requires_doctor_confirmation,
                verification_status="missing",
            )
        )
    apply_format(db, case, case.insurer_id, actor="system")


def apply_format(db: Session, case: Case, insurer_id: str | None, *, actor: str = "system") -> None:
    """Set mandatory flags and form labels from the selected mock insurer format."""
    fmt = get_format(insurer_id)
    if insurer_id and fmt is None:
        raise CaseStateError(f"unknown insurer format {insurer_id!r}")
    if case.insurer_id != insurer_id:
        audit(db, case.id, actor, "insurer_format_set", old=case.insurer_id, new=insurer_id)
        case.insurer_id = insurer_id
    for f in case.fields:
        spec = fmt.field_spec(f.key) if fmt else None
        f.label = spec.label if spec else FIELD_CATALOG[f.key].label
        f.mandatory = bool(spec and spec.mandatory)
        f.in_format = spec is not None if fmt else f.key != "lab_findings"
    if fmt and fmt.field_spec("icd10_code") is None:
        icd = case.field("icd10_code")
        if icd:
            icd.suggestion = None


def get_case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise CaseStateError(f"case {case_id} not found")
    return case


def _status_for(source_type: str) -> str:
    return "extracted_unverified" if source_type == "document" else "stated_unverified"


def set_field(
    db: Session,
    case: Case,
    key: str,
    value: str | None,
    *,
    source_type: str,
    source_ref: dict[str, Any] | None,
    actor: str,
    allow_overwrite_confirmed: bool = False,
) -> FieldChange:
    """Write a field value with provenance. Never marks a clinical field verified."""
    if key not in FIELD_CATALOG:
        raise CaseStateError(f"unknown field {key!r}")
    if source_type not in SOURCE_TYPES:
        raise CaseStateError(f"unknown source type {source_type!r}")
    f = case.field(key)
    if f is None:
        init_case_fields(db, case)
        f = case.field(key)
        assert f is not None
    new = (value or "").strip() or None
    if new is None:
        raise CaseStateError(f"empty value for {key}")
    if f.value == new and f.verification_status != "missing":
        return FieldChange(key, f.value, new, f.verification_status, changed=False)
    if f.verification_status == "doctor_confirmed" and not allow_overwrite_confirmed:
        raise NeedsConfirmation(key, f.value, new)

    old = f.value
    f.value = new
    f.source_type = source_type
    f.source_ref = source_ref or {}
    f.verification_status = _status_for(source_type)
    f.confirmed_by = None
    f.confirmed_at = None
    f.updated_at = utcnow()
    if key in _MIRRORED:
        setattr(case, key, new)
    if key == "age":
        case.age = _int_or_none(new)
    audit(db, case.id, actor, "field_set", field_key=key, old=old, new=new, source=describe_source(source_type, source_ref))
    _invalidate_outputs(db, case, reason=f"{key} changed")
    emit(db, "case_updated", case_id=case.id, field_key=key)
    return FieldChange(key, old, new, f.verification_status, changed=True)


def confirm_field(db: Session, case: Case, key: str, *, actor: str, confirmed_by: str, via: str) -> FieldChange:
    """Mark a field doctor-confirmed. Only the doctor channel may do this for clinical fields."""
    f = case.field(key)
    if f is None or f.value is None:
        raise CaseStateError(f"cannot confirm {key}: no value")
    if f.requires_doctor_confirmation and actor != "doctor":
        raise CaseStateError(f"{key} is a clinical field and can only be confirmed by the doctor")
    if not f.requires_doctor_confirmation:
        raise CaseStateError(f"{key} does not need doctor confirmation")
    if f.verification_status == "doctor_confirmed":
        return FieldChange(key, f.value, f.value, f.verification_status, changed=False)
    old_status = f.verification_status
    f.verification_status = "doctor_confirmed"
    f.confirmed_by = confirmed_by
    f.confirmed_at = utcnow()
    audit(db, case.id, actor, "field_confirmed", field_key=key, old=old_status, new=f.value, source=via)
    emit(db, "case_updated", case_id=case.id, field_key=key)
    return FieldChange(key, f.value, f.value, "doctor_confirmed", changed=True)


def dispute_field(db: Session, case: Case, key: str, *, actor: str, reason: str) -> FieldChange:
    f = case.field(key)
    if f is None or f.value is None:
        raise CaseStateError(f"cannot dispute {key}: no value")
    old_status = f.verification_status
    f.verification_status = "disputed"
    f.confirmed_by = None
    f.confirmed_at = None
    audit(db, case.id, actor, "field_disputed", field_key=key, old=old_status, new=f.value, source=reason)
    _invalidate_outputs(db, case, reason=f"{key} disputed")
    emit(db, "case_updated", case_id=case.id, field_key=key)
    return FieldChange(key, f.value, f.value, "disputed", changed=True)


def set_suggestion(db: Session, case: Case, key: str, suggestion: str, *, reason: str) -> None:
    """Store a non-binding suggestion (e.g. ICD-10). It never becomes a value without doctor confirmation."""
    f = case.field(key)
    if f is None or f.suggestion == suggestion:
        return
    f.suggestion = suggestion
    audit(db, case.id, "system", "suggestion_added", field_key=key, new=suggestion, source=reason)


def mark_document_attached(db: Session, case: Case, doc_id: str, *, actor: str, note: str) -> None:
    current = list(case.marked_attached or [])
    if doc_id in current:
        return
    current.append(doc_id)
    case.marked_attached = current
    audit(db, case.id, actor, "document_marked_attached", field_key=doc_id, new=note, source=actor)
    emit(db, "case_updated", case_id=case.id)


def _invalidate_outputs(db: Session, case: Case, *, reason: str) -> None:
    """Any data change after approval/package generation invalidates them (coordinator must re-review)."""
    if case.approved_at is not None:
        case.approved_at = None
        audit(db, case.id, "system", "approval_invalidated", source=reason)
    if case.package_generated_at is not None:
        case.package_generated_at = None
        audit(db, case.id, "system", "package_outdated", source=reason)


def mark_package_generated(db: Session, case: Case, filename: str) -> None:
    case.package_generated_at = utcnow()
    audit(db, case.id, "agent", "package_generated", new=filename, source="generate_preauth_package")
    emit(db, "case_updated", case_id=case.id)


def approve(db: Session, case: Case) -> None:
    case.approved_at = utcnow()
    audit(db, case.id, "coordinator", "case_approved", new="approved_by_coordinator", source="spoken confirmation")
    emit(db, "case_updated", case_id=case.id)


def refresh_status(db: Session, case: Case) -> str:
    """Derive the case status from its data. Called after every tool action."""
    from .validation import check_readiness  # local import avoids a cycle

    queries = db.scalars(select(TPAQuery).where(TPAQuery.case_id == case.id).order_by(TPAQuery.id.desc())).all()
    readiness = check_readiness(case)
    if case.approved_at is not None and readiness.ready:
        status = "approved_by_coordinator"
    elif any(q.status in ("open", "awaiting_doctor") for q in queries):
        status = "query_raised"
    elif queries and queries[0].status == "response_ready":
        status = "query_response_ready"
    elif readiness.ready:
        status = "ready_for_review"
    elif any(f.value for f in case.fields) or case.documents:
        status = "collecting"
    else:
        status = "draft"
    if status != case.status:
        audit(db, case.id, "system", "status_changed", old=case.status, new=status)
        case.status = status
        emit(db, "case_updated", case_id=case.id, status=status)
    return status


def pending_question_count(db: Session, case_id: int) -> int:
    return len(
        db.scalars(
            select(DoctorQuestion.id).where(
                DoctorQuestion.case_id == case_id,
                DoctorQuestion.status.in_(("pending", "answered_awaiting_confirmation", "skipped")),
            )
        ).all()
    )


def _int_or_none(value: str | None) -> int | None:
    try:
        return int(str(value).split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def fmt_dt(dt: datetime | None) -> str:
    """en-IN DD/MM/YYYY HH:MM in IST."""
    if dt is None:
        return ""
    from datetime import timedelta, timezone

    ist = timezone(timedelta(hours=5, minutes=30))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ist).strftime("%d/%m/%Y %H:%M")
