"""Authorized passage-search contract."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

Mode = Literal["dense", "sparse", "hybrid"]


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=5, ge=1, le=20)
    mode: Mode = "hybrid"
    document_ids: list[Annotated[UUID, Field(strict=False)]] = Field(
        default_factory=list, max_length=5
    )
    file_type: (
        Literal["pdf", "txt", "docx", "csv", "xlsx", "png", "jpg", "jpeg"] | None
    ) = None
    advanced: bool = False

    @field_validator("query")
    @classmethod
    def usable_query(cls, v: str) -> str:
        if not v.strip() or any(ord(c) < 32 and c not in "\n\r\t" for c in v):
            raise ValueError("Query must contain usable text")
        return v.strip()


class Passage(BaseModel):
    chunk_id: UUID
    document_id: UUID
    filename: str
    chunk_index: int
    index_generation: int | None = None
    source_locator: dict
    text: str
    rank: int
    score: float
    dense_rank: int | None = None
    sparse_rank: int | None = None
    dense_score: float | None = None
    sparse_score: float | None = None


class SearchResponse(BaseModel):
    mode: Mode
    score_kind: Literal["cosine", "bm25", "rrf"]
    limit: int
    count: int
    latency_ms: int
    items: list[Passage]
