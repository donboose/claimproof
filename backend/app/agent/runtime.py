"""One agent turn: deterministic yes/no and saved commands first, then the model-with-tools loop, then answer checks.

The order matters for safety: a confirmation is decided by code from the user's own words before any model sees them.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from sqlalchemy import select

from ..config import get_settings
from ..models import AgentSession, AgentTrace, Case, ConversationTurn, DoctorQuestion, User
from ..schemas import AgentReply
from ..services import case_state, nlu
from ..services.providers.llm import FORCE_RULES
from . import commands as cmds
from . import tools_desk, tools_doctor  # noqa: F401  (registers the tools)
from .core import REGISTRY, TurnCtx, tools_for
from .executor import cancel_waiting, execute_pending, run_call, run_routine, waiting
from .llm import ChatResult, build_tool_chats
from .prompts import context_block, history, system_prompt

log = logging.getLogger("claimproof.agent")

MAX_STEPS = 6
MAX_CALLS = 10
_HEDGE = re.compile(r"\b(?:but|lekin|par|magar|except|instead|actually|not|nahi|nahin|change|galat)\b|[0-9०-९]", re.I)
_SCREEN = re.compile(r"\b(?:click|tap|upload|button|drag|drop the|on the screen)\b", re.I)


# ---------------------------------------------------------------- users and sessions


def default_user(db, role: str, user_id: int | None = None) -> User:
    if user_id:
        u = db.get(User, user_id)
        if u is not None and u.role == role:
            return u
    u = db.scalars(select(User).where(User.role == role).order_by(User.id)).first()
    if u is None:
        u = User(role=role, name="Insurance desk" if role == "coordinator" else "Doctor")
        db.add(u)
        db.flush()
    return u


def get_session(db, user: User) -> AgentSession:
    s = db.scalars(select(AgentSession).where(AgentSession.user_id == user.id, AgentSession.role == user.role).order_by(AgentSession.id.desc())).first()
    if s is None:
        s = AgentSession(user_id=user.id, role=user.role, last_candidates=[], summary="")
        db.add(s)
        db.flush()
    return s


def plain_yes(text: str) -> bool:
    """A clear, unqualified yes: short, no numbers, no 'but' / 'not' / correction words."""
    return nlu.yes_no(text) == "yes" and len(text.split()) <= 6 and not _HEDGE.search(text)


def plain_no(text: str) -> bool:
    return nlu.yes_no(text) == "no" and len(text.split()) <= 4 and not re.search(r"[0-9०-९]", text)


# ---------------------------------------------------------------- answer checks


def _norm_num(s: str) -> str:
    return s.translate(str.maketrans("०१२३४५६७८९", "0123456789")).replace(",", "")


def unbacked(text: str, evidence: str) -> list[str]:
    """Numbers and codes in the reply that appear in no tool result, context or user words this turn."""
    ev = _norm_num(nlu.words_to_digits(evidence))
    ev_compact = re.sub(r"[\s\-/]", "", ev).upper()
    out = []
    for tok in re.findall(r"[0-9०-९][0-9०-९,]*(?:\.[0-9]+)?", text):
        n = _norm_num(tok).rstrip(".")
        if len(n.replace(".", "")) >= 2 and n not in ev and n not in ev_compact:
            out.append(tok)
    for code in re.findall(r"\b[A-Z]{2,}(?:-[A-Z0-9]+){2,}\b", text):
        if re.sub(r"[\s\-/]", "", code).upper() not in ev_compact:
            out.append(code)
    return out


def problems(text: str, evidence: str) -> list[str]:
    out = []
    bad = unbacked(text, evidence)
    if bad:
        out.append("These values are not in any tool result this turn: " + ", ".join(bad) + ". Use only values from tool results.")
    if _SCREEN.search(text):
        out.append("Do not tell the user to click, tap, upload or use the screen: everything works by voice.")
    return out


# ---------------------------------------------------------------- the turn


def run_turn(db, *, role: str, text: str, user_id: int | None = None, case_id: int | None = None, language: str = "auto") -> AgentReply:
    started = time.monotonic()
    text = text.strip()
    user = default_user(db, role, user_id)
    session = get_session(db, user)
    if case_id and case_id != session.active_case_id:
        picked = db.get(Case, case_id)  # the user selected a case on screen
        if picked is not None:
            session.active_case_id, session.active_bed = picked.id, picked.bed_number
    lang = nlu.detect_language(text) if language == "auto" else language
    turn = ConversationTurn(case_id=session.active_case_id, channel=role, speaker="coordinator" if role == "coordinator" else user.name, language_detected=lang, transcript=text)
    db.add(turn)
    db.flush()
    ctx = TurnCtx(db=db, session=session, user=user, role=role, transcript=text, lang=lang, turn=turn, start_active_bed=session.active_bed)
    record: list[dict[str, Any]] = []
    steps: list[dict[str, Any]] = []
    trace = AgentTrace(session_id=session.id, turn_id=turn.id, role=role, transcript=text)
    reply, outcome, awaiting, model_name = "", "ok", False, ""
    tokens = [0, 0]

    pending = waiting(ctx)
    staged_q = _staged_question(ctx) if role == "doctor" else None
    if pending is not None and plain_yes(text):
        res = execute_pending(ctx, pending, record)
        reply = " ".join(ctx.says) if res.get("ok") else f"I couldn't do that: {res.get('error')}"
        if ctx.pending is not None:
            awaiting = True
        outcome = "deterministic"
    elif pending is not None and plain_no(text):
        pending.status = "cancelled"
        reply = "Okay, cancelled. Nothing was changed." if lang != "hi" else "ठीक है, रद्द कर दिया। कुछ नहीं बदला।"
        outcome = "deterministic"
    elif staged_q is not None and plain_yes(text):
        reply, awaiting = _doctor_confirm(ctx, staged_q, record)
        outcome = "deterministic"
    elif staged_q is not None and plain_no(text):
        staged_q.status = "pending" if staged_q.purpose == "collect" else "superseded"
        staged_q.proposed_values, staged_q.readback_text = {}, None
        reply = "Okay, nothing saved. Tell me the correct details." if lang != "hi" else "ठीक है, कुछ सेव नहीं हुआ। सही जानकारी बताइए।"
        outcome = "deterministic"
    else:
        hit = cmds.match(ctx, text)
        if hit is not None and hit[0].kind == "routine":
            res = run_routine(ctx, hit[0], hit[1], record)
            reply = res.get("say") or res.get("error") or "Done."
            awaiting = ctx.pending is not None
            outcome = "command"
        else:
            instruction = None
            if hit is not None:
                hit[0].use_count = (hit[0].use_count or 0) + 1
                instruction = f"(Saved command '{hit[0].name}': {hit[0].instruction})"
            reply, outcome, awaiting, model_name = _model_loop(ctx, pending, instruction, record, steps, tokens, started)
            if outcome == "fallback":
                return _fallback(db, ctx, text, case_id, language, trace, record, started)

    if not awaiting and outcome != "deterministic":
        tip = cmds.suggestion(ctx)
        if tip:
            reply = f"{reply} {tip}".strip()
    reply = reply.strip() or ("Sorry, I didn't get that." if lang != "hi" else "माफ़ कीजिए, समझ नहीं आया।")
    awaiting = awaiting or ctx.pending is not None or ctx.staged_readback is not None or reply.rstrip().endswith("?")
    return _finish(db, ctx, trace, reply, outcome, awaiting, record, steps, tokens, model_name, started)


def _staged_question(ctx: TurnCtx) -> DoctorQuestion | None:
    if not ctx.session.active_question_id:
        return None
    q = ctx.db.get(DoctorQuestion, ctx.session.active_question_id)
    return q if q is not None and q.status == "answered_awaiting_confirmation" else None


def _doctor_confirm(ctx: TurnCtx, q: DoctorQuestion, record: list[dict[str, Any]]) -> tuple[str, bool]:
    """The doctor's own yes to the readback: the only way clinical values become doctor-confirmed."""
    from ..services.doctor_queue import _confirm

    case = ctx.db.get(Case, q.case_id)
    started = time.monotonic()
    out = _confirm(ctx.db, case, q, ctx.turn, ctx.lang)  # type: ignore[arg-type]
    record.append({"tool": "doctor_yes", "args": {"question_id": q.id}, "ok": True, "confirmed": True, "result": out.reply, "ms": int((time.monotonic() - started) * 1000)})
    ctx.changed.extend(list(q.proposed_values or {}) + list(q.confirm_keys or []))
    if out.question_id and out.question_id != q.id:
        ctx.session.active_question_id = out.question_id  # a follow-up question was queued
        return out.reply, True
    ctx.session.active_question_id = None
    return out.reply, False


