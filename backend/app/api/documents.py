"""Document upload, sample documents and downloads."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Case, Document
from ..seed.demo import DEFAULT_SAMPLE_SET, SAMPLE_DOCUMENTS, sample_text
from ..services import case_state, documents, hospital_records
from ..services.case_state import CaseStateError
from ..services.pdf_gen import text_to_pdf
from ..services.samples import record_system_turn, upload_summary
from .serializers import case_detail

router = APIRouter(prefix="/api", tags=["documents"])


class SamplesIn(BaseModel):
    keys: list[str] | None = None


def _case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    return case


@router.post("/cases/{case_id}/documents")
async def upload(case_id: int, files: list[UploadFile] = File(...), db: Session = Depends(get_db)) -> dict:
    case = _case(db, case_id)
    results = []
    for f in files:
        content = await f.read()
        try:
            results.append(documents.attach_document(db, case, f.filename or "upload", content, f.content_type or "", actor="coordinator"))
        except CaseStateError as exc:
            raise HTTPException(400, str(exc)) from exc
    case_state.refresh_status(db, case)
    en, hi = upload_summary(case, results)
    record_system_turn(db, case, "[Uploaded " + ", ".join(r.document.filename for r in results) + "]", en)
    db.commit()
    return {"reply": en, "reply_hi": hi, "case": case_detail(db, case)}


@router.post("/cases/{case_id}/documents/samples")
def samples(case_id: int, body: SamplesIn | None = None, db: Session = Depends(get_db)) -> dict:
    case = _case(db, case_id)
    keys = tuple(body.keys) if body and body.keys else None
    if keys and any(k not in hospital_records.all_records(case.bed_number) for k in keys):
        raise HTTPException(400, "No such record for this bed")
    res = hospital_records.fetch(db, case, keys)
    label = "[Fetch hospital records]" if not keys else "[Fetch " + ", ".join(hospital_records.label(k) for k in keys) + "]"
    record_system_turn(db, case, label, res["reply"])
    db.commit()
    return {"reply": res["reply"], "reply_hi": res["reply_hi"], "case": case_detail(db, case)}


@router.get("/documents/{doc_id}")
def download(doc_id: int, db: Session = Depends(get_db)) -> Response:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    return Response(doc.content, media_type=doc.content_type or "application/octet-stream", headers={"Content-Disposition": f'inline; filename="{doc.filename}"'})


@router.get("/samples")
def list_samples() -> list[dict]:
    return [{"key": k, "filename": v, "default": k in DEFAULT_SAMPLE_SET} for k, v in SAMPLE_DOCUMENTS.items()]


@router.get("/samples/{key}.{ext}")
def sample_file(key: str, ext: str) -> Response:
    if key not in SAMPLE_DOCUMENTS or ext not in ("txt", "pdf"):
        raise HTTPException(404, "Sample not found")
    text = sample_text(key)
    name = SAMPLE_DOCUMENTS[key].rsplit(".", 1)[0]
    if ext == "pdf":
        return Response(text_to_pdf(name, text), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
    return Response(text, media_type="text/plain", headers={"Content-Disposition": f'attachment; filename="{name}.txt"'})
