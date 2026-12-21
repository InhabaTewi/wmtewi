from datetime import UTC, datetime

import asyncio
from datetime import UTC, datetime
import hashlib
import json

import pytest
from pydantic import ValidationError

from apps.windows_desktop_agent.models import (
    ActionType,
    DesktopMode,
    DesktopPlan,
    ElementInfo,
    PermissionLevel,
    PlannedAction,
    ScreenObservation,
    TaskApprovalRequest,
    TaskCorrectionRequest,
    TaskCreateRequest,
    WindowBounds,
    WindowInfo,
)
from apps.windows_desktop_agent.policy import (
    ActionPolicyError,
    classify_action,
    require_action_authorized,
)
from apps.windows_desktop_agent.planner import (
    LocalQwenPlanner,
    PlannerActionSummary,
    PlannerContext,
    PlannerResult,
    PlannerTrace,
    PlannerUnavailable,
)
from apps.windows_desktop_agent.models import QwenDesktopPlan, QwenPlannedAction
from apps.windows_desktop_agent.service import AuditTraceStore, DesktopAgentError, DesktopAgentService
from apps.windows_desktop_agent.windows import WindowIdentity


def test_observe_mode_denies_model_generated_input_actions() -> None:
    action = PlannedAction(
        action=ActionType.CLICK,
        automation_id="test-submit",
        element_name="Submit test form",
        control_type="Button",
    )
    authorization = classify_action(
        DesktopMode.OBSERVE,
        action,
        window_title="Isolated form",
        element_name="Submit test form",
    )

    assert authorization.permission == PermissionLevel.DENIED
    with pytest.raises(ActionPolicyError, match="action_denied_by_policy"):
        require_action_authorized(
            authorization,
            control_authorized=False,
            user_confirmed=False,
        )


@pytest.mark.parametrize(
    "label",
    ["Delete file", "Send QQ message", "Account settings", "Enter password"],
)
def test_high_impact_targets_are_denied_even_with_session_authorization(label: str) -> None:
    action = PlannedAction(
        action=ActionType.CLICK,
        automation_id="target",
        element_name=label,
        control_type="Button",
    )
    authorization = classify_action(
        DesktopMode.AUTONOMOUS,
        action,
        window_title="Isolated form",
        element_name=label,
    )

    assert authorization.permission == PermissionLevel.DENIED
    with pytest.raises(ActionPolicyError, match="action_denied_by_policy"):
        require_action_authorized(
            authorization,
            control_authorized=True,
            user_confirmed=True,
        )


def test_submit_requires_separate_human_confirmation() -> None:
    action = PlannedAction(
        action=ActionType.CLICK,
        automation_id="submit",
        element_name="Submit test form",
        control_type="Button",
    )
    authorization = classify_action(
        DesktopMode.AUTONOMOUS,
        action,
        window_title="Isolated form",
        element_name="Submit test form",
    )

    assert authorization.permission == PermissionLevel.CONFIRM_REQUIRED
    with pytest.raises(ActionPolicyError, match="human_confirmation_required"):
        require_action_authorized(
            authorization,
            control_authorized=True,
            user_confirmed=False,
        )
    require_action_authorized(
        authorization,
        control_authorized=True,
        user_confirmed=True,
    )


def test_coordinate_click_requires_an_accessible_target_and_fresh_geometry() -> None:
    action = PlannedAction(
        action=ActionType.CLICK,
        coordinates=(120, 80),
        expected_window_bounds={
            "left": 0,
            "top": 0,
            "right": 300,
            "bottom": 200,
        },
        expected_window_dpi=96,
    )
    unknown_target = classify_action(
        DesktopMode.AUTONOMOUS,
        action,
        window_title="Isolated form",
    )
    assert unknown_target.permission == PermissionLevel.DENIED

    known_target = classify_action(
        DesktopMode.AUTONOMOUS,
        action,
        window_title="Isolated form",
        element_name="Submit test form",
    )
    assert known_target.permission == PermissionLevel.CONFIRM_REQUIRED


def test_coordinates_require_fresh_geometry_and_cannot_mix_targets() -> None:
    with pytest.raises(ValueError, match="coordinate_action_requires_fresh_window_geometry"):
        PlannedAction(action=ActionType.CLICK, coordinates=(10, 10))
    with pytest.raises(ValueError, match="coordinate_action_cannot_mix_element_target"):
        PlannedAction(
            action=ActionType.CLICK,
            coordinates=(10, 10),
            automation_id="submit",
            expected_window_bounds={
                "left": 0,
                "top": 0,
                "right": 100,
                "bottom": 100,
            },
            expected_window_dpi=96,
        )


