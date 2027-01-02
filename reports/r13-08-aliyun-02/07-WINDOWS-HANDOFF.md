# R13-08 Windows handoff status

Protected candidate handoff files have been created separately from the
public code delivery. The identity directory contains:

- `candidate.json` with matching full Core/Web SHAs and required ports/path
- `r13-08-embedding.json` with the R13-08 socket/model settings
- `worker-bootstrap.key`
- `embedding.key`
- A private handoff note with retrieval, registration and rollback guidance

Directories are root-owned mode `0700`; files are root-owned mode `0600`.
Credential copies match the existing protected R13-08 source files. No
credential value is included in Git, these reports, or the workbook.

The handoff is not yet ready for direct Worker/GTE start: `AliyunServer2`
could not be resolved from the deployment host, remote UID/GID and host key
remain unverified, and the GTE socket is not connected. The private note
explicitly blocks tunnel startup until ownership is confirmed. Admin and
ordinary synthetic account acquisition remains through the protected local
credential store; passwords are not repeated here.

Only the isolated `CONTRACT` provider is enabled. No paid provider endpoint,
real provider credential, production route, or R13-07 Worker/GPU resource is
authorized by this handoff.
