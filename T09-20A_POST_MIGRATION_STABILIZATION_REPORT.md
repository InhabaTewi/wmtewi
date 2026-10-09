# T09-20A Post-Migration Stabilization Report

## Scope

This was an observation-only stabilization pass in `LOCAL_CLOUD_MODE`. No production database migration, Core or Web cutover, Nginx mutation, NapCat operation, QQ login, QQ message, container deletion, image deletion, or release deletion was performed.

## Current production health

- Public `/tewi/health/live`: PASS (`200`).
- Public `/tewi/health/ready`: PASS (`200`).
- Public build metadata: readable.
- Core container: running on the retained loopback binding.
- Production entity totals: cards `4`, memory atoms `95`, sessions `18`, messages `208`.
- Managed Neo4j: running, restart policy enabled, and attached to the internal network.
- Active graph store: `Neo4jGraphMemoryRepository`.
- Graph-memory context: PASS with source marker `graph_memory` and `128` nodes.

## Admin and security checks

- Existing authenticated admin UI: PASS.
- Admin Operations overview: PASS; memory, session, and trace content loaded.
- 390px Admin Operations smoke: PASS; no horizontal overflow.
- Dialogue Lab shell and migrated memory count: PASS.
- Anonymous request to the real admin route: denied with `401`.
- Viewer policy is enforced by `require_current_admin_user`; no standalone viewer browser session was available for an end-to-end role-session check, and no user or credential was created to manufacture one.
- Fixed QA precedence tests: PASS (`7 passed`). Production currently contains zero Fixed QA sets, so no live Fixed QA match was executed.
- Credential-leakage scan of recent Core logs: PASS. Runtime environment inspection was restricted to redacted variable names.

## Stabilization blockers

1. Dialogue Lab card-list regression: `/admin/dialogue-lab/cards` returns `500`. Imported legacy cards contain paired `message_examples` values, while `CharacterCardRead` requires strings. The result blocks the Dialogue Debug card list and its session-data view, although the Dialogue Lab shell remains available.
2. Root filesystem pressure: root has approximately `129 MiB` free and reports `100%` use. This previously prevented committing a new Core image layer. The data disk has approximately `99 GiB` free.

## Current deployment deviation

The current Core container uses the retained previous image with the current source mounted read-only, plus a read-only Neo4j Python dependency directory on the data disk. It also runs as root so it can read the required root-only graph password file. This differs from the standard deployment model of a self-contained, non-root Core image.

## Rollback readiness

Rollback assets remain intact: verified backup `20261009-030051`, the original root-only Core environment snapshot, the previous Core image, the older rollback Core image, prior Web release, and managed Neo4j data all remain present. No rollback action was taken.

## Result

Production is healthy for public live/ready, data access, durable graph memory, and the Admin Operations workflow. It is not fully stabilized for Dialogue Lab card/debug workflows until the card serialization mismatch is repaired in an authorized maintenance window.