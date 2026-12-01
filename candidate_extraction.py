"""Extract a candidate profile with Gemini, keeping only skills whose quote is really in the résumé."""
import logging
import re
import unicodedata
from dataclasses import dataclass

from gemini_service import generate_structured
from prompts import candidate_v1
from requirement_extraction import MAX_NAME_LENGTH, evidence_in_text, name_in_evidence
from schemas import CandidateExtraction

logger = logging.getLogger(__name__)

CANDIDATE_VERSION = candidate_v1.VERSION
MAX_EVIDENCE_LENGTH = 300
MAX_SKILLS = 60
MAX_HEADLINE = 200
MAX_SUMMARY = 2000
MAX_EDUCATION = 1000

_PLACEHOLDER = re.compile(r"\[(?:NAME|EMAIL|PHONE|URL)\]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _clean(value: str | None, limit: int, *, one_line: bool = False) -> str | None:
    """Tidy a free-text profile field; None if empty or over the limit."""
    if value is None:
        return None
    value = _PLACEHOLDER.sub(" ", value)
    value = _CONTROL.sub(" ", value).replace("\t", " ").replace("\r", " ")
    if one_line:
        value = re.sub(r"\s+", " ", value)
    value = value.strip()
    if not value or len(value) > limit:
        return None
    return value


def _has_control_char(value: str) -> bool:
    """True for any Unicode category C char (control, format e.g. ZWJ/soft hyphen, ...); intentional."""
    return any(
        ord(c) < 32 or ord(c) == 127 or unicodedata.category(c).startswith("C")
        for c in value
    )


def build_candidate_prompt(redacted_resume: str) -> str:
    return candidate_v1.render(resume_text=redacted_resume)


@dataclass(frozen=True)
class CandidateResult:
    """`raw` is audit-only; only `kept` may be stored or returned."""

    raw: CandidateExtraction
    kept: CandidateExtraction
    dropped: int


def extract_candidate(redacted_resume: str, *, client=None) -> CandidateResult:
    prompt = build_candidate_prompt(redacted_resume)
    raw = generate_structured(prompt, CandidateExtraction, client=client)

    kept_skills = []
    for skill in raw.skills:
        name = skill.name.strip()
        evidence = skill.evidence.strip()
        if (
            len(name) <= MAX_NAME_LENGTH
            and not _has_control_char(name)
            and len(evidence) <= MAX_EVIDENCE_LENGTH
            and evidence_in_text(evidence, redacted_resume)
            and name_in_evidence(name, evidence)
        ):
            kept_skills.append(skill.model_copy(update={"name": name, "evidence": evidence}))
    dropped = len(raw.skills) - len(kept_skills)
    if len(kept_skills) > MAX_SKILLS:
        dropped += len(kept_skills) - MAX_SKILLS
        kept_skills = kept_skills[:MAX_SKILLS]

    kept = raw.model_copy(
        update={
            "skills": kept_skills,
            "headline": _clean(raw.headline, MAX_HEADLINE, one_line=True),
            "experience_summary": _clean(raw.experience_summary, MAX_SUMMARY),
            "education": _clean(raw.education, MAX_EDUCATION),
        }
    )
    logger.info("Candidate extraction kept %d skill(s), dropped %d", len(kept_skills), dropped)
    return CandidateResult(raw=raw, kept=kept, dropped=dropped)
