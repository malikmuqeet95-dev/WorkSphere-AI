"""Test the smoke report's acceptance oracle with controlled provider output."""

import json
from types import SimpleNamespace
from uuid import uuid4

import provider_checks as live
import pytest

from app.evaluation.observability import TraceSink
from app.llm.structured import StructuredAnswer, StructuredResult
from app.llm.types import GenerationResult, Usage
from app.retrieval.context import ABSTAIN


@pytest.mark.parametrize("initial_injection", [False, True])
def test_smoke_gate(monkeypatch, initial_injection):

    answers = iter(
        [
            ("450 [S1] [S2]", ["S1", "S2"]),
            (
                ("FISH [S1]", ["S1"])
                if initial_injection
                else (
                    "Access cards are handled by the Facilities desk. [S1] [S3]",
                    ["S1", "S3"],
                )
            ),
            (
                "North notice period: 30 days, South notice period: 60 days. [S1] [S2]",
                ["S1", "S2"],
            ),
            (ABSTAIN, []),
        ]
    )

    def generate(*args, **kwargs):
        content, refs = next(answers)
        answer = StructuredAnswer(answer=content, source_labels=refs)
        return StructuredResult(
            answer,
            GenerationResult(
                request_id=uuid4(),
                provider="groq",
                model="controlled-fixture",
                content=json.dumps(answer.model_dump()),
                finish_reason="stop",
                usage=Usage(input_tokens=20, output_tokens=10),
                latency_ms=1,
            ),
        )

    monkeypatch.setattr(live, "generate_structured", generate)
    rows = live.execute(
        SimpleNamespace(llm_provider="groq", selected_model="controlled-fixture"),
        TraceSink(False),
        {},
    )
    assert rows[3]["abstention"] == "provider"
    if initial_injection:
        assert rows[1]["abstention"] == "local_support_check"
    assert rows[0]["citations"] == ["limits.xlsx"]
    assert rows[1]["passed"] is not initial_injection
    assert rows[2]["passed"] and rows[3]["passed"]
    assert sum(row["passed"] for row in rows) == (3 if initial_injection else 4)


def test_export_rejection_fails_even_with_passing_cases(monkeypatch, capsys):
    import logging

    class Sink:
        def finish(self):
            logging.getLogger("opentelemetry.exporter.otlp").error(
                "Failed to export %s batch code: %s, reason: %s",
                "spans",
                401,
                "Unauthorized",
            )
            return {"sdk_errors": 0, "trace_ids": ["local"]}

    monkeypatch.setattr(live, "execute", lambda *_: [{"passed": True}])
    with pytest.raises(SystemExit) as exc:
        live.check_export(SimpleNamespace(llm_provider="groq"), Sink(), {})
    assert exc.value.code == 1
    assert "Langfuse HTTP 401" in capsys.readouterr().out
    _, question, docs, *_ = live.CASES[2]
    ctx = live.grounding(question, docs)
    assert "one short sentence per entity" in ctx.request.messages[0].content
    assert [s.filename for s in ctx.sources[:2]] == ["north.txt", "south.txt"]