def _model_loop(ctx, pending, instruction, record, steps, tokens, started) -> tuple[str, str, bool, str]:
    s = get_settings()
    deadline = started + s.agent_deadline_s
    tools = [t.spec() for t in tools_for(ctx.role)]
    command_names = [c.name + (" (+ bed)" if c.params else "") for c in cmds.visible(ctx)]
    ctx_text = context_block(ctx, pending.readback if pending else None, command_names)
    ctx.corpus.append(ctx_text)
    user_msg = f"{ctx_text}\n\n{'Coordinator' if ctx.role == 'coordinator' else 'Doctor'} said: {ctx.transcript}" + (f"\n{instruction}" if instruction else "")
    messages: list[dict[str, Any]] = history(ctx) + [{"role": "user", "content": user_msg}]
    for m in messages[:-1]:
        ctx.corpus.append(m["content"])
    system = system_prompt(ctx)
    seen: set[str] = set()
    calls = 0
    final: str | None = None
    chat_idx = 0
    model_name = ""
    regenerated = False
    for step in range(MAX_STEPS + 1):
        remaining = deadline - time.monotonic()
        if remaining < 1.0:
            return (" ".join(ctx.says) or "Sorry, that took too long. Please say it again."), "deadline", ctx.pending is not None, model_name
        res: ChatResult | None = None
        while res is None:
            chats = build_tool_chats(min(s.llm_timeout_s, remaining))
            if chat_idx >= len(chats):
                if not record:
                    return "", "fallback", False, model_name
                return (" ".join(ctx.says) or "Sorry, I lost the connection to the AI model midway. Please check the case and say it again."), "error", ctx.pending is not None, model_name
            chat = chats[chat_idx]
            model_name = chat.model
            t0 = time.monotonic()
            try:
                res = chat.chat(system, messages, tools if step < MAX_STEPS else [])
            except Exception as exc:  # noqa: BLE001 - any provider failure moves down the fallback ladder
                log.warning("agent model %s failed: %s", chat.model, exc)
                steps.append({"step": step, "model": chat.model, "error": str(exc)[:200], "ms": int((time.monotonic() - t0) * 1000)})
                chat_idx += 1
        tokens[0] += res.tokens_in
        tokens[1] += res.tokens_out
        steps.append({"step": step, "model": model_name, "content": res.content[:400], "tool_calls": [{"name": c.name, "args": c.arguments} for c in res.tool_calls], "ms": int((time.monotonic() - t0) * 1000)})
        if res.tool_calls:
            messages.append({"role": "assistant", "content": res.content, "tool_calls": res.tool_calls})
            for c in res.tool_calls:
                if calls >= MAX_CALLS:
                    out = {"ok": False, "error": "Too many tool calls in one turn; answer with what you have."}
                else:
                    calls += 1
                    out = run_call(ctx, c.name, c.arguments, seen, record=record)
                messages.append({"role": "tool", "id": c.id, "name": c.name, "content": json.dumps(out, ensure_ascii=False, default=str)})
            if ctx.pending is not None or ctx.staged_readback is not None:
                # A confirmation is waiting: the question is spoken exactly as code wrote it.
                lead = res.content.strip() if res.content and not _SCREEN.search(res.content) and not unbacked(res.content, "\n".join(ctx.corpus + [ctx.transcript])) else ""
                ask = ctx.pending.readback if ctx.pending is not None else ctx.staged_readback
                said = " ".join(x for x in ctx.says if x != ask)
                return " ".join(x for x in (said, lead, ask) if x).strip(), "ok", True, model_name
            continue
        final = res.content.strip()
        issues = problems(final, "\n".join(ctx.corpus + [ctx.transcript]))
        if issues and not regenerated:
            regenerated = True
            messages.append({"role": "assistant", "content": final})
            messages.append({"role": "user", "content": "Rewrite your reply. " + " ".join(issues)})
            continue
        if issues:
            log.warning("agent answer still failed checks: %s", issues)
            final = " ".join(ctx.says) or ("I couldn't verify that answer against the record, so I won't guess. Please ask again." if ctx.lang != "hi" else "मैं रिकॉर्ड से इसकी पुष्टि नहीं कर पाई, इसलिए अंदाज़ा नहीं लगाऊँगी। फिर से पूछिए।")
        break
    return final or " ".join(ctx.says), "ok", False, model_name


