"""Shared fake Gemini client for tests (no network)."""
from types import SimpleNamespace


class FakeClient:
    def __init__(self, outputs: list):
        self._outputs = list(outputs)
        self.calls: list[dict] = []
        self.interactions = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        out = self._outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return SimpleNamespace(output_text=out)
