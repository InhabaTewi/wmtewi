# T09-11C Shared Config Implementation Audit

## Existing Reusable Runtime Facts

`packages.persistence.config.Settings` is environment-backed and already defines provider mode (`cloud`, `local_worker`, `prefer_local_with_cloud_fallback`), cloud provider/model/timeouts/retries, embedding provider/model/dimension (default 1536), and `SecretStr` API keys. `ProviderRouter` and `FailoverPolicy` remain the runtime authority; local Worker availability derives from `WorkerRegistryService`, and queue state from `InferenceJob` records. Knowledge uses the configured embedding provider and pgvector where supported.

Admin authorization already uses `require_current_admin_user`; service tokens are not admin tokens. T09-11B supplies safe redaction helpers and card-level provider/model override fields.

## Missing Configuration Layer

There is no shared-config table, provider-profile/provider-config table, config revision store, Secret Manager, or secret-reference persistence. Current settings are deployment environment values, not browser-editable state. No database or frontend response may retain raw API keys. Base URLs and tokens are similarly unsuitable for normal projection.

## T09-11C Design Decision

Add additive profile/shared/provider-config/revision tables in migration `20261003_0012_shared_provider_config`. Persist only non-secret operational preferences plus secret reference/environment-variable names and configured/missing status. Do not write secret values and do not make the new configuration live runtime authority in this stage. The resolver is an admin preview: card override, shared profile, provider default, then system default, with source labels and no secret fields.

This intentionally does not copy legacy `local_secrets.json`: deployment ownership remains environment/secret-manager based. A future Secret Manager may satisfy references; until then UI must state that secret value updates require deployment/Secret Manager handling.
