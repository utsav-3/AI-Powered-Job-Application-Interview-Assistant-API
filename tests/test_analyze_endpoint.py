import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

import main
import narrative
import pipeline_service
import requirement_extraction
from requirement_extraction import ExtractionResult
from models import PipelineRun
from schemas import JobRequirements, Narrative
from tests.factories import make_application, make_profile, make_user

EMPTY = JobRequirements(required=[], preferred=[])
EXTRACTION = ExtractionResult(raw=EMPTY, kept=EMPTY, dropped=[])
NARRATIVE = Narrative(summary="Solid fit.", interview_topics=["APIs"])


def _patch(monkeypatch):
    monkeypatch.setattr(
        requirement_extraction,
        "extract_job_requirements",
        lambda title, text: EXTRACTION,
    )
    monkeypatch.setattr(narrative, "generate_narrative", lambda *args: NARRATIVE)


def test_analyze_returns_202_pending_then_completes(
    client, db_session, monkeypatch
):
    _patch(monkeypatch)
    user = make_user(db_session)
    make_profile(db_session, user, headline="Dev")
    app = make_application(db_session, user)

    resp = client.post(f"/applications/{app.id}/analyze")

    assert resp.status_code == 202
    body = resp.json()
    assert set(body) == {
        "id", "application_id", "status", "current_step",
        "started_at", "completed_at", "error_message", "created_at",
    }
    assert body["status"] == "PENDING"
    assert body["application_id"] == str(app.id)

    run = client.get(f"/pipeline-runs/{body['id']}")
    assert run.status_code == 200
    assert run.json()["status"] == "COMPLETED"

    analysis = client.get(f"/applications/{app.id}/analysis")
    assert analysis.status_code == 200
    assert analysis.json()["analysis"]["matched_skills"] == []


def test_analyze_unknown_application_404(client):
    resp = client.post(f"/applications/{uuid.uuid4()}/analyze")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Application not found"


def _active_run(db_session, app, created_at):
    run = PipelineRun(
        application_id=app.id, status="RUNNING", created_at=created_at
    )
    db_session.add(run)
    db_session.commit()
    return run


def test_analyze_conflict_when_run_active(client, db_session, monkeypatch):
    _patch(monkeypatch)
    user = make_user(db_session)
    app = make_application(db_session, user)
    active = _active_run(db_session, app, datetime.now(timezone.utc))
    before = db_session.query(PipelineRun).count()

    resp = client.post(f"/applications/{app.id}/analyze")

    assert resp.status_code == 409
    assert db_session.query(PipelineRun).count() == before
    assert (
        resp.json()["detail"] == "Analysis already in progress for this application"
    )
    assert resp.headers["location"] == f"/pipeline-runs/{active.id}"


def test_stale_run_does_not_block(client, db_session, monkeypatch):
    _patch(monkeypatch)
    user = make_user(db_session)
    app = make_application(db_session, user)
    old = _active_run(
        db_session, app, datetime.now(timezone.utc) - timedelta(minutes=20)
    )

    resp = client.post(f"/applications/{app.id}/analyze")

    assert resp.status_code == 202
    db_session.refresh(old)
    assert old.status == "FAILED"
    assert old.error_message == "PipelineError: run went stale"
    assert old.completed_at is not None


def test_unique_index_blocks_second_active_run(db_session):
    user = make_user(db_session)
    app = make_application(db_session, user)
    _active_run(db_session, app, datetime.now(timezone.utc))
    with pytest.raises(IntegrityError):
        pipeline_service.create_pipeline_run(db_session, app)
    db_session.rollback()


def test_analyze_integrity_error_becomes_409(client, db_session, monkeypatch):
    _patch(monkeypatch)
    user = make_user(db_session)
    app = make_application(db_session, user)
    active = _active_run(db_session, app, datetime.now(timezone.utc))
    real = main.find_active_run
    calls = []

    def racing(db, app_id):
        calls.append(1)
        return None if len(calls) == 1 else real(db, app_id)

    monkeypatch.setattr(main, "find_active_run", racing)

    resp = client.post(f"/applications/{app.id}/analyze")

    assert resp.status_code == 409
    assert resp.headers["location"] == f"/pipeline-runs/{active.id}"
    assert (
        resp.json()["detail"] == "Analysis already in progress for this application"
    )
