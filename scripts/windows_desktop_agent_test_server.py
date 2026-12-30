import hashlib
import json
import os
from uuid import uuid4

for key in (
    "WMTEWI_DESKTOP_QWEN_BASE_URL",
    "WMTEWI_DESKTOP_QWEN_MODEL_ID",
    "WMTEWI_DESKTOP_QWEN_API_KEY_FILE",
):
    os.environ.pop(key, None)

from apps.windows_desktop_agent.api import create_app
from apps.windows_desktop_agent.models import (
    ActionType,
    DesktopPlan,
    PlannedAction,
    ScreenObservation,
)
from apps.windows_desktop_agent.planner import PlannerResult, PlannerTrace, PlannerUnavailable
from apps.windows_desktop_agent.service import AuditTraceStore, DesktopAgentService
from apps.windows_desktop_agent.windows import WindowsDesktop


class IsolatedFormPlanner:
    model_id = "deterministic-test-fixture-not-a-model"
    planner_type = "deterministic_fixture"

    async def plan(
        self,
        goal: str,
        observation: ScreenObservation,
        *,
        feedback: str | None = None,
    ) -> PlannerResult:
        del feedback
        expected_goal = "Fill the isolated test form with a synthetic label and select Friendly."
        if goal != expected_goal:
            raise PlannerUnavailable("fixture_goal_not_supported")
        controls = {
            item.automation_id: item.control_type
            for item in observation.elements
        }
        required = {
            "displayName": "Edit",
            "responseMode": "ComboBox",
            "testSubmit": "Button",
            "resultStatus": "Text",
        }
        if any(controls.get(name) != control_type for name, control_type in required.items()):
            raise PlannerUnavailable("isolated_form_controls_not_found")
        plan = DesktopPlan(
            summary="填写隔离测试表单并核验提交状态",
            steps=[
                PlannedAction(
                    action=ActionType.TYPE_TEXT,
                    automation_id="displayName",
                    control_type="Edit",
                    text="Synthetic Desktop Agent Check",
                    rationale="在专用测试文本框中写入合成值",
                ),
                PlannedAction(
                    action=ActionType.SELECT_OPTION,
                    automation_id="responseMode",
                    control_type="ComboBox",
                    text="Friendly",
                    rationale="选择隔离表单中的 Friendly 选项",
                ),
                PlannedAction(
                    action=ActionType.CLICK,
                    automation_id="testSubmit",
                    control_type="Button",
                    expected_element_id="resultStatus",
                    rationale="提交仅修改本地测试窗体状态的按钮",
                ),
            ],
        )
        request_sha256 = hashlib.sha256(
            json.dumps(
                {"goal": goal, "state": observation.state_fingerprint},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        response_sha256 = hashlib.sha256(
            json.dumps(
                plan.model_dump(mode="json"),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        return PlannerResult(
            plan=plan,
            trace=PlannerTrace(
                model_id=self.model_id,
                trace_id=str(uuid4()),
                duration_ms=0,
                request_sha256=request_sha256,
                response_sha256=response_sha256,
            ),
        )

    async def aclose(self) -> None:
        return None


def main() -> None:
    if os.environ.get("WMTEWI_DESKTOP_TEST_FIXTURE") != "1":
        raise SystemExit("Set WMTEWI_DESKTOP_TEST_FIXTURE=1 to run this isolated test server.")
    desktop = WindowsDesktop()
    planner = IsolatedFormPlanner()
    trace_store = AuditTraceStore()
    service = DesktopAgentService(desktop, planner, trace_store=trace_store)
    test_origin = os.environ.get(
        "WMTEWI_DESKTOP_TEST_ORIGIN",
        "http://127.0.0.1:5173",
    )
    app = create_app(
        service,
        allowed_origins=[test_origin],
    )
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8765,
        log_level="warning",
        access_log=False,
    )


if __name__ == "__main__":
    main()