def test_dangerous_hotkeys_are_denied_and_other_hotkeys_require_confirmation() -> None:
    dangerous = PlannedAction(action=ActionType.HOTKEY, key_combo="ALT+F4")
    denied = classify_action(
        DesktopMode.AUTONOMOUS,
        dangerous,
        window_title="Isolated form",
    )
    assert denied.permission == PermissionLevel.DENIED

    ordinary = PlannedAction(action=ActionType.HOTKEY, key_combo="CTRL+A")
    confirmation = classify_action(
        DesktopMode.AUTONOMOUS,
        ordinary,
        window_title="Isolated form",
    )
    assert confirmation.permission == PermissionLevel.CONFIRM_REQUIRED


def test_ordinary_input_requires_explicit_session_authorization() -> None:
    action = PlannedAction(
        action=ActionType.TYPE_TEXT,
        automation_id="display-name",
        text="synthetic test",
        control_type="Edit",
    )
    authorization = classify_action(
        DesktopMode.AUTONOMOUS,
        action,
        window_title="Isolated form",
        element_name="Display name",
    )

    assert authorization.permission == PermissionLevel.CONTROL
    with pytest.raises(ActionPolicyError, match="control_not_authorized"):
        require_action_authorized(
            authorization,
            control_authorized=False,
            user_confirmed=False,
        )


def test_plan_schema_rejects_unscoped_or_unbounded_input() -> None:
    with pytest.raises(ValueError, match="element_target_required"):
        PlannedAction(action=ActionType.TYPE_TEXT, text="synthetic")
    with pytest.raises(ValueError):
        PlannedAction(
            action=ActionType.TYPE_TEXT,
            automation_id="display-name",
            text="x" * 1001,
        )


class FixtureDesktop:
    def __init__(self) -> None:
        self.window = WindowInfo(
            handle=1,
            process_id=2,
            title="Isolated service test",
            bounds=WindowBounds(left=0, top=0, right=400, bottom=300),
            dpi=96,
        )
        self.observation = ScreenObservation(
            window=self.window,
            displays=[],
            elements=[
                ElementInfo(
                    automation_id="display-name",
                    name="Display name",
                    control_type="Edit",
                    bounds=self.window.bounds,
                    enabled=True,
                    offscreen=False,
                )
            ],
            state_fingerprint="fixture-state",
            observed_at=datetime.now(UTC),
        )
        self.value = ""
        self.actions: list[PlannedAction] = []

    def observe(self, handle: int) -> ScreenObservation:
        assert handle == self.window.handle
        return self.observation

    def identity(self, handle: int) -> WindowIdentity:
        assert handle == self.window.handle
        return WindowIdentity(
            handle=handle,
            process_id=self.window.process_id,
            title_sha256=hashlib.sha256(self.window.title.encode()).hexdigest(),
        )

    def focus(self, identity: WindowIdentity) -> None:
        assert identity.handle == self.window.handle

    def element_name(self, handle: int, action: PlannedAction) -> str:
        assert handle == self.window.handle
        return "Display name"

    def perform(self, identity: WindowIdentity, action: PlannedAction, **kwargs: object) -> None:
        assert identity.handle == self.window.handle
        assert action.text is not None
        self.value = action.text
        self.actions.append(action)

    def read_element_value(self, handle: int, action: PlannedAction) -> str:
        assert handle == self.window.handle
        return self.value

    def list_windows(self) -> list[WindowInfo]:
        return [self.window]

    def screenshot_png(self, handle: int) -> bytes:
        assert handle == self.window.handle
        return b"fixture"


def test_qwen_plan_binds_the_exact_visible_automation_id() -> None:
    desktop = FixtureDesktop()
    response = QwenDesktopPlan(
        status="continue",
        summary="Write the test field",
        steps=[
            QwenPlannedAction(
                action=ActionType.TYPE_TEXT,
                automation_id="display-name",
                control_type="Edit",
                text="synthetic value",
                expected_result="The field contains the requested text",
                requires_confirmation=False,
                completion_check="Read the field value",
                failure_strategy="stop_safely",
            )
        ],
    )

    [action] = LocalQwenPlanner._validate_targets(response, desktop.observation)

    assert action.automation_id == "display-name"
    assert action.element_name == "Display name"
    assert action.control_type == "Edit"


