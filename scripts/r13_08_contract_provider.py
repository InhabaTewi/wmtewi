import json
import os
import re
import ssl
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from uuid import uuid4


MODELS = (
    "contract-text",
    "contract-structured",
    "contract-no-usage",
    "contract-401",
    "contract-403",
    "contract-429",
    "contract-500",
    "contract-timeout",
    "contract-invalid-json",
    "contract-cancel",
    "contract-long-output",
    "contract-wrong-model",
)
CAPTURE_LOCK = Lock()
API_KEY = os.environ["CONTRACT_PROVIDER_API_KEY"]
CAPTURE_PATH = Path(os.environ["CONTRACT_PROVIDER_CAPTURE"])


def contract_reply(payload: dict, last_user: str, model: str) -> dict:
    response_format = payload.get("response_format")
    schema = response_format.get("json_schema", {}) if isinstance(response_format, dict) else {}
    system = next((message.get("content") for message in payload["messages"]
                   if isinstance(message, dict) and message.get("role") == "system"), None)
    reference = isinstance(schema, dict) and schema.get("name") == "AssistReference"
    if reference or (isinstance(system, str) and system.startswith("Analyze the user's question as a reference assistant.")):
        question = last_user.partition("</reference_data>\n\n")[2] if last_user.startswith("<reference_data>") else last_user
        expression = re.search(r"(?<![0-9])([0-9]{1,8})\s*(?:×|\*|乘以)\s*([0-9]{1,8})(?![0-9])",
                               question)
        if expression:
            left, right = map(int, expression.groups())
            analysis = f"CONTRACT analysis: {left} × {right} = {left * right}"
        else:
            analysis = f"CONTRACT analysis: {last_user}"
        return {"analysis": analysis, "uncertainty": []}
    return {"speech": "C" * 20_001 if model == "contract-long-output" else f"CONTRACT response: {last_user}"}


class Handler(BaseHTTPRequestHandler):
    server_version = "CONTRACT_PROVIDER"
    sys_version = ""

    def log_message(self, _format: str, *args: object) -> None:
        return

    def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if self.headers.get("Authorization") == f"Bearer {API_KEY}":
            return True
        self._send(401, b'{"error":{"message":"unauthorized"}}')
        return False

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._send(200, b'{"status":"ok","provider":"CONTRACT_PROVIDER"}')
            return
        if self.path != "/v1/models":
            self._send(404, b'{"error":{"message":"not found"}}')
            return
        if not self._authorized():
            return
        body = json.dumps({"data": [{"id": model, "object": "model"} for model in MODELS]}).encode()
        self._send(200, body)

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self._send(404, b'{"error":{"message":"not found"}}')
            return
        if not self._authorized():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 2_000_000:
                self._send(413, b'{"error":{"message":"invalid request size"}}')
                return
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list):
                raise ValueError("invalid payload")
        except (ValueError, json.JSONDecodeError):
            self._send(400, b'{"error":{"message":"invalid request"}}')
            return

        model = str(payload.get("model", ""))
        with CAPTURE_LOCK:
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(CAPTURE_PATH, flags, 0o600)
            with os.fdopen(descriptor, "a", encoding="utf-8") as capture:
                capture.write(json.dumps({"id": str(uuid4()), "model": model, "payload": payload}) + "\n")

        status_by_model = {
            "contract-401": 401,
            "contract-403": 403,
            "contract-429": 429,
            "contract-500": 500,
            "contract-wrong-model": 404,
        }
        if model in status_by_model:
            status = status_by_model[model]
            self._send(status, json.dumps({"error": {"message": "contract scenario"}}).encode())
            return
        if model in {"contract-timeout", "contract-cancel"}:
            time.sleep(5)
        if model == "contract-invalid-json":
            self._send(200, b"{invalid", "application/json")
            return

        last_user = next(
            (item["content"] for item in reversed(payload["messages"])
             if isinstance(item, dict) and item.get("role") == "user" and isinstance(item.get("content"), str)),
            "",
        )
        structured = contract_reply(payload, last_user, model)
        response_content = json.dumps(structured, ensure_ascii=False)
        result: dict[str, object] = {
            "id": f"chatcmpl-{uuid4()}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": response_content},
                         "finish_reason": "stop"}],
        }
        if model != "contract-no-usage":
            result["usage"] = {
                "prompt_tokens": 17,
                "completion_tokens": 9,
                "total_tokens": 26,
                "prompt_tokens_details": {"cached_tokens": 3},
            }
        self._send(200, json.dumps(result, ensure_ascii=False).encode())


def main() -> None:
    cert_path = os.environ["CONTRACT_PROVIDER_CERT"]
    key_path = os.environ["CONTRACT_PROVIDER_KEY"]
    server = ThreadingHTTPServer(("0.0.0.0", 443), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=cert_path, keyfile=key_path)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
