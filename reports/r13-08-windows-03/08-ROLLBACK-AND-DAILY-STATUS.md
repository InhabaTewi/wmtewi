# Rollback and daily service

R13-07 was checked empty for active inference, queued jobs and personal recovery before scoped drain.
No lock file was deleted; the existing OS lock was actually acquired and released before transferring the
single GPU pool. The first harness import and later browser selector failures both caused rollback rather
than leaving the daily GPU down. The subsequent candidate start reused its own saved token.

- Daily Worker restart, original token, Core/Web and unchanged desktop target checked after scoped restoration.
- End-to-end synthetic R13-07 Qwen: `PASS`; GTE and Web: `PASS`.
- Entry remains `http://127.0.0.1:25327/tewi/`. R13-08 forward/CPU Embedding can coexist without the GPU Worker.
- Isolated Core/Web promotion: `PASS`. No migration or production update was made.
  Keep the previous R13-08 Core and matching Web artifact for scoped rollback, then restore the corresponding
  Windows candidate revision pins. The synthetic fixture update also preserved its original artifact.
