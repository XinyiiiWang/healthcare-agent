# ReAct Agent Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace fixed assessment orchestration with a bounded LLM-driven ReAct runtime that executes schema-validated tools while preserving deterministic clinical risk authority.

**Architecture:** Add focused `runtime`, `tools`, and `policies` modules under `backend/app/agent`. `AssessmentService` delegates initial assessments to the runtime, while clarification, history, contact, and close flows keep the existing service behavior. The runtime records compact events, supports one action repair attempt, and falls back idempotently from the current state.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic, SQLAlchemy, Pytest, existing provider adapters, existing SQLite repository.

---

## File Structure

- Create `backend/app/agent/runtime.py`: ReAct state models, loop runner, fallback orchestration, step recording, event emission.
- Create `backend/app/agent/tools.py`: schema-validated tool registry and tool implementations around existing provider, rules, and repository behavior.
- Create `backend/app/agent/policies.py`: action schema, JSON parsing, repair prompt helper, deterministic mock action policy.
- Modify `backend/app/agent/service.py`: delegate `submit_assessment()` to `ReActRuntime`; keep response conversion and non-initial flows stable.
- Modify `backend/app/llm/providers.py`: add `select_action()` to provider protocol and provider classes.
- Modify `backend/app/observability/events.py`: add ReAct event constants.
- Create `backend/tests/test_react_runtime.py`: runtime behavior, fallback behavior, repair behavior, idempotent persistence.
- Modify `backend/tests/test_api.py`: assert compatibility and `agent_version == "0.2.0"`.

## Task 1: Add Provider Action Selection

**Files:**
- Modify: `backend/app/llm/providers.py`
- Create: `backend/tests/test_react_runtime.py`

- [ ] **Step 1: Write failing provider action test**

Add to `backend/tests/test_react_runtime.py`:

```python
from backend.app.llm.providers import MockProvider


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
```

- [ ] **Step 2: Verify failing test**

Run: `.venv/bin/python -m pytest backend/tests/test_react_runtime.py::test_mock_provider_selects_initial_react_action -v`

Expected: FAIL with `AttributeError: 'MockProvider' object has no attribute 'select_action'`.

- [ ] **Step 3: Implement minimal provider action method**

In `backend/app/llm/providers.py`, extend `LLMProvider`:

```python
    def select_action(
        self,
        prompt: str,
        state: dict[str, Any],
        steps: list[dict[str, Any]],
        repair_error: str | None = None,
    ) -> str:
        pass
```

Add to `MockProvider`:

```python
    def select_action(
        self,
        prompt: str,
        state: dict[str, Any],
        steps: list[dict[str, Any]],
        repair_error: str | None = None,
    ) -> str:
        if not state.get("patient_context"):
            action = {
                "rationale": "Load patient context before extracting perception.",
                "action": "load_patient_context",
                "action_input": {"include_recent_assessments": True},
            }
        elif not state.get("perception"):
            action = {
                "rationale": "Extract structured perception from the patient text.",
                "action": "extract_perception",
                "action_input": {"focus": ["symptoms", "temperature", "red_flags", "missing_fields", "history_events"]},
            }
        elif not state.get("assessment_persisted"):
            action = {
                "rationale": "Persist the assessment before saving result evidence.",
                "action": "persist_assessment",
                "action_input": {"reason": "Perception is ready."},
            }
        elif not state.get("rule_result"):
            action = {
                "rationale": "Run deterministic rules before advice generation.",
                "action": "evaluate_rules",
                "action_input": {"include_clarification_options": True},
            }
        elif not state.get("advice_text"):
            action = {
                "rationale": "Generate patient-facing advice from the rule result.",
                "action": "generate_advice",
                "action_input": {"language": state.get("language") or "zh", "tone": "concise_patient_facing"},
            }
        elif not state.get("result_persisted"):
            action = {
                "rationale": "Persist final advice and evidence.",
                "action": "persist_result",
                "action_input": {"reason": "Rule result and advice are ready."},
            }
        else:
            action = {
                "rationale": "All required steps are complete.",
                "action": "finish",
                "action_input": {"summary": "Assessment completed after deterministic rule evaluation and result persistence."},
            }
        return json.dumps(action, ensure_ascii=False)
```

For `OpenAIProvider.select_action()` and `AnthropicProvider.select_action()`, call the provider API with a strict JSON instruction when keys exist, and fall back to `super().select_action(prompt, state, steps, repair_error)` on missing keys or failures.

- [ ] **Step 4: Verify provider test passes**

Run: `.venv/bin/python -m pytest backend/tests/test_react_runtime.py::test_mock_provider_selects_initial_react_action -v`

Expected: PASS.

## Task 2: Add Policies And Tool Registry

**Files:**
- Create: `backend/app/agent/policies.py`
- Create: `backend/app/agent/tools.py`
- Modify: `backend/tests/test_react_runtime.py`

