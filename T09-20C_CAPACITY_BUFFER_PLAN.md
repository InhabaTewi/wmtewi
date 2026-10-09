# T09-20C Capacity Buffer Plan

## Current capacity

- Root free space: `6,377,533,440` bytes, approximately `5.94 GiB`.
- Preferred build buffer: `10 GiB` free.
- Additional buffer required: approximately `4.06 GiB`.
- Data disk free space: approximately `99 GiB`.

## Current storage facts

- The current low-risk cache recovery already reduced journals and user build caches.
- Podman reports no reclaimable images or containers; do not run broad prune commands.
- `/var/lib/containers` remains the major root-resident container-storage location.
- Web releases occupy little space and must remain retained under the current policy.
- Current journal, package cache, root cache, and temporary directories are below the amount needed to reach the preferred buffer by themselves.

## Future approved maintenance actions

1. Perform a human-reviewed inventory of inactive Podman volumes and build artifacts before removing any item. Preserve every volume tied to a retained container, rollback image, database, Neo4j, or release.
2. Move future staging exports, build contexts, pip cache, Node cache, and temporary build directories to the data disk. Set build-time temporary and cache paths there before invoking future builds.
3. Evaluate a planned Podman storage migration to the data disk only in a separately authorized maintenance window with a tested rollback procedure. Do not move active graph or database data as part of a cache task.
4. Review old images and Web releases manually against the rollback policy. No candidate may be removed until its rollback role is explicitly retired and an approved replacement is verified.
5. Re-measure root free space before every image build. Defer nonessential builds if free space is below `10 GiB`.

## Explicitly excluded actions

This plan does not authorize deleting rollback Core images, retained Web releases, database backups, Neo4j data, production environment files, active containers, NapCat resources, or QQ resources.