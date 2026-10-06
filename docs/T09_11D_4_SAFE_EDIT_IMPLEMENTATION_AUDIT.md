# T09-11D-4A Safe Edit Implementation Audit

## Sources and Support

| View | Source | Primary key / concurrency | D-4A edit |
| --- | --- | --- | --- |
| atom | `memory_atoms` / `MemoryAtomRecord` | UUID `id`, `version`, `updated_at`, deterministic record hash | Supported |
| timeline | Derived from atom timestamps | Derived atom ID only; no timeline storage | `edit_supported=false` |
| relationship | `memory_links` | Composite source/target/relation key; no revision field | `edit_supported=false` |
| turn | `messages` joined with sessions | UUID `id`, `updated_at`; raw dialogue text is not an edit contract | `edit_supported=false` |
| training example | `behavior_examples` and `training_candidates` projection | Mixed UUID sources with incompatible payloads | `edit_supported=false` |

The atom safe payload permits only semantic type, replacement content, importance, and confidence. It does not expose a full existing content value: edit schema returns a bounded preview. `expected_record_hash` covers the current editable fields plus version/timestamp, preventing an overwrite after another accepted edit.

## Persistence and Safety

Migration `20261003_0013_memory_workspace_edit_audit` adds revision and audit tables. Revision snapshots store safe atom projections with previews, never raw content. Audit stores outcome and changed field names, never request bodies, headers, or credential values. No existing audit table expressed the required per-record before/after hashes, so a migration is required.

Legacy `data/dialogue` JSON/JSONL is not a stable transactional source: it lacks the current ownership boundary, atomic concurrency check, schema validation, revision numbering, and redaction policy. It is therefore not reused for PATCH.