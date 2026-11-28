import uuid

import narrative
import requirement_extraction
from requirement_extraction import ExtractionResult
from schemas import JobRequirements, Narrative
from tests.factories import make_application, make_profile, make_user

EMPTY = JobRequirements(required=[], preferred=[])
EXTRACTION = ExtractionResult(raw=EMPTY, kept=EMPTY, dropped=[])
NARRATIVE = Narrative(summary="Solid fit.", interview_topics=["APIs"])


def test_analyze_returns_completed_run(client, db_session, monkeypatch):
    monkeypatch.setattr(
        requirement_extraction,
        "extract_job_requirements",
        lambda title, text: EXTRACTION,
    )
    monkeypatch.setattr(narrative, "generate_narrative", lambda *args: NARRATIVE)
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
