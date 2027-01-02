# Worker and Embedding

- Strict native OpenSSH authentication passed without changing keys, permissions or host verification. Effective
  SSH and isolated Core credential group were UID/GID `0/0`. Dedicated Unix socket directory is `0700`;
  Core bind mount is read-only. The actual Core saw the test socket; an unrelated UID could not traverse it.
- GPU Pool held a single Windows Worker at a time. `r13-08-web-01` registered once, saved its authenticated
  token, was ONLINE on RTX 5090 and reused the exact token across a new process start.
- Real CPU GTE: `PASS`, 4 threads, 1536 dimensions, valid/invalid auth `200/401`,
  single/batch ordering, normalization and Chinese semantic similarity checked in the running container.
- Foreground actual file indexing and `vector_dims` proof: `PASS`.
- Reverse SSH loss and recovery: `PASS`;
  observed gap 6078 ms.
- Following the scoped Core and Web update, the Windows profile was pinned to the same build and the
  official status command verified Core, Web, GTE, and `CONTRACT_ONLY`.

Resource window (includes cold load and handoff): 83 samples; peak VRAM 17239 MiB; minimum free 14863 MiB; peak GPU 89%; mean CPU 56.5%.
