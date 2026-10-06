# T09-11 Best-of-Both Design

## Character Cards

Preserve CCv3, full card fields, AIRI extension passthrough, and group-role binding semantics. T09-11B provides additive card/revision/binding records, safe admin CRUD, soft archive, and unknown-extension passthrough rather than legacy file-backed cards. Full prompt access is not a normal card response; only explicit admin CCv3 export includes it. Runtime card selection remains T09-11E.

## Memory

Preserve the five asset semantics and `semantic_type`, filtering, export, and edit intent. Use database records, traces, and future training pipelines instead of JSON/JSONL as the primary store. T09-11A is read-only; edit/delete/clear require scoped confirmation, audit, and T09-11D tests.

T09-11D-1 adds an admin-only read workspace projection over existing atoms, links, owned session messages, behavior examples, and training candidates. Timeline is a derived atom-timestamp view until a separately justified event model exists. Content is truncated and raw prompts, responses, credentials, and tokens remain unavailable.

T09-11D-2 adds a single Dialogue Lab workspace UI with explicit filters, summary metrics, five safe asset views, and a controlled detail panel. Export, JSON edit, deletion, clear range, and bulk deletion remain disabled until D-3 through D-5 safeguards are implemented.

## Model Configuration

Preserve profiles/configuration/overrides as user tasks. Use provider modes, local Worker availability, fallback policy, queue state, timing telemetry, and configured/masked secret projection. Provider edits remain disabled until T09-11C.

T09-11C adds admin-only shared configuration, profile create/copy/update/activate/archive controls, provider config cards, safe runtime summary, and a card-aware resolved-config preview. Only `api_key_env` and `api_key_secret_ref` are persisted or displayed; raw API key values and input controls remain disabled pending a Secret Manager. These saved values do not replace the runtime Settings/ProviderRouter authority in this stage.

## Dialogue Debug

Preserve temporary debug send and scope semantics. Reuse owner-scoped Web Chat and ChatService, exposing final provider, runtime mode, trace ID, and safe timing state. Provider/model override and raw request inspection are T09-11E only; they must preserve fallback policy and never reveal secrets.

## QQ Runtime

Preserve OneBot/NapCat compatibility concepts but not unauthenticated process control. Use Cloud persistent/runtime planning, token-safe webhook auth, outbound `noop`/NapCat state, and event dedup. Runtime control requires explicit action enums, state readback, audit, and T09-11G authorization.