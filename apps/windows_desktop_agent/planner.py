from dataclasses import dataclass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import SecretStr

from apps.local_model_worker.config import _require_private_file
from apps.windows_desktop_agent.models import DesktopPlan, ScreenObservation
from packages.providers.external_openai import ExternalOpenAIProvider
from packages.providers.base import ProviderError


class PlannerUnavailable(RuntimeError):
    pass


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
    ) -> PlannerResult:
        allowed_elements = [
            {
                "automation_id": item.automation_id,
                "name": item.name,
                "control_type": item.control_type,
                "bounds": item.bounds.model_dump(),
                "enabled": item.enabled,
                "offscreen": item.offscreen,
            }
            for item in observation.elements[:100]
        ]
        request = {
            "goal": goal,
            "window": {
                "title": observation.window.title,
                "bounds": observation.window.bounds.model_dump(),
                "dpi": observation.window.dpi,
            },
            "elements": allowed_elements,
            "feedback": feedback,
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "你是 Windows 桌面任务规划器，只能从提供的 UI Automation 元素中选择目标，"
                    "输出结构化 DesktopPlan。不要生成脚本、命令、任意坐标、文件删除、付款、"
                    "账户/系统设置操作、凭据输入或对外消息发送。"
                    "动作应尽量短且可验证；文本只写入用户目标明确要求的测试字段。"
                    "只能使用 click、double_click、type_text、select_option、hotkey、scroll、move、wait。"
                    "type_text/select_option 必须定位唯一 Edit/ComboBox 元素。"
                    "危险或不可逆步骤不要规划。"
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
                DesktopPlan,
                trace_id,
                chat_template_kwargs={"enable_thinking": False},
            )
        except ProviderError as exc:
            raise PlannerUnavailable("local_qwen_planning_failed") from exc
        if not isinstance(response, DesktopPlan):
            raise PlannerUnavailable("local_qwen_plan_invalid")
        response_sha256 = hashlib.sha256(
            json.dumps(
                response.model_dump(mode="json"),
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        return PlannerResult(
            plan=response,
            trace=PlannerTrace(
                model_id=self.model_id,
                trace_id=trace_id,
                duration_ms=round((perf_counter() - started) * 1000),
                request_sha256=request_sha256,
                response_sha256=response_sha256,
            ),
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
    ) -> PlannerResult:
        del goal, observation, feedback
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
