"""Authorized workspace knowledge search. No generation or index mutations."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from redis import Redis

from app.api.v1.http_security import Actor, ApiProblem, AuthConfig, Db, SecureRoute
from app.core.auth_rate_limit import consume, counter_key, get_rate_redis
from app.ingestion.embeddings import ModelUnavailable
from app.ingestion.vectors import IndexUnavailable
from app.retrieval.common import QueryTooLong, SearchScopeTooLarge
from app.schemas.phase9 import SearchRequest, SearchResponse
from app.services.retrieval import search

router = APIRouter(
    prefix="/workspaces/{wid}", tags=["knowledge-search"], route_class=SecureRoute
)


def get_searcher():
    return search


@router.post("/search", response_model=SearchResponse)
def search_workspace(
    wid: UUID,
    data: SearchRequest,
    db: Db,
    actor: Actor,
    auth: AuthConfig,
    rate: Annotated[Redis, Depends(get_rate_redis)],
    retrieve: Annotated[Callable, Depends(get_searcher)],
):
    consume(rate, counter_key(auth, "search-user", str(actor)), maximum=30, seconds=60)
    try:
        return retrieve(db, actor, wid, data)
    except QueryTooLong:
        raise ApiProblem(
            422, "QUERY_TOO_LONG", "Query exceeds 256 retrieval tokens."
        ) from None
    except SearchScopeTooLarge:
        raise ApiProblem(
            409,
            "SEARCH_SCOPE_TOO_LARGE",
            "Workspace exceeds the current search scope limit.",
        ) from None
    except (ModelUnavailable, IndexUnavailable):
        raise ApiProblem(
            503, "RETRIEVAL_UNAVAILABLE", "Knowledge search temporarily unavailable."
        ) from None
