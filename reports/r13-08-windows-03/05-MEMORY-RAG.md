# Memory and knowledge

- Exact source identity and rejection matrix: 20/20 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN. Five groups each compare active revision,
  same filename under another owner, old revision rejection, and foreign selection rejection.
- Additional real Qwen answer + exact source cases: 20/20 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN. Five groups check updated versions,
  same filename under B, duplicates, and combined memory/document answers.
- Joint memory/document subset: 5/5 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN.
- Deleted-document search/selection rejection: 5/5 PASS, 0 FAIL, 0 BLOCKED, 0 NOT_RUN.
- Real selected-document chat answers (`knowledge` rows in Local and Hybrid) also check document UUID,
  active version and answer code. Retrieval-only rows are not presented as completed LLM answers.
- Exact pgvector persistence in the real candidate passed for two same-name, different-owner documents.
- Background document indexing `PASS`; during the controlled outage,
  local chat HTTP `200` and work state
  `pending`. Final recovery and pgvector
  proof: `PASS`. Cross-session memory tests check whether the
  model preserves the synthetic identifier, not just that the API has a memory row.
- Chat-originated extraction and one persisted 1536-dimensional memory vector: `PASS`;
  cross-session recall and A/B isolation `PASS`;
  forget `PASS`.
- Tests use synthetic identities. No real chats or personal documents were exported.
