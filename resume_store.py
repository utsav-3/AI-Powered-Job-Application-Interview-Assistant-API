"""Store a resume and its extracted skills in one transaction, applying the re-upload rules."""
import logging
from dataclasses import dataclass

from candidate_extraction import CandidateResult
from models import Skill, UserProfile, UserSkill
from skill_normalizer import canonical, normalize_key

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResumeApplied:
    skills_added: list[str]
    skills_kept_manual: list[str]


def apply_resume(db, user, text: str, result: CandidateResult) -> ResumeApplied:
    """Replace the user's resume text and resume-sourced skills; manual skills are never touched.

    Only `result.kept` is stored. Empty profile fields are filled, non-empty ones kept.
    """
    kept = result.kept
    try:
        profile = user.profile
        if profile is None:
            profile = UserProfile(user_id=user.id)
            db.add(profile)
        profile.resume_text = text
        for field in ("headline", "experience_summary", "education"):
            if not getattr(profile, field) and getattr(kept, field):
                setattr(profile, field, getattr(kept, field))

        skills_by_key = {normalize_key(s.name): s for s in db.query(Skill).all()}
        skills_by_name = {s.name: s for s in skills_by_key.values()}
        current = db.query(UserSkill).filter(UserSkill.user_id == user.id).all()
        manual_keys = {
            normalize_key(us.skill.name) for us in current if us.source == "manual"
        }

        for us in current:
            if us.source == "resume":
                db.delete(us)
        db.flush()  # otherwise re-adding the same skill collides on the (user_id, skill_id) PK

        added: list[str] = []
        kept_manual: list[str] = []
        seen: set[str] = set()
        for cand in kept.skills:
            key = normalize_key(cand.name)
            if key in seen:
                continue
            seen.add(key)
            name = canonical(cand.name)
            if key in manual_keys:
                kept_manual.append(name)
                continue
            skill = skills_by_key.get(key) or skills_by_name.get(name)
            if skill is None:
                skill = Skill(name=name)
                db.add(skill)
                db.flush()
                skills_by_key[key] = skill
                skills_by_name[name] = skill
            db.add(UserSkill(user_id=user.id, skill_id=skill.id, source="resume"))
            added.append(name)
        db.flush()
        db.commit()
    except Exception:
        db.rollback()
        raise
    return ResumeApplied(skills_added=added, skills_kept_manual=kept_manual)
