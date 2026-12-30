from datetime import UTC, datetime

import asyncio
from datetime import UTC, datetime
import hashlib
import json
import os

import pytest
from pydantic import ValidationError

from packages.providers.base import ProviderResponseError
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


def test_qwen_click_action_rejects_irrelevant_text_parameter() -> None:
    with pytest.raises(ValidationError, match="text_not_allowed_for_action"):
        QwenPlannedAction(
            action=ActionType.CLICK,
            automation_id="submit",
            text="Submit",
            expected_result="The isolated test form is submitted",
            requires_confirmation=True,
            completion_check="Observe the submitted status",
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
            raise PlannerUnavailable(
                "local_qwen_test_failure",
                diagnostics={"completion_tokens": 99, "finish_reason": "length", "truncated": True},
            )
        return await super().plan(
            goal,
            observation,
            feedback=feedback,
            context=context,
        )


def test_autonomous_mode_is_rejected_before_planning_or_input(tmp_path) -> None:
    async def scenario() -> None:
        desktop = FixtureDesktop()
        planner = FixturePlanner()
        service = DesktopAgentService(desktop, planner, trace_store=AuditTraceStore(tmp_path))

        with pytest.raises(DesktopAgentError, match="autonomous_mode_unavailable"):
            await service.create_task(
                TaskCreateRequest(
                    goal="Synthetic UI test",
                    mode=DesktopMode.AUTONOMOUS,
                    window_handle=1,
                    authorize_control=True,
                )
            )
        assert planner.contexts == []
        assert desktop.actions == []
        assert service.tasks == {}

    asyncio.run(scenario())


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop agent API requires win32")
def test_api_reports_autonomous_mode_unavailable(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from apps.windows_desktop_agent.api import create_app

    desktop = FixtureDesktop()
    planner = FixturePlanner()
    service = DesktopAgentService(desktop, planner, trace_store=AuditTraceStore(tmp_path))
    with TestClient(create_app(service), base_url="http://localhost") as client:
        response = client.post(
            "/desktop-agent/sessions",
            headers={"X-WMTEWI-Desktop-Action": "user-initiated"},
            json={
                "goal": "Synthetic UI test",
                "mode": "autonomous",
                "window_handle": 1,
                "authorize_control": True,
            },
        )

    assert response.status_code == 409
    assert response.json() == {"detail": "autonomous_mode_unavailable"}
    assert planner.contexts == []
    assert desktop.actions == []


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop agent API requires win32")
def test_api_reports_initial_planner_failure_code(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from apps.windows_desktop_agent.api import create_app

    class MissingTargetPlanner(FixturePlanner):
        async def plan(self, goal, observation, *, feedback=None, context=None):
            raise PlannerUnavailable("local_qwen_target_missing_or_ambiguous")

    desktop = FixtureDesktop()
    service = DesktopAgentService(desktop, MissingTargetPlanner(), trace_store=AuditTraceStore(tmp_path))
    with TestClient(create_app(service), base_url="http://localhost") as client:
        response = client.post(
            "/desktop-agent/sessions",
            headers={"X-WMTEWI-Desktop-Action": "user-initiated"},
            json={
                "goal": "Synthetic UI test",
                "mode": "collaborative",
                "window_handle": 1,
                "authorize_control": True,
            },
        )

    assert response.status_code == 503
    assert response.json() == {"detail": "local_qwen_target_missing_or_ambiguous"}
    assert desktop.actions == []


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
        assert task.pending_action_id is not None
        service.approve(task.id, TaskApprovalRequest(action_id=task.pending_action_id, approve=True))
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
        assert failure["diagnostics"]["completion_tokens"] == 99
        assert failure["diagnostics"]["truncated"] is True
        assert failure["completed_steps"] == 1
        await service.shutdown()

    asyncio.run(scenario())


def test_state_change_while_waiting_for_approval_invalidates_plan_and_requires_reapproval(tmp_path) -> None:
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
        moved_bounds = WindowBounds(left=120, top=140, right=520, bottom=440)
        moved_window = desktop.window.model_copy(update={"bounds": moved_bounds})
        moved_element = desktop.observation.elements[0].model_copy(update={"bounds": moved_bounds})
        desktop.window = moved_window
        desktop.observation = desktop.observation.model_copy(
            update={
                "window": moved_window,
                "elements": [moved_element],
                "state_fingerprint": "fixture-moved-state",
            }
        )

        service.approve(
            task.id,
            TaskApprovalRequest(action_id=original_action_id, approve=True),
        )
        for _ in range(50):
            task = service.get_task(task.id)
            if (
                task.status == "awaiting_approval"
                and task.pending_action_id is not None
                and task.pending_action_id != original_action_id
            ):
                break
            await asyncio.sleep(0.01)

        assert task.status == "awaiting_approval"
        assert task.pending_action_id != original_action_id
        assert task.completed_steps == 0
        assert desktop.actions == []
        assert task.observation.window.bounds == moved_bounds
        assert planner.contexts[-1].recovery_history == ("state_changed_before_execution",)

        service.approve(
            task.id,
            TaskApprovalRequest(action_id=task.pending_action_id, approve=True),
        )
        for _ in range(50):
            task = service.get_task(task.id)
            if task.status in {"completed", "failed", "uncertain"}:
                break
            await asyncio.sleep(0.01)
        assert task.status == "completed"
        assert len(desktop.actions) == 1

        events = [
            json.loads(line)
            for line in (tmp_path / f"{task.id}.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        invalidated = next(
            event for event in events if event.get("event") == "action_invalidated_by_state_change"
        )
        assert invalidated["pre_state_fingerprint"] != invalidated["fresh_state_fingerprint"]
        assert invalidated["state_change_reason"] == "observation_fingerprint"
        assert invalidated["user_approval_invalidated"] is True
        await service.shutdown()

    asyncio.run(scenario())


def test_local_qwen_planner_preserves_safe_provider_failure_diagnostics() -> None:
    class FailedProvider:
        async def generate_with_chat_template_diagnostics(self, *args, **kwargs):
            del args, kwargs
            raise ProviderResponseError(
                "External LLM provider returned invalid structured JSON",
                http_status=200,
                diagnostic_code="invalid_structured_json",
                response_metadata={
                    "response_sha256": "a" * 64,
                    "completion_tokens": 97,
                    "finish_reason": "length",
                    "truncated": True,
                },
            )

    async def scenario() -> None:
        planner = object.__new__(LocalQwenPlanner)
        planner.model_id = "local-test-model"
        planner.provider = FailedProvider()
        desktop = FixtureDesktop()

        with pytest.raises(PlannerUnavailable) as raised:
            await planner.plan(
                "Fill one synthetic field",
                desktop.observation,
                context=PlannerContext(completed_steps=2, remaining_steps=3),
            )

        assert raised.value.code == "local_qwen_invalid_structured_json"
        assert raised.value.diagnostics["http_status"] == 200
        assert raised.value.diagnostics["completion_tokens"] == 97
        assert raised.value.diagnostics["truncated"] is True
        assert raised.value.diagnostics["completed_steps"] == 2
        assert raised.value.diagnostics["remaining_steps"] == 3
        assert "raw_response" not in raised.value.diagnostics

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

        taken_over = service.take_over(task.id)
        assert taken_over.status == "taken_over"
        assert taken_over.control_authorized is False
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


@pytest.mark.parametrize("interrupt", ["pause", "takeover", "emergency"])
def test_control_interrupt_during_pre_dispatch_observation_prevents_input(tmp_path, interrupt) -> None:
    class DelayedService(DesktopAgentService):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.element_lookups = 0
            self.lookup_complete = asyncio.Event()
            self.release_lookup = asyncio.Event()

        async def _desktop_call(self, operation, *args, **kwargs):
            result = await super()._desktop_call(operation, *args, **kwargs)
            if operation == self.desktop.element_name:
                self.element_lookups += 1
                if self.element_lookups == 2:
                    self.lookup_complete.set()
                    await self.release_lookup.wait()
            return result

    async def scenario() -> None:
        desktop = FixtureDesktop()
        service = DelayedService(desktop, FixturePlanner(), trace_store=AuditTraceStore(tmp_path))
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
        assert task.pending_action_id is not None
        original_action_id = task.pending_action_id
        service.approve(task.id, TaskApprovalRequest(action_id=original_action_id, approve=True))
        await asyncio.wait_for(service.lookup_complete.wait(), timeout=2)

        if interrupt == "pause":
            service.pause(task.id)
        elif interrupt == "takeover":
            service.take_over(task.id)
        else:
            service.stop(task.id, emergency=True)
        service.release_lookup.set()
        await asyncio.sleep(0.1)
        assert desktop.actions == []

        if interrupt == "pause":
            assert service.get_task(task.id).status == "paused"
            await service.resume(task.id, reauthorize_control=False)
            for _ in range(50):
                task = service.get_task(task.id)
                if task.status == "awaiting_approval":
                    break
                await asyncio.sleep(0.01)
            assert task.status == "awaiting_approval"
            assert task.pending_action_id != original_action_id
            assert desktop.actions == []
        else:
            expected = "taken_over" if interrupt == "takeover" else "stopped"
            assert service.get_task(task.id).status == expected

        await service.shutdown()

    asyncio.run(scenario())


@pytest.mark.parametrize("interrupt", ["takeover", "emergency"])
def test_control_interrupt_during_model_evaluation_is_not_overwritten(tmp_path, interrupt) -> None:
    class DelayedEvaluationPlanner(FixturePlanner):
        def __init__(self):
            super().__init__()
            self.evaluating = asyncio.Event()
            self.release_evaluation = asyncio.Event()

        async def plan(self, goal, observation, *, feedback=None, context=None):
            if self.contexts:
                self.evaluating.set()
                await self.release_evaluation.wait()
            return await super().plan(goal, observation, feedback=feedback, context=context)

    async def scenario() -> None:
        desktop = FixtureDesktop()
        planner = DelayedEvaluationPlanner()
        service = DesktopAgentService(desktop, planner, trace_store=AuditTraceStore(tmp_path))
        task = await service.create_task(
            TaskCreateRequest(
                goal="Synthetic UI test",
                mode=DesktopMode.COLLABORATIVE,
                window_handle=1,
                authorize_control=True,
                max_steps=2,
            )
        )
        for _ in range(100):
            task = service.get_task(task.id)
            if task.status == "awaiting_approval":
                break
            await asyncio.sleep(0.01)
        assert task.pending_action_id is not None
        service.approve(task.id, TaskApprovalRequest(action_id=task.pending_action_id, approve=True))
        await asyncio.wait_for(planner.evaluating.wait(), timeout=2)
        assert len(desktop.actions) == 1
        if interrupt == "takeover":
            service.take_over(task.id)
        else:
            service.stop(task.id, emergency=True)
        planner.release_evaluation.set()
        await asyncio.sleep(0.1)
        expected = "taken_over" if interrupt == "takeover" else "stopped"
        assert service.get_task(task.id).status == expected
        assert len(desktop.actions) == 1
        await service.shutdown()

    asyncio.run(scenario())
