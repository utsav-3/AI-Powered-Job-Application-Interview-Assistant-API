import pytest

import resume_store
from candidate_extraction import CandidateResult
from models import Skill, UserSkill
from resume_store import apply_resume
from schemas import CandidateExtraction, CandidateSkill
from tests.factories import make_profile, make_user, make_user_skill


def result(names, headline=None, summary=None, education=None, dropped=0):
    ext = CandidateExtraction(
        headline=headline,
        experience_summary=summary,
        education=education,
        skills=[CandidateSkill(name=n, evidence=n) for n in names],
    )
    return CandidateResult(raw=ext, kept=ext, dropped=dropped)


def rows(db, user):
    db.expire_all()
    return sorted(
        (us.skill.name, us.source)
        for us in db.query(UserSkill).filter(UserSkill.user_id == user.id)
    )


def test_first_upload_creates_profile_and_skills(db_session):
    user = make_user(db_session)
    db_session.commit()
    r = apply_resume(
        db_session, user, "resume text",
        result(["Python", "FastAPI"], "Dev", "Built things", "BSc"),
    )
    db_session.refresh(user)
    assert user.profile.resume_text == "resume text"
    assert (user.profile.headline, user.profile.experience_summary, user.profile.education) == (
        "Dev", "Built things", "BSc")
    assert rows(db_session, user) == [("FastAPI", "resume"), ("Python", "resume")]
    assert sorted(r.skills_added) == ["FastAPI", "Python"]
    assert r.skills_kept_manual == []


def test_reupload_rules(db_session):
    user = make_user(db_session)
    make_profile(db_session, user, headline="Mine", resume_text="old")
    db_session.commit()
    apply_resume(db_session, user, "v1", result(["Python", "Docker"], "New", "Sum"))
    apply_resume(db_session, user, "v2", result(["Python", "Rust"], "Newer", "Sum2"))
    db_session.refresh(user)
    assert user.profile.headline == "Mine"
    assert user.profile.resume_text == "v2"
    assert user.profile.experience_summary == "Sum"
    assert rows(db_session, user) == [("Python", "resume"), ("Rust", "resume")]


def test_manual_skill_wins(db_session):
    user = make_user(db_session)
    make_user_skill(db_session, user, "Python")
    db_session.commit()
    r = apply_resume(db_session, user, "t", result(["python", "Go"]))
    assert rows(db_session, user) == [("Go", "resume"), ("Python", "manual")]
    assert r.skills_kept_manual == ["Python"]
    assert r.skills_added == ["Go"]


def test_reuses_existing_skill_row(db_session):
    user = make_user(db_session)
    if db_session.query(Skill).filter(Skill.name == "PostgreSQL").first() is None:
        db_session.add(Skill(name="PostgreSQL"))
    db_session.commit()
    before = db_session.query(Skill).count()
    apply_resume(db_session, user, "t", result(["Postgres"]))
    assert db_session.query(Skill).count() == before
    assert rows(db_session, user) == [("PostgreSQL", "resume")]


def test_duplicates_in_resume_one_row(db_session):
    user = make_user(db_session)
    db_session.commit()
    r = apply_resume(db_session, user, "t", result(["Postgres", "PostgreSQL", "postgres"]))
    assert rows(db_session, user) == [("PostgreSQL", "resume")]
    assert r.skills_added == ["PostgreSQL"]


def test_same_resume_twice(db_session):
    user = make_user(db_session)
    db_session.commit()
    apply_resume(db_session, user, "t", result(["Python", "Go"]))
    apply_resume(db_session, user, "t", result(["Python", "Go"]))
    assert rows(db_session, user) == [("Go", "resume"), ("Python", "resume")]


def test_exception_mid_apply_rolls_back(db_session, monkeypatch):
    user = make_user(db_session)
    make_profile(db_session, user, resume_text="old")
    make_user_skill(db_session, user, "Python", source="resume")
    db_session.commit()

    def boom(name):
        raise RuntimeError("boom")

    monkeypatch.setattr(resume_store, "canonical", boom)
    with pytest.raises(RuntimeError):
        apply_resume(db_session, user, "new", result(["Go"]))
    db_session.refresh(user)
    assert user.profile.resume_text == "old"
    assert rows(db_session, user) == [("Python", "resume")]


def test_snapshot_miss_reuses_existing_skill(db_session, monkeypatch):
    user = make_user(db_session)
    if db_session.query(Skill).filter(Skill.name == "Kafka").first() is None:
        db_session.add(Skill(name="Kafka"))
    db_session.commit()
    before = db_session.query(Skill).count()
    monkeypatch.setattr(resume_store, "_skill_snapshot", lambda db: {})
    r = apply_resume(db_session, user, "t", result(["Kafka"]))
    assert r.skills_added == ["Kafka"]
    assert db_session.query(Skill).count() == before
    assert rows(db_session, user) == [("Kafka", "resume")]


def test_whitespace_profile_fields_count_as_empty(db_session):
    user = make_user(db_session)
    make_profile(db_session, user, headline="   ", education=" ")
    db_session.commit()
    apply_resume(db_session, user, "t", result(["Go"], "Dev", None, "BSc"))
    db_session.refresh(user)
    assert user.profile.headline == "Dev"
    assert user.profile.education == "BSc"


def test_user_row_is_locked(db_session, monkeypatch):
    user = make_user(db_session)
    db_session.commit()
    statements = []
    real = db_session.execute

    def spy(stmt, *a, **kw):
        statements.append(str(stmt))
        return real(stmt, *a, **kw)

    monkeypatch.setattr(db_session, "execute", spy)
    apply_resume(db_session, user, "t", result(["Go"]))
    assert any("FOR UPDATE" in s for s in statements)
