import pytest
from sqlalchemy import select

from app.models import AuditLog, Case
from app.requirements import all_formats, get_format, match_insurer
from app.services import case_state
from app.services.case_state import CaseStateError, NeedsConfirmation
from app.services.validation import check_readiness


def _new_case(db, insurer="suraksha_insurance") -> Case:
    case = Case(bed_number="999")
    db.add(case)
    db.flush()
    case_state.init_case_fields(db, case)
    case_state.apply_format(db, case, insurer)
    return case


def test_requirement_formats_differ():
    fmts = all_formats()
    assert set(fmts) == {"suraksha_insurance", "acme_health_tpa"}
    sur, acme = fmts["suraksha_insurance"], fmts["acme_health_tpa"]
    assert sur.field_spec("past_history") is None and sur.field_spec("icd10_code") is None
    assert acme.field_spec("past_history").mandatory and acme.field_spec("icd10_code").mandatory
    assert sur.field_spec("symptom_duration").label != acme.field_spec("symptom_duration").label


def test_match_insurer_aliases():
    assert match_insurer("Policy with Suraksha Insurance").id == "suraksha_insurance"
    assert match_insurer("acme health tpa wala case").id == "acme_health_tpa"
    assert match_insurer("no insurer here") is None


def test_format_sets_mandatory_flags(db):
    case = _new_case(db, "acme_health_tpa")
    assert case.field("past_history").mandatory
    case_state.apply_format(db, case, "suraksha_insurance")
    assert not case.field("past_history").mandatory
    assert not case.field("past_history").in_format
    assert case.field("symptom_duration").label == get_format("suraksha_insurance").field_spec("symptom_duration").label


def test_clinical_field_cannot_be_verified_without_doctor(db):
    case = _new_case(db)
    case_state.set_field(db, case, "symptom_duration", "2 days", source_type="coordinator_voice", source_ref={"snippet": "2 days"}, actor="coordinator")
    assert case.field("symptom_duration").verification_status == "stated_unverified"
    with pytest.raises(CaseStateError):
        case_state.confirm_field(db, case, "symptom_duration", actor="coordinator", confirmed_by="coord", via="test")
    with pytest.raises(CaseStateError):
        case_state.confirm_field(db, case, "symptom_duration", actor="agent", confirmed_by="agent", via="test")
    case_state.confirm_field(db, case, "symptom_duration", actor="doctor", confirmed_by="Dr. Test", via="test")
    assert case.field("symptom_duration").verification_status == "doctor_confirmed"


def test_document_source_is_extracted_unverified(db):
    case = _new_case(db)
    case_state.set_field(db, case, "clinical_findings", "tenderness RIF", source_type="document", source_ref={"snippet": "tenderness RIF"}, actor="system")
    assert case.field("clinical_findings").verification_status == "extracted_unverified"


def test_overwriting_confirmed_field_needs_confirmation_and_is_audited(db):
    case = _new_case(db)
    case_state.set_field(db, case, "symptom_duration", "since yesterday", source_type="doctor_voice", source_ref={}, actor="doctor")
    case_state.confirm_field(db, case, "symptom_duration", actor="doctor", confirmed_by="Dr. Test", via="test")
    with pytest.raises(NeedsConfirmation):
        case_state.set_field(db, case, "symptom_duration", "3 days", source_type="coordinator_voice", source_ref={}, actor="coordinator")
    case_state.set_field(db, case, "symptom_duration", "3 days", source_type="doctor_voice", source_ref={}, actor="doctor", allow_overwrite_confirmed=True)
    f = case.field("symptom_duration")
    assert f.value == "3 days" and f.verification_status == "stated_unverified"
    db.flush()
    logs = db.scalars(select(AuditLog).where(AuditLog.case_id == case.id, AuditLog.field_key == "symptom_duration")).all()
    assert [log.action for log in logs] == ["field_set", "field_confirmed", "field_set"]
    assert logs[-1].old_value == "since yesterday" and logs[-1].new_value == "3 days"


def test_invalid_inputs_rejected(db):
    case = _new_case(db)
    with pytest.raises(CaseStateError):
        case_state.set_field(db, case, "not_a_field", "x", source_type="manual", source_ref={}, actor="coordinator")
    with pytest.raises(CaseStateError):
        case_state.set_field(db, case, "age", "34", source_type="general_knowledge", source_ref={}, actor="agent")
    with pytest.raises(CaseStateError):
        case_state.set_field(db, case, "age", "  ", source_type="manual", source_ref={}, actor="coordinator")


def test_readiness_requires_confirmation_and_documents(db):
    case = db.scalars(select(Case).where(Case.bed_number == "307")).one()
    r = check_readiness(case)
    assert r.ready, r.summary
    # A coordinator restating a clinical field drops it back to unverified -> not ready.
    case_state.set_field(db, case, "symptom_duration", "7 months", source_type="coordinator_voice", source_ref={}, actor="coordinator", allow_overwrite_confirmed=True)
    r = check_readiness(case)
    assert not r.ready and "symptom_duration" in r.needs_doctor_confirmation
    assert "doctor confirmation" in r.summary


def test_readiness_reports_missing(db):
    case = _new_case(db)
    r = check_readiness(case)
    assert not r.ready
    assert "symptom_duration" in r.missing_mandatory
    assert "cbc_report" in r.missing_documents
    assert r.required_verified == 0 and r.required_total > 10


def test_seed_is_idempotent_and_has_varied_cases(db):
    from app.seed.demo import seed_all

    assert seed_all(db) is False
    statuses = {c.bed_number: c.status for c in db.scalars(select(Case)).all()}
    assert statuses == {"112": "collecting", "307": "ready_for_review", "118": "approved_by_coordinator"}


def test_approval_invalidated_by_later_change(db):
    case = db.scalars(select(Case).where(Case.bed_number == "118")).one()
    assert case.approved_at is not None
    case_state.set_field(db, case, "room_category", "Private", source_type="coordinator_voice", source_ref={}, actor="coordinator")
    assert case.approved_at is None
    assert case_state.refresh_status(db, case) == "ready_for_review"
