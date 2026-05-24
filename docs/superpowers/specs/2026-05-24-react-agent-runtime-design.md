# ReAct Agent Runtime Design

## Goal

Convert the current healthcare assessment service from a linear orchestration flow into a true LLM-driven ReAct pattern.

The current service runs a fixed sequence:

```text
perceive -> evaluate_rules -> generate_advice -> persist
```

The new runtime must execute a bounded loop:

```text
prompt + state -> LLM action JSON -> tool execution -> observation -> next action -> finish
```

The LLM may choose the next action from a controlled tool registry, but deterministic clinical rules remain the only authority for risk level, status, matched rules, insufficiency rules, and contact-team recommendation.

## Non-Goals

- Do not let the LLM directly assign or downgrade clinical risk.
- Do not expose arbitrary Python execution as a tool.
- Do not redesign the frontend.
- Do not require a new persistence table for full trace storage in the first implementation.
- Do not remove the deterministic mock path or existing eval harness.

## Architecture

Keep the existing modular backend and add a ReAct runtime inside `backend/app/agent`.

New or changed modules:

- `backend/app/agent/runtime.py`: owns the loop, state, step recording, tool execution, max-iteration handling, stop reasons, and deterministic fallback.
- `backend/app/agent/tools.py`: defines the tool registry, tool schemas, and tool implementations.
- `backend/app/agent/policies.py`: builds action-selection prompts and parses strict JSON action responses from the selected provider.
- `backend/app/agent/service.py`: remains the API-facing service, but delegates assessment orchestration to the runtime.
- `backend/app/llm/providers.py`: gains an action-selection method or helper that can ask a provider for the next ReAct action.

Existing dependencies remain central:

- `backend/app/rules/rules.py`: deterministic risk evaluation.
- `backend/app/storage/repositories.py`: assessment, result, history, contact request, and event persistence.
- `backend/app/llm/providers.py`: perception extraction and advice generation.

## ReAct Loop

Each run starts with the patient input, provider name, and patient id. The runtime builds a state object and repeatedly asks the provider for the next action.

Action output must be valid JSON:

```json
{
  "rationale": "Need patient context before extracting symptoms.",
  "action": "load_patient_context",
  "action_input": {
    "include_recent_assessments": true
  }
}
```

The runtime validates the JSON, checks the tool name, validates action input, executes the tool, records the observation, and appends the step to the next prompt.

Tool inputs are schema-validated and limited to orchestration choices, extraction focus, presentation preferences, and final summaries. The runtime owns immutable clinical inputs such as patient id, raw patient text, provider, patient context, perception, rule result, and persisted ids. Provider-supplied `action_input` cannot override runtime-owned values or provide clinical authority fields such as `risk_level`, `status`, matched rules, insufficiency rules, or contact-team recommendation.

The provider must return a concise `rationale`, not hidden chain-of-thought. Prompts must not ask the provider to reveal private reasoning, and the runtime must not persist hidden reasoning. The `rationale` field is only a short operational note for trace readability.

The loop stops when:

- The provider returns a valid `finish` action after prerequisites are met.
- The max iteration count is reached.
- The provider returns malformed JSON and fails one repair attempt.
- The provider requests an unknown tool.
- The provider repeats illegal or blocked actions.
- A tool raises an unrecoverable error.

When action JSON is malformed or schema-invalid, the runtime records the validation error as an observation and gives the provider one repair attempt. If the repaired action is still invalid, the runtime records the failure and runs deterministic fallback from the current state.

## Runtime State

The runtime state contains:

- `assessment_id`
- `patient_id`
- `text`
- `provider`
- `patient_context`
- `perception`
- `rule_result`
- `advice_text`
- `assessment_persisted`
- `result_persisted`
- `steps`
- `final_status`
- `stop_reason`
- `fallback_used`

Each step contains:

- `rationale`
- `action`
- `action_input`
- `observation`
- `error`

The state is internal to the backend. API responses keep the existing shape.

## Tool Registry

The initial tool registry is intentionally narrow:

### `load_patient_context`

Loads patient context using the existing context behavior from `AssessmentService`.

Input:

```json
{
  "include_recent_assessments": true
}
```

Input schema:

- `include_recent_assessments`: optional boolean, defaults to `true`.

Output includes patient id, history version, cancer type, any inferred treatment context, and recent assessment summary if requested and available.

### `extract_perception`

Calls the selected provider's existing perception method.

Input:

```json
{
  "focus": ["symptoms", "temperature", "red_flags", "missing_fields", "history_events"]
}
```

Input schema:

- `focus`: optional array of allowed strings: `intent`, `symptoms`, `severity`, `duration`, `temperature`, `red_flags`, `missing_fields`, `language`, `history_events`.

Requires `patient_context`.

Output is the perception JSON currently stored by the prototype. The `focus` list may guide the perception prompt, but the provider may not invent symptoms or omit safety-critical red flags because they were not requested.

### `persist_assessment`

Creates the assessment row and persists raw input, perception, context, and history events.

Input:

```json
{
  "reason": "Perception is available and should be persisted before rule evaluation."
}
```

Input schema:

- `reason`: optional string, max 240 characters, used only for trace readability.

Requires `perception` and `patient_context`.

The runtime must ensure this happens once before result persistence. If the LLM delays this action, the runtime may force it before `persist_result`.

