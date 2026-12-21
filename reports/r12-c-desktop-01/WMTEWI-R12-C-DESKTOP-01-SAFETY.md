# WMTEWI R12-C Desktop 01 Safety Review

## Enforced controls

- Desktop API is loopback-only, restricts Host/Origin, and requires a user-initiated action header for non-read requests.
- The executor accepts typed `PlannedAction` objects, not arbitrary shell commands or scripts.
- Actions are scoped to a selected, revalidated window. UIA targeting is preferred; coordinates require fresh window bounds and DPI and must resolve to an accessible target.
- `OBSERVE` does not start the input runner. The policy layer independently denies prohibited operations.
- Control authorization is session-scoped. Collaborative actions require explicit approval; submit-like and sensitive actions require a separate confirmation.
- Step count, task duration, retries/replanning and wait durations are bounded. Pause, stop, takeover and emergency stop are available.
- Audit JSONL stores hashes and action metadata rather than typed field values. Screenshots are held for the local response/preview and are not persisted by the agent.
- The local Qwen planner is restricted to loopback HTTP, disables environment proxy inheritance and validates the API-key file ACL before reading it.

## Tested

Real Chromium and a local WinForms test target verified the approval gate, pause/resume, takeover plus reauthorization, observe-only state, emergency stop, typed input and post-action verification. The emergency-stop E2E ended with `stopped`/`emergency_stop` and no input actions. The test trace scan found no synthetic field values in the recent JSONL traces. A high-confidence secret scan over 22 changed source files found zero matches.

## Explicitly not done

No QQ message, payment, account security action, filesystem mutation task, elevated operation, training, production deployment, or Windows restart was attempted. No Worker token or production credential was used. The existing local Qwen credential file failed the private ACL check; its contents were not read, its ACL was not changed, and no request was made using it.

## Residual risk

The local API is a powerful interactive-control surface when configured with a valid user-authorized planner. Keep it bound to loopback, retain the origin/action checks, protect local logs and screenshots, and do not enable unattended control. Model output quality and prompt-injection resistance were not established by the deterministic fixture.
