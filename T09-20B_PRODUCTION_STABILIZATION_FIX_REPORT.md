# T09-20B Production Stabilization Fix Report

## Delivered changes

- Recovered root filesystem capacity through low-risk cache and journal cleanup.
- Committed the legacy dialogue-card compatibility fix: `6a442e0`.
- Built finalized image `localhost/inaba-core:t09-20b-6a442e0-card-schema-fix`.
- Validated the image on a non-routed loopback candidate before activation.
- Replaced only the routed Core container with the finalized image.

## Finalized runtime

The active Core uses the finalized image and retains only the root-only Neo4j password-file mount. The previous current-source mount and external Python dependency mount are no longer present. The Core runs with the validated root runtime override so it can read the required root-only password file.

## Validation

- Public live and ready health: PASS.
- Active graph-memory repository and context marker: PASS.
- Imported graph node count: `128`.
- Dialogue card adapter: PASS.
- Dialogue Lab and Dialogue Debug loading: PASS.
- Admin card workspace and Admin Operations: PASS.
- 390px Admin Operations smoke: PASS, no horizontal overflow.
- Anonymous admin card request: denied with `401`.
- Credential-leakage scan: PASS.
- Fixed QA focused priority tests: PASS.

## Boundaries preserved

No production database migration was run. No Web release or Nginx change occurred. NapCat was not started, stopped, or reconfigured. QQ login and messaging were not performed.

## Rollback readiness

The verified backup, previous Core images, original environment snapshot, older rollback Core image, existing Web releases, and Neo4j data remain present. No rollback was required.