def _summary_line(ctx: TurnCtx, record: list[dict[str, Any]]) -> None:
    used = ", ".join(dict.fromkeys(r["tool"] for r in record if r.get("ok"))) or "no action"
    lines = [ln for ln in (ctx.session.summary or "").splitlines() if ln.strip()]
    lines.append(f"- {ctx.transcript[:80]} → {used}")
    keep = [ln for ln in lines if not ln.startswith("- ")] + [ln for ln in lines if ln.startswith("- ")][-14:]
    ctx.session.summary = "\n".join(keep)


def _finish(db, ctx: TurnCtx, trace: AgentTrace, reply: str, outcome: str, awaiting: bool, record, steps, tokens, model_name: str, started: float) -> AgentReply:
    turn = ctx.turn
    turn.agent_reply = reply
    turn.case_id = ctx.session.active_case_id
    if ctx.session.active_case_id:
        case = db.get(Case, ctx.session.active_case_id)
        if case is not None:
            case_state.refresh_status(db, case)
    trace.reply, trace.outcome, trace.model = reply, outcome, model_name
    trace.tool_calls, trace.steps = record, steps
    trace.tokens_in, trace.tokens_out = tokens
    trace.latency_ms = int((time.monotonic() - started) * 1000)
    db.add(trace)
    _summary_line(ctx, record)
    db.flush()
    case_state.emit(db, "conversation", case_id=turn.case_id, turn_id=turn.id)
    last_tool = next((r["tool"] for r in reversed(record) if r.get("ok") or r.get("status")), None)
    data = dict(ctx.data)
    data.update(trace_id=trace.id, agent="v2", outcome=outcome)
    if ctx.role == "doctor":
        data["question_id"] = ctx.session.active_question_id
    return AgentReply(
        reply=reply,
        speak=reply.replace("₹", "rupees "),
        language="hi-IN" if ctx.lang == "hi" else "en-IN",
        case_id=ctx.session.active_case_id,
        intent=last_tool or "conversation",
        turn_id=turn.id,
        awaiting_confirmation=awaiting,
        changed_fields=list(dict.fromkeys(ctx.changed)),
        data=data,
    )


