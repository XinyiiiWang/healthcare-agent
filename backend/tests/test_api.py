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
    assert body["audit"]["agent_version"] == "0.2.0"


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

    detail_after_contact = client.get(f"/api/assessments/{created['assessment_id']}").json()
    assert detail_after_contact["contact_request_status"] == "created"

    closed = client.post(f"/api/assessments/{created['assessment_id']}/close").json()
    assert closed["status"] == "closed"
