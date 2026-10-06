# T09-11B Character Card API Contract

All endpoints are admin-only and use the existing bearer user token. Service tokens are not administrators. Normal card list/detail projections never return `system_prompt` or `post_history_instructions`; they return `{length, sha256, updated_at}` summaries and redact secret-shaped values recursively.

| Method | Endpoint | Request | Response | UI use |
|---|---|---|---|---|
| GET | `/admin/dialogue-lab/cards` | optional `search`, `provider`, `model`, `status` | safe card list | library and filters |
| GET | `/admin/dialogue-lab/cards/{card_id}` | none | safe card plus revisions | editor |
| POST | `/admin/dialogue-lab/cards` | card fields | safe card | create |
| PATCH | `/admin/dialogue-lab/cards/{card_id}` | changed card fields | safe card | save; prompt fields only when replaced |
| POST | `/admin/dialogue-lab/cards/{card_id}/publish` | `{confirm:true,note?}` | safe card | publish |
| DELETE | `/admin/dialogue-lab/cards/{card_id}` | `{confirm:true,note?}` | safe card | soft archive |
| POST | `/admin/dialogue-lab/cards/{card_id}/rollback` | `{confirm:true,revision_number,note?}` | safe card | confirmed rollback |
| POST | `/admin/dialogue-lab/cards/import-ccv3` | `{card: CCv3}` | safe card | file import |
| GET | `/admin/dialogue-lab/cards/{card_id}/export-ccv3` | none | CCv3 document | explicit confirmed download only |
| GET | `/admin/dialogue-lab/card-bindings` | none | masked binding list | binding status |
| POST | `/admin/dialogue-lab/card-bindings/debug-default` | `{card_id}` | binding | debug default |
| POST | `/admin/dialogue-lab/card-bindings/bot-default` | `{card_id}` | binding | bot default |
| POST | `/admin/dialogue-lab/card-bindings/group` | `{card_id,group_id}` | masked binding | dummy group assignment |

Validation and lifecycle failures return FastAPI `{detail: string}` with `422`; absent cards return `404`. Archive is never a hard delete. Export is the only deliberate prompt-bearing response and is admin-only; client code does not log it.
