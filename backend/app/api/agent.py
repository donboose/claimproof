"""Coordinator conversation endpoint used by both the voice UI and the typed fallback."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import AgentMessageIn, AgentReply
from ..services import agent
from .serializers import conversation_view

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("/message", response_model=AgentReply)
def message(body: AgentMessageIn, db: Session = Depends(get_db)) -> AgentReply:
    reply = agent.handle_message(db, body.text.strip(), case_id=body.case_id, language=body.language)
    db.commit()
    return reply


@router.get("/conversation")
def conversation(case_id: int | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return conversation_view(db, case_id)
