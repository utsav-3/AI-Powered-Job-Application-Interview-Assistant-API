import uuid
from unittest.mock import patch

import pytest
from sqlalchemy.exc import IntegrityError

from models import Skill, UserSkill
from tests.factories import make_profile, make_user, make_user_skill


def test_create_user_201(client):
    r = client.post("/users", json={"name": "Asha", "email": "Asha@Example.com"})
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "asha@example.com"
    assert body["name"] == "Asha"
    uuid.UUID(body["id"])


def test_duplicate_email_case_insensitive_409(client):
    assert client.post("/users", json={"name": "A", "email": "Asha@Example.com"}).status_code == 201
    r = client.post("/users", json={"name": "B", "email": "asha@EXAMPLE.com"})
    assert r.status_code == 409
    assert r.json() == {"detail": "Email already registered"}


@pytest.mark.parametrize("payload", [
    {"name": "A", "email": "not-an-email"},
    {"name": "", "email": "a@example.com"},
    {"name": "   ", "email": "a@example.com"},
    {"name": "x" * 101, "email": "a@example.com"},
])
def test_create_user_validation_422(client, payload):
    assert client.post("/users", json=payload).status_code == 422


def test_create_user_race_integrity_error_409(client):
    client.post("/users", json={"name": "A", "email": "race@example.com"})
    with patch("main._find_user_by_email", return_value=None):
        r = client.post("/users", json={"name": "B", "email": "race@example.com"})
    assert r.status_code == 409
    assert r.json() == {"detail": "Email already registered"}
    uid = client.post("/users", json={"name": "C", "email": "other@example.com"}).json()["id"]
    assert client.get(f"/users/{uid}").status_code == 200


def test_get_user_detail(client, db_session):
    user = make_user(db_session)
    make_profile(db_session, user, headline="Dev", resume_text="x" * 42)
    make_user_skill(db_session, user, "Python", "manual")
    make_user_skill(db_session, user, "Docker", "resume")
    r = client.get(f"/users/{user.id}")
    assert r.status_code == 200
    body = r.json()
    assert body["profile"]["has_resume"] is True
    assert body["profile"]["resume_chars"] == 42
    assert body["profile"]["headline"] == "Dev"
    assert body["skills"] == [
        {"name": "Docker", "source": "resume"},
        {"name": "Python", "source": "manual"},
    ]
    assert "resume_text" not in r.text


def test_get_user_skills_sorted_case_insensitively(client, db_session):
    user = make_user(db_session)
    make_user_skill(db_session, user, "Python")
    make_user_skill(db_session, user, "aws")
    body = client.get(f"/users/{user.id}").json()
    assert [s["name"] for s in body["skills"]] == ["aws", "Python"]


def test_get_user_without_profile(client, db_session):
    user = make_user(db_session)
    body = client.get(f"/users/{user.id}").json()
    assert body["profile"] is None
    assert body["skills"] == []


def test_get_unknown_user_404(client):
    r = client.get(f"/users/{uuid.uuid4()}")
    assert r.status_code == 404
    assert r.json() == {"detail": "User not found"}


def test_source_defaults_manual(db_session):
    user = make_user(db_session)
    skill = Skill(name="Rust-test-skill")
    db_session.add(skill)
    db_session.flush()
    db_session.add(UserSkill(user_id=user.id, skill_id=skill.id))
    db_session.flush()
    us = db_session.query(UserSkill).filter_by(user_id=user.id).one()
    db_session.refresh(us)
    assert us.source == "manual"

    skill2 = Skill(name="Go-test-skill")
    db_session.add(skill2)
    db_session.flush()
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.add(UserSkill(user_id=user.id, skill_id=skill2.id, source="other"))
            db_session.flush()


def test_users_email_lower_unique_index(db_session):
    from models import User
    db_session.add(User(name="A", email="Mixed@Example.com"))
    db_session.flush()
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.add(User(name="B", email="mixed@example.com"))
            db_session.flush()


def test_post_conflicts_with_preexisting_mixed_case_row(client, db_session):
    make_user(db_session, email="Mixed@Example.com")
    r = client.post("/users", json={"name": "B", "email": "mixed@example.com"})
    assert r.status_code == 409
    assert r.json() == {"detail": "Email already registered"}


def test_race_leaves_single_row(client, db_session):
    from sqlalchemy import func
    from models import User
    client.post("/users", json={"name": "A", "email": "one@example.com"})
    with patch("main._find_user_by_email", return_value=None):
        r = client.post("/users", json={"name": "B", "email": "one@example.com"})
    assert r.status_code == 409
    n = db_session.query(User).filter(func.lower(User.email) == "one@example.com").count()
    assert n == 1


def _load_migration():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "mig0004", "alembic/versions/0004_user_skill_source.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migration_case_duplicate_check(db_session):
    from sqlalchemy import text
    mod = _load_migration()
    conn = db_session.connection()
    assert mod._count_case_duplicates(conn) == 0
    # DDL is transactional in Postgres: drop the index inside a savepoint.
    sp = db_session.begin_nested()
    conn.execute(text("DROP INDEX uq_users_email_lower"))
    make_user(db_session, email="Dup@Example.com")
    make_user(db_session, email="dup@example.com")
    assert mod._count_case_duplicates(conn) == 1
    sp.rollback()
    assert mod._count_case_duplicates(conn) == 0