def test_qwen_plan_rejects_unknown_or_offscreen_targets() -> None:
    desktop = FixtureDesktop()
    unknown_target = QwenDesktopPlan(
        status="continue",
        summary="Write a field",
        steps=[
            QwenPlannedAction(
                action=ActionType.TYPE_TEXT,
                automation_id="not-present",
                text="synthetic value",
                expected_result="The field contains the requested text",
                requires_confirmation=False,
                completion_check="Read the field value",
                failure_strategy="stop_safely",
            )
        ],
    )
    with pytest.raises(PlannerUnavailable, match="local_qwen_target_missing_or_ambiguous"):
        LocalQwenPlanner._validate_targets(unknown_target, desktop.observation)

    hidden_observation = desktop.observation.model_copy(
        update={
            "elements": [
                desktop.observation.elements[0].model_copy(update={"offscreen": True})
            ]
        }
    )
    with pytest.raises(PlannerUnavailable, match="local_qwen_target_missing_or_ambiguous"):
        LocalQwenPlanner._validate_targets(
            QwenDesktopPlan(
                status="continue",
                summary="Write a field",
                steps=[
                    QwenPlannedAction(
                        action=ActionType.TYPE_TEXT,
                        automation_id="display-name",
                        text="synthetic value",
                        expected_result="The field contains the requested text",
                        requires_confirmation=False,
                        completion_check="Read the field value",
                        failure_strategy="stop_safely",
                    )
                ],
            ),
            hidden_observation,
        )


def test_qwen_plan_rejects_coordinate_actions_even_with_window_geometry() -> None:
    desktop = FixtureDesktop()
    with pytest.raises(ValidationError, match="coordinates"):
        QwenPlannedAction(
            action=ActionType.CLICK,
            automation_id="submit",
            text=None,
            coordinates=(20, 20),
            expected_window_bounds=desktop.window.bounds,
            expected_window_dpi=desktop.window.dpi,
            expected_result="The button is activated",
            requires_confirmation=True,
            completion_check="Observe the resulting UI state",
            failure_strategy="stop_safely",
        )


def test_qwen_cannot_report_completion_while_a_requested_submit_is_enabled() -> None:
    desktop = FixtureDesktop()
    submit = ElementInfo(
        automation_id="submit",
        name="Submit",
        control_type="Button",
        bounds=desktop.window.bounds,
        enabled=True,
        offscreen=False,
    )
    observation = desktop.observation.model_copy(
        update={"elements": [*desktop.observation.elements, submit]}
    )

    assert LocalQwenPlanner._has_pending_confirmation_target(
        "Fill the field and submit the form",
        observation,
        PlannerContext(),
    )
    assert not LocalQwenPlanner._has_pending_confirmation_target(
        "Fill the field and submit the form",
        observation,
        PlannerContext(
            recent_actions=(
                PlannerActionSummary(
                    action="click",
                    target_automation_id="submit",
                    status="succeeded",
                    verification="verified",
                    error_code=None,
                ),
            )
        ),
    )
    assert not LocalQwenPlanner._has_pending_confirmation_target(
        "Fill the field but do not submit",
        observation,
        PlannerContext(),
    )


class FixturePlanner:
    model_id = "deterministic-unit-test"
    planner_type = "deterministic_fixture"

    def __init__(self) -> None:
        self.contexts: list[PlannerContext | None] = []

    async def plan(self, goal, observation, *, feedback=None, context=None) -> PlannerResult:
        del goal, observation, feedback
        self.contexts.append(context)
        completed_steps = context.completed_steps if context is not None else 0
        is_complete = completed_steps > 0
        plan = DesktopPlan(
            summary="Write one synthetic field",
            steps=[] if is_complete else [
                PlannedAction(
                    action=ActionType.TYPE_TEXT,
                    automation_id="display-name",
                    control_type="Edit",
                    text="synthetic value",
                )
            ],
        )
        payload = json.dumps(plan.model_dump(mode="json"), sort_keys=True).encode()
        digest = hashlib.sha256(payload).hexdigest()
        return PlannerResult(
            plan=plan,
            trace=PlannerTrace(
                model_id=self.model_id,
                trace_id="fixture-trace",
                duration_ms=0,
                request_sha256=digest,
                response_sha256=digest,
            ),
            status="complete" if is_complete else "continue",
        )

    async def aclose(self) -> None:
        return None


