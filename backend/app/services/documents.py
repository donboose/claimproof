"""Document upload, text extraction, classification and grounded field extraction."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ..models import Case, Document
from . import case_state, nlu
from .providers.llm import get_llm
from .providers.rules import extract_document_rules

MAX_BYTES = 8 * 1024 * 1024
TEXT_TYPES = ("text/plain", "text/markdown", "application/octet-stream", "")


@dataclass
class DocumentResult:
    document: Document
    filled: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # value found but field already had a stronger source
    discarded: list[str] = field(default_factory=list)  # value failed the snippet-grounding check
    note: str | None = None


def extract_text(filename: str, content: bytes, content_type: str) -> tuple[str, str | None]:
    """Return (text, note). Never raises for bad input; image-only files report OCR unavailable."""
    name = filename.lower()
    if name.endswith(".pdf") or content_type == "application/pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(content))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception:  # noqa: BLE001 - malformed PDFs are reported, not raised
            return "", "Could not read this PDF."
        if not text.strip():
            return "", _ocr_or_note(content, is_pdf=True)
        return text, None
    if name.endswith((".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff")) or content_type.startswith("image/"):
        return _ocr_image(content)
    try:
        return content.decode("utf-8"), None
    except UnicodeDecodeError:
        return content.decode("latin-1", errors="replace"), None


def _ocr_or_note(content: bytes, *, is_pdf: bool) -> str:
    return "Image-only PDF: OCR unavailable in this build. Fields were not extracted; please type or speak them."


def _ocr_image(content: bytes) -> tuple[str, str | None]:
    try:
        import pytesseract  # type: ignore[import-not-found]
        from PIL import Image  # type: ignore[import-not-found]

        return pytesseract.image_to_string(Image.open(io.BytesIO(content))), None
    except Exception:  # noqa: BLE001 - OCR is optional
        return "", "OCR unavailable: image stored, no fields extracted."


def classify(filename: str, text: str) -> str:
    hay = f"{filename}\n{text[:1500]}".lower()
    if re.search(r"policy (?:number|no)|e-card|member id|health card|tpa card", hay):
        return "policy_card"
    if re.search(r"ultrasound|\busg\b|sonograph|radiology|complete blood count|\bcbc\b|haemogram|hemogram|pathology|x-ray|\bct\b|\bmri\b|angiograph|biometry|biopsy|echocardiograph|endoscopy", hay):
        if not re.search(r"\bc/o\b|o/e:|clinical note", hay):
            return "investigation_report"
    if re.search(r"\bc/o\b|o/e|clinical note|progress note|case sheet|imp:|plan:", hay):
        return "clinical_note"
    if re.search(r"aadhaar|voter id|passport|driving licen[cs]e|pan card|id proof", hay):
        return "id_proof"
    return "other"


def extract_fields(text: str, doc_type: str) -> list:
    """Ask the active LLM provider; fall back to regex rules if it fails or returns nothing."""
    try:
        values = get_llm().extract_document(text, doc_type)
    except Exception:  # noqa: BLE001 - provider failures fall back to rules
        values = []
    return values or extract_document_rules(text, doc_type)


def _can_overwrite(current_source: str | None, status: str) -> bool:
    """A document may replace a missing value or an unverified coordinator statement, never doctor data."""
    if status == "missing":
        return True
    if status in ("doctor_confirmed", "disputed"):
        return False
    return current_source == "coordinator_voice"


def attach_document(db: Session, case: Case, filename: str, content: bytes, content_type: str = "text/plain", *, actor: str = "coordinator", extracted: list | None = None) -> DocumentResult:
    """Store and read one document. `extracted` lets a caller pass values it already pulled from the text (e.g. several documents read in parallel)."""
    if len(content) > MAX_BYTES:
        raise case_state.CaseStateError("File is larger than 8 MB.")
    text, note = extract_text(filename, content, content_type)
    doc_type = classify(filename, text)
    doc = Document(case_id=case.id, filename=filename, doc_type=doc_type, content_type=content_type or "text/plain", content=content, extracted_text=text, extraction_note=note)
    case.documents.append(doc)
    db.flush()
    case_state.audit(db, case.id, actor, "document_attached", field_key=doc_type, new=filename, source=note or f"{len(text)} chars extracted")
    result = DocumentResult(document=doc, note=note)
    if not text.strip():
        return result
    for ev in extracted if extracted is not None else extract_fields(text, doc_type):
        if ev.key not in {f.key for f in case.fields}:
            continue
        if not nlu.ground(ev.snippet, text):
            result.discarded.append(ev.key)
            case_state.audit(db, case.id, "system", "extraction_discarded", field_key=ev.key, new=ev.value, source=f"snippet not found in {filename}")
            continue
        f = case.field(ev.key)
        assert f is not None
        if f.value and nlu.normalize(f.value) == nlu.normalize(ev.value):
            continue
        if not _can_overwrite(f.source_type, f.verification_status):
            result.skipped.append(ev.key)
            continue
        ref = {"document_id": doc.id, "document_name": filename, "snippet": ev.snippet}
        case_state.set_field(db, case, ev.key, ev.value, source_type="document", source_ref=ref, actor="system")
        result.filled.append(ev.key)
    if not case.insurer_id and case.field("insurer_name") and case.field("insurer_name").value:  # type: ignore[union-attr]
        from ..requirements import match_insurer

        fmt = match_insurer(case.field("insurer_name").value or "")  # type: ignore[union-attr]
        if fmt:
            case_state.apply_format(db, case, fmt.id, actor="system")  # the policy card decides which insurer's form to fill
    case_state.emit(db, "case_updated", case_id=case.id)
    return result
