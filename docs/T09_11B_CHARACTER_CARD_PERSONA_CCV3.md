# T09-11B Character Card, Persona, and CCv3

T09-11B adds a card library without replacing the established `PersonaVersion` runtime path. It uses additive `character_cards`, revision snapshots, and scope bindings, leaving runtime card selection for T09-11E.

## Model and Safety

Cards cover identity, behavior, module configuration, draft/published/archived state, safe prompt summaries, and soft archive. Every create/update/lifecycle action records a revision. Defaults are exclusive per debug/bot scope; group IDs are masked in projections. Admin authorization is mandatory; no QQ/NapCat message or runtime action occurs.

CCv3 import maps standard fields and preserves unrecognized `data` values under `metadata.ccv3_unknown`, while extensions are preserved unchanged. Explicit admin export restores those values and contains no internal database fields. Prompt text is never provided in regular list/detail responses.

## UI and Tests

Dialogue Lab hosts the Character / Persona Library with filtering, create/edit, safe prompt replacement, import/export, lifecycle/revision controls, and local binding controls. Module configuration is saved only; provider/runtime integration is deferred. Backend tests cover permission, redaction, revisions, bindings, archive and CCv3 passthrough. Web checks cover type/build/UI compatibility.

## Deferred

T09-11C owns provider profiles, T09-11D owns mutable memory, and T09-11E owns runtime card/provider selection and full prompt debug policy. This stage does not expose raw model requests, invoke external providers, or operate QQ infrastructure.
