import json
import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy import text

import gemini_service
import pipeline_service
from config import Settings
from gemini_service import GeminiError
from models import AIAnalysis, PipelineRun, Skill, UserSkill
from pipeline_service import (
    PipelineError,
    create_pipeline_run,
    execute_pipeline_run,
    format_error,
    run_analysis_pipeline,
)
from requirement_extraction import ExtractionResult, extract_job_requirements
from schemas import JobRequirementItem, JobRequirements, Narrative
from tests.factories import make_application, make_profile, make_user
from tests.fakes import FakeClient

NARRATIVE = Narrative(summary="Solid fit.", interview_topics=["APIs"])


def item(name):
    return JobRequirementItem(name=name, evidence=f"We need {name}")


def extraction(required=(), preferred=(), dropped=()):
    kept = JobRequirements(
        required=[item(n) for n in required],
        preferred=[item(n) for n in preferred],
    )
    return ExtractionResult(
        raw=kept, kept=kept, dropped=[item(n) for n in dropped]
    )


STANDARD = extraction(
    required=["Python", "PostgreSQL", "Docker"],
    preferred=["AWS"],
    dropped=["Fluff"],
)


def extractor_of(result):
    return lambda title, text: result


def narrator_ok(*args):
    return NARRATIVE


def _setup(db, skills=("postgres", "python"), with_profile=True, **profile):
    user = make_user(db)
    if with_profile:
        make_profile(db, user, headline="Dev", **profile)
    for name in skills:
        skill = Skill(name=name)
        db.add(skill)
        db.flush()
        db.add(UserSkill(user_id=user.id, skill_id=skill.id))
    db.flush()
    return make_application(db, user)


def _analyses(db, app):
    return db.query(AIAnalysis).filter(AIAnalysis.application_id == app.id).all()


def _run(db, app, extractor=None, narrator=narrator_ok):
    return run_analysis_pipeline(
        db, app, extractor=extractor or extractor_of(STANDARD), narrator=narrator
    )


def test_success_stores_deterministic_results(db_session):
    app = _setup(db_session)
    run = _run(db_session, app)

    assert run.status == "COMPLETED"
    assert run.current_step == "STORE_RESULTS"
    assert run.completed_at is not None
    (a,) = _analyses(db_session, app)
    assert a.status == "COMPLETED"
    assert a.pipeline_run_id == run.id
    assert a.required_skills == ["Python", "PostgreSQL", "Docker"]
    assert a.matched_skills == ["Python", "PostgreSQL"]
    assert a.missing_skills == ["Docker"]
    assert a.preferred_skills == ["AWS"]
    assert float(a.match_score) == 66.67
    assert len(a.requirement_evidence) == 4
    assert a.requirement_evidence[0] == {
        "skill": "Python",
        "evidence": "We need Python",
        "level": "required",
    }
    assert a.requirement_evidence[3]["level"] == "preferred"
    assert a.summary == "Solid fit."
    assert a.interview_topics == ["APIs"]
    assert a.prompt_version == "job_requirements_v1+narrative_v1"


def test_steps_run_in_order(db_session, monkeypatch):
    app = _setup(db_session)
    run = create_pipeline_run(db_session, app)
    seen = []

    def current_step():
        # Force a real re-read so intermediate commits are proven.
        db_session.expire_all()
        return db_session.get(PipelineRun, run.id).current_step

    def extractor(title, text):
        seen.append(current_step())
        return STANDARD

    real_match = pipeline_service.match

    def spy_match(*args, **kw):
        seen.append(current_step())
        return real_match(*args, **kw)

    def narrator(*args):
        seen.append(current_step())
        return NARRATIVE

    monkeypatch.setattr(pipeline_service, "match", spy_match)
    done = execute_pipeline_run(
        db_session, run.id, extractor=extractor, narrator=narrator
    )

    assert done.status == "COMPLETED"
    assert seen == [
        "EXTRACT_JOB_REQUIREMENTS",
        "MATCH_SKILLS",
        "GENERATE_NARRATIVE",
    ]


def test_duplicates_are_deduplicated(db_session):
    app = _setup(db_session)
    result = extraction(
        required=["Postgres", "PostgreSQL", "Python"],
        preferred=["python", "AWS"],
    )
    run = _run(db_session, app, extractor=extractor_of(result))

    assert run.status == "COMPLETED"
    (a,) = _analyses(db_session, app)
    assert a.required_skills == ["PostgreSQL", "Python"]
    assert a.preferred_skills == ["AWS"]
    assert len(a.requirement_evidence) == 3
    assert [e["level"] for e in a.requirement_evidence] == [
        "required",
        "required",
        "preferred",
    ]
    assert float(a.match_score) == 100.0


