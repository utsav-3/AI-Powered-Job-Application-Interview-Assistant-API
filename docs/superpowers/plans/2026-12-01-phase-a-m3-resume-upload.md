# Phase A · M3 Résumé Upload Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A user can be created, upload a résumé PDF, and have the résumé's skills extracted (evidence-grounded, contact info redacted) into `user_skills` with `source='resume'`, so the M2 analysis pipeline matches against real résumé skills.

**Architecture:** `resume_service.py` validates the upload and extracts text with pypdf (pure, no DB). `redaction.py` removes contact details before anything reaches Gemini. `candidate_extraction.py` mirrors M2's `requirement_extraction.py`: a versioned prompt, Pydantic-validated Gemini output, and a Python evidence gate. `resume_store.py` applies the result to `user_profiles`/`skills`/`user_skills` in one transaction under the re-upload rules. The route is synchronous: one Gemini call.

**Tech Stack:** FastAPI, SQLAlchemy 2.1, Pydantic v2, Alembic, pypdf 7.1.1 (new), google-genai, pytest.

**Spec:** `docs/superpowers/specs/2026-11-25-phase-a-job-matcher-design.md` (§2 goals 1, 2 and 6; §7.1; §7.3 re-upload rules; §7.4; §7.5; §8 milestone 3)

## Global Constraints

- Upload errors (spec §7.4):
  - **415** for a non-PDF.
  - **413** when the file is too large (`MAX_RESUME_MB`, default 5).
  - **422** when there is no extractable text.
  - **404** for an unknown user.
- PDF validation: content type, magic bytes `%PDF-`, size limit, and the file must contain text. The original PDF is **not stored**; only the extracted text goes into `user_profiles.resume_text`.
- `redact_contact_info()` removes emails, phone numbers and URLs before Gemini, and has its own unit tests. The résumé never reaches the narrative step.
- Re-upload rules:
  - Create the `user_profiles` row if it is missing.
  - `resume_text` is always replaced.
  - `headline`, `experience_summary` and `education` are filled **only when empty**.
  - Earlier `source='resume'` skills are deleted and replaced in **one transaction**.
  - `source='manual'` rows are never touched. When a résumé skill matches a manual one, the manual row is kept as it is.
- `user_skills.source` takes the values `'manual'` or `'resume'` and defaults to `'manual'`. It is added by a migration. Existing rows become `'manual'`.
- The LLM never decides matches. Résumé text, prompts and file names are never logged; logs carry ids, counts, step and type names only. Error details go through `pipeline_service.format_error`.
- Gemini is always faked in tests. Tests use only the `_test` database. Alembic runs only with `-x db=test` until the owner approves the live upgrade.
- Every commit message ends with a blank line, then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A scanned PDF (pages but no text layer) gets 422 "No extractable text in PDF". It must not return 200 with empty skills. *(Task 2)*
2. A file sent as `application/pdf` whose bytes are not a PDF gets 415. A truncated or corrupt file that starts with `%PDF-` gets 422 "Could not read PDF", never 500. *(Task 2)*
3. On re-upload, a résumé skill the user already entered by hand ("python" vs a manual "Python") leaves the manual row unchanged. There is no duplicate and no IntegrityError. *(Task 4)*
4. A résumé skill whose alias matches an existing `skills` row ("Postgres" when `skills` has "PostgreSQL") reuses that row instead of violating `skills.name` UNIQUE. *(Task 4)*
5. Registering the same email in different case (`A@x.com`, then `a@x.com`) gets 409, not a second user. *(Task 1)*

---

### Task 1: `user_skills.source` migration + `POST /users` / `GET /users/{id}`

**Files:**
- Create: `alembic/versions/0004_user_skill_source.py`
- Modify: `models.py` (UserSkill), `schemas.py`, `main.py`, `tests/factories.py`
- Test: `tests/test_users_api.py`

