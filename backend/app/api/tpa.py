"""Simulated TPA queries."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Case, GeneratedDocument, TPAQuery
from ..schemas import TPAQueryIn
from ..services import case_state, tools, tpa_queries
from ..services.samples import record_system_turn
from ..services.tools import ToolContext, ToolError
from .serializers import case_detail

router = APIRouter(prefix="/api", tags=["tpa"])


@router.get("/tpa/canned")
def canned() -> list[dict]:
    return tpa_queries.CANNED_QUERIES


@router.post("/cases/{case_id}/tpa-queries")
def simulate(case_id: int, body: TPAQueryIn, db: Session = Depends(get_db)) -> dict:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    ctx = ToolContext(actor="coordinator", channel="coordinator_ui")
    try:
        reg = tools.register_tpa_query(db, ctx, case_id=case.id, text=body.text)
        res = tools.draft_tpa_response(db, ctx, query_id=reg["query_id"])
    except ToolError as exc:
        raise HTTPException(400, str(exc)) from exc
    case_state.refresh_status(db, case)
    record_system_turn(db, case, f"[TPA query] {body.text}", res["reply"])
    db.commit()
    return {"reply": res["reply"], "reply_hi": res["reply_hi"], "result": res, "case": case_detail(db, case)}


@router.get("/tpa-queries/{query_id}/letter")
def letter(query_id: int, db: Session = Depends(get_db)) -> Response:
    q = db.get(TPAQuery, query_id)
    if q is None or not q.response_draft:
        raise HTTPException(404, "No response drafted for this query yet")
    g = db.scalars(select(GeneratedDocument).where(GeneratedDocument.case_id == q.case_id, GeneratedDocument.kind == "tpa_response", GeneratedDocument.filename.like(f"%_q{q.id}.pdf")).order_by(GeneratedDocument.id.desc())).first()
    if g is None:
        raise HTTPException(404, "Letter PDF not found")
    return Response(g.content, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{g.filename}"'})
