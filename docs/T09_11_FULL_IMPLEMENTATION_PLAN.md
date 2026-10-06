# T09-11 Full Implementation Plan

| Stage | Scope | Required safeguards |
| --- | --- | --- |
| T09-11A | Registry, safe read-only projections, Dialogue Lab information architecture, safe debug chat | Admin-only APIs, no writes, redaction, frontend/backend/E2E tests |
| T09-11B | Persona/card CRUD, CCv3 import/export, extension passthrough, scope binding | Implemented: schema validation, draft/publish/rollback, audit, safe prompt summaries, confirmation |
| T09-11C | Shared config, provider profile/config lifecycle, runtime resolver preview | Implemented locally: admin-only lifecycle, masked references, fallback preservation, audit, saved-config-only memory/AIRI/speech/VRM/Live2D defaults; Secret Manager value writes remain deferred |
| T09-11D | Memory workspace: read projections, export, edit/delete/clear | D-1 through D-5B implemented safe read/export/edit plus atom-only confirmed soft-delete UI/backend and clear preview UI; rollback, clear execution, and bulk limits remain staged |
| T09-11E-1 | Dialogue debug backend | Implemented locally: admin-owned scoped sessions, explicit clear audit, ChatService send, timing/trace projection, one-send catalog-validated external model override, and in-memory redacted request summaries. No UI/browser E2E. |
| T09-11E-2 | Dialogue debug UI/browser E2E | Implemented locally: admin session list/create/detail/switch/clear/send UI; permitted send-time provider/model override; redacted context/raw-debug, trace, and timing summaries; and Playwright validation for admin workflow, user denial, and 390px layout. Frontend-testable features are complete only after browser E2E / Playwright validation. |
| T09-11F-1 | Search gateway/evidence cache backend | Implemented locally: isolated PostgreSQL/Alembic model, deterministic mock query, safe cache/evidence/source/task projections, and non-mutating run-due dry-run. No external search/crawl client. |
| T09-11F-2 | Search Console UI/browser E2E | Implemented locally: safe admin query/mode/cache controls, evidence list/detail, read-only sources/tasks, non-mutating dry-run, and Playwright validation for admin flow, user denial, and 390px layout. Frontend-testable features are complete only after browser E2E / Playwright validation. |
| T09-11F-3 | Source/task management UI | Planned: source/task management and safe dry-run presentation. |
| T09-11F-4 | External search adapters | Planned: secret-reference-only external adapters. |
| T09-11F-5 | Dialogue Debug evidence preview | Planned: safe evidence preview link from Dialogue Debug. |
| T09-11G | QQ runtime action model | Cloud-only operation, action enum, status readback, audit, no public HTTP tokens |
| T09-12A | Real integration acceptance plan/readiness audit | Planned documentation and registry-only acceptance baseline. Mock E2E passed does not mean real acceptance passed; real acceptance requires a controlled test-account canary with browser and trace evidence. |
| T09-12B | Cloud QQ/NapCat runtime readiness dry run | Planned cloud-local/internal path, test-only configuration, rollback, cleanup, and secret-boundary verification. |
| T09-12C through T09-12H | QQ login, private/group/outbound canaries, cleanup/audit, and report | Planned test-account/test-group-only execution; no public HTTP webhook while HTTPS is unavailable, no production configuration change without rollback. |
| T09-12E-2B | Production password login and administrator bootstrap | Implemented locally: isolated password credentials, PBKDF2 verification, opaque existing user sessions, explicit bootstrap CLI, production login UI, and local Playwright validation. No cloud user, database, or Nginx change. |
| T10/T11 | Training data lifecycle | Dataset approval, provenance, privacy and retention controls |

No stage may bypass existing user ownership, service-token boundaries, ProviderRouter/fallback, Worker protocol, QQ dedup, or production deployment controls.