import httpx
import pytest

from llm_gateway.app import create_app
from llm_gateway.config import Settings, hash_token
from llm_gateway.mock_provider import create_mock

TOKENS = {"payments": "tok-payments", "search": "tok-search"}


class HostDispatch(httpx.AsyncBaseTransport):
    """Send each request to the in-process ASGI app registered for its host. No network."""

    def __init__(self, apps: dict):
        self.transports = {h: httpx.ASGITransport(app=a) for h, a in apps.items()}

    async def handle_async_request(self, request):
        transport = self.transports.get(request.url.host)
        if transport is None:
            raise httpx.ConnectError(f"no route to {request.url.host}", request=request)
        return await transport.handle_async_request(request)


def make_settings(**overrides) -> Settings:
    base = {
        "teams": [
            {
                "name": "payments",
                "token_sha256": hash_token(TOKENS["payments"]),
                "allowed_models": ["chat-small", "chat-large"],
                "requests_per_minute": 60,
                "daily_token_budget": 100_000,
            },
            {
                "name": "search",
                "token_sha256": hash_token(TOKENS["search"]),
                "allowed_models": ["chat-small"],
                "requests_per_minute": 2,
                "daily_token_budget": 5_000,
            },
        ],
        "providers": [
            {"name": "primary", "base_url": "http://primary/v1", "api_key_env": "PRIMARY_KEY"},
            {"name": "backup", "base_url": "http://backup/v1"},
        ],
        "models": [
            {
                "name": "chat-small",
                "usd_per_1k_input": 0.5,
                "usd_per_1k_output": 1.5,
                "routes": [
                    {"provider": "primary", "upstream_model": "small-v1"},
                    {"provider": "backup", "upstream_model": "small-v1-backup"},
                ],
            },
            {"name": "chat-large", "routes": [{"provider": "primary", "upstream_model": "large-v1"}]},
        ],
        "breaker": {"failure_threshold": 2, "cooldown_seconds": 60},
    }
    base.update(overrides)
    return Settings.model_validate(base)


@pytest.fixture
def mocks():
    return {"primary": create_mock("primary"), "backup": create_mock("backup")}


@pytest.fixture
def gateway(mocks):
    settings = make_settings()
    upstream = httpx.AsyncClient(transport=HostDispatch(mocks))
    app = create_app(settings, client=upstream)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway"), app


def auth(team: str) -> dict:
    return {"Authorization": f"Bearer {TOKENS[team]}"}


def chat(model="chat-small", text="hello", **extra) -> dict:
    return {"model": model, "messages": [{"role": "user", "content": text}], **extra}
