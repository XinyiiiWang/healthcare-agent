from backend.app.models.schemas import AssessmentCreate
from backend.app.storage.database import create_session_factory
from backend.app.storage.repositories import AssessmentRepository


def test_create_assessment_persists_audit_records(tmp_path):
    session_factory = create_session_factory(f"sqlite:///{tmp_path / 'test.db'}")
    repo = AssessmentRepository(session_factory)

    created = repo.create_assessment(
        request=AssessmentCreate(
            patient_id="demo-patient",
            text="化疗后第三天发热 38.5 度",
            provider="mock",
        ),
        perception={"symptoms": ["fever"], "language": "zh"},
        patient_context={"treatment": "chemotherapy"},
        history_events=[],
    )

    repo.save_result(
        assessment_id=created.id,
        status="urgent_risk",
        risk_level="high",
        advice={
            "recommendation": "请立即联系医疗团队或线下就医。",
            "contact_team_recommended": True,
            "safety_disclaimer": "本结果仅用于分诊辅助，不能替代专业医疗诊断。",
            "next_steps": ["联系医疗团队"],
        },
        evidence={
            "matched_rule_id": "HIGH_FEVER_AFTER_CHEMO",
            "matched_rule_ids": ["HIGH_FEVER_AFTER_CHEMO"],
            "insufficiency_rule_id": None,
            "rule_version": "2026-05-23",
            "rule_source": "prototype-rules",
            "rationale": "化疗后发热属于高风险信号。",
            "missing_fields": [],
        },
        provider_metadata={"provider": "mock", "model": "mock-model"},
        versions={"agent_version": "0.1.0", "prompt_version": "0.1.0", "rule_version": "2026-05-23"},
    )

    fetched = repo.get_assessment(created.id)
    assert fetched is not None
    assert fetched["assessment"]["status"] == "urgent_risk"
    assert fetched["assessment"]["risk_level"] == "high"
    assert fetched["evidence"]["matched_rule_id"] == "HIGH_FEVER_AFTER_CHEMO"
    assert fetched["history_snapshot"]["snapshot_json"]["treatment"] == "chemotherapy"
