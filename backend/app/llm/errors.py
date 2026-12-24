"""Only stable, non-sensitive errors cross the service boundary."""

from typing import Literal

ErrorCode = Literal[
    "LLM_DISABLED",
    "LLM_TIMEOUT",
    "LLM_NETWORK",
    "LLM_AUTH",
    "LLM_RATE_LIMIT",
    "LLM_UPSTREAM",
    "LLM_MODEL_UNAVAILABLE",
    "LLM_REJECTED",
    "LLM_BAD_RESPONSE",
]


class LLMError(Exception):
    def __init__(self, code: ErrorCode):
        self.code = code
        super().__init__(code)
