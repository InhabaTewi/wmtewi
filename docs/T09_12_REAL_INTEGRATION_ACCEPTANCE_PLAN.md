# T09-12 Real Integration Acceptance Plan

## Status and Scope

T09-12A establishes the readiness audit and controlled acceptance process. It does not connect to QQ, start NapCat, alter cloud resources, consume real data, or store secrets. Mock and browser E2E acceptance is necessary but does not equal real acceptance.

Real acceptance is complete only after controlled canary evidence from a test QQ account, a test QQ group where applicable, browser validation where a frontend is involved, and redacted trace/audit evidence.

## Acceptance Targets

The eventual acceptance program covers Web Chat real data, Dialogue Lab real debug sessions, Character Card and Persona switching, Shared Config and Provider Profile real configuration reads, Memory Workspace read/edit/delete, Dialogue Debug sends, later Search Console search/evidence-cache validation, QQ private/group messages, NapCat outbound, cloud internal HTTP delivery, and the future HTTPS webhook path.

## QQ Canary Principles

Every canary uses a test QQ account, test group, test messages, a test bot nickname, independently scoped canary configuration, and sessions that can be cleaned up. Tokens must be dummy or canary-only, minimally privileged, sourced outside Git, and revocable.

Prohibited: using a primary QQ account; exposing a real token on public HTTP; committing QR-login images, QQ/NapCat tokens, account identifiers, cloud artifacts, logs, or chat content; committing real user data as fixtures; or changing production configuration without a tested rollback plan.

## Current HTTP Constraint

Cloud public ingress is currently HTTP only. A real QQ webhook must not use that public HTTP ingress. Until HTTPS is available, the only permitted real QQ/NapCat topology is:

```text
cloud NapCat / OneBot runtime
  -> cloud localhost / internal network HTTP
  -> Core QQ Channel endpoint
```

After HTTPS is enabled, the future webhook target is:

```text
https://wmtewi.space/tewi/channels/qq/onebot/events
```

This future route is not enabled or tested by T09-12A.

## Staged Acceptance

| Stage | Scope | Exit condition |
| --- | --- | --- |
| T09-12A | Real integration plan and readiness audit | Documentation, registry, cleanup/rollback gates, and secret boundaries reviewed. |
| T09-12B | Cloud QQ/NapCat runtime readiness dry run | Runtime remains non-logged-in; internal route, minimal permissions, rollback, and cleanup are verified. |
| T09-12C | Real QQ login with test account | Test-account login succeeds without committing QR or credentials. |
| T09-12D | Real private-message canary | Test private inbound reaches Core with safe session, trace, event, and dedup evidence. |
| T09-12E | Real group-message canary | Test-group inbound respects isolation and produces safe evidence. |
| T09-12F | Real outbound-reply canary | Test-only private/group outbound delivery and status are verified. |
| T09-12G | Cleanup, audit, and rollback validation | Canary data cleanup, audit/dedup checks, and rollback are evidenced. |
| T09-12H | Real integration acceptance report | Redacted final report records outcomes and remaining risk. |

## Required Canary Record

Each case records a non-secret test ID, date/time, environment, `test account only` QQ-account type, `test group only` group type where applicable, message type, expected result, actual safe result summary, generated session ID, trace ID, channel event ID, outbound status, cleanup status, rollback status, `secrets exposed: NO`, and production impact of `NONE`, `LOW`, or `KNOWN` with a redacted reason.

## Evidence and Retention

Keep only redacted browser evidence, masked account identifiers, trace/session/channel-event IDs, timing, deduplication result, audit result, cleanup result, and rollback result in the operator-controlled acceptance record. Never retain QR screenshots, tokens, raw chat messages, raw request bodies, or unmasked account/group identifiers in this repository.

## T09-12A Exit Criteria

T09-12A is ready for T09-12B only when the matrix and checklist are reviewed, each real-canary capability remains disabled in the registry, no real QQ or data has been touched, and the operator has separate test-account, test-group, cleanup, rollback, and token-source plans.