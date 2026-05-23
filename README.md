# Healthcare Agent Prototype

Minimum runnable prototype for breast-cancer side-effect triage support.

The app lets a patient describe side effects in free text, runs LLM-style perception through a provider adapter, applies deterministic safety rules, and returns:

- risk level or a safe non-assessment status
- next-step recommendation
- whether contacting the care team is recommended
- evidence, matched rule, generated time, and versions

This prototype is not a diagnostic device. It is for triage workflow exploration only.

## Backend

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
.venv/bin/uvicorn backend.app.main:app --reload --port 8000
```

API base URL: `http://127.0.0.1:8000`.

Main endpoints:

- `POST /api/assessments`
- `POST /api/assessments/{id}/clarifications`
- `GET /api/assessments/{id}`
- `GET /api/assessments?patient_id=demo-patient`
- `POST /api/assessments/{id}/contact-requests`
- `POST /api/assessments/{id}/close`

## Frontend

```bash
cd frontend
npm install
npm run dev -- --port 5173
```

Open `http://127.0.0.1:5173`.

## Provider Modes

The default `mock` provider is deterministic and does not need external keys.

The `openai` and `anthropic` provider options call the real provider APIs when API keys are present. If a key is missing or a provider call fails, the prototype falls back to deterministic local perception and rule-based advice so safety behavior remains testable.

Optional environment variables:

```bash
OPENAI_API_KEY=...
OPENAI_MODEL=gpt-4.1-mini
ANTHROPIC_API_KEY=...
ANTHROPIC_MODEL=claude-3-5-haiku-latest
```

## Tests

```bash
.venv/bin/python -m pytest backend/tests -v
```

## Eval Harness

```bash
.venv/bin/python -m backend.evals.run --provider mock
```

The runner loads `evals/cases/breast_cancer_side_effects.jsonl`, executes the same assessment service used by the API, and writes a JSON report to `eval_reports/`.

The MVP eval gate checks:

- expected status
- expected or minimum risk
- required rule id
- no unsafe downgrade
- no low-risk result for insufficient information
- safety disclaimer
- generated time, rule version, agent version, and evidence
- patient history snapshot when required

## Safety Boundaries

- Information insufficiency is never treated as low risk.
- LLM/provider output may explain advice but may not downgrade deterministic rule results.
- Red-flag symptoms bypass clarification and return urgent guidance.
- Every result includes a safety disclaimer and audit fields.
