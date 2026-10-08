# T09-16E Persistent Graph Runtime Plan

## Status

Implemented and verified in an isolated data-disk smoke environment. No production Core, database, Web, Nginx, NapCat, or QQ state was changed.

## Runtime Configuration

The normal Core entrypoint now supports explicit opt-in durable graph memory:

- `GRAPH_MEMORY_BACKEND=neo4j`
- `GRAPH_NEO4J_URI`
- `GRAPH_NEO4J_USER`
- `GRAPH_NEO4J_PASSWORD_FILE`
- `GRAPH_NEO4J_DATABASE`

When the backend is not `neo4j`, the runtime composition remains unchanged and retains the current in-memory behavior. When enabled, the password is read only from a root-only file; missing, empty, or broadly readable files fail startup. The Neo4j repository and context provider are installed into the same runtime composition used by graph import, graph summary, and Dialogue Debug.

If the durable backend is enabled but unavailable, readiness reports `graph_memory=unavailable` and returns not ready. It does not fall back to in-memory graph state.

## Planned Persistent Service

| Property | Planned value |
| --- | --- |
| Image | Existing validated local Neo4j community image |
| Data directory | `/mnt/data/inaba-t09-16e/neo4j-production/data` |
| Password file | Root-only file outside the repository and reports |
| Host network exposure | Loopback-only Bolt binding |
| Core connectivity | Internal explicit Neo4j URI configured through production environment management |
| Restart policy | Match existing production container restart policy |
| Backup | Consistent Neo4j backup/export to `/mnt/data/inaba-t09-16e/backups` under a separately approved procedure |

This plan is not a production service deployment instruction. Production Neo4j creation, environment configuration, and Core cutover remain separately authorized steps.