### `evaluate_rules`

Calls the deterministic rule engine.

Input:

```json
{
  "include_clarification_options": true
}
```

Input schema:

- `include_clarification_options`: optional boolean, defaults to `true`.

Requires `perception` and `patient_context`.

Output contains rule status, risk level, matched rule ids, insufficiency rule id, rationale, missing fields, clarification questions, recommendation, contact-team recommendation, and next steps.

This tool is the only source of clinical risk classification.

### `generate_advice`

Calls the selected provider's advice generation method.

Input:

```json
{
  "language": "zh",
  "tone": "concise_patient_facing"
}
```

Input schema:

- `language`: optional string, allowed values `zh` or `en`; defaults to the perception language when available.
- `tone`: optional string, allowed values `concise_patient_facing` or `plain_clinical`; defaults to `concise_patient_facing`.

Requires `rule_result` and `patient_context`.

The advice prompt includes the existing constraints:

- Do not diagnose.
- Do not downgrade the supplied risk.
- If information is insufficient, state that reliable assessment is not possible and recommend contacting the care team.

### `persist_result`

Persists advice, evidence, provider metadata, and versions.

Input:

```json
{
  "reason": "Rule result and advice are ready to persist."
}
```

Input schema:

- `reason`: optional string, max 240 characters, used only for trace readability.

Requires `assessment_id`, `rule_result`, and `advice_text`.

### `finish`

Ends the run.

Input:

```json
{
  "summary": "Assessment completed after deterministic rule evaluation and result persistence."
}
```

Input schema:

- `summary`: required string, max 500 characters, used for trace readability and event logging.

Requires `rule_result` and `result_persisted`.

The runtime rejects finish if the result has not been persisted or if required safety fields are missing.

## Safety Rules

The runtime enforces these rules regardless of provider output:

- The LLM cannot directly set risk level, status, matched rules, insufficiency rules, or contact-team recommendation.
- `evaluate_rules` must run before `generate_advice`, `persist_result`, or `finish`.
- `finish` is valid only after `persist_result`.
- High-risk rule results cannot be downgraded by advice text or finish metadata.
- Information insufficiency cannot become low risk.
- Unknown tools, unrepaired malformed JSON, invalid input, invalid order, and iteration exhaustion trigger fallback.
- Fallback usage is recorded in the run trace and event log.

## API And Frontend

Keep the existing API response shape and frontend behavior.

The visible change is the audit version:

- `agent_version` becomes `0.2.0`.

The frontend already displays the agent version from the audit response, so no frontend redesign is required.

The ReAct trace remains internal for this implementation. The API does not expose the full step trace.

## Persistence

Do not add a dedicated ReAct trace table in the first implementation.

Record compact trace-related events through the existing event log:

- `react_run_started`: includes `run_id`, `provider`, `patient_id`, and `agent_version`; `assessment_id` is null until persistence creates it.
- `react_tool_executed`: includes `run_id`, `assessment_id` when available, `tool_name`, `step_index`, and `success`.
- `react_action_invalid`: includes `run_id`, `assessment_id` when available, `step_index`, `error_type`, and `repair_attempted`.
- `react_fallback_used`: includes `run_id`, `assessment_id` when available, `stop_reason`, and the state fields already completed before fallback.
- `react_run_finished`: includes `run_id`, `assessment_id`, `stop_reason`, `fallback_used`, and `step_count`.

Detailed in-memory steps are still available during the request for debugging and test assertions.

## Deterministic Fallback

Fallback preserves the current behavior:

```text
load patient context
perceive
persist assessment
evaluate rules
generate advice
persist result
return assessment response
```

Fallback is used when provider-driven action selection cannot safely continue. The fallback path must use the same safety boundaries as the current prototype.

Fallback must be idempotent and resume from the current runtime state. If `assessment_id` already exists, fallback must reuse that row and must not create a duplicate assessment. If `perception`, `patient_context`, `rule_result`, or `advice_text` already exist, fallback may reuse them after validating required fields. It performs only the missing steps needed to produce and persist a complete safe result.

## Tests

Add focused tests for the ReAct runtime:

- Valid action sequence executes tools, records observations, and returns the same assessment response shape.
- Malformed action JSON records a validation observation, allows one repair attempt, and then triggers fallback if still invalid.
- Unknown tool triggers fallback.
- Invalid action order triggers fallback.
- Max-iteration exhaustion triggers fallback.
- Fallback after `persist_assessment` reuses the existing `assessment_id` and does not create a duplicate assessment row.
- `finish` before `persist_result` is rejected.
- Provider attempts to skip `evaluate_rules` cannot produce a final response.
- Provider advice cannot downgrade high-risk rule output.
- Insufficient information is not converted into low risk.

Keep existing API, rule, storage, and eval tests passing.

## Acceptance Criteria

- `AssessmentService.submit_assessment()` uses the ReAct runtime for initial assessments.
- The runtime asks the provider for strict JSON actions and executes tools through a registry.
- The loop records rationales, actions, observations, errors, stop reason, and fallback usage without requesting or storing hidden reasoning.
- Deterministic rules remain the only source of clinical risk classification.
- Existing API responses and frontend behavior remain compatible.
- Existing eval cases pass with the mock provider.
- ReAct failure cases fall back safely and visibly.
