# T09-11C-1 Provider Config API Contract

T09-11C-1 is an admin-only backend foundation. It adds persisted configuration previews, not live deployment mutation; T09-11C-2 owns browser UI and Playwright.

- `GET/PATCH /admin/dialogue-lab/shared-config`: safe shared preferences. PATCH accepts history, provider/model, mode, object-shaped policies/configs and positive embedding dimension.
- `GET/POST /admin/dialogue-lab/provider-profiles`, `PATCH /{id}`, `POST /{id}/copy`, `POST /{id}/activate`, `POST /{id}/archive`: draft/active/archived lifecycle. Activation and archive require `{confirm:true}`; active and last profiles cannot be archived.
- `GET/PATCH /admin/dialogue-lab/provider-profiles/{id}/providers/{provider_id}`: provider defaults, catalog, references and environment-variable names. Requests with `api_key`, token, password, authorization, secret value or database URL fields are rejected.
- `GET /admin/dialogue-lab/runtime-config/resolve?card_id=...`: safe precedence preview: card override, shared config, then missing/system default.
- `GET /admin/dialogue-lab/model-runtime`: the existing route, expanded without duplication with mode/profile/embedding and safe unknown/not-configured runtime states.

All routes require an admin user token; service tokens and ordinary users are denied. API keys are never persisted or returned. Secret references are masked, environment names are allowed, base URLs are masked, and secret value edit remains deferred pending a Secret Manager.