def test_execute_unknown_run_raises(db_session):

    with pytest.raises(PipelineError, match="Pipeline run not found"):
        execute_pipeline_run(db_session, uuid.uuid4())


def test_narrator_cannot_change_lists(db_session):
    app = _setup(db_session)

    def narrator(*args):
        return Narrative(
            summary="You know Docker and Kubernetes.",
            interview_topics=["Docker"],
        )

    _run(db_session, app, narrator=narrator)
    (a,) = _analyses(db_session, app)
    assert a.matched_skills == ["Python", "PostgreSQL"]
    assert a.missing_skills == ["Docker"]


def test_narrator_receives_no_resume_text(db_session):
    app = _setup(db_session, resume_text="SECRET-RESUME")
    received = []

    def narrator(*args):
        received.extend(args)
        return NARRATIVE

    _run(db_session, app, narrator=narrator)

    assert received
    for arg in received:
        assert "SECRET-RESUME" not in repr(arg)


def test_invented_requirement_never_matched(db_session):
    app = _setup(db_session, skills=("python", "kubernetes"))
    app.job_description = "We need Python experience for this role."
    db_session.flush()
    payload = json.dumps(
        {
            "required": [
                {"name": "Python", "evidence": "need Python experience"},
                {"name": "Kubernetes", "evidence": "run Kubernetes clusters"},
            ],
            "preferred": [],
        }
    )
    fake = FakeClient([payload])

    run = _run(
        db_session,
        app,
        extractor=lambda t, j: extract_job_requirements(t, j, client=fake),
    )

    assert run.status == "COMPLETED"
    (a,) = _analyses(db_session, app)
    assert "Kubernetes" not in a.required_skills
    assert "Kubernetes" not in a.matched_skills
    assert a.required_skills == ["Python"]


def test_no_requirements_completes_with_null_score(db_session):
    app = _setup(db_session)
    run = _run(db_session, app, extractor=extractor_of(extraction()))

    assert run.status == "COMPLETED"
    (a,) = _analyses(db_session, app)
    assert a.match_score is None
    assert a.required_skills == []
    assert a.requirement_evidence == []


def test_zero_candidate_skills_all_missing(db_session):
    app = _setup(db_session, skills=())
    run = _run(db_session, app)

    assert run.status == "COMPLETED"
    (a,) = _analyses(db_session, app)
    assert a.matched_skills == []
    assert a.missing_skills == ["Python", "PostgreSQL", "Docker"]
    assert float(a.match_score) == 0.0


def test_missing_profile_still_completes(db_session):
    app = _setup(db_session, with_profile=False)
    run = _run(db_session, app)

    assert run.status == "COMPLETED"
    assert _analyses(db_session, app)[0].status == "COMPLETED"


def test_extractor_gemini_error_fails_at_extract_step(db_session):
    app = _setup(db_session)

    def boom(title, text):
        raise GeminiError("boom")

    run = _run(db_session, app, extractor=boom)

    assert run.status == "FAILED"
    assert run.error_message == "GeminiError: boom"
    assert run.completed_at is not None
    assert run.current_step == "EXTRACT_JOB_REQUIREMENTS"
    (a,) = _analyses(db_session, app)
    assert a.status == "FAILED"
    assert a.error_message == "GeminiError: boom"


def test_narrator_error_fails_at_narrative_step(db_session):
    app = _setup(db_session)

    def boom(*args):
        raise GeminiError("narrate boom")

    run = _run(db_session, app, narrator=boom)

    assert run.status == "FAILED"
    assert run.current_step == "GENERATE_NARRATIVE"
    assert run.error_message == "GeminiError: narrate boom"
    (a,) = _analyses(db_session, app)
    assert a.status == "FAILED"
    assert a.matched_skills is None


def test_execute_non_pending_run_is_noop(db_session, caplog):
    app = _setup(db_session)
    run = _run(db_session, app)
    assert run.status == "COMPLETED"
    called = []

    with caplog.at_level("WARNING", logger="pipeline_service"):
        again = execute_pipeline_run(
            db_session,
            run.id,
            extractor=lambda t, j: called.append(1),
            narrator=narrator_ok,
        )

    assert again.status == "COMPLETED"
    assert called == []
    assert str(run.id) in caplog.text
    assert len(_analyses(db_session, app)) == 1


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
    assert [a.status for a in _analyses(db_session, app)] == ["FAILED"]


def test_error_message_truncated(db_session):
    app = _setup(db_session)

    def boom(title, text):
        raise PipelineError("x" * 1000)

    run = _run(db_session, app, extractor=boom)

    assert run.error_message == "PipelineError: " + "x" * 200
    assert format_error(PipelineError("y" * 1000)) == "PipelineError: " + "y" * 200


