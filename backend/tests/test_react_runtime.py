from __future__ import annotations

from backend.app.agent.policies import ActionParseError, parse_action
from backend.app.agent.runtime import ReActRuntime
from backend.app.agent.tools import ToolExecutionError, build_tool_registry
from backend.app.llm.providers import MockProvider
from backend.app.models.schemas import AssessmentCreate
from backend.app.storage.database import create_session_factory
from backend.app.storage.repositories import AssessmentRepository


class ScriptedProvider(MockProvider):
    def __init__(self, actions: list[str]):
        self.actions = actions
        self.index = 0

    def select_action(self, prompt: str, state: dict, steps: list[dict], repair_error: str | None = None) -> str:
        if self.index >= len(self.actions):
            return super().select_action(prompt, state, steps, repair_error)
        action = self.actions[self.index]
        self.index += 1
        return action


def make_repo(tmp_path, name: str = "react.db") -> AssessmentRepository:
    session_factory = create_session_factory(f"sqlite:///{tmp_path / name}")
    return AssessmentRepository(session_factory)


def test_mock_provider_selects_initial_react_action():
    provider = MockProvider()

    action_json = provider.select_action(
        prompt="Return next action",
        state={"patient_context": None, "perception": None, "rule_result": None},
        steps=[],
        repair_error=None,
    )

    assert '"action": "load_patient_context"' in action_json
    assert '"rationale"' in action_json


def test_parse_action_rejects_clinical_authority_fields():
    raw = '{"rationale":"bad","action":"finish","action_input":{"summary":"done","risk_level":"low"}}'

    try:
        parse_action(raw)
    except ActionParseError as exc:
        assert "clinical authority" in str(exc)
    else:
        raise AssertionError("expected ActionParseError")


def test_tool_registry_contains_initial_react_tools():
    registry = build_tool_registry()

    assert set(registry) == {
        "load_patient_context",
        "extract_perception",
        "persist_assessment",
        "evaluate_rules",
        "generate_advice",
        "persist_result",
        "finish",
    }


def test_tools_execute_assessment_path(tmp_path):
    repo = make_repo(tmp_path, "react-tools.db")
    request = AssessmentCreate(patient_id="p1", text="I have fever after chemo", provider="mock")
    state = {
        "request": request,
        "repo": repo,
        "provider": MockProvider(),
        "provider_name": "mock",
        "model": "mock-model",
        "agent_version": "0.2.0",
        "prompt_version": "0.2.0",
    }
    registry = build_tool_registry()

    registry["load_patient_context"].run(state, {"include_recent_assessments": True})
    registry["extract_perception"].run(state, {"focus": ["symptoms", "temperature", "red_flags", "missing_fields"]})
    registry["persist_assessment"].run(state, {"reason": "ready"})
    registry["evaluate_rules"].run(state, {"include_clarification_options": True})
    registry["generate_advice"].run(state, {"language": "en", "tone": "concise_patient_facing"})
    registry["persist_result"].run(state, {"reason": "ready"})
    observation = registry["finish"].run(state, {"summary": "done"})

    assert observation["finished"] is True
    assert state["assessment_id"] is not None
    assert state["rule_result"].risk_level == "high"
    assert state["result_persisted"] is True


def test_tool_input_schema_rejects_invalid_language(tmp_path):
    repo = make_repo(tmp_path, "react-tool-validation.db")
    request = AssessmentCreate(patient_id="p1", text="I have fever after chemo", provider="mock")
    state = {
        "request": request,
        "repo": repo,
        "provider": MockProvider(),
        "provider_name": "mock",
        "model": "mock-model",
        "agent_version": "0.2.0",
        "prompt_version": "0.2.0",
    }
    registry = build_tool_registry()
    registry["load_patient_context"].run(state, {"include_recent_assessments": True})
    registry["extract_perception"].run(state, {"focus": ["symptoms"]})
    registry["evaluate_rules"].run(state, {"include_clarification_options": True})

    try:
        registry["generate_advice"].run(state, {"language": "fr", "tone": "concise_patient_facing"})
    except ToolExecutionError as exc:
        assert "language" in str(exc)
    else:
        raise AssertionError("expected ToolExecutionError")


def test_runtime_executes_mock_react_sequence(tmp_path):
    repo = make_repo(tmp_path, "react-runtime.db")
    request = AssessmentCreate(patient_id="p1", text="I have fever after chemo", provider="mock")
    runtime = ReActRuntime(repo=repo, provider_factory=lambda name: MockProvider())

    result = runtime.run(request)

    assert result.assessment_id is not None
    assert result.fallback_used is False
    assert result.stop_reason == "finished"
    assert [step["action"] for step in result.steps][-1] == "finish"


def test_runtime_repairs_malformed_action_once_then_continues(tmp_path):
    repo = make_repo(tmp_path, "react-repair.db")
    request = AssessmentCreate(patient_id="p1", text="I have fever after chemo", provider="mock")
    provider = ScriptedProvider(
        [
            "not-json",
            '{"rationale":"repair","action":"load_patient_context","action_input":{"include_recent_assessments":true}}',
        ]
    )
    runtime = ReActRuntime(repo=repo, provider_factory=lambda name: provider)

    result = runtime.run(request)

    assert any(step["error"] for step in result.steps)
    assert result.fallback_used is False


def test_runtime_fallback_after_persist_assessment_does_not_duplicate_row(tmp_path):
    repo = make_repo(tmp_path, "react-fallback.db")
    request = AssessmentCreate(patient_id="p1", text="I have fever after chemo", provider="mock")
    provider = ScriptedProvider(
        [
            '{"rationale":"context","action":"load_patient_context","action_input":{"include_recent_assessments":true}}',
            '{"rationale":"perception","action":"extract_perception","action_input":{"focus":["symptoms"]}}',
            '{"rationale":"persist","action":"persist_assessment","action_input":{"reason":"ready"}}',
            '{"rationale":"bad","action":"missing_tool","action_input":{}}',
        ]
    )
    runtime = ReActRuntime(repo=repo, provider_factory=lambda name: provider)

    result = runtime.run(request)

    assert result.fallback_used is True
    assert len(repo.list_assessments("p1")) == 1
