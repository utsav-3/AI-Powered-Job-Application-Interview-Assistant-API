"""Extract a candidate profile with Gemini, keeping only skills whose quote is really in the résumé."""
import logging
from dataclasses import dataclass

from gemini_service import generate_structured
from prompts import candidate_v1
from requirement_extraction import MAX_NAME_LENGTH, evidence_in_text, name_in_evidence
from schemas import CandidateExtraction

logger = logging.getLogger(__name__)

CANDIDATE_VERSION = candidate_v1.VERSION


def build_candidate_prompt(redacted_resume: str) -> str:
    return candidate_v1.render(resume_text=redacted_resume)


@dataclass(frozen=True)
class CandidateResult:
    raw: CandidateExtraction
    kept: CandidateExtraction
    dropped: int


def extract_candidate(redacted_resume: str, *, client=None) -> CandidateResult:
    prompt = build_candidate_prompt(redacted_resume)
    raw = generate_structured(prompt, CandidateExtraction, client=client)

    kept_skills = []
    for skill in raw.skills:
        name = skill.name.strip()
        if (
            len(name) <= MAX_NAME_LENGTH
            and "\n" not in name
            and "\r" not in name
            and evidence_in_text(skill.evidence, redacted_resume)
            and name_in_evidence(skill.name, skill.evidence)
        ):
            kept_skills.append(skill)
    dropped = len(raw.skills) - len(kept_skills)

    kept = raw.model_copy(update={"skills": kept_skills})
    logger.info("Candidate extraction kept %d skill(s), dropped %d", len(kept_skills), dropped)
    return CandidateResult(raw=raw, kept=kept, dropped=dropped)
