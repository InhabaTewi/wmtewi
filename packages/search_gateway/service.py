from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.persistence.models import SearchCache, SearchCrawlTask, SearchDocument, SearchEvidence, SearchSource
from packages.schemas.search_gateway import SearchCacheRead, SearchCrawlDryRunRead, SearchCrawlTaskRead, SearchEvidenceRead, SearchMode, SearchQueryRead, SearchSourceRead

_SECRET_MARKERS = ("service_token", "qq_channel_token", "qq_napcat_access_token", "authorization", "database_url", "openai_api_key", "dashscope_api_key", "api_key", "provider key", "password", "secret_value", "bearer token")


class SearchGatewayError(ValueError):
    pass


def hashQuery(query: str) -> str:
    return sha256(query.encode("utf-8")).hexdigest()


def previewQuery(query: str, limit: int = 96) -> str:
    normalized = " ".join(query.split())
    return normalized if len(normalized) <= limit else f"{normalized[:limit - 3]}..."


def maskUrl(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.username or parsed.password:
        raise SearchGatewayError("Credential-bearing URLs are not supported")
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SearchGatewayError("Search URLs must use a safe HTTP URL")
    return f"{parsed.scheme}://{parsed.hostname}{parsed.path or '/'}"


def rejectSecretLikeQuery(query: str) -> None:
    lowered = query.lower()
    if any(marker in lowered for marker in _SECRET_MARKERS) or "@" in urlsplit(query).netloc:
        raise SearchGatewayError("Query cannot include secret-like material")


def rejectSecretLikeMetadata(metadata: dict[str, Any]) -> None:
    for key, value in metadata.items():
        if any(marker in key.lower() for marker in _SECRET_MARKERS):
            raise SearchGatewayError("Metadata cannot include secret-like fields")
        if isinstance(value, dict):
            rejectSecretLikeMetadata(value)


def redactSearchMetadata(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[redacted]" if any(marker in key.lower() for marker in _SECRET_MARKERS) else redactSearchMetadata(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redactSearchMetadata(item) for item in value]
    return value


def _safe_error(value: str | None) -> str | None:
    if value is None:
        return None
    if any(marker in value.lower() for marker in _SECRET_MARKERS):
        return "[redacted]"
    return value[:256]


def _hash(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


class SearchGatewayService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _evidence_read(self, item: SearchEvidence) -> SearchEvidenceRead:
        return SearchEvidenceRead(
            id=item.id,
            title=item.title,
            url_hash=item.url_hash,
            url_masked=item.url_masked,
            source_name=item.source_name,
            published_at=item.published_at,
            fetched_at=item.fetched_at,
            snippet=item.snippet,
            content_hash=item.content_hash,
            credibility_score=item.credibility_score,
            freshness_score=item.freshness_score,
            relevance_score=item.relevance_score,
            quality_score=item.quality_score,
        )

    def _fixture(self, query_hash: str, mode: SearchMode) -> tuple[str, str, str]:
        titles = {
            "quick_search": "Mock search result",
            "fresh_news": "Mock fresh-news result",
            "official_lookup": "Mock official reference",
            "deep_research": "Mock research evidence",
        }
        url = f"https://mock.search.invalid/{mode}/{query_hash[:16]}?query=redacted"
        return titles[mode], maskUrl(url), f"Deterministic {mode} evidence summary."

    def search(self, query: str, mode: SearchMode, use_cache: bool) -> SearchQueryRead:
        normalized = " ".join(query.split())
        rejectSecretLikeQuery(normalized)
        query_hash = hashQuery(normalized)
        cache_key = _hash(f"{mode}:{query_hash}")
        cache = self.session.scalar(select(SearchCache).where(SearchCache.cache_key == cache_key))
        if use_cache and cache is not None:
            evidence = [self.session.get(SearchEvidence, UUID(item)) for item in cache.evidence_ids]
            return SearchQueryRead(query_preview=cache.query_preview, mode=mode, cached=True, cache_key=cache_key, query_hash=query_hash, evidence=[self._evidence_read(item) for item in evidence if item is not None])

        title, url_masked, snippet = self._fixture(query_hash, mode)
        url_hash = _hash(url_masked)
        evidence = self.session.scalar(select(SearchEvidence).where(SearchEvidence.url_hash == url_hash))
        if evidence is None:
            now = datetime.now(UTC)
            evidence = SearchEvidence(title=title, url_hash=url_hash, url_masked=url_masked, source_name="deterministic-mock", published_at=now, fetched_at=now, snippet=snippet, content_hash=_hash(snippet), credibility_score=0.8, freshness_score=0.7, relevance_score=0.9, quality_score=0.8, metadata_={"fixture": True})
            document = SearchDocument(url_hash=url_hash, url_masked=url_masked, title=title, source_name="deterministic-mock", content_hash=evidence.content_hash, content_preview=snippet, fetched_at=now, published_at=now, metadata_={"fixture": True})
            self.session.add_all([evidence, document])
            self.session.flush()
        if cache is None:
            cache = SearchCache(cache_key=cache_key, query_hash=query_hash, query_preview=previewQuery(normalized), mode=mode, response_summary={"evidence_count": 1, "mock": True}, evidence_ids=[str(evidence.id)], metadata_={"redaction_applied": True})
            self.session.add(cache)
        self.session.commit()
        self.session.refresh(evidence)
        return SearchQueryRead(query_preview=previewQuery(normalized), mode=mode, cached=False, cache_key=cache_key, query_hash=query_hash, evidence=[self._evidence_read(evidence)])

    def list_cache(self) -> list[SearchCacheRead]:
        return [SearchCacheRead(id=item.id, cache_key=item.cache_key, query_hash=item.query_hash, query_preview=item.query_preview, mode=item.mode, evidence_ids=item.evidence_ids, cached_at=item.cached_at, expires_at=item.expires_at) for item in self.session.scalars(select(SearchCache).order_by(SearchCache.cached_at.desc()).limit(100))]

    def list_evidence(self) -> list[SearchEvidenceRead]:
        return [self._evidence_read(item) for item in self.session.scalars(select(SearchEvidence).order_by(SearchEvidence.fetched_at.desc()).limit(100))]

    def evidence(self, evidence_id: str) -> SearchEvidenceRead:
        try:
            item = self.session.get(SearchEvidence, UUID(evidence_id))
        except ValueError as exc:
            raise SearchGatewayError("Evidence not found") from exc
        if item is None:
            raise SearchGatewayError("Evidence not found")
        return self._evidence_read(item)

    def list_sources(self) -> list[SearchSourceRead]:
        return [SearchSourceRead(id=item.id, name=item.name, source_type=item.source_type, url_masked=item.url_masked, enabled=item.enabled, has_secret_reference=item.secret_ref is not None, schedule_config=redactSearchMetadata(item.schedule_config)) for item in self.session.scalars(select(SearchSource).order_by(SearchSource.name).limit(100))]

    def list_crawl_tasks(self) -> list[SearchCrawlTaskRead]:
        return [self._task_read(item) for item in self.session.scalars(select(SearchCrawlTask).order_by(SearchCrawlTask.scheduled_at).limit(100))]

    def _task_read(self, item: SearchCrawlTask) -> SearchCrawlTaskRead:
        return SearchCrawlTaskRead(id=item.id, source_id=item.source_id, mode=item.mode, status=item.status, scheduled_at=item.scheduled_at, started_at=item.started_at, finished_at=item.finished_at, last_error=_safe_error(item.last_error), result_summary=redactSearchMetadata(item.result_summary))

    def run_due_dry_run(self) -> SearchCrawlDryRunRead:
        due = list(self.session.scalars(select(SearchCrawlTask).where(SearchCrawlTask.status == "pending").order_by(SearchCrawlTask.scheduled_at).limit(10)))
        return SearchCrawlDryRunRead(would_run_count=len(due), sample_tasks=[self._task_read(item) for item in due])