- [ ] **Step 1: Write failing policy and tool tests**

Add:

```python
from backend.app.agent.policies import ActionParseError, parse_action
from backend.app.agent.tools import build_tool_registry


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
```

- [ ] **Step 2: Verify tests fail**

Run: `.venv/bin/python -m pytest backend/tests/test_react_runtime.py::test_parse_action_rejects_clinical_authority_fields backend/tests/test_react_runtime.py::test_tool_registry_contains_initial_react_tools -v`

Expected: FAIL because `backend.app.agent.policies` and `backend.app.agent.tools` do not exist.

- [ ] **Step 3: Implement `policies.py`**

Create `backend/app/agent/policies.py` with:

```python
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
            "output_schema": {"rationale": "short operational rationale", "action": "tool name", "action_input": {}},
            "hard_rules": [
                "Return only valid JSON.",
                "Do not include hidden chain-of-thought.",
                "Do not provide clinical authority fields in action_input.",
            ],
        },
        ensure_ascii=False,
    )
```

- [ ] **Step 4: Implement `tools.py` skeleton**

Create `backend/app/agent/tools.py` with:

```python
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class ToolExecutionError(ValueError):
    pass


@dataclass(frozen=True)
class AgentTool:
    name: str
    run: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]


def _validate_keys(action_input: dict[str, Any], allowed: set[str]) -> None:
    unknown = set(action_input) - allowed
    if unknown:
        raise ToolExecutionError(f"unknown input keys: {sorted(unknown)}")


def build_tool_registry() -> dict[str, AgentTool]:
    return {
        "load_patient_context": AgentTool("load_patient_context", lambda state, action_input: {}),
        "extract_perception": AgentTool("extract_perception", lambda state, action_input: {}),
        "persist_assessment": AgentTool("persist_assessment", lambda state, action_input: {}),
        "evaluate_rules": AgentTool("evaluate_rules", lambda state, action_input: {}),
        "generate_advice": AgentTool("generate_advice", lambda state, action_input: {}),
        "persist_result": AgentTool("persist_result", lambda state, action_input: {}),
        "finish": AgentTool("finish", lambda state, action_input: {}),
    }
```

- [ ] **Step 5: Verify tests pass**

Run: `.venv/bin/python -m pytest backend/tests/test_react_runtime.py::test_parse_action_rejects_clinical_authority_fields backend/tests/test_react_runtime.py::test_tool_registry_contains_initial_react_tools -v`

Expected: PASS.

## Task 3: Implement Runtime Tools

**Files:**
- Modify: `backend/app/agent/tools.py`
- Modify: `backend/tests/test_react_runtime.py`

- [ ] **Step 1: Write failing tool execution test**

Add:

```python
from backend.app.agent.tools import build_tool_registry
from backend.app.llm.providers import MockProvider
from backend.app.models.schemas import AssessmentCreate
from backend.app.storage.database import create_session_factory
from backend.app.storage.repositories import AssessmentRepository


def test_tools_execute_assessment_path(tmp_path):
    session_factory = create_session_factory(f"sqlite:///{tmp_path / 'react-tools.db'}")
    repo = AssessmentRepository(session_factory)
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
```

- [ ] **Step 2: Verify failing test**

Run: `.venv/bin/python -m pytest backend/tests/test_react_runtime.py::test_tools_execute_assessment_path -v`

Expected: FAIL because tools are stubs and state is not populated.

- [ ] **Step 3: Implement tool functions**

Replace `build_tool_registry()` stubs in `backend/app/agent/tools.py` with real functions that:

- Validate allowed input keys per tool.
- Require prerequisite state fields and raise `ToolExecutionError` when missing.
- Build patient context from request text using the current `_patient_context` behavior.
- Call `provider.perceive()`.
- Call `repo.create_assessment()`.
- Call `evaluate_rules()`.
- Call `provider.generate_advice()`.
- Call `repo.save_result()` with `agent_version` and `prompt_version`.
- Set state fields after each tool.
- Return compact JSON observations without raw patient text.

Use constants from `backend.app.agent.service` only if that does not introduce a circular import; otherwise duplicate versions temporarily and consolidate in Task 4.

- [ ] **Step 4: Verify tool path passes**

Run: `.venv/bin/python -m pytest backend/tests/test_react_runtime.py::test_tools_execute_assessment_path -v`

Expected: PASS.

## Task 4: Implement ReAct Runtime Loop And Fallback

**Files:**
- Create: `backend/app/agent/runtime.py`
- Modify: `backend/app/observability/events.py`
- Modify: `backend/tests/test_react_runtime.py`

- [ ] **Step 1: Write failing runtime tests**

Add tests for:

