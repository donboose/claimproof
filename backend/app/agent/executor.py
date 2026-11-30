"""The policy layer between the model and the database. The model can ask for anything; this decides what runs."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from ..models import AgentPending, SavedCommand, utcnow
from ..services.case_state import CaseStateError
from ..services.tools import ToolError, find_case_by_bed
from .core import REGISTRY, SENSITIVE, STAGED, WRITE, TurnCtx, digits_bed, named_in_utterance, patient_line

PENDING_TTL = timedelta(minutes=2)
MAX_RESULT_CHARS = 2400


def _err(msg: str) -> dict[str, Any]:
    return {"ok": False, "error": msg}


def _hash(name: str, args: dict[str, Any]) -> str:
    return hashlib.sha256((name + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)).encode()).hexdigest()


def waiting(ctx: TurnCtx) -> AgentPending | None:
    p = ctx.db.scalars(select(AgentPending).where(AgentPending.session_id == ctx.session.id, AgentPending.status == "waiting").order_by(AgentPending.id.desc())).first()
    if p is None:
        return None
    created = p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=utcnow().tzinfo)
    if utcnow() - created > PENDING_TTL:
        p.status = "expired"
        return None
    return p


def cancel_waiting(ctx: TurnCtx, status: str = "cancelled") -> None:
    for p in ctx.db.scalars(select(AgentPending).where(AgentPending.session_id == ctx.session.id, AgentPending.status == "waiting")).all():
        p.status = status


def _make_pending(ctx: TurnCtx, name: str, args: dict[str, Any], readback: str, case_id: int | None, then: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    cancel_waiting(ctx)
    args = {**args, "_transcript": ctx.transcript}  # the words the values were grounded in, for the replay after "yes"
    p = AgentPending(session_id=ctx.session.id, tool=name, args=args, args_hash=_hash(name, args), case_id=case_id, readback=readback, then_steps=then or [])
    ctx.db.add(p)
    ctx.db.flush()
    ctx.pending = p
    return {"ok": False, "status": "confirmation_required", "readback": readback, "next": "Ask the user exactly this question and stop. It happens only if they say yes."}


def run_call(ctx: TurnCtx, name: str, args: dict[str, Any], seen: set[str] | None = None, *, record: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    started = time.monotonic()
    res = _run_call(ctx, name, dict(args or {}), seen)
    if record is not None:
        record.append({"tool": name, "args": {k: v for k, v in (args or {}).items() if not k.startswith("_")}, "ok": bool(res.get("ok")), "status": res.get("status"), "error": res.get("error"), "result": json.dumps(res, ensure_ascii=False, default=str)[:600], "ms": int((time.monotonic() - started) * 1000)})
    ctx.corpus.append(json.dumps(res, ensure_ascii=False, default=str))
    return res


def _run_call(ctx: TurnCtx, name: str, args: dict[str, Any], seen: set[str] | None) -> dict[str, Any]:
    t = REGISTRY.get(name)
    if t is None:
        return _err(f"Unknown tool {name}.")
    if ctx.role not in t.roles:
        return _err(f"{name} is not allowed for the {ctx.role}.")  # permissions come from the login, never from what was said
    if "__invalid_json__" in args:
        return _err("Arguments were not valid JSON; call again with valid arguments.")
    if seen is not None:
        sig = _hash(name, args)
        if sig in seen:
            return _err("Duplicate call in this turn; use the earlier result.")
        seen.add(sig)

    writes = t.kind in (WRITE, SENSITIVE, STAGED)
    if writes and t.targets_patient:
        bed = digits_bed(args.get("bed")) or ctx.session.active_bed
        if bed:
            args["bed"] = bed
            case = find_case_by_bed(ctx.db, bed)
            target: Any = case.id if case else f"bed:{bed}"
            if ctx.write_case_id is not None and ctx.write_case_id != target and not ctx.confirmed:
                return _err("Only one patient can be changed per request. Finish this patient first, then ask about the other.")
            if not named_in_utterance(ctx, bed) and t.kind == WRITE:
                # A patient found by description: say who before changing anything.
                verb = t.description.split(".")[0].rstrip()
                verb = verb[0].lower() + verb[1:]
                return _make_pending(ctx, name, args, f"Just to be sure, that's {patient_line(ctx, bed)}. Shall I {verb}?", case.id if case else None)

    if writes and ctx.pending is not None and not ctx.confirmed:
        return _err("A confirmation question is already waiting for the user. Ask it and stop.")

    if t.kind == SENSITIVE and not ctx.confirmed:
        try:
            readback = t.prepare(ctx, args) if t.prepare else f"Shall I {name.replace('_', ' ')}?"
        except (ToolError, CaseStateError) as exc:
            return _err(str(exc))
        bed = digits_bed(args.get("bed"))
        case = find_case_by_bed(ctx.db, bed) if bed else None
        return _make_pending(ctx, name, args, readback, case.id if case else None)

    if writes and not ctx.confirmed:
        cancel_waiting(ctx)  # a new instruction replaces an unanswered confirmation
    try:
        res = t.fn(ctx, args)
    except (ToolError, CaseStateError) as exc:
        return _err(str(exc))
    if writes and res.get("ok") and t.targets_patient:
        bed = digits_bed(args.get("bed")) or ctx.session.active_bed
        case = find_case_by_bed(ctx.db, bed) if bed else None
        ctx.write_case_id = case.id if case else ctx.write_case_id
    return _trim(res)


def _trim(res: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(res, ensure_ascii=False, default=str)
    if len(text) <= MAX_RESULT_CHARS:
        return res
    out = dict(res)
    for key in ("admitted", "fields", "passages", "entries", "questions", "cases", "followups"):
        if isinstance(out.get(key), list):
            while len(json.dumps(out, ensure_ascii=False, default=str)) > MAX_RESULT_CHARS and len(out[key]) > 1:
                out[key] = out[key][:-1]
                out["truncated"] = True
    return out


def execute_pending(ctx: TurnCtx, p: AgentPending, record: list[dict[str, Any]]) -> dict[str, Any]:
    """The user's deterministic yes: run exactly the stored call (re-checked), then any remaining routine steps."""
    p.status = "done"
    ctx.confirmed = True
    t = REGISTRY.get(p.tool)
    if t is None:
        return _err("That request has expired.")
    args = dict(p.args)
    original = str(args.pop("_transcript", ""))
    ctx.transcript = f"{original} {ctx.transcript}".strip()
    started = time.monotonic()
    try:
        if t.prepare:
            t.prepare(ctx, args)  # state may have changed since the question: re-validate
        res = _trim(t.fn(ctx, args))
    except (ToolError, CaseStateError) as exc:
        res = _err(str(exc))
    record.append({"tool": p.tool, "args": {k: v for k, v in args.items() if not k.startswith("_")}, "ok": bool(res.get("ok")), "confirmed": True, "result": json.dumps(res, ensure_ascii=False, default=str)[:600], "ms": int((time.monotonic() - started) * 1000)})
    ctx.corpus.append(json.dumps(res, ensure_ascii=False, default=str))
    if res.get("ok") and p.then_steps:
        ctx.confirmed = False
        ctx.from_command = True
        _run_steps(ctx, p.then_steps, record)
    return res


