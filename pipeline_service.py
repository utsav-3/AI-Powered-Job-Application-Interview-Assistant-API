import logging
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy.orm import Session

import gemini_service
from config import ConfigError, get_settings
from context_builder import (
    build_analysis_prompt,
    build_application_context,
)
from models import (
    AIAnalysis,
    Application,
    PipelineRun,
    User,
    UserProfile,
    UserSkill,
)
from schemas import AIAnalysisResult

logger = logging.getLogger(__name__)

PROMPT_VERSION = "v1"


class PipelineError(Exception):
    pass


def format_error(e: Exception) -> str:
    # Allowlist: only messages from our own code are persisted/exposed.
    if isinstance(
        e, (gemini_service.GeminiError, PipelineError, ConfigError)
    ):
        return f"{type(e).__name__}: {str(e)[:200]}"
    return f"{type(e).__name__}: internal error"


def run_analysis_pipeline(
    db: Session,
    application: Application,
    analyzer: Callable[[str], AIAnalysisResult] | None = None,
) -> PipelineRun:
    # Resolved at call time so tests can monkeypatch the real default.
    if analyzer is None:
        analyzer = gemini_service.analyze_application

    pipeline_run = PipelineRun(
        application_id=application.id,
        status="PENDING",
    )
    db.add(pipeline_run)
    db.commit()
    db.refresh(pipeline_run)

    run_id = pipeline_run.id
    application_id = application.id
    user_id = application.user_id
    analysis_id = None
    step = "START"

    try:
        pipeline_run.status = "RUNNING"
        pipeline_run.started_at = datetime.now(timezone.utc)
        step = "LOAD_CONTEXT"
        pipeline_run.current_step = step
        db.commit()

        user = db.get(User, user_id)
        if user is None:
            raise PipelineError("Application owner not found")

        profile = db.get(UserProfile, user_id)
        if profile is None:
            raise PipelineError("User profile not found")

        user_skills = (
            db.query(UserSkill).filter(UserSkill.user_id == user.id).all()
        )

        context = build_application_context(
            application, user, profile, user_skills
        )
        prompt = build_analysis_prompt(context)

        step = "GENERATE_AI_ANALYSIS"
        pipeline_run.current_step = step
        ai_analysis = AIAnalysis(
            application_id=application_id,
            pipeline_run_id=run_id,
            status="RUNNING",
            model_name=get_settings().gemini_model,
            prompt_version=PROMPT_VERSION,
        )
        db.add(ai_analysis)
        db.commit()
        db.refresh(ai_analysis)
        analysis_id = ai_analysis.id

        result = analyzer(prompt)

        step = "STORE_AI_ANALYSIS"
        pipeline_run.current_step = step
        ai_analysis.required_skills = result.required_skills
        ai_analysis.matched_skills = result.matched_skills
        ai_analysis.missing_skills = result.missing_skills
        ai_analysis.interview_topics = result.interview_topics
        ai_analysis.summary = result.summary
        ai_analysis.status = "COMPLETED"

        pipeline_run.status = "COMPLETED"
        pipeline_run.completed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(pipeline_run)
        return pipeline_run

    except Exception as error:
        db.rollback()
        logger.error(
            "Pipeline run %s failed at step %s: %s",
            run_id,
            step,
            type(error).__name__,
        )
        message = format_error(error)

        try:
            run = db.get(PipelineRun, run_id)
            if run is None:
                raise LookupError("pipeline run missing")
            run.status = "FAILED"
            run.current_step = step
            run.completed_at = datetime.now(timezone.utc)
            run.error_message = message

            if analysis_id is not None:
                analysis = db.get(AIAnalysis, analysis_id)
                if analysis is not None:
                    analysis.status = "FAILED"
                    analysis.error_message = message

            db.commit()
            db.refresh(run)
            return run
        except Exception as marking_error:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error(
                "Could not mark pipeline run %s FAILED: %s",
                run_id,
                type(marking_error).__name__,
            )
            raise PipelineError(format_error(error)) from None
