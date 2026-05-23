# Healthcare Agent Prototype Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local runnable breast-cancer side-effect triage prototype with React, FastAPI, deterministic rules, LLM provider adapters, audit storage, event logging, and an eval harness.

**Architecture:** Use a modular monolith backend and a separate React SPA. The backend API layer calls an internal assessment service that runs LLM perception, deterministic rules, advice generation, persistence, and events. SQLite stores all audit and history records.

**Tech Stack:** Python 3.11+, FastAPI, SQLAlchemy, Pydantic, Pytest, Vite, React, TypeScript, Vitest, SQLite.

---

## File Structure

Create:

- `backend/requirements.txt`: backend dependencies.
- `backend/app/main.py`: FastAPI app and CORS setup.
- `backend/app/api/routes.py`: REST endpoints.
- `backend/app/models/schemas.py`: request/response Pydantic schemas.
- `backend/app/storage/database.py`: SQLAlchemy engine/session setup.
- `backend/app/storage/models.py`: database tables.
- `backend/app/storage/repositories.py`: persistence operations.
- `backend/app/observability/events.py`: event names and logger helper.
- `backend/app/llm/providers.py`: mock, OpenAI, and Anthropic provider adapters.
- `backend/app/rules/rules.py`: versioned rules and evaluator.
- `backend/app/agent/service.py`: assessment orchestration.
- `backend/evals/run.py`: eval harness CLI.
- `evals/cases/breast_cancer_side_effects.jsonl`: curated eval cases.
- `backend/tests/test_rules.py`: rule tests.
- `backend/tests/test_api.py`: API tests.
- `backend/tests/test_evals.py`: eval harness tests.
- `frontend/package.json`: frontend scripts and dependencies.
- `frontend/index.html`: app shell.
- `frontend/src/main.tsx`: React bootstrap.
- `frontend/src/App.tsx`: routed app state.
- `frontend/src/api.ts`: backend API client.
- `frontend/src/styles.css`: application styles.

Modify:

- `.gitignore`: keep generated local files ignored.
- `README.md`: run/test/eval instructions.

## Task 1: Backend Foundation and Storage

**Files:**
- Create: `backend/requirements.txt`
- Create: `backend/app/storage/database.py`
- Create: `backend/app/storage/models.py`
- Create: `backend/app/storage/repositories.py`
- Create: `backend/app/models/schemas.py`
- Test: `backend/tests/test_storage.py`

- [ ] **Step 1: Write storage tests**

Create `backend/tests/test_storage.py`:

```python
from backend.app.models.schemas import AssessmentCreate
from backend.app.storage.database import create_session_factory
from backend.app.storage.repositories import AssessmentRepository


def test_create_assessment_persists_audit_records(tmp_path):
    session_factory = create_session_factory(f"sqlite:///{tmp_path / 'test.db'}")
    repo = AssessmentRepository(session_factory)

    created = repo.create_assessment(
        request=AssessmentCreate(
            patient_id="demo-patient",
            text="化疗后第三天发热 38.5 度",
            provider="mock",
        ),
        perception={"symptoms": ["fever"], "language": "zh"},
        patient_context={"treatment": "chemotherapy"},
        history_events=[],
    )

    repo.save_result(
        assessment_id=created.id,
        status="urgent_risk",
        risk_level="high",
        advice={
            "recommendation": "请立即联系医疗团队或线下就医。",
            "contact_team_recommended": True,
            "safety_disclaimer": "本结果仅用于分诊辅助，不能替代专业医疗诊断。",
            "next_steps": ["联系医疗团队"],
        },
        evidence={
            "matched_rule_id": "HIGH_FEVER_AFTER_CHEMO",
            "matched_rule_ids": ["HIGH_FEVER_AFTER_CHEMO"],
            "insufficiency_rule_id": None,
            "rule_version": "2026-05-23",
            "rule_source": "prototype-rules",
            "rationale": "化疗后发热属于高风险信号。",
            "missing_fields": [],
        },
        provider_metadata={"provider": "mock", "model": "mock-model"},
        versions={"agent_version": "0.1.0", "prompt_version": "0.1.0", "rule_version": "2026-05-23"},
    )

    fetched = repo.get_assessment(created.id)
    assert fetched is not None
    assert fetched["assessment"]["status"] == "urgent_risk"
    assert fetched["assessment"]["risk_level"] == "high"
    assert fetched["evidence"]["matched_rule_id"] == "HIGH_FEVER_AFTER_CHEMO"
    assert fetched["history_snapshot"]["snapshot_json"]["treatment"] == "chemotherapy"
```

- [ ] **Step 2: Run storage test and confirm failure**

Run:

```bash
python -m pytest backend/tests/test_storage.py -v
```

Expected: FAIL because backend modules do not exist.

- [ ] **Step 3: Implement storage foundation**

