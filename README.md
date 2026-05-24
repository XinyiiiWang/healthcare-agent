# Healthcare Agent Prototype

Runnable prototype for breast-cancer side-effect triage support.

The app lets a patient describe side effects in free text, runs provider-backed perception and advice generation through a bounded ReAct runtime, applies deterministic safety rules, and returns:

- risk level or a safe non-assessment status
- next-step recommendation
- whether contacting the care team is recommended
- clarification questions when information is insufficient
- evidence, matched rules, generated time, provider metadata, and version audit fields
- patient history context and contact-request status

This prototype is not a diagnostic device. It is for triage workflow exploration only.

## Architecture

Initial assessments flow through `backend/app/agent/runtime.py`:

1. Load patient context.
2. Extract structured perception from free text.
3. Persist the initial assessment.
4. Run deterministic safety rules.
5. Generate patient-facing advice.
6. Persist the final result and audit evidence.

Provider output can choose the next runtime action, but it cannot set clinical authority fields such as risk level, status, matched rule IDs, or contact-team recommendation. Those fields come from deterministic rules. Invalid actions get one repair attempt; if the runtime still cannot proceed, it falls back to the deterministic sequence without duplicating persisted assessment rows.

The frontend is a Vite React app with a bilingual triage workflow, history view, clarification flow, contact-team action, and audit details panel.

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

Open `http://127.0.0.1:5173`. The Vite dev server proxies `/api` to `http://127.0.0.1:8000`, so keep the backend running on port `8000` while using the UI.

For a production build:

```bash
cd frontend
npm run build
```

## Provider Modes

The default `mock` provider is deterministic and does not need external keys.

The `openai` and `anthropic` provider options call the real provider APIs when API keys are present. They can provide perception, advice, and ReAct action selection. If a key is missing or a provider call fails, the prototype falls back to deterministic local behavior so safety behavior remains testable.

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
cd frontend && npm run build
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

## Useful Paths

- Backend API: `backend/app/api/routes.py`
- Agent runtime: `backend/app/agent/runtime.py`
- Runtime tools: `backend/app/agent/tools.py`
- Action validation policy: `backend/app/agent/policies.py`
- Provider adapters: `backend/app/llm/providers.py`
- Rule engine: `backend/app/rules/rules.py`
- React app: `frontend/src/App.tsx`
- API client: `frontend/src/api.ts`
- Eval cases: `evals/cases/breast_cancer_side_effects.jsonl`
- Architecture diagrams: `docs/system-architecture.html`, `docs/data-flow-diagram.html`, `docs/data-flow-diagram-zh.html`

## Safety Boundaries

- Information insufficiency is never treated as low risk.
- LLM/provider output may choose validated runtime actions and explain advice, but may not downgrade deterministic rule results or set clinical authority fields.
- Red-flag symptoms bypass clarification and return urgent guidance.
- Every result includes a safety disclaimer and audit fields.
