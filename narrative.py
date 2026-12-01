"""Narrative step: summary and interview topics from fixed skill lists. Never sees the résumé."""
from gemini_service import generate_structured
from matching import MatchResult
from prompts import narrative_v1
from schemas import Narrative

NARRATIVE_VERSION = narrative_v1.VERSION


def build_narrative_prompt(
    job_title: str,
    company_name: str,
    job_text: str,
    required: list[str],
    preferred: list[str],
    match: MatchResult,
) -> str:
    return narrative_v1.render(
        job_title=job_title,
        company_name=company_name,
        job_text=job_text,
        required=required,
        preferred=preferred,
        matched=match.matched,
        missing=match.missing,
        matched_preferred=match.matched_preferred,
        score=match.score,
    )


def generate_narrative(
    job_title: str,
    company_name: str,
    job_text: str,
    required: list[str],
    preferred: list[str],
    match: MatchResult,
    *,
    client=None,
) -> Narrative:
    prompt = build_narrative_prompt(job_title, company_name, job_text, required, preferred, match)
    return generate_structured(prompt, Narrative, client=client)
