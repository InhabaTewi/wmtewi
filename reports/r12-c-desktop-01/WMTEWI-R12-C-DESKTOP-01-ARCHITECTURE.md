# WMTEWI R12-C Desktop 01 Architecture

## Component flow

```text
Chromium control page
    -> same-origin Vite /desktop-agent proxy
    -> loopback FastAPI desktop-agent API
    -> DesktopAgentService state machine
       -> WindowsDesktop (UIA, screenshot, bounded input)
       -> Planner (Unavailable, deterministic test fixture, or local Qwen)
       -> policy gate and local JSONL audit trace
```

`apps/windows_desktop_agent/models.py` defines the mode, observation, action and trace contracts. `policy.py` makes authorization decisions independently of model output. `windows.py` resolves UIA elements and validates window identity, target uniqueness, bounds and DPI. `service.py` owns the bounded task lifecycle and invokes the planner, policy, executor and state verifier. `api.py` exposes only loopback-origin-checked operations. `DesktopAgentView.tsx` and its stylesheet provide the local operator UI.

## Modes

- `autonomous`: user-started, bounded ordinary-control execution; high-impact actions remain denied or require individual confirmation.
- `collaborative`: each planned action waits for explicit user approval; pause, stop and takeover are available.
- `observe`: creates guidance from the current UIA observation and returns `guidance_ready`; it does not start the input runner.

All modes share the same task and observation structures. A real Qwen planning call was not verified. The browser E2E used a deterministic, fixed synthetic-form planner and must not be interpreted as general-purpose task planning.

## Perception and model boundary

The tested planner input is a bounded JSON representation of window metadata and UI Automation elements. Screenshot preview is local and is not placed in the planner request. No visual model or screenshot-based understanding is claimed, and no external Provider received desktop content.

The configured local Qwen path checks its API-key file permissions and uses loopback HTTP with environment proxies disabled. The current local credential file failed the required ACL check, so the real planner remained unavailable. The project did not alter the key, permissions, model service, or Worker.

## Persistence

The API keeps active task state in process memory. Browser `sessionStorage` stores the task identifier, allowing page refresh restoration while that same API process remains alive. `AuditTraceStore` appends JSONL files under the current user's local application data; traces store task/action metadata, hashes and outcomes rather than typed values. Screenshot bytes are served for the local preview and are not written to disk by the agent.

## Limits

This phase proves a constrained local-control path, not arbitrary desktop operation. UIA may not describe custom-drawn applications or games. Coordinate actions require fresh geometry/DPI and an accessible target. Real model planning, visual interpretation, autonomous-mode E2E, recovery after deliberate DPI changes, and production deployment remain unverified.
