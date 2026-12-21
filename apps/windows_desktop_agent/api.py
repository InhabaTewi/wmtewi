import ipaddress
import os

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from apps.windows_desktop_agent.models import (
    TaskApprovalRequest,
    TaskCorrectionRequest,
    TaskCreateRequest,
)
from apps.windows_desktop_agent.planner import (
    LocalQwenPlanner,
    PlannerUnavailable,
    UnavailablePlanner,
)
from apps.windows_desktop_agent.service import DesktopAgentError, DesktopAgentService, TaskPlanner
from apps.windows_desktop_agent.windows import DesktopAdapterError, WindowsDesktop


class ResumeRequest(BaseModel):
    reauthorize_control: bool = False


def create_app(
    service: DesktopAgentService | None = None,
    *,
    allowed_origins: list[str] | None = None,
) -> FastAPI:
    if service is None:
        desktop = WindowsDesktop()
        try:
            planner: TaskPlanner = LocalQwenPlanner.from_environment()
        except PlannerUnavailable:
            planner = UnavailablePlanner()
        service = DesktopAgentService(desktop, planner)
    origins = allowed_origins or [
        item.strip()
        for item in os.environ.get(
            "WMTEWI_DESKTOP_ALLOWED_ORIGINS",
            "http://127.0.0.1:5173,http://localhost:5173",
        ).split(",")
        if item.strip()
    ]
    app = FastAPI(title="WMTEWI Local Desktop Agent", docs_url=None, redoc_url=None)
    app.state.desktop_service = service
    app.state.allowed_origins = origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-WMTEWI-Desktop-Action"],
    )

    @app.middleware("http")
    async def restrict_local_origin(request: Request, call_next):
        client_host = request.client.host if request.client is not None else ""
        try:
            client_is_loopback = ipaddress.ip_address(client_host).is_loopback
        except ValueError:
            client_is_loopback = client_host == "testclient"
        host = request.headers.get("host", "").split(":")[0].strip("[]").lower()
        origin = request.headers.get("origin")
        if not client_is_loopback or host not in {"127.0.0.1", "localhost", "::1"}:
            return Response(status_code=403)
        if origin is not None and origin not in origins:
            return Response(status_code=403)
        if request.method == "OPTIONS":
            return await call_next(request)
        if request.method not in {"GET", "HEAD"} and request.headers.get(
            "x-wmtewi-desktop-action"
        ) != "user-initiated":
            return Response(status_code=403)
        return await call_next(request)

    @app.get("/desktop-agent/health")
    def health() -> dict[str, object]:
        planner_ready = service.planner.model_id != "not_configured"
        return {
            "status": "ok",
            "planner_ready": planner_ready,
            "model_id": service.planner.model_id,
            "planner_type": service.planner.planner_type,
            "screen_perception": "uia_structured_only",
            "outbound_actions": "disabled",
        }

    @app.get("/desktop-agent/windows")
    async def list_windows() -> list[object]:
        try:
            return await service.list_windows()
        except (DesktopAdapterError, OSError) as exc:
            raise HTTPException(status_code=503, detail="desktop_observation_unavailable") from exc

    @app.post("/desktop-agent/sessions")
    async def create_session(body: TaskCreateRequest):
        try:
            return await service.create_task(body)
        except DesktopAgentError as exc:
            code = 403 if "authorization" in exc.code else 409 if exc.code in {
                "observe_mode_cannot_authorize_control",
                "autonomous_mode_unavailable",
            } else 503
            raise HTTPException(status_code=code, detail=exc.code) from exc
        except PlannerUnavailable as exc:
            raise HTTPException(status_code=503, detail=exc.code) from exc
        except (DesktopAdapterError, OSError) as exc:
            raise HTTPException(status_code=503, detail="desktop_task_start_failed") from exc

    @app.get("/desktop-agent/sessions/{task_id}")
    def get_session(task_id: str):
        try:
            return service.get_task(task_id)
        except DesktopAgentError as exc:
            raise HTTPException(status_code=404, detail=exc.code) from exc

    @app.get("/desktop-agent/sessions/{task_id}/observation")
    async def get_observation(task_id: str):
        try:
            return await service.get_observation(task_id)
        except DesktopAgentError as exc:
            raise HTTPException(status_code=404, detail=exc.code) from exc
        except (DesktopAdapterError, OSError) as exc:
            raise HTTPException(status_code=409, detail="desktop_observation_failed") from exc

    @app.get("/desktop-agent/sessions/{task_id}/screenshot")
    async def get_screenshot(task_id: str):
        try:
            content = await service.screenshot(task_id)
            return Response(content=content, media_type="image/png")
        except DesktopAgentError as exc:
            raise HTTPException(status_code=404, detail=exc.code) from exc
        except (DesktopAdapterError, OSError) as exc:
            raise HTTPException(status_code=409, detail="desktop_screenshot_unavailable") from exc

    @app.post("/desktop-agent/sessions/{task_id}/correct-goal")
    async def correct_goal(task_id: str, body: TaskCorrectionRequest):
        try:
            return await service.correct_goal(task_id, body)
        except DesktopAgentError as exc:
            code = 403 if "authorization" in exc.code else 409 if "task_not_running" in exc.code else 400
            raise HTTPException(status_code=code, detail=exc.code) from exc
        except (DesktopAdapterError, PlannerUnavailable, OSError) as exc:
            raise HTTPException(status_code=503, detail="desktop_goal_correction_failed") from exc

    @app.post("/desktop-agent/sessions/{task_id}/approve")
    async def approve(task_id: str, body: TaskApprovalRequest):
        try:
            return service.approve(task_id, body)
        except DesktopAgentError as exc:
            raise HTTPException(status_code=409, detail=exc.code) from exc

    @app.post("/desktop-agent/sessions/{task_id}/pause")
    async def pause(task_id: str):
        try:
            return service.pause(task_id)
        except DesktopAgentError as exc:
            raise HTTPException(status_code=409, detail=exc.code) from exc

    @app.post("/desktop-agent/sessions/{task_id}/resume")
    async def resume(task_id: str, body: ResumeRequest):
        try:
            return await service.resume(task_id, reauthorize_control=body.reauthorize_control)
        except DesktopAgentError as exc:
            raise HTTPException(status_code=409, detail=exc.code) from exc
        except (DesktopAdapterError, PlannerUnavailable, OSError) as exc:
            raise HTTPException(status_code=409, detail="desktop_resume_failed") from exc

    @app.post("/desktop-agent/sessions/{task_id}/takeover")
    async def take_over(task_id: str):
        try:
            return service.take_over(task_id)
        except DesktopAgentError as exc:
            raise HTTPException(status_code=409, detail=exc.code) from exc

    @app.post("/desktop-agent/sessions/{task_id}/stop")
    async def stop(task_id: str):
        try:
            return service.stop(task_id)
        except DesktopAgentError as exc:
            raise HTTPException(status_code=404, detail=exc.code) from exc

    @app.post("/desktop-agent/sessions/{task_id}/emergency-stop")
    async def emergency_stop(task_id: str):
        try:
            return service.stop(task_id, emergency=True)
        except DesktopAgentError as exc:
            raise HTTPException(status_code=404, detail=exc.code) from exc

    @app.on_event("shutdown")
    async def close_service() -> None:
        await service.shutdown()

    return app


app = create_app()
