import uuid
from dataclasses import replace

import pytest

import candidate_extraction
import config
import narrative
import requirement_extraction
from candidate_extraction import CandidateResult
from config import ConfigError
from gemini_service import GeminiError
from models import User, UserSkill
from requirement_extraction import ExtractionResult
from schemas import CandidateExtraction, CandidateSkill, JobRequirements, Narrative
from tests.factories import make_user, make_user_skill
from tests.pdf_builder import make_pdf

TEXT = "Jane Roe jane.roe@example.com Python and FastAPI developer"


def pdf(text=TEXT):
    return make_pdf([text])


def fake(monkeypatch, names=("Python", "FastAPI"), dropped=1, seen=None):
    def _extract(redacted, **kw):
        if seen is not None:
            seen.append(redacted)
        ext = CandidateExtraction(
            headline="Dev", experience_summary=None, education=None,
            skills=[CandidateSkill(name=n, evidence=n) for n in names],
        )
        return CandidateResult(raw=ext, kept=ext, dropped=dropped)

    monkeypatch.setattr(candidate_extraction, "extract_candidate", _extract)


def make_committed_user(db, **kw):
    user = make_user(db, **kw)
    db.commit()
    return user


def upload(client, user, data, ct="application/pdf", name="cv.pdf"):
    return client.post(f"/users/{user.id}/resume", files={"file": (name, data, ct)})


def test_ok(client, db_session, monkeypatch):
    fake(monkeypatch)
    user = make_committed_user(db_session, name="Jane Roe")
    resp = upload(client, user, pdf())
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == str(user.id)
    assert body["pages"] == 1
    assert body["resume_chars"] > 0
    assert sorted(body["skills_added"]) == ["FastAPI", "Python"]
    assert body["skills_kept_manual"] == []
    assert body["skills_dropped"] == 1
    assert body["prompt_version"] == "candidate_v1"
    detail = client.get(f"/users/{user.id}").json()
    assert detail["profile"]["has_resume"] is True
    assert {s["name"] for s in detail["skills"]} == {"Python", "FastAPI"}


def test_gemini_receives_redacted_text(client, db_session, monkeypatch):
    seen = []
    fake(monkeypatch, seen=seen)
    user = make_committed_user(db_session, name="Jane Roe")
    assert upload(client, user, pdf()).status_code == 200
    assert "jane.roe@example.com" not in seen[0]
    assert "Jane" not in seen[0] and "Roe" not in seen[0]
    assert "Python" in seen[0]
    # the stored text is the user's own, unredacted
    db_session.refresh(user)
    assert "jane.roe@example.com" in user.profile.resume_text


