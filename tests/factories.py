import uuid

from models import Application, Skill, User, UserProfile, UserSkill


def make_user(db, **kw) -> User:
    kw.setdefault("name", "Test User")
    kw.setdefault("email", f"user-{uuid.uuid4().hex[:12]}@example.com")
    user = User(**kw)
    db.add(user)
    db.flush()
    db.refresh(user)
    return user


def make_profile(db, user, **kw) -> UserProfile:
    profile = UserProfile(user_id=user.id, **kw)
    db.add(profile)
    db.flush()
    db.refresh(profile)
    return profile


def make_application(db, user, **kw) -> Application:
    kw.setdefault("company_name", "Acme")
    kw.setdefault("job_title", "Engineer")
    kw.setdefault("job_description", "Build things")
    app = Application(user_id=user.id, **kw)
    db.add(app)
    db.flush()
    db.refresh(app)
    return app


def make_user_skill(db, user, name, source="manual") -> UserSkill:
    skill = db.query(Skill).filter(Skill.name == name).first()
    if skill is None:
        skill = Skill(name=name)
        db.add(skill)
        db.flush()
    us = UserSkill(user_id=user.id, skill_id=skill.id, source=source)
    db.add(us)
    db.flush()
    db.refresh(us)
    return us
