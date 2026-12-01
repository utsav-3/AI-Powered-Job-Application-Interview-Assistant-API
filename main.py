from fastapi import FastAPI, Depends, HTTPException, status, BackgroundTasks
from sqlalchemy import func, literal
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from uuid import UUID

from database import get_db, get_session_factory
from models import User, Application, AIAnalysis, PipelineRun
from pipeline_service import (
    create_pipeline_run,
    find_active_run,
    reap_if_stale,
    run_pipeline_job,
)
from schemas import   UserCreate, UserResponse, UserDetailResponse, ProfileOut, UserSkillOut, ApplicationCreate, ApplicationResponse, ApplicationStatusUpdate, PipelineRunResponse, ApplicationAnalysisResponse


app = FastAPI(
    title="Job Application API",
    description="API for managing job applications",
    version="1.0.0"
)


@app.get("/")
def root():
    return {
        "message": "Job Application API is running"
    }


def _find_user_by_email(db: Session, email: str):
    return db.query(User).filter(func.lower(User.email) == func.lower(literal(email))).first()


@app.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED
)
def create_user(payload: UserCreate, db: Session = Depends(get_db)):
    conflict = HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Email already registered"
    )
    if _find_user_by_email(db, payload.email) is not None:
        raise conflict

    user = User(name=payload.name, email=payload.email)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict
    db.refresh(user)
    return user


@app.get(
    "/users/{user_id}",
    response_model=UserDetailResponse
)
def get_user(user_id: UUID, db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    profile = None
    if user.profile is not None:
        text = user.profile.resume_text or ""
        profile = ProfileOut(
            headline=user.profile.headline,
            experience_summary=user.profile.experience_summary,
            education=user.profile.education,
            has_resume=bool(text),
            resume_chars=len(text),
        )
    skills = sorted(
        (UserSkillOut(name=us.skill.name, source=us.source) for us in user.skills),
        key=lambda s: s.name,
    )
    return UserDetailResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        created_at=user.created_at,
        profile=profile,
        skills=skills,
    )


@app.post(
    "/applications",
    response_model=ApplicationResponse,
    status_code=status.HTTP_201_CREATED
)
def create_application(
    application: ApplicationCreate,
    db: Session = Depends(get_db)
):    
    # Check that the user exists
    user = db.get(User, application.user_id)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Create application object
    new_application = Application(
        user_id=application.user_id,
        company_name=application.company_name,
        job_title=application.job_title,
        job_description=application.job_description
    )

    # Add to database
    db.add(new_application)

    # Save transaction
    db.commit()

    # Load generated values such as UUID, status, timestamps
    db.refresh(new_application)

    return new_application


@app.get(
    "/applications",
    response_model=list[ApplicationResponse]
)
def get_applications(
    db: Session = Depends(get_db)
):
    applications = (
        db.query(Application)
        .order_by(Application.created_at.desc())
        .all()
    )
    return applications
@app.get(
    "/applications/{application_id}",
    response_model=ApplicationResponse
)
def get_application(
    application_id: UUID,
    db: Session = Depends(get_db)
):
    application = (
        db.query(Application)
        .filter(Application.id == application_id)
        .first()
    )

    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found"
        )

    return application
@app.put(
    "/applications/{application_id}",
    response_model=ApplicationResponse
)
def update_application(
    application_id: UUID,
    application: ApplicationCreate,
    db: Session = Depends(get_db)
):
    existing_application = (
        db.query(Application)
        .filter(Application.id == application_id)
        .first()
    )

    if existing_application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found"
        )

    # Make sure the new user exists
    user = db.get(User, application.user_id)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    existing_application.user_id = application.user_id
    existing_application.company_name = application.company_name
    existing_application.job_title = application.job_title
    existing_application.job_description = application.job_description

    db.commit()
    db.refresh(existing_application)

    return existing_application
@app.delete(
    "/applications/{application_id}",
    status_code=status.HTTP_204_NO_CONTENT
)
def delete_application(
    application_id: UUID,
    db: Session = Depends(get_db)
):
    application = (
        db.query(Application)
        .filter(Application.id == application_id)
        .first()
    )

    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found"
        )

    db.delete(application)
    db.commit()

    return None
@app.patch(
    "/applications/{application_id}/status",
    response_model=ApplicationResponse
)
def update_application_status(
    application_id: UUID,
    status_update: ApplicationStatusUpdate,
    db: Session = Depends(get_db)
):
    application = (
        db.query(Application)
        .filter(Application.id == application_id)
        .first()
    )

    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found"
        )

    application.status = status_update.status.value

    db.commit()
    db.refresh(application)

    return application
@app.post(
    "/applications/{application_id}/analyze",
    response_model=PipelineRunResponse,
    status_code=status.HTTP_202_ACCEPTED
)
def analyze_application(
    application_id: UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    session_factory=Depends(get_session_factory)
):

    application = (
        db.query(Application)
        .filter(Application.id == application_id)
        .first()
    )

    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found"
        )

    def in_progress(active_run):
        headers = (
            {"Location": f"/pipeline-runs/{active_run.id}"}
            if active_run is not None
            else None
        )
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Analysis already in progress for this application",
            headers=headers
        )

    active = find_active_run(db, application_id)
    if active is not None:
        raise in_progress(active)

    try:
        pipeline_run = create_pipeline_run(db, application)
    except IntegrityError:
        db.rollback()
        raise in_progress(find_active_run(db, application_id))

    background_tasks.add_task(
        run_pipeline_job,
        pipeline_run.id,
        session_factory
    )

    return pipeline_run


@app.get(
    "/pipeline-runs/{run_id}",
    response_model=PipelineRunResponse
)
def get_pipeline_run(
    run_id: UUID,
    db: Session = Depends(get_db)
):
    pipeline_run = db.get(PipelineRun, run_id)

    if pipeline_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pipeline run not found"
        )

    reap_if_stale(db, pipeline_run)

    return pipeline_run


@app.get(
    "/applications/{application_id}/analysis",
    response_model=ApplicationAnalysisResponse
)
def get_application_analysis(
    application_id: UUID,
    db: Session = Depends(get_db)
):
    application = db.get(Application, application_id)

    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found"
        )

    analysis = (
        db.query(AIAnalysis)
        .filter(
            AIAnalysis.application_id == application_id,
            AIAnalysis.status == "COMPLETED"
        )
        .order_by(AIAnalysis.created_at.desc(), AIAnalysis.id.desc())
        .first()
    )

    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No completed analysis for this application"
        )

    latest_run = (
        db.query(PipelineRun)
        .filter(PipelineRun.application_id == application_id)
        .order_by(PipelineRun.created_at.desc(), PipelineRun.id.desc())
        .first()
    )

    return {"analysis": analysis, "latest_run": latest_run}
