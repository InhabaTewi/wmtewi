# T09-20 Production Migration Execution Report

## Authorization and scope

Production-window work was authorized for the Core schema migration, durable graph binding, and legacy artifact import. Nginx, NapCat, and QQ login/message flows were not changed.

## Completed stages

- Fresh verified backup: `20261009-030051`.
- Alembic upgraded from `20261006_0016` to `20261008_0018` in a one-time container attached to `inaba_internal`.
- Managed Neo4j was retained on its data disk, configured with restart policy `unless-stopped`, and additionally attached to `inaba_internal`.
- Core was replaced under the same service name and loopback port. Its runtime uses the managed Neo4j repository; no Nginx routing change was required.

## Deployment constraint

Building a new Core image failed before image creation because the root filesystem had insufficient free space. No existing image, release, backup, or production data was deleted. The active, already-installed Core image is running the current source and a read-only data-disk Neo4j dependency mount. This is a reversible operational bridge, not an image replacement.

## Result

- Managed graph driver ping: PASS.
- Persisted graph nodes before import: `128`.
- Public live and ready health checks after Core replacement: PASS.
- Production schema head after migration: `20261008_0018`.