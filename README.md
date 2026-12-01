# AI Job Application Analyzer

A FastAPI + PostgreSQL backend that tracks job applications and checks how well a candidate's skills match a job post.

The matching is **deterministic and evidence-based**:

- Gemini only *extracts* the job's requirements, and every requirement must quote the job post word for word.
- Plain Python code decides which skills are matched, which are missing, and the score.
- Gemini then writes a short summary. The résumé text is redacted (contact details and your name removed) before skill extraction, and the narrative step never sees the résumé.

> **Status: work in progress (Phase A, milestones 1–3 of 5 done).**
> The labelled evaluation set (precision/recall/F1) and the Postman collection come in the next milestones.
> There is no authentication yet, so do not deploy this publicly.

## Tech stack

- Python 3.13, FastAPI, Uvicorn
- PostgreSQL, SQLAlchemy 2, Alembic (migrations)
- Pydantic v2 for request, response and LLM-output validation
- Google Gemini via the `google-genai` SDK, with timeouts and a single retry
- pytest, running against a separate test database

## How a request flows

```
POST /applications/{id}/analyze
  │  checks there is no run already in progress (409 if there is),
  │  creates a PENDING pipeline run and returns 202 straight away
  ▼
background task (its own DB session)
  1. LOAD_CONTEXT              read the application and the candidate's skills
  2. EXTRACT_JOB_REQUIREMENTS  Gemini → JSON validated by Pydantic; each item must quote
                               the job post and that quote must mention the skill,
                               otherwise it is dropped
  3. MATCH_SKILLS              Python: normalise names (aliases like "postgres" →
                               PostgreSQL), compare exact keys → matched / missing / score
  4. GENERATE_NARRATIVE        Gemini writes a summary and interview topics from the
                               lists (no résumé text is sent)
  5. STORE_RESULTS             one commit; the run becomes COMPLETED
  ▼
GET /pipeline-runs/{run_id}            → poll status / current step
GET /applications/{id}/analysis        → latest completed analysis
```

If a step fails, the run and the analysis are marked `FAILED` with the step name and a safe error message. Résumé and job text are never logged. A run stuck for more than 15 minutes is marked `FAILED` ("run went stale").

### Main parts

| File | Purpose |
|---|---|
| `main.py` | API routes |
| `models.py`, `schemas.py` | Database tables (SQLAlchemy) and request/response shapes (Pydantic) |
| `pipeline_service.py` | Runs the five steps, records progress and failures |
| `requirement_extraction.py`, `prompts/` | Versioned prompts and the evidence check |
| `skill_normalizer.py`, `matching.py` | Deterministic skill matching |
| `narrative.py` | Summary step |
| `resume_service.py` | PDF upload: size limit, type check, text extraction |
| `redaction.py` | Removes emails, phones, URLs and your name before text goes to Gemini |
| `candidate_extraction.py`, `prompts/` | Gemini candidate extraction; a skill is kept only if its quote is in the résumé |
| `resume_store.py` | Saves the profile and résumé skills in one transaction (re-upload rules) |
| `gemini_service.py` | Gemini client: timeouts, retry, structured output |
| `alembic/versions/` | Schema migrations |

## API

| Method | Path | What it does |
|---|---|---|
| `POST` | `/users` | Create a user (`name`, `email`) → 201; 409 if the email is taken; 422 on bad input |
| `GET` | `/users/{id}` | User with profile and skills (each skill shows its `source`: `manual` or `resume`) → 200; 404 |
| `POST` | `/users/{id}/resume` | Upload a PDF résumé (multipart field `file`) → 200; 404 unknown user, 413 too large, 415 not a PDF, 422 unreadable/scanned/too long, 502 skill extraction failed |
| `POST` | `/applications` | Create an application (`user_id`, `company_name`, `job_title`, `job_description`) → 201 |
| `GET` | `/applications` | List applications |
| `GET` | `/applications/{id}` | Get one application |
| `PUT` | `/applications/{id}` | Replace an application |
| `PATCH` | `/applications/{id}/status` | Update an application's status |
| `DELETE` | `/applications/{id}` | Delete an application → 204 |
| `POST` | `/applications/{id}/analyze` | Start an analysis → 202 with the run; 409 if one is already running |
| `GET` | `/pipeline-runs/{run_id}` | Run status and current step |
| `GET` | `/applications/{id}/analysis` | Latest completed analysis and latest run |

Interactive docs: http://127.0.0.1:8000/docs once the server is running.

### Upload a résumé

1. `POST /users` to create a user.
2. `POST /users/{id}/resume` with a PDF. The text is extracted, contact details and your name are redacted, and Gemini extracts a headline, summary, education and skills. A skill is kept only if its quote really appears in the résumé. The profile and the résumé skills are saved in one transaction. The full, unredacted résumé text is stored in your own database; only the redacted copy is sent to Gemini.
3. Re-uploading replaces the résumé text and the old résumé skills. Skills you added by hand (`manual`) are never changed or removed, and a non-empty headline, summary or education is not overwritten.
4. Run `POST /applications/{id}/analyze` as before; the analysis now matches against the résumé skills.

## Setup

```bash
python -m venv venv
venv\Scripts\activate            # Windows  (source venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
copy .env.example .env           # then fill in your own values; .env is git-ignored
```

`.env` settings:

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | Your PostgreSQL database |
| `TEST_DATABASE_URL` | A **separate** database whose name ends in `_test` (the tests refuse to run otherwise) |
| `GEMINI_API_KEY` | Your Gemini API key (never commit it) |
| `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`, `MAX_RESUME_MB` | Optional; defaults in `config.py` |

Create the tables and run the API:

```bash
python -m alembic upgrade head
uvicorn main:app --reload
```

## Tests

```bash
python -m alembic -x db=test upgrade head   # once, to prepare the test database
python -m pytest -q
```

The tests run against the `_test` database only and replace Gemini with a fake, so they need no network or API key. Current result: **271 passed**.

## Roadmap

- [x] **M1:** testable foundation: test database, migrations, Gemini timeouts and error handling
- [x] **M2:** deterministic matching, evidence-grounded extraction, background runs
- [x] **M3:** résumé PDF upload, PII redaction before Gemini, candidate skill extraction, `POST /users`
- [ ] **M4:** evaluation on about 25 real, hand-labelled job posts (precision / recall / F1), comparing prompt versions
- [ ] **M5:** full README, Postman collection, demo
- [ ] **Phase B:** pgvector / RAG (only after Phase A is finished)

## Known limitations

- No authentication or authorisation.
- Redaction is rule-based, not perfect. Name parts shorter than 3 characters or that are one of your own skills, bare personal domains, street addresses, and phone numbers after qualifiers like "Phone (office):" may still reach Gemini.
- Only the account name is redacted: a different name on the résumé goes through, and skill words inside your name are only kept if they are already your own skills.
- Strict evidence checking can drop requirements that the job post words differently. Milestone 4 will measure this.
- Long numeric IDs (16–18 digits, e.g. card numbers or ORCID iDs) are redacted as `[PHONE]`.
- The upload size cap is enforced after the upload is received (the server spools it to disk first); a `Content-Length` pre-check rejects obviously oversized requests early.
- Not yet tested end to end against live Gemini in CI; the automated tests use a fake.