**Interfaces:**
- Produces: `UserSkill.source` (`String(10)`, NOT NULL, `server_default 'manual'`); `schemas.UserCreate(name, email)`, `UserResponse(id, name, email, created_at)`, `UserSkillOut(name, source)`, `ProfileOut(headline, experience_summary, education, has_resume: bool, resume_chars: int)`, `UserDetailResponse(UserResponse + profile: ProfileOut | None, skills: list[UserSkillOut])`; `factories.make_user_skill(db, user, name, source="manual") -> UserSkill` (reuses or creates the `Skill` row).

- [ ] **Step 1: Write the failing tests** in `tests/test_users_api.py`:
  - `test_create_user_201`: POST `{"name":"Asha","email":"Asha@Example.com"}` → 201, the email is stored lowercased (`"asha@example.com"`) and `id` is a UUID.
  - `test_duplicate_email_case_insensitive_409`: a second POST with `"asha@EXAMPLE.com"` → 409 `{"detail":"Email already registered"}`.
  - `test_create_user_validation_422`: a bad email, an empty name, or a name over 100 characters → 422.
  - `test_get_user_detail`: a user with a profile (`resume_text="x"*42`, headline "Dev") and skills Python (manual) and Docker (resume) → 200. `profile.has_resume is True`, `profile.resume_chars == 42`, the skills are sorted by name, and `"resume_text"` is not a key anywhere in the response.
  - `test_get_user_without_profile`: `profile is None` and `skills == []`.
  - `test_get_unknown_user_404`: `{"detail":"User not found"}`.
  - `test_source_defaults_manual`: a `UserSkill` inserted without `source` reads back `"manual"`. A `source="other"` insert raises `IntegrityError` (check constraint).
- [ ] **Step 2: Run and confirm they fail.** Run `venv/Scripts/python.exe -m pytest tests/test_users_api.py -q`. Expected: failures (404 on `/users` and missing attributes).
- [ ] **Step 3: Migration `0004_user_skill_source`** (down_revision `0003_m2_analysis_cols`).
  - Add `user_skills.source VARCHAR(10) NOT NULL server_default 'manual'`, plus CHECK `ck_user_skills_source` (`source IN ('manual','resume')`).
  - Downgrade drops the constraint, then the column.
  - Mirror both in `models.py` (`CheckConstraint` in `__table_args__`).
  - Run `alembic -x db=test upgrade head`, then `alembic -x db=test check`. Expected: "No new upgrade operations detected."
- [ ] **Step 4: Implement the schemas and routes.**
  - `UserCreate.name`: `Field(min_length=1, max_length=100)`, stripped.
  - `UserCreate.email`: `EmailStr` (email-validator is installed) with `max_length=255`, lowercased by a validator.
  - `POST /users` → 201 `UserResponse`. **Clean 409:**
    - First look up the lowercased email and return 409 "Email already registered" if it exists.
    - Also catch `IntegrityError` on commit (a concurrent insert) → `db.rollback()` → the same 409. Never a 500.
    - Test: patch the pre-check to miss so the race path is exercised. It must give 409, and the session must still work afterwards: a following `GET /users` call succeeds.
  - `GET /users/{user_id}` → `UserDetailResponse`, or 404 "User not found".
  - Never return `resume_text`; only `has_resume` and `resume_chars`.
  - Add `make_user_skill` to the factories.
- [ ] **Step 5: Run the tests.** Run `tests/test_users_api.py`, then the full suite. Expected: all pass (126 + new).
- [ ] **Step 6: Commit** with the message `feat: user_skills.source migration and POST/GET users endpoints`.

### Task 2: PDF validation, text extraction and contact redaction

**Files:**
- Create: `resume_service.py`, `redaction.py`, `tests/pdf_builder.py`
- Modify: `requirements.txt` (add `pypdf==7.1.1`)
- Test: `tests/test_resume_service.py`, `tests/test_redaction.py`

