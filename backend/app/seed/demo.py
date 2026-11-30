"""Idempotent synthetic seed data: admission register, sample documents and a few pre-existing cases.

All names, numbers and documents are fictional. No real patient data.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Admission, Case, DoctorQuestion, utcnow
from ..services import case_state
from .patients import PATIENTS

SEED_DIR = Path(__file__).parent

SAMPLE_DOCUMENTS = {
    "clinical_note": "clinical_note_bed204.txt",
    "usg_report": "usg_abdomen_bed204.txt",
    "cbc_report": "cbc_report_bed204.txt",
    "policy_card": "policy_card_bed204.txt",
}
# "Load sample documents" attaches these; the CBC report is deliberately held back so the
# missing-document check has something to find (the note says the CBC sample was sent).
DEFAULT_SAMPLE_SET = ("clinical_note", "usg_report", "policy_card")

DEMO_BED = "204"
DEMO_DOCTOR = "Dr. Anil Mehta"

ADMISSIONS = [(p.bed, p.name, p.age, p.gender, p.ip_number, p.days_ago) for p in PATIENTS]  # bed, name, age, gender, ip no, days ago


def sample_text(key: str) -> str:
    """Sample document text with today's date filled in (en-IN DD/MM/YYYY)."""
    name = SAMPLE_DOCUMENTS[key]
    raw = (SEED_DIR / name).read_text(encoding="utf-8")
    return raw.replace("{{ADMISSION_DATE}}", case_state.fmt_dt(utcnow())[:10])


def seed_all(db: Session) -> bool:
    """Seed the demo cases once; admissions are added for any bed not yet in the register. Returns True when data was inserted."""
    _ensure_users(db)
    first_time = not db.scalar(select(func.count(Admission.id)))
    now = utcnow()
    known = set(db.scalars(select(Admission.bed_number)).all())
    added = False
    for bed, name, age, gender, ip, days in ADMISSIONS:
        if bed not in known:
            db.add(Admission(bed_number=bed, patient_name=name, age=age, gender=gender, ip_number=ip, admitted_at=now - timedelta(days=days)))
            added = True
    db.flush()
    if not first_time:
        db.commit()
        return added
    _seed_case_112(db)
    _seed_case_307(db)
    _seed_case_118(db)
    case_state.audit(db, None, "system", "seed_loaded", source="synthetic demo data")
    db.commit()
    return True


def _ensure_users(db: Session) -> None:
    """The desk user and one user per treating doctor (the doctor console's picker)."""
    from ..models import User

    have = {(u.role, u.name) for u in db.scalars(select(User)).all()}
    wanted = [("coordinator", "Insurance desk")] + [("doctor", d) for d in dict.fromkeys(p.doctor.split(",")[0] for p in PATIENTS)]
    for role, name in wanted:
        if (role, name) not in have:
            db.add(User(role=role, name=name))
    db.flush()


def _new_case(db: Session, bed: str, insurer_id: str) -> Case:
    adm = db.scalars(select(Admission).where(Admission.bed_number == bed)).first()
    assert adm is not None
    case = Case(bed_number=bed, insurer_id=None, status="draft")
    db.add(case)
    db.flush()
    case_state.init_case_fields(db, case)
    case_state.apply_format(db, case, insurer_id)
    ref = {"document_name": "Admission register (mock HIS)", "snippet": f"Bed {bed} | {adm.patient_name} | {adm.age}/{adm.gender[0]} | {adm.ip_number}"}
    for key, value in [
        ("bed_number", bed),
        ("patient_name", adm.patient_name),
        ("age", str(adm.age)),
        ("gender", adm.gender),
        ("admission_date", case_state.fmt_dt(adm.admitted_at)[:10]),
    ]:
        case_state.set_field(db, case, key, value, source_type="document", source_ref=ref, actor="system")
    case_state.audit(db, case.id, "system", "case_created", source="seed: synthetic history")
    return case


def _fill(db: Session, case: Case, values: dict[str, str], *, doctor: str, confirm: bool) -> None:
    for key, value in values.items():
        f = case.field(key)
        assert f is not None
        if f.requires_doctor_confirmation:
            src = "doctor_voice" if confirm else "document"
            ref = {"snippet": value, "document_name": "seed clinical note"} if src == "document" else {"snippet": value, "turn_id": "seed"}
        else:
            src, ref = "coordinator_voice", {"snippet": value, "turn_id": "seed"}
        case_state.set_field(db, case, key, value, source_type=src, source_ref=ref, actor="system")
        if confirm and f.requires_doctor_confirmation:
            case_state.confirm_field(db, case, key, actor="doctor", confirmed_by=doctor, via="seed: synthetic history")


