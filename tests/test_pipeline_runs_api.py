import logging
import uuid

import pipeline_service
from models import PipelineRun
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