def test_plain_valueerror_from_library_is_generic(db_session):
    app = _setup(db_session)

    def extractor(title, text):
        raise ValueError("secret resume text")

    run = _run(db_session, app, extractor=extractor)

    assert run.error_message == "ValueError: internal error"
    assert "secret resume text" not in run.error_message
    assert _analyses(db_session, app)[0].error_message == "ValueError: internal error"


def test_marking_commit_failure_raises_sanitized_error(db_session, monkeypatch):
    app = _setup(db_session)
    real_commit = db_session.commit

    def failing_extractor(title, text):
        def bad_commit():
            raise RuntimeError("db down")

        monkeypatch.setattr(db_session, "commit", bad_commit)
        raise GeminiError("boom")

    try:
        with pytest.raises(PipelineError) as excinfo:
            _run(db_session, app, extractor=failing_extractor)
        assert str(excinfo.value) == format_error(GeminiError("boom"))
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__ is True
    finally:
        monkeypatch.setattr(db_session, "commit", real_commit)

    runs = db_session.query(PipelineRun).filter_by(application_id=app.id).all()
    assert [r.status for r in runs] == ["RUNNING"]
    assert [a.status for a in _analyses(db_session, app)] == ["RUNNING"]


def test_missing_run_during_marking_raises_sanitized_error(db_session, monkeypatch):
    app = _setup(db_session)
    real_get = db_session.get

    def extractor(title, text):
        monkeypatch.setattr(
            db_session,
            "get",
            lambda model, ident, *a, **k: None
            if model is PipelineRun
            else real_get(model, ident, *a, **k),
        )
        raise GeminiError("boom")

    with pytest.raises(PipelineError) as excinfo:
        _run(db_session, app, extractor=extractor)
    assert str(excinfo.value) == "GeminiError: boom"
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


def test_failure_is_logged_without_message(db_session, caplog):
    app = _setup(db_session)

    def extractor(title, text):
        raise ValueError("SECRET-RESUME-TEXT")

    with caplog.at_level("ERROR", logger="pipeline_service"):
        _run(db_session, app, extractor=extractor)

    text = caplog.text
    assert "ValueError" in text
    assert "EXTRACT_JOB_REQUIREMENTS" in text
    assert "SECRET-RESUME-TEXT" not in text


def test_unexpected_exception_message_is_generic(db_session):
    class Boom(Exception):
        pass

    app = _setup(db_session)

    def extractor(title, text):
        raise Boom("secret resume text")

    run = _run(db_session, app, extractor=extractor)

    assert run.error_message == "Boom: internal error"
    assert _analyses(db_session, app)[0].error_message == "Boom: internal error"
    assert "secret resume text" not in run.error_message


def test_oversized_requirements_rejected():
    with pytest.raises(ValidationError):
        JobRequirements(required=[item(f"s{i}") for i in range(41)], preferred=[])


def test_reaped_run_is_not_overwritten_with_completed(db_session):
    user = make_user(db_session)
    make_profile(db_session, user, headline="Dev")
    app = make_application(db_session, user)
    run = create_pipeline_run(db_session, app)

    def reaping_narrator(*args):
        db_session.execute(
            text(
                "UPDATE pipeline_runs SET status='FAILED', "
                "error_message='PipelineError: run went stale' "
                "WHERE id = :id"
            ),
            {"id": run.id},
        )
        db_session.commit()
        return NARRATIVE

    result = execute_pipeline_run(
        db_session,
        run.id,
        extractor=extractor_of(STANDARD),
        narrator=reaping_narrator,
    )

    assert result.status == "FAILED"
    assert result.error_message == "PipelineError: run went stale"
    analysis = (
        db_session.query(AIAnalysis)
        .filter(AIAnalysis.pipeline_run_id == run.id)
        .one()
    )
    assert analysis.status == "FAILED"
    assert analysis.error_message == "PipelineError: run went stale"
    assert analysis.summary is None
    assert analysis.matched_skills is None


def test_requirement_evidence_is_stored_unescaped(db_session):
    user = make_user(db_session)
    make_profile(db_session, user, headline="Dev")
    app = make_application(db_session, user)
    run = create_pipeline_run(db_session, app)
    kept = JobRequirements(
        required=[
            JobRequirementItem(
                name="Python", evidence="Experience &lt;3 years with Python"
            )
        ],
        preferred=[],
    )
    result = execute_pipeline_run(
        db_session,
        run.id,
        extractor=lambda *a: ExtractionResult(raw=kept, kept=kept, dropped=[]),
        narrator=lambda *a: NARRATIVE,
    )
    assert result.status == "COMPLETED"
    analysis = (
        db_session.query(AIAnalysis)
        .filter(AIAnalysis.pipeline_run_id == run.id)
        .one()
    )
    assert analysis.requirement_evidence[0]["evidence"] == (
        "Experience <3 years with Python"
    )
