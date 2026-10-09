# T09-20A Core Image Finalization Plan

## Decision

Image finalization is required. The current source and dependency mounts are a reversible operational bridge, not a standard production image deployment.

## Why a new image was not generated

The image build stopped while committing a layer because the root filesystem had insufficient free space. At stabilization time, root free space was approximately `129 MiB` and root usage was `100%`. The data disk has ample free space, but the active Podman image store is on root storage.

## Required maintenance-window preconditions

1. Authorize a dedicated maintenance window and keep the existing backup and rollback assets intact.
2. Inventory root storage and identify only approved, non-production build cache or temporary artifacts for reclamation. Do not delete old production containers, images, releases, backups, Neo4j data, NapCat, or QQ resources.
3. Establish a root-space budget sufficient for a complete Core image build, candidate run, and rollback image retention. Do not begin if the budget is not met.
4. Repair and test the legacy `message_examples` serialization mismatch so `/admin/dialogue-lab/cards` returns successful typed responses.
5. Retain explicit graph-runtime safeguards: root-only password file, internal-network Neo4j reachability, repository ping, and context source-marker verification.

## Candidate image process

1. Build a new immutable Core image from the current reviewed source.
2. Ensure the image contains the Neo4j dependency rather than relying on the data-disk Python dependency mount.
3. Decide and test the least-privilege secret-access model. The finalized design must preserve root-only password-file semantics without silently weakening file permissions.
4. Run Alembic `current` only in the internal network and confirm the already-applied head revision; do not run an upgrade.
5. Start a one-time candidate Core container on a non-production port and validate live/ready, graph repository type, graph ping, `128`-node summary, graph-memory context, Admin Operations, Dialogue Lab card list, Fixed QA tests, and 390px UI behavior.

## Authorized cutover sequence for the future window

1. Take and verify a fresh backup.
2. Capture non-sensitive active Core topology and preserve the current container/image/env assets.
3. Replace only the Core container with the finalized image, preserving name, loopback port, and internal network. Do not change Nginx.
4. Re-run public health, graph context, admin/viewer authorization, Admin Operations, Dialogue Lab, Fixed QA, memory/session/message totals, and 390px checks.
5. On any failure, recreate the retained previous Core configuration. Do not restore database data automatically.

## Explicit non-goals

No production migration, Web release, Nginx change, NapCat operation, QQ login, QQ messaging, or deletion of retained rollback resources belongs to this finalization plan.