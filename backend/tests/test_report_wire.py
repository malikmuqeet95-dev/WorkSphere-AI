"""Actual provider adapter with offline mocked wire responses."""

import json

import httpx
import pytest
from test_report import data, generation, section
from test_rerank import passage

from app.agents import report
from app.llm.config import LLMSettings
from app.llm.errors import LLMError
from app.retrieval.context import ABSTAIN, build_context
from app.retrieval.rerank import Reranked


@pytest.fixture
def ground():
    return build_context(
        "Which day is team lunch?",
        [
            Reranked(passage("Team lunch is Friday."), 8.0),
            Reranked(passage("The team lunch occurs each Friday."), 8.0),
        ],
    )


def settings(provider):
    return LLMSettings(
        llm_provider=provider,
        llm_allow_cloud=provider == "groq",
        groq_api_key="synthetic",
        _env_file=None,
    )


def wire(config, content, finish="stop"):
    if config.llm_provider == "groq":
        return {
            "model": config.selected_model,
            "choices": [
                {
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": finish,
                }
            ],
            "usage": {"prompt_tokens": 500, "completion_tokens": 80},
        }
    return {
        "model": config.selected_model,
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": finish,
        "prompt_eval_count": 500,
        "eval_count": 80,
    }


@pytest.mark.parametrize("provider", ["groq"])
def test_provider_wire_schema_and_source_binding(ground, provider):
    cfg = settings(provider)
    payload = data()
    payload["executive_summary"] = section("Lunch is Friday.", ["S2", "S1"])
    sent = []

    def mock(request):
        sent.append(request)
        body = json.loads(request.content)
        if provider == "groq":
            schema = body["response_format"]["json_schema"]["schema"]
            assert body["response_format"]["json_schema"]["strict"] is True
            assert body["max_completion_tokens"] == cfg.llm_max_output_tokens
        else:
            schema = body["format"]
            assert "Authorization" not in request.headers
        for item in (
            schema["properties"]["executive_summary"],
            schema["properties"]["findings"]["items"],
            schema["properties"]["recommendations"]["items"],
        ):
            assert item["additionalProperties"] is False
            assert item["properties"]["source_labels"]["items"]["enum"] == ["S1", "S2"]
        assert "Do not put ANY inline citation" in body["messages"][0]["content"]
        assert json.loads(body["messages"][1]["content"])["sources"][0]["label"] == "S1"
        return httpx.Response(200, json=wire(cfg, json.dumps(payload)))

    result = report.complete_report(
        cfg, "Lunch policy", ground, transport=httpx.MockTransport(mock)
    )
    assert result.executive_summary.text == "Lunch is Friday. [S1] [S2]"
    assert result.findings[0].source_labels == ("S1",)
    assert len(result.sources) == 2
    assert result.usage.output_tokens == 80 and len(sent) == 1


def test_report_drops_a_citation_that_only_matches_the_day():
    context = build_context(
        "Which day is team lunch?",
        [
            Reranked(passage("Team lunch is Friday."), 8.0),
            Reranked(passage("The team meal occurs each Friday."), 8.0),
        ],
    )
    payload = data()
    payload["executive_summary"] = section("Lunch is Friday.", ["S2", "S1"])
    result = report.validate_report("Lunch policy", generation(payload), context)
    assert result.executive_summary.text == "Lunch is Friday. [S1]"
    assert len(result.sources) == 1


def test_schema_is_scoped_and_does_not_mutate_template(ground):
    schema = report.report_schema(ground)
    schema["properties"]["executive_summary"]["properties"]["source_labels"]["items"][
        "enum"
    ].append("S9")
    fresh = report.report_schema(ground)
    assert fresh["properties"]["executive_summary"]["properties"]["source_labels"][
        "items"
    ]["enum"] == ["S1", "S2"]
    assert (
        "enum"
        not in report.REPORT_SCHEMA["properties"]["executive_summary"]["properties"][
            "source_labels"
        ]["items"]
    )


@pytest.mark.parametrize(
    "payload,finish,diagnostic",
    [
        (data(), "length", "OUTPUT_TRUNCATED"),
        ('{"status":"COMPLETED","status":"COMPLETED"}', "stop", "INVALID_JSON"),
        ("not JSON", "stop", "INVALID_JSON"),
        ({"status": "COMPLETED"}, "stop", "SCHEMA_VALIDATION"),
        ({**data(), "findings": []}, "stop", "EMPTY_FINDINGS"),
        (
            {**data(), "executive_summary": section(labels=["S3"])},
            "stop",
            "EXECUTIVE_SUMMARY_CITATIONS",
        ),
        (
            {**data(), "findings": [section("Friday [S1]", ["S1", "S2"])]},
            "stop",
            "FINDING_CITATIONS",
        ),
        (
            {**data(), "recommendations": [section("Private synthetic text", [])]},
            "stop",
            "RECOMMENDATION_CITATIONS",
        ),
        (
            {
                **data(),
                "status": "INSUFFICIENT_EVIDENCE",
                "executive_summary": section(ABSTAIN, []),
            },
            "stop",
            "INVALID_ABSTENTION",
        ),
    ],
)
def test_safe_diagnostic_preserves_existing_error(ground, payload, finish, diagnostic):
    with pytest.raises(report.ReportResponseError, match="^LLM_BAD_RESPONSE$") as exc:
        report.validate_report("Policy", generation(payload, finish), ground)
    assert exc.value.diagnostic == diagnostic
    assert "Private synthetic text" not in str(exc.value)


def test_provider_envelope_diagnostic_no_retry(ground):
    calls = []

    def mock(request):
        calls.append(request)
        return httpx.Response(200, json={"secret": "private wire payload"})

    with pytest.raises(report.ReportResponseError) as exc:
        report.complete_report(
            settings("groq"), "Policy", ground, transport=httpx.MockTransport(mock)
        )
    assert exc.value.diagnostic == "PROVIDER_ENVELOPE"
    assert str(exc.value) == "LLM_BAD_RESPONSE" and len(calls) == 1


def test_rate_limit_remains_original_error(ground):
    transport = httpx.MockTransport(lambda req: httpx.Response(429))
    with pytest.raises(LLMError, match="LLM_RATE_LIMIT") as exc:
        report.complete_report(settings("groq"), "Policy", ground, transport=transport)
    assert not isinstance(exc.value, report.ReportResponseError)
