"""Conversation endpoints: the coordinator desk and the doctor console (voice UI and typed fallback),
plus users, saved commands and per-turn traces."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import AgentTrace, SavedCommand, User
from ..schemas import AgentMessageIn, AgentReply
from ..services import agent
from .serializers import conversation_view

router = APIRouter(prefix="/api", tags=["agent"])


def v2_enabled() -> bool:
    s = get_settings()
    return s.agent_version == "v2" and s.llm_provider != "rules"


@router.post("/agent/message", response_model=AgentReply)
def message(body: AgentMessageIn, db: Session = Depends(get_db)) -> AgentReply:
    if v2_enabled():
        from ..agent.runtime import run_turn

        reply = run_turn(db, role="coordinator", text=body.text, user_id=body.user_id, case_id=body.case_id, language=body.language)
    else:
        reply = agent.handle_message(db, body.text.strip(), case_id=body.case_id, language=body.language)
    db.commit()
    return reply


@router.post("/doctor/agent/message", response_model=AgentReply)
def doctor_message(body: AgentMessageIn, db: Session = Depends(get_db)) -> AgentReply:
    if not v2_enabled():
        raise HTTPException(409, "The conversational doctor assistant needs an AI model key; answer questions one by one instead.")
    from ..agent.runtime import run_turn

    reply = run_turn(db, role="doctor", text=body.text, user_id=body.user_id, case_id=body.case_id, language=body.language)
    db.commit()
    return reply


@router.get("/agent/conversation")
def conversation(case_id: int | None = None, db: Session = Depends(get_db)) -> list[dict]:
    return conversation_view(db, case_id)


@router.get("/agent/info")
def info() -> dict:
    from ..agent.runtime import tool_catalog

    return {"version": "v2" if v2_enabled() else "v1", "tools": {"coordinator": tool_catalog("coordinator"), "doctor": tool_catalog("doctor")}}


@router.get("/users")
def users(role: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    q = select(User).order_by(User.id)
    if role:
        q = q.where(User.role == role)
    return [{"id": u.id, "role": u.role, "name": u.name} for u in db.scalars(q).all()]


def _cmd(c: SavedCommand) -> dict:
    from ..agent.commands import describe

    return {"id": c.id, "user_id": c.user_id, "role": c.role, "name": c.name, "kind": c.kind, "triggers": c.triggers, "description": describe(c), "shared": c.shared, "use_count": c.use_count, "last_used_at": c.last_used_at}


@router.get("/commands")
def list_commands(user_id: int, db: Session = Depends(get_db)) -> list[dict]:
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "User not found")
    rows = db.scalars(select(SavedCommand).where(SavedCommand.enabled.is_(True), SavedCommand.role == u.role, or_(SavedCommand.user_id == u.id, SavedCommand.shared.is_(True))).order_by(SavedCommand.id)).all()
    return [_cmd(c) for c in rows]


class CommandPatch(BaseModel):
    user_id: int
    shared: bool | None = None
    enabled: bool | None = None


@router.patch("/commands/{command_id}")
def patch_command(command_id: int, body: CommandPatch, db: Session = Depends(get_db)) -> dict:
    c = db.get(SavedCommand, command_id)
    if c is None or c.user_id != body.user_id:
        raise HTTPException(404, "Command not found")
    if body.shared is not None:
        c.shared = body.shared
    if body.enabled is not None:
        c.enabled = body.enabled
    db.commit()
    return _cmd(c)


@router.get("/agent/traces")
def traces(turn_id: int | None = None, limit: int = 20, db: Session = Depends(get_db)) -> list[dict]:
    q = select(AgentTrace).order_by(AgentTrace.id.desc())
    if turn_id:
        q = q.where(AgentTrace.turn_id == turn_id)
    rows = db.scalars(q.limit(min(limit, 100))).all()
    return [
        {"id": t.id, "turn_id": t.turn_id, "role": t.role, "transcript": t.transcript, "reply": t.reply, "model": t.model, "outcome": t.outcome, "latency_ms": t.latency_ms, "tokens_in": t.tokens_in, "tokens_out": t.tokens_out, "steps": t.steps, "tool_calls": t.tool_calls, "created_at": t.created_at}
        for t in rows
    ]


@router.get("/agent/stats")
def stats(db: Session = Depends(get_db)) -> dict:
    """Agent activity for the dashboard: the last 200 turns."""
    rows = db.scalars(select(AgentTrace).order_by(AgentTrace.id.desc()).limit(200)).all()
    lat = sorted(t.latency_ms for t in rows if t.latency_ms)
    calls = [c for t in rows for c in (t.tool_calls or [])]
    return {
        "turns": len(rows),
        "p50_ms": lat[len(lat) // 2] if lat else None,
        "tool_calls": len(calls),
        "guarded": sum(1 for c in calls if c.get("status") == "confirmation_required" or (not c.get("ok") and c.get("error"))),
        "confirmed_in_code": sum(1 for t in rows if t.outcome == "deterministic"),
        "commands_run": sum(1 for t in rows if t.outcome == "command"),
        "tokens": sum((t.tokens_in or 0) + (t.tokens_out or 0) for t in rows),
    }
