# Phase A — Measurable Résumé-to-Job Matching Pipeline (Design)

Date: 2026-11-25
Status: Draft, awaiting approval

## 1. Intent and why

The owner finished an IT engineering degree in July 2026 and is applying for
**AI/ML and AI-engineer roles as a fresher**. This project is their portfolio piece.
It has to:

- read well as one or two résumé lines, and
- survive an interviewer asking "walk me through it" and "how do you know it works?"

So it needs to show skills an AI-engineer interviewer looks for: **reliable**
LLM features with grounding, structured output, failure handling and,
above all, **measured accuracy**. The owner also wants to keep showing the
skills they already learned: FastAPI, PostgreSQL, SQLAlchemy, Pydantic and Postman.

The owner is learning as they go. Each change has to stay small enough to
understand and explain.

## 2. Goals, non-goals, anti-goals

**Goals (Phase A)**
1. Upload a résumé PDF and extract its text, with validation and clear errors.
2. Use Gemini to extract a structured candidate profile, validated with Pydantic.
3. Use Gemini to extract job requirements, keeping only those backed by evidence in the job description.
4. Match candidate skills to job requirements with **deterministic Python**, never with the LLM.
5. Store analysis results and pipeline status in PostgreSQL.
6. Provide API endpoints for creating users and applications, uploading a résumé, running analysis and reading results back.
7. Add automated tests covering routes, matching, validation failures and pipeline errors.
8. Build an evaluation dataset of about 25 **real** job posts, labelled by the owner, plus an evaluation script that reports precision, recall, F1 and exact match, and compares prompt versions.
9. Write a README covering setup, environment variables, the database, the API, architecture, evaluation method and limitations.

**Non-goals (Phase A)**
- Semantic search, RAG, pgvector. These belong to Phase B, which starts only after Phase A is tested and documented.
- Frontend UI, authentication, deployment.
- Agent frameworks, LangChain or task queues (Celery, Redis). They add nothing here.

**Anti-goals (count as failure even if everything runs)**
- Any accuracy claim or "improvement" without a measured, reproducible result behind it.
- The LLM deciding which skills are matched or missing.
- Résumé contents or personal data in git, in logs, or sent to Gemini without need (for example the name or email).
- Silently dropping or overwriting existing code or database data.

## 3. Constraints

- Stack stays as it is: Python, FastAPI, PostgreSQL, SQLAlchemy 2.x, Pydantic v2, `google-genai`, Postman.
- The existing tables were **created by hand**: there's no `create_all`, and enums use `create_type=False`. Schema changes must go through migrations without touching existing data.
- Secrets live only in `.env`, which is git-ignored and was never committed (verified).
- Windows development machine. Code must not assume a POSIX shell.
- Work proceeds one milestone at a time. Tests run after each milestone and the actual output is reported.

## 4. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A** | Measurable résumé-to-job pipeline with evaluation (~3–4 weeks) | Finished, demonstrable, measurable result. No RAG yet. |
| B | A + pgvector semantic search / RAG (~5–6 weeks) | Covers the top AI interview topic, but takes longer to show anything. |
| C | Polish only: background jobs, tests, README (~1–2 weeks) | Fast, but adds no AI depth for AI roles. |

**Chosen: A first, built so B can be added on top later.** The owner picked this.
A produces a finished project with a measured accuracy number, which is rare for a
fresher, within about a month. B follows afterwards as Phase B.

## 5. Decisions made with the owner

