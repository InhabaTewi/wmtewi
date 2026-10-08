# Graphiti Sanitized Export Contract

The exporter may emit only the version, source system, character key, export time, exclusion attestations, bounded episode/fact/entity/relationship summaries, source mapping, and redaction summary defined by the JSON Schema.

It must omit identity fields, credentials, runtime state, raw conversations, connection details, and provider configuration. It must scan the artifact before approval, preserve only redacted provenance, and support deletion of an imported candidate graph by replacing its character partition.

Historical graph migration is `BLOCKED_EXPORT_REQUIRED` until an operator supplies an approved artifact that satisfies this contract. Production import requires separate approval.