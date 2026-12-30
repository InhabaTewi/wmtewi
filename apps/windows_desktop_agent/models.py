from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DesktopMode(StrEnum):
    AUTONOMOUS = "autonomous"
    COLLABORATIVE = "collaborative"
    OBSERVE = "observe"


class PermissionLevel(StrEnum):
    OBSERVE = "OBSERVE"
    CONTROL = "CONTROL"
    CONFIRM_REQUIRED = "CONFIRM_REQUIRED"
    DENIED = "DENIED"


class ActionType(StrEnum):
    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    MOVE = "move"
    SCROLL = "scroll"
    TYPE_TEXT = "type_text"
    SELECT_OPTION = "select_option"
    HOTKEY = "hotkey"
    WAIT = "wait"


class WindowBounds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    left: int
    top: int
    right: int
    bottom: int


class WindowInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handle: int
    process_id: int
    title: str
    bounds: WindowBounds
    dpi: int


class DisplayInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device: str
    bounds: WindowBounds
    primary: bool


class ElementInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    automation_id: str
    name: str
    control_type: str
    bounds: WindowBounds
    enabled: bool
    offscreen: bool


class ScreenObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window: WindowInfo
    displays: list[DisplayInfo]
    elements: list[ElementInfo]
    state_fingerprint: str
    observed_at: datetime
    perception: Literal["uia_structured_only"] = "uia_structured_only"


class PlannedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: ActionType
    automation_id: str | None = None
    element_name: str | None = None
    control_type: str | None = None
    text: str | None = Field(default=None, max_length=1000)
    key_combo: str | None = None
    coordinates: tuple[int, int] | None = None
    expected_window_bounds: WindowBounds | None = None
    expected_window_dpi: int | None = Field(default=None, gt=0)
    expected_element_id: str | None = None
    expected_result: str = Field(default="", max_length=500)
    requires_confirmation: bool = False
    completion_check: str = Field(default="", max_length=300)
    failure_strategy: Literal["reobserve_and_replan", "stop_safely"] = "stop_safely"
    scroll_delta: int = Field(default=0, ge=-10, le=10)
    wait_seconds: float = Field(default=0, ge=0, le=10)
    rationale: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def validate_action_parameters(self) -> "PlannedAction":
        if self.coordinates is not None:
            if self.action not in {
                ActionType.CLICK,
                ActionType.DOUBLE_CLICK,
                ActionType.MOVE,
                ActionType.SCROLL,
            }:
                raise ValueError("coordinates_not_allowed_for_action")
            if self.expected_window_bounds is None or self.expected_window_dpi is None:
                raise ValueError("coordinate_action_requires_fresh_window_geometry")
            if self.automation_id or self.element_name or self.control_type:
                raise ValueError("coordinate_action_cannot_mix_element_target")
        if self.action in {
            ActionType.TYPE_TEXT,
            ActionType.SELECT_OPTION,
        } and not (self.automation_id or self.element_name):
            raise ValueError("element_target_required")
        if self.action in {ActionType.CLICK, ActionType.DOUBLE_CLICK} and not (
            self.automation_id or self.element_name or self.coordinates
        ):
            raise ValueError("element_or_coordinate_target_required")
        if self.action in {ActionType.TYPE_TEXT, ActionType.SELECT_OPTION} and self.text is None:
            raise ValueError("text_value_required")
        if self.action == ActionType.HOTKEY and self.key_combo is None:
            raise ValueError("key_combo_required")
        if self.action in {ActionType.MOVE, ActionType.SCROLL} and not (
            self.coordinates or self.automation_id or self.element_name
        ):
            raise ValueError("mouse_target_required")
        return self


class QwenPlannedAction(PlannedAction):
    action: Literal[
        ActionType.CLICK,
        ActionType.DOUBLE_CLICK,
        ActionType.MOVE,
        ActionType.SCROLL,
        ActionType.TYPE_TEXT,
        ActionType.SELECT_OPTION,
    ]
    automation_id: str = Field(min_length=1, max_length=256)
    text: str | None = Field(...)
    coordinates: None = None
    expected_result: str = Field(min_length=1, max_length=500)
    requires_confirmation: bool
    completion_check: str = Field(min_length=1, max_length=300)
    failure_strategy: Literal["reobserve_and_replan", "stop_safely"]

    @model_validator(mode="after")
    def validate_text_parameter(self) -> "QwenPlannedAction":
        if self.action not in {ActionType.TYPE_TEXT, ActionType.SELECT_OPTION} and self.text is not None:
            raise ValueError("text_not_allowed_for_action")
        return self


class QwenDesktopPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["continue", "complete", "blocked"]
    summary: str = Field(min_length=1, max_length=500)
    steps: list[QwenPlannedAction] = Field(max_length=20)

    @model_validator(mode="after")
    def validate_status_steps(self) -> "QwenDesktopPlan":
        if self.status == "continue" and not self.steps:
            raise ValueError("continuing_plan_requires_steps")
        if self.status != "continue" and self.steps:
            raise ValueError("terminal_plan_cannot_have_steps")
        return self


class DesktopPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=500)
    steps: list[PlannedAction] = Field(max_length=20)


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(min_length=1, max_length=2000)
    mode: DesktopMode
    window_handle: int = Field(gt=0)
    authorize_control: bool = False
    max_steps: int = Field(default=8, ge=1, le=20)
    timeout_seconds: int = Field(default=60, ge=5, le=180)


class TaskCorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(min_length=1, max_length=2000)
    reauthorize_control: bool = False


class TaskApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str
    approve: bool


class ActionTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str
    action_id: str
    action: ActionType
    permission: PermissionLevel
    status: Literal["started", "succeeded", "failed", "uncertain", "denied"]
    target_window: int
    target_element_hash: str | None = None
    target_automation_id: str | None = None
    value_sha256: str | None = None
    pre_state_fingerprint: str
    post_state_fingerprint: str | None = None
    verification: Literal["verified", "not_proven", "failed"] | None = None
    user_confirmed: bool
    model_trace_id: str | None = None
    error_code: str | None = None
    created_at: datetime


class TaskSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    mode: DesktopMode
    status: str
    goal_sha256: str
    window: WindowInfo
    observation: ScreenObservation | None = None
    plan_summary: str
    plan: list[PlannedAction]
    current_step: int
    completed_steps: int
    max_steps: int
    remaining_seconds: int
    control_authorized: bool
    pending_action_id: str | None
    model_id: str
    model_trace_id: str | None
    last_error: str | None
    logs: list[ActionTrace]
    updated_at: datetime


def new_action_id() -> str:
    return str(uuid4())
