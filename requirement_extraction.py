"""Extract job requirements with Gemini, then keep only items whose quote is really in the job text."""
import logging
import re
from dataclasses import dataclass

from gemini_service import generate_structured
from prompts import job_requirements_v1
from schemas import JobRequirementItem, JobRequirements
from skill_normalizer import variant_keys

logger = logging.getLogger(__name__)

MAX_NAME_LENGTH = 60  # longer or multi-line "skill names" are likely injected text
JOB_REQUIREMENTS_VERSION = job_requirements_v1.VERSION

_CHAR_MAP = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def build_job_requirements_prompt(job_title: str, job_text: str) -> str:
    return job_requirements_v1.render(job_title=job_title, job_text=job_text)


def _normalize(text: str) -> str:
    text = text.casefold().translate(_CHAR_MAP)
    return re.sub(r"\s+", " ", text).strip()


def unescape_evidence(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">")


def evidence_in_text(evidence: str, job_text: str) -> bool:
    """True if the quote appears in the job text (ignoring case, spacing, fancy quotes/dashes)."""
    # The model may quote the escaped text it was shown, so undo the escaping.
    needle = _normalize(unescape_evidence(evidence))
    if len(needle) < 3:
        return False
    return needle in _normalize(job_text)


def name_in_evidence(name: str, evidence: str) -> bool:
    """True if the skill (or an alias) appears in the quote as a whole term."""
    text = _normalize(unescape_evidence(evidence))
    for key in variant_keys(name):
        if key and re.search(rf"(?<!\w){re.escape(key)}(?![\w+#])", text):
            return True
    return False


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
            name = item.name.strip()
            if (
                len(name) <= MAX_NAME_LENGTH
                and "\n" not in name
                and "\r" not in name
                and evidence_in_text(item.evidence, job_text)
                and name_in_evidence(item.name, item.evidence)
            ):
                kept.append(item)
            else:
                dropped.append(item)
        return kept

    kept = JobRequirements(required=keep(raw.required), preferred=keep(raw.preferred))
    logger.info("Dropped %d requirement(s) with ungrounded evidence", len(dropped))
    return ExtractionResult(raw=raw, kept=kept, dropped=dropped)