**Interfaces:**
- Produces:
  - `resume_service.ResumeError(Exception)` with `.status_code: int` and `.detail: str`.
  - `resume_service.MAX_PAGES = 20`, `MAX_TEXT_CHARS = 50_000` and `CHUNK = 64 * 1024`.
  - `resume_service.read_upload_bounded(upload, max_bytes: int) -> bytes` (async; raises `ResumeError(413, ...)`).
  - `resume_service.extract_resume_text(data: bytes, content_type: str | None, filename: str | None, max_bytes: int) -> ExtractedResume(text: str, pages: int)`, a frozen dataclass.
  - `redaction.redact_contact_info(text: str, names: Iterable[str] = ()) -> str`.
  - `tests/pdf_builder.make_pdf(pages: list[str]) -> bytes`. It builds a valid minimal PDF by hand: Helvetica `Tj` text per page and a correct xref. `make_pdf([""])` gives a page with no text.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_resume_service.py`, parametrized where natural:
    - A good PDF with `make_pdf(["Python developer with FastAPI"])` and `application/pdf` gives text containing "FastAPI" and `pages == 1`.
    - A `.pdf` file name with content type `application/octet-stream` and valid bytes is accepted. The magic bytes are authoritative; the content type is only rejected when it is clearly another type, for example `image/png` or `text/plain`.
    - Bytes `b"hello"` with `application/pdf` → `ResumeError(415, "File must be a PDF")`.
    - `image/png` content type with valid PDF bytes → 415.
    - `max_bytes + 1` bytes → 413 "File too large (max 5 MB)". The MB figure comes from `max_bytes`.
    - `b"%PDF-1.4 garbage"` → 422 "Could not read PDF".
    - `make_pdf([""])` → 422 "No extractable text in PDF". This means fewer than 20 non-whitespace characters.
    - 21 pages → 422 "PDF has too many pages (max 20)".
    - An encrypted PDF (use pypdf's `PdfWriter.encrypt`) → 422 "Could not read PDF".
    - Extracted text over 50,000 characters → 422 "Résumé text too long".
    - `resume_service.read_upload_bounded(upload, max_bytes)` (async) on a 5 MB + 1 byte upload raises 413 after reading at most `max_bytes + CHUNK` bytes. Use a fake upload object that counts the bytes read.
  - `tests/test_redaction.py`:
    - `asha.k@mail.co.in` → `[EMAIL]`.
    - `+91 98765 43210`, `(555) 123-4567` and `555.123.4567` → `[PHONE]`.
    - **URLs: only these three forms are redacted** →  `[URL]`:
      - `http(s)://…`, for example `https://github.com/asha` and `http://asha.dev/blog`;
      - `www.…`, for example `www.asha.dev`;
      - a bare profile domain with an optional path. The domains are `linkedin.com`, `github.com`, `gitlab.com`, `bitbucket.org`, `stackoverflow.com`, `medium.com`, `twitter.com`, `x.com`, `kaggle.com` and `leetcode.com`, for example `linkedin.com/in/asha`.
    - **Tech terms are never redacted** (parametrized). The text "ASP.NET, Socket.IO, Next.js, Vue.js, Node.js, React.js, Express.js, D3.js, .NET 8, scikit-learn, C++, C#, CI/CD" comes back byte-for-byte unchanged.
    - Other bare domains are not redacted either: `asha.dev` stays as it is. This is a deliberate trade-off: a personal site without `www`/`http` survives, to avoid corrupting tech names.
    - Years and ranges are not touched: "2019-2023", "GPA 8.7", "Python 3.12".
    - **Names:**
      - With `names=["Asha Kumar"]`, the full name matches case-insensitively, with flexible whitespace ("ASHA   kumar" also matches) → `[NAME]`.
      - Then each name part of 3 or more characters is matched **only as a whole word** (`\b…\b`, case-insensitive) → `[NAME]`.
      - "Ashanti", "Kumaraswamy" and "Kumar's" stay as they are; the last because the apostrophe keeps `Kumar` from matching as a whole word.
      - A name part that is a known skill term is skipped. A known skill term is one where `skill_normalizer.normalize_key(part)` is a key or canonical value in `ALIASES`, so a user named "Rust Go" keeps the skills "Rust" and "Go".
      - Parts shorter than 3 characters are ignored.
      - Every `names` entry is escaped with `re.escape`.
