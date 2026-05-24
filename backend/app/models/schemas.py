from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


ProviderName = Literal["mock", "openai", "anthropic"]
AssessmentStatus = Literal["needs_clarification", "insufficient_information", "risk_assessed", "urgent_risk", "closed"]
RiskLevel = Literal["high", "medium", "low"]


class AssessmentCreate(BaseModel):
    patient_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    provider: ProviderName = "mock"


class ClarificationAnswer(BaseModel):
    question_id: str
    answer: str


class ClarificationCreate(BaseModel):
    answers: list[ClarificationAnswer] = Field(default_factory=list)
    cannot_provide_more: bool = False


class ContactRequestCreate(BaseModel):
    reason: str = ""


class EvidenceResponse(BaseModel):
    matched_rule_id: str | None = None
    matched_rule_ids: list[str] = Field(default_factory=list)
    insufficiency_rule_id: str | None = None
    rule_version: str
    rule_source: str
    rationale: str
    missing_fields: list[str] = Field(default_factory=list)


class AuditResponse(BaseModel):
    generated_at: str
    rule_version: str
    agent_version: str
    prompt_version: str
    provider: str
    model: str


class AssessmentResponse(BaseModel):
    assessment_id: int
    patient_id: str
    status: AssessmentStatus
    risk_level: RiskLevel | None = None
    recommendation: str
    contact_team_recommended: bool
    safety_disclaimer: str
    rationale: str
    clarification_questions: list[dict[str, str]] = Field(default_factory=list)
    evidence: EvidenceResponse
    audit: AuditResponse
    perception: dict[str, Any] = Field(default_factory=dict)
    patient_context: dict[str, Any] = Field(default_factory=dict)
    contact_request_status: str | None = None


class AssessmentHistoryItem(BaseModel):
    assessment_id: int
    patient_id: str
    status: str
    risk_level: str | None
    text_preview: str
    generated_at: str
    contact_request_status: str | None = None


class AssessmentHistoryResponse(BaseModel):
    items: list[AssessmentHistoryItem]


class ContactRequestResponse(BaseModel):
    id: int
    assessment_id: int
    status: str


class CloseAssessmentResponse(BaseModel):
    assessment_id: int
    status: str
