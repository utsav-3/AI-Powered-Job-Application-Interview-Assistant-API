"""baseline: reproduces the hand-created live schema (excluding legacy posts)

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-28
"""
from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TYPE public.ai_analysis_status AS ENUM (
        'PENDING', 'RUNNING', 'COMPLETED', 'FAILED')""")
    op.execute("""CREATE TYPE public.application_status AS ENUM (
        'APPLIED', 'SCREENING', 'INTERVIEW', 'OFFER', 'REJECTED', 'WITHDRAWN')""")
    op.execute("""CREATE TYPE public.pipeline_status AS ENUM (
        'PENDING', 'RUNNING', 'COMPLETED', 'FAILED')""")

    op.execute("""CREATE TABLE public.users (
        id uuid DEFAULT gen_random_uuid() NOT NULL,
        name character varying(100) NOT NULL,
        email character varying(255) NOT NULL,
        created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        CONSTRAINT users_pkey PRIMARY KEY (id),
        CONSTRAINT users_email_key UNIQUE (email)
    )""")
    op.execute("""CREATE TABLE public.skills (
        id uuid DEFAULT gen_random_uuid() NOT NULL,
        name character varying(100) NOT NULL,
        created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        CONSTRAINT skills_pkey PRIMARY KEY (id),
        CONSTRAINT skills_name_key UNIQUE (name)
    )""")
    op.execute("""CREATE TABLE public.user_profiles (
        user_id uuid NOT NULL,
        headline character varying(200),
        experience_summary text,
        education text,
        resume_text text,
        created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        CONSTRAINT user_profiles_pkey PRIMARY KEY (user_id),
        CONSTRAINT fk_user_profiles_user FOREIGN KEY (user_id)
            REFERENCES public.users(id) ON DELETE CASCADE
    )""")
    op.execute("""CREATE TABLE public.user_skills (
        user_id uuid NOT NULL,
        skill_id uuid NOT NULL,
        proficiency character varying(50),
        years_experience numeric(4,1),
        created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        CONSTRAINT user_skills_pkey PRIMARY KEY (user_id, skill_id),
        CONSTRAINT fk_user_skills_skill FOREIGN KEY (skill_id)
            REFERENCES public.skills(id) ON DELETE CASCADE,
        CONSTRAINT fk_user_skills_user FOREIGN KEY (user_id)
            REFERENCES public.users(id) ON DELETE CASCADE
    )""")
    op.execute("""CREATE TABLE public.applications (
        id uuid DEFAULT gen_random_uuid() NOT NULL,
        user_id uuid NOT NULL,
        company_name character varying(150) NOT NULL,
        job_title character varying(150) NOT NULL,
        job_description text NOT NULL,
        status public.application_status DEFAULT 'APPLIED'::public.application_status NOT NULL,
        applied_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        CONSTRAINT applications_pkey PRIMARY KEY (id),
        CONSTRAINT fk_applications_user FOREIGN KEY (user_id)
            REFERENCES public.users(id) ON DELETE CASCADE
    )""")
    op.execute("""CREATE TABLE public.ai_analyses (
        id uuid DEFAULT gen_random_uuid() NOT NULL,
        application_id uuid NOT NULL,
        status public.ai_analysis_status DEFAULT 'PENDING'::public.ai_analysis_status NOT NULL,
        match_score numeric(5,2),
        required_skills jsonb,
        matched_skills jsonb,
        missing_skills jsonb,
        interview_topics jsonb,
        summary text,
        model_name character varying(100),
        prompt_version character varying(50),
        error_message text,
        created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        CONSTRAINT ai_analyses_pkey PRIMARY KEY (id),
        CONSTRAINT fk_ai_analysis_application FOREIGN KEY (application_id)
            REFERENCES public.applications(id) ON DELETE CASCADE
    )""")
    op.execute("""CREATE TABLE public.pipeline_runs (
        id uuid DEFAULT gen_random_uuid() NOT NULL,
        application_id uuid NOT NULL,
        status public.pipeline_status DEFAULT 'PENDING'::public.pipeline_status NOT NULL,
        current_step character varying(100),
        started_at timestamp with time zone,
        completed_at timestamp with time zone,
        error_message text,
        created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
        CONSTRAINT pipeline_runs_pkey PRIMARY KEY (id),
        CONSTRAINT fk_pipeline_run_application FOREIGN KEY (application_id)
            REFERENCES public.applications(id) ON DELETE CASCADE
    )""")


def downgrade() -> None:
    for table in (
        "pipeline_runs",
        "ai_analyses",
        "applications",
        "user_skills",
        "user_profiles",
        "skills",
        "users",
    ):
        op.execute(f"DROP TABLE public.{table}")
    for enum in ("pipeline_status", "application_status", "ai_analysis_status"):
        op.execute(f"DROP TYPE public.{enum}")
