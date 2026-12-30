# WMTEWI R12-C Desktop 01 GitHub Sync

## Branch and lineage

- Repository: `https://github.com/InhabaTewi/wmtewi`
- Source branch: `feature/wmtewi-r12c-desktop-agent`
- Verified base branch: `feature/wmtewi-r12ab-chat-preference`
- Base head before implementation: `c90384bad1bcf7c9d01e22fa1aa41455d8b29c29`
- Implementation commit: `9aa9ff674d85d562707de82218a41bb141b9bb08`
- The branch is a descendant of the verified AB-02 remote branch. It preserves AB-02 and adds Desktop Agent plus the four-candidate structured-generation change; it does not rewrite or force-push shared history.

## Synchronization

`GITHUB_PUSH_VERIFIED=BLOCKED`; no push was attempted and no remote state was changed.

- The GitHub branch listing read through GitHub showed the AB-02 base at `c90384bad1bcf7c9d01e22fa1aa41455d8b29c29` and no `feature/wmtewi-r12c-desktop-agent` branch.
- DNS resolved `github.com`, but TCP 443 was unavailable; `git ls-remote` failed with a connection timeout.
- `ssh.github.com:443` was reachable. Its host key matched GitHub's published Ed25519 fingerprint (`SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`) from [GitHub's SSH key fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints), but the currently loaded SSH identity was rejected. Git Credential Manager is configured; GitHub CLI is not installed. No login or credential fallback was attempted.
- The SSH-over-443 remote form is documented by GitHub as `ssh://git@ssh.github.com:443/OWNER/REPOSITORY.git`; the existing `origin` URL was not changed.
- The independent local worktree retains implementation commit `9aa9ff674d85d562707de82218a41bb141b9bb08` and the report commit. No force push, branch overwrite, main update, or PR creation occurred.

`PR_CREATED=BLOCKED`; available GitHub tools were read-only and the source branch is not published. No merge to `main` is authorized by this report.

## Pull request

After an authorized normal push is possible, create a Draft PR from `feature/wmtewi-r12c-desktop-agent` into `feature/wmtewi-r12ab-chat-preference`; the feature branch was intentionally based on AB-02 to avoid replaying its changes. Compare URL:

`https://github.com/InhabaTewi/wmtewi/compare/feature/wmtewi-r12ab-chat-preference...feature/wmtewi-r12c-desktop-agent?expand=1`

Suggested title: `WMTEWI R12-C: Controlled Windows Desktop Agent and Candidate Stability`

Suggested body:

> Adds a local Windows Desktop Agent control loop with UI Automation observation, selected-window verification, structured actions, independent authorization policy, collaborative per-action approval, pause/stop/takeover, emergency stop, bounded execution, result verification and local hash-only audit traces. The Web control surface is validated against a dedicated synthetic WinForms target on desktop and a 390px viewport.
>
> Changes candidate generation to one structured four-strategy response and preserves the shared model trace. The prior AB-02 Qwen matrix was 4/7 complete; this PR does not claim that the real-model 7/7 target passed. Real Qwen planning and candidate regression remain blocked because the local credential file fails the private ACL requirement. Browser E2E uses a deterministic fixture planner, not a model.
>
> Verification: Python 209 passed; Web typecheck passed, 35 tests passed, production build passed. No C20/production deployment, QQ send, Worker registration, training, or main merge was performed. Remaining limitations include model planning, deliberate DPI/window-movement recovery and general-purpose application coverage.
