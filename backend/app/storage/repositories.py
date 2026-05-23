from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.schemas import AssessmentCreate
from backend.app.storage.models import (
    Advice,
    Assessment,
    ContactRequest,
    EventLog,
    Evidence,
    PatientHistoryEvent,
    PatientHistorySnapshot,
)


class AssessmentRepository:
    def __init__(self, session_factory: Callable[[], Session]):
        self.session_factory = session_factory

    def create_assessment(
        self,
        request: AssessmentCreate,
        perception: dict[str, Any],
        patient_context: dict[str, Any],
        history_events: list[dict[str, Any]],
    ) -> Assessment:
        with self.session_factory() as session:
            assessment = Assessment(
                patient_id=request.patient_id,
                user_text=request.text,
                perception_json=perception,
                provider=request.provider,
            )
            session.add(assessment)
            session.flush()
            session.add(
                PatientHistorySnapshot(
                    patient_id=request.patient_id,
                    assessment_id=assessment.id,
                    history_version=str(patient_context.get("history_version", "0.1.0")),
                    snapshot_json=patient_context,
                )
            )
            for event in history_events:
                session.add(
                    PatientHistoryEvent(
                        patient_id=request.patient_id,
                        assessment_id=assessment.id,
                        field=event["field"],
                        old_value_json=event.get("old_value"),
                        new_value_json=event.get("new_value", {}),
                        confidence=float(event.get("confidence", 0.5)),
                        status=event.get("status", "inferred"),
                    )
                )
            session.commit()
            session.refresh(assessment)
            return assessment

    def save_result(
        self,
        assessment_id: int,
        status: str,
        risk_level: str | None,
        advice: dict[str, Any],
        evidence: dict[str, Any],
        provider_metadata: dict[str, str],
        versions: dict[str, str],
    ) -> None:
        with self.session_factory() as session:
            assessment = session.get(Assessment, assessment_id)
            if assessment is None:
                raise ValueError(f"Assessment {assessment_id} not found")
            assessment.status = status
            assessment.risk_level = risk_level
            assessment.provider = provider_metadata["provider"]
            assessment.model = provider_metadata["model"]
            assessment.agent_version = versions["agent_version"]
            assessment.prompt_version = versions["prompt_version"]
            assessment.rule_version = versions["rule_version"]
            assessment.generated_at = datetime.now(timezone.utc)
            assessment.updated_at = datetime.now(timezone.utc)

            existing_advice = session.scalar(select(Advice).where(Advice.assessment_id == assessment_id))
            if existing_advice:
                session.delete(existing_advice)
            existing_evidence = session.scalar(select(Evidence).where(Evidence.assessment_id == assessment_id))
            if existing_evidence:
                session.delete(existing_evidence)
            session.flush()

            session.add(
                Advice(
                    assessment_id=assessment_id,
                    recommendation=advice["recommendation"],
                    contact_team_recommended=bool(advice["contact_team_recommended"]),
                    safety_disclaimer=advice["safety_disclaimer"],
                    next_steps_json=advice.get("next_steps", []),
                )
            )
            session.add(
                Evidence(
                    assessment_id=assessment_id,
                    matched_rule_id=evidence.get("matched_rule_id"),
                    matched_rule_ids_json=evidence.get("matched_rule_ids", []),
                    insufficiency_rule_id=evidence.get("insufficiency_rule_id"),
                    rule_version=evidence["rule_version"],
                    rule_source=evidence["rule_source"],
                    rationale=evidence["rationale"],
                    missing_fields_json=evidence.get("missing_fields", []),
                )
            )
            session.commit()

    def get_assessment(self, assessment_id: int) -> dict[str, Any] | None:
        with self.session_factory() as session:
            assessment = session.get(Assessment, assessment_id)
            if assessment is None:
                return None
            advice = session.scalar(select(Advice).where(Advice.assessment_id == assessment_id))
            evidence = session.scalar(select(Evidence).where(Evidence.assessment_id == assessment_id))
            snapshot = session.scalar(
                select(PatientHistorySnapshot).where(PatientHistorySnapshot.assessment_id == assessment_id)
            )
            contact = session.scalar(select(ContactRequest).where(ContactRequest.assessment_id == assessment_id))
            events = session.scalars(select(EventLog).where(EventLog.assessment_id == assessment_id)).all()
            return {
                "assessment": self._assessment_dict(assessment),
                "advice": self._advice_dict(advice),
                "evidence": self._evidence_dict(evidence),
                "history_snapshot": {
                    "history_version": snapshot.history_version,
                    "snapshot_json": snapshot.snapshot_json,
                }
                if snapshot
                else None,
                "contact_request_status": contact.status if contact else None,
                "events": [
                    {"event_type": event.event_type, "payload_json": event.payload_json, "created_at": event.created_at.isoformat()}
                    for event in events
                ],
            }

    def list_assessments(self, patient_id: str) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(Assessment).where(Assessment.patient_id == patient_id).order_by(Assessment.created_at.desc())
            ).all()
            items = []
            for row in rows:
                contact = session.scalar(select(ContactRequest).where(ContactRequest.assessment_id == row.id))
                items.append(
                    {
                        "assessment_id": row.id,
                        "patient_id": row.patient_id,
                        "status": row.status,
                        "risk_level": row.risk_level,
                        "text_preview": row.user_text[:80],
                        "generated_at": row.generated_at.isoformat(),
                        "contact_request_status": contact.status if contact else None,
                    }
                )
            return items

    def add_event(self, assessment_id: int | None, event_type: str, payload: dict[str, Any]) -> None:
        with self.session_factory() as session:
            session.add(EventLog(assessment_id=assessment_id, event_type=event_type, payload_json=payload))
            session.commit()

    def create_contact_request(self, assessment_id: int, reason: str) -> ContactRequest:
        with self.session_factory() as session:
            assessment = session.get(Assessment, assessment_id)
            if assessment is None:
                raise ValueError(f"Assessment {assessment_id} not found")
            contact = ContactRequest(assessment_id=assessment_id, patient_id=assessment.patient_id, reason=reason)
            session.add(contact)
            session.commit()
            session.refresh(contact)
            return contact

    def close_assessment(self, assessment_id: int) -> None:
        with self.session_factory() as session:
            assessment = session.get(Assessment, assessment_id)
            if assessment is None:
                raise ValueError(f"Assessment {assessment_id} not found")
            assessment.status = "closed"
            assessment.updated_at = datetime.now(timezone.utc)
            session.commit()

    def append_text_and_perception(self, assessment_id: int, text: str, perception: dict[str, Any]) -> Assessment:
        with self.session_factory() as session:
            assessment = session.get(Assessment, assessment_id)
            if assessment is None:
                raise ValueError(f"Assessment {assessment_id} not found")
            assessment.user_text = f"{assessment.user_text}\n\nClarification: {text}".strip()
            assessment.perception_json = {**assessment.perception_json, **perception}
            assessment.updated_at = datetime.now(timezone.utc)
            session.commit()
            session.refresh(assessment)
            return assessment

    @staticmethod
    def _assessment_dict(row: Assessment) -> dict[str, Any]:
        return {
            "id": row.id,
            "patient_id": row.patient_id,
            "user_text": row.user_text,
            "perception_json": row.perception_json,
            "status": row.status,
            "risk_level": row.risk_level,
            "provider": row.provider,
            "model": row.model,
            "prompt_version": row.prompt_version,
            "agent_version": row.agent_version,
            "rule_version": row.rule_version,
            "generated_at": row.generated_at.isoformat(),
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }

    @staticmethod
    def _advice_dict(row: Advice | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "recommendation": row.recommendation,
            "contact_team_recommended": row.contact_team_recommended,
            "safety_disclaimer": row.safety_disclaimer,
            "next_steps": row.next_steps_json,
        }

    @staticmethod
    def _evidence_dict(row: Evidence | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "matched_rule_id": row.matched_rule_id,
            "matched_rule_ids": row.matched_rule_ids_json,
            "insufficiency_rule_id": row.insufficiency_rule_id,
            "rule_version": row.rule_version,
            "rule_source": row.rule_source,
            "rationale": row.rationale,
            "missing_fields": row.missing_fields_json,
        }
