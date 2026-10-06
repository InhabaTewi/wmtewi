# Legacy Dialogue Lab Capability Reference

## Purpose

This is an imported, normalized capability reference from the user-provided legacy Dialogue Lab technical description. It records domain semantics and user tasks only. It is not a Flask/Jinja/API/data-storage implementation template.

## Legacy Domains

| Domain | Legacy capability semantics |
| --- | --- |
| Character cards | Card library/search, provider/model filtering, create, CCv3 import/export, identity/behavior/modules/settings, greetings/examples, AIRI extensions, debug/bot defaults, and group application |
| Scope and sessions | Scoped active card/session selection for web-debug, bot-default, and group scopes plus session message access |
| Provider configuration | Shared dialogue configuration, provider configurations/profiles, environment-key references, default model, profile lifecycle, and card-module overrides |
| Memory assets | Atoms, timeline, relationships, raw turns, training examples, filters, search, export, JSON edit, delete, clear range, and semantic types |
| Dialogue debug | Session selection, clear/delete, temporary provider/model override, send/debug, raw model request, and debug payload |
| QQ runtime | go-cqhttp, NapCat/NTQQ, Lagrange.OneBot concepts, profile/config/action/input, and group role binding |
| Search evidence | Cache/documents/evidence/sources/crawl tasks and quick/fresh/official/deep search modes |
| Observability | Recent trace, evaluation, and training statistics |
| Secret handling | Local secrets, sanitized shared configuration, and secret scanning |

## Compatibility Constraints

- Legacy scope isolation remains a required semantic. New scope/session/card relationships must also preserve user ownership and QQ private/group mappings.
- CCv3 and AIRI extension semantics are compatibility targets. The new database model remains PostgreSQL/pgvector/Core-first.
- Legacy destructive operations are references only. New mutations require admin authorization, explicit confirmation, audit, validation, and tests.
- Raw prompts, provider requests, runtime controls, and local secret storage must not be copied into the new exposure model.