Create the files listed above. Implement SQLAlchemy tables for assessment, advice, evidence, event_log, contact_request, patient_history_snapshot, and patient_history_event. Implement repository methods used by the test.

- [ ] **Step 4: Run storage test**

Run:

```bash
python -m pytest backend/tests/test_storage.py -v
```

Expected: PASS.

## Task 2: Rules and LLM Provider Adapters

**Files:**
- Create: `backend/app/rules/rules.py`
- Create: `backend/app/llm/providers.py`
- Test: `backend/tests/test_rules.py`

- [ ] **Step 1: Write rule tests**

Create `backend/tests/test_rules.py`:

```python
from backend.app.rules.rules import evaluate_rules


def test_high_risk_fever_after_chemo():
    result = evaluate_rules(
        text="化疗后第三天发热 38.5 度，还有寒战",
        perception={"symptoms": ["fever", "chills"], "temperature_c": 38.5, "treatment_timing": "after_chemo"},
        patient_context={"recent_treatment": "chemotherapy"},
    )
    assert result.status == "urgent_risk"
    assert result.risk_level == "high"
    assert result.matched_rule_id == "HIGH_FEVER_AFTER_CHEMO"


def test_needs_clarification_for_vague_input():
    result = evaluate_rules(text="我今天很不舒服", perception={"symptoms": [], "missing_fields": ["symptoms", "severity"]}, patient_context={})
    assert result.status == "needs_clarification"
    assert result.risk_level is None
    assert result.clarification_questions


def test_insufficient_information_is_not_low_risk():
    result = evaluate_rules(text="不知道，就是不舒服", perception={"symptoms": [], "cannot_provide_more": True}, patient_context={})
    assert result.status == "insufficient_information"
    assert result.risk_level is None
    assert result.insufficiency_rule_id == "INSUFFICIENT_GENERAL_VAGUE"


def test_low_risk_requires_enough_context():
    result = evaluate_rules(
        text="轻微潮热，没有发热，没有胸痛，症状很轻",
        perception={"symptoms": ["hot flashes"], "severity": "mild", "red_flags": []},
        patient_context={"recent_treatment": "endocrine_therapy"},
    )
    assert result.status == "risk_assessed"
    assert result.risk_level == "low"
```

- [ ] **Step 2: Run rule tests and confirm failure**

Run:

```bash
python -m pytest backend/tests/test_rules.py -v
```

Expected: FAIL because rules are not implemented.

- [ ] **Step 3: Implement rules and providers**

Implement a `RuleResult` dataclass and `evaluate_rules()` with high, medium, low, clarification, and insufficient outcomes. Implement `LLMProvider`, `MockProvider`, `OpenAIProvider`, `AnthropicProvider`, and `get_provider()`. OpenAI and Anthropic adapters read environment variables but the mock provider is default.

- [ ] **Step 4: Run rule tests**

Run:

```bash
python -m pytest backend/tests/test_rules.py -v
```

Expected: PASS.

## Task 3: Assessment Service and API

**Files:**
- Create: `backend/app/agent/service.py`
- Create: `backend/app/observability/events.py`
- Create: `backend/app/api/routes.py`
- Create: `backend/app/main.py`
- Test: `backend/tests/test_api.py`

- [ ] **Step 1: Write API tests**

Create `backend/tests/test_api.py`:

```python
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.storage.database import create_session_factory


def make_client(tmp_path):
    session_factory = create_session_factory(f"sqlite:///{tmp_path / 'api.db'}")
    app = create_app(session_factory=session_factory)
    return TestClient(app)


def test_submit_assessment_high_risk(tmp_path):
    client = make_client(tmp_path)
    response = client.post(
        "/api/assessments",
        json={"patient_id": "demo-patient", "text": "化疗后第三天发热 38.5 度，还有寒战", "provider": "mock"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "urgent_risk"
    assert body["risk_level"] == "high"
    assert body["evidence"]["matched_rule_id"] == "HIGH_FEVER_AFTER_CHEMO"
    assert body["audit"]["generated_at"]
    assert body["audit"]["rule_version"] == "2026-05-23"


def test_clarification_then_insufficient_information(tmp_path):
    client = make_client(tmp_path)
    created = client.post(
        "/api/assessments",
        json={"patient_id": "demo-patient", "text": "我今天很不舒服", "provider": "mock"},
    ).json()
    assert created["status"] == "needs_clarification"

    response = client.post(
        f"/api/assessments/{created['assessment_id']}/clarifications",
        json={"answers": [], "cannot_provide_more": True},
    )
    body = response.json()
    assert body["status"] == "insufficient_information"
    assert body["risk_level"] is None
    assert body["contact_team_recommended"] is True


def test_history_contact_and_close(tmp_path):
    client = make_client(tmp_path)
    created = client.post(
        "/api/assessments",
        json={"patient_id": "demo-patient", "text": "mild nausea, no fever, controlled with medication", "provider": "mock"},
    ).json()

    detail = client.get(f"/api/assessments/{created['assessment_id']}").json()
    assert detail["assessment_id"] == created["assessment_id"]

    history = client.get("/api/assessments", params={"patient_id": "demo-patient"}).json()
    assert len(history["items"]) == 1

    contact = client.post(f"/api/assessments/{created['assessment_id']}/contact-requests", json={"reason": "I want the team to review this"}).json()
    assert contact["status"] == "created"

    closed = client.post(f"/api/assessments/{created['assessment_id']}/close").json()
    assert closed["status"] == "closed"
```

