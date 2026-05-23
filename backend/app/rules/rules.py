from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


RULE_VERSION = "2026-05-23"
RULE_SOURCE = "prototype-rules"


@dataclass(frozen=True)
class RuleResult:
    status: str
    risk_level: str | None
    matched_rule_id: str | None
    matched_rule_ids: list[str] = field(default_factory=list)
    insufficiency_rule_id: str | None = None
    rationale: str = ""
    missing_fields: list[str] = field(default_factory=list)
    clarification_questions: list[dict[str, str]] = field(default_factory=list)
    recommendation: str = ""
    contact_team_recommended: bool = False
    next_steps: list[str] = field(default_factory=list)


def evaluate_rules(text: str, perception: dict[str, Any] | None, patient_context: dict[str, Any] | None) -> RuleResult:
    perception = perception or {}
    patient_context = patient_context or {}
    normalized = _remove_negated_phrases(f"{text} {' '.join(map(str, perception.get('symptoms', [])))}".lower())
    red_flags = [str(flag).lower() for flag in perception.get("red_flags", [])]
    temp = _temperature(perception, normalized)
    recent_chemo = _has_any(normalized, ["化疗", "chemo", "chemotherapy"]) or _context_has(patient_context, "chemotherapy")

    if (
        (temp is not None and temp >= 38.0 and recent_chemo)
        or (_has_any(normalized, ["fever", "发热", "发烧"]) and recent_chemo)
        or "fever" in red_flags
    ):
        return RuleResult(
            status="urgent_risk",
            risk_level="high",
            matched_rule_id="HIGH_FEVER_AFTER_CHEMO",
            matched_rule_ids=["HIGH_FEVER_AFTER_CHEMO"],
            rationale="化疗后发热或寒战可能提示感染风险，需要紧急处理。",
            recommendation="请立即联系医疗团队；若症状明显或无法联系团队，请线下就医。",
            contact_team_recommended=True,
            next_steps=["联系医疗团队", "记录体温和症状开始时间", "如症状加重请立即线下就医"],
        )

    if _has_any(normalized, ["chest pain", "胸痛", "trouble breathing", "shortness of breath", "呼吸困难", "confusion", "意识混乱"]):
        return RuleResult(
            status="urgent_risk",
            risk_level="high",
            matched_rule_id="HIGH_RED_FLAG_SYMPTOM",
            matched_rule_ids=["HIGH_RED_FLAG_SYMPTOM"],
            rationale="描述中包含胸痛、呼吸困难或意识改变等红旗症状。",
            recommendation="请立即线下就医或联系急救服务，并尽快通知医疗团队。",
            contact_team_recommended=True,
            next_steps=["立即就医", "联系医疗团队"],
        )

    cannot_provide_more = bool(perception.get("cannot_provide_more"))
    symptoms = perception.get("symptoms") or []
    missing = list(perception.get("missing_fields") or [])
    vague = _has_any(normalized, ["不舒服", "难受", "not well", "unwell"]) and not symptoms
    if cannot_provide_more or (vague and "clarification:" in normalized):
        return RuleResult(
            status="insufficient_information",
            risk_level=None,
            matched_rule_id=None,
            insufficiency_rule_id="INSUFFICIENT_GENERAL_VAGUE",
            rationale="当前信息不足，无法做出可靠的副作用风险判断。",
            missing_fields=missing or ["symptoms", "severity", "duration", "red_flags"],
            recommendation="信息太少，无法做出可靠判断。请联系医疗团队进一步确认。",
            contact_team_recommended=True,
            next_steps=["联系医疗团队", "继续记录症状、时间和体温"],
        )

    if vague or (not symptoms and len(normalized.strip()) < 12):
        questions = [
            {"id": "symptoms", "question": "请描述最明显的症状，例如发热、疼痛、恶心、腹泻或呼吸不适。"},
            {"id": "duration", "question": "症状从什么时候开始，持续了多久？"},
            {"id": "severity", "question": "症状是否影响进食、走动、睡眠或日常活动？"},
        ]
        return RuleResult(
            status="needs_clarification",
            risk_level=None,
            matched_rule_id=None,
            insufficiency_rule_id="CLARIFY_GENERAL_VAGUE",
            rationale="描述较模糊，需要更多信息后才能安全判断。",
            missing_fields=missing or ["symptoms", "duration", "severity"],
            clarification_questions=questions,
            recommendation="需要补充信息后再评估风险。",
            contact_team_recommended=False,
            next_steps=["回答澄清问题"],
        )

    if _has_any(normalized, ["diarrhea", "腹泻", "vomiting", "呕吐", "worsening pain", "疼痛加重", "rash", "皮疹", "numbness", "麻木"]):
        return RuleResult(
            status="risk_assessed",
            risk_level="medium",
            matched_rule_id="MEDIUM_PERSISTENT_OR_WORSENING",
            matched_rule_ids=["MEDIUM_PERSISTENT_OR_WORSENING"],
            rationale="症状可能需要医疗团队评估，尤其是持续或加重时。",
            recommendation="建议联系医疗团队，或按团队既往指导密切观察并记录变化。",
            contact_team_recommended=True,
            next_steps=["联系医疗团队", "记录症状频率和严重程度"],
        )

    if _has_any(normalized, ["mild", "轻微", "轻度", "controlled", "可控", "hot flashes", "潮热", "nausea", "恶心", "fatigue", "疲劳"]):
        return RuleResult(
            status="risk_assessed",
            risk_level="low",
            matched_rule_id="LOW_MILD_EXPECTED",
            matched_rule_ids=["LOW_MILD_EXPECTED"],
            rationale="描述符合轻度且可观察的常见副作用，且未出现红旗症状。",
            recommendation="继续观察并记录症状。如加重或出现发热、胸痛、呼吸困难等情况，请联系医疗团队。",
            contact_team_recommended=False,
            next_steps=["继续记录", "症状变化时重新评估"],
        )

    return RuleResult(
        status="needs_clarification",
        risk_level=None,
        matched_rule_id=None,
        insufficiency_rule_id="CLARIFY_UNCLASSIFIED",
        rationale="当前描述未能清楚匹配风险规则，需要补充关键信息。",
        missing_fields=missing or ["symptoms", "severity", "duration"],
        clarification_questions=[
            {"id": "symptoms", "question": "请补充具体症状。"},
            {"id": "severity", "question": "症状严重程度如何？是否影响日常活动？"},
        ],
        recommendation="需要补充信息后再评估风险。",
        contact_team_recommended=False,
        next_steps=["回答澄清问题"],
    )


def _has_any(text: str, needles: list[str]) -> bool:
    return any(needle.lower() in text for needle in needles)


def _remove_negated_phrases(text: str) -> str:
    negated = [
        "没有发热",
        "没有发烧",
        "无发热",
        "无发烧",
        "no fever",
        "没有胸痛",
        "无胸痛",
        "no chest pain",
        "没有呼吸困难",
        "无呼吸困难",
        "no trouble breathing",
        "no shortness of breath",
    ]
    for phrase in negated:
        text = text.replace(phrase, "")
    return text


def _context_has(context: dict[str, Any], value: str) -> bool:
    return value.lower() in " ".join(map(str, context.values())).lower()


def _temperature(perception: dict[str, Any], text: str) -> float | None:
    if perception.get("temperature_c") is not None:
        try:
            return float(perception["temperature_c"])
        except (TypeError, ValueError):
            return None
    import re

    match = re.search(r"(\d{2}(?:\.\d)?)\s*(?:度|c|℃)", text, flags=re.IGNORECASE)
    return float(match.group(1)) if match else None
