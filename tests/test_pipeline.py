import gemini_service
from config import Settings
from gemini_service import GeminiError
from models import AIAnalysis
from pipeline_service import format_error, run_analysis_pipeline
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
        raise ValueError("x" * 1000)

    run = run_analysis_pipeline(db_session, app, analyzer=boom)

    assert run.error_message == "ValueError: " + "x" * 200
    assert format_error(ValueError("y" * 1000)) == "ValueError: " + "y" * 200
