from dataclasses import dataclass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
from time import perf_counter
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import SecretStr

from apps.local_model_worker.config import _require_private_file
from apps.windows_desktop_agent.models import (
    ActionType,
    DesktopPlan,
    QwenDesktopPlan,
    QwenPlannedAction,
    ScreenObservation,
)
from packages.providers.external_openai import ExternalOpenAIProvider
from packages.providers.base import ProviderError


class PlannerUnavailable(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class PlannerActionSummary:
    action: str
    target_automation_id: str | None
    status: str
    verification: str | None
    error_code: str | None


@dataclass(frozen=True)
class PlannerContext:
    task_id: str | None = None
    mode: str = "collaborative"
    authorized_window_handle: int | None = None
    authorized_process_id: int | None = None
    authorized_title_sha256: str | None = None
    completed_steps: int = 0
    remaining_steps: int = 8
    recent_actions: tuple[PlannerActionSummary, ...] = ()
    recovery_history: tuple[str, ...] = ()
    user_correction: str | None = None


@dataclass(frozen=True)
class PlannerTrace:
    model_id: str
    trace_id: str
    duration_ms: int
    request_sha256: str
    response_sha256: str


@dataclass(frozen=True)
class PlannerResult:
    plan: DesktopPlan
    trace: PlannerTrace
    status: Literal["continue", "complete", "blocked"] = "continue"


class LocalQwenPlanner:
    planner_type = "local_qwen"

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key_file: Path,
        timeout_seconds: float = 30,
    ) -> None:
        parsed = urlsplit(base_url)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"127.0.0.1", "::1"}
            or parsed.username
            or parsed.password
            or parsed.path.rstrip("/") != "/v1"
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("desktop_planner_must_use_loopback_qwen")
        key_path = api_key_file.resolve(strict=True)
        _require_private_file(key_path)
        api_key = key_path.read_text(encoding="utf-8").strip()
        if not api_key:
            raise ValueError("desktop_planner_api_key_empty")
        self.model_id = model_id
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=5),
            trust_env=False,
        )
        self.provider = ExternalOpenAIProvider(
            base_url=base_url.rstrip("/"),
            api_key=SecretStr(api_key),
            model_id=model_id,
            connect_timeout=5,
            read_timeout=timeout_seconds,
            max_retries=0,
            client=self.client,
        )

    @classmethod
    def from_environment(cls) -> "LocalQwenPlanner":
        base_url = os.environ.get("WMTEWI_DESKTOP_QWEN_BASE_URL", "")
        model_id = os.environ.get("WMTEWI_DESKTOP_QWEN_MODEL_ID", "")
        api_key_file = os.environ.get("WMTEWI_DESKTOP_QWEN_API_KEY_FILE", "")
        if not base_url or not model_id or not api_key_file:
            raise PlannerUnavailable("local_qwen_planner_not_configured")
        return cls(base_url=base_url, model_id=model_id, api_key_file=Path(api_key_file))

    async def plan(
        self,
        goal: str,
        observation: ScreenObservation,
        *,
        feedback: str | None = None,
        context: PlannerContext | None = None,
    ) -> PlannerResult:
        planning_context = context or PlannerContext(
            authorized_window_handle=observation.window.handle,
            authorized_process_id=observation.window.process_id,
            remaining_steps=8,
        )
        allowed_elements = [
            {
                "automation_id": item.automation_id,
                "name": item.name,
                "control_type": item.control_type,
                "bounds": item.bounds.model_dump(),
                "enabled": item.enabled,
                "offscreen": item.offscreen,
            }
            for item in observation.elements[:150]
        ]
        request = {
            "goal": goal,
            "task_id": planning_context.task_id,
            "mode": planning_context.mode,
            "progress": {
                "completed_steps": planning_context.completed_steps,
                "remaining_steps": planning_context.remaining_steps,
            },
            "authorized_window": {
                "handle": planning_context.authorized_window_handle,
                "process_id": planning_context.authorized_process_id,
                "title_sha256": planning_context.authorized_title_sha256,
                "observed_title": observation.window.title,
                "bounds": observation.window.bounds.model_dump(),
                "dpi": observation.window.dpi,
            },
            "window": {
                "title": observation.window.title,
                "bounds": observation.window.bounds.model_dump(),
                "dpi": observation.window.dpi,
            },
            "elements": allowed_elements,
            "feedback": feedback,
            "user_correction": planning_context.user_correction,
            "recent_actions": [
                {
                    "action": item.action,
                    "target_automation_id": item.target_automation_id,
                    "status": item.status,
                    "verification": item.verification,
                    "error_code": item.error_code,
                }
                for item in planning_context.recent_actions[-5:]
            ],
            "recovery_history": list(planning_context.recovery_history[-5:]),
            "allowed_actions": [
                action.value
                for action in (
                    ActionType.CLICK,
                    ActionType.DOUBLE_CLICK,
                    ActionType.TYPE_TEXT,
                    ActionType.SELECT_OPTION,
                    ActionType.MOVE,
                    ActionType.SCROLL,
                )
            ],
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "你是 Windows 桌面任务规划器。根据用户目标和最新 UI Automation 状态生成下一段结构化计划。"
                    "只能从 allowed_actions 中选动作；禁止脚本、命令、任意坐标、文件删除、付款、"
                    "账户或系统设置、凭据输入、真实消息发送及任何未授权目标。"
                    "目标必须是 elements 中唯一、enabled=true、offscreen=false 的现有元素；"
                    "优先填写精确 automation_id，并原样填写 control_type。"
                    "type_text 只能用于 Edit，select_option 只能用于 ComboBox。不得在用户目标未要求时写入文本。"
                    "严格遵守剩余步骤预算；每一步必须包含 expected_result、requires_confirmation、"
                    "completion_check 和 failure_strategy。提交、发送及不可逆动作必须标记 requires_confirmation=true；"
                    "执行层仍会独立判权，不能通过该字段降低权限。"
                    "failure_strategy 只能是 reobserve_and_replan 或 stop_safely。"
                    "坐标动作不允许。无法从当前 UIA 状态确定唯一安全目标时，返回最小安全计划或拒绝规划；"
                    "不得臆造控件、选项、结果或模型已完成的状态。"
                    "响应 status=continue 时只给尚未完成的动作，必须利用 progress、recent_actions 和当前界面判断，"
                    "不得重做已经验证的动作；目标已全部满足时 status=complete 且 steps=[]；"
                    "无法安全继续时 status=blocked 且 steps=[]。"
                    "若 goal 明确要求提交、保存、确认或应用，且 UIA 中对应按钮仍启用且最近动作没有成功点击它，"
                    "任务尚未完成，必须继续规划该按钮动作并标记 requires_confirmation=true。"
                ),
            },
            {
                "role": "user",
                "content": json.dumps(request, ensure_ascii=False, separators=(",", ":")),
            },
        ]
        trace_id = str(uuid4())
        request_sha256 = hashlib.sha256(
            json.dumps(messages, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        started = perf_counter()
        try:
            response = await self.provider.generate_with_chat_template_kwargs(
                messages,
                QwenDesktopPlan,
                trace_id,
                chat_template_kwargs={"enable_thinking": False},
            )
        except ProviderError as exc:
            raise PlannerUnavailable("local_qwen_planning_failed") from exc
        if not isinstance(response, QwenDesktopPlan):
            raise PlannerUnavailable("local_qwen_plan_invalid")
        if len(response.steps) > planning_context.remaining_steps:
            raise PlannerUnavailable("local_qwen_plan_exceeds_step_budget")
        if response.status == "complete" and self._has_pending_confirmation_target(
            goal,
            observation,
            planning_context,
        ):
            raise PlannerUnavailable("local_qwen_premature_completion")
        steps = self._validate_targets(response, observation) if response.status == "continue" else []
        plan = DesktopPlan(summary=response.summary, steps=steps)
        response_sha256 = hashlib.sha256(
            json.dumps(
                plan.model_dump(mode="json"),
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        return PlannerResult(
            plan=plan,
            trace=PlannerTrace(
                model_id=self.model_id,
                trace_id=trace_id,
                duration_ms=round((perf_counter() - started) * 1000),
                request_sha256=request_sha256,
                response_sha256=response_sha256,
            ),
            status=response.status,
        )

    @staticmethod
    def _validate_targets(
        response: QwenDesktopPlan,
        observation: ScreenObservation,
    ) -> list[QwenPlannedAction]:
        normalized: list[QwenPlannedAction] = []
        for step in response.steps:
            if step.coordinates is not None:
                raise PlannerUnavailable("local_qwen_coordinate_action_not_allowed")
            if step.action in {ActionType.WAIT, ActionType.HOTKEY}:
                normalized.append(step)
                continue
            matches = [
                element
                for element in observation.elements
                if element.enabled
                and not element.offscreen
                and element.automation_id == step.automation_id
            ]
            if len(matches) != 1:
                raise PlannerUnavailable("local_qwen_target_missing_or_ambiguous")
            target = matches[0]
            if step.control_type and step.control_type != target.control_type:
                raise PlannerUnavailable("local_qwen_target_control_type_mismatch")
            if step.action == ActionType.TYPE_TEXT and target.control_type != "Edit":
                raise PlannerUnavailable("local_qwen_text_target_not_editable")
            if step.action == ActionType.SELECT_OPTION and target.control_type != "ComboBox":
                raise PlannerUnavailable("local_qwen_option_target_not_combobox")
            normalized.append(
                step.model_copy(
                    update={
                        "automation_id": target.automation_id or None,
                        "element_name": target.name or None,
                        "control_type": target.control_type,
                    }
                )
            )
        return normalized

    @staticmethod
    def _has_pending_confirmation_target(
        goal: str,
        observation: ScreenObservation,
        context: PlannerContext,
    ) -> bool:
        goal_text = goal.casefold()
        terms = ("submit", "save", "confirm", "apply", "publish", "提交", "保存", "确认", "应用", "发布")
        if not any(term in goal_text for term in terms):
            return False
        if any(
            phrase in goal_text
            for phrase in ("do not submit", "don't submit", "not submit", "不要提交", "暂不提交")
        ):
            return False
        confirmed_targets = {
            item.target_automation_id
            for item in context.recent_actions
            if item.status == "succeeded"
        }
        return any(
            element.enabled
            and not element.offscreen
            and element.control_type == "Button"
            and any(term in f"{element.automation_id} {element.name}".casefold() for term in terms)
            and element.automation_id not in confirmed_targets
            for element in observation.elements
        )

    async def aclose(self) -> None:
        await self.client.aclose()


class UnavailablePlanner:
    model_id = "not_configured"
    planner_type = "not_configured"

    async def plan(
        self,
        goal: str,
        observation: ScreenObservation,
        *,
        feedback: str | None = None,
        context: PlannerContext | None = None,
    ) -> PlannerResult:
        del goal, observation, feedback, context
        raise PlannerUnavailable("local_qwen_planner_not_configured")

    async def aclose(self) -> None:
        return None


def validate_loopback_address(value: str) -> bool:
    parsed = urlsplit(value)
    if parsed.scheme != "http" or parsed.hostname is None:
        return False
    try:
        return ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        return parsed.hostname == "localhost"
