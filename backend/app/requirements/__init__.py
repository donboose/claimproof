"""Canonical field catalog plus loader for mock insurer/TPA requirement formats."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).parent


@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    category: str  # patient | clinical | admin

    @property
    def requires_doctor_confirmation(self) -> bool:
        return self.category == "clinical"


FIELD_CATALOG: dict[str, FieldDef] = {
    f.key: f
    for f in [
        FieldDef("patient_name", "Patient name", "patient"),
        FieldDef("age", "Age", "patient"),
        FieldDef("gender", "Gender", "patient"),
        FieldDef("bed_number", "Bed number", "patient"),
        FieldDef("policy_number", "Policy number", "patient"),
        FieldDef("insurer_name", "Insurer / TPA", "patient"),
        FieldDef("admission_date", "Admission date", "patient"),
        FieldDef("treating_doctor", "Treating doctor", "clinical"),
        FieldDef("presenting_symptoms", "Presenting symptoms", "clinical"),
        FieldDef("symptom_duration", "Symptom duration", "clinical"),
        FieldDef("clinical_findings", "Clinical findings", "clinical"),
        FieldDef("past_history", "Past history", "clinical"),
        FieldDef("provisional_diagnosis", "Provisional diagnosis", "clinical"),
        FieldDef("icd10_code", "ICD-10 code", "clinical"),
        FieldDef("investigations_done", "Investigations done", "clinical"),
        FieldDef("investigation_findings", "Investigation findings", "clinical"),
        FieldDef("lab_findings", "Laboratory findings (CBC)", "clinical"),
        FieldDef("proposed_treatment", "Proposed treatment", "clinical"),
        FieldDef("procedure_name", "Procedure name", "clinical"),
        FieldDef("medical_justification", "Medical justification", "clinical"),
        FieldDef("expected_length_of_stay_days", "Expected stay (days)", "admin"),
        FieldDef("room_category", "Room category", "admin"),
        FieldDef("estimated_cost_total", "Estimated cost (total)", "admin"),
        FieldDef("estimated_cost_breakdown", "Cost breakdown", "admin"),
    ]
}

def spoken_label(key: str) -> str:
    """Plain-language field name for speech (form labels stay on the form and in the field table)."""
    fdef = FIELD_CATALOG.get(key)
    return fdef.label.lower() if fdef else key.replace("_", " ")


CATEGORY_ORDER = ["patient", "clinical", "admin"]
CATEGORY_LABELS = {"patient": "Patient & policy", "clinical": "Clinical", "admin": "Stay & cost"}


@dataclass(frozen=True)
class RequiredField:
    key: str
    label: str
    section: str
    mandatory: bool


@dataclass(frozen=True)
class RequiredDocument:
    id: str
    label: str
    doc_types: tuple[str, ...]
    keywords: tuple[str, ...]
    mandatory: bool
    applies_when_diagnosis: tuple[str, ...] = ()

    def applies_to(self, diagnosis: str | None) -> bool:
        if not self.applies_when_diagnosis:
            return True
        low = (diagnosis or "").lower()
        return not low or any(k in low for k in self.applies_when_diagnosis)


@dataclass(frozen=True)
class InsurerFormat:
    id: str
    name: str
    kind: str
    aliases: tuple[str, ...]
    policy_prefixes: tuple[str, ...]
    form_title: str
    disclaimer: str
    required_fields: tuple[RequiredField, ...]
    required_documents: tuple[RequiredDocument, ...]

    def field_spec(self, key: str) -> RequiredField | None:
        return next((f for f in self.required_fields if f.key == key), None)

    @property
    def sections(self) -> list[str]:
        seen: list[str] = []
        for f in self.required_fields:
            if f.section not in seen:
                seen.append(f.section)
        return seen


def _load(path: Path) -> InsurerFormat:
    raw = json.loads(path.read_text(encoding="utf-8"))
    fields = tuple(RequiredField(**f) for f in raw["required_fields"])
    unknown = [f.key for f in fields if f.key not in FIELD_CATALOG]
    if unknown:
        raise ValueError(f"{path.name}: unknown field keys {unknown}")
    docs = tuple(
        RequiredDocument(
            d["id"], d["label"], tuple(d["doc_types"]), tuple(d.get("keywords", [])), d["mandatory"], tuple(d.get("applies_when_diagnosis", []))
        )
        for d in raw["required_documents"]
    )
    return InsurerFormat(
        id=raw["id"],
        name=raw["name"],
        kind=raw["kind"],
        aliases=tuple(raw.get("aliases", [])),
        policy_prefixes=tuple(raw.get("policy_prefixes", [])),
        form_title=raw["form_title"],
        disclaimer=raw["disclaimer"],
        required_fields=fields,
        required_documents=docs,
    )


@lru_cache
def all_formats() -> dict[str, InsurerFormat]:
    return {fmt.id: fmt for fmt in (_load(p) for p in sorted(_DIR.glob("*.json")))}


def get_format(insurer_id: str | None) -> InsurerFormat | None:
    return all_formats().get(insurer_id or "")


def match_insurer(text: str) -> InsurerFormat | None:
    """Find a mock insurer format mentioned in free text (by alias)."""
    low = text.lower()
    best: tuple[int, InsurerFormat] | None = None
    for fmt in all_formats().values():
        for alias in fmt.aliases:
            if alias in low and (best is None or len(alias) > best[0]):
                best = (len(alias), fmt)
    return best[1] if best else None
