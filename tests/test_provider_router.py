import pytest
from pydantic import BaseModel

from packages.providers.router import ProviderRouter


class Reply(BaseModel):
    text: str


class FakeProvider:
    def __init__(self, name: str, healthy: bool) -> None:
        self.name = name
        self.model_id = f"{name}-model"
        self.healthy = healthy

    async def health(self) -> bool:
        return self.healthy

    async def generate(self, messages, response_schema, trace_id):
        return response_schema(text=self.name)


class TemplateOptionsProvider(FakeProvider):
    async def generate_with_chat_template_kwargs(
        self, messages, response_schema, trace_id, *, chat_template_kwargs
    ):
        self.chat_template_kwargs = chat_template_kwargs
        return response_schema(text=self.name)


@pytest.mark.asyncio
async def test_unhealthy_local_routes_to_external_api() -> None:
    external = FakeProvider("api", healthy=True)
    local = FakeProvider("local", healthy=False)

    response, route = await ProviderRouter(
        external=external,
        local=local,
        mode="cloud",
    ).generate([], Reply, "trace")

    assert route.runtime_mode == "api"
    assert response.text == "api"


@pytest.mark.asyncio
async def test_healthy_local_routes_locally() -> None:
    external = FakeProvider("api", healthy=True)
    local = FakeProvider("local", healthy=True)

    response, route = await ProviderRouter(
        external=external,
        local=local,
        mode="prefer_local_with_cloud_fallback",
    ).generate([], Reply, "trace")

    assert route.runtime_mode == "local"
    assert response.text == "local"


@pytest.mark.asyncio
async def test_router_forwards_chat_template_options_only_to_capable_provider() -> None:
    provider = TemplateOptionsProvider("api", healthy=True)

    response, route = await ProviderRouter(external=provider, mode="cloud").generate(
        [],
        Reply,
        "trace",
        chat_template_kwargs={"enable_thinking": False},
    )

    assert response.text == "api"
    assert route.runtime_mode == "api"
    assert provider.chat_template_kwargs == {"enable_thinking": False}