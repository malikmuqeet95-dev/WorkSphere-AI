"""Authenticated conversation routes and real provider-to-browser SSE relay."""

import json
import logging
from collections.abc import Callable
from time import monotonic
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from redis import Redis
from sqlalchemy.orm import sessionmaker
from starlette.concurrency import run_in_threadpool

from app.api.v1.endpoints.grounded_stream import relay_grounded
from app.api.v1.http_security import Actor, ApiProblem, AuthConfig, Db, SecureRoute
from app.core.auth_rate_limit import consume, counter_key, get_rate_redis
from app.llm.config import LLMSettings, get_llm_settings
from app.llm.errors import LLMError
from app.llm.streaming import Delta, Finished, stream_answer
from app.llm.structured import generate_structured
from app.llm.types import Usage
from app.schemas.chat import (
    ConversationCreate,
    ConversationRename,
    ConversationView,
    MessageView,
    SendMessage,
    UsageSummary,
)
from app.schemas.workspace import Page, Pagination
from app.services import chat, grounded

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/workspaces/{wid}", tags=["chat"], route_class=SecureRoute)
Paging = Annotated[Pagination, Query()]
Cfg = Annotated[LLMSettings, Depends(get_llm_settings)]


@router.post("/conversations", status_code=201, response_model=ConversationView)
def create(wid: UUID, data: ConversationCreate, db: Db, actor: Actor):
    return chat.create(db, actor, wid, data)


@router.get("/conversations", response_model=Page[ConversationView])
def list_all(wid: UUID, db: Db, actor: Actor, paging: Paging):
    return chat.list_all(db, actor, wid, paging)


@router.get("/conversations/{cid}", response_model=ConversationView)
def detail(wid: UUID, cid: UUID, db: Db, actor: Actor):
    return chat.detail(db, actor, wid, cid)


@router.patch("/conversations/{cid}", response_model=ConversationView)
def rename(wid: UUID, cid: UUID, data: ConversationRename, db: Db, actor: Actor):
    return chat.rename(db, actor, wid, cid, data)


@router.delete("/conversations/{cid}", status_code=204, response_class=Response)
def remove(wid: UUID, cid: UUID, db: Db, actor: Actor):
    chat.delete(db, actor, wid, cid)
    return Response(status_code=204)


@router.get("/conversations/{cid}/messages", response_model=Page[MessageView])
def messages(wid: UUID, cid: UUID, db: Db, actor: Actor, paging: Paging):
    return chat.messages(db, actor, wid, cid, paging)


def sse(event, data):
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


async def relay(turn, settings, factory, generate: Callable):
    message_id = str(turn.message_id)
    if turn.replay is not None:
        yield sse("start", {"message_id": message_id})
        yield sse("delta", {"text": turn.replay})
        yield sse(
            "citations",
            {"sources": [c.model_dump(mode="json") for c in turn.replay_citations]},
        )
        yield sse("done", {"status": "COMPLETED"})
        return
    started = monotonic()
    parts = []
    usage = Usage()
    finalized = False
    code = "LLM_BAD_RESPONSE"
    source = None
    try:
        yield sse("start", {"message_id": message_id})
        source = generate(settings, turn.request)
        async for event in source:
            if isinstance(event, Delta):
                parts.append(event.text)
                yield sse("delta", {"text": event.text})
            elif isinstance(event, Finished):
                usage = event.usage
                break
        else:
            raise LLMError("LLM_BAD_RESPONSE")
        answer = "".join(parts)
        if not answer.strip() or len(answer) > 16000 or "\x00" in answer:
            raise LLMError("LLM_BAD_RESPONSE")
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
            )
            finalized = True
        if not committed:
            raise LLMError("LLM_REJECTED")
        yield sse("citations", {"sources": []})
        yield sse("done", {"status": "COMPLETED"})
        return
    except LLMError as exc:
        code = exc.code
    except Exception:
        # no upstream details, prompt contents, tokens or credentials in logs
        logger.error("Chat generation or persistence failed; message_id=%s", message_id)
        code = "CHAT_UNAVAILABLE"
    finally:
        with anyio.CancelScope(shield=True):
            if source is not None:
                try:
                    await source.aclose()
                except Exception:
                    logger.warning("Chat stream close failed")
            if not finalized:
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
                    )
                except Exception:
                    logger.error(
                        "Chat cleanup deferred to stale lease recovery; message_id=%s",
                        message_id,
                    )
    yield sse(
        "error",
        {"code": code, "message": "Response incomplete. Please try a new request."},
    )


def get_stream_generator():
    return stream_answer


def get_grounding_preparer():
    return grounded.prepare


def get_grounded_generator():
    return generate_structured


@router.post(
    "/conversations/{cid}/messages/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
def stream(
    wid: UUID,
    cid: UUID,
    data: SendMessage,
    db: Db,
    actor: Actor,
    settings: Cfg,
    auth: AuthConfig,
    rate: Annotated[Redis, Depends(get_rate_redis)],
    generate: Annotated[Callable, Depends(get_stream_generator)],
    prepare: Annotated[Callable, Depends(get_grounding_preparer)],
    generate_grounded: Annotated[Callable, Depends(get_grounded_generator)],
):
    # Rate limit even replays; no charge or LLM call on replay.
    consume(rate, counter_key(auth, "chat-user", str(actor)), maximum=10, seconds=60)
    turn = chat.reserve(db, actor, wid, cid, data, settings.llm_provider != "disabled")
    if turn is None:
        raise ApiProblem(503, "LLM_DISABLED", "Generation is not configured.")
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    response = (
        relay_grounded(turn, settings, factory, prepare, generate_grounded)
        if turn.mode == "knowledge" and turn.replay is None
        else relay(turn, settings, factory, generate)
    )
    return StreamingResponse(
        response,
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )


@router.get("/usage/summary", response_model=UsageSummary, tags=["usage"])
def usage_summary(wid: UUID, db: Db, actor: Actor):
    return chat.summary(db, actor, wid)