def _seed_case_112(db: Session) -> None:
    """Bed 112: cholecystitis, Acme TPA, waiting on a skipped doctor question."""
    case = _new_case(db, "112", "acme_health_tpa")
    _fill(
        db,
        case,
        {
            "policy_number": "ACM-TPA-88213-02",
            "insurer_name": "Acme Health TPA (mock)",
            "treating_doctor": "Dr. Kavita Rao, MS (General Surgery)",
            "presenting_symptoms": "Right upper quadrant pain, fever, vomiting",
            "clinical_findings": "Murphy's sign positive, temp 101F",
            "provisional_diagnosis": "Acute calculous cholecystitis",
            "investigations_done": "USG abdomen, LFT",
            "investigation_findings": "Distended gall bladder with calculi, wall thickening 5 mm",
            "proposed_treatment": "Laparoscopic cholecystectomy",
            "procedure_name": "Laparoscopic cholecystectomy",
            "expected_length_of_stay_days": "3",
            "room_category": "Twin sharing",
            "estimated_cost_total": "95000",
        },
        doctor="Dr. Kavita Rao",
        confirm=False,
    )
    q = DoctorQuestion(
        case_id=case.id,
        field_keys=["symptom_duration", "past_history"],
        confirm_keys=[],
        question_text="Dr. Rao, for bed 112 Sunita Devi with acute cholecystitis: since when has she had pain, and does she have any pre-existing disease such as diabetes or hypertension?",
        status="skipped",
    )
    db.add(q)
    case_state.audit(db, case.id, "doctor", "question_skipped", source="seed: synthetic history")
    case_state.refresh_status(db, case)


def _seed_case_307(db: Session) -> None:
    """Bed 307: inguinal hernia, Suraksha, complete and ready for coordinator review."""
    case = _new_case(db, "307", "suraksha_insurance")
    _fill(
        db,
        case,
        {
            "policy_number": "SUR-HLT-2025-019877",
            "insurer_name": "Suraksha Insurance (mock)",
            "treating_doctor": "Dr. Anil Mehta, MS (General Surgery)",
            "presenting_symptoms": "Swelling in right groin, increases on coughing, dragging pain",
            "symptom_duration": "6 months",
            "clinical_findings": "Reducible right inguinal swelling, cough impulse positive",
            "provisional_diagnosis": "Right inguinal hernia (reducible)",
            "investigations_done": "USG inguinal region, CBC",
            "investigation_findings": "Right indirect inguinal hernia with 14 mm defect",
            "proposed_treatment": "Laparoscopic hernia repair (TEP) with mesh",
            "procedure_name": "Laparoscopic TEP mesh hernioplasty",
            "medical_justification": "Symptomatic hernia with risk of incarceration",
            "expected_length_of_stay_days": "2",
            "room_category": "Private",
            "estimated_cost_total": "72000",
        },
        doctor="Dr. Anil Mehta",
        confirm=True,
    )
    for doc_id in ("clinical_notes", "usg_report", "cbc_report", "policy_card", "id_proof"):
        case_state.mark_document_attached(db, case, doc_id, actor="coordinator", note="seed: physical copies on file")
    case_state.refresh_status(db, case)


def _seed_case_118(db: Session) -> None:
    """Bed 118: cataract surgery, Suraksha, already approved by the coordinator."""
    case = _new_case(db, "118", "suraksha_insurance")
    _fill(
        db,
        case,
        {
            "policy_number": "SUR-SNR-2024-003318",
            "insurer_name": "Suraksha Insurance (mock)",
            "treating_doctor": "Dr. Meera Pillai, MS (Ophthalmology)",
            "presenting_symptoms": "Progressive painless diminution of vision, left eye",
            "symptom_duration": "8 months",
            "clinical_findings": "Visual acuity LE 6/60, nuclear sclerosis grade 3",
            "provisional_diagnosis": "Senile mature cataract, left eye",
            "investigations_done": "A-scan biometry, keratometry, CBC, blood sugar",
            "investigation_findings": "Axial length 23.1 mm, IOL power +21.5 D",
            "proposed_treatment": "Phacoemulsification with foldable IOL, left eye",
            "procedure_name": "Phacoemulsification with IOL implantation (LE)",
            "medical_justification": "Visually significant cataract affecting daily activities",
            "expected_length_of_stay_days": "1",
            "room_category": "Day care",
            "estimated_cost_total": "45000",
        },
        doctor="Dr. Meera Pillai",
        confirm=True,
    )
    for doc_id in ("clinical_notes", "cbc_report", "policy_card"):
        case_state.mark_document_attached(db, case, doc_id, actor="coordinator", note="seed: physical copies on file")
    case.package_generated_at = utcnow()
    case_state.approve(db, case)
    case_state.refresh_status(db, case)