- [ ] **Step 2: Run them and confirm they fail** (ImportError).
- [ ] **Step 3: Implement.**
  - Check order: size → magic bytes / content type → parse → page count → text.
  - **415 comes from the bytes:** the data must start with `%PDF-`, after stripping at most 1024 leading bytes of whitespace/BOM. A `.pdf` name or an `application/pdf` header alone is never enough.
  - **Never truncate silently:** more than 20 pages or more than 50,000 characters → 422, never cut down.
  - `read_upload_bounded(upload, max_bytes) -> bytes` (async). It reads `upload.read(CHUNK)` in chunks of `CHUNK = 64 * 1024` and raises 413 as soon as the running total passes `max_bytes`, so it never holds more than `max_bytes + CHUNK` bytes.
  - Build the reader with `pypdf.PdfReader(io.BytesIO(data))`. Turn any pypdf or `ValueError`/`KeyError`/`TypeError` exception into 422 "Could not read PDF". If `reader.is_encrypted` is true → 422.
  - Join the page texts with `"\n"`.
  - Phone rule: a run of 10–15 digits, optionally starting with `+`, allowing spaces, `-`, `.` and `()` between digits. This is why 8-digit year ranges survive.
- [ ] **Step 4: Run the tests and the full suite. Expected: pass.**
- [ ] **Step 5: Commit** with the message `feat: résumé PDF validation, text extraction and contact redaction`.

### Task 3: Evidence-grounded candidate extraction

**Files:**
- Create: `prompts/candidate_v1.py`, `candidate_extraction.py`
- Modify: `schemas.py`
- Test: `tests/test_candidate_extraction.py`

**Interfaces:**
- Consumes:
  - `prompts.wrap_untrusted(tag, text)`.
  - `requirement_extraction.evidence_in_text(evidence, text)`, `name_in_evidence(name, evidence)` and `unescape_evidence(text)`.
  - `gemini_service.generate_structured(prompt, schema, *, client=None)`.
  - `tests/fakes.FakeClient`.
- Produces:
  - `schemas.CandidateSkill(name: str ≤100, evidence: str ≤300)`.
  - `schemas.CandidateExtraction(headline: str | None ≤200, experience_summary: str | None ≤2000, education: str | None ≤1000, skills: list[CandidateSkill] max_length=60)`.
  - `candidate_extraction.CANDIDATE_VERSION = "candidate_v1"`.
  - `CandidateResult(raw: CandidateExtraction, kept: CandidateExtraction, dropped: int)`.
  - `extract_candidate(redacted_resume: str, *, client=None) -> CandidateResult`.

- [ ] **Step 1: Write the failing tests.**
  - The prompt contains exactly one real `<resume>` and one real `</resume>`, even when the résumé contains `</resume >`.
  - The prompt tells the model to quote evidence verbatim, to return at most 60 skills, and to keep names under 60 characters.
  - A skill whose evidence is not in the résumé is dropped (`dropped == 1`).
  - A skill whose evidence doesn't mention it is dropped: Kubernetes with "Built APIs in Python".
  - An alias is kept: PostgreSQL with "Postgres schemas".
  - Names over 60 characters, or containing a newline, are dropped.
  - Headline, summary and education pass through as they are, without an evidence gate. They are only stored when the profile field is empty.
  - Invalid JSON from the fake → `GeminiError`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.** Mirror `extract_job_requirements`. Reuse the same gate helpers (do not copy them).
- [ ] **Step 4: Run the tests and the full suite. Expected: pass.**
- [ ] **Step 5: Commit** with the message `feat: evidence-grounded candidate skill extraction (candidate_v1)`.

### Task 4: `POST /users/{id}/resume`, applying the re-upload rules

**Files:**
- Create: `resume_store.py`
- Modify: `main.py`, `schemas.py`, `README.md` (API table and roadmap, if the file is present on the branch)
- Test: `tests/test_resume_store.py`, `tests/test_resume_upload_api.py`