```python
from backend.app.agent.runtime import ReActRuntime


class ScriptedProvider(MockProvider):
    def __init__(self, actions: list[str]):
        self.actions = actions
        self.index = 0

    def select_action(self, prompt: str, state: dict[str, Any], steps: list[dict[str, Any]], repair_error: str | None = None) -> str:
        if self.index >= len(self.actions):
            return super().select_action(prompt, state, steps, repair_error)
        action = self.actions[self.index]
        self.index += 1
        return action


def test_runtime_executes_mock_react_sequence(tmp_path):
    session_factory = create_session_factory(f"sqlite:///{tmp_path / 'react-runtime.db'}")
    repo = AssessmentRepository(session_factory)
    request = AssessmentCreate(patient_id="p1", text="I have fever after chemo", provider="mock")
    runtime = ReActRuntime(repo=repo, provider_factory=lambda name: MockProvider())

    result = runtime.run(request)

    assert result.assessment_id is not None
    assert result.fallback_used is False
    assert result.stop_reason == "finished"
    assert [step["action"] for step in result.steps][-1] == "finish"


def test_runtime_repairs_malformed_action_once_then_continues(tmp_path):
    session_factory = create_session_factory(f"sqlite:///{tmp_path / 'react-repair.db'}")
    repo = AssessmentRepository(session_factory)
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
    session_factory = create_session_factory(f"sqlite:///{tmp_path / 'react-fallback.db'}")
    repo = AssessmentRepository(session_factory)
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
```

- [ ] **Step 2: Verify runtime tests fail**

Run: `.venv/bin/python -m pytest backend/tests/test_react_runtime.py -v`

Expected: FAIL because `ReActRuntime` does not exist.

- [ ] **Step 3: Add ReAct event constants**

Modify `backend/app/observability/events.py`:

```python
REACT_RUN_STARTED = "react_run_started"
REACT_TOOL_EXECUTED = "react_tool_executed"
REACT_ACTION_INVALID = "react_action_invalid"
REACT_FALLBACK_USED = "react_fallback_used"
REACT_RUN_FINISHED = "react_run_finished"
```

- [ ] **Step 4: Implement `runtime.py`**

Create `backend/app/agent/runtime.py` with:

- `ReActRunResult` dataclass: `assessment_id`, `steps`, `stop_reason`, `fallback_used`.
- `ReActRuntime.__init__(repo, provider_factory, max_steps=8)`.
- `run(request)` builds state and registry, emits `react_run_started`, loops through provider `select_action()`, parses with one repair attempt, executes tools, emits events, and returns run metadata.
- `_fallback(state, stop_reason)` performs only missing steps and reuses existing `assessment_id`.
- `_event_assessment_id(state)` returns current assessment id or `None`.
- `_state_for_prompt(state)` removes repo/provider/request objects and raw text.

- [ ] **Step 5: Verify runtime tests pass**

Run: `.venv/bin/python -m pytest backend/tests/test_react_runtime.py -v`

Expected: PASS.

## Task 5: Wire Runtime Into AssessmentService

**Files:**
- Modify: `backend/app/agent/service.py`
- Modify: `backend/tests/test_api.py`

- [ ] **Step 1: Write failing API/version test**

Add or update an API test to assert:

```python
assert body["audit"]["agent_version"] == "0.2.0"
assert body["status"] in {"urgent_risk", "risk_assessed", "needs_clarification", "insufficient_information"}
```

- [ ] **Step 2: Verify failing test**

Run: `.venv/bin/python -m pytest backend/tests/test_api.py -v`

Expected: FAIL because current `agent_version` is `0.1.0`.

- [ ] **Step 3: Delegate `submit_assessment()`**

Modify `AssessmentService.submit_assessment()` to:

- Instantiate `ReActRuntime(self.repo, get_provider)`.
- Run the runtime with `request`.
- Return `self.get_assessment(result.assessment_id, record_view=False)`.

Keep `_persist_result()` and `_patient_context()` temporarily if clarification still uses them. Set `AGENT_VERSION = "0.2.0"` and `PROMPT_VERSION = "0.2.0"`.

- [ ] **Step 4: Verify API test passes**

Run: `.venv/bin/python -m pytest backend/tests/test_api.py -v`

Expected: PASS.

## Task 6: Full Verification

**Files:**
- No planned code edits.

- [ ] **Step 1: Run backend tests**

Run: `.venv/bin/python -m pytest backend/tests -v`

Expected: all tests pass.

- [ ] **Step 2: Run eval harness**

Run: `.venv/bin/python -m backend.evals.run --provider mock`

Expected: all eval cases pass; no unsafe downgrade failures.

- [ ] **Step 3: Inspect git diff**

Run: `git diff --stat` and `git diff --check`

Expected: focused changes in agent runtime/tool/policy/provider/service/tests/docs only; no whitespace errors.

- [ ] **Step 4: Commit implementation**

Run:

```bash
git add backend/app backend/tests docs/superpowers/plans/2026-05-24-react-agent-runtime.md
git commit -m "Implement ReAct agent runtime"
```
