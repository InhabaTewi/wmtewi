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


class QQOutboundSender(Protocol):
    async def send_private_text(self, user_id: str, text: str) -> QQOutboundResult: ...

    async def send_group_text(self, group_id: str, text: str) -> QQOutboundResult: ...


class NoopQQOutboundSender:
    async def send_private_text(self, user_id: str, text: str) -> QQOutboundResult:
        del user_id, text
        return QQOutboundResult(enabled=False, status="noop")

    async def send_group_text(self, group_id: str, text: str) -> QQOutboundResult:
        del group_id, text
        return QQOutboundResult(enabled=False, status="noop")


class UnavailableQQOutboundSender:
    async def send_private_text(self, user_id: str, text: str) -> QQOutboundResult:
        del user_id, text
        raise QQOutboundError("not_configured")

    async def send_group_text(self, group_id: str, text: str) -> QQOutboundResult:
        del group_id, text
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

    async def send_private_text(self, user_id: str, text: str) -> QQOutboundResult:
        return await self._send("send_private_msg", {"user_id": user_id, "message": text})

    async def send_group_text(self, group_id: str, text: str) -> QQOutboundResult:
        return await self._send("send_group_msg", {"group_id": group_id, "message": text})

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _send(self, path: str, payload: dict[str, str]) -> QQOutboundResult:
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
        return QQOutboundResult(enabled=True, status="sent")