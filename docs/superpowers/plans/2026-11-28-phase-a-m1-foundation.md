# Phase A · Milestone 1: Testable Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Implementer subagents run with `model: "sonnet"` (owner's request).

**Goal:** Make the existing API testable and safe to change. That means central config, a hardened Gemini client, Alembic migrations stamped onto the hand-made DB, a pytest suite on a separate test DB, fixes to the pipeline failure and privacy bugs, and a new `GET /applications/{id}/analysis`.

**Architecture:** Existing flat module layout stays (`main.py`, `models.py`, …). New `config.py` is the single source of settings. `alembic/` holds migrations: the baseline is hand-written from the live `pg_dump`. `tests/` runs against `TEST_DATABASE_URL`; each test sits inside a rolled-back transaction, and Gemini is always faked.

**Tech Stack:** Python 3.13 (venv at `venv\`), FastAPI 0.141, SQLAlchemy 2.1, Pydantic v2, google-genai 2.28, PostgreSQL 18 (client tools at `C:\Program Files\PostgreSQL\18\bin`), new: `alembic`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-11-25-phase-a-job-matcher-design.md` (sections 6, 7.3, 7.4, 7.5, 8 → milestone 1).

## Global Constraints

- Run Python via `venv\Scripts\python.exe` (Windows). Commands below use `python` to mean that.
- Never hardcode or print secrets. Settings come from env / `.env` only, and `.env` stays git-ignored.
- **No test may touch the live database or call the real Gemini API.**
- Schema changes go through Alembic revisions only. Never use `create_all()`, and never drop the legacy `posts` table.
- `error_message` columns store `f"{type(e).__name__}: {str(e)[:200]}"`, never prompt or résumé text.
- Do not log résumé text or prompt bodies.
- Preserve existing endpoint behaviour (paths, status codes, response shapes) unless a task says otherwise.
- Add new pinned deps to `requirements.txt` (plain ASCII/UTF-8, `name==version`).
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **`TEST_DATABASE_URL` missing or equal to `DATABASE_URL`.** The suite must refuse to run with a clear message and never write to the live DB. Covered by a test in Task 3.
2. **App started without `GEMINI_API_KEY`.** `import main` must still succeed. Analyze must end with both rows `FAILED` and an error that names the missing key. Covered in Tasks 4 and 5.
3. **Gemini returns empty or invalid JSON, or times out.** This must raise `GeminiError` and leave no `ai_analyses` row in `RUNNING`. Covered in Tasks 4 and 5.
4. **Rows created before M1** (`pipeline_run_id` NULL, a stale `RUNNING` analysis). `GET …/analysis` must ignore non-COMPLETED rows and still return the newest COMPLETED one. Covered in Task 6.
5. **Live DB upgrade.** After the stamp and upgrade, the row counts of every table are unchanged and `posts` still exists. Covered by a verification step in Task 6.

---

### Task 1: Central config, pytest setup, move manual scripts

**Files:**
- Create: `config.py`, `pytest.ini`, `tests/__init__.py`, `tests/test_config.py`, `scripts/check_gemini.py`, `scripts/check_context.py`
- Delete (via `git mv`): `test_gemini.py` → `scripts/check_gemini.py`, `test_context.py` → `scripts/check_context.py`
- Modify: `database.py`, `requirements.txt`, `.env.example` (create)

**Interfaces:**
- Produces: `config.Settings` (frozen dataclass) with fields `database_url: str | None`, `test_database_url: str | None`, `gemini_api_key: str | None`, `gemini_model: str = "gemini-3.8-flash"`, `gemini_timeout_seconds: float = 30.0`, `max_resume_mb: int = 5`. `config.get_settings() -> Settings` (cached with `functools.lru_cache`; loads `.env` via `load_dotenv()` once). `config.require(value: str | None, name: str) -> str` raises `RuntimeError(f"{name} is not configured")` when the value is empty.
- Env var names: `DATABASE_URL`, `TEST_DATABASE_URL`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`, `MAX_RESUME_MB`.

- [ ] **Step 1: Install dev deps and pin them**
  Run: `python -m pip install pytest alembic` then append the exact installed `pytest==…`, `alembic==…` (and `Mako==…`, which alembic pulls in) to `requirements.txt`.

- [ ] **Step 2: Move scripts.** `git mv test_gemini.py scripts/check_gemini.py`, and do the same for `test_context.py` → `scripts/check_context.py`. Leave their contents unchanged except for adding `sys.path` insertion of the repo root at the top so they still run as `python scripts/check_gemini.py`.

- [ ] **Step 3: Write `pytest.ini`.**
  ```ini
  [pytest]
  testpaths = tests
  ```

- [ ] **Step 4: Write failing tests in `tests/test_config.py`**
  ```python
  def test_defaults(monkeypatch):
      for k in ["GEMINI_MODEL", "GEMINI_TIMEOUT_SECONDS", "MAX_RESUME_MB"]:
          monkeypatch.delenv(k, raising=False)
      s = config.load_settings(read_dotenv=False)
      assert s.gemini_model == "gemini-3.8-flash"
      assert s.gemini_timeout_seconds == 30.0
      assert s.max_resume_mb == 5

  def test_env_overrides(monkeypatch):
      monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", "12.5")
      assert config.load_settings(read_dotenv=False).gemini_timeout_seconds == 12.5

  def test_require_raises_with_name():
      with pytest.raises(RuntimeError, match="GEMINI_API_KEY is not configured"):
          config.require(None, "GEMINI_API_KEY")
  ```
  Also expose `config.load_settings(read_dotenv: bool = True) -> Settings` (uncached builder). `get_settings()` = cached `load_settings()`.

- [ ] **Step 5:** Run `python -m pytest tests/test_config.py -v`. Expected: FAIL (no module `config`).

- [ ] **Step 6: Implement `config.py`.** Then change `database.py` to build the engine from `require(get_settings().database_url, "DATABASE_URL")`. Keep `engine`, `SessionLocal`, `Base` and `get_db` names unchanged.

- [ ] **Step 7: Create `.env.example`** listing every env var name with placeholder values, with no real secrets.

- [ ] **Step 8:** Run `python -m pytest -v`. Expected: 3 passed, and the moved scripts are not collected.

- [ ] **Step 9: Commit.** `git add -A config.py database.py pytest.ini tests scripts requirements.txt .env.example` and commit `chore: central config, pytest setup, move manual scripts`.

---

### Task 2: Alembic baseline from the live schema, plus a test database

**Files:**
- Create: `alembic.ini`, `alembic/env.py`, `alembic/script.py.mako`, `alembic/versions/0001_baseline.py`
- Modify: `models.py` (align nullability with the live DB)

**Interfaces:**
- Consumes: `config.get_settings()`, `database.Base`.
- Produces: revision id `"0001_baseline"`. `alembic/env.py` URL resolution order: `config.get_main_option("sqlalchemy.url")` if set by the caller → `TEST_DATABASE_URL` when run with `-x db=test` → `DATABASE_URL`. An `include_object` hook excludes table `posts` and its sequence `posts_id_seq`.

- [ ] **Step 1: Scaffold.** Run `python -m alembic init alembic`. Clear `sqlalchemy.url` in `alembic.ini` (leave it blank). Implement the URL resolution and `include_object` in `env.py`. Set `target_metadata = database.Base.metadata` after `import models`.

- [ ] **Step 2: Write `0001_baseline.py` by hand** from the 2026-11-25 schema dump. To regenerate it, run `"C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" --schema-only --no-owner --no-privileges -d <DATABASE_URL> -f <scratch>\schema.sql`, with the URL read from `.env` by a Python wrapper and never echoed. Use `op.execute()` with the dump's DDL for the 3 enum types (`ai_analysis_status`, `application_status`, `pipeline_status`), the 8 tables except `posts`, their PKs, the `skills_name_key` / `users_email_key` uniques, and the 6 named `fk_*` foreign keys with `ON DELETE CASCADE`. Include defaults (`gen_random_uuid()`, `CURRENT_TIMESTAMP`) and `NOT NULL` exactly as dumped. `downgrade()` drops those 8 tables and 3 types in dependency order.

- [ ] **Step 3: Create the test DB.** Run `"C:\Program Files\PostgreSQL\18\bin\createdb.exe"` against the same server, with the DB name taken from `TEST_DATABASE_URL`. Add `TEST_DATABASE_URL=postgresql+psycopg2://…/job_api_test` to `.env` (the owner's local file, which is never committed). Ask the owner for the value if it can't be derived from `DATABASE_URL` by swapping the DB name.

- [ ] **Step 4:** Run `python -m alembic -x db=test upgrade head`. Expected: `Running upgrade  -> 0001_baseline`.

- [ ] **Step 5:** Run `python -m alembic -x db=test check`. Expected at first: differences in `nullable` on timestamp columns (`created_at`, `updated_at`, `applied_at`), because the models don't declare `nullable=False`.

- [ ] **Step 6: Align `models.py`** to the DB. Add `nullable=False` to those timestamp columns (and anything else `check` reports). Add the FK constraint names `fk_*` where `check` complains. Make no type changes.

- [ ] **Step 7:** Run `python -m alembic -x db=test check`. Expected: `No new upgrade operations detected.`

- [ ] **Step 8: Commit** `alembic.ini alembic models.py` with the message `feat: alembic baseline matching live schema`. **Do not stamp the live DB yet** (Task 6).

---

### Task 3: Test harness and characterization tests for existing routes

**Files:**
- Create: `tests/conftest.py`, `tests/factories.py`, `tests/test_applications_api.py`, `tests/test_db_guard.py`
- Modify: `main.py` (remove the duplicate `schemas` import only)

**Interfaces:**
- Consumes: `config.load_settings`, revision `0001_baseline`.
- Produces fixtures: `db_session` (a `Session` bound to a connection inside an outer transaction, `join_transaction_mode="create_savepoint"`, rolled back after each test), and `client` (a `TestClient(main.app)` with `get_db` overridden to yield `db_session`). Factories in `tests/factories.py`: `make_user(db, **kw) -> User`, `make_profile(db, user, **kw) -> UserProfile`, `make_application(db, user, **kw) -> Application`, each of which flushes and returns the object.
- Produces helper: `conftest.resolve_test_db_url(settings) -> str`. It raises `RuntimeError("TEST_DATABASE_URL is not configured")` when unset, and `RuntimeError("TEST_DATABASE_URL must differ from DATABASE_URL")` when equal.

- [ ] **Step 1: Write failing `tests/test_db_guard.py`**
  ```python
  def test_guard_rejects_missing():
      s = Settings(database_url="postgresql://x/a", test_database_url=None, gemini_api_key=None)
      with pytest.raises(RuntimeError, match="TEST_DATABASE_URL is not configured"):
          resolve_test_db_url(s)

  def test_guard_rejects_same_as_live():
      s = Settings(database_url="postgresql://x/a", test_database_url="postgresql://x/a", gemini_api_key=None)
      with pytest.raises(RuntimeError, match="must differ"):
          resolve_test_db_url(s)
  ```

- [ ] **Step 2: Implement `conftest.py`.** A session-scoped engine on `resolve_test_db_url(load_settings())` runs `alembic upgrade head` once, with `sqlalchemy.url` set via `alembic.config.Config.set_main_option`. Then add the per-test `db_session` and `client` fixtures. Run `python -m pytest tests/test_db_guard.py -v`. Expected: 2 passed.

- [ ] **Step 3: Write `tests/test_applications_api.py`** to pin today's behaviour:
  - `test_root` → GET `/` returns 200 with `{"message": "Job Application API is running"}`.
  - `test_create_application_201`: the response has an `id`, `status == "APPLIED"`, and the same `company_name`.
  - `test_create_application_unknown_user_404`: detail `"User not found"`.
  - `test_create_application_missing_field_422`.
  - `test_list_applications_newest_first`.
  - `test_get_application_404` (random UUID): detail `"Application not found"`.
  - `test_update_application_put`.
  - `test_delete_application_204_then_404`.
  - `test_patch_status_valid` (`"INTERVIEW"`) and `test_patch_status_invalid_422` (`"HIRED"`).

- [ ] **Step 4:** Run `python -m pytest -v`. Expected: all pass. A failure here is a real bug in existing code. Report it and don't change behaviour silently.

- [ ] **Step 5:** Remove the duplicate `from schemas import …` line in `main.py`, keeping one import that includes `PipelineRunResponse`. Re-run the suite. Expected: all pass.

- [ ] **Step 6: Commit** `tests main.py` with the message `test: harness on isolated test DB + route characterization tests`.

---

### Task 4: Harden the Gemini service

**Files:**
- Modify: `gemini_service.py`
- Test: `tests/test_gemini_service.py`

**Interfaces:**
- Consumes: `config.get_settings`, `config.require`.
- Produces:
  - `class GeminiError(RuntimeError)`.
  - `get_client() -> genai.Client`: lazy and cached. It calls `require(settings.gemini_api_key, "GEMINI_API_KEY")` at first use, **not at import**. It passes `http_options=types.HttpOptions(timeout=int(settings.gemini_timeout_seconds * 1000))` (milliseconds).
  - `generate_structured(prompt: str, schema: type[T], *, client=None) -> T`, where `T` is a Pydantic `BaseModel`. It keeps the existing `client.interactions.create(model=…, input=prompt, response_format={"type": "text", "mime_type": "application/json", "schema": schema.model_json_schema()})` call and reads `interaction.output_text`. It makes **1 retry** (2 attempts total) on timeout or transient server errors. The implementer confirms the exception classes in the installed `google.genai.errors` / `httpx`, typically `httpx.TimeoutException` and `errors.ServerError`. It does not retry client or 4xx errors. Empty output, invalid JSON, a `ValidationError` or exhausted retries all raise `GeminiError` with a short message and no prompt text.
  - `analyze_application(prompt: str) -> AIAnalysisResult` is kept as a thin wrapper: `generate_structured(prompt, AIAnalysisResult)`.
  - The `MODEL_NAME` constant is removed. The model comes from `get_settings().gemini_model`.

- [ ] **Step 1: Write failing tests.** Use a `FakeClient` whose `.interactions.create` returns or raises from a queue.
  - `test_import_without_api_key`: with `GEMINI_API_KEY` deleted and the settings cache cleared, `importlib.reload(gemini_service)` doesn't raise.
  - `test_get_client_without_key_raises`: raises `RuntimeError` matching `"GEMINI_API_KEY is not configured"`.
  - `test_generate_structured_parses_valid_json`.
  - `test_empty_output_raises_gemini_error`.
  - `test_invalid_json_raises_gemini_error`, and `"resume"`/prompt text is not in `str(err)`.
  - `test_retries_once_on_timeout_then_succeeds`: the fake raises a timeout and then returns valid output. Assert it was called 2 times.
  - `test_gives_up_after_second_timeout`: raises `GeminiError`, called 2 times.
  - `test_no_retry_on_client_error`: called 1 time.

- [ ] **Step 2:** Run `python -m pytest tests/test_gemini_service.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement.** Use `logging.getLogger(__name__)`, and only log the attempt number and exception type.

- [ ] **Step 4:** Run `python -m pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit** `feat: lazy Gemini client with timeout, retry and GeminiError`.

---

### Task 5: Pipeline fixes (failure status, privacy, step order)

**Files:**
- Modify: `pipeline_service.py`, `context_builder.py`
- Test: `tests/test_pipeline.py`, `tests/test_context_builder.py`

**Interfaces:**
- Consumes: `gemini_service.analyze_application`, `config.get_settings`, factories from Task 3.
- Produces:
  - `run_analysis_pipeline(db: Session, application: Application, analyzer: Callable[[str], AIAnalysisResult] = gemini_service.analyze_application) -> PipelineRun`.
  - `PROMPT_VERSION = "v1"` stays in `pipeline_service`, and `model_name` is stored from `get_settings().gemini_model`.
  - `pipeline_service.format_error(e: Exception) -> str`, which returns `f"{type(e).__name__}: {str(e)[:200]}"`.
  - Steps, in order: `LOAD_CONTEXT` → `GENERATE_AI_ANALYSIS` → `STORE_AI_ANALYSIS`, with `current_step` set **before** each step runs.
  - Behaviour on any exception: rollback, then set **both** the pipeline run and the `ai_analyses` row (if one was created) to `FAILED` with `error_message = format_error(e)`, commit, and return the run.
  - `build_application_context` no longer includes `name` or `email`, and the prompt has no `Name:`/`Email:` lines.

- [ ] **Step 1: Write failing tests.**
  - `tests/test_context_builder.py::test_prompt_excludes_name_and_email`: build context from a user named `"Asha Verma"` with email `"asha@example.com"`, and assert neither string is in the prompt.
  - `tests/test_pipeline.py::test_success_marks_both_completed`: the fake analyzer returns a fixed `AIAnalysisResult`. Assert the run is `COMPLETED`, `current_step == "STORE_AI_ANALYSIS"`, `completed_at` is set, and there's exactly one analysis with `status == "COMPLETED"` and `summary` equal to the fake's.
  - `test_analyzer_error_marks_both_failed`: the fake raises `GeminiError("boom")`. The run is `FAILED` with `error_message == "GeminiError: boom"`, and the analysis is `FAILED` with the same message. There are no `RUNNING` analyses.
  - `test_missing_profile_fails_before_analysis`: the run is `FAILED`, the error contains `"User profile not found"`, and there are zero analysis rows.
  - `test_missing_api_key_fails_cleanly`: use the real default analyzer with `GEMINI_API_KEY` removed and the settings cache cleared. The run is `FAILED` and the error contains `"GEMINI_API_KEY is not configured"`. No network call happens.
  - `test_error_message_truncated`: an exception message 1,000 chars long is stored as ≤ 200 + the prefix length.

- [ ] **Step 2:** Run `python -m pytest tests/test_pipeline.py tests/test_context_builder.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement.** Re-fetch the `ai_analyses` row by id after the rollback, then mark it FAILED.

- [ ] **Step 4:** Run `python -m pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit** `fix: mark analysis FAILED on pipeline error, drop PII from prompt`.

---

### Task 6: Link analyses to runs, add `GET /applications/{id}/analysis`, upgrade the live DB

**Files:**
- Create: `alembic/versions/0002_ai_analysis_pipeline_run_id.py`
- Modify: `models.py`, `schemas.py`, `pipeline_service.py`, `main.py`
- Test: `tests/test_analysis_api.py`, plus one assertion added to `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `run_analysis_pipeline` (Task 5) and the fixtures.
- Produces:
  - Column `ai_analyses.pipeline_run_id UUID NULL`, with FK `fk_ai_analysis_pipeline_run` → `pipeline_runs.id` `ON DELETE SET NULL`. Revision `"0002_analysis_run_id"`, with `down_revision = "0001_baseline"`.
  - `schemas.AnalysisResponse`: `id: UUID`, `application_id: UUID`, `pipeline_run_id: UUID | None`, `status: str`, `match_score: float | None`, `required_skills`, `matched_skills`, `missing_skills`, `interview_topics: list[str] | None`, `summary: str | None`, `model_name: str | None`, `prompt_version: str | None`, `created_at: datetime`, with `from_attributes=True`.
  - `schemas.ApplicationAnalysisResponse`: `analysis: AnalysisResponse`, `latest_run: PipelineRunResponse | None`.
  - Route `GET /applications/{application_id}/analysis` → `ApplicationAnalysisResponse`. It returns the newest `ai_analyses` row with `status == "COMPLETED"`, plus the newest `pipeline_runs` row of any status. It returns 404 `"Application not found"` if the app is missing, and 404 `"No completed analysis for this application"` if there's no completed row.

- [ ] **Step 1: Write failing tests** in `tests/test_analysis_api.py`:
  - `test_analysis_404_unknown_application`.
  - `test_analysis_404_when_none_completed`: only a `RUNNING` analysis exists, which mimics pre-M1 data.
  - `test_returns_latest_completed_and_latest_run`: an older COMPLETED analysis, a newer FAILED analysis and a newer FAILED run. The response has the COMPLETED one's id, and `latest_run.status == "FAILED"`.
  - `test_legacy_row_without_run_id`: a COMPLETED analysis with `pipeline_run_id=None` returns 200 with `pipeline_run_id` null.
  - Add to `test_success_marks_both_completed`: `analysis.pipeline_run_id == run.id`.

- [ ] **Step 2:** Run `python -m pytest tests/test_analysis_api.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement** the migration (via `op.add_column` + `op.create_foreign_key`), the model column, setting `pipeline_run_id` when the pipeline creates the analysis, the schemas and the route.

- [ ] **Step 4:** Run `python -m pytest -v` (conftest upgrades the test DB to head), then `python -m alembic -x db=test check`. Expected: all tests pass, and `No new upgrade operations detected.`

- [ ] **Step 5: Commit** `feat: link analyses to runs, GET /applications/{id}/analysis`.

- [ ] **Step 6: STOP. Ask the owner** before touching the live DB. Explain the plan: back up, stamp `0001_baseline` (which only creates the `alembic_version` table), upgrade to `0002` (which adds one nullable column). Continue only on an explicit yes.

- [ ] **Step 7: Back up the live DB** with `pg_dump --format=custom` into `C:\Users\Utsav\db_backups\job_api_<YYYYMMDD>.dump`, outside the repo. Record the row count for each table, `posts` included, using a Python snippet that reads `DATABASE_URL` without printing it.

- [ ] **Step 8:** Run `python -m alembic stamp 0001_baseline`, then `python -m alembic upgrade head`. Expected: `Running upgrade 0001_baseline -> 0002_analysis_run_id`.

- [ ] **Step 9: Verify.** The row counts must be identical to Step 7, `posts` must still exist, and `python -m alembic check` (live) must print `No new upgrade operations detected.`. Then hit `GET /applications/{id}/analysis` from Postman against a real application and report the actual status code.

- [ ] **Step 10:** Final run of `python -m pytest -v`. Report the real pass/fail counts to the owner.
