# T09-12E-2B Administrator Bootstrap Runbook

## Preconditions

- Obtain an approved username or email and explicit operator authorization.
- Confirm the target database and migration revision through the approved deployment procedure.
- Do not use `ENABLE_DEV_AUTH`, service tokens, QQ tokens, or direct production database manipulation as an administrator bootstrap substitute.

## Command

Run the command in an operator-controlled terminal:

```powershell
python -m apps.control_api.cli auth bootstrap-admin --identifier approved-admin@example.invalid --display-name "Approved Admin"
```

The command prompts twice for a password. It has no plaintext password argument. A controlled automation path may use `--password-file <path>`; restrict access to that file and remove it immediately after the command completes.

Use `--dry-run` to validate the target and use `--allow-existing-update` only when deliberately replacing a credential for an existing account. The command refuses to bootstrap when an administrator already exists unless that explicit update flag is supplied.

## Output and Follow-up

The command prints only a masked identifier and never prints a password or hash. Record the approved change through the deployment process, validate login in a real browser without preserving credentials or browser storage, and remove any password file. This document does not authorize a cloud operation.