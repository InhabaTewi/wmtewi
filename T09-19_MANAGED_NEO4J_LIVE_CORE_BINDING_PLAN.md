# T09-19 Managed Neo4j Live Core Binding Plan

## Result

`Managed live Neo4j binding plan: PASS`

This plan promotes the validated T09-18 candidate to a managed persistent graph service only during a separately approved Core change window. It does not perform that promotion.

| Item | Managed value |
| --- | --- |
| Container name | `inaba-neo4j-managed` |
| Data directory | `/mnt/data/inaba-t09-16e/neo4j-candidate/data` |
| Password file | `/mnt/data/inaba-t09-16e/neo4j-candidate/neo4j-password` with mode `0600` |
| Env-file | `/mnt/data/inaba-t09-16e/neo4j-candidate/neo4j.env` with mode `0600` |
| Host binding | loopback address only |
| Bolt host port | `17687` |
| Restart policy | `unless-stopped` |
| Public exposure | none |

## Controlled Adoption

1. Run the approved preflight helper against the fresh backup.
2. Stop and replace only the T09-18 candidate container with the managed name, same data directory, same loopback binding, and `unless-stopped` policy. Do not delete the data directory.
3. Verify Neo4j connectivity using a process that reads the root-only password file; never place the value in a command line, report, or repository file.
4. Add the following managed Core environment concepts, with no credential value inline: graph backend `neo4j`, graph user `neo4j`, graph password-file path, graph database `neo4j`, and a loopback Neo4j endpoint at the managed port.
5. Restart only the intended managed Core release during the approved window. Do not change Nginx, Web, NapCat, QQ login, or QQ outbound configuration.
6. Verify `/health/ready`, repository `ping()`, Dialogue Debug `graph_memory_context`, and the `graph_memory` source marker.

## Backup and Restore

- Include the data directory in the existing data-disk backup policy before graph import.
- Stop the managed graph container before filesystem-level restore, restore the data directory with its ownership preserved, then start the same managed container definition.
- Core rollback is configuration-only: remove graph backend environment entries and restart the approved Core release. This does not delete graph data.

## Current Candidate Gap

The verified candidate currently has no restart policy. The controlled adoption step supplies `unless-stopped`; it is not applied during this documentation-only package.