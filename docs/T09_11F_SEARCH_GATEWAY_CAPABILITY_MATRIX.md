# T09-11F Search Gateway Capability Matrix

| Capability | Legacy behavior | New target behavior | Data model | API | Permission | Redaction | External service? | Target substage | Test requirement |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Search request | SearchGateway request | Deterministic mock query | cache/evidence | POST query | Admin | preview/hash | No | F-1 | API |
| quick_search | Quick mode | Deterministic fixture | cache/evidence | POST query | Admin | safe projection | No | F-1 | API |
| fresh_news | Fresh mode | Deterministic fixture | cache/evidence | POST query | Admin | safe projection | No | F-1 | API |
| official_lookup | Official mode | Deterministic fixture | cache/evidence | POST query | Admin | safe projection | No | F-1 | API |
| deep_research | Deep mode | Deterministic fixture | cache/evidence | POST query | Admin | safe projection | No | F-1 | API |
| Search cache | search_cache | Hash/preview cache | search_cache | GET cache | Admin | no raw query | No | F-1 | API |
| Search documents | search_documents | Bounded metadata/preview | search_documents | Internal F-1 | Admin | no body | No | F-1 | model/API |
| Search evidence | search_evidence | Scored safe evidence | search_evidence | GET list/detail | Admin | masked URL | No | F-1 | API |
| Search sources | search_sources | Read-only projection | search_sources | GET sources | Admin | secret ref boolean only | No | F-1 | API |
| Crawl tasks | search_crawl_tasks | Read-only projection | search_crawl_tasks | GET tasks | Admin | safe error only | No | F-1 | API |
| Run due crawl tasks | run-due | Non-mutating would-run | search_crawl_tasks | POST dry-run | Admin | safe sample | No | F-1 | API |
| Evidence scoring | Legacy scores | Fixed deterministic scores | search_evidence | query/detail | Admin | safe values | No | F-1 | API |
| Evidence export | Export | Deferred | n/a | n/a | Admin | n/a | No | F-3 | API/UI |
| Evidence detail | Detail | Safe projection | search_evidence | GET detail | Admin | masked URL/snippet | No | F-1 | API |
| Source management | Source CRUD | Deferred | search_sources | n/a | Admin | secret refs only | No | F-3 | API/UI |
| Crawl task management | Task CRUD | Deferred | search_crawl_tasks | n/a | Admin | safe errors | No | F-3 | API/UI |
| Secret reference | Key config | Reference only | search_sources | GET boolean | Admin | value never returned | No | F-1/F-4 | API |
| Dialogue Debug evidence preview | Debug citation | Deferred safe link | n/a | n/a | Admin | safe projection | No | F-5 | API/UI |
| Browser E2E | Browser workflow | Deferred | n/a | n/a | Admin | n/a | No | F-2 | Playwright |
| External provider integration | Tavily/SearXNG/crawler | Secret-reference adapters | n/a | n/a | Admin | no raw key | Yes, later | F-4 | integration |