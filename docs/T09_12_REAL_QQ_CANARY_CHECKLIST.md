# T09-12 Real QQ Canary Checklist

This checklist is for a future controlled operator-run canary. T09-12A does not execute it.

## Preflight

- [ ] Record the current branch and approved canary commit.
- [ ] Record cloud active and rollback images without secrets.
- [ ] Check the Nginx route; public HTTP is not used for a real QQ webhook.
- [ ] Check Core health, database migration revision, and queue state.
- [ ] Confirm the QQ Channel endpoint exists on the cloud localhost/internal path.
- [ ] Confirm QQ outbound configuration is safe and disabled until the applicable canary.
- [ ] Record the NapCat runtime state; it remains non-logged-in until T09-12C.
- [ ] Confirm the token source is an approved external secret store or operator environment, never Git.
- [ ] Confirm the test account and test group; exclude primary accounts and production groups.
- [ ] Review the cleanup and rollback plans for sessions, messages, channel events, and audit verification.

## During Test

- [ ] Do not paste a token into terminal capture, documentation, issue, or repository.
- [ ] Do not commit or share a QR-login screenshot.
- [ ] Do not expose chat logs, raw message content, or unmasked QQ identifiers.
- [ ] Record trace IDs, session IDs, and channel-event IDs only.
- [ ] Record QQ identifiers only in masked form outside this repository.
- [ ] Use test messages and the test bot nickname only.
- [ ] Keep OneBot/NapCat to cloud localhost or the approved internal-network path.
- [ ] Stop on an unexpected recipient, group, outbound delivery, or secret exposure.

## Post-test

- [ ] Verify expected canary sessions and messages without preserving content in Git.
- [ ] Verify channel events, deduplication, safe audit records, and trace/timing result.
- [ ] Verify cleanup status for sessions, messages, and channel events.
- [ ] Verify rollback status, including a no-change rollback where applicable.
- [ ] Verify no secret leakage in Git status, docs, terminal capture, or retained evidence.
- [ ] Record `secrets exposed: NO` and the production-impact classification.