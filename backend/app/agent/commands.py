"""Saved commands: shortcuts (one instruction) and routines (tool steps with a bed parameter), per user, optionally shared.

Every step runs through the same executor and guardrails; a sensitive step still stops for a spoken yes.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import or_, select

from ..models import AgentTrace, SavedCommand, utcnow
from ..services import nlu
from ..services.tools import ToolError
from .core import REGISTRY, SENSITIVE, TurnCtx, digits_bed, tool

# Commands that would bypass a per-case decision are refused outright.
_FORBIDDEN = re.compile(r"\b(?:approve|confirm|generate)\b.*\b(?:all|every|everything|sab|saare|sabhi)\b|\b(?:all|every|sab|saare)\b.*\b(?:approve|confirm|generate)\b", re.I)
_SKIP_IN_ROUTINES = {"search_patients", "save_command", "run_command", "list_commands", "delete_command", "share_command"}


def visible(ctx: TurnCtx) -> list[SavedCommand]:
    q = select(SavedCommand).where(SavedCommand.enabled.is_(True), SavedCommand.role == ctx.role, or_(SavedCommand.user_id == ctx.user.id, SavedCommand.shared.is_(True)))
    return list(ctx.db.scalars(q.order_by(SavedCommand.id)).all())


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s{}]", " ", nlu.words_to_digits(text.lower()))).strip()


def match(ctx: TurnCtx, text: str) -> tuple[SavedCommand, dict[str, str]] | None:
    """Deterministic trigger match: exact (with a {bed} slot) or close enough for a parameterless trigger."""
    said = _norm(text)
    best: tuple[float, SavedCommand, dict[str, str]] | None = None
    for cmd in visible(ctx):
        for trig in cmd.triggers or [cmd.name]:
            t = _norm(trig)
            if "{bed}" in t:
                pattern = "^" + re.escape(t).replace(r"\{bed\}", r"(?:bed\s*)?(?P<bed>[\d\s]{1,9})") + "$"
                m = re.match(pattern, said)
                if m and digits_bed(m.group("bed")):
                    return cmd, {"bed": digits_bed(m.group("bed")) or ""}
                continue
            ratio = SequenceMatcher(None, said, t).ratio()
            if ratio >= 0.88 and (best is None or ratio > best[0]):
                best = (ratio, cmd, {})
    return (best[1], best[2]) if best else None


def describe(cmd: SavedCommand) -> str:
    if cmd.kind == "shortcut":
        return f"'{cmd.name}': {cmd.instruction}"
    steps = ", then ".join(REGISTRY[s["tool"]].description.split(".")[0].lower() if s["tool"] in REGISTRY else s["tool"] for s in cmd.steps)
    return f"'{cmd.name}'" + (" with a bed number" if "bed" in (cmd.params or []) else "") + f": {steps}"


def _template(steps: list[dict[str, Any]], bed: str | None) -> tuple[list[dict[str, Any]], list[str]]:
    out, params = [], []
    for s in steps:
        args = dict(s.get("args") or {})
        if bed and digits_bed(args.get("bed")) == bed:
            args["bed"] = "{bed}"
            params = ["bed"]
        elif "bed" not in args and REGISTRY[s["tool"]].targets_patient:
            args["bed"] = "{bed}"
            params = ["bed"]
        for k in ("values", "evidence", "text", "query_text", "value", "key"):
            args.pop(k, None)  # spoken values are never replayed: they belong to the turn they were said in
        required = [r for r in REGISTRY[s["tool"]].parameters.get("required", []) if r != "bed"]
        if any(r not in args for r in required):
            continue  # a step that needs words said at the time can't be replayed
        out.append({"tool": s["tool"], "args": args})
    return out, params


def _prepare_save(ctx: TurnCtx, a: dict[str, Any]) -> str:
    name = str(a.get("name", "")).strip()
    if not name:
        raise ToolError("The command needs a name.")
    if _FORBIDDEN.search(name) or _FORBIDDEN.search(str(a.get("instruction", ""))):
        raise ToolError("Commands that approve, confirm or generate for everything at once are not allowed; each case needs its own yes.")
    if any(c.name.lower() == name.lower() and c.user_id == ctx.user.id for c in visible(ctx)):
        raise ToolError(f"You already have a command called '{name}'. Delete it first or pick another name.")
    if a.get("instruction"):
        a["instruction"] = str(a["instruction"]).strip().rstrip(".?!")
        return f"Save the shortcut '{name}': {a['instruction']}?"
    steps, params = (a["_steps"], a.get("_params") or []) if a.get("_steps") else _steps_from_last_turn(ctx)  # on the yes, keep what was read back
    if not steps:
        raise ToolError("There is nothing in your previous request to save. Say what the command should do instead (instruction).")
    a["_steps"], a["_params"] = steps, params
    fake = SavedCommand(name=name, kind="routine", steps=steps, params=params, instruction="")
    return f"Save the command {describe(fake)}? Say it as '{name}" + (" bed 204'" if params else "'") + " to run it."


def _steps_from_last_turn(ctx: TurnCtx) -> tuple[list[dict[str, Any]], list[str]]:
    recent = ctx.db.scalars(select(AgentTrace).where(AgentTrace.session_id == ctx.session.id, AgentTrace.turn_id != ctx.turn.id).order_by(AgentTrace.id.desc()).limit(3)).all()
    # The most recent request that did something (skipping the user's own "save that" turns).
    last = next((t for t in recent if any(c.get("ok") and c["tool"] in REGISTRY and REGISTRY[c["tool"]].kind != "read" and c["tool"] not in _SKIP_IN_ROUTINES for c in t.tool_calls)), None)
    if last is None:
        return [], []
    calls = [c for c in last.tool_calls if c.get("ok") and c["tool"] in REGISTRY and c["tool"] not in _SKIP_IN_ROUTINES and REGISTRY[c["tool"]].kind != "read" or (c.get("ok") and c["tool"] in ("get_patient", "get_readiness"))]
    seen, steps = set(), []
    for c in calls:
        key = c["tool"]
        if key in seen:
            continue
        seen.add(key)
        steps.append({"tool": c["tool"], "args": c.get("args") or {}})
    bed = next((digits_bed(c.get("args", {}).get("bed")) for c in calls if c.get("args", {}).get("bed")), None) or ctx.session.active_bed
    return _template(steps, bed)


@tool(
    "save_command",
    "Save a named command for this user. Either an instruction shortcut ('my usual' = 'list pending cases with what is missing'), or, without instruction, the actions of the user's previous request as a routine with a bed parameter. Needs the user's yes.",
    {"name": {"type": "string"}, "instruction": {"type": "string", "description": "For a shortcut: what the command should do, in words"}, "triggers": {"type": "array", "items": {"type": "string"}}},
    kind=SENSITIVE,
    required=["name"],
    prepare=_prepare_save,
    targets_patient=False,
)
def save_command(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    name = str(a["name"]).strip()
    if a.get("instruction"):
        cmd = SavedCommand(user_id=ctx.user.id, role=ctx.role, name=name, kind="shortcut", instruction=str(a["instruction"]), triggers=list(dict.fromkeys([name, *(a.get("triggers") or [])])))
    else:
        steps, params = a.get("_steps") or _steps_from_last_turn(ctx)[0], a.get("_params") or []
        triggers = [name + (" {bed}" if params else ""), *(a.get("triggers") or [])]
        cmd = SavedCommand(user_id=ctx.user.id, role=ctx.role, name=name, kind="routine", steps=steps, params=params, triggers=triggers)
    ctx.db.add(cmd)
    ctx.db.flush()
    say = f"Saved. Say '{name}" + (" bed' and the number" if cmd.params else "'") + " to run it."
    ctx.says.append(say)
    return {"ok": True, "say": say, "command": describe(cmd)}


@tool("list_commands", "The user's saved commands (and shared ones).", targets_patient=False)
def list_commands(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "commands": [describe(c) + (" (shared)" if c.shared else "") for c in visible(ctx)]}


@tool("delete_command", "Delete one of the user's saved commands.", {"name": {"type": "string"}}, kind="write", required=["name"], targets_patient=False)
def delete_command(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    cmd = _find_own(ctx, str(a.get("name", "")))
    cmd.enabled = False
    say = f"Deleted the command '{cmd.name}'."
    ctx.says.append(say)
    return {"ok": True, "say": say}


@tool("share_command", "Share one of the user's commands with everyone at the desk (or stop sharing).", {"name": {"type": "string"}, "shared": {"type": "boolean"}}, kind="write", required=["name"], targets_patient=False)
def share_command(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    cmd = _find_own(ctx, str(a.get("name", "")))
    cmd.shared = bool(a.get("shared", True))
    say = f"'{cmd.name}' is now {'shared with the desk' if cmd.shared else 'only yours'}."
    ctx.says.append(say)
    return {"ok": True, "say": say}


def _find_own(ctx: TurnCtx, name: str) -> SavedCommand:
    own = [c for c in visible(ctx) if c.user_id == ctx.user.id]
    best = max(own, key=lambda c: SequenceMatcher(None, c.name.lower(), name.lower()).ratio(), default=None)
    if best is None or SequenceMatcher(None, best.name.lower(), name.lower()).ratio() < 0.6:
        raise ToolError(f"You have no command called '{name}'.")
    return best


@tool("run_command", "Run one of the user's saved commands by name (with a bed number if it takes one).", {"name": {"type": "string"}, "bed": {"type": "string"}}, kind="write", required=["name"], targets_patient=False)
def run_command_tool(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    cmd = next((c for c in visible(ctx) if c.name.lower() == str(a.get("name", "")).lower()), None) or _find_own(ctx, str(a.get("name", "")))
    if cmd.kind == "shortcut":
        return {"ok": True, "instruction": cmd.instruction, "next": "Carry out this instruction now with the other tools."}
    from .executor import run_routine

    return run_routine(ctx, cmd, {"bed": digits_bed(a.get("bed")) or ctx.session.active_bed or ""})


def suggestion(ctx: TurnCtx) -> str | None:
    """Offer once to save a sequence of actions the user has repeated three times this week."""
    since = utcnow() - timedelta(days=7)
    traces = ctx.db.scalars(select(AgentTrace).where(AgentTrace.session_id == ctx.session.id, AgentTrace.created_at >= since)).all()
    sigs = Counter()
    for t in traces:
        names = tuple(dict.fromkeys(c["tool"] for c in t.tool_calls if c.get("ok") and c["tool"] in REGISTRY and REGISTRY[c["tool"]].kind in ("write", "sensitive") and c["tool"] not in _SKIP_IN_ROUTINES))
        if len(names) >= 2:
            sigs[names] += 1
    if not sigs:
        return None
    sig, n = sigs.most_common(1)[0]
    already = {tuple(s["tool"] for s in c.steps) for c in visible(ctx)}
    marker = "|".join(sig)
    if n < 3 or sig in already or marker in (ctx.session.summary or ""):
        return None
    ctx.session.summary = (ctx.session.summary or "") + f"\n[suggested:{marker}]"
    nice = ", then ".join(s.replace("_", " ") for s in sig)
    return f"You've done this {n} times this week: {nice}. Say 'save that as' and a name to make it a command."
