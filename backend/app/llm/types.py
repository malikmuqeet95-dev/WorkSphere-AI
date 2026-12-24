"""Strict internal DTOs. Public API and persistence are separate checkpoints."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_INPUT_CHARS = 12000
MAX_MESSAGES = 12
MAX_ANSWER_CHARS = 16000


class Message(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, hide_input_in_errors=True
    )
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_INPUT_CHARS, repr=False)

    @model_validator(mode="after")
    def nonblank(self):
        if not self.content.strip() or "\x00" in self.content:
            raise ValueError("Empty or invalid message")
        return self


class GenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    messages: tuple[Message, ...] = Field(
        min_length=2, max_length=MAX_MESSAGES, repr=False
    )

    @model_validator(mode="after")
    def shape(self):
        if self.messages[0].role != "system":
            raise ValueError("First message must be system")
        rest = self.messages[1:]
        if rest[-1].role != "user" or any(
            m.role != ("user" if i % 2 == 0 else "assistant")
            for i, m in enumerate(rest)
        ):
            raise ValueError("Conversation must alternate and end with the user")
        if sum(len(m.content) for m in self.messages) > MAX_INPUT_CHARS:
            raise ValueError("Input character budget exceeded")
        return self


class Usage(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, hide_input_in_errors=True
    )
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)


class GenerationResult(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, hide_input_in_errors=True
    )
    request_id: UUID
    provider: Literal["groq", "ollama"]
    model: str
    content: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS, repr=False)
    finish_reason: Literal["stop", "length"]
    usage: Usage
    latency_ms: int = Field(ge=0)
