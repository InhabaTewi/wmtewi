import asyncio
from ipaddress import ip_address, ip_network
import os
import re
import socket
import ssl
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from packages.persistence.config import settings
from packages.providers.base import ProviderConfigurationError, ProviderUnavailableError
from packages.providers.external_openai import ExternalOpenAIProvider
from packages.schemas.model_routing import ModelInput, ProviderInput


OFFICIAL_ENDPOINTS = {
    "openai": {"https://api.openai.com/v1"},
    "gemini": {"https://generativelanguage.googleapis.com/v1beta/openai"},
    "deepseek": {"https://api.deepseek.com", "https://api.deepseek.com/v1"},
    "dashscope": {"https://dashscope.aliyuncs.com/compatible-mode/v1",
                  "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"},
    "compatible": set(),
}
PRIVATE_NETWORKS = tuple(ip_network(value) for value in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7",
))


def approved_endpoint(config: ProviderInput) -> str:
    endpoint = config.endpoint.rstrip("/")
    try:
        parts = urlsplit(endpoint)
        valid = (parts.scheme == "https" and parts.hostname and not parts.username and not parts.password
                 and parts.port in (None, 443) and not parts.query and not parts.fragment
                 and re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*", parts.path) is not None
                 and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::443)?", parts.netloc) is not None)
        if valid:
            try:
                ip_address(parts.hostname)
            except ValueError:
                pass
            else:
                valid = False
    except ValueError:
        valid = False
    allowed = (set(settings.external_model_internal_endpoints) if config.internal else
               OFFICIAL_ENDPOINTS[config.protocol] | set(settings.external_model_endpoints))
    if not valid or endpoint not in {item.rstrip("/") for item in allowed}:
        raise ProviderConfigurationError("模型地址未获部署方批准", diagnostic_code="endpoint_not_approved")
    return endpoint


async def resolve_endpoint(endpoint: str, *, internal: bool) -> str:
    hostname = urlsplit(endpoint).hostname
    if hostname is None:
        raise ProviderConfigurationError("无效模型地址")
    try:
        answers = await asyncio.get_running_loop().getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ProviderUnavailableError("无法解析模型服务地址", diagnostic_code="dns_failed") from exc
    addresses = list(dict.fromkeys(answer[4][0] for answer in answers))
    for value in addresses:
        address = ip_address(value)
        allowed = (address.is_global and not address.is_multicast) or (
            internal and any(address in network for network in PRIVATE_NETWORKS)
        )
        if not allowed:
            raise ProviderConfigurationError("目标地址不符合访问策略", diagnostic_code="endpoint_address_blocked")
    if not addresses:
        raise ProviderUnavailableError("无法解析模型服务地址", diagnostic_code="dns_empty")
    # The exact approved TLS origin is still used for SNI and the HTTP Host.
    return next((address for address in addresses if ":" not in address), addresses[0])


class PinnedTransport(httpx.AsyncHTTPTransport):
    def __init__(self, endpoint: str, address: str, ca_bundle: Path | None = None):
        context = ssl.create_default_context()
        if ca_bundle is not None:
            try:
                context.load_verify_locations(cafile=ca_bundle)
                context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
            except (OSError, ssl.SSLError) as exc:
                raise ProviderConfigurationError(
                    "模型服务 CA 文件不可用", diagnostic_code="ca_bundle_unavailable",
                ) from exc
        super().__init__(verify=context, trust_env=False)
        self.hostname = urlsplit(endpoint).hostname
        self.address = address

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != self.hostname:
            raise ProviderConfigurationError("模型请求目标已改变")
        request.extensions["sni_hostname"] = self.hostname
        request.url = request.url.copy_with(host=self.address)
        return await super().handle_async_request(request)


class ManagedOpenAIProvider(ExternalOpenAIProvider):
    def __init__(self, provider: ProviderInput, model: ModelInput, *, probe: bool = False):
        self.configuration = provider
        self.model = model
        endpoint = approved_endpoint(provider)
        key = os.environ.get(f"WMTEWI_EXTERNAL_KEY_{provider.secret_ref}")
        if not key:
            raise ProviderConfigurationError("未配置模型密钥", diagnostic_code="secret_unavailable")
        super().__init__(
            base_url=endpoint, api_key=key, model_id=model.remote_model,
            connect_timeout=provider.connect_timeout, read_timeout=provider.read_timeout,
            max_retries=provider.health_retries if probe else 0,
        )

    async def prepare(self) -> None:
        if self.transport is None:
            endpoint = approved_endpoint(self.configuration)
            address = await resolve_endpoint(endpoint, internal=self.configuration.internal)
            self.transport = PinnedTransport(endpoint, address, settings.external_model_ca_bundle)

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        await self.prepare()
        return await super()._request(method, path, **kwargs)

    def request_payload(
        self, messages: list[dict[str, str]], response_schema: type[BaseModel],
        chat_template_kwargs: dict[str, object],
    ) -> dict[str, object]:
        # Do not forward tools, local template options or unsupported schema parameters.
        payload: dict[str, object] = {
            "model": self.model_id, "messages": messages, "stream": False,
            self.model.token_parameter: self.model.max_output_tokens,
        }
        if self.model.response_format == "json_object":
            payload["response_format"] = {"type": "json_object"}
        if self.model.reasoning == "thinking_disabled":
            if self.configuration.protocol != "deepseek":
                raise ProviderConfigurationError("该协议不支持关闭思考模式", diagnostic_code="reasoning_unsupported")
            payload["thinking"] = {"type": "disabled"}
        elif self.model.reasoning == "effort_low":
            payload["reasoning_effort"] = "low"
        return payload
