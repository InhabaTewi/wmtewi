# T09-20B Root Filesystem Recovery Report

## Before recovery

The root filesystem was `100%` used with approximately `126 MiB` free. The data disk had approximately `99 GiB` free.

## Read-only inventory

- Podman storage occupied approximately `28 GiB`; retained images and containers were excluded from cleanup.
- Active and archived system journals occupied approximately `3.9 GiB`.
- Root user development caches included pip, Playwright, Node, Electron, and node-gyp caches.
- Package-manager cache and temporary Node/Playwright compilation caches were present.

## Safe cleanup performed

- Vacuumed the system journal to `512 MiB` retained usage.
- Removed only disposable root development caches: pip, Playwright, Node, Electron, and node-gyp.
- Removed temporary Node and Playwright transform caches.
- Cleared package-manager cache.
- Pruned only unused dangling Podman images and builder cache.

No active containers, tagged rollback images, Web releases, backups, Neo4j data, production environment files, NapCat data, or QQ resources were deleted.

## Result

- Root free before: approximately `126 MiB`.
- Root free after: approximately `6.1 GiB`.
- Root usage after: `93%`.
- Data disk free after: approximately `99 GiB`.

The mandatory `2 GiB` recovery target was met. The recommended `10 GiB` target was not met; capacity should be reviewed again before future large builds.