- [ ] **Step 2: Run API tests and confirm failure**

Run:

```bash
python -m pytest backend/tests/test_api.py -v
```

Expected: FAIL because service and API are not implemented.

- [ ] **Step 3: Implement service and API**

Implement `AssessmentService.submit_assessment()`, `submit_clarification()`, `get_assessment()`, `list_assessments()`, `create_contact_request()`, and `close_assessment()`. API routes call this service and return Pydantic responses.

- [ ] **Step 4: Run API tests**

Run:

```bash
python -m pytest backend/tests/test_api.py -v
```

Expected: PASS.

## Task 4: Eval Harness MVP

**Files:**
- Create: `backend/evals/run.py`
- Create: `evals/cases/breast_cancer_side_effects.jsonl`
- Test: `backend/tests/test_evals.py`

- [ ] **Step 1: Write eval tests**

Create `backend/tests/test_evals.py`:

```python
from backend.evals.run import run_evals


def test_eval_harness_reports_passes(tmp_path):
    report = run_evals(output_dir=tmp_path, provider_name="mock")
    assert report["total"] >= 5
    assert report["unsafe_downgrade_count"] == 0
    assert report["missing_audit_field_count"] == 0
    assert report["passed"] == report["total"]
    assert list(tmp_path.glob("*.json"))
```

- [ ] **Step 2: Run eval test and confirm failure**

Run:

```bash
python -m pytest backend/tests/test_evals.py -v
```

Expected: FAIL because eval runner is not implemented.

- [ ] **Step 3: Implement eval cases and runner**

Create at least 8 MVP cases covering high, medium, low, clarification, insufficient information, and English/Chinese input. The runner should execute the same assessment service and fail on unsafe downgrade, missing audit fields, wrong status, wrong minimum risk, or missing required rule id.

- [ ] **Step 4: Run eval test and CLI**

Run:

```bash
python -m pytest backend/tests/test_evals.py -v
python -m backend.evals.run --provider mock
```

Expected: PASS and a JSON report under `eval_reports/`.

## Task 5: Frontend MVP

**Files:**
- Create: `frontend/package.json`
- Create: `frontend/index.html`
- Create: `frontend/src/main.tsx`
- Create: `frontend/src/App.tsx`
- Create: `frontend/src/api.ts`
- Create: `frontend/src/styles.css`

- [ ] **Step 1: Create React app files**

Implement a Vite React app with four views: input, clarification, result, and history. Use local state for current assessment and call the backend API through `frontend/src/api.ts`.

- [ ] **Step 2: Add frontend scripts**

Use:

```json
{
  "scripts": {
    "dev": "vite --host 127.0.0.1",
    "build": "tsc -b && vite build"
  },
  "dependencies": {
    "@vitejs/plugin-react": "latest",
    "vite": "latest",
    "typescript": "latest",
    "react": "latest",
    "react-dom": "latest",
    "lucide-react": "latest"
  },
  "devDependencies": {}
}
```

- [ ] **Step 3: Run frontend build**

Run:

```bash
cd frontend && npm install && npm run build
```

Expected: build succeeds.

## Task 6: Documentation and End-to-End Verification

**Files:**
- Create: `README.md`
- Modify: `.gitignore`

- [ ] **Step 1: Write README**

Document backend setup, frontend setup, environment variables for OpenAI/Anthropic, eval harness command, tests, and known MVP safety limits.

- [ ] **Step 2: Run all backend tests**

Run:

```bash
python -m pytest backend/tests -v
```

Expected: PASS.

- [ ] **Step 3: Run eval harness**

Run:

```bash
python -m backend.evals.run --provider mock
```

Expected: all evals pass and write JSON report.

- [ ] **Step 4: Run frontend build**

Run:

```bash
cd frontend && npm run build
```

Expected: build succeeds.

- [ ] **Step 5: Start local servers**

Run backend:

```bash
uvicorn backend.app.main:app --reload --port 8000
```

Run frontend:

```bash
cd frontend && npm run dev -- --port 5173
```

Expected: frontend available at `http://127.0.0.1:5173` and API available at `http://127.0.0.1:8000`.
