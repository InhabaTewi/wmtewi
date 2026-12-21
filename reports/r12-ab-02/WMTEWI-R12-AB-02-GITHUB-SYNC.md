# WMTEWI R12-AB-02 GitHub Sync

## Source synchronization

- Repository: `https://github.com/InhabaTewi/wmtewi`
- Branch: `feature/wmtewi-r12ab-chat-preference`
- Verified source commit: `817f2082d522e3d266a07401dcde0915931aa990`
- Parent: AB-01 report commit `8e35681bdbbe3a176f08065dc2d8b5875c0231d1`
- Immediately after the source push, remote branch HEAD was read back as the same full SHA. GitHub's commit listing independently returned the commit.
- Reports and evidence were then pushed as normal fast-forward descendants of the source commit.
- `origin/main` at pre-push check: `755e1072e8e9362bc4d70f1b50d453bee30443c6`.
- Push was a normal fast-forward; no force push or main update.
- No open PR was returned for this head branch.

## Files in the source commit

- `packages/providers/base.py`
- `packages/providers/external_openai.py`
- `packages/providers/router.py`
- `packages/reviews/generation.py`
- `packages/reviews/service.py`
- `tests/test_external_openai_provider.py`
- `tests/test_provider_router.py`
- `tests/test_r12_review_generation.py`
- `tests/test_r12_review_workflow.py`
- `apps/web/e2e/r12-review-live.spec.ts`

Synthetic test evidence and acceptance reports are kept under `reports/r12-ab-02/`; no database, API key, token, private key, model weights, or candidate SQLite file was committed.

## Verification

- Full Python suite: passed.
- Web unit suite: 35 passed.
- Web TypeScript check and production build: passed.
- Review-console mocked Chromium tests: 6 passed.
- Isolated real-Qwen/GTE Chromium test: passed.
- Targeted credential-pattern scan: no matches in source, tests, or reports.
- Web lint completed with existing warnings in unrelated UI files; no lint warning was reported for the changed E2E spec.

## Pull request

The available GitHub integration is read-only for pull-request creation and no `gh` CLI is installed. No PR was created.

- Compare page: https://github.com/InhabaTewi/wmtewi/compare/main...feature/wmtewi-r12ab-chat-preference?expand=1
- Suggested title: `WMTEWI R12-A/B: Real Model Review and Preference Feedback`

### Proposed PR body

This PR extends the R12-AB-01 review workflow with per-candidate model Traces and safe Qwen3.5 request options. It records model/version, latency, request/response hashes, and Persona, memory, and knowledge references while preserving the existing human approval gate and Outbox idempotency behavior.

It adds focused provider, workflow, preference, and Outbox tests, and strengthens the isolated Chromium acceptance flow for desktop and 390px mobile review. Real local Qwen/GTE testing verified successful synthetic knowledge and proactive review paths.

Limitations: the seven-case model matrix accepted four complete candidate sets; factual, non-reply, and long-context prompts still produced duplicates. The tested Persona was synthetic. Inference used the direct local provider path rather than the Core/Windows Worker queue. No production service, canonical Persona, real QQ, or training job was changed or exercised. This is not a production release.

## Runtime distinction

The branch was not deployed. The supplied baseline identifies active staging as C20; this task used a separate local candidate API and SQLite database. GitHub source version and running staging version remain separate.
