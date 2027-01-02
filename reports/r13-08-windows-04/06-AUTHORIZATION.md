# Test-account authorization

`allowed_user_ids` is a per-model restriction. The user catalog, grant creation,
initial target selection, budget reservation and pre-dispatch recheck enforce it.
An empty list allows nobody; a restricted model cannot be a global default.
Existing catalog entries without this field retain their original behavior.
Create real test models with an explicit list of synthetic user UUIDs.

No vendor received any private memory or document in this round. Verify
question-only, explicit memory/chunk scope, revocation and A/B separation
against synthetic fixtures before treating the live rows as complete.
