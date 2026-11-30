"""Case endpoints: list, detail, manual edits, document checklist actions, package, approval, audit."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Case, GeneratedDocument
from ..requirements import FIELD_CATALOG, all_formats
from ..schemas import CreateCaseIn, ManualFieldIn
from ..services import case_state, tools
from ..services.samples import record_system_turn
from ..services.tools import ToolContext, ToolError
from .serializers import audit_view, case_detail, case_summary

router = APIRouter(prefix="/api", tags=["cases"])


class ConfirmIn(BaseModel):
    confirm: bool = False


def _get(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    return case


def _ctx() -> ToolContext:
    return ToolContext(actor="coordinator", channel="coordinator_ui")


@router.get("/formats")
def formats() -> list[dict]:
    return [{"id": f.id, "name": f.name, "kind": f.kind, "label": "Mock insurer format (demo)"} for f in all_formats().values()]


@router.get("/patients")
def list_patients(db: Session = Depends(get_db)) -> list[dict]:
    """Admitted patients from the mock admission register, with their case if one exists."""
    from ..services.patient_search import roster

    return [{"bed": e.bed, "name": e.name, "age": e.age, "gender": e.gender, "diagnosis": e.diagnosis, "ward": e.ward, "doctor": e.doctor, "case_id": e.case_id} for e in roster(db)]


@router.get("/cases")
def list_cases(db: Session = Depends(get_db)) -> list[dict]:
    cases = db.scalars(select(Case).order_by(Case.updated_at.desc())).all()
    return [case_summary(db, c) for c in cases]


@router.post("/cases")
def create_case(body: CreateCaseIn, db: Session = Depends(get_db)) -> dict:
    try:
        res = tools.create_case(db, _ctx(), bed_number=body.bed_number, insurer_id=body.insurer_id)
    except ToolError as exc:
        raise HTTPException(400, str(exc)) from exc
    case = _get(db, res["case_id"])
    case_state.refresh_status(db, case)
    db.commit()
    return case_detail(db, case)


@router.get("/cases/{case_id}")
def get_case(case_id: int, db: Session = Depends(get_db)) -> dict:
    return case_detail(db, _get(db, case_id))


@router.put("/cases/{case_id}/insurer/{insurer_id}")
def set_insurer(case_id: int, insurer_id: str, db: Session = Depends(get_db)) -> dict:
    case = _get(db, case_id)
    fmt = all_formats().get(insurer_id)
    if fmt is None:
        raise HTTPException(400, "Unknown insurer format")
    case_state.apply_format(db, case, insurer_id, actor="coordinator")
    case_state.set_field(db, case, "insurer_name", fmt.name, source_type="manual", source_ref={"snippet": "selected in UI"}, actor="coordinator")
    case_state.refresh_status(db, case)
    db.commit()
    return case_detail(db, case)


@router.put("/cases/{case_id}/fields/{key}")
def manual_edit(case_id: int, key: str, body: ManualFieldIn, confirm: bool = False, db: Session = Depends(get_db)) -> dict:
    """Typed fallback edit. Never verifies a clinical field; overwriting a confirmed one needs confirm=true."""
    case = _get(db, case_id)
    if key not in FIELD_CATALOG:
        raise HTTPException(400, "Unknown field")
    try:
        case_state.set_field(db, case, key, body.value, source_type="manual", source_ref={"snippet": body.value, "entered_by": "coordinator"}, actor="coordinator", allow_overwrite_confirmed=confirm)
    except case_state.NeedsConfirmation as exc:
        raise HTTPException(409, f"{key} is doctor-confirmed as '{exc.old}'. Confirm to overwrite; it will need doctor confirmation again.") from exc
    except case_state.CaseStateError as exc:
        raise HTTPException(400, str(exc)) from exc
    case_state.refresh_status(db, case)
    db.commit()
    return case_detail(db, case)


@router.post("/cases/{case_id}/checklist/{doc_id}/mark-attached")
def mark_attached(case_id: int, doc_id: str, db: Session = Depends(get_db)) -> dict:
    case = _get(db, case_id)
    try:
        res = tools.mark_document_attached(db, _ctx(), case_id=case.id, document_id=doc_id)
    except ToolError as exc:
        raise HTTPException(400, str(exc)) from exc
    case_state.refresh_status(db, case)
    record_system_turn(db, case, f"[Marked {res['label']} as attached]", f"Marked the {res['label']} as attached.")
    db.commit()
    return case_detail(db, case)


@router.post("/cases/{case_id}/generate")
def generate(case_id: int, body: ConfirmIn, db: Session = Depends(get_db)) -> dict:
    case = _get(db, case_id)
    try:
        res = tools.generate_preauth_package(db, _ctx(), case_id=case.id, confirmed=body.confirm)
    except ToolError as exc:
        raise HTTPException(400, str(exc)) from exc
    record_system_turn(db, case, "[Generate pre-auth draft]", f"Generated the draft package for bed {case.bed_number}. Please review it before approving.")
    db.commit()
    return {**case_detail(db, case), "generated_files": res["files"]}


@router.post("/cases/{case_id}/approve")
def approve(case_id: int, body: ConfirmIn, db: Session = Depends(get_db)) -> dict:
    case = _get(db, case_id)
    try:
        tools.approve_case(db, _ctx(), case_id=case.id, confirmed=body.confirm)
    except ToolError as exc:
        raise HTTPException(400, str(exc)) from exc
    record_system_turn(db, case, "[Coordinator approve]", f"Bed {case.bed_number} is approved by coordinator. Submit it through your existing TPA portal.")
    db.commit()
    return case_detail(db, case)


@router.get("/cases/{case_id}/audit")
def audit(case_id: int, db: Session = Depends(get_db)) -> list[dict]:
    _get(db, case_id)
    return audit_view(db, case_id)


@router.get("/cases/{case_id}/files/{file_id}")
def download_generated(case_id: int, file_id: int, db: Session = Depends(get_db)) -> Response:
    g = db.get(GeneratedDocument, file_id)
    if g is None or g.case_id != case_id:
        raise HTTPException(404, "File not found")
    return Response(g.content, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{g.filename}"'})


@router.get("/cases/{case_id}/package")
def download_package(case_id: int, db: Session = Depends(get_db)) -> Response:
    g = db.scalars(select(GeneratedDocument).where(GeneratedDocument.case_id == case_id, GeneratedDocument.kind == "package").order_by(GeneratedDocument.id.desc())).first()
    if g is None:
        raise HTTPException(404, "No package generated yet")
    return Response(g.content, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{g.filename}"'})
