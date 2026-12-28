from contextlib import contextmanager

from app.evaluation.observability import TraceSink


class FakeObservation:
    trace_id = "synthetic-trace"

    def __init__(self):
        self.updates = []

    def update(self, **kwargs):
        self.updates.append(kwargs)


class FakeClient:
    def __init__(self):
        self.calls = []
        self.observation = FakeObservation()
        self.flushed = False

    @contextmanager
    def start_as_current_observation(self, **kwargs):
        self.calls.append(kwargs)
        yield self.observation

    def flush(self):
        self.flushed = True


def test_disabled_never_uses_client():
    client = FakeClient()
    sink = TraceSink(False, client)
    with sink.span("retrieval", "Q01") as obs:
        assert obs is None
    assert not sink.finish()["enabled"] and not client.calls and not client.flushed


def test_metadata_and_actual_usage():
    client = FakeClient()
    sink = TraceSink(True, client)
    with sink.span("generation", "Q01", model="test") as obs:
        sink.update(
            obs,
            meta={"case": "Q01"},
            usage={
                "input_tokens": 12,
                "output_tokens": 3,
                "estimated_cost_usd": "0.0001",
            },
        )
    info = sink.finish()
    assert info["trace_ids"] == ["synthetic-trace"] and client.flushed
    assert not info["delivery_verified"]
    assert "input" not in client.calls[0] and "output" not in client.calls[0]
    assert obs.updates[0]["usage_details"] == {"input": 12, "output": 3}
    assert obs.updates[0]["cost_details"] == {"total": 0.0001}


def test_missing_usage_not_fabricated():
    client = FakeClient()
    sink = TraceSink(True, client)
    with sink.span("generation", "Q01", model="test") as obs:
        sink.update(
            obs,
            usage={
                "input_tokens": None,
                "output_tokens": 0,
                "estimated_cost_usd": None,
            },
        )
    assert obs.updates[0]["usage_details"] == {"output": 0}
    assert "cost_details" not in obs.updates[0]
