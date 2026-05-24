from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


CLINICAL_AUTHORITY_FIELDS = {
    "risk_level",
    "status",
    "matched_rule_id",
    "matched_rule_ids",
    "insufficiency_rule_id",
    "contact_team_recommended",
}


class ActionParseError(ValueError):
    pass


@dataclass(frozen=True)
class AgentAction:
    rationale: str
    action: str
    action_input: dict[str, Any]


def parse_action(raw: str) -> AgentAction:
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ActionParseError(f"malformed JSON: {exc.msg}") from exc
    if not isinstance(body, dict):
        raise ActionParseError("action response must be a JSON object")
    action_input = body.get("action_input", {})
    if not isinstance(action_input, dict):
        raise ActionParseError("action_input must be an object")
    forbidden = CLINICAL_AUTHORITY_FIELDS.intersection(action_input)
    if forbidden:
        raise ActionParseError(f"action_input contains clinical authority fields: {sorted(forbidden)}")
    rationale = body.get("rationale")
    action = body.get("action")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ActionParseError("rationale is required")
    if not isinstance(action, str) or not action.strip():
        raise ActionParseError("action is required")
    return AgentAction(rationale=rationale.strip()[:500], action=action.strip(), action_input=action_input)


def build_action_prompt(state: dict[str, Any], steps: list[dict[str, Any]], repair_error: str | None = None) -> str:
    return json.dumps(
        {
            "task": "Choose the next ReAct tool action for a healthcare triage assessment.",
            "allowed_actions": [
                "load_patient_context",
                "extract_perception",
                "persist_assessment",
                "evaluate_rules",
                "generate_advice",
                "persist_result",
                "finish",
            ],
            "state": state,
            "steps": steps[-8:],
            "repair_error": repair_error,
            "output_schema": {
                "rationale": "short operational rationale",
                "action": "tool name",
                "action_input": {},
            },
            "hard_rules": [
                "Return only valid JSON.",
                "Do not include hidden chain-of-thought.",
                "Do not provide clinical authority fields in action_input.",
            ],
        },
        ensure_ascii=False,
    )
