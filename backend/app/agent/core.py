"""Tool registry and per-turn context. Tools are small, typed and return compact JSON; the executor decides whether they may run."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Admission, AgentPending, AgentSession, Case, ConversationTurn, User
from ..requirements import FIELD_CATALOG, spoken_label
from ..seed.patients import BY_BED
from ..services import nlu
from ..services.tools import ToolError, find_case_by_bed

READ, WRITE, SENSITIVE, STAGED = "read", "write", "sensitive", "staged"

STATUS_WORDS = {
    "doctor_confirmed": "confirmed by the doctor",
    "extracted_unverified": "from documents, not yet doctor-confirmed",
    "stated_unverified": "stated by the coordinator, not yet doctor-confirmed",
    "disputed": "disputed",
    "missing": "not recorded",
}


@dataclass
class TurnCtx:
    db: Session
    session: AgentSession
    user: User
    role: str
    transcript: str
    lang: str
    turn: ConversationTurn
    start_active_bed: str | None = None
    write_case_id: int | None = None
    corpus: list[str] = field(default_factory=list)  # every tool result this turn: what a final answer may state
    changed: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    pending: AgentPending | None = None  # a sensitive call waiting for a yes, created this turn
    staged_readback: str | None = None  # a doctor readback waiting for a yes, created this turn
    confirmed: bool = False  # True only while executing a pending action after a deterministic yes
    from_command: bool = False  # steps of a saved routine (the user named the bed when invoking it)
    says: list[str] = field(default_factory=list)  # deterministic sentences from tool results (used for routines and fallbacks)

    @property
    def user_name(self) -> str:
        return self.user.name


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    roles: tuple[str, ...]
    kind: str
    fn: Callable[[TurnCtx, dict[str, Any]], dict[str, Any]]
    prepare: Callable[[TurnCtx, dict[str, Any]], str] | None = None  # sensitive: validate and return the readback
    targets_patient: bool = True

    def spec(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, params: dict[str, Any] | None = None, *, roles: tuple[str, ...] = ("coordinator", "doctor"), kind: str = READ, required: list[str] | None = None, prepare=None, targets_patient: bool = True):
    def deco(fn):
        REGISTRY[name] = Tool(
            name=name,
            description=description,
            parameters={"type": "object", "properties": params or {}, "required": required or []},
            roles=roles,
            kind=kind,
            fn=fn,
            prepare=prepare,
            targets_patient=targets_patient,
        )
        return fn

    return deco


def tools_for(role: str) -> list[Tool]:
    return [t for t in REGISTRY.values() if role in t.roles]


# ---------------------------------------------------------------- shared schema pieces

BED = {"type": "string", "description": "Bed number, digits only. Omit to use the active patient."}
VALUES = {
    "type": "array",
    "description": "Values stated in the user's own words this turn.",
    "items": {
        "type": "object",
        "properties": {
            "key": {"type": "string", "enum": sorted(FIELD_CATALOG), "description": "Case field key"},
            "value": {"type": "string", "description": "Normalized value in English (amounts as plain rupees, stay in days)"},
            "evidence": {"type": "string", "description": "The exact words from the user's utterance that state this value, copied verbatim"},
        },
        "required": ["key", "value", "evidence"],
    },
}
KEYS = {"type": "array", "items": {"type": "string", "enum": sorted(FIELD_CATALOG)}}


# ---------------------------------------------------------------- patient resolution


def digits_bed(value: Any) -> str | None:
    if value is None:
        return None
    d = re.sub(r"\D", "", nlu.words_to_digits(str(value)))
    return d if 1 <= len(d) <= 4 else None


def admission(db: Session, bed: str) -> Admission | None:
    return db.scalars(select(Admission).where(Admission.bed_number == bed, Admission.active.is_(True)).order_by(Admission.id.desc())).first()


def resolve(ctx: TurnCtx, bed: Any, *, activate: bool = True) -> tuple[str, Case | None]:
    """Bed number (or the active patient) -> (bed, case or None). Unknown beds are refused."""
    b = digits_bed(bed) or ctx.session.active_bed
    if not b:
        raise ToolError("Which patient? Give the bed number, or call search_patients with what the user said.")
    case = find_case_by_bed(ctx.db, b)
    if case is None and admission(ctx.db, b) is None:
        raise ToolError(f"Bed {b} is not in the admission register.")
    if activate:
        ctx.session.active_bed = b
        ctx.session.active_case_id = case.id if case else None
    return b, case


def need_case(ctx: TurnCtx, bed: Any) -> Case:
    b, case = resolve(ctx, bed)
    if case is None:
        raise ToolError(f"Bed {b} has no cashless case yet. Ask the user whether to create one (create_case).")
    return case


def patient_line(ctx: TurnCtx, bed: str) -> str:
    adm = admission(ctx.db, bed)
    his = BY_BED.get(bed)
    case = find_case_by_bed(ctx.db, bed)
    dx = case.field("provisional_diagnosis").value if case and case.field("provisional_diagnosis") and case.field("provisional_diagnosis").value else (his.diagnosis if his else "")  # type: ignore[union-attr]
    dx = re.sub(r"^\?\s*", "", dx or "").replace(" (provisional)", "")
    name = adm.patient_name if adm else (case.patient_name if case else "unknown")
    return f"bed {bed}, {name}" + (f", {dx}" if dx else "")


def field_view(f) -> dict[str, Any]:
    ref = f.source_ref or {}
    return {
        "key": f.key,
        "label": spoken_label(f.key),
        "value": f.value,
        "status": STATUS_WORDS.get(f.verification_status, f.verification_status),
        "source": f.source_type or "",
        "document": ref.get("document_name"),
        "snippet": (ref.get("snippet") or "")[:140],
        "confirmed_by": f.confirmed_by,
    }


def named_in_utterance(ctx: TurnCtx, bed: str) -> bool:
    """The user identified this patient themselves: bed number or a name said this turn, the active patient, or a pick from the last list."""
    text = nlu.words_to_digits(ctx.transcript)
    if re.search(rf"(?<!\d){re.escape(bed)}(?!\d)", re.sub(r"(?<=\d)[\s-](?=\d)", "", text)):
        return True
    if ctx.start_active_bed == bed or ctx.from_command or ctx.confirmed:
        return True
    adm = admission(ctx.db, bed)
    if adm and any(len(part) >= 3 and re.search(rf"\b{re.escape(part)}\b", ctx.transcript, re.I) for part in adm.patient_name.split()):
        return True
    return bed in (ctx.session.last_candidates or []) and len(ctx.transcript.split()) <= 6
