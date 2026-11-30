import logging
from datetime import datetime, timedelta, timezone
from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

import gemini_service
import narrative
import requirement_extraction
from config import ConfigError, get_settings
from matching import match
from models import (
    AIAnalysis,
    Application,
    PipelineRun,
    Skill,
    User,
    UserSkill,
)
from narrative import NARRATIVE_VERSION
from requirement_extraction import JOB_REQUIREMENTS_VERSION, unescape_evidence
from skill_normalizer import canonical, normalize_key

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=15)

PROMPT_VERSION = f"{JOB_REQUIREMENTS_VERSION}+{NARRATIVE_VERSION}"


class PipelineError(Exception):
    pass


def format_error(e: Exception) -> str:
    # Allowlist: only messages from our own code are persisted/exposed.
    if isinstance(
        e, (gemini_service.GeminiError, PipelineError, ConfigError)
    ):
        return f"{type(e).__name__}: {str(e)[:200]}"
    return f"{type(e).__name__}: internal error"


def _dedupe(items, exclude_keys: set, level: str):
    """Canonicalize, drop duplicates (first wins) and keys in exclude_keys."""
    names: list[str] = []
    evidence: list[dict] = []
    seen = set(exclude_keys)
    for item in items:
        name = canonical(item.name)
        key = normalize_key(name)
        if not key or key in seen:
            continue
        seen.add(key)
        names.append(name)
        evidence.append(
            {"skill": name, "evidence": unescape_evidence(item.evidence), "level": level}
        )
    return names, evidence


def create_pipeline_run(db: Session, application: Application) -> PipelineRun:
    pipeline_run = PipelineRun(
        application_id=application.id,
        status="PENDING",
    )
    db.add(pipeline_run)
    db.commit()
    db.refresh(pipeline_run)
    return pipeline_run


STALE_MESSAGE = "PipelineError: run went stale"


def reap_if_stale(
    db: Session, run: PipelineRun, now: datetime | None = None
) -> bool:
    """Fail a PENDING/RUNNING run older than STALE_AFTER. True if reaped."""
    if run.status not in ("PENDING", "RUNNING"):
        return False
    now = now or datetime.now(timezone.utc)
    created = run.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if created >= now - STALE_AFTER:
        return False
    result = db.execute(
        update(PipelineRun)
        .where(
            PipelineRun.id == run.id,
            PipelineRun.status.in_(["PENDING", "RUNNING"]),
        )
        .values(
            status="FAILED", error_message=STALE_MESSAGE, completed_at=now
        )
    )
    reaped = result.rowcount == 1
    if reaped:
        db.execute(
            update(AIAnalysis)
            .where(
                AIAnalysis.pipeline_run_id == run.id,
                AIAnalysis.status.notin_(["COMPLETED", "FAILED"]),
            )
            .values(status="FAILED", error_message=STALE_MESSAGE)
        )
    db.commit()
    db.refresh(run)
    return reaped


def find_active_run(db: Session, application_id: UUID) -> PipelineRun | None:
    active = (
        db.query(PipelineRun)
        .filter(
            PipelineRun.application_id == application_id,
            PipelineRun.status.in_(["PENDING", "RUNNING"]),
        )
        .order_by(PipelineRun.created_at.desc(), PipelineRun.id.desc())
        .all()
    )
    now = datetime.now(timezone.utc)
    for run in active:
        reap_if_stale(db, run, now)
    for run in active:
        if run.status in ("PENDING", "RUNNING"):
            return run
    return None


def run_pipeline_job(
    run_id: UUID, session_factory: Callable[[], Session]
) -> None:
    try:
        with session_factory() as db:
            execute_pipeline_run(db, run_id)
    except Exception as error:
        logger.error(
            "Background pipeline job %s crashed: %s",
            run_id,
            type(error).__name__,
        )


def run_analysis_pipeline(
    db: Session,
    application: Application,
    *,
    extractor=None,
    narrator=None,
) -> PipelineRun:
    pipeline_run = create_pipeline_run(db, application)
    return execute_pipeline_run(
        db, pipeline_run.id, extractor=extractor, narrator=narrator
    )


def execute_pipeline_run(
    db: Session,
    run_id: UUID,
    *,
    extractor=None,
    narrator=None,
) -> PipelineRun:
    # Resolved at call time so tests can monkeypatch the real defaults.
    if extractor is None:
        extractor = requirement_extraction.extract_job_requirements
    if narrator is None:
        narrator = narrative.generate_narrative

    pipeline_run = db.get(PipelineRun, run_id)
    if pipeline_run is None:
        raise PipelineError("Pipeline run not found")
    if pipeline_run.status != "PENDING":
        logger.warning(
            "Pipeline run %s is %s, not PENDING; skipping",
            run_id,
            pipeline_run.status,
        )
        return pipeline_run

    application_id = pipeline_run.application_id
    analysis_id = None
    step = "START"

    try:
        pipeline_run.status = "RUNNING"
        pipeline_run.started_at = datetime.now(timezone.utc)
        step = "LOAD_CONTEXT"
        pipeline_run.current_step = step
        db.commit()

        application = db.get(Application, application_id)
        if application is None:
            raise PipelineError("Application not found")
        user = db.get(User, application.user_id)
        if user is None:
            raise PipelineError("Application owner not found")

        candidate_skills = [
            name
            for (name,) in db.query(Skill.name)
            .join(UserSkill, UserSkill.skill_id == Skill.id)
            .filter(UserSkill.user_id == user.id)
            .all()
        ]
        job_title = application.job_title
        company_name = application.company_name
        job_text = application.job_description

        step = "EXTRACT_JOB_REQUIREMENTS"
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

        extraction = extractor(job_title, job_text)
        kept = extraction.kept

        step = "MATCH_SKILLS"
        pipeline_run.current_step = step
        db.commit()
        required, required_evidence = _dedupe(kept.required, set(), "required")
        preferred, preferred_evidence = _dedupe(
            kept.preferred, {normalize_key(n) for n in required}, "preferred"
        )
        match_result = match(candidate_skills, required, preferred)

        step = "GENERATE_NARRATIVE"
        pipeline_run.current_step = step
        db.commit()
        story = narrator(
            job_title, company_name, job_text, required, preferred, match_result
        )

        step = "STORE_RESULTS"
        # Lock the row and confirm a reaper has not failed this run meanwhile.
        current_status = db.execute(
            select(PipelineRun.status)
            .where(PipelineRun.id == run_id)
            .with_for_update()
        ).scalar_one()
        if current_status != "RUNNING":
            db.rollback()
            logger.warning(
                "Pipeline run %s is no longer RUNNING; discarding results",
                run_id,
            )
            db.execute(
                update(AIAnalysis)
                .where(
                    AIAnalysis.id == analysis_id,
                    AIAnalysis.status.notin_(["COMPLETED", "FAILED"]),
                )
                .values(status="FAILED", error_message=STALE_MESSAGE)
            )
            db.commit()
            run = db.get(PipelineRun, run_id)
            db.refresh(run)
            return run
        pipeline_run.current_step = step
        ai_analysis.required_skills = required
        ai_analysis.preferred_skills = preferred
        ai_analysis.matched_skills = match_result.matched
        ai_analysis.missing_skills = match_result.missing
        ai_analysis.match_score = (
            None if match_result.no_requirements else match_result.score
        )
        ai_analysis.requirement_evidence = (
            required_evidence + preferred_evidence
        )
        ai_analysis.interview_topics = story.interview_topics
        ai_analysis.summary = story.summary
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
