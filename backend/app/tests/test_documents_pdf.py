import io

from pypdf import PdfReader
from sqlalchemy import select

from app.models import AuditLog, Case
from app.schemas import ExtractedValue
from app.seed.demo import sample_text
from app.services import case_state, documents, pdf_gen
from app.services.providers import rules


def _case(db) -> Case:
    case = Case(bed_number="204")
    db.add(case)
    db.flush()
    case_state.init_case_fields(db, case)
    case_state.apply_format(db, case, "suraksha_insurance")
    return case


def test_extraction_discards_ungrounded_values(db, monkeypatch):
    case = _case(db)
    fake = [ExtractedValue(key="medical_justification", value="Rebound tenderness", snippet="rebound tenderness present"), ExtractedValue(key="clinical_findings", value="tenderness RIF", snippet="tenderness RIF")]
    monkeypatch.setattr(documents, "extract_fields", lambda text, doc_type: fake)
    res = documents.attach_document(db, case, "note.txt", b"O/E: P/A soft, tenderness RIF.", "text/plain")
    assert res.discarded == ["medical_justification"] and res.filled == ["clinical_findings"]
    assert case.field("medical_justification").value is None
    db.flush()
    assert db.scalars(select(AuditLog).where(AuditLog.action == "extraction_discarded")).first() is not None


def test_document_never_overwrites_doctor_data(db):
    case = _case(db)
    case_state.set_field(db, case, "procedure_name", "Open appendicectomy", source_type="doctor_voice", source_ref={}, actor="doctor")
    case_state.confirm_field(db, case, "procedure_name", actor="doctor", confirmed_by="Dr. X", via="test")
    res = documents.attach_document(db, case, "clinical_note_bed204.txt", sample_text("clinical_note").encode(), "text/plain")
    assert "procedure_name" in res.skipped
    assert case.field("procedure_name").value == "Open appendicectomy"


def test_pdf_upload_is_extracted(db):
    case = _case(db)
    pdf = pdf_gen.text_to_pdf("usg", sample_text("usg_report"))
    res = documents.attach_document(db, case, "usg_abdomen_bed204.pdf", pdf, "application/pdf")
    assert res.document.doc_type == "investigation_report"
    assert "investigation_findings" in res.filled


def test_image_without_ocr_degrades(db):
    case = _case(db)
    res = documents.attach_document(db, case, "scan.png", b"\x89PNG....", "image/png")
    assert res.filled == [] and res.note and "OCR" in res.note


def test_package_pdf_is_non_empty_and_merged(db):
    case = db.scalars(select(Case).where(Case.bed_number == "307")).one()
    documents.attach_document(db, case, "clinical_note.txt", sample_text("clinical_note").encode(), "text/plain")
    files = pdf_gen.build_package(case)
    package = files[next(k for k in files if k.startswith("preauth_package"))]
    reader = PdfReader(io.BytesIO(package))
    assert len(package) > 5000 and len(reader.pages) >= 4
    text = reader.pages[0].extract_text()
    assert "pre-authorisation" in text.lower() and "Suraksha" in text
    assert "ClaimProof does not make coverage decisions" in text
