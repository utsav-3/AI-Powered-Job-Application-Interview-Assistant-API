from datetime import datetime
from uuid import UUID
from enum import Enum

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ApplicationStatus(str, Enum):
    APPLIED = "APPLIED"
    SCREENING = "SCREENING"
    INTERVIEW = "INTERVIEW"
    OFFER = "OFFER"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


class ApplicationCreate(BaseModel):
    user_id: UUID
    company_name: str = Field(max_length=150)
    job_title: str = Field(max_length=150)
    job_description: str = Field(max_length=20000)


class ApplicationStatusUpdate(BaseModel):
    status: ApplicationStatus


class ApplicationResponse(BaseModel):
    id: UUID
    user_id: UUID
    company_name: str
    job_title: str
    job_description: str
    status: ApplicationStatus
    applied_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PipelineStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class PipelineRunResponse(BaseModel):
    id: UUID
    application_id: UUID
    status: PipelineStatus
    current_step: str | None
    started_at: datetime | None
    completed_at: datetime | None
    error_message: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AnalysisResponse(BaseModel):
    id: UUID
    application_id: UUID
    pipeline_run_id: UUID | None
    status: str
    match_score: float | None
    required_skills: list[str] | None
    preferred_skills: list[str] | None
    matched_skills: list[str] | None
    missing_skills: list[str] | None
    interview_topics: list[str] | None
    requirement_evidence: list[dict] | None
    summary: str | None
    model_name: str | None
    prompt_version: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ApplicationAnalysisResponse(BaseModel):
    analysis: AnalysisResponse
    latest_run: PipelineRunResponse | None


class JobRequirementItem(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    evidence: str = Field(min_length=1, max_length=500)


class JobRequirements(BaseModel):
    required: list[JobRequirementItem] = Field(max_length=40)
    preferred: list[JobRequirementItem] = Field(max_length=40)


class CandidateSkill(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    evidence: str = Field(min_length=1, max_length=2000)


class CandidateExtraction(BaseModel):
    headline: str | None = Field(default=None, max_length=1000)
    experience_summary: str | None = Field(default=None, max_length=5000)
    education: str | None = Field(default=None, max_length=3000)
    skills: list[CandidateSkill] = Field(max_length=100)

    @field_validator("headline", "experience_summary", "education")
    @classmethod
    def _strip_blank(cls, value):
        if value is None:
            return None
        return value.strip() or None


class Narrative(BaseModel):
    summary: str = Field(max_length=2000)
    interview_topics: list[str] = Field(max_length=15)



class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr = Field(max_length=255)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("email")
    @classmethod
    def _lower_email(cls, v):
        return v.lower()


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    email: str
    created_at: datetime


class UserSkillOut(BaseModel):
    name: str
    source: str


class ProfileOut(BaseModel):
    headline: str | None = None
    experience_summary: str | None = None
    education: str | None = None
    has_resume: bool
    resume_chars: int


class UserDetailResponse(UserResponse):
    profile: ProfileOut | None = None
    skills: list[UserSkillOut]


class ResumeUploadResponse(BaseModel):
    user_id: UUID
    pages: int
    resume_chars: int
    skills_added: list[str]
    skills_kept_manual: list[str]
    skills_dropped: int
    prompt_version: str
