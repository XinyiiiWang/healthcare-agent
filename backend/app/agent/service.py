from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from backend.app.llm.providers import get_provider
from backend.app.models.schemas import (
    AssessmentCreate,
    AssessmentHistoryResponse,
    AssessmentResponse,
    AuditResponse,
    ClarificationCreate,
    ContactRequestResponse,
    EvidenceResponse,
)
from backend.app.observability import events
from backend.app.rules.rules import RULE_SOURCE, RULE_VERSION, RuleResult, evaluate_rules
from backend.app.storage.repositories import AssessmentRepository


AGENT_VERSION = "0.1.0"
PROMPT_VERSION = "0.1.0"
SAFETY_DISCLAIMER = "本结果仅用于副作用分诊辅助，不能替代专业医疗诊断；如症状严重或不确定，请联系医疗团队或线下就医。"


class AssessmentService:
    def __init__(self, session_factory: Callable[[], Session]):
        self.repo = AssessmentRepository(session_factory)

    def submit_assessment(self, request: AssessmentCreate) -> AssessmentResponse:
        self.repo.add_event(None, events.ASSESSMENT_STARTED, {"patient_id": request.patient_id, "provider": request.provider})
        provider = get_provider(request.provider)
        patient_context = self._patient_context(request.patient_id, request.text)
        perception = provider.perceive(request.text, patient_context)
        history_events = perception.get("history_events", [])
        assessment = self.repo.create_assessment(request, perception, patient_context, history_events)
        self.repo.add_event(
            assessment.id,
            events.ASSESSMENT_SUBMITTED,
            {"patient_id": request.patient_id, "provider": request.provider, "text_length": len(request.text)},
        )
        rule_result = evaluate_rules(request.text, perception, patient_context)
        advice_text = provider.generate_advice(request.text, rule_result, patient_context)
        self._persist_result(assessment.id, rule_result, advice_text, provider.name, provider.model)
        return self.get_assessment(assessment.id, record_view=False)

    def submit_clarification(self, assessment_id: int, request: ClarificationCreate) -> AssessmentResponse:
        existing = self.repo.get_assessment(assessment_id)
        if existing is None:
            raise ValueError(f"Assessment {assessment_id} not found")
        answer_text = " ".join(answer.answer for answer in request.answers).strip()
        if request.cannot_provide_more:
            answer_text = f"{answer_text} cannot_provide_more".strip()
        provider = get_provider(existing["assessment"]["provider"])
        patient_context = existing["history_snapshot"]["snapshot_json"] if existing["history_snapshot"] else {}
        perception = provider.perceive(answer_text, patient_context)
        perception["cannot_provide_more"] = request.cannot_provide_more
        updated = self.repo.append_text_and_perception(assessment_id, answer_text, perception)
        rule_result = evaluate_rules(updated.user_text, perception, patient_context)
        advice_text = provider.generate_advice(updated.user_text, rule_result, patient_context)
        self._persist_result(assessment_id, rule_result, advice_text, provider.name, provider.model)
        return self.get_assessment(assessment_id, record_view=False)

    def get_assessment(self, assessment_id: int, record_view: bool = True) -> AssessmentResponse:
        data = self.repo.get_assessment(assessment_id)
        if data is None:
            raise ValueError(f"Assessment {assessment_id} not found")
        if record_view:
            self.repo.add_event(assessment_id, events.RESULT_VIEWED, {"patient_id": data["assessment"]["patient_id"]})
        return self._to_response(data)

    def list_assessments(self, patient_id: str) -> AssessmentHistoryResponse:
        return AssessmentHistoryResponse(items=self.repo.list_assessments(patient_id))

    def create_contact_request(self, assessment_id: int, reason: str) -> ContactRequestResponse:
        contact = self.repo.create_contact_request(assessment_id, reason)
        self.repo.add_event(assessment_id, events.CONTACT_TEAM_CLICKED, {"reason": reason})
        return ContactRequestResponse(id=contact.id, assessment_id=assessment_id, status=contact.status)

    def close_assessment(self, assessment_id: int) -> dict[str, Any]:
        self.repo.close_assessment(assessment_id)
        self.repo.add_event(assessment_id, events.ASSESSMENT_CLOSED, {})
        return {"assessment_id": assessment_id, "status": "closed"}

    def _persist_result(self, assessment_id: int, result: RuleResult, advice_text: str, provider: str, model: str) -> None:
        self.repo.save_result(
            assessment_id=assessment_id,
            status=result.status,
            risk_level=result.risk_level,
            advice={
                "recommendation": advice_text,
                "contact_team_recommended": result.contact_team_recommended,
                "safety_disclaimer": SAFETY_DISCLAIMER,
                "next_steps": result.next_steps,
            },
            evidence={
                "matched_rule_id": result.matched_rule_id,
                "matched_rule_ids": result.matched_rule_ids,
                "insufficiency_rule_id": result.insufficiency_rule_id,
                "rule_version": RULE_VERSION,
                "rule_source": RULE_SOURCE,
                "rationale": result.rationale,
                "missing_fields": result.missing_fields,
            },
            provider_metadata={"provider": provider, "model": model},
            versions={"agent_version": AGENT_VERSION, "prompt_version": PROMPT_VERSION, "rule_version": RULE_VERSION},
        )

    def _to_response(self, data: dict[str, Any]) -> AssessmentResponse:
        assessment = data["assessment"]
        advice = data["advice"] or {
            "recommendation": "需要补充信息后再评估风险。",
            "contact_team_recommended": False,
            "safety_disclaimer": SAFETY_DISCLAIMER,
            "next_steps": [],
        }
        evidence = data["evidence"] or {
            "matched_rule_id": None,
            "matched_rule_ids": [],
            "insufficiency_rule_id": "CLARIFY_PENDING",
            "rule_version": RULE_VERSION,
            "rule_source": RULE_SOURCE,
            "rationale": "等待补充信息。",
            "missing_fields": [],
        }
        perception = assessment["perception_json"] or {}
        questions = []
        if assessment["status"] == "needs_clarification":
            questions = evaluate_rules(assessment["user_text"], perception, data["history_snapshot"]["snapshot_json"] if data["history_snapshot"] else {}).clarification_questions
        return AssessmentResponse(
            assessment_id=assessment["id"],
            patient_id=assessment["patient_id"],
            status=assessment["status"],
            risk_level=assessment["risk_level"],
            recommendation=advice["recommendation"],
            contact_team_recommended=advice["contact_team_recommended"],
            safety_disclaimer=advice["safety_disclaimer"],
            rationale=evidence["rationale"],
            clarification_questions=questions,
            evidence=EvidenceResponse(**evidence),
            audit=AuditResponse(
                generated_at=assessment["generated_at"],
                rule_version=assessment["rule_version"],
                agent_version=assessment["agent_version"],
                prompt_version=assessment["prompt_version"],
                provider=assessment["provider"],
                model=assessment["model"],
            ),
            perception=perception,
            patient_context=data["history_snapshot"]["snapshot_json"] if data["history_snapshot"] else {},
        )

    def _patient_context(self, patient_id: str, text: str) -> dict[str, Any]:
        context = {
            "patient_id": patient_id,
            "history_version": "0.1.0",
            "cancer_type": "breast_cancer",
        }
        lowered = text.lower()
        if "化疗" in lowered or "chemo" in lowered or "chemotherapy" in lowered:
            context["recent_treatment"] = "chemotherapy"
        return context
