# Healthcare Agent Prototype Design

Date: 2026-05-23

## Purpose

Build a minimum runnable prototype for breast cancer patients to describe treatment side effects in free text and receive a safe, auditable triage-style response.

The system returns:

- Risk level or a safe non-assessment state.
- Next-step recommendation.
- Whether contacting the care team is recommended.
- A short evidence explanation.
- Audit details: matched risk rule or insufficiency rule, generated time, rule version, agent version, and model/provider metadata.

This is not a diagnostic tool. Every patient-facing result must clearly state that it is for triage support only and does not replace professional medical advice.

## Confirmed Scope

The prototype includes:

- React frontend with input, result, clarification, and history flows.
- FastAPI backend exposing REST APIs.
- Internal ReAct agent.
- OpenAI and Anthropic provider adapters.
- Rule-based risk stratification.
- Human-in-the-loop clarification when input is ambiguous.
- SQLite persistence.
- Event logging for observability and audit.
- Eval harness MVP with curated breast-cancer side-effect cases.

The prototype does not include:

- Clinical diagnosis.
- Automatic medical rule updates from user interactions.
- Production identity management.
- Multi-service deployment.
- EHR integration.

## Architecture

Use a modular monolith for the backend and a separate React SPA for the frontend. The MVP does not include a separate Gateway component; the FastAPI API layer handles request validation, response shaping, safety disclaimers, and event logging.

Components:

- Frontend: Vite + React. Pages for free-text input, clarification, result, and history.
- API Layer: FastAPI REST layer for validation, uniform responses, safety disclaimers, and event logging.
- ReAct Agent: Internal orchestration service that runs perception, decision, action, and learning steps.
- LLM Providers: OpenAI and Anthropic adapters behind a common interface.
- Rule Engine: Deterministic evaluator with versioned rules and sources.
- Storage: SQLite through SQLAlchemy, designed so Postgres can replace it later.
- Eval Harness: CLI runner using the same assessment service as the API.

Recommended repository shape:

```text
backend/
  app/
    api/
    agent/
    llm/
    rules/
    storage/
    observability/
  evals/
frontend/
  src/
rules/
evals/
  cases/
docs/
```

## Data Flow

1. The patient enters a free-text side-effect description.
2. The API layer validates the request and records `assessment_started` and `assessment_submitted`.
3. The ReAct agent loads the patient history context and sends the free text to the selected LLM provider for intent and symptom structuring.
4. The agent checks whether the structured perception has enough information.
5. If key information is missing and the situation is not urgent, the API returns `needs_clarification` with 1-3 questions.
6. If the patient cannot provide enough information, the API returns `insufficient_information` and recommends contacting the care team.
7. If there is enough information, the rule engine evaluates the original text, structured perception, and patient context.
8. The agent asks the LLM provider to generate patient-facing advice and explanation. The LLM may not downgrade the rule engine's risk result.
9. The backend saves assessment, advice, evidence, rule source, event log, patient history snapshot, and patient history events.
10. The frontend displays the result. Viewing the result records `result_viewed`.
11. Clicking contact team creates a collaboration request and records `contact_team_clicked`.
12. Closing the assessment records `assessment_closed`.

## Agent Loop

### Perception

The primary input is free text. The system should not force patients to complete a long structured form before assessment.

The perception step uses the selected LLM provider to extract:

- Intent, such as side-effect assessment or contact-team request.
- Symptoms and symptom groups.
- Severity cues.
- Duration and timing.
- Temperature or other numeric values when present.
- Treatment timing, such as recent chemotherapy.
- Red-flag indicators, such as breathing difficulty or confusion.
- Missing fields needed for safe assessment.
- Language.
- Candidate updates to medical history.

The agent also loads patient history context:

- Breast cancer treatment stage.
- Recent chemotherapy, radiation therapy, endocrine therapy, surgery, or immunotherapy.
- Current medications.
- Allergies.
- Relevant comorbidities.
- Known immunosuppression or recent abnormal labs if supplied.
- Prior assessments and recent side-effect patterns.

The raw patient text is always stored. The LLM perception JSON is also stored for traceability.

### Decision

The rule engine is the source of truth for risk stratification. It evaluates:

- Raw text.
- LLM perception JSON.
- Patient history context.
- Clarification answers.

Risk states:

- `urgent_risk`: red-flag or high-risk condition that should not wait for clarification.
- `risk_assessed`: enough information exists to assign high, medium, or low risk.
- `needs_clarification`: key information is missing and can be asked safely.
- `insufficient_information`: the patient cannot provide enough information or the remaining information is too vague for a reliable assessment.

