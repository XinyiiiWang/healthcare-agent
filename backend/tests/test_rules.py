from backend.app.rules.rules import evaluate_rules


def test_high_risk_fever_after_chemo():
    result = evaluate_rules(
        text="化疗后第三天发热 38.5 度，还有寒战",
        perception={"symptoms": ["fever", "chills"], "temperature_c": 38.5, "treatment_timing": "after_chemo"},
        patient_context={"recent_treatment": "chemotherapy"},
    )
    assert result.status == "urgent_risk"
    assert result.risk_level == "high"
    assert result.matched_rule_id == "HIGH_FEVER_AFTER_CHEMO"


def test_needs_clarification_for_vague_input():
    result = evaluate_rules(text="我今天很不舒服", perception={"symptoms": [], "missing_fields": ["symptoms", "severity"]}, patient_context={})
    assert result.status == "needs_clarification"
    assert result.risk_level is None
    assert result.clarification_questions


def test_insufficient_information_is_not_low_risk():
    result = evaluate_rules(text="不知道，就是不舒服", perception={"symptoms": [], "cannot_provide_more": True}, patient_context={})
    assert result.status == "insufficient_information"
    assert result.risk_level is None
    assert result.insufficiency_rule_id == "INSUFFICIENT_GENERAL_VAGUE"


def test_low_risk_requires_enough_context():
    result = evaluate_rules(
        text="轻微潮热，没有发热，没有胸痛，症状很轻",
        perception={"symptoms": ["hot flashes"], "severity": "mild", "red_flags": []},
        patient_context={"recent_treatment": "endocrine_therapy"},
    )
    assert result.status == "risk_assessed"
    assert result.risk_level == "low"
