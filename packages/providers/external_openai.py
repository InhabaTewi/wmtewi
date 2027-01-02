import hashlib
import json
import random
import re
from asyncio import sleep
from typing import Any

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from packages.providers.base import (
    ProviderAuthenticationError,
    ProviderConfigurationError,
    ProviderError,
    ProviderHealth,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from packages.providers.model_health import model_listing_health


SAFE_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")

class ExternalOpenAIProvider:
    name = "external-openai"

    def __init__(
        self,
        *,
        base_url: str | None,
        api_key: SecretStr | str | None,
        model_id: str,
        connect_timeout: float = 10.0,
        read_timeout: float = 60.0,
        max_retries: int = 1,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
        retry_base_delay: float = 0.1,
    ) -> None:
        self.base_url = base_url.rstrip("/") if base_url else None
        self.api_key = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        self.model_id = model_id
        self.timeout = httpx.Timeout(connect=connect_timeout, read=read_timeout, write=read_timeout, pool=connect_timeout)
        self.transport = transport
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self._client = client
        self._owns_client = client is None

    def _require_configuration(self) -> None:
        if self.base_url is None or self.api_key is None:
            raise ProviderConfigurationError("External LLM provider is not configured")

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout, transport=self.transport)
        return self._client

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()

    @staticmethod
    def _error_for_status(response: httpx.Response) -> ProviderError:
        status_code = response.status_code
        metadata = ExternalOpenAIProvider._response_metadata(response)
        if status_code in {401, 403}:
            return ProviderAuthenticationError(
                "External LLM provider authentication failed",
                http_status=status_code,
                diagnostic_code="http_status",
                response_metadata=metadata,
            )
        if status_code == 402:
            return ProviderConfigurationError(
                "External LLM provider cannot process payment", http_status=status_code,
                diagnostic_code="payment_required", response_metadata=metadata,
            )
        if status_code == 429:
            return ProviderRateLimitError(
                "External LLM provider rate limit exceeded",
                http_status=status_code,
                diagnostic_code="http_status",
                response_metadata=metadata,
            )
        if status_code in {408, 504}:
            return ProviderTimeoutError(
                "External LLM provider request timed out",
                http_status=status_code,
                diagnostic_code="http_status",
                response_metadata=metadata,
            )
        if status_code in {500, 502, 503}:
            return ProviderUnavailableError(
                "External LLM provider is unavailable",
                http_status=status_code,
                diagnostic_code="http_status",
                response_metadata=metadata,
            )
        return ProviderResponseError(
            f"External LLM provider returned HTTP {status_code}",
            http_status=status_code,
            diagnostic_code="http_status",
            response_metadata=metadata,
        )

    @staticmethod
    def _response_metadata(
        response: httpx.Response,
        body: Any | None = None,
    ) -> dict[str, int | str | bool]:
        metadata: dict[str, int | str | bool] = {
            "response_sha256": hashlib.sha256(response.content).hexdigest(),
        }
        for header in ("x-request-id", "request-id", "x-ds-trace-id"):
            value = response.headers.get(header)
            if value and SAFE_IDENTIFIER.fullmatch(value):
                metadata["provider_request_id"] = value
                break
        if body is None:
            try:
                body = response.json()
            except (TypeError, ValueError):
                return metadata
        if not isinstance(body, dict):
            return metadata
        for field, name in (("model", "response_model"), ("id", "response_id")):
            value = body.get(field)
            if isinstance(value, str) and SAFE_IDENTIFIER.fullmatch(value):
                metadata[name] = value
        usage = body.get("usage")
        if isinstance(usage, dict):
            for name in ("prompt_tokens", "completion_tokens", "total_tokens", "prompt_cache_hit_tokens"):
                value = usage.get(name)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    metadata[name] = value
            details = usage.get("prompt_tokens_details")
            if isinstance(details, dict) and type(details.get("cached_tokens")) is int and details["cached_tokens"] >= 0:
                metadata["prompt_cache_hit_tokens"] = details["cached_tokens"]
            completion = usage.get("completion_tokens_details")
            if (isinstance(completion, dict) and type(completion.get("reasoning_tokens")) is int
                    and completion["reasoning_tokens"] >= 0):
                metadata["reasoning_tokens"] = completion["reasoning_tokens"]
        choices = body.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            finish_reason = choices[0].get("finish_reason")
            if isinstance(finish_reason, str):
                normalized_reason = (
                    finish_reason
                    if finish_reason in {"stop", "length", "tool_calls", "function_call"}
                    else "other"
                )
                metadata["finish_reason"] = normalized_reason
                metadata["truncated"] = normalized_reason == "length"
        return metadata

    async def _request(
        self, method: str, path: str, *, allowed_statuses: set[int] | None = None, **kwargs
    ) -> httpx.Response:
        self._require_configuration()
        retries = 0
        while True:
            try:
                response = await self._get_client().request(method, f"{self.base_url}{path}", **kwargs)
            except httpx.TimeoutException as exc:
                raise ProviderTimeoutError(
                    "External LLM provider request timed out",
                    diagnostic_code="request_timeout",
                ) from exc
            except httpx.RequestError as exc:
                error = ProviderUnavailableError(
                    "External LLM provider network request failed",
                    diagnostic_code="network_request_failed",
                )
                retryable = True
            else:
                if response.is_success or response.status_code in (allowed_statuses or set()):
                    return response
                error = self._error_for_status(response)
                retryable = response.status_code in {429, 502, 503, 504}
            if not retryable or retries >= self.max_retries:
                raise error
            await sleep(self.retry_base_delay * (2**retries) + random.uniform(0, self.retry_base_delay))
            retries += 1

    async def health(self) -> bool:
        return (await self.health_status()).is_healthy

    async def health_status(self) -> ProviderHealth:
        try:
            response = await self._request(
                "GET",
                "/models",
                allowed_statuses={404},
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
        except ProviderConfigurationError:
            return ProviderHealth("unavailable", "not configured")
        except ProviderAuthenticationError:
            return ProviderHealth("unavailable", "authentication failed")
        except ProviderUnavailableError:
            return ProviderHealth("unavailable", "endpoint unavailable")
        return model_listing_health(response, self.model_id)

    async def generate(
        self,
        messages: list[dict[str, str]],
        response_schema: type[BaseModel],
        trace_id: str,
    ) -> BaseModel:
        return await self.generate_with_chat_template_kwargs(
            messages,
            response_schema,
            trace_id,
            chat_template_kwargs={},
        )

    async def generate_with_chat_template_kwargs(
        self,
        messages: list[dict[str, str]],
        response_schema: type[BaseModel],
        trace_id: str,
        *,
        chat_template_kwargs: dict[str, object],
    ) -> BaseModel:
        result, _ = await self.generate_with_chat_template_diagnostics(
            messages,
            response_schema,
            trace_id,
            chat_template_kwargs=chat_template_kwargs,
        )
        return result

    def request_payload(
        self, messages: list[dict[str, str]], response_schema: type[BaseModel],
        chat_template_kwargs: dict[str, object],
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "model": self.model_id,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": response_schema.__name__,
                    "schema": response_schema.model_json_schema(),
                },
            },
        }
        if chat_template_kwargs:
            payload["chat_template_kwargs"] = chat_template_kwargs
        return payload

    async def generate_with_chat_template_diagnostics(
        self,
        messages: list[dict[str, str]],
        response_schema: type[BaseModel],
        trace_id: str,
        *,
        chat_template_kwargs: dict[str, object],
    ) -> tuple[BaseModel, dict[str, int | str | bool]]:
        self._require_configuration()
        headers = {"Authorization": f"Bearer {self.api_key}", "X-Trace-ID": trace_id}
        response = await self._request("POST", "/chat/completions", headers=headers,
                                       json=self.request_payload(messages, response_schema, chat_template_kwargs))
        try:
            body = response.json()
        except (TypeError, ValueError) as exc:
            raise ProviderResponseError(
                "External LLM provider returned invalid JSON",
                http_status=response.status_code,
                diagnostic_code="invalid_json",
                response_metadata=self._response_metadata(response),
            ) from exc
        metadata = self._response_metadata(response, body)
        try:
            content = body["choices"][0]["message"]["content"]
        except (IndexError, KeyError, TypeError) as exc:
            raise ProviderResponseError(
                "External LLM provider returned an invalid response shape",
                http_status=response.status_code,
                diagnostic_code="invalid_response_shape",
                response_metadata=metadata,
            ) from exc
        try:
            structured_output = json.loads(content)
        except (TypeError, ValueError) as exc:
            raise ProviderResponseError(
                "External LLM provider returned invalid structured JSON",
                http_status=response.status_code,
                diagnostic_code="invalid_structured_json",
                response_metadata=metadata,
            ) from exc
        try:
            result = response_schema.model_validate(structured_output)
        except ValidationError as exc:
            raise ProviderResponseError(
                "External LLM provider returned an invalid structured schema",
                http_status=response.status_code,
                diagnostic_code="invalid_structured_schema",
                response_metadata=metadata,
            ) from exc
        return result, metadata