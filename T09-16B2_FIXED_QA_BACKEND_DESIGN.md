# T09-16B2 Fixed QA Backend Design

## Storage

`fixed_qa_sets` stores a sanitized import version and active state. `fixed_qa_entries` stores matchable entries with a foreign key to the set, character partition, matching method, priority, and active state.

The migration adds indexes for set ownership, character lookup, match type, priority, and active filtering.

## Import Boundary

Only a strict DTO is accepted. Each entry has a question, answer, match type, optional trigger, category, priority, and enabled flag. The importer rejects duplicate version imports for the same character and rejects sensitive or long numeric strings before persistence.

## Matching Policy

1. Filter to the selected character and active set/entry records.
2. Attempt exact matches first.
3. Attempt keyword matches second.
4. Within each pass, use descending priority.

The result contains a source marker only when matched. There is no implicit fallback value.

## Dialogue Debug Integration

Dialogue Debug runs the matcher before constructing a provider request. A match returns a generated trace identifier, `provider: fixed_qa`, `runtime_mode: fixed_qa`, and `response_source: fixed_qa`. The provider path remains unchanged for a miss and explicitly returns `response_source: provider`.

The raw-debug projection contains only the source marker for a Fixed QA hit.