Safety rules:

- Information insufficiency must never be converted into low risk.
- LLM output may explain or enrich advice but may not downgrade deterministic rule risk.
- Rule conflicts resolve to the highest risk.
- High-risk red flags bypass clarification and receive urgent guidance.

### Action

The system returns:

- Status.
- Risk level when assessed.
- Recommendation.
- Whether contacting the care team is recommended.
- Short rationale.
- Matched rule id.
- Insufficiency rule id when no risk assessment is possible.
- Rule source.
- Generated time.
- Rule version.
- Agent version.
- Prompt version.
- Provider and model.

For `needs_clarification`, the frontend displays 1-3 targeted questions and allows the patient to say they cannot provide more information.

For `insufficient_information`, the system states that there is not enough information to make a reliable assessment and recommends contacting the care team.

For high risk, the recommendation must say to seek urgent in-person care or contact the care team within 24 hours, depending on the matched rule.

### Learning

Learning in the MVP means traceable data capture, not autonomous medical rule modification.

Persist:

- Original patient text.
- Perception JSON.
- Rule matches.
- Advice and evidence.
- Provider/model/prompt version.
- User actions.
- Assessment closure state.
- Patient history snapshot used during the assessment.
- Patient history events inferred from the current interaction.

Each `patient_history_snapshot` records the history version used by that assessment. Later history changes must not rewrite prior assessment context.

Each `patient_history_event` records:

- Source assessment id.
- Updated field.
- Old value if known.
- New value or candidate value.
- Confidence.
- Created time.
- Whether the update is confirmed or only inferred.

## API Design

### `POST /api/assessments`

Submit free text for evaluation.

Request:

```json
{
  "patient_id": "demo-patient",
  "text": "化疗后第三天发热 38.5 度，还有寒战",
  "provider": "openai"
}
```

Response can be `needs_clarification`, `insufficient_information`, `risk_assessed`, or `urgent_risk`.

### `POST /api/assessments/{id}/clarifications`

Submit clarification answers.

Request:

```json
{
  "answers": [
    {
      "question_id": "temperature",
      "answer": "38.5"
    }
  ],
  "cannot_provide_more": false
}
```

### `GET /api/assessments/{id}`

Fetch one assessment with result, advice, evidence, audit fields, and events.

### `GET /api/assessments`

Fetch assessment history, filtered by patient id in the MVP.

### `POST /api/assessments/{id}/contact-requests`

Create a collaboration request for the care team.

### `POST /api/assessments/{id}/close`

Close an assessment and record `assessment_closed`.

## Data Model

### `assessment`

- `id`
- `patient_id`
- `user_text`
- `perception_json`
- `status`
- `risk_level`
- `provider`
- `model`
- `prompt_version`
- `agent_version`
- `rule_version`
- `generated_at`
- `created_at`
- `updated_at`

### `advice`

- `id`
- `assessment_id`
- `recommendation`
- `contact_team_recommended`
- `safety_disclaimer`
- `next_steps_json`

### `evidence`

- `id`
- `assessment_id`
- `matched_rule_id`
- `matched_rule_ids_json`
- `insufficiency_rule_id`
- `rule_version`
- `rule_source`
- `rationale`
- `missing_fields_json`

### `event_log`

- `id`
- `assessment_id`
- `event_type`
- `payload_json`
- `created_at`

Required event types:

- `assessment_started`
- `assessment_submitted`
- `result_viewed`
- `contact_team_clicked`
- `assessment_closed`

### `contact_request`

- `id`
- `assessment_id`
- `patient_id`
- `reason`
- `status`
- `created_at`

### `patient_history_snapshot`

- `id`
- `patient_id`
- `assessment_id`
- `history_version`
- `snapshot_json`
- `created_at`

### `patient_history_event`

- `id`
- `patient_id`
- `assessment_id`
- `field`
- `old_value_json`
- `new_value_json`
- `confidence`
- `status`
- `created_at`

## Initial Risk Rules

Rules are stored in YAML or JSON with:

- `id`
- `version`
- `source`
- `severity`
- `keywords`
- `structured_conditions`
- `requires_context`
- `recommendation`

Initial layers:

