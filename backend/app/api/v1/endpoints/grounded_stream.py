"""Grounded turns: buffer provider output, validate, commit, then send SSE."""

import json
import logging
from time import monotonic

import anyio
from starlette.concurrency import run_in_threadpool

from app.llm.errors import LLMError
from app.llm.types import Usage
from app.retrieval.context import ABSTAIN, labels, validate_grounded
from app.schemas.chat import CitationView
from app.services import chat

logger = logging.getLogger(__name__)


def frame(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=True)}\n\n"


def authorized_context(factory, turn, prepare):
    with factory() as db:
        with db.begin():
            chat.owned(db, turn.actor, turn.wid, turn.cid)
        options = {}
        if turn.document_ids or turn.advanced:
            options = dict(
                document_ids=turn.document_ids,
                advanced=turn.advanced,
                previous=turn.previous,
            )
        grounding = prepare(db, turn.actor, turn.wid, turn.question, **options)
        with db.begin():
            chat.owned(db, turn.actor, turn.wid, turn.cid, lock=True)
            if not chat.grounded.still_current(db, turn.wid, grounding.sources):
                raise LLMError("LLM_REJECTED")
        return grounding


async def relay_grounded(turn, settings, factory, prepare, generate):
    started = monotonic()
    finalized = False
    provider_called = False
    usage = Usage()
    code = "RAG_UNAVAILABLE"
    try:
        yield frame("start", {"message_id": str(turn.message_id)})
        grounding = await run_in_threadpool(authorized_context, factory, turn, prepare)
        if grounding.request is None:
            answer, citations = ABSTAIN, ()
        else:
            provider_called = True
            result = await run_in_threadpool(
                generate, settings, grounding.request, allowed_labels=labels(grounding)
            )
            usage = result.generation.usage
            answer, citations = validate_grounded(result.answer, grounding)
            if turn.document_ids and set(turn.document_ids) != {
                p.document_id for _, p in citations
            }:
                answer, citations = ABSTAIN, ()
        with anyio.CancelScope(shield=True):
            committed = await run_in_threadpool(
                chat.finalize,
                factory,
                turn,
                settings,
                success=True,
                content=answer,
                usage=usage,
                latency_ms=round((monotonic() - started) * 1000),
                evidence=grounding.sources,
                citations=citations,
                provider_called=provider_called,
            )
            finalized = True
        if not committed:
            raise LLMError("LLM_REJECTED")
        sources = [
            CitationView(
                citation_index=int(label[1:]) - 1,
                source_label=label,
                source_locator=p.source_locator,
                is_valid=True,
                document_id=p.document_id,
                filename=p.filename,
            ).model_dump(mode="json")
            for label, p in citations
        ]
        # Deliberate buffered generation: no speculative answer tokens.
        yield frame("delta", {"text": answer})
        yield frame("citations", {"sources": sources})
        yield frame("done", {"status": "COMPLETED"})
        return
    except LLMError as exc:
        code = exc.code
    except Exception:
        logger.warning(
            "Grounded turn rejected or unavailable; message_id=%s", turn.message_id
        )
    finally:
        if not finalized:
            with anyio.CancelScope(shield=True):
                try:
                    await run_in_threadpool(
                        chat.finalize,
                        factory,
                        turn,
                        settings,
                        success=False,
                        content="",
                        usage=usage,
                        latency_ms=round((monotonic() - started) * 1000),
                        provider_called=provider_called,
                    )
                except Exception:
                    logger.error(
                        "Grounded cleanup deferred; message_id=%s", turn.message_id
                    )
    yield frame(
        "error",
        {"code": code, "message": "Knowledge response unavailable. Try a new request."},
    )
