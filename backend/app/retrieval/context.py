"""Bounded prompt evidence, strict source label validation, and local abstention."""

import re
from dataclasses import dataclass

from app.llm.errors import LLMError
from app.llm.prompts import Evidence, render
from app.llm.structured import StructuredAnswer
from app.llm.types import MAX_INPUT_CHARS, GenerationRequest, Message
from app.retrieval.rerank import (
    MAX_PASSAGE_CHARS,
    MIN_SCORE,
    PRIMARY_MIN_SCORE,
    Reranked,
)
from app.schemas.phase9 import Passage

ABSTAIN = "I do not have enough evidence in this workspace to answer."
MAX_SOURCES = 5
# Leave room for structured JSON instructions and escaped prompt serialization.
MAX_CONTEXT_CHARS = 7500
# Recognize suspicious citation starts even when a closing bracket is missing.
# Keep the existing rejection of uppercase [S...], plus numeric case/space variants.
CITATION_START = re.compile(r"\[S|\[\s*[sS](?=\s*[0-9]|\s*\]|\s*$)")
CITATION = re.compile(r"\[(S[1-5])\]")


@dataclass(frozen=True)
class Grounding:
    request: GenerationRequest | None
    sources: tuple[Passage, ...]


def build_context(question: str, ranked: list[Reranked]) -> Grounding:
    sources = []
    evidence = []
    used = set()
    # Preserve the stricter primary gate whenever a strong candidate exists.
    # Only when all candidates are weak consider the calibrated fallback.
    gate = (
        PRIMARY_MIN_SCORE
        if any(hit.score >= PRIMARY_MIN_SCORE for hit in ranked)
        else MIN_SCORE
    )
    for hit in ranked:
        p = hit.passage
        if len(sources) == MAX_SOURCES:
            break
        text = p.text[:MAX_PASSAGE_CHARS].strip()
        if hit.score < gate or not text or "\x00" in text or text in used:
            continue
        # Never truncate serialized JSON; admit entire bounded evidence records.
        candidate = [*evidence, Evidence(text=text)]
        try:
            rendered = render("grounded_answer", question, evidence=candidate)
        except ValueError:
            continue
        if sum(len(m.content) for m in rendered.request.messages) > min(
            MAX_CONTEXT_CHARS, MAX_INPUT_CHARS - 1000
        ):
            continue
        used.add(text)
        evidence = candidate
        sources.append(p)
    if not sources:
        return Grounding(None, ())
    base = render("grounded_answer", question, evidence=evidence).request
    request = GenerationRequest(
        messages=(
            Message(
                role="system",
                content=base.messages[0].content
                + " List the sources actually used in source_labels. Prefer inline "
                "citations as [S1], using only supplied labels. If inline "
                "citations are present, their set must equal source_labels. "
                "If no inline citations are present, the server will display "
                "the reported sources at the end of the answer. "
                "For insufficient evidence return exactly: "
                + ABSTAIN
                + " Use no source labels when abstaining.",
            ),
            *base.messages[1:],
        )
    )
    return Grounding(request, tuple(sources))


def labels(grounding):
    return tuple(f"S{i}" for i in range(1, len(grounding.sources) + 1))


def validate_grounded(answer: StructuredAnswer, grounding: Grounding):
    """Bind declared sources and normalize missing inline markers, not claims."""
    content = answer.answer.strip()
    if content.startswith(ABSTAIN):
        if content == ABSTAIN and not answer.source_labels:
            return content, ()
        raise LLMError("LLM_BAD_RESPONSE")
    permitted = set(labels(grounding))
    reported = set(answer.source_labels)
    if (
        not reported
        or len(reported) != len(answer.source_labels)
        or not reported <= permitted
        or not content
        or "\x00" in content
    ):
        raise LLMError("LLM_BAD_RESPONSE")

    # Inline references, if present, must be complete, canonical and exactly
    # match the declared source set. Never repair a contradictory reference.
    found = set()
    for start in CITATION_START.finditer(content):
        match = CITATION.match(content, start.start())
        if match is None:
            raise LLMError("LLM_BAD_RESPONSE")
        found.add(match.group(1))
    if found and found != reported:
        raise LLMError("LLM_BAD_RESPONSE")

    bound = tuple(
        (label, grounding.sources[int(label[1:]) - 1])
        for label in labels(grounding)
        if label in reported
    )
    if not found:
        # The provider has already selected these exact authorized sources.
        # Add answer-level display markers, deterministically, before commit.
        content = content + " " + " ".join(f"[{label}]" for label, _ in bound)
    return content, bound
