from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


SearchMode = Literal["quick_search", "fresh_news", "official_lookup", "deep_research"]


class SearchQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=512)
    mode: SearchMode = "quick_search"
    use_cache: bool = True


class SearchEvidenceRead(BaseModel):
    id: UUID
    title: str
    url_hash: str
    url_masked: str
    source_name: str
    published_at: datetime | None
    fetched_at: datetime
    snippet: str
    content_hash: str
    credibility_score: float
    freshness_score: float
    relevance_score: float
    quality_score: float


class SearchQueryRead(BaseModel):
    query_preview: str
    mode: SearchMode
    cached: bool
    cache_key: str
    query_hash: str
    redaction_applied: bool = True
    evidence: list[SearchEvidenceRead]


class SearchCacheRead(BaseModel):
    id: UUID
    cache_key: str
    query_hash: str
    query_preview: str
    mode: SearchMode
    evidence_ids: list[str]
    cached_at: datetime
    expires_at: datetime | None


class SearchSourceRead(BaseModel):
    id: UUID
    name: str
    source_type: str
    url_masked: str
    enabled: bool
    has_secret_reference: bool
    schedule_config: dict[str, object]


class SearchCrawlTaskRead(BaseModel):
    id: UUID
    source_id: UUID | None
    mode: str
    status: str
    scheduled_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    last_error: str | None
    result_summary: dict[str, object]


class SearchCrawlDryRunRead(BaseModel):
    would_run_count: int
    sample_tasks: list[SearchCrawlTaskRead]
    external_network_disabled: bool = True
    state_mutated: bool = False