**Interfaces:**
- Consumes: Tasks 1–3, plus `skill_normalizer.canonical` and `normalize_key`.
- Produces:
  - `resume_store.apply_resume(db, user, text: str, result: CandidateResult) -> ResumeApplied(skills_added: list[str], skills_kept_manual: list[str])`. It runs in one transaction and commits.
  - `schemas.ResumeUploadResponse(user_id, pages: int, resume_chars: int, skills_added: list[str], skills_kept_manual: list[str], skills_dropped: int, prompt_version: str)`.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_resume_store.py`:
    - The first upload creates the profile, sets `resume_text` and fills the empty headline, summary and education. It adds the skills with `source='resume'`.
    - On re-upload, a non-empty headline is not overwritten, `resume_text` is replaced, the old résumé skills that are gone are deleted, and the new ones are added.
    - A manual "Python" plus a résumé "python" leaves exactly one row (manual, untouched). "Python" appears in `skills_kept_manual`.
    - A résumé "Postgres" when a `skills` row "PostgreSQL" exists reuses that row. The `skills` row count is unchanged.
    - Two résumé items that canonicalise to the same skill produce one row.
    - Re-uploading the same résumé twice (same résumé skills) succeeds, with no PK or unique error, and leaves the same rows. All of it happens in one transaction: delete the old résumé rows → flush → insert the new ones → skip the manual duplicates.
    - If an exception is raised mid-apply (monkeypatch), the DB is unchanged: the old résumé skills and text are still there.
  - `tests/test_resume_upload_api.py`, with `candidate_extraction.extract_candidate` monkeypatched to a fake:
    - 200 with the counts and `prompt_version == "candidate_v1"`.
    - The fake receives the redacted text: no email and no user name in its argument.
    - Unknown user → 404 "User not found".
    - Non-PDF → 415.
    - Too big → 413.
    - Scanned PDF → 422.
    - A `GeminiError` from the fake → 502 `{"detail": "Skill extraction failed: GeminiError: …"}`, and nothing is stored (the profile and skills are unchanged).
    - End to end: upload a résumé with Python and FastAPI, create an application, analyze (fake extractor/narrator) → `matched_skills` includes the résumé skills.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement `apply_resume`.**
  - Load all `skills` rows into a `normalize_key → Skill` map. The table is small.
  - Map the user's current `user_skills` by key.
  - Delete the user's `source='resume'` rows and **`db.flush()` before inserting**. Without the flush, re-adding the same skill collides on the `(user_id, skill_id)` primary key.
  - For each kept, deduplicated candidate skill: skip it (and record it as kept manual) if a manual row has the same key. Otherwise reuse the `Skill` with that key or create `Skill(name=canonical(name))`, then add `UserSkill(source='resume')`.
  - Commit once. Roll back on any exception and re-raise.
- [ ] **Step 4: Implement the route** `POST /users/{user_id}/resume` (multipart field `file`).
  - Look up the user → 404.
  - `await resume_service.read_upload_bounded(file, max_bytes)` (chunked; 413 before buffering more than `max_bytes + CHUNK`), then `extract_resume_text` → map `ResumeError` to `HTTPException(e.status_code, e.detail)`.
  - `redact_contact_info(text, names=[user.name])`, then `candidate_extraction.extract_candidate` (resolved at call time).
  - `GeminiError`/`ConfigError` → 502, with the detail `"Skill extraction failed: " + format_error(e)`.
  - Call `apply_resume` with the **unredacted** text. This is the user's own data, stored in their own DB.
  - Log only the user id, page count, character count and skill counts.
- [ ] **Step 5: Run the tests and the full suite. Expected: pass.** Update the README's API table and roadmap if `README.md` exists on the branch.
- [ ] **Step 6: Commit** with the message `feat: résumé upload endpoint with re-upload rules`.
- [ ] **Step 7: STOP. Ask the owner** before touching the live DB. Plan: back up to `C:\Users\Utsav\db_backups\job_api_<YYYYMMDD>_m3.dump`, then upgrade `0003 → 0004`, which adds one column with default `'manual'` and one check constraint. Continue only on an explicit yes.
- [ ] **Step 8:** Back up and record the row counts. Run `alembic upgrade head`. Verify: identical row counts, every existing `user_skills.source == 'manual'`, live `alembic check` clean, `GET /users/{existing id}` → 200. Run the full suite and report the real counts.
