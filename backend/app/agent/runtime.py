from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from backend.app.agent.policies import ActionParseError, build_action_prompt, parse_action
from backend.app.agent.tools import SAFETY_DISCLAIMER, ToolExecutionError, build_tool_registry
from backend.app.llm.providers import LLMProvider
from backend.app.models.schemas import AssessmentCreate
from backend.app.observability import events
from backend.app.storage.repositories import AssessmentRepository


AGENT_VERSION = "0.2.0"
PROMPT_VERSION = "0.2.0"


@dataclass(frozen=True)
class ReActRunResult:
    assessment_id: int
    steps: list[dict[str, Any]]
    stop_reason: str
    fallback_used: bool


class ReActRuntime:
    def __init__(
        self,
        repo: AssessmentRepository,
        provider_factory: Callable[[str | None], LLMProvider],
        max_steps: int = 8,
    ):
        self.repo = repo
        self.provider_factory = provider_factory
        self.max_steps = max_steps
        self.registry = build_tool_registry()

    def run(self, request: AssessmentCreate) -> ReActRunResult:
        provider = self.provider_factory(request.provider)
        state: dict[str, Any] = {
            "run_id": str(uuid4()),
            "request": request,
            "repo": self.repo,
            "provider": provider,
            "provider_name": provider.name,
            "model": provider.model,
            "agent_version": AGENT_VERSION,
            "prompt_version": PROMPT_VERSION,
            "safety_disclaimer": SAFETY_DISCLAIMER,
            "assessment_persisted": False,
            "result_persisted": False,
            "steps": [],
            "fallback_used": False,
        }
        self._add_event(
            None,
            events.REACT_RUN_STARTED,
            {
                "run_id": state["run_id"],
                "provider": request.provider,
                "patient_id": request.patient_id,
                "agent_version": AGENT_VERSION,
            },
        )

        for step_index in range(self.max_steps):
            action, error_step = self._next_action(provider, state)
            if error_step:
                error_step["step_index"] = len(state["steps"])
                state["steps"].append(error_step)
                self._invalid_event(state, error_step["step_index"], "parse_error", repair_attempted=True)
            if action is None:
                return self._fallback(state, "invalid_action")
            if action.action not in self.registry:
                recorded_index = len(state["steps"])
                state["steps"].append(
                    {
                        "step_index": recorded_index,
                        "rationale": action.rationale,
                        "action": action.action,
                        "action_input": action.action_input,
                        "observation": {},
                        "error": f"unknown tool: {action.action}",
                    }
                )
                self._invalid_event(state, recorded_index, "unknown_tool", repair_attempted=False)
                return self._fallback(state, "unknown_tool")
            try:
                observation = self.registry[action.action].run(state, action.action_input)
            except ToolExecutionError as exc:
                recorded_index = len(state["steps"])
                state["steps"].append(
                    {
                        "step_index": recorded_index,
                        "rationale": action.rationale,
                        "action": action.action,
                        "action_input": action.action_input,
                        "observation": {},
                        "error": str(exc),
                    }
                )
                self._invalid_event(state, recorded_index, "tool_error", repair_attempted=False)
                return self._fallback(state, "tool_error")

            recorded_index = len(state["steps"])
            step = {
                "step_index": recorded_index,
                "rationale": action.rationale,
                "action": action.action,
                "action_input": action.action_input,
                "observation": observation,
                "error": None,
            }
            state["steps"].append(step)
            self._add_event(
                self._assessment_id(state),
                events.REACT_TOOL_EXECUTED,
                {
                    "run_id": state["run_id"],
                    "assessment_id": self._assessment_id(state),
                    "tool_name": action.action,
                    "step_index": recorded_index,
                    "success": True,
                },
            )
            if action.action == "finish":
                return self._finish(state, "finished", fallback_used=False)

        return self._fallback(state, "max_steps_exhausted")

    def _next_action(
        self,
        provider: LLMProvider,
        state: dict[str, Any],
    ) -> tuple[Any | None, dict[str, Any] | None]:
        prompt_state = self._state_for_prompt(state)
        prompt = build_action_prompt(prompt_state, state["steps"])
        raw = provider.select_action(prompt, prompt_state, state["steps"], repair_error=None)
        try:
            return parse_action(raw), None
        except ActionParseError as exc:
            error = str(exc)
        repair_prompt = build_action_prompt(prompt_state, state["steps"], repair_error=error)
        repaired = provider.select_action(repair_prompt, prompt_state, state["steps"], repair_error=error)
        try:
            return parse_action(repaired), {
                "rationale": "",
                "action": "",
                "action_input": {},
                "observation": {"validation_error": error},
                "error": error,
            }
        except ActionParseError as exc:
            return None, {
                "rationale": "",
                "action": "",
                "action_input": {},
                "observation": {"validation_error": error, "repair_error": str(exc)},
                "error": str(exc),
            }

    def _fallback(self, state: dict[str, Any], stop_reason: str) -> ReActRunResult:
        state["fallback_used"] = True
        self._add_event(
            self._assessment_id(state),
            events.REACT_FALLBACK_USED,
            {
                "run_id": state["run_id"],
                "assessment_id": self._assessment_id(state),
                "stop_reason": stop_reason,
                "completed": self._completed_fields(state),
            },
        )
        sequence = [
            ("load_patient_context", {"include_recent_assessments": True}, "patient_context"),
            ("extract_perception", {"focus": ["symptoms", "temperature", "red_flags", "missing_fields", "history_events"]}, "perception"),
            ("persist_assessment", {"reason": "Fallback persistence."}, "assessment_id"),
            ("evaluate_rules", {"include_clarification_options": True}, "rule_result"),
            ("generate_advice", {"language": state.get("language") or "zh", "tone": "concise_patient_facing"}, "advice_text"),
            ("persist_result", {"reason": "Fallback result persistence."}, "result_persisted"),
        ]
        for action, action_input, state_key in sequence:
            if state.get(state_key):
                continue
            observation = self.registry[action].run(state, action_input)
            state["steps"].append(
                {
                    "step_index": len(state["steps"]),
                    "rationale": f"Fallback executed {action}.",
                    "action": action,
                    "action_input": action_input,
                    "observation": observation,
                    "error": None,
                }
            )
        return self._finish(state, stop_reason, fallback_used=True)

    def _finish(self, state: dict[str, Any], stop_reason: str, fallback_used: bool) -> ReActRunResult:
        self._add_event(
            self._assessment_id(state),
            events.REACT_RUN_FINISHED,
            {
                "run_id": state["run_id"],
                "assessment_id": self._assessment_id(state),
                "stop_reason": stop_reason,
                "fallback_used": fallback_used,
                "step_count": len(state["steps"]),
            },
        )
        return ReActRunResult(
            assessment_id=state["assessment_id"],
            steps=state["steps"],
            stop_reason=stop_reason,
            fallback_used=fallback_used,
        )

    def _invalid_event(self, state: dict[str, Any], step_index: int, error_type: str, repair_attempted: bool) -> None:
        self._add_event(
            self._assessment_id(state),
            events.REACT_ACTION_INVALID,
            {
                "run_id": state["run_id"],
                "assessment_id": self._assessment_id(state),
                "step_index": step_index,
                "error_type": error_type,
                "repair_attempted": repair_attempted,
            },
        )

    def _add_event(self, assessment_id: int | None, event_type: str, payload: dict[str, Any]) -> None:
        self.repo.add_event(assessment_id, event_type, payload)

    @staticmethod
    def _assessment_id(state: dict[str, Any]) -> int | None:
        return state.get("assessment_id")

    @staticmethod
    def _completed_fields(state: dict[str, Any]) -> list[str]:
        return [
            key
            for key in ["patient_context", "perception", "assessment_id", "rule_result", "advice_text", "result_persisted"]
            if state.get(key)
        ]

    @staticmethod
    def _state_for_prompt(state: dict[str, Any]) -> dict[str, Any]:
        rule_result = state.get("rule_result")
        return {
            "patient_context": state.get("patient_context"),
            "perception": state.get("perception"),
            "assessment_persisted": bool(state.get("assessment_persisted")),
            "result_persisted": bool(state.get("result_persisted")),
            "rule_result": {
                "status": rule_result.status,
                "risk_level": rule_result.risk_level,
                "matched_rule_id": rule_result.matched_rule_id,
                "insufficiency_rule_id": rule_result.insufficiency_rule_id,
            }
            if rule_result
            else None,
            "advice_text": bool(state.get("advice_text")),
            "language": state.get("language"),
        }
