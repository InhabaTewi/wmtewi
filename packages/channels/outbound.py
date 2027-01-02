from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import SecretStr


class QQOutboundError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class QQOutboundResult:
    enabled: bool
    status: str
    message_id: str | None = None


class QQOutboundSender(Protocol):
    async def send_private_text(
        self, user_id: str, text: str, *, reply_to_message_id: str | None = None,
    ) -> QQOutboundResult: ...

    async def send_group_text(
        self, group_id: str, text: str, *, mention_user_id: str | None = None,
        reply_to_message_id: str | None = None,
    ) -> QQOutboundResult: ...


class NoopQQOutboundSender:
    async def send_private_text(
        self, user_id: str, text: str, *, reply_to_message_id: str | None = None,
    ) -> QQOutboundResult:
        del user_id, text, reply_to_message_id
        return QQOutboundResult(enabled=False, status="noop")

    async def send_group_text(
        self, group_id: str, text: str, *, mention_user_id: str | None = None,
        reply_to_message_id: str | None = None,
    ) -> QQOutboundResult:
        del group_id, text, mention_user_id, reply_to_message_id
        return QQOutboundResult(enabled=False, status="noop")


class UnavailableQQOutboundSender:
    async def send_private_text(
        self, user_id: str, text: str, *, reply_to_message_id: str | None = None,
    ) -> QQOutboundResult:
        del user_id, text, reply_to_message_id
        raise QQOutboundError("not_configured")

    async def send_group_text(
        self, group_id: str, text: str, *, mention_user_id: str | None = None,
        reply_to_message_id: str | None = None,
    ) -> QQOutboundResult:
        del group_id, text, mention_user_id, reply_to_message_id
        raise QQOutboundError("not_configured")


class NapCatHttpQQOutboundSender:
    def __init__(
        self,
        *,
        base_url: str,
        access_token: SecretStr | str,
        timeout_seconds: float,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.access_token = access_token.get_secret_value() if isinstance(access_token, SecretStr) else access_token
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None

    async def send_private_text(
        self, user_id: str, text: str, *, reply_to_message_id: str | None = None,
    ) -> QQOutboundResult:
        return await self._send(
            "send_private_msg", {"user_id": user_id},
            text, reply_to_message_id=reply_to_message_id,
        )

    async def send_group_text(
        self, group_id: str, text: str, *, mention_user_id: str | None = None,
        reply_to_message_id: str | None = None,
    ) -> QQOutboundResult:
        return await self._send(
            "send_group_msg", {"group_id": group_id},
            text, mention_user_id=mention_user_id, reply_to_message_id=reply_to_message_id,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _send(
        self,
        path: str,
        payload: dict[str, str],
        text: str,
        *,
        mention_user_id: str | None = None,
        reply_to_message_id: str | None = None,
    ) -> QQOutboundResult:
        segments: list[dict[str, object]] = []
        if reply_to_message_id is not None:
            segments.append({"type": "reply", "data": {"id": reply_to_message_id}})
        if mention_user_id is not None:
            segments.append({"type": "at", "data": {"qq": mention_user_id}})
        segments.append({"type": "text", "data": {"text": text}})
        payload["message"] = segments
        try:
            response = await self._client.post(
                f"{self.base_url}/{path}",
                json=payload,
                headers={"Authorization": f"Bearer {self.access_token}"},
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise QQOutboundError("timeout") from exc
        except httpx.HTTPStatusError as exc:
            raise QQOutboundError(f"http_{exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise QQOutboundError("request_error") from exc
        try:
            result = response.json()
        except ValueError as exc:
            raise QQOutboundError("invalid_response") from exc
        if not isinstance(result, dict):
            raise QQOutboundError("invalid_response")
        if result.get("status") != "ok" or result.get("retcode") != 0:
            raise QQOutboundError("api_rejected")
        data = result.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("message_id"), (int, str)):
            raise QQOutboundError("invalid_response")
        return QQOutboundResult(enabled=True, status="sent", message_id=str(data["message_id"])[:64])