def test_unknown_user_404(client, monkeypatch):
    fake(monkeypatch)
    resp = client.post(
        f"/users/{uuid.uuid4()}/resume", files={"file": ("cv.pdf", pdf(), "application/pdf")}
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "User not found"


def test_non_pdf_415(client, db_session, monkeypatch):
    fake(monkeypatch)
    user = make_committed_user(db_session)
    assert upload(client, user, b"hello world", ct="text/plain", name="cv.txt").status_code == 415


def test_too_big_413(client, db_session, monkeypatch):
    fake(monkeypatch)
    user = make_committed_user(db_session)
    settings = config.get_settings()
    monkeypatch.setattr(config, "get_settings", lambda: replace(settings, max_resume_mb=1))
    data = pdf() + b"0" * (1024 * 1024 + 10)
    assert upload(client, user, data).status_code == 413


def test_scanned_pdf_422(client, db_session, monkeypatch):
    fake(monkeypatch)
    user = make_committed_user(db_session)
    assert upload(client, user, make_pdf([""])).status_code == 422


@pytest.mark.parametrize(
    "exc", [GeminiError("quota exceeded"), ConfigError("GEMINI_API_KEY is not configured")]
)
def test_extraction_failure_502_nothing_stored(client, db_session, monkeypatch, exc):
    user = make_committed_user(db_session)
    make_user_skill(db_session, user, "Go", source="resume")
    db_session.commit()

    def boom(redacted, **kw):
        raise exc

    monkeypatch.setattr(candidate_extraction, "extract_candidate", boom)
    resp = upload(client, user, pdf())
    assert resp.status_code == 502
    assert resp.json()["detail"] == f"Skill extraction failed: {type(exc).__name__}: {exc}"
    db_session.expire_all()
    assert db_session.get(User, user.id).profile is None
    names = [us.skill.name for us in db_session.query(UserSkill).filter_by(user_id=user.id)]
    assert names == ["Go"]


def test_end_to_end_analysis_matches_resume_skills(client, db_session, monkeypatch):
    fake(monkeypatch)
    user = make_committed_user(db_session, name="Jane Roe")
    assert upload(client, user, pdf()).status_code == 200
    app_id = client.post("/applications", json={
        "user_id": str(user.id), "company_name": "Acme",
        "job_title": "Engineer", "job_description": "Python and FastAPI",
    }).json()["id"]
    reqs = JobRequirements(
        required=[{"name": "Python", "evidence": "Python"},
                  {"name": "FastAPI", "evidence": "FastAPI"}],
        preferred=[],
    )
    monkeypatch.setattr(
        requirement_extraction, "extract_job_requirements",
        lambda title, text: ExtractionResult(raw=reqs, kept=reqs, dropped=[]),
    )
    monkeypatch.setattr(
        narrative, "generate_narrative",
        lambda *a: Narrative(summary="ok", interview_topics=[]),
    )
    assert client.post(f"/applications/{app_id}/analyze").status_code == 202
    analysis = client.get(f"/applications/{app_id}/analysis").json()["analysis"]
    assert sorted(analysis["matched_skills"]) == ["FastAPI", "Python"]


def _seen_for(client, db_session, monkeypatch, user):
    seen = []
    fake(monkeypatch, seen=seen)
    resp = upload(client, user, make_pdf(["Asha Kafka built Kafka pipelines in Python"]))
    assert resp.status_code == 200
    return seen[0]


def test_other_users_skill_does_not_unredact_name(client, db_session, monkeypatch):
    other = make_user(db_session, name="Other Person")
    make_user_skill(db_session, other, "Kafka")
    user = make_committed_user(db_session, name="Asha Kafka")
    text = _seen_for(client, db_session, monkeypatch, user)
    assert "Kafka" not in text


def test_own_skill_is_kept_in_text(client, db_session, monkeypatch):
    user = make_committed_user(db_session, name="Asha Kafka")
    make_user_skill(db_session, user, "Kafka")
    db_session.commit()
    text = _seen_for(client, db_session, monkeypatch, user)
    assert "Kafka" in text


def test_only_kept_skills_stored(client, db_session, monkeypatch):
    def _extract(redacted, **kw):
        raw = CandidateExtraction(
            headline=None, experience_summary=None, education=None,
            skills=[CandidateSkill(name="Python", evidence="Python"),
                    CandidateSkill(name="Cobol", evidence="Cobol")],
        )
        kept = raw.model_copy(update={"skills": raw.skills[:1]})
        return CandidateResult(raw=raw, kept=kept, dropped=1)

    monkeypatch.setattr(candidate_extraction, "extract_candidate", _extract)
    user = make_committed_user(db_session)
    body = upload(client, user, pdf()).json()
    assert body["skills_added"] == ["Python"]
    db_session.expire_all()
    names = {us.skill.name for us in db_session.query(UserSkill).filter_by(user_id=user.id)}
    assert names == {"Python"}


def test_inflated_content_length_413_before_reading(client, db_session, monkeypatch):
    fake(monkeypatch)
    user = make_committed_user(db_session)
    settings = config.get_settings()
    monkeypatch.setattr(config, "get_settings", lambda: replace(settings, max_resume_mb=1))
    resp = client.post(
        f"/users/{user.id}/resume",
        files={"file": ("cv.pdf", pdf(), "application/pdf")},
        headers={"Content-Length": str(10 * 1024 * 1024)},
    )
    assert resp.status_code == 413
    assert resp.json() == {"detail": "File too large (max 1 MB)"}
