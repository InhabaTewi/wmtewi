import asyncio
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
from time import monotonic
from typing import Callable, Protocol, TypeVar
from uuid import uuid4

from apps.windows_desktop_agent.models import (
    ActionTrace,
    ActionType,
    DesktopMode,
    PermissionLevel,
    PlannedAction,
    ScreenObservation,
    TaskApprovalRequest,
    TaskCorrectionRequest,
    TaskCreateRequest,
    TaskSnapshot,
    WindowInfo,
)
from apps.windows_desktop_agent.planner import (
    PlannerActionSummary,
    PlannerContext,
    PlannerResult,
    PlannerUnavailable,
)
from apps.windows_desktop_agent.policy import (
    ActionPolicyError,
    classify_action,
    require_action_authorized,
)
from apps.windows_desktop_agent.windows import DesktopAdapterError, WindowIdentity, WindowsDesktop

_Result = TypeVar("_Result")


class DesktopAgentError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class TaskPlanner(Protocol):
    model_id: str
    planner_type: str

    async def plan(
        self,
        goal: str,
        observation: ScreenObservation,
        *,
        feedback: str | None = None,
        context: PlannerContext | None = None,
    ) -> PlannerResult: ...

    async def aclose(self) -> None: ...


class AuditTraceStore:
    def __init__(self, directory: Path | None = None) -> None:
        default_root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        self.directory = directory or default_root / "WMTEWI" / "DesktopAgent" / "traces"

    def append(self, task_id: str, event: dict[str, object]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{task_id}.jsonl"
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n")


@dataclass
class _TaskRecord:
    task_id: str
    mode: DesktopMode
    goal: str
    goal_sha256: str
    identity: WindowIdentity
    observation: ScreenObservation
    plan: list[PlannedAction]
    plan_summary: str
    model_id: str
    model_trace_id: str
    max_steps: int
    deadline: float
    control_authorized: bool
    status: str = "planned"
    current_step: int = 0
    steps_used: int = 0
    pending_action_id: str | None = None
    pending_action: PlannedAction | None = None
    approval_event: asyncio.Event = field(default_factory=asyncio.Event)
    resume_event: asyncio.Event = field(default_factory=asyncio.Event)
    approval_decision: bool | None = None
    paused: bool = False
    takeover_requested: bool = False
    stop_requested: bool = False
    emergency_stop: bool = False
    replan_available: bool = True
    dispatched_action_ids: set[str] = field(default_factory=set)
    logs: list[ActionTrace] = field(default_factory=list)
    runner: asyncio.Task[None] | None = None
    last_error: str | None = None
    recovery_history: list[str] = field(default_factory=list)
    user_correction: str | None = None
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class DesktopAgentService:
    def __init__(
        self,
        desktop: WindowsDesktop,
        planner: TaskPlanner,
        *,
        trace_store: AuditTraceStore | None = None,
        clock=monotonic,
    ) -> None:
        self.desktop = desktop
        self.planner = planner
        self.trace_store = trace_store or AuditTraceStore()
        self.clock = clock
        self.tasks: dict[str, _TaskRecord] = {}
        self._desktop_lock = asyncio.Lock()
        self._initialize_com = isinstance(desktop, WindowsDesktop)

    async def create_task(self, request: TaskCreateRequest) -> TaskSnapshot:
        if request.mode == DesktopMode.AUTONOMOUS:
            raise DesktopAgentError("autonomous_mode_unavailable")
        if request.mode == DesktopMode.OBSERVE and request.authorize_control:
            raise DesktopAgentError("observe_mode_cannot_authorize_control")
        if request.mode != DesktopMode.OBSERVE and not request.authorize_control:
            raise DesktopAgentError("explicit_control_authorization_required")
        observation = await self._desktop_call(self.desktop.observe, request.window_handle)
        identity = await self._desktop_call(self.desktop.identity, request.window_handle)
        task_id = str(uuid4())
        deadline = self.clock() + request.timeout_seconds
        plan_result = await self._plan_with_guarded_retry(
            request.goal,
            observation,
            context=PlannerContext(
                task_id=task_id,
                mode=request.mode.value,
                authorized_window_handle=identity.handle,
                authorized_process_id=identity.process_id,
                authorized_title_sha256=identity.title_sha256,
                remaining_steps=request.max_steps,
            ),
        )
        if self.clock() >= deadline:
            raise DesktopAgentError("task_timeout")
        if len(plan_result.plan.steps) > request.max_steps:
            raise DesktopAgentError("plan_exceeds_step_budget")
        if request.mode != DesktopMode.OBSERVE:
            await self._desktop_call(self.desktop.focus, identity)
            observation = await self._desktop_call(self.desktop.observe, request.window_handle)
        record = _TaskRecord(
            task_id=task_id,
            mode=request.mode,
            goal=request.goal,
            goal_sha256=hashlib.sha256(request.goal.encode("utf-8")).hexdigest(),
            identity=identity,
            observation=observation,
            plan=plan_result.plan.steps,
            plan_summary=plan_result.plan.summary,
            model_id=plan_result.trace.model_id,
            model_trace_id=plan_result.trace.trace_id,
            max_steps=request.max_steps,
            deadline=deadline,
            control_authorized=request.authorize_control,
        )
        self.tasks[task_id] = record
        if plan_result.status == "complete":
            record.status = "completed"
        elif plan_result.status == "blocked":
            record.status = "failed"
            record.last_error = "model_blocked"
        else:
            record.status = "guidance_ready" if request.mode == DesktopMode.OBSERVE else "running"
        try:
            self.trace_store.append(
                task_id,
                {
                    "event": "plan_created",
                    "task_id": task_id,
                    "goal_sha256": record.goal_sha256,
                    "model_id": plan_result.trace.model_id,
                    "model_trace_id": plan_result.trace.trace_id,
                    "duration_ms": plan_result.trace.duration_ms,
                    "request_sha256": plan_result.trace.request_sha256,
                    "response_sha256": plan_result.trace.response_sha256,
                    "step_count": len(record.plan),
                    "mode": record.mode.value,
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )
        except OSError as exc:
            record.status = "failed"
            record.last_error = "audit_store_unavailable"
            raise DesktopAgentError("audit_store_unavailable") from exc
        if record.mode != DesktopMode.OBSERVE and plan_result.status == "continue":
            record.resume_event.set()
            record.runner = asyncio.create_task(self._run(record))
        return self._snapshot(record)

    def get_task(self, task_id: str) -> TaskSnapshot:
        record = self._get_record(task_id)
        return self._snapshot(record)

    async def get_observation(self, task_id: str) -> ScreenObservation:
        record = self._get_record(task_id)
        if record.stop_requested or record.emergency_stop:
            raise DesktopAgentError("task_stopped")
        observation = await self._desktop_call(self.desktop.observe, record.identity.handle)
        record.observation = observation
        record.updated_at = datetime.now(UTC)
        return observation

    async def list_windows(self) -> list[WindowInfo]:
        return await self._desktop_call(self.desktop.list_windows)

    async def screenshot(self, task_id: str) -> bytes:
        record = self._get_record(task_id)
        return await self._desktop_call(
            self.desktop.screenshot_png,
            record.identity.handle,
        )

    def approve(self, task_id: str, request: TaskApprovalRequest) -> TaskSnapshot:
        record = self._get_record(task_id)
        if record.paused:
            raise DesktopAgentError("task_paused")
        if record.status != "awaiting_approval":
            raise DesktopAgentError("task_not_awaiting_approval")
        if record.pending_action_id != request.action_id:
            raise DesktopAgentError("pending_action_mismatch")
        record.approval_decision = request.approve
        record.approval_event.set()
        record.updated_at = datetime.now(UTC)
        return self._snapshot(record)

    def pause(self, task_id: str) -> TaskSnapshot:
        record = self._get_record(task_id)
        if record.status in {"completed", "failed", "stopped", "uncertain", "taken_over"}:
            raise DesktopAgentError("task_not_running")
        record.paused = True
        record.resume_event.clear()
        record.approval_event.set()
        record.status = "paused"
        record.updated_at = datetime.now(UTC)
        return self._snapshot(record)

    async def resume(self, task_id: str, *, reauthorize_control: bool) -> TaskSnapshot:
        record = self._get_record(task_id)
        if record.stop_requested or record.emergency_stop:
            raise DesktopAgentError("task_stopped")
        if self.clock() >= record.deadline:
            self._finish(record, "failed", "task_timeout")
            return self._snapshot(record)
        if record.takeover_requested:
            if not reauthorize_control:
                raise DesktopAgentError("takeover_requires_reauthorization")
            record.control_authorized = True
            if record.runner is not None and not record.runner.done():
                await record.runner
            observation = await self._desktop_call(self.desktop.observe, record.identity.handle)
            if record.steps_used >= record.max_steps:
                raise DesktopAgentError("step_budget_exhausted")
            plan_result = await self._plan_with_guarded_retry(
                record.goal,
                observation,
                context=self._planner_context(record),
                record=record,
            )
            if self.clock() >= record.deadline:
                self._finish(record, "failed", "task_timeout")
                return self._snapshot(record)
            if len(plan_result.plan.steps) > record.max_steps - record.steps_used:
                raise DesktopAgentError("plan_exceeds_step_budget")
            if plan_result.status == "complete":
                record.status = "completed"
                record.plan = []
                record.current_step = 0
                record.updated_at = datetime.now(UTC)
                return self._snapshot(record)
            if plan_result.status == "blocked":
                record.status = "failed"
                record.last_error = "model_blocked"
                record.plan = []
                record.current_step = 0
                record.updated_at = datetime.now(UTC)
                return self._snapshot(record)
            record.observation = observation
            record.plan = plan_result.plan.steps
            record.plan_summary = plan_result.plan.summary
            record.model_id = plan_result.trace.model_id
            record.model_trace_id = plan_result.trace.trace_id
            record.current_step = 0
            record.current_step = 0
            record.pending_action_id = None
            record.pending_action = None
            record.approval_decision = None
            record.takeover_requested = False
            record.paused = False
            record.replan_available = False
            record.status = "running"
            await self._desktop_call(self.desktop.focus, record.identity)
            record.runner = asyncio.create_task(self._run(record))
        else:
            if record.mode != DesktopMode.OBSERVE and not record.control_authorized:
                if not reauthorize_control:
                    raise DesktopAgentError("explicit_control_authorization_required")
                record.control_authorized = True
            record.paused = False
            record.status = "awaiting_approval" if record.pending_action_id else "running"
            record.resume_event.set()
            record.approval_event.set()
            if (
                record.mode != DesktopMode.OBSERVE
                and record.status == "running"
                and (record.runner is None or record.runner.done())
            ):
                record.runner = asyncio.create_task(self._run(record))
        record.updated_at = datetime.now(UTC)
        return self._snapshot(record)

    async def correct_goal(
        self,
        task_id: str,
        request: TaskCorrectionRequest,
    ) -> TaskSnapshot:
        record = self._get_record(task_id)
        if record.status in {"completed", "failed", "stopped", "uncertain"}:
            raise DesktopAgentError("task_not_running")
        if self.clock() >= record.deadline:
            self._finish(record, "failed", "task_timeout")
            return self._snapshot(record)
        if record.mode != DesktopMode.OBSERVE and not request.reauthorize_control:
            raise DesktopAgentError("explicit_control_authorization_required")

        old_goal_sha256 = record.goal_sha256
        record.paused = True
        record.takeover_requested = True
        record.status = "taken_over"
        record.approval_event.set()
        record.resume_event.set()
        if record.runner is not None and not record.runner.done():
            await record.runner
        record.runner = None

        record.takeover_requested = False
        record.paused = True
        record.goal = request.goal
        record.goal_sha256 = hashlib.sha256(request.goal.encode("utf-8")).hexdigest()
        record.user_correction = request.goal
        record.control_authorized = (
            request.reauthorize_control if record.mode != DesktopMode.OBSERVE else False
        )
        record.pending_action_id = None
        record.pending_action = None
        record.approval_decision = None
        record.replan_available = True
        observation = await self._desktop_call(self.desktop.observe, record.identity.handle)
        self._require_same_window(record, observation)
        record.observation = observation
        if record.steps_used >= record.max_steps:
            self._finish(record, "failed", "step_budget_exhausted")
            return self._snapshot(record)

        plan_result = await self._plan_with_guarded_retry(
            record.goal,
            observation,
            context=self._planner_context(record),
            record=record,
        )
        if self.clock() >= record.deadline:
            self._finish(record, "failed", "task_timeout")
            return self._snapshot(record)
        if len(plan_result.plan.steps) > record.max_steps - record.steps_used:
            raise DesktopAgentError("replan_exceeds_step_budget")
        record.plan = plan_result.plan.steps
        record.plan_summary = plan_result.plan.summary
        record.model_id = plan_result.trace.model_id
        record.model_trace_id = plan_result.trace.trace_id
        record.current_step = 0
        if plan_result.status == "complete":
            record.paused = False
            record.status = "completed"
        elif plan_result.status == "blocked":
            record.paused = False
            record.status = "failed"
            record.last_error = "model_blocked"
        else:
            record.status = (
                "guidance_ready" if record.mode == DesktopMode.OBSERVE else "paused"
            )
        record.updated_at = datetime.now(UTC)
        try:
            self.trace_store.append(
                task_id,
                {
                    "event": "plan_cancelled_by_user_correction",
                    "task_id": task_id,
                    "old_goal_sha256": old_goal_sha256,
                    "new_goal_sha256": record.goal_sha256,
                    "completed_steps": record.steps_used,
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )
        except OSError as exc:
            record.status = "uncertain"
            record.last_error = "audit_store_unavailable"
            record.stop_requested = True
            raise DesktopAgentError("audit_store_unavailable") from exc
        self._append_plan_trace(record, plan_result, event="user_corrected_plan")
        return self._snapshot(record)

    def take_over(self, task_id: str) -> TaskSnapshot:
        record = self._get_record(task_id)
        if record.mode == DesktopMode.OBSERVE:
            return self._snapshot(record)
        record.takeover_requested = True
        record.paused = True
        record.control_authorized = False
        record.status = "taken_over"
        record.approval_event.set()
        record.resume_event.set()
        record.updated_at = datetime.now(UTC)
        return self._snapshot(record)

    def stop(self, task_id: str, *, emergency: bool = False) -> TaskSnapshot:
        record = self._get_record(task_id)
        record.stop_requested = True
        record.emergency_stop = emergency
        record.status = "stopped"
        record.last_error = "emergency_stop" if emergency else None
        record.approval_event.set()
        record.resume_event.set()
        record.updated_at = datetime.now(UTC)
        return self._snapshot(record)

    async def shutdown(self) -> None:
        for record in self.tasks.values():
            record.stop_requested = True
            record.approval_event.set()
            record.resume_event.set()
        runners = [record.runner for record in self.tasks.values() if record.runner is not None]
        if runners:
            await asyncio.gather(*runners, return_exceptions=True)
        await self.planner.aclose()

    async def _run(self, record: _TaskRecord, *, feedback: str | None = None) -> None:
        actions = list(record.plan)
        index = 0
        while index < len(actions):
            if self._should_stop(record):
                return
            if not await self._wait_until_ready(record):
                return
            if self.clock() >= record.deadline:
                self._finish(record, "failed", "task_timeout")
                return
            if record.steps_used >= record.max_steps:
                self._finish(record, "failed", "step_budget_exhausted")
                return
            action = actions[index]
            action_id = str(uuid4())
            if action_id in record.dispatched_action_ids:
                self._finish(record, "uncertain", "duplicate_action_id")
                return

            try:
                before = await self._desktop_call(self.desktop.observe, record.identity.handle)
                self._require_same_window(record, before)
                element_name = await self._desktop_call(
                    self.desktop.element_name,
                    record.identity.handle,
                    action,
                )
                authorization = classify_action(
                    record.mode,
                    action,
                    window_title=before.window.title,
                    element_name=element_name,
                )
                if record.mode == DesktopMode.COLLABORATIVE or authorization.user_confirmation_required:
                    if not await self._wait_for_user_approval(record, action_id, action):
                        return

                if not await self._wait_until_ready(record):
                    return
                if self.clock() >= record.deadline:
                    self._finish(record, "failed", "task_timeout")
                    return
                execution_state = await self._desktop_call(
                    self.desktop.observe,
                    record.identity.handle,
                )
                self._require_same_window(record, execution_state)
                record.observation = execution_state
                execution_element_name = await self._desktop_call(
                    self.desktop.element_name,
                    record.identity.handle,
                    action,
                )
                if (
                    execution_state.state_fingerprint != before.state_fingerprint
                    or execution_element_name != element_name
                ):
                    approval_invalidated = record.approval_decision is True
                    state_change_reason = (
                        "observation_fingerprint"
                        if execution_state.state_fingerprint != before.state_fingerprint
                        else "target_element_name"
                    )
                    record.approval_decision = None
                    record.recovery_history.append("state_changed_before_execution")
                    try:
                        self.trace_store.append(
                            record.task_id,
                            {
                                "event": "action_invalidated_by_state_change",
                                "task_id": record.task_id,
                                "action_id": action_id,
                                "action": action.action.value,
                                "pre_state_fingerprint": before.state_fingerprint,
                                "fresh_state_fingerprint": execution_state.state_fingerprint,
                                "state_change_reason": state_change_reason,
                                "user_approval_invalidated": approval_invalidated,
                                "model_trace_id": record.model_trace_id,
                                "completed_steps": record.steps_used,
                                "created_at": datetime.now(UTC).isoformat(),
                            },
                        )
                    except OSError:
                        self._finish(record, "uncertain", "audit_store_unavailable")
                        return
                    if not record.replan_available:
                        self._finish(record, "failed", "state_changed_before_execution")
                        return
                    record.replan_available = False
                    try:
                        plan_result = await self._plan_with_guarded_retry(
                            record.goal,
                            execution_state,
                            feedback="state_changed_before_execution",
                            context=self._planner_context(record),
                            record=record,
                        )
                    except PlannerUnavailable as exc:
                        if self._should_stop(record):
                            return
                        try:
                            self.trace_store.append(
                                record.task_id,
                                {
                                    "event": "state_change_replan_failed",
                                    "task_id": record.task_id,
                                    "model_id": record.model_id,
                                    "error_code": exc.code,
                                    "diagnostics": exc.diagnostics,
                                    "completed_steps": record.steps_used,
                                    "created_at": datetime.now(UTC).isoformat(),
                                },
                            )
                        except OSError:
                            self._finish(record, "uncertain", "audit_store_unavailable")
                            return
                        self._finish(record, "failed", exc.code)
                        return
                    if not await self._wait_until_ready(record):
                        return
                    if self.clock() >= record.deadline:
                        self._finish(record, "failed", "task_timeout")
                        return
                    if plan_result.status == "complete":
                        record.model_id = plan_result.trace.model_id
                        record.model_trace_id = plan_result.trace.trace_id
                        record.plan = []
                        record.current_step = 0
                        self._append_plan_trace(record, plan_result, event="state_change_evaluation")
                        self._finish(record, "completed", None)
                        return
                    if plan_result.status == "blocked":
                        record.plan = []
                        record.current_step = 0
                        record.model_id = plan_result.trace.model_id
                        record.model_trace_id = plan_result.trace.trace_id
                        self._append_plan_trace(record, plan_result, event="state_change_blocked")
                        self._finish(record, "failed", "model_blocked")
                        return
                    if len(plan_result.plan.steps) > record.max_steps - record.steps_used:
                        self._finish(record, "failed", "replan_exceeds_step_budget")
                        return
                    record.observation = execution_state
                    record.plan = plan_result.plan.steps
                    record.plan_summary = plan_result.plan.summary
                    record.model_id = plan_result.trace.model_id
                    record.model_trace_id = plan_result.trace.trace_id
                    record.current_step = 0
                    record.pending_action_id = None
                    record.pending_action = None
                    self._append_plan_trace(record, plan_result, event="state_change_replan")
                    actions = list(record.plan)
                    index = 0
                    continue

                before = execution_state
                element_name = execution_element_name
                async with self._desktop_lock:
                    if self._should_stop(record):
                        return
                    if record.paused:
                        record.approval_decision = None
                        continue
                    if self.clock() >= record.deadline:
                        self._finish(record, "failed", "task_timeout")
                        return
                    authorization = classify_action(
                        record.mode,
                        action,
                        window_title=before.window.title,
                        element_name=element_name,
                    )
                    require_action_authorized(
                        authorization,
                        control_authorized=record.control_authorized,
                        user_confirmed=record.approval_decision is True,
                    )
                    record.approval_decision = None
                    record.dispatched_action_ids.add(action_id)
                    trace = self._action_trace(
                        record,
                        action_id,
                        action,
                        authorization.permission,
                        status="started",
                        before=before,
                        element_name=element_name,
                        user_confirmed=authorization.user_confirmation_required
                        or record.mode == DesktopMode.COLLABORATIVE,
                    )
                    record.logs.append(trace)
                    self._append_trace(record, trace)
                    await asyncio.to_thread(
                        self._call_desktop_sync,
                        self.desktop.perform,
                        self._initialize_com,
                        record.identity,
                        action,
                        observed_bounds=before.window.bounds,
                        observed_dpi=before.window.dpi,
                    )
                after = await self._desktop_call(self.desktop.observe, record.identity.handle)
                self._require_same_window(record, after)
                verified, verification, value_hash = await self._verify_action(
                    action,
                    before,
                    after,
                    record,
                )
                final_trace = trace.model_copy(
                    update={
                        "status": "succeeded" if verified else "uncertain",
                        "post_state_fingerprint": after.state_fingerprint,
                        "verification": verification,
                        "value_sha256": value_hash,
                        "created_at": datetime.now(UTC),
                    }
                )
                record.logs[-1] = final_trace
                self._append_trace(record, final_trace)
                record.observation = after
                record.current_step += 1
                record.steps_used += 1
                record.updated_at = datetime.now(UTC)
                if not verified:
                    self._finish(record, "uncertain", "action_result_not_verified")
                    return
                if record.takeover_requested:
                    record.status = "taken_over"
                    return
                try:
                    plan_result = await self._plan_with_guarded_retry(
                        record.goal,
                        after,
                        context=self._planner_context(record),
                        record=record,
                    )
                except PlannerUnavailable as exc:
                    if self._should_stop(record):
                        return
                    try:
                        self.trace_store.append(
                            record.task_id,
                            {
                                "event": "model_evaluation_failed",
                                "task_id": record.task_id,
                                "model_id": record.model_id,
                                "model_trace_id": record.model_trace_id,
                                "error_code": exc.code,
                                "diagnostics": exc.diagnostics,
                                "completed_steps": record.steps_used,
                                "created_at": datetime.now(UTC).isoformat(),
                            },
                        )
                    except OSError:
                        self._finish(record, "uncertain", "audit_store_unavailable")
                        return
                    self._finish(record, "failed", exc.code)
                    return
                if not await self._wait_until_ready(record):
                    return
                if self.clock() >= record.deadline:
                    self._finish(record, "failed", "task_timeout")
                    return
                if plan_result.status == "complete":
                    record.plan = []
                    record.current_step = 0
                    self._append_plan_trace(record, plan_result, event="model_evaluation")
                    self._finish(record, "completed", None)
                    return
                if plan_result.status == "blocked":
                    record.plan = []
                    record.current_step = 0
                    record.model_trace_id = plan_result.trace.trace_id
                    self._append_plan_trace(record, plan_result, event="model_blocked")
                    self._finish(record, "failed", "model_blocked")
                    return
                if len(plan_result.plan.steps) > record.max_steps - record.steps_used:
                    self._finish(record, "failed", "replan_exceeds_step_budget")
                    return
                record.plan = plan_result.plan.steps
                record.plan_summary = plan_result.plan.summary
                record.model_id = plan_result.trace.model_id
                record.model_trace_id = plan_result.trace.trace_id
                record.current_step = 0
                self._append_plan_trace(record, plan_result, event="model_replanned")
                actions = list(record.plan)
                index = 0
                continue
            except ActionPolicyError as exc:
                denied_trace = self._action_trace(
                    record,
                    action_id,
                    action,
                    exc.permission,
                    status="denied",
                    before=before,
                    element_name=element_name,
                    user_confirmed=record.approval_decision is True,
                )
                record.logs.append(denied_trace)
                self._append_trace(record, denied_trace)
                record.last_error = exc.code
                self._finish(record, "failed", exc.code)
                return
            except DesktopAdapterError as exc:
                self._mark_inflight_action(
                    record,
                    exc.code,
                    uncertain=exc.uncertain,
                )
                if exc.uncertain:
                    self._finish(record, "uncertain", exc.code)
                    return
                if record.takeover_requested:
                    record.status = "taken_over"
                    return
                if exc.code == "foreground_window_changed":
                    record.paused = True
                    record.resume_event.clear()
                    record.last_error = exc.code
                if (
                    record.replan_available
                    and action.failure_strategy == "reobserve_and_replan"
                    and exc.code
                    in {
                        "target_element_not_found",
                        "target_element_ambiguous",
                        "stale_coordinates",
                        "foreground_window_changed",
                        "target_window_focus_failed",
                    }
                ):
                    record.replan_available = False
                    try:
                        fresh = await self._desktop_call(self.desktop.observe, record.identity.handle)
                        record.recovery_history.append(exc.code)
                        plan_result = await self._plan_with_guarded_retry(
                            record.goal,
                            fresh,
                            feedback=exc.code,
                            context=self._planner_context(record),
                            record=record,
                        )
                    except (DesktopAdapterError, PlannerUnavailable):
                        if self._should_stop(record):
                            return
                        self._finish(record, "failed", "replan_failed")
                        return
                    if not await self._wait_until_ready(record):
                        return
                    if self.clock() >= record.deadline:
                        self._finish(record, "failed", "task_timeout")
                        return
                    if len(plan_result.plan.steps) > record.max_steps - record.steps_used:
                        self._finish(record, "failed", "replan_exceeds_step_budget")
                        return
                    if plan_result.status == "complete":
                        record.plan = []
                        record.current_step = 0
                        self._append_plan_trace(record, plan_result, event="model_evaluation")
                        self._finish(record, "completed", None)
                        return
                    if plan_result.status == "blocked":
                        record.plan = []
                        record.current_step = 0
                        record.model_trace_id = plan_result.trace.trace_id
                        self._append_plan_trace(record, plan_result, event="model_blocked")
                        self._finish(record, "failed", "model_blocked")
                        return
                    record.observation = fresh
                    record.plan = plan_result.plan.steps
                    record.plan_summary = plan_result.plan.summary
                    record.model_id = plan_result.trace.model_id
                    record.model_trace_id = plan_result.trace.trace_id
                    record.current_step = 0
                    self._append_plan_trace(record, plan_result, event="error_replan")
                    actions = list(record.plan)
                    index = 0
                    continue
                self._finish(record, "failed", exc.code)
                return
            except OSError as exc:
                error_code = "input_operation_uncertain"
                self._mark_inflight_action(record, error_code, uncertain=True)
                self._finish(record, "uncertain", "input_operation_uncertain")
                return
            except DesktopAgentError:
                return

            index += 1

        self._finish(record, "completed", None)

    async def _wait_until_ready(self, record: _TaskRecord) -> bool:
        while record.paused and not record.stop_requested and not record.takeover_requested:
            record.status = "paused"
            record.updated_at = datetime.now(UTC)
            try:
                await asyncio.wait_for(record.resume_event.wait(), timeout=self._remaining(record))
            except TimeoutError:
                self._finish(record, "failed", "task_timeout")
                return False
        if self._should_stop(record):
            return False
        return True

    async def _wait_for_user_approval(
        self,
        record: _TaskRecord,
        action_id: str,
        action: PlannedAction,
    ) -> bool:
        record.pending_action_id = action_id
        record.pending_action = action
        record.approval_decision = None
        record.approval_event.clear()
        while True:
            if self._should_stop(record):
                return False
            if record.takeover_requested:
                record.status = "taken_over"
                return False
            if record.paused:
                record.status = "paused"
                record.updated_at = datetime.now(UTC)
                try:
                    await asyncio.wait_for(record.resume_event.wait(), timeout=self._remaining(record))
                except TimeoutError:
                    self._finish(record, "failed", "task_timeout")
                    return False
                continue
            if record.approval_decision is not None:
                approved = record.approval_decision
                record.pending_action_id = None
                record.pending_action = None
                if not approved:
                    self._finish(record, "stopped", "action_rejected_by_user")
                    return False
                return True
            record.status = "awaiting_approval"
            record.updated_at = datetime.now(UTC)
            record.approval_event.clear()
            try:
                await asyncio.wait_for(record.approval_event.wait(), timeout=self._remaining(record))
            except TimeoutError:
                self._finish(record, "failed", "approval_timeout")
                return False

    async def _verify_action(
        self,
        action: PlannedAction,
        before: ScreenObservation,
        after: ScreenObservation,
        record: _TaskRecord,
    ) -> tuple[bool, str, str | None]:
        if action.action in {ActionType.TYPE_TEXT, ActionType.SELECT_OPTION}:
            actual_value = await self._desktop_call(
                self.desktop.read_element_value,
                record.identity.handle,
                action,
            )
            expected_value = action.text or ""
            value_hash = hashlib.sha256(actual_value.encode("utf-8")).hexdigest()
            return actual_value == expected_value, "verified" if actual_value == expected_value else "failed", value_hash
        if action.expected_element_id:
            before_element = any(
                element.automation_id == action.expected_element_id
                for element in before.elements
            )
            after_element = any(
                element.automation_id == action.expected_element_id
                for element in after.elements
            )
            changed = before.state_fingerprint != after.state_fingerprint
            verified = after_element and (not before_element or changed)
            return verified, "verified" if verified else "failed", None
        changed = before.state_fingerprint != after.state_fingerprint
        return changed, "verified" if changed else "not_proven", None

    async def _desktop_call(
        self,
        operation: Callable[..., _Result],
        *args: object,
        **kwargs: object,
    ) -> _Result:
        async with self._desktop_lock:
            return await asyncio.to_thread(
                self._call_desktop_sync,
                operation,
                self._initialize_com,
                *args,
                **kwargs,
            )

    @staticmethod
    def _call_desktop_sync(
        operation: Callable[..., _Result],
        initialize_com: bool,
        *args: object,
        **kwargs: object,
    ) -> _Result:
        if not initialize_com:
            return operation(*args, **kwargs)
        import pythoncom

        pythoncom.CoInitialize()
        try:
            return operation(*args, **kwargs)
        finally:
            pythoncom.CoUninitialize()

    def _action_trace(
        self,
        record: _TaskRecord,
        action_id: str,
        action: PlannedAction,
        permission: PermissionLevel,
        *,
        status: str,
        before: ScreenObservation,
        element_name: str,
        user_confirmed: bool,
    ) -> ActionTrace:
        target_hash = None
        if action.automation_id or element_name:
            target_hash = hashlib.sha256(
                (action.automation_id or element_name).encode("utf-8")
            ).hexdigest()
        value_hash = (
            hashlib.sha256((action.text or "").encode("utf-8")).hexdigest()
            if action.text is not None
            else None
        )
        return ActionTrace(
            task_id=record.task_id,
            action_id=action_id,
            action=action.action,
            permission=permission,
            status=status,
            target_window=record.identity.handle,
            target_element_hash=target_hash,
            target_automation_id=action.automation_id,
            value_sha256=value_hash,
            pre_state_fingerprint=before.state_fingerprint,
            user_confirmed=user_confirmed,
            model_trace_id=record.model_trace_id,
            created_at=datetime.now(UTC),
        )

    def _append_trace(self, record: _TaskRecord, trace: ActionTrace) -> None:
        try:
            self.trace_store.append(record.task_id, trace.model_dump(mode="json"))
        except OSError as exc:
            record.last_error = "audit_store_unavailable"
            record.status = "uncertain"
            record.stop_requested = True
            record.updated_at = datetime.now(UTC)
            raise DesktopAgentError("audit_store_unavailable") from exc

    def _append_plan_trace(
        self,
        record: _TaskRecord,
        result: PlannerResult,
        *,
        event: str,
    ) -> None:
        record.model_id = result.trace.model_id
        record.model_trace_id = result.trace.trace_id
        try:
            self.trace_store.append(
                record.task_id,
                {
                    "event": event,
                    "task_id": record.task_id,
                    "model_id": result.trace.model_id,
                    "model_trace_id": result.trace.trace_id,
                    "duration_ms": result.trace.duration_ms,
                    "request_sha256": result.trace.request_sha256,
                    "response_sha256": result.trace.response_sha256,
                    "raw_response_sha256": result.trace.raw_response_sha256,
                    "prompt_tokens": result.trace.prompt_tokens,
                    "completion_tokens": result.trace.completion_tokens,
                    "finish_reason": result.trace.finish_reason,
                    "truncated": result.trace.truncated,
                    "status": result.status,
                    "step_count": len(result.plan.steps),
                    "completed_steps": record.steps_used,
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )
        except OSError as exc:
            record.last_error = "audit_store_unavailable"
            record.status = "uncertain"
            record.stop_requested = True
            record.updated_at = datetime.now(UTC)
            raise DesktopAgentError("audit_store_unavailable") from exc

    @staticmethod
    def _planner_context(record: _TaskRecord) -> PlannerContext:
        recent_actions = tuple(
            PlannerActionSummary(
                action=trace.action.value,
                target_automation_id=trace.target_automation_id,
                status=trace.status,
                verification=trace.verification,
                error_code=trace.error_code,
            )
            for trace in record.logs[-5:]
        )
        return PlannerContext(
            task_id=record.task_id,
            mode=record.mode.value,
            authorized_window_handle=record.identity.handle,
            authorized_process_id=record.identity.process_id,
            authorized_title_sha256=record.identity.title_sha256,
            completed_steps=record.steps_used,
            remaining_steps=max(0, record.max_steps - record.steps_used),
            recent_actions=recent_actions,
            recovery_history=tuple(record.recovery_history[-5:]),
            user_correction=record.user_correction,
        )

    async def _plan_with_guarded_retry(
        self,
        goal: str,
        observation: ScreenObservation,
        *,
        context: PlannerContext,
        feedback: str | None = None,
        record: _TaskRecord | None = None,
    ) -> PlannerResult:
        try:
            return await self.planner.plan(
                goal,
                observation,
                feedback=feedback,
                context=context,
            )
        except PlannerUnavailable as exc:
            if exc.code != "local_qwen_premature_completion":
                raise
            if record is not None:
                record.recovery_history.append(exc.code)
                try:
                    self.trace_store.append(
                        record.task_id,
                        {
                            "event": "planning_guard_rejected",
                            "task_id": record.task_id,
                            "error_code": exc.code,
                            "completed_steps": record.steps_used,
                            "created_at": datetime.now(UTC).isoformat(),
                        },
                    )
                except OSError as trace_error:
                    raise DesktopAgentError("audit_store_unavailable") from trace_error
                context = self._planner_context(record)
            else:
                context = replace(
                    context,
                    recovery_history=(*context.recovery_history, exc.code),
                )
            return await self.planner.plan(
                goal,
                observation,
                feedback=(
                    "The enabled confirmation button required by the goal has not been successfully activated. "
                    "Return the remaining confirmation action; do not report the task complete."
                ),
                context=context,
            )

    def _mark_inflight_action(
        self,
        record: _TaskRecord,
        error_code: str,
        *,
        uncertain: bool,
    ) -> None:
        if not record.logs or record.logs[-1].status != "started":
            return
        trace = record.logs[-1].model_copy(
            update={
                "status": "uncertain" if uncertain else "failed",
                "verification": "not_proven" if uncertain else "failed",
                "error_code": error_code,
                "created_at": datetime.now(UTC),
            }
        )
        record.logs[-1] = trace
        self._append_trace(record, trace)

    @staticmethod
    def _require_same_window(record: _TaskRecord, observation: ScreenObservation) -> None:
        current_title_hash = hashlib.sha256(observation.window.title.encode("utf-8")).hexdigest()
        if (
            observation.window.handle != record.identity.handle
            or observation.window.process_id != record.identity.process_id
            or current_title_hash != record.identity.title_sha256
        ):
            raise DesktopAdapterError("target_window_identity_changed")

    def _finish(self, record: _TaskRecord, status: str, error: str | None) -> None:
        record.status = status
        record.last_error = error
        record.pending_action_id = None
        record.pending_action = None
        record.updated_at = datetime.now(UTC)

    def _snapshot(self, record: _TaskRecord) -> TaskSnapshot:
        return TaskSnapshot(
            id=record.task_id,
            mode=record.mode,
            status=record.status,
            goal_sha256=record.goal_sha256,
            window=record.observation.window,
            observation=record.observation,
            plan_summary=record.plan_summary,
            plan=record.plan,
            current_step=record.current_step,
            completed_steps=record.steps_used,
            max_steps=record.max_steps,
            remaining_seconds=max(0, int(self._remaining(record))),
            control_authorized=record.control_authorized,
            pending_action_id=record.pending_action_id,
            model_id=record.model_id,
            model_trace_id=record.model_trace_id,
            last_error=record.last_error,
            logs=record.logs,
            updated_at=record.updated_at,
        )

    def _get_record(self, task_id: str) -> _TaskRecord:
        record = self.tasks.get(task_id)
        if record is None:
            raise DesktopAgentError("task_not_found")
        return record

    def _remaining(self, record: _TaskRecord) -> float:
        return max(0.0, record.deadline - self.clock())

    @staticmethod
    def _should_stop(record: _TaskRecord) -> bool:
        if record.takeover_requested:
            record.status = "taken_over"
            return True
        if record.stop_requested or record.emergency_stop:
            record.status = "stopped"
            record.last_error = "emergency_stop" if record.emergency_stop else record.last_error
            return True
        return False
