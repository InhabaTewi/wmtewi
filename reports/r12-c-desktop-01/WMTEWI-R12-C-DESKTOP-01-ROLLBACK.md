# WMTEWI R12-C Desktop 01 Rollback

## Scope

This change was source-only. It added no database migration and was not deployed to C20 or production. The local browser/API and isolated form are development/test processes only.

## Source rollback

Do not reset or rewrite the shared branch. If the feature should be withdrawn after it has been pushed, revert the implementation commit on the feature branch:

```powershell
git revert 9aa9ff6
git push origin feature/wmtewi-r12c-desktop-agent
```

Keep the verification reports and traces as audit evidence unless a separate retention policy authorizes their removal. Do not remove the original Windows worktree or alter other branches.

## Local test shutdown

Stop only the exact PowerShell sessions started for this test (Vite, loopback test API and isolated WinForms form). Do not stop unrelated applications or services. The test API keeps task state in memory; its exit ends that state. Its JSONL metadata/hash traces are stored under `%LOCALAPPDATA%\WMTEWI\DesktopAgent\traces`.

## Credential and service recovery

No API key, Worker token, Qwen service configuration, C20 service, SSH configuration, production Persona, or database was changed. Do not relax the local API-key ACL to enable the blocked model test; obtain an owner-authorized, correctly protected credential through the established local process.
