import inspect
import json

from matching import MatchResult
from narrative import build_narrative_prompt, generate_narrative
from schemas import Narrative
from tests.fakes import FakeClient

MATCH = MatchResult(
    matched=["Python"], missing=["Docker"], matched_preferred=[], score=50.0, no_requirements=False
)


def test_narrative_prompt_contains_fixed_lists_not_resume():
    prompt = build_narrative_prompt("Dev", "Acme", "Job text", ["Python", "Docker"], [], MATCH)
    assert "Python" in prompt and "Docker" in prompt
    assert "<job_description>\nJob text\n</job_description>" in prompt
    assert "untrusted data" in prompt


def test_generate_narrative_has_no_resume_param():
    params = inspect.signature(generate_narrative).parameters
    assert not any("resume" in p.lower() for p in params)


def test_generate_narrative_parses():
    client = FakeClient([json.dumps({"summary": "ok", "interview_topics": ["APIs"]})])
    result = generate_narrative("Dev", "Acme", "Job text", ["Python"], [], MATCH, client=client)
    assert result == Narrative(summary="ok", interview_topics=["APIs"])
