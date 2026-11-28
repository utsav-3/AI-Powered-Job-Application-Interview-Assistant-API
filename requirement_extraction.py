"""Extract job requirements with Gemini, then keep only items whose quote is really in the job text."""
import logging
import re
from dataclasses import dataclass

from gemini_service import generate_structured
from prompts import job_requirements_v1
from schemas import JobRequirementItem, JobRequirements

logger = logging.getLogger(__name__)

JOB_REQUIREMENTS_VERSION = job_requirements_v1.VERSION

_CHAR_MAP = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def build_job_requirements_prompt(job_title: str, job_text: str) -> str:
    return job_requirements_v1.render(job_title=job_title, job_text=job_text)


def _normalize(text: str) -> str:
    text = text.casefold().translate(_CHAR_MAP)
    return re.sub(r"\s+", " ", text).strip()


def evidence_in_text(evidence: str, job_text: str) -> bool:
    """True if the quote appears in the job text (ignoring case, spacing, fancy quotes/dashes)."""
    needle = _normalize(evidence)
    if len(needle) < 3:
        return False
    return needle in _normalize(job_text)


@dataclass(frozen=True)
class ExtractionResult:
    raw: JobRequirements
    kept: JobRequirements
    dropped: list[JobRequirementItem]


def extract_job_requirements(job_title: str, job_text: str, *, client=None) -> ExtractionResult:
    prompt = build_job_requirements_prompt(job_title, job_text)
    raw = generate_structured(prompt, JobRequirements, client=client)

    dropped: list[JobRequirementItem] = []

    def keep(items: list[JobRequirementItem]) -> list[JobRequirementItem]:
        kept = []
        for item in items:
            if evidence_in_text(item.evidence, job_text):
                kept.append(item)
            else:
                dropped.append(item)
        return kept

    kept = JobRequirements(required=keep(raw.required), preferred=keep(raw.preferred))
    logger.info("Dropped %d requirement(s) with ungrounded evidence", len(dropped))
    return ExtractionResult(raw=raw, kept=kept, dropped=dropped)
