import re
from dataclasses import dataclass

from apps.windows_desktop_agent.models import (
    ActionType,
    DesktopMode,
    PermissionLevel,
    PlannedAction,
)


_DENIED_ACTION_TARGET = re.compile(
    r"\b(delete|remove|pay|payment|purchase|credential|password|security|account|"
    r"settings|configuration|qq|message|send|shutdown|format|install)\b",
    re.IGNORECASE,
)
_CONFIRM_ACTION_TARGET = re.compile(
    r"\b(submit|save|confirm|apply|publish|upload)\b",
    re.IGNORECASE,
)
_INPUT_ACTIONS = {
    ActionType.CLICK,
    ActionType.DOUBLE_CLICK,
    ActionType.MOVE,
    ActionType.SCROLL,
    ActionType.TYPE_TEXT,
    ActionType.SELECT_OPTION,
    ActionType.HOTKEY,
}
_DENIED_HOTKEYS = {"ALT+F4", "CTRL+ALT+DELETE", "CTRL+SHIFT+ESC", "WIN+R"}


class ActionPolicyError(RuntimeError):
    def __init__(self, code: str, permission: PermissionLevel) -> None:
        super().__init__(code)
        self.code = code
        self.permission = permission


@dataclass(frozen=True)
class ActionAuthorization:
    permission: PermissionLevel
    user_confirmation_required: bool


def classify_action(
    mode: DesktopMode,
    action: PlannedAction,
    *,
    window_title: str,
    element_name: str = "",
) -> ActionAuthorization:
    if mode == DesktopMode.OBSERVE and action.action in _INPUT_ACTIONS:
        return ActionAuthorization(PermissionLevel.DENIED, False)

    target_description = " ".join(
        (window_title, element_name, action.automation_id or "", action.element_name or "")
    )
    if _DENIED_ACTION_TARGET.search(target_description):
        return ActionAuthorization(PermissionLevel.DENIED, False)
    if action.action == ActionType.HOTKEY:
        normalized_hotkey = (action.key_combo or "").replace(" ", "").upper()
        if normalized_hotkey in _DENIED_HOTKEYS:
            return ActionAuthorization(PermissionLevel.DENIED, False)
        return ActionAuthorization(PermissionLevel.CONFIRM_REQUIRED, True)
    if action.coordinates is not None and action.action in {ActionType.CLICK, ActionType.DOUBLE_CLICK}:
        if not (element_name or action.element_name or action.automation_id):
            return ActionAuthorization(PermissionLevel.DENIED, False)
        return ActionAuthorization(PermissionLevel.CONFIRM_REQUIRED, True)
    if _CONFIRM_ACTION_TARGET.search(target_description):
        return ActionAuthorization(PermissionLevel.CONFIRM_REQUIRED, True)
    if action.action == ActionType.WAIT:
        return ActionAuthorization(PermissionLevel.OBSERVE, False)
    return ActionAuthorization(PermissionLevel.CONTROL, False)


def require_action_authorized(
    authorization: ActionAuthorization,
    *,
    control_authorized: bool,
    user_confirmed: bool,
) -> None:
    if authorization.permission == PermissionLevel.DENIED:
        raise ActionPolicyError("action_denied_by_policy", authorization.permission)
    if authorization.permission == PermissionLevel.OBSERVE:
        return
    if not control_authorized:
        raise ActionPolicyError("control_not_authorized", PermissionLevel.DENIED)
    if authorization.permission == PermissionLevel.CONFIRM_REQUIRED and not user_confirmed:
        raise ActionPolicyError("human_confirmation_required", authorization.permission)
