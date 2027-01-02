# Inaba AI

Cloud control plane and local GPU worker for the Inaba AI robot.

## Development

```powershell
python -m pip install -e ".[dev,postgres]"
Copy-Item .env.example .env
alembic upgrade head
python -m uvicorn apps.control_api.main:app --reload
pytest
```

The default database URL targets local PostgreSQL. Tests use SQLite and do not require a running database.

Set `EXTERNAL_LLM_BASE_URL`, `EXTERNAL_LLM_API_KEY`, and `EXTERNAL_LLM_MODEL` to use an OpenAI-compatible API. The same base URL/key provide the default embedding endpoint; set `EMBEDDING_MODEL` when the provider uses a different embedding model.

## Implemented APIs

- `GET /api/personas/{persona_id}/active`
- `POST /api/memory/search`, `POST /api/memory/candidates`, `POST /api/memory/{id}/confirm`, `POST /api/memory/{id}/supersede`
- `POST /api/chat`
- `POST /api/knowledge/documents`, `POST /api/knowledge/reindex/{id}`, `GET /api/knowledge/search`, `DELETE /api/knowledge/documents/{id}`

## QQ short-message merging

For a single Core worker, set `QQ_BATCH_WINDOW_MS=1000` to merge overlapping short
OneBot webhook requests from the same bot, conversation, and sender. The default
`0` disables merging. `QQ_BATCH_MAX_WAIT_MS` bounds the wait and
`QQ_BATCH_MAX_ITEMS` caps a batch. Messages over 256 characters and messages
without OneBot bot/message IDs bypass the buffer. The generated turn uses arrival
order; the original event IDs are recorded in PostgreSQL for replay suppression.
The pending buffer is in memory: restarting Core can lose messages not yet claimed,
and separate Core workers do not share a buffer.

Recall notices must include the original sender, bot and message ID (and group ID
for group recalls). They cannot cancel another sender's event with the same message ID.

The R13-09 R1 synthetic acceptance runner updates the existing workbook in place:

```sh
.venv/bin/python scripts/r13_09_acceptance.py --remaining --restart-core \
  reports/r13-09-aliyun-01/WMTEWI-R13-09-QQ-INTEGRATION.xlsx
```

It only targets `http://127.0.0.1:25247/tewi`, skips passed rows, and reads candidate
credentials from the protected runtime directory without recording them.
`--remaining` seeds synthetic memory/knowledge records and checks model inputs and
PostgreSQL traces. With `--restart-core`, it also injects contract faults and restarts
only the named R1 Core, PostgreSQL and contract containers. Synthetic embeddings
and model responses are not real model or QQ integration evidence. The internal
Podman network has no DNS: preserve static database/contract addresses and a Core
hosts entry for the contract when recreating these containers.
