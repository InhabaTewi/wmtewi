# T09-11A Foundation Acceptance

## Delivered

- Imported legacy capability reference, parity principles/matrix, best-of-both design, and staged plan.
- Added an immutable server capability registry covering character, prompt, session, provider, memory, knowledge, debug, QQ, evidence, trace, and secret safety tasks.
- Added read-only `/admin/dialogue-lab/*` projections guarded by `require_current_admin_user`.
- Added Dialogue Lab navigation, coverage dashboard, staged disabled operation controls, and an owner-scoped safe Debug Chat path.

## Security Acceptance

- Normal user: `403`; missing or service token: `401` on Dialogue Lab APIs.
- No mutation, migration, runtime control, external LLM call, QQ/NapCat call, or cloud operation is introduced.
- Persona prompts, raw traces, raw model requests, provider keys, service/channel/NapCat tokens, and database URLs are not projected.

## Test Acceptance

- Backend tests cover all Dialogue Lab paths, admin boundaries, stable empty responses, registry contents, and secret redaction.
- Vitest covers capability status/disabled staged controls and API client auth paths.
- Playwright covers admin visibility, capability domains, disabled destructive actions, safe Debug Chat metadata, non-admin navigation denial, and mobile no-horizontal-overflow.

## Deferred

CCv3/card mutation, provider configuration, memory mutation, raw debug, search/evidence, and QQ runtime control remain explicitly disabled and stage-tagged.