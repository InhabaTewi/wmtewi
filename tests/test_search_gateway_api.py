from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.persistence.models import SearchCrawlTask, SearchSource


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(session, monkeypatch):
    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", True)
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-token"))
    app.dependency_overrides[dependencies.get_session] = override_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def login(client: TestClient, username: str, admin: bool = False) -> str:
    return client.post("/auth/dev-login", json={"username": username, "admin": admin}).json()["access_token"]


def test_search_gateway_requires_admin_and_has_stable_empty_resources(client: TestClient) -> None:
    user, admin = login(client, "search-user"), login(client, "search-admin", True)
    paths = ["/admin/dialogue-lab/search/cache", "/admin/dialogue-lab/search/evidence", "/admin/dialogue-lab/search/sources", "/admin/dialogue-lab/search/crawl-tasks"]
    for path in paths:
        assert client.get(path, headers=auth(user)).status_code == 403
        assert client.get(path, headers=auth("service-token")).status_code == 401
    assert client.get("/admin/dialogue-lab/search/sources", headers=auth(admin)).json() == []
    assert client.get("/admin/dialogue-lab/search/crawl-tasks", headers=auth(admin)).json() == []


@pytest.mark.parametrize("mode", ["quick_search", "fresh_news", "official_lookup", "deep_research"])
def test_search_modes_are_deterministic_cached_and_safe(client: TestClient, mode: str) -> None:
    admin = login(client, f"search-{mode}", True)
    first = client.post("/admin/dialogue-lab/search/query", headers=auth(admin), json={"query": "public topic", "mode": mode, "use_cache": True})
    assert first.status_code == 200
    body = first.json()
    assert body["mode"] == mode and body["cached"] is False and body["redaction_applied"] is True
    assert body["query_preview"] == "public topic" and len(body["evidence"]) == 1
    evidence = body["evidence"][0]
    assert evidence["url_masked"].startswith("https://mock.search.invalid/") and "?" not in evidence["url_masked"]
    assert {"credibility_score", "freshness_score", "relevance_score", "quality_score"} <= set(evidence)
    second = client.post("/admin/dialogue-lab/search/query", headers=auth(admin), json={"query": "public topic", "mode": mode, "use_cache": True})
    assert second.status_code == 200 and second.json()["cached"] is True
    cache = client.get("/admin/dialogue-lab/search/cache", headers=auth(admin))
    evidence_list = client.get("/admin/dialogue-lab/search/evidence", headers=auth(admin))
    detail = client.get(f"/admin/dialogue-lab/search/evidence/{evidence['id']}", headers=auth(admin))
    assert cache.status_code == evidence_list.status_code == detail.status_code == 200
    assert cache.json()[0]["query_preview"] == "public topic" and detail.json()["id"] == evidence["id"]


def test_search_validation_redacts_rejected_query_values(client: TestClient) -> None:
    admin = login(client, "search-validation", True)
    secret_query = "OPENAI_API_KEY=real-looking-value"
    response = client.post("/admin/dialogue-lab/search/query", headers=auth(admin), json={"query": secret_query})
    assert response.status_code == 400 and "real-looking-value" not in response.text
    assert client.post("/admin/dialogue-lab/search/query", headers=auth(admin), json={"query": "", "mode": "quick_search"}).status_code == 422
    invalid = client.post("/admin/dialogue-lab/search/query", headers=auth(admin), json={"query": "safe", "mode": "not-a-mode"})
    assert invalid.status_code == 422 and "not-a-mode" not in invalid.text
    assert client.post("/admin/dialogue-lab/search/query", headers=auth(admin), json={"query": "x" * 513}).status_code == 422


def test_sources_and_crawl_dry_run_are_safe_and_non_mutating(client: TestClient, session) -> None:
    source = SearchSource(name="fixture-source", source_type="local", url_masked="https://fixture.invalid/source", enabled=True, secret_ref="secret-reference-only", schedule_config={"interval": "daily", "api_key": "hidden"})
    session.add(source)
    session.flush()
    task = SearchCrawlTask(source_id=source.id, mode="quick_search", status="pending", scheduled_at=datetime.now(UTC), last_error="provider key hidden", result_summary={"safe": True, "secret_value": "hidden"})
    session.add(task)
    session.commit()
    admin = login(client, "search-dry-run", True)
    sources = client.get("/admin/dialogue-lab/search/sources", headers=auth(admin))
    dry_run = client.post("/admin/dialogue-lab/search/crawl-tasks/run-due-dry-run", headers=auth(admin))
    assert sources.status_code == dry_run.status_code == 200
    assert sources.json()[0]["has_secret_reference"] is True and "secret-reference-only" not in sources.text and "hidden" not in sources.text
    assert dry_run.json()["would_run_count"] == 1 and dry_run.json()["state_mutated"] is False and dry_run.json()["external_network_disabled"] is True
    assert dry_run.json()["sample_tasks"][0]["last_error"] == "[redacted]" and dry_run.json()["sample_tasks"][0]["result_summary"]["secret_value"] == "[redacted]"
    session.expire_all()
    persisted = session.get(SearchCrawlTask, task.id)
    assert persisted is not None and persisted.status == "pending" and persisted.started_at is None and persisted.finished_at is None