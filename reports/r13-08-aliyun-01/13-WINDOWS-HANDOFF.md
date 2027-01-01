# Windows R13-08 handoff

This handoff is for a future, explicitly approved Windows integration. Do not
change the active R13-07 Worker, tunnel, GTE service, credentials or GPU
assignment.

## Candidate identity

- Core source/OCI revision: `6f1d18aafe5f68e23fe37ed88f926f8b499df58a`.
- Web build-info SHA: `b6952a1f973431dfaecb17a9cba46439875389a`; base `/tewi/`.
- Candidate remote loopback ports: Core `25236`, Web `25237`.
- Suggested Windows-only forward ports: Core `25336`, Web `25337`.
- Suggested Worker ID: `r13-08-web-01`.
- Database: separate R13-08 PostgreSQL at revision `20270103_0043`.

## Safe connection template

Use the approved SSH host alias and verified host key from the existing
operations channel; they are intentionally not embedded here.

```powershell
ssh -N `
  -L 127.0.0.1:25336:127.0.0.1:25236 `
  -L 127.0.0.1:25337:127.0.0.1:25237 `
  <approved-r13-08-host-alias>
```

Verify the pinned SHA/build-info before registering a separate Worker. Use a
new R13-08 GTE socket and protected bootstrap, and stop if doing so would
compete with R13-07 for the single RTX 5090. Obtain credentials only from the
protected R13-08 secret store; never put them in this report, Git, Excel or
shell history.

This candidate is not yet ready for GPU handoff: Worker/GTE and hybrid
acceptance gates remain open.
