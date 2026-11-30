"""Pydantic models: API payloads and the structured-output schemas the LLM providers must return."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Intent = Literal[
    "create_case",
    "provide_info",
    "check_status",
    "ask_doctor",
    "generate_package",
    "approve",
    "download_file",
    "tpa_query",
    "list_pending_cases",
    "list_doctor_followups",
    "mark_document_attached",
    "load_samples",
    "fetch_records",
    "find_patient",
    "answer_question",
    "yes",
    "no",
    "help",
    "unknown",
]


# ---------- structured outputs (LLM and rule-based brain both produce these) ----------

class StatedValue(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)  # LLMs often return 34 instead of "34"

    key: str = Field(description="Canonical case field key")
    value: str = Field(description="Normalized value, only if explicitly stated")
    snippet: str = Field(description="Exact words from the source text that state this value")


class CoordinatorPlan(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)

    intent: Intent
    bed_number: str | None = None
    patient_query: str | None = Field(default=None, description="How the coordinator described the patient when no bed number was given")
    candidate_beds: list[str] = Field(default_factory=list, description="Beds from the admitted-patient list that match patient_query")
    fields: list[StatedValue] = Field(default_factory=list)
    is_correction: bool = False
    tpa_query_text: str | None = None
    document_id: str | None = Field(default=None, description="Required-document id, for mark_document_attached")
    icd10_suggestion: str | None = None


class QAResult(BaseModel):
    """The model's answer to a question about a patient, from the patient's own facts only."""

    model_config = ConfigDict(coerce_numbers_to_str=True)

    found: bool = Field(description="True only if the facts answer the question")
    answer: str = Field(default="", description="One or two spoken sentences, in the language of the question")
    snippet: str | None = Field(default=None, description="Exact words copied from the facts that support the answer")
    keys: list[str] = Field(default_factory=list, description="Case field keys the question is about")


class DoctorParse(BaseModel):
    decision: Literal["answer", "yes", "no", "correction", "skip", "unclear"]
    values: list[StatedValue] = Field(default_factory=list)


class ExtractedValue(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)

    key: str
    value: str
    snippet: str


class ExtractionResult(BaseModel):
    values: list[ExtractedValue] = Field(default_factory=list)


# ---------- API ----------

class AgentMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    case_id: int | None = None
    user_id: int | None = None
    language: Literal["auto", "en", "hi"] = "auto"
    stt_language: str | None = None


class AgentReply(BaseModel):
    reply: str
    speak: str
    language: str
    case_id: int | None
    intent: str
    turn_id: int
    awaiting_confirmation: bool = False
    changed_fields: list[str] = Field(default_factory=list)
    data: dict[str, Any] = Field(default_factory=dict)


class DoctorAnswerIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    question_id: int | None = None
    language: Literal["auto", "en", "hi"] = "auto"


class DoctorReply(BaseModel):
    reply: str
    speak: str
    language: str
    question_id: int | None
    status: str | None
    proposed_values: dict[str, str] = Field(default_factory=dict)
    done: bool = False


class FieldOut(BaseModel):
    key: str
    label: str
    category: str
    value: str | None
    source_type: str | None
    source_ref: dict[str, Any] | None
    verification_status: str
    requires_doctor_confirmation: bool
    mandatory: bool
    in_format: bool
    suggestion: str | None
    confirmed_by: str | None
    confirmed_at: datetime | None
    updated_at: datetime


class ManualFieldIn(BaseModel):
    value: str = Field(min_length=1, max_length=2000)


class TPAQueryIn(BaseModel):
    text: str = Field(min_length=3, max_length=2000)


class CreateCaseIn(BaseModel):
    bed_number: str = Field(min_length=1, max_length=16)
    insurer_id: str | None = None