class FailingEvaluationPlanner(FixturePlanner):
    async def plan(self, goal, observation, *, feedback=None, context=None) -> PlannerResult:
        if self.contexts:
            raise PlannerUnavailable("local_qwen_test_failure")
        return await super().plan(
            goal,
            observation,
            feedback=feedback,
            context=context,
        )


def test_model_evaluation_failure_is_recorded_with_safe_error_code(tmp_path) -> None:
    async def scenario() -> None:
        desktop = FixtureDesktop()
        service = DesktopAgentService(
            desktop,
            FailingEvaluationPlanner(),
            trace_store=AuditTraceStore(tmp_path),
        )
        task = await service.create_task(
            TaskCreateRequest(
                goal="Synthetic UI test",
                mode=DesktopMode.AUTONOMOUS,
                window_handle=1,
                authorize_control=True,
                max_steps=2,
            )
        )
        for _ in range(50):
            task = service.get_task(task.id)
            if task.status == "failed":
                break
            await asyncio.sleep(0.01)

        assert task.status == "failed"
        assert task.last_error == "local_qwen_test_failure"
        assert desktop.actions
        trace_events = [
            json.loads(line)
            for line in (tmp_path / f"{task.id}.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        failure = next(
            event for event in trace_events if event.get("event") == "model_evaluation_failed"
        )
        assert failure["error_code"] == "local_qwen_test_failure"
        assert failure["completed_steps"] == 1
        await service.shutdown()

    asyncio.run(scenario())


def test_pause_preserves_pending_approval_and_never_dispatches_until_resumed(tmp_path) -> None:
    async def scenario() -> None:
        desktop = FixtureDesktop()
        service = DesktopAgentService(
            desktop,
            FixturePlanner(),
            trace_store=AuditTraceStore(tmp_path),
        )
        task = await service.create_task(
            TaskCreateRequest(
                goal="Synthetic UI test",
                mode=DesktopMode.COLLABORATIVE,
                window_handle=1,
                authorize_control=True,
                max_steps=2,
            )
        )
        for _ in range(50):
            task = service.get_task(task.id)
            if task.status == "awaiting_approval":
                break
            await asyncio.sleep(0.01)
        assert task.status == "awaiting_approval"
        assert task.pending_action_id is not None

        paused = service.pause(task.id)
        assert paused.status == "paused"
        assert desktop.actions == []
        with pytest.raises(DesktopAgentError, match="task_paused"):
            service.approve(
                task.id,
                TaskApprovalRequest(action_id=task.pending_action_id, approve=True),
            )

        resumed = await service.resume(task.id, reauthorize_control=False)
        assert resumed.status == "awaiting_approval"
        assert resumed.pending_action_id == task.pending_action_id
        service.approve(
            task.id,
            TaskApprovalRequest(action_id=task.pending_action_id, approve=True),
        )
        for _ in range(50):
            completed = service.get_task(task.id)
            if completed.status == "completed":
                break
            await asyncio.sleep(0.01)
        assert completed.status == "completed"
        assert desktop.value == "synthetic value"
        assert len(desktop.actions) == 1
        await service.shutdown()

    asyncio.run(scenario())


def test_observe_mode_provides_guidance_without_dispatching_input(tmp_path) -> None:
    async def scenario() -> None:
        desktop = FixtureDesktop()
        planner = FixturePlanner()
        service = DesktopAgentService(
            desktop,
            planner,
            trace_store=AuditTraceStore(tmp_path),
        )
        task = await service.create_task(
            TaskCreateRequest(
                goal="Synthetic UI test",
                mode=DesktopMode.OBSERVE,
                window_handle=1,
                max_steps=2,
            )
        )
        assert task.status == "guidance_ready"
        assert task.plan
        assert task.logs == []
        assert desktop.actions == []
        context = planner.contexts[0]
        assert context is not None
        assert context.mode == DesktopMode.OBSERVE.value
        assert context.authorized_window_handle == desktop.window.handle
        assert context.authorized_process_id == desktop.window.process_id
        assert context.remaining_steps == 2
        await service.shutdown()

    asyncio.run(scenario())


def test_takeover_requires_reauthorization_and_replans(tmp_path) -> None:
    async def scenario() -> None:
        desktop = FixtureDesktop()
        service = DesktopAgentService(
            desktop,
            FixturePlanner(),
            trace_store=AuditTraceStore(tmp_path),
        )
        task = await service.create_task(
            TaskCreateRequest(
                goal="Synthetic UI test",
                mode=DesktopMode.COLLABORATIVE,
                window_handle=1,
                authorize_control=True,
                max_steps=2,
            )
        )
        for _ in range(50):
            task = service.get_task(task.id)
            if task.status == "awaiting_approval":
                break
            await asyncio.sleep(0.01)
        assert task.status == "awaiting_approval"
        original_action_id = task.pending_action_id

        assert service.take_over(task.id).status == "taken_over"
        with pytest.raises(DesktopAgentError, match="takeover_requires_reauthorization"):
            await service.resume(task.id, reauthorize_control=False)

        resumed = await service.resume(task.id, reauthorize_control=True)
        assert resumed.status == "running"
        for _ in range(50):
            resumed = service.get_task(task.id)
            if resumed.status == "awaiting_approval":
                break
            await asyncio.sleep(0.01)

        assert resumed.status == "awaiting_approval"
        assert resumed.current_step == 0
        assert resumed.pending_action_id != original_action_id
        assert desktop.actions == []
        service.stop(task.id)
        await service.shutdown()

    asyncio.run(scenario())


def test_user_correction_cancels_the_old_plan_and_requires_fresh_authorization(tmp_path) -> None:
    async def scenario() -> None:
        desktop = FixtureDesktop()
        planner = FixturePlanner()
        service = DesktopAgentService(
            desktop,
            planner,
            trace_store=AuditTraceStore(tmp_path),
        )
        task = await service.create_task(
            TaskCreateRequest(
                goal="Original synthetic goal",
                mode=DesktopMode.COLLABORATIVE,
                window_handle=1,
                authorize_control=True,
                max_steps=3,
            )
        )
        for _ in range(50):
            task = service.get_task(task.id)
            if task.status == "awaiting_approval":
                break
            await asyncio.sleep(0.01)
        assert task.status == "awaiting_approval"
        assert desktop.actions == []

        with pytest.raises(DesktopAgentError, match="explicit_control_authorization_required"):
            await service.correct_goal(
                task.id,
                TaskCorrectionRequest(goal="Corrected synthetic goal"),
            )

        revised = await service.correct_goal(
            task.id,
            TaskCorrectionRequest(
                goal="Corrected synthetic goal",
                reauthorize_control=True,
            ),
        )
        assert revised.status == "paused"
        assert revised.pending_action_id is None
        assert revised.control_authorized is True
        assert desktop.actions == []
        assert planner.contexts[-1] is not None
        assert planner.contexts[-1].user_correction == "Corrected synthetic goal"

        resumed = await service.resume(task.id, reauthorize_control=False)
        for _ in range(50):
            resumed = service.get_task(task.id)
            if resumed.status == "awaiting_approval":
                break
            await asyncio.sleep(0.01)
        assert resumed.status == "awaiting_approval"
        assert resumed.pending_action_id is not None
        service.approve(
            task.id,
            TaskApprovalRequest(action_id=resumed.pending_action_id, approve=True),
        )
        for _ in range(50):
            resumed = service.get_task(task.id)
            if resumed.status == "completed":
                break
            await asyncio.sleep(0.01)
        assert resumed.status == "completed"
        assert resumed.completed_steps == 1
        assert desktop.value == "synthetic value"
        await service.shutdown()

    asyncio.run(scenario())


def test_emergency_stop_interrupts_pending_approval(tmp_path) -> None:
    async def scenario() -> None:
        desktop = FixtureDesktop()
        service = DesktopAgentService(
            desktop,
            FixturePlanner(),
            trace_store=AuditTraceStore(tmp_path),
        )
        task = await service.create_task(
            TaskCreateRequest(
                goal="Synthetic UI test",
                mode=DesktopMode.COLLABORATIVE,
                window_handle=1,
                authorize_control=True,
                max_steps=2,
            )
        )
        for _ in range(50):
            task = service.get_task(task.id)
            if task.status == "awaiting_approval":
                break
            await asyncio.sleep(0.01)
        assert task.status == "awaiting_approval"

        service.stop(task.id, emergency=True)
        await service.shutdown()
        stopped = service.get_task(task.id)
        assert stopped.status == "stopped"
        assert stopped.last_error == "emergency_stop"
        assert desktop.actions == []

    asyncio.run(scenario())
