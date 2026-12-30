# WMTEWI R12-AB-02 Rollback

## GitHub source

The source commit is `817f2082d522e3d266a07401dcde0915931aa990`. If a later review finds a defect, revert it with a new commit on the feature branch:

```powershell
git revert 817f2082d522e3d266a07401dcde0915931aa990
git push origin HEAD:refs/heads/feature/wmtewi-r12ab-chat-preference
```

Do not reset, force-push, or rewrite the shared branch. Reverting the commit restores the previous provider behavior and Trace shape while preserving history.

## Runtime and data

- Nothing from this branch was deployed to C20 or production; no runtime rollback is required.
- Browser testing used a local SQLite candidate database and synthetic data only. It is separate from application or business databases.
- The API and Vite processes used for the test were stopped after acceptance.
- QQ outbound was disabled; no real QQ message was sent.
- No training job or Persona activation occurred.

## Preference state

Preference-version rollback is implemented and covered by workflow tests. Use the existing scoped rollback endpoint with a reviewed target version if future isolated testing changes a profile; do not delete user memory or history to undo a preference experiment.
