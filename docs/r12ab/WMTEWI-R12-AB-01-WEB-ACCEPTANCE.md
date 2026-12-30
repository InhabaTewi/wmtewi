# WMTEWI R12-AB-01 Web Acceptance

## Accepted in isolation

- Admin navigation opens the R12 review console.
- A real Chromium browser loaded four candidates from the isolated FastAPI API.
- Frozen context was visible; selected candidate and edited text survived refresh.
- Final send required an explicit browser confirmation.
- Browser decision created a pending Outbox entry; a synthetic consumer produced
  a stable fake message ID and readback retained it.
- The proactive review form created a pending review event without an Outbox.
- The 390 px viewport had no horizontal document overflow.
- Review-console mock browser tests: 6 passed, including draft refresh behavior.

## Build and static checks

- Web unit tests: 35 passed.
- TypeScript check and Vite production build: passed.
- Frontend lint: exit code 0; it still reports React-rule warnings, including an
  effect/state warning for asynchronous review-list loading and warnings in
  restored UI modules. This is not a clean lint run.
- Dependency audit: initially found a critical Vite advisory for locked versions
  through 8.3.6. Updated the lockfile within the declared semver range; final
  `npm audit` reported zero vulnerabilities.

## Not accepted

The browser test is local and synthetic. It does not certify all restored
management/chat/history pages, real Qwen/GTE connections, authenticated
production service behavior, active C20, Android, or QQ transport. Account-based
Playwright tests are gated by environment variables and were not run against
any real account.
