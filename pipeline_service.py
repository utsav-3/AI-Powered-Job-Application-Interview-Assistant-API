from datetime import datetime, timezone
from typing import Callable

from sqlalchemy.orm import Session

import gemini_service
from config import get_settings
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

PROMPT_VERSION = "v1"


def format_error(e: Exception) -> str:
    return f"{type(e).__name__}: {str(e)[:200]}"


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

    try:
        pipeline_run.status = "RUNNING"
        pipeline_run.started_at = datetime.now(timezone.utc)
        pipeline_run.current_step = "LOAD_CONTEXT"
        db.commit()

        user = db.get(User, user_id)
        if user is None:
            raise ValueError("Application owner not found")

        profile = db.get(UserProfile, user_id)
        if profile is None:
            raise ValueError("User profile not found")

        user_skills = (
            db.query(UserSkill).filter(UserSkill.user_id == user.id).all()
        )

        context = build_application_context(
            application, user, profile, user_skills
        )
        prompt = build_analysis_prompt(context)

        pipeline_run.current_step = "GENERATE_AI_ANALYSIS"
        ai_analysis = AIAnalysis(
            application_id=application_id,
            status="RUNNING",
            model_name=get_settings().gemini_model,
            prompt_version=PROMPT_VERSION,
        )
        db.add(ai_analysis)
        db.commit()
        db.refresh(ai_analysis)
        analysis_id = ai_analysis.id

        result = analyzer(prompt)

        pipeline_run.current_step = "STORE_AI_ANALYSIS"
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
        message = format_error(error)

        run = db.get(PipelineRun, run_id)
        run.status = "FAILED"
        run.error_message = message

        if analysis_id is not None:
            analysis = db.get(AIAnalysis, analysis_id)
            if analysis is not None:
                analysis.status = "FAILED"
                analysis.error_message = message

        db.commit()
        db.refresh(run)
        return run
