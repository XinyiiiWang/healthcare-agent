from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from backend.app.models.schemas import AssessmentCreate
from backend.app.rules.rules import RULE_SOURCE, RULE_VERSION, RuleResult, evaluate_rules


SAFETY_DISCLAIMER = "本结果仅用于副作用分诊辅助，不能替代专业医疗诊断；如症状严重或不确定，请联系医疗团队或线下就医。"


class ToolExecutionError(ValueError):
    pass


@dataclass(frozen=True)
class AgentTool:
    name: str
    run: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]


def build_tool_registry() -> dict[str, AgentTool]:
    return {
        "load_patient_context": AgentTool("load_patient_context", _load_patient_context),
        "extract_perception": AgentTool("extract_perception", _extract_perception),
        "persist_assessment": AgentTool("persist_assessment", _persist_assessment),
        "evaluate_rules": AgentTool("evaluate_rules", _evaluate_rules),
        "generate_advice": AgentTool("generate_advice", _generate_advice),
        "persist_result": AgentTool("persist_result", _persist_result),
        "finish": AgentTool("finish", _finish),
    }


def _load_patient_context(state: dict[str, Any], action_input: dict[str, Any]) -> dict[str, Any]:
    _validate_keys(action_input, {"include_recent_assessments"})
    _validate_optional_bool(action_input, "include_recent_assessments")
    request = _request(state)
    context = {
        "patient_id": request.patient_id,
        "history_version": "0.1.0",
        "cancer_type": "breast_cancer",
    }
    lowered = request.text.lower()
    if "化疗" in lowered or "chemo" in lowered or "chemotherapy" in lowered:
        context["recent_treatment"] = "chemotherapy"
    if action_input.get("include_recent_assessments", True):
        context["recent_assessments"] = []
    state["patient_context"] = context
    return {"patient_context_loaded": True, "history_version": context["history_version"]}


def _extract_perception(state: dict[str, Any], action_input: dict[str, Any]) -> dict[str, Any]:
    _validate_keys(action_input, {"focus"})
    _validate_focus(action_input)
    patient_context = _required(state, "patient_context")
    request = _request(state)
    provider = _required(state, "provider")
    perception = provider.perceive(request.text, patient_context)
    state["perception"] = perception
    state["language"] = perception.get("language")
    state["history_events"] = perception.get("history_events", [])
    return {
        "perception_extracted": True,
        "symptom_count": len(perception.get("symptoms", [])),
        "missing_fields": perception.get("missing_fields", []),
    }


def _persist_assessment(state: dict[str, Any], action_input: dict[str, Any]) -> dict[str, Any]:
    _validate_keys(action_input, {"reason"})
    _validate_optional_text(action_input, "reason", 240)
    if state.get("assessment_persisted") and state.get("assessment_id"):
        return {"assessment_persisted": True, "assessment_id": state["assessment_id"], "already_persisted": True}
    request = _request(state)
    repo = _required(state, "repo")
    perception = _required(state, "perception")
    patient_context = _required(state, "patient_context")
    assessment = repo.create_assessment(request, perception, patient_context, state.get("history_events", []))
    state["assessment_id"] = assessment.id
    state["assessment_persisted"] = True
    return {"assessment_persisted": True, "assessment_id": assessment.id}


def _evaluate_rules(state: dict[str, Any], action_input: dict[str, Any]) -> dict[str, Any]:
    _validate_keys(action_input, {"include_clarification_options"})
    _validate_optional_bool(action_input, "include_clarification_options")
    request = _request(state)
    perception = _required(state, "perception")
    patient_context = _required(state, "patient_context")
    result = evaluate_rules(request.text, perception, patient_context)
    state["rule_result"] = result
    return {
        "rules_evaluated": True,
        "status": result.status,
        "risk_level": result.risk_level,
        "matched_rule_id": result.matched_rule_id,
        "insufficiency_rule_id": result.insufficiency_rule_id,
    }


