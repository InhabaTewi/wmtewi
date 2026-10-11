from fastapi import Depends, FastAPI, Header, HTTPException, Response

from apps.qq_broker.service import BrokerAuthenticator, BrokerSettings, NapCatController


def create_app(controller: NapCatController | None = None, authenticator: BrokerAuthenticator | None = None) -> FastAPI:
    settings = BrokerSettings.from_environment() if controller is None or authenticator is None else None
    controller = controller or NapCatController(settings)
    authenticator = authenticator or BrokerAuthenticator(settings.token_file)
    app = FastAPI(title="Inaba QQ Login Broker", docs_url=None, redoc_url=None, openapi_url=None)

    def require_broker_token(x_inaba_broker_token: str | None = Header(default=None)) -> None:
        if not authenticator.valid(x_inaba_broker_token):
            raise HTTPException(status_code=401, detail="Unauthorized")

    @app.get("/health")
    def health(_: None = Depends(require_broker_token)) -> dict[str, object]:
        return controller.health()

    @app.get("/qq/status")
    def status(_: None = Depends(require_broker_token)) -> dict[str, object]:
        return controller.status()

    @app.get("/qq/webui/token")
    def webui_token(_: None = Depends(require_broker_token)) -> dict[str, str]:
        token = controller.webui_token()
        if token is None:
            raise HTTPException(status_code=404, detail="WebUI unavailable")
        return {"token": token}

    @app.post("/qq/runtime/start")
    def start(_: None = Depends(require_broker_token)) -> dict[str, object]:
        return controller.start()

    @app.post("/qq/runtime/stop")
    def stop(_: None = Depends(require_broker_token)) -> dict[str, object]:
        return controller.stop()

    @app.post("/qq/login/prepare")
    def prepare(_: None = Depends(require_broker_token)) -> dict[str, object]:
        return controller.prepare()

    @app.get("/qq/login/qr")
    def qr(_: None = Depends(require_broker_token)) -> Response:
        controller.status()
        image = controller.qr_image()
        if image is None:
            raise HTTPException(status_code=404, detail="QR unavailable")
        return Response(image, media_type="image/png", headers={"Cache-Control": "no-store, private"})

    @app.get("/qq/login/status")
    def login_status(_: None = Depends(require_broker_token)) -> dict[str, object]:
        return controller.status()

    @app.post("/qq/login/cancel")
    def cancel(_: None = Depends(require_broker_token)) -> dict[str, object]:
        return controller.cancel()

    @app.post("/qq/message/test-send")
    def test_send(_: None = Depends(require_broker_token)) -> dict[str, object]:
        return controller.test_send()

    return app


app = create_app()