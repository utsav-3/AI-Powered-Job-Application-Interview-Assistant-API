import uuid

import gemini_service
from schemas import AIAnalysisResult
from tests.factories import make_application, make_profile, make_user

FAKE = AIAnalysisResult(
    required_skills=["Python"],
    matched_skills=["Python"],
    missing_skills=[],
    interview_topics=["APIs"],
    summary="Solid fit.",
)


def test_analyze_returns_completed_run(client, db_session, monkeypatch):
    monkeypatch.setattr(gemini_service, "analyze_application", lambda p: FAKE)
    user = make_user(db_session)
    make_profile(db_session, user, headline="Dev")
    app = make_application(db_session, user)

    resp = client.post(f"/applications/{app.id}/analyze")

    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {
        "id", "application_id", "status", "current_step",
        "started_at", "completed_at", "error_message", "created_at",
    }
    assert body["status"] == "COMPLETED"
    assert body["application_id"] == str(app.id)
    assert body["error_message"] is None


def test_analyze_unknown_application_404(client):
    resp = client.post(f"/applications/{uuid.uuid4()}/analyze")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Application not found"
