# WMTEWI R13-03-ALIYUN-02 Report

Status: IN PROGRESS — real Worker integration verified, several findings and two blockers recorded.

## Part 一 — Windows access info (returned to operator)

| Item | Value |
| --- | --- |
| Test deploy dir | `/proj/wm/staging/r13-03-aliyun/` |
| Worker bootstrap token | `/proj/wm/staging/r13-03-aliyun/credentials/worker-bootstrap.token` (mode 600) |
| SCP template | `scp root@8.130.140.208:/proj/wm/staging/r13-03-aliyun/credentials/worker-bootstrap.token .` (port 22) |
| Admin credential method | `admin-password.txt` (mode 600, scp/out-of-band only; never echo value) |
| Worker ID | `r13-web-01` — status ONLINE (live heartbeat) |
| Bootstrap re-register | `worker_bootstrap_new_only=true` → duplicate worker_id returns 409; bootstrap still enables NEW worker registration |
| Probe impact | synthetic `r13-probe-worker-01` is OFFLINE and separate from the real worker |
| Bootstrap expiry | static file, no expiry; revoke = delete file + restart container (or replace token) |
| AliyunServer2 mapping | hostname `iZ0jl9dl5tepnsk78eh513Z`, EIP `8.130.140.208`, active SSH from the Windows host |

No real credentials are included in this report or the repository.

## Part 二 — Real Worker integration (verified)

- register / heartbeat: `r13-web-01` ONLINE, continuous heartbeat confirmed (post-restart heartbeat observed).
- RTX 5090 hardware: reported VRAM ~32 GB total, ~24.5 GB used after model load.
- capabilities: `llm.inference`, `tts` (both `available`).
- model pool: `qwen-test` loaded on demand.
- inference create + claim + result return: real LOCAL_ONLY inference completed end-to-end.
  - session `2f853bf3-…`, trace `84a6b214-…` (masked in repo).
- Web session persistence: user + assistant messages persisted with matching trace_id.
- TTS return: capability advertised (`tts` available) but no TTS request exercised end-to-end yet.
- restart recovery: worker reconnected after a Core container restart (heartbeat continued).

## Part 三 — Readiness audit + fix (implemented + verified)

Finding: `check_llm_readiness` used the global provider router (`llm_provider_mode`, default `cloud`) and therefore reported `llm: unavailable` even though a real GPU pool worker (`r13-web-01`) serves LOCAL_ONLY chat. No `worker_pool` dimension existed.

Fix (in `apps/control_api/dependencies.py`):
- Added `check_worker_pool_readiness()` — checks the GPU pool LLM worker via `PoolProvider(…, LLM_INFERENCE).health()`.
- `readiness_report()` now reports `worker_pool` separately and treats LLM serving as available when either the external provider OR the local pool worker is healthy.

Verified readiness (test Core, after rebuild + restart):

```json
{"status":"degraded","database":"ok","persona":"ok","llm":"unavailable","embedding":"unavailable","worker_pool":"healthy"}
```

- `database` / `persona` / `worker_pool` are real checks (no faked 200 / faked dependency).
- `llm` / `embedding` remain `unavailable` because no external provider credentials are configured (correct, not faked).
- Note: `/health/ready` returns HTTP 503 for any status other than `ready` (including `degraded`). This pre-existing mapping may warrant review, but it is not faked — it accurately reports partial availability.

## Part 四 — External provider (BLOCKED)

No real external provider is configured. Only the synthetic mock provider (`wmtewi-r12b-mock-provider`) exists. Historical model names (`qwen3.7-plus-2026-05-26`, `qwen-plus-character`, etc.) are operator inventory, not proof of a live credential. Requires operator-provided DashScope / OpenAI-compatible credentials.

## Part 五 — Embedding / knowledge base

- Dimension consistent at 1536: local GTE `Alibaba-NLP/gte-Qwen2-1.5B-instruct` (1536) + external `qwen3.7-text-embedding` (1536) + DB `vector(1536)`.
- `WorkerCapability` has no embedding capability; embedding is a separate service (Windows loopback) or external provider.
- Test Core embedding is unset (external, no credentials) → `embedding: unavailable` is accurate.

## Part 六 — Persona (BLOCKER: stub persona)

The active persona `inaba`/`inaba-1` is a one-line placeholder ("你是因幡未梦。保持角色一致性…"). Real inference consequently produced the wrong franchise (Blue Archive 千禧年科技学园 instead of Touhou 迷途竹林). Full `inaba-2` exists at `source/r10-unified/configs/persona/inaba.yaml` (Touhou setting) and should be promoted to the test DB. `inaba-core-3` / `inaba-web-3` / `r10-isolated-test` were not found in the workspace.

## Part 七 — NapCat (BLOCKED: official source discontinued)

- Historical: `inaba-napcat-canary-login` container (exit 137) existed on the old server only; no NapCat assets on the current server.
- Official `NapNeko/NapCatQQ` repo README now reads "Ending / 到这里告一段落" (commits `docs: ending`, `Keep README only`; last push 2026-11-12).
- Official registry `docker.napneko.com` DNS resolution FAILED; docs site 404.
- Deploying from an unofficial/community fork would violate the "official trusted source" requirement — awaiting operator decision.

## Part 八 — Acceptance B/C prep

Acceptance A real LOCAL_ONLY inference path is verified. B/C remain pending provider credentials (Part 四) and persona correction (Part 六).

## Part 九 — GitHub sync

This report and the Part 三 fix are committed to a feature branch (not `main`). No credentials, env vars, DB URLs, or logs are included.

## Part 十 — Execution notes

Part 一 was completed first. Single blockers (Part 四 credentials, Part 七 official source) do not halt the remaining parts. Production process / UDS / training / production persona were not touched.
