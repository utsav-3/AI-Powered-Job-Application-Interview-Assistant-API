"""Deterministic skill matching: exact key equality, never substrings."""
from dataclasses import dataclass
from typing import Iterable

from skill_normalizer import canonical, normalize_key


@dataclass(frozen=True)
class MatchResult:
    matched: list[str]
    missing: list[str]
    matched_preferred: list[str]
    score: float | None
    no_requirements: bool


def _unique(names: Iterable[str]) -> dict[str, str]:
    """Map key -> display name, keeping first-seen order and dropping duplicates."""
    result: dict[str, str] = {}
    for name in names:
        key = normalize_key(name)
        if key and key not in result:
            result[key] = canonical(name)
    return result


def match(
    candidate_skills: Iterable[str],
    required: Iterable[str],
    preferred: Iterable[str] = (),
) -> MatchResult:
    """Compare candidate skills to job requirements; score = % of required matched."""
    have = {normalize_key(s) for s in candidate_skills}
    req = _unique(required)
    pref = {k: v for k, v in _unique(preferred).items() if k not in req}

    matched = [v for k, v in req.items() if k in have]
    missing = [v for k, v in req.items() if k not in have]
    matched_preferred = [v for k, v in pref.items() if k in have]

    if not req:
        return MatchResult(matched, missing, matched_preferred, None, True)
    score = round(len(matched) / len(req) * 100, 2)
    return MatchResult(matched, missing, matched_preferred, score, False)
