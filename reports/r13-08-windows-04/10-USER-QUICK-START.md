# Hidden secret entry and test cleanup

Revoke the chat-exposed keys first. Do not paste the new keys into chat or the
Web admin UI. In a Windows terminal run the following only to open an
interactive, approved Aliyun session:

```powershell
ssh -o StrictHostKeyChecking=yes -o UpdateHostKeys=no AliyunServer2
```

From the verified R13-08 candidate deployment checkout on the remote host,
run the helper once for each vendor and paste the new key only at the hidden
prompt:

```bash
bash scripts/r13_08_provider_secret.sh FOURSAPI_TEST
bash scripts/r13_08_provider_secret.sh DEEPSEEK_TEST
```

Use the official candidate deploy tool (verified backup, isolated Core/Web,
and matching Windows pins). Attach each existing secret with
`--provider-secret-ref FOURSAPI_TEST` or `--provider-secret-ref DEEPSEEK_TEST`.
These options take references only. Never put their values in `core.env`.
Keep both models disabled until the account rate, balance, authorized test
users and outbound origin are confirmed. Enable only for those test users
and leave `default_for` empty. A directory probe does not verify generation.

After testing, disable both targets, drain reserved calls, and redeploy
without the test references. Verify the replacement Core does not have those
environment variable names, then remove the two scoped Podman secrets and
retire any stopped candidate container still configured to carry them. Keep a
separate pre-test rollback. Revoke the keys in their vendor consoles.
