import logging
import uuid
from datetime import datetime, timedelta, timezone

import pipeline_service
from models import AIAnalysis, PipelineRun
from tests.factories import make_application, make_user


def test_get_pipeline_run_200(client, db_session):
    user = make_user(db_session)
    app = make_application(db_session, user)
    run = PipelineRun(application_id=app.id, status="PENDING")
    db_session.add(run)
    db_session.commit()

    resp = client.get(f"/pipeline-runs/{run.id}")

    assert resp.status_code == 200
    assert resp.json()["id"] == str(run.id)
    assert resp.json()["status"] == "PENDING"


def test_get_pipeline_run_404(client):
    resp = client.get(f"/pipeline-runs/{uuid.uuid4()}")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Pipeline run not found"


def test_run_pipeline_job_swallows_errors(monkeypatch, caplog):
    def boom(db, run_id):
        raise RuntimeError("secret-detail")

    monkeypatch.setattr(pipeline_service, "execute_pipeline_run", boom)

    class Factory:
        def __call__(self):
            return self

        def __enter__(self):
            return object()

        def __exit__(self, *a):
            return False

    with caplog.at_level(logging.ERROR):
        result = pipeline_service.run_pipeline_job(uuid.uuid4(), Factory())

    assert result is None
    assert "RuntimeError" in caplog.text
    assert "secret-detail" not in caplog.text


def _running(db_session, minutes_old, status="RUNNING"):
    user = make_user(db_session)
    app = make_application(db_session, user)
    run = PipelineRun(
        application_id=app.id,
        status=status,
        created_at=datetime.now(timezone.utc) - timedelta(minutes=minutes_old),
    )
    db_session.add(run)
    db_session.commit()
    analysis = AIAnalysis(
        application_id=app.id,
        pipeline_run_id=run.id,
        status="RUNNING",
        model_name="m",
        prompt_version="v",
    )
    db_session.add(analysis)
    db_session.commit()
    return run, analysis


def test_get_reaps_stale_running_run(client, db_session):
    run, analysis = _running(db_session, 20)

    resp = client.get(f"/pipeline-runs/{run.id}")

    assert resp.status_code == 200
    assert resp.json()["status"] == "FAILED"
    assert resp.json()["error_message"] == "PipelineError: run went stale"
    db_session.refresh(analysis)
    assert analysis.status == "FAILED"
    assert analysis.error_message == "PipelineError: run went stale"


def test_get_leaves_fresh_running_run(client, db_session):
    run, analysis = _running(db_session, 5)

    resp = client.get(f"/pipeline-runs/{run.id}")

    assert resp.json()["status"] == "RUNNING"
    db_session.refresh(analysis)
    assert analysis.status == "RUNNING"


def test_reaper_does_not_overwrite_completed_run(db_session):
    run, _ = _running(db_session, 20, status="COMPLETED")

    assert pipeline_service.reap_if_stale(db_session, run) is False
    db_session.refresh(run)
    assert run.status == "COMPLETED"