def _run_steps(ctx: TurnCtx, steps: list[dict[str, Any]], record: list[dict[str, Any]]) -> bool:
    for i, step in enumerate(steps):
        res = run_call(ctx, step["tool"], dict(step.get("args") or {}), None, record=record)
        if res.get("status") == "confirmation_required" and ctx.pending is not None:
            ctx.pending.then_steps = steps[i + 1:]
            ctx.says.append(res["readback"])
            return False
        if not res.get("ok"):
            ctx.says.append(f"I stopped at '{step['tool'].replace('_', ' ')}': {res.get('error', 'it failed')}")
            return False
    return True


def run_routine(ctx: TurnCtx, cmd: SavedCommand, params: dict[str, str], record: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if "bed" in (cmd.params or []) and not params.get("bed"):
        return _err(f"'{cmd.name}' needs a bed number.")
    steps = [{"tool": s["tool"], "args": {k: (params.get("bed", "") if v == "{bed}" else v) for k, v in (s.get("args") or {}).items()}} for s in cmd.steps]
    ctx.from_command = True
    cmd.use_count = (cmd.use_count or 0) + 1
    cmd.last_used_at = utcnow()
    finished = _run_steps(ctx, steps, record if record is not None else [])
    return {"ok": finished, "say": " ".join(ctx.says), "routine": cmd.name}
