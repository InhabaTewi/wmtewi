import httpx
from pydantic import SecretStr

from packages.schemas.admin import AdminProviderDiagnosticRead


async def probe_cloud_provider(
    base_url: str | None,
    api_key: SecretStr | None,
    *,
    connect_timeout: float,
    read_timeout: float,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AdminProviderDiagnosticRead:
    if not base_url or not api_key or not api_key.get_secret_value():
        return AdminProviderDiagnosticRead(state="unavailable", category="configuration")
    timeout = httpx.Timeout(connect=connect_timeout, read=read_timeout, write=read_timeout, pool=connect_timeout)
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport, follow_redirects=False) as client:
            async with client.stream(
                "GET",
                f"{base_url.rstrip('/')}/models",
                headers={"Authorization": f"Bearer {api_key.get_secret_value()}"},
            ) as response:
                code = response.status_code
    except httpx.InvalidURL:
        return AdminProviderDiagnosticRead(state="unavailable", category="configuration")
    except httpx.TimeoutException:
        return AdminProviderDiagnosticRead(state="unavailable", category="timeout")
    except httpx.RequestError:
        return AdminProviderDiagnosticRead(state="unavailable", category="network")

    if 200 <= code < 300:
        return AdminProviderDiagnosticRead(state="healthy", category=None)
    if code == 404:
        return AdminProviderDiagnosticRead(state="degraded", category="unsupported")
    if code == 401:
        return AdminProviderDiagnosticRead(state="unavailable", category="authentication_401")
    if code == 403:
        return AdminProviderDiagnosticRead(state="unavailable", category="authorization_403")
    if code == 429:
        return AdminProviderDiagnosticRead(state="unavailable", category="rate_limit_429")
    if 500 <= code < 600:
        return AdminProviderDiagnosticRead(state="unavailable", category="upstream_5xx")
    return AdminProviderDiagnosticRead(state="unavailable", category="unexpected_response")
