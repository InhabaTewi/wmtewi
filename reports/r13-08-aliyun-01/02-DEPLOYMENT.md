# Deployment and rollback

## Candidate

| Component | R13-08 | Protected R13-07 |
|---|---|---|
| Core | `127.0.0.1:25236`, healthy | `127.0.0.1:25226`, healthy |
| Web | `127.0.0.1:25237/tewi/` | `127.0.0.1:25227/tewi/` |
| Database | isolated PostgreSQL, revision `20270103_0043` | revision `20270102_0042` |
| Core source SHA | `6f1d18aafe5f68e23fe37ed88f926f8b499df58a` | `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188` |
| Web build SHA | `b6952a1f973431dfaecb17a9cba46439875389a` | `1adbdfce9ed0eaeaf05bc7b5ecba172a4413b188` |

R13-08 PostgreSQL has no host-published port and is attached to its isolated
container network. Core/Web use loopback host bindings. The HTTPS contract
service is reachable only from the isolated network. No public listener was
added.

The production Web build was made with `VITE_APP_BASE=/tewi/`,
`VITE_API_BASE_URL=/tewi`, and the Web source SHA above. The generated assets
are `index-Cp3PRiVL.js` and `index-DSYKNRXQ.css`. `build-info.json` and the
Chromium login-page smoke both match the intended deployment base. Build time
was not captured by the build metadata.

Core OCI image tag and image ID recorded during deployment:
`localhost/inaba-core-r13-08:6f1d18a` /
`252a2b7cda348207192635b1c57b591e4857cbf45f712ea95d0b26a984275def`.

## Rollback boundary

The 0043 database backup and restore drill were verified in isolated
PostgreSQL. For rollback, stop only R13-08 processes, restore the R13-08
database from its protected pre-acceptance dump if required, and redeploy the
previous R13-08 image/build. Do not target R13-07 containers, ports, database,
Worker, GTE socket or credentials. No R13-07 rollback or migration was
performed.