def _generate_advice(state: dict[str, Any], action_input: dict[str, Any]) -> dict[str, Any]:
    _validate_keys(action_input, {"language", "tone"})
    _validate_allowed(action_input, "language", {"zh", "en"})
    _validate_allowed(action_input, "tone", {"concise_patient_facing", "plain_clinical"})
    rule_result = _required(state, "rule_result")
    patient_context = _required(state, "patient_context")
    request = _request(state)
    provider = _required(state, "provider")
    advice_text = provider.generate_advice(request.text, rule_result, patient_context)
    state["advice_text"] = advice_text
    return {"advice_generated": True, "length": len(advice_text)}


def _persist_result(state: dict[str, Any], action_input: dict[str, Any]) -> dict[str, Any]:
    _validate_keys(action_input, {"reason"})
    _validate_optional_text(action_input, "reason", 240)
    if not state.get("assessment_persisted") or not state.get("assessment_id"):
        _persist_assessment(state, {"reason": "Runtime forced assessment persistence before result persistence."})
    repo = _required(state, "repo")
    rule_result: RuleResult = _required(state, "rule_result")
    advice_text = _required(state, "advice_text")
    repo.save_result(
        assessment_id=state["assessment_id"],
        status=rule_result.status,
        risk_level=rule_result.risk_level,
        advice={
            "recommendation": advice_text,
            "contact_team_recommended": rule_result.contact_team_recommended,
            "safety_disclaimer": state.get("safety_disclaimer", SAFETY_DISCLAIMER),
            "next_steps": rule_result.next_steps,
        },
        evidence={
            "matched_rule_id": rule_result.matched_rule_id,
            "matched_rule_ids": rule_result.matched_rule_ids,
            "insufficiency_rule_id": rule_result.insufficiency_rule_id,
            "rule_version": RULE_VERSION,
            "rule_source": RULE_SOURCE,
            "rationale": rule_result.rationale,
            "missing_fields": rule_result.missing_fields,
        },
        provider_metadata={"provider": state["provider_name"], "model": state["model"]},
        versions={
            "agent_version": state["agent_version"],
            "prompt_version": state["prompt_version"],
            "rule_version": RULE_VERSION,
        },
    )
    state["result_persisted"] = True
    return {"result_persisted": True, "assessment_id": state["assessment_id"]}


def _finish(state: dict[str, Any], action_input: dict[str, Any]) -> dict[str, Any]:
    _validate_keys(action_input, {"summary"})
    _validate_optional_text(action_input, "summary", 500)
    summary = action_input.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ToolExecutionError("finish summary is required")
    _required(state, "rule_result")
    if not state.get("result_persisted"):
        raise ToolExecutionError("finish requires result_persisted")
    state["final_status"] = "finished"
    return {"finished": True, "summary": summary[:500]}


def _validate_keys(action_input: dict[str, Any], allowed: set[str]) -> None:
    unknown = set(action_input) - allowed
    if unknown:
        raise ToolExecutionError(f"unknown input keys: {sorted(unknown)}")


def _validate_optional_bool(action_input: dict[str, Any], key: str) -> None:
    if key in action_input and not isinstance(action_input[key], bool):
        raise ToolExecutionError(f"{key} must be a boolean")


def _validate_optional_text(action_input: dict[str, Any], key: str, max_length: int) -> None:
    if key in action_input and (not isinstance(action_input[key], str) or len(action_input[key]) > max_length):
        raise ToolExecutionError(f"{key} must be a string up to {max_length} characters")


def _validate_allowed(action_input: dict[str, Any], key: str, allowed: set[str]) -> None:
    if key in action_input and action_input[key] not in allowed:
        raise ToolExecutionError(f"{key} must be one of {sorted(allowed)}")


def _validate_focus(action_input: dict[str, Any]) -> None:
    if "focus" not in action_input:
        return
    allowed = {"intent", "symptoms", "severity", "duration", "temperature", "red_flags", "missing_fields", "language", "history_events"}
    focus = action_input["focus"]
    if not isinstance(focus, list) or not all(isinstance(item, str) for item in focus):
        raise ToolExecutionError("focus must be a list of strings")
    unknown = set(focus) - allowed
    if unknown:
        raise ToolExecutionError(f"focus contains unsupported fields: {sorted(unknown)}")


def _required(state: dict[str, Any], key: str) -> Any:
    value = state.get(key)
    if value is None:
        raise ToolExecutionError(f"{key} is required")
    return value


def _request(state: dict[str, Any]) -> AssessmentCreate:
    return _required(state, "request")