- FastAPI, PostgreSQL and Postman remain central. pytest is added alongside Postman.
- The evaluation uses the **owner's own real job posts and résumé**.
- The owner **labels the expected answers before seeing any AI output** for those posts, so the labels are blind.
- Matching is deterministic Python (the owner's requirement 6).

## 6. Current state (as inspected)

- `main.py`: CRUD for applications, a status PATCH, and `POST /applications/{id}/analyze` that runs synchronously.
- `pipeline_service.py`: creates a `PipelineRun`, builds context, calls Gemini, and saves to `ai_analyses`.
- `context_builder.py`: builds the prompt, including the candidate's **name and email**.
- `gemini_service.py`: creates the client **at import** and raises if the key is missing. No timeout.
- `models.py`: users, user_profiles, skills, user_skills, applications, ai_analyses, pipeline_runs.
- `test_gemini.py` and `test_context.py` are manual scripts that hit the real API and database.

**Known bugs to fix in M1:**
1. No endpoint returns the analysis.
2. When the pipeline fails, the `ai_analyses` row stays `RUNNING`.
3. The app can't import without `GEMINI_API_KEY`, which blocks tests.
4. The `test_*.py` scripts would be picked up by pytest.
5. The LLM produces the matched and missing lists.
6. Personal data (name, email) goes into the prompt.
7. No migrations.
8. `MODEL_NAME` is duplicated, `match_score` is never filled, there's a duplicate import, and `current_step` is set out of order.

## 7. Design

### 7.1 Request flow (target)

```
POST /users/{id}/resume (PDF)
  → validate (type, magic bytes, ≤5 MB, has text)
  → pypdf text → user_profiles.resume_text
  → Gemini: CandidateExtraction (Pydantic) → skills / user_skills (source='resume')

POST /applications/{id}/analyze  → 202 + PipelineRun (PENDING)
  background task, own DB session:
   1 LOAD_CONTEXT
   2 EXTRACT_JOB_REQUIREMENTS   Gemini → JobRequirements, each with evidence quote
                                Python drops any item whose quote isn't in the JD
   3 MATCH_SKILLS               Python: normalize → set intersection/difference → match_score
   4 GENERATE_NARRATIVE         Gemini: summary + interview topics, GIVEN the fixed lists
   5 STORE_RESULTS              ai_analyses COMPLETED; pipeline_runs COMPLETED
  any error → both rows FAILED with a sanitized error_message

GET /pipeline-runs/{id}              → status/progress
GET /applications/{id}/analysis      → latest analysis (404 if none)
```

### 7.2 Modules (new or changed)

- `config.py`: reads settings from env (`DATABASE_URL`, `GEMINI_API_KEY`, `GEMINI_MODEL` defaulting to the current model, `GEMINI_TIMEOUT_SECONDS`=30, `MAX_RESUME_MB`=5). One source of truth.
- `gemini_service.py`: **lazy** client creation, a timeout, one retry on transient or timeout errors, and a `GeminiError` exception. A generic `generate_structured(prompt, schema)` validates the output with Pydantic and raises on invalid JSON.
- `prompts/`: versioned prompt templates (`job_requirements_v1`, `_v2`, `candidate_v1`, `narrative_v1`). The version string is stored in `ai_analyses.prompt_version`.
- `resume_service.py`: PDF validation and text extraction (pypdf), plus candidate extraction.
- `skill_normalizer.py`: lowercase, trim and strip punctuation; an alias map (for example `postgres→postgresql`, `js→javascript`, `k8s→kubernetes`) kept in one dict/JSON file that can grow. **The same normalizer is used by both matching and evaluation.**
- `matching.py`: pure functions `match(candidate_skills, required, preferred) → MatchResult(matched, missing, extra, score)`. Score = matched_required / required × 100. Returns 0 with a flag if no requirements are found. No I/O.
- `pipeline_service.py`: reworked around the five steps above.
- `context_builder.py`: no longer sends name or email.
- `main.py`: new routes, a 202 response for analyze, and the duplicate import removed. Routes may later be split into `routers/`; that's left to the builder.

### 7.3 Data model and migrations

- **Alembic** is introduced. The baseline revision is written by hand from a `pg_dump --schema-only` of the live database, taken 2026-11-25. That dump is the source of truth, not models.py. The baseline is **stamped** on the existing database, so nothing is altered. Later changes come as small revisions.
  - The dump shows server-side defaults (`gen_random_uuid()`, `CURRENT_TIMESTAMP`, `NOT NULL` timestamps) and named FKs (`fk_*`). The baseline reproduces these exactly. models.py gets `server_default`s to match where it differs.
  - The live DB contains a legacy `posts` table that isn't in models.py. **The builder's call:** leave it untouched. Exclude it from the baseline and from autogenerate (`include_object`), and never drop it.
- `ai_analyses.pipeline_run_id` (nullable FK → pipeline_runs, `ON DELETE SET NULL`) links each analysis to the run that produced it. Old rows stay NULL.
- New columns:
  - `user_skills.source` (`'manual'|'resume'`, default `'manual'`). **Owner's call (proposed, not yet objected to):** résumé skills fill the existing tables, and a manual entry wins when both exist.
  - `ai_analyses.preferred_skills` JSONB.
  - `ai_analyses.requirement_evidence` JSONB, holding the skill→quote mapping.
- `ai_analyses.match_score` is now populated.
- The original PDF is **not stored**. Only the extracted text is kept.

**Résumé re-upload and profile rules (the builder's call, to protect hand-entered data):**
- A `user_profiles` row is created if none exists.
- `resume_text` is always replaced by the latest upload.
- `headline`, `experience_summary` and `education` are filled **only when empty**. Non-empty values are never overwritten.
- On re-upload, the user's earlier `source='resume'` skills are deleted and replaced, in one transaction. `source='manual'` skills are never touched. If a résumé skill matches an existing manual one, the manual row is kept as it is.

**Analysis and run rules (the builder's call):**
- `GET /applications/{id}/analysis` returns the **latest COMPLETED** analysis plus a `latest_run` summary (id, status, error). That way a failed re-run doesn't hide a good earlier result. It returns 404 if there's never been a completed analysis.
- `POST …/analyze` returns **409** if a run for that application is already PENDING or RUNNING.

### 7.4 Reliability and privacy

- Gemini calls: a timeout, one retry, and Pydantic validation. Invalid output marks the step FAILED and leaves no partial lists.
- `error_message` stores the exception type plus a short message, never the prompt or résumé text.
- **Résumé redaction before Gemini (the builder's call):** a `redact_contact_info()` step removes emails, phone numbers and URLs from résumé text before candidate extraction, with its own unit tests. The narrative step receives **no résumé text**, only the skill lists and the job text. The README states the remaining limitation: the name and address may still appear in what's sent, because they can't be removed reliably with rules.
- `logging` replaces prints. Résumé text and prompt bodies are never logged.
- Upload errors: 415 for a non-PDF, 413 when too large, 422 when there's no extractable text (for example a scanned PDF), 404 for an unknown user.

### 7.5 Testing

- pytest + FastAPI `TestClient`.
- **A separate Postgres test database** (`TEST_DATABASE_URL`), because the models use Postgres-only types (UUID, JSONB, ENUM). The schema is created by `alembic upgrade head`. Each test runs in a rolled-back transaction.
- Gemini is **always faked** in tests, through a swappable function or dependency. No test calls the real API.
- Coverage: matching and normalization (unit), PDF validation (good PDF, wrong type, too big, empty text), routes (CRUD, upload, analyze 202, analysis GET, 404s), pipeline failures (Gemini timeout, invalid JSON, missing profile → both rows FAILED), and the evidence filter dropping invented requirements.
- The existing manual scripts move to `scripts/` (for example `scripts/check_gemini.py`) so pytest ignores them. Their behaviour is kept.

### 7.6 Evaluation

- `eval/data/`: **git-ignored**. Holds the owner's 25 real job posts, their résumé, and the labels.
- `eval/examples/`: 2–3 **synthetic** pairs, committed, so anyone can run the script.
- `eval/LABELING.md`: the labelling guide. It covers required versus preferred ("nice to have" counts as preferred), one skill per line, canonical names via the normalizer, and not inferring skills that aren't written in the post.
- Format: one JSON file per job: `{id, source_note, job_text, expected_required: [...], expected_preferred: [...]}`. An optional résumé file: `{resume_text_path, expected_skills: [...]}`.
- `eval/run_eval.py --prompt-version v1 v2 --split dev|test [--data eval/data]`: runs **job-requirement extraction** on every post in the split and prints a comparison table. Results go to `eval/results/<timestamp>.json` (git-ignored), recording the model, the prompt version, the split, the normalizer version and the date.

**Scoring rules (the builder's call):**
- Everything is scored on canonical names after normalization.
- **The headline metric is the required set:** precision, recall and F1 of the predicted required skills against the expected required skills, reported micro (pooled) and macro (per-post average).
- The preferred set is scored the same way and reported separately.
- A secondary "any-mention" score combines required and preferred into one set. A skill put in the wrong bucket counts as an FP+FN in the headline score but as a hit in any-mention. Both are reported.
- **Scoring uses the pipeline's stored output, after the evidence filter,** because that's what users see. The raw pre-filter output is also scored, so the filter's effect is visible.
- Exact match per post means the predicted **required** set equals the expected one exactly.

**Avoiding overfitting (the builder's call):**
- The 25 posts are split once, at random with a fixed seed, into **dev (10)** and **test (15)**. The split is recorded in `eval/data/split.json`.
- Prompt v2 and every alias-map addition are developed by looking **only at dev** results.
- Each prompt version and the normalizer are **frozen** (with the version recorded) before a test-split run.
- The README reports test-split numbers only, and states how many test runs were made.
- Résumé extraction is scored separately and reported as n=1 (or n=small). The README states this limitation plainly.
- Matching is deterministic, so unit tests cover it rather than the evaluation.
- **Process rule:** the owner labels all 25 posts **before** anyone runs the analyzer on them. The README only reports numbers that `run_eval.py` actually produced.

### 7.7 README

The README covers setup on Windows and in general, `.env` variables, creating the database and running `alembic upgrade`, a run command, an API table with a Postman collection reference, an architecture diagram (the request flow), the evaluation method and results table, limitations, and a Phase B roadmap.

## 8. Milestones (each ends with tests run and reported)

1. **Foundation:** config, lazy Gemini with timeout, pytest and a test DB, moving the scripts, Alembic baseline + stamp, fixing the failure-status bug, removing personal data from the prompt, and `GET /applications/{id}/analysis`.
2. **Deterministic matching:** normalizer, `matching.py`, job-requirement extraction with an evidence filter, the five-step pipeline, a background task, and `GET /pipeline-runs/{id}`.
3. **Résumé upload:** validation, pypdf, candidate extraction, the `user_skills.source` migration, and a minimal `POST /users` + `GET /users/{id}`.
4. **Evaluation:** labelling guide (delivered early, so the owner can label in parallel from M1 onward), data format, synthetic examples, `run_eval.py`, and a v1 vs v2 prompt comparison on the owner's labelled data.
5. **Docs:** README and an updated Postman collection.

## 9. Left to the builder

Exact file layout inside the modules (for example a `routers/` split), alias map contents, the exact retry and backoff values, test fixture structure, and the wording of the prompts (as long as the versions are tracked).
