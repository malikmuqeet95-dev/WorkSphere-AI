"""Metadata-only opt-in Langfuse spans and explicit USD price estimates."""

import os
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit


def estimate(provider, model, input_tokens, output_tokens, prices):
    row = prices.get(f"{provider}/{model}")
    if row is None or input_tokens is None or output_tokens is None:
        return None
    try:
        a, b = (
            Decimal(str(row["input_usd_per_million"])),
            Decimal(str(row["output_usd_per_million"])),
        )
        if (
            not a.is_finite()
            or not b.is_finite()
            or min(a, b) < 0
            or min(input_tokens, output_tokens) < 0
        ):
            raise ValueError
    except (InvalidOperation, KeyError, TypeError, ValueError):
        raise ValueError("Invalid USD price schedule") from None
    return str((a * input_tokens + b * output_tokens) / Decimal(1000000))


def usage_record(meta, prices):
    result = {
        k: getattr(meta, k)
        for k in ("provider", "model", "input_tokens", "output_tokens", "latency_ms")
    }
    result["estimated_cost_usd"] = estimate(
        result["provider"],
        result["model"],
        result["input_tokens"],
        result["output_tokens"],
        prices,
    )
    return result


def endpoint_allowed(url):
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname in {"cloud.langfuse.com", "us.cloud.langfuse.com"}
        or parsed.scheme in {"http", "https"}
        and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    ) and not (
        parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    )


class TraceSink:
    """Export metadata only, never content, secrets or user/workspace IDs."""

    def __init__(self, enabled=False, client=None):
        self.client = None
        self.failed = 0
        self.ids = []
        if enabled:
            if client is not None:
                self.client = client
            else:
                from langfuse import Langfuse

                url = os.environ.get("LANGFUSE_BASE_URL", "")
                public = os.environ.get("LANGFUSE_PUBLIC_KEY")
                secret = os.environ.get("LANGFUSE_SECRET_KEY")
                if not public or not secret or not endpoint_allowed(url):
                    raise ValueError("Configure Langfuse keys and approved base URL")
                self.client = Langfuse(
                    public_key=public,
                    secret_key=secret,
                    base_url=url,
                    tracing_enabled=True,
                )

    @contextmanager
    def span(self, name, case, *, model=None):
        if not self.client:
            yield None
            return
        try:
            cm = self.client.start_as_current_observation(
                name=name,
                as_type="generation" if model else "span",
                metadata={"case": case},
                **({"model": model} if model else {}),
            )
            obs = cm.__enter__()
        except Exception:
            self.failed += 1
            yield None
            return
        try:
            self.ids.append(obs.trace_id)
            yield obs
        finally:
            # Never submit an exception traceback (may contain request data).
            try:
                cm.__exit__(None, None, None)
            except Exception:
                self.failed += 1

    def update(self, obs, *, meta=None, usage=None):
        if obs is None:
            return
        try:
            kwargs = {"metadata": meta or {}}
            if usage:
                tokens = {
                    name: usage[key]
                    for name, key in (
                        ("input", "input_tokens"),
                        ("output", "output_tokens"),
                    )
                    if usage[key] is not None
                }
                if tokens:
                    kwargs["usage_details"] = tokens
                if usage["estimated_cost_usd"] is not None:
                    kwargs["cost_details"] = {
                        "total": float(usage["estimated_cost_usd"])
                    }
            obs.update(**kwargs)
        except Exception:
            self.failed += 1

    def finish(self):
        if self.client:
            try:
                self.client.flush()
            except Exception:
                self.failed += 1
        return {
            "enabled": self.client is not None,
            "sdk_errors": self.failed,
            "trace_ids": sorted(set(self.ids)),
            "delivery_verified": False,
        }