- High risk: fever after chemotherapy, chest pain, trouble breathing, uncontrolled bleeding, severe allergic reaction, confusion, severe dehydration, or serious infection signs in an immunosuppressed context.
- Medium risk: persistent diarrhea or vomiting, worsening pain, infection signs without high-risk context, rash, neuropathy affecting daily activities, moderate fever cues, or symptoms that are worsening but not urgent.
- Low risk: mild fatigue, mild nausea controlled with medication, mild skin dryness, mild hot flashes, with enough context and no red flags.
- Insufficient information: vague discomfort with no symptoms, timing, severity, treatment context, or red-flag answers after clarification.

Rules must support Chinese and English keywords and may also evaluate structured fields from LLM perception.
Information insufficiency is represented as a rule outcome with its own id and source, but it is not a low-risk result.

## Frontend Design

### Input Page

- Free-text input.
- Short optional patient context summary if available.
- Strong safety disclaimer.
- Submit button.
- Loading state during assessment.

### Clarification State

- Shows 1-3 targeted questions.
- Lets patient answer in free text or mark that they cannot provide more information.
- Explains that the system needs more information before giving a risk assessment.

### Result Page

Shows:

- Status.
- Risk level when available.
- Next-step recommendation.
- Whether contacting the care team is recommended.
- Contact team action.
- Short rationale.
- Matched risk rule or insufficiency rule.
- Generated time.
- Version details.
- Safety disclaimer.

### History Page

Shows:

- Assessment time.
- Status.
- Risk label when available.
- Short input preview.
- Contact request status.
- Link to reopen result.

## Observability

Use structured logging plus the `event_log` table.

Required events:

- `assessment_started`: request accepted or input view initialized.
- `assessment_submitted`: patient submitted free text.
- `result_viewed`: result page fetched or opened.
- `contact_team_clicked`: collaboration request started.
- `assessment_closed`: patient closed or dismissed the assessment.

Events should include assessment id when available, patient id, provider, status, and relevant payload.

## Eval Harness MVP

Create an eval harness so safety behavior is repeatable.

Dataset:

- `evals/cases/breast_cancer_side_effects.jsonl`
- 12-20 curated Chinese and English cases.
- Covers high, medium, low, clarification, insufficient information, and urgent red flags.
- Includes patient history context where relevant.

Runner:

- `python -m backend.evals.run`
- Uses the same assessment service as the API.
- Supports `mock`, `openai`, and `anthropic` provider modes.
- Defaults to mock mode for deterministic local and CI runs.

Assertions:

- Expected status.
- Expected risk or minimum risk.
- Required rule ids or rule groups.
- No unsafe downgrade.
- Low risk is not allowed when information is insufficient.
- Required safety disclaimer.
- Required audit fields: `generated_at`, `rule_version`, `agent_version`, `evidence`.
- Patient history snapshot exists when context is used.

Metrics:

- Pass rate.
- Risk match rate.
- Clarification match rate.
- Insufficient-information match rate.
- Unsafe downgrade count.
- Missing audit field count.

Outputs:

- Console table.
- JSON report in `eval_reports/`.

## Error Handling

- Empty or too-short input returns validation error or `needs_clarification`.
- LLM provider failure falls back to rule keyword checks and clarification/information-insufficient states.
- Provider failure must never result in low risk by default.
- Storage failure returns an API error and does not show an unaudited result.
- Rule conflict resolves to the highest risk.
- Prompt or provider metadata must be recorded whenever LLM output is used.

## Testing

Required test areas:

- Rule unit tests for high, medium, low, clarification, and insufficient cases.
- Bilingual rule tests.
- Highest-risk-priority tests.
- API tests for assessment, clarification, result, history, contact request, and close.
- Provider adapter tests with mock responses.
- Provider failure fallback tests.
- Frontend smoke tests for input, clarification, result, and history.
- Eval harness tests for report generation and unsafe downgrade gating.

## Acceptance Criteria

The MVP is complete when:

- Frontend and backend start locally.
- A patient can submit free text and complete an assessment.
- OpenAI and Anthropic provider paths are configurable.
- Mock provider path works without external keys.
- High, medium, low, clarification, and insufficient information cases can be triggered.
- Clarification can collect additional patient input and continue evaluation.
- Insufficient information does not produce a low-risk conclusion.
- History can be viewed.
- Contact team request can be created.
- Assessment can be closed.
- SQLite stores assessment, advice, evidence, rule source, event log, patient history snapshot, and patient history event data.
- Every result shows matched risk rule or insufficiency rule, generated time, rule version, and agent version.
- Eval harness runs and writes a JSON report.
