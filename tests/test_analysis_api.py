import uuid
from datetime import datetime, timedelta, timezone

from models import AIAnalysis, PipelineRun
from tests.factories import make_application, make_user

BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _app(db):
    return make_application(db, make_user(db))


def _analysis(db, app, status, minutes, run_id=None, **kw):
    a = AIAnalysis(
        application_id=app.id,
        status=status,
        pipeline_run_id=run_id,
        created_at=BASE + timedelta(minutes=minutes),
        **kw,
    )
    db.add(a)
    db.flush()
    return a


def _run(db, app, status, minutes):
    r = PipelineRun(
        application_id=app.id,
        status=status,
        created_at=BASE + timedelta(minutes=minutes),
    )
    db.add(r)
    db.flush()
    return r


def test_analysis_404_unknown_application(client):
    r = client.get(f"/applications/{uuid.uuid4()}/analysis")
    assert r.status_code == 404
    assert r.json()["detail"] == "Application not found"


def test_analysis_404_when_none_completed(client, db_session):
    app = _app(db_session)
    _analysis(db_session, app, "RUNNING", 0)
    r = client.get(f"/applications/{app.id}/analysis")
    assert r.status_code == 404
    assert r.json()["detail"] == "No completed analysis for this application"


def test_returns_latest_completed_and_latest_run(client, db_session):
    app = _app(db_session)
    old_run = _run(db_session, app, "COMPLETED", 0)
    _analysis(db_session, app, "COMPLETED", -10, summary="older")
    done = _analysis(
        db_session, app, "COMPLETED", 5, run_id=old_run.id,
        match_score=75.5, summary="ok",
    )
    _analysis(db_session, app, "FAILED", 10)
    _run(db_session, app, "FAILED", 10)

    r = client.get(f"/applications/{app.id}/analysis")
    assert r.status_code == 200
    body = r.json()
    assert body["analysis"]["id"] == str(done.id)
    assert body["analysis"]["pipeline_run_id"] == str(old_run.id)
    assert body["analysis"]["match_score"] == 75.5
    assert body["latest_run"]["status"] == "FAILED"


def test_legacy_row_without_run_id(client, db_session):
    app = _app(db_session)
    _analysis(db_session, app, "COMPLETED", 0)
    r = client.get(f"/applications/{app.id}/analysis")
    assert r.status_code == 200
    assert r.json()["analysis"]["pipeline_run_id"] is None
    assert r.json()["latest_run"] is None
