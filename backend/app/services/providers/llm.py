"""LLM provider interface. The rule-based brain is the default; keyed providers are added behind the same methods."""

from __future__ import annotations

from typing import Protocol

from ...schemas import CoordinatorPlan, DoctorParse, ExtractedValue
from .rules import RuleBasedLLM


class LLMProvider(Protocol):
    name: str
    model: str

    def parse_coordinator(self, text: str, context: dict | None = None) -> CoordinatorPlan: ...

    def parse_doctor(self, text: str, ask_keys: list[str], awaiting_confirmation: bool, context: dict | None = None) -> DoctorParse: ...

    def extract_document(self, text: str, doc_type: str) -> list[ExtractedValue]: ...


_rules = RuleBasedLLM()


def get_llm() -> LLMProvider:
    return _rules
