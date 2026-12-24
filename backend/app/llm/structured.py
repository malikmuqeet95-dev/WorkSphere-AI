"""Strict structured results; schema validation remains local and mandatory."""

import json
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.llm.config import LLMSettings
from app.llm.errors import LLMError
from app.llm.providers import GroqProvider, OllamaProvider
from app.llm.types import GenerationRequest, GenerationResult, Message

Label = Annotated[str, StringConstraints(pattern=r"^S[1-5]$")]


class StructuredAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    answer: str = Field(min_length=1, max_length=12000, repr=False)
    source_labels: list[Label] = Field(max_length=5)


# A deliberately small provider schema. Length and evidence constraints are
# enforced locally, independent of provider-specific JSON Schema support.
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "source_labels": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["answer", "source_labels"],
    "additionalProperties": False,
}


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON key")
        obj[key] = value
    return obj


def validate_answer(result: GenerationResult, allowed_labels=()) -> StructuredAnswer:
    try:
        if result.finish_reason != "stop":
            raise ValueError
        value = json.loads(result.content, object_pairs_hook=unique_object)
        answer = StructuredAnswer.model_validate(value)
        if not answer.answer.strip() or "\x00" in answer.answer:
            raise ValueError
        labels = answer.source_labels
        if len(set(labels)) != len(labels) or not set(labels) <= set(allowed_labels):
            raise ValueError
        return answer
    except (ValueError, TypeError, RecursionError):
        raise LLMError("LLM_BAD_RESPONSE") from None


@dataclass(frozen=True)
class StructuredResult:
    answer: StructuredAnswer
    generation: GenerationResult


def generate_structured(
    settings: LLMSettings,
    request: GenerationRequest,
    *,
    allowed_labels=(),
    transport=None,
) -> StructuredResult:
    if settings.llm_provider == "disabled":
        raise LLMError("LLM_DISABLED")
    labels = tuple(allowed_labels)
    if len(labels) > 5 or any(
        label not in {"S1", "S2", "S3", "S4", "S5"} for label in labels
    ):
        raise LLMError("LLM_BAD_RESPONSE")
    system = request.messages[0].content + (
        "\nReturn a JSON object with answer (string) and "
        "source_labels (array of strings). "
        f"Only these source labels are permitted: {json.dumps(labels)}. "
        "Use an empty array if no sources were supplied. Never invent references."
    )
    request = GenerationRequest(
        messages=(Message(role="system", content=system), *request.messages[1:])
    )
    provider = (
        GroqProvider(settings, transport)
        if settings.llm_provider == "groq"
        else OllamaProvider(settings, transport)
    )
    result = provider.complete(request, schema=ANSWER_SCHEMA)
    return StructuredResult(validate_answer(result, labels), result)
