# T09-11C Shared Config and Provider Profiles

## Delivered

T09-11C adds an admin-only configuration foundation and Dialogue Lab UI for shared dialogue settings, provider profiles, provider configuration cards, runtime summary, saved memory runtime configuration, AIRI saved modules, and resolved configuration preview. Profiles support create, copy, update, activate, and archive lifecycle operations. The preview shows source badges such as `card_override`, `shared_config`, `provider_default`, `system_default`, and `missing`; card provider/model overrides take precedence when present.

Provider configuration is a safe projection/update surface for default models and secret references. Model Runtime extends the existing endpoint rather than adding a duplicate route. Unknown and unavailable runtime facts remain explicitly unknown or not configured.

## Secret Strategy

Raw API keys are never persisted, returned, rendered, logged, or accepted by a browser input. The only supported key references are `api_key_env` and `api_key_secret_ref`; references are masked in projections. Secret value editing is disabled and planned for a future Secret Manager. Base URLs are also masked and credential-bearing URL values are rejected.

## Boundaries

This stage does not implement memory atom/timeline/relationship/turn/training-record management; memory JSON edit/delete/clear; send-time provider/model overrides; raw model-request debug; actual TTS/VRM/Live2D runtime; QQ process control; or Search Gateway UI. Those scopes remain T09-11D Memory Workspace, T09-11E Dialogue Debug, T09-11F Search Gateway, and T09-11G Runtime Management.

All configuration APIs require an administrator user. Service tokens and ordinary users remain forbidden. T09-11C is local implementation only and does not modify production, Nginx, provider routing, Workers, QQ/NapCat, or deployment secrets.