import pytest

import gemini_service
import pipeline_service
from config import Settings
from gemini_service import GeminiError
from models import AIAnalysis, PipelineRun
from pipeline_service import PipelineError, format_error, run_analysis_pipeline
from schemas import AIAnalysisResult
from tests.factories import make_application, make_profile, make_user

FAKE = AIAnalysisResult(
    required_skills=["Python"],
    matched_skills=["Python"],
    missing_skills=[],
    interview_topics=["APIs"],
    summary="Solid fit.",
)


def _setup(db, with_profile=True):
    user = make_user(db)
    if with_profile:
        make_profile(db, user, headline="Dev")
    return make_application(db, user)


def _analyses(db, app):
    return db.query(AIAnalysis).filter(AIAnalysis.application_id == app.id).all()


def test_success_marks_both_completed(db_session):
    app = _setup(db_session)
    run = run_analysis_pipeline(db_session, app, analyzer=lambda p: FAKE)

    assert run.status == "COMPLETED"
    assert run.current_step == "STORE_AI_ANALYSIS"
    assert run.completed_at is not None
    analyses = _analyses(db_session, app)
    assert len(analyses) == 1
    assert analyses[0].status == "COMPLETED"
    assert analyses[0].summary == FAKE.summary
    assert analyses[0].pipeline_run_id == run.id


def test_analyzer_error_marks_both_failed(db_session):
    app = _setup(db_session)

    def boom(prompt):
        raise GeminiError("boom")

    run = run_analysis_pipeline(db_session, app, analyzer=boom)

    assert run.status == "FAILED"
    assert run.error_message == "GeminiError: boom"
    analyses = _analyses(db_session, app)
    assert len(analyses) == 1
    assert analyses[0].status == "FAILED"
    assert analyses[0].error_message == "GeminiError: boom"
    assert not [a for a in analyses if a.status == "RUNNING"]


def test_missing_profile_fails_before_analysis(db_session):
    app = _setup(db_session, with_profile=False)
    run = run_analysis_pipeline(db_session, app, analyzer=lambda p: FAKE)

    assert run.status == "FAILED"
    assert "User profile not found" in run.error_message
    assert _analyses(db_session, app) == []


def test_missing_api_key_fails_cleanly(db_session, monkeypatch):
    monkeypatch.setattr(
        gemini_service,
        "get_settings",
        lambda: Settings(
            database_url=None, test_database_url=None, gemini_api_key=None
        ),
    )
    gemini_service.reset_client()
    try:
        app = _setup(db_session)
        run = run_analysis_pipeline(db_session, app)
    finally:
        gemini_service.reset_client()

    assert run.status == "FAILED"
    assert "GEMINI_API_KEY is not configured" in run.error_message
    analyses = _analyses(db_session, app)
    assert [a.status for a in analyses] == ["FAILED"]


def test_error_message_truncated(db_session):
    app = _setup(db_session)

    def boom(prompt):
        raise PipelineError("x" * 1000)

    run = run_analysis_pipeline(db_session, app, analyzer=boom)

    assert run.error_message == "PipelineError: " + "x" * 200
    assert format_error(PipelineError("y" * 1000)) == "PipelineError: " + "y" * 200


def test_plain_valueerror_from_library_is_generic(db_session):
    app = _setup(db_session)

    def analyzer(prompt):
        raise ValueError("secret resume text")

    run = run_analysis_pipeline(db_session, app, analyzer=analyzer)

    assert run.error_message == "ValueError: internal error"
    assert "secret resume text" not in run.error_message
    assert _analyses(db_session, app)[0].error_message == "ValueError: internal error"


def _boom(prompt):
    raise GeminiError("boom")


def test_marking_commit_failure_raises_sanitized_error(db_session, monkeypatch):
    app = _setup(db_session)
    real_commit = db_session.commit

    def failing_analyzer(prompt):
        def bad_commit():
            raise RuntimeError("db down")

        monkeypatch.setattr(db_session, "commit", bad_commit)
        raise GeminiError("boom")

    try:
        with pytest.raises(PipelineError) as excinfo:
            run_analysis_pipeline(db_session, app, analyzer=failing_analyzer)
        assert str(excinfo.value) == format_error(GeminiError("boom"))
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True
    finally:
        monkeypatch.setattr(db_session, "commit", real_commit)

    # nothing half-written: the FAILED marking was rolled back
    runs = db_session.query(PipelineRun).filter_by(application_id=app.id).all()
    assert [r.status for r in runs] == ["RUNNING"]
    assert [a.status for a in _analyses(db_session, app)] == ["RUNNING"]


def test_missing_run_during_marking_raises_sanitized_error(db_session, monkeypatch):
    app = _setup(db_session)
    real_get = db_session.get

    def analyzer(prompt):
        monkeypatch.setattr(
            db_session,
            "get",
            lambda model, ident, *a, **k: None
            if model is PipelineRun
            else real_get(model, ident, *a, **k),
        )
        raise GeminiError("boom")

    with pytest.raises(PipelineError) as excinfo:
        run_analysis_pipeline(db_session, app, analyzer=analyzer)
    assert str(excinfo.value) == "GeminiError: boom"
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


def test_failure_is_logged_without_message(db_session, caplog, monkeypatch):
    # alembic's fileConfig may have disabled existing loggers in this process
    monkeypatch.setattr(pipeline_service.logger, "disabled", False)
    app = _setup(db_session)

    def analyzer(prompt):
        raise ValueError("SECRET-RESUME-TEXT")

    with caplog.at_level("ERROR", logger="pipeline_service"):
        run_analysis_pipeline(db_session, app, analyzer=analyzer)

    text = caplog.text
    assert "ValueError" in text
    assert "GENERATE_AI_ANALYSIS" in text
    assert "SECRET-RESUME-TEXT" not in text


def test_unexpected_exception_message_is_generic(db_session):
    class Boom(Exception):
        pass

    app = _setup(db_session)

    def analyzer(prompt):
        raise Boom("secret resume text")

    run = run_analysis_pipeline(db_session, app, analyzer=analyzer)

    assert run.error_message == "Boom: internal error"
    analyses = _analyses(db_session, app)
    assert analyses[0].error_message == "Boom: internal error"
    assert "secret resume text" not in run.error_message