def _fallback(db, ctx: TurnCtx, text: str, case_id: int | None, language: str, trace: AgentTrace, record, started: float) -> AgentReply:
    """No model reachable: basic commands through the v1 rules, and the agent says it is limited."""
    db.delete(ctx.turn)
    db.flush()
    token = FORCE_RULES.set(True)
    try:
        if ctx.role == "coordinator":
            from ..services.agent import handle_message

            out = handle_message(db, text, case_id=case_id or ctx.session.active_case_id, language=language)
        else:
            out = _doctor_fallback(db, ctx, text)
    finally:
        FORCE_RULES.reset(token)
    note = " (The AI model is unreachable right now, so I can only handle basic commands.)" if ctx.lang != "hi" else " (AI मॉडल अभी उपलब्ध नहीं है, इसलिए सिर्फ़ बुनियादी कमांड चलेंगी।)"
    out.reply += note
    out.speak += note
    out.data = {**out.data, "agent": "v1-fallback", "outcome": "fallback"}
    trace.turn_id, trace.reply, trace.outcome, trace.tool_calls = out.turn_id, out.reply, "fallback", record
    trace.latency_ms = int((time.monotonic() - started) * 1000)
    db.add(trace)
    if out.case_id:
        ctx.session.active_case_id = out.case_id
        c = db.get(Case, out.case_id)
        ctx.session.active_bed = c.bed_number if c else ctx.session.active_bed
    db.flush()
    return out


def _doctor_fallback(db, ctx: TurnCtx, text: str) -> AgentReply:
    from ..services.doctor_queue import record_answer

    qid = ctx.session.active_question_id
    q = db.get(DoctorQuestion, qid) if qid else None
    if q is None:
        qs = tools_doctor.my_questions(ctx)
        q = qs[0] if qs else None
    if q is None:
        turn = ConversationTurn(channel="doctor", speaker=ctx.user_name, language_detected=ctx.lang, transcript=text, agent_reply="No questions are waiting for you.")
        db.add(turn)
        db.flush()
        return AgentReply(reply=turn.agent_reply, speak=turn.agent_reply, language="en-IN", case_id=None, intent="doctor_fallback", turn_id=turn.id)
    ctx.session.active_question_id = q.id
    r = record_answer(db, q, text)
    turn_id = db.scalars(select(ConversationTurn.id).where(ConversationTurn.channel == "doctor").order_by(ConversationTurn.id.desc())).first() or 0
    return AgentReply(reply=r.reply, speak=r.speak, language=r.language, case_id=q.case_id, intent="doctor_fallback", turn_id=turn_id, awaiting_confirmation=r.status == "answered_awaiting_confirmation", data={"question_id": r.question_id})


def tool_catalog(role: str) -> list[dict[str, str]]:
    return [{"name": t.name, "kind": t.kind, "description": t.description} for t in REGISTRY.values() if role in t.roles]


def cancel(ctx: TurnCtx) -> None:
    cancel_waiting(ctx)
