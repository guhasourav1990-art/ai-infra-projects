"""One test per "done when" line in projects/02-llm-gateway.md, plus the edges around each."""

import pytest
from conftest import auth, chat

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


# Phase 1: pass-through with identity --------------------------------------------------------


async def test_team_token_works_and_client_holds_no_provider_key(gateway, mocks, monkeypatch):
    monkeypatch.setenv("PRIMARY_KEY", "provider-secret")
    client, _ = gateway
    r = await client.post("/v1/chat/completions", json=chat(), headers=auth("payments"))
    assert r.status_code == 200
    body = r.json()
    assert body["model"] == "chat-small"  # gateway name, not the provider's
    assert body["choices"][0]["message"]["content"].startswith("[primary]")
    assert r.headers["X-Gateway-Provider"] == "primary"


async def test_missing_or_wrong_token_is_401(gateway):
    client, _ = gateway
    assert (await client.post("/v1/chat/completions", json=chat())).status_code == 401
    r = await client.post("/v1/chat/completions", json=chat(), headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_token"


async def test_models_lists_only_what_the_team_may_use(gateway):
    client, _ = gateway
    r = await client.get("/v1/models", headers=auth("search"))
    assert [m["id"] for m in r.json()["data"]] == ["chat-small"]


# Phase 2: count and attribute ---------------------------------------------------------------


async def test_tokens_and_cost_are_attributed_to_the_team(gateway):
    client, _ = gateway
    await client.post("/v1/chat/completions", json=chat(text="x" * 400), headers=auth("payments"))
    usage = (await client.get("/v1/usage", headers=auth("payments"))).json()
    small = usage["by_model"]["chat-small"]
    assert small["requests"] == 1 and small["input_tokens"] == 100
    assert small["cost_usd"] > 0
    assert usage["spent_tokens_today"] == small["input_tokens"] + small["output_tokens"]
    # The other team sees none of it.
    assert (await client.get("/v1/usage", headers=auth("search"))).json()["by_model"] == {}


async def test_metrics_expose_per_team_series(gateway):
    client, _ = gateway
    await client.post("/v1/chat/completions", json=chat(), headers=auth("payments"))
    text = (await client.get("/metrics")).text
    assert 'gateway_requests_total{model="chat-small",outcome="ok",provider="primary",team="payments"} 1.0' in text
    assert "gateway_cost_usd_total" in text and "gateway_overhead_seconds_bucket" in text


# Phase 3: limits -----------------------------------------------------------------------------


async def test_runaway_loop_is_rate_limited_with_retry_after(gateway):
    client, _ = gateway  # search: 2 requests per minute
    codes = [
        (await client.post("/v1/chat/completions", json=chat(text=f"q{i}"), headers=auth("search"))).status_code
        for i in range(3)
    ]
    assert codes == [200, 200, 429]
    r = await client.post("/v1/chat/completions", json=chat(), headers=auth("search"))
    assert r.json()["error"]["code"] == "rate_limited" and int(r.headers["Retry-After"]) >= 1


async def test_daily_token_budget_stops_large_requests(gateway):
    client, _ = gateway  # search: 5,000 tokens per day
    r = await client.post("/v1/chat/completions", json=chat(text="y" * 20_000), headers=auth("search"))
    assert r.status_code == 429 and r.json()["error"]["code"] == "budget_exhausted"


# Phase 4: fallback ---------------------------------------------------------------------------


async def test_killing_primary_moves_traffic_to_backup(gateway, mocks):
    client, app = gateway
    mocks["primary"].state.fail = True
    r = await client.post("/v1/chat/completions", json=chat(), headers=auth("payments"))
    assert r.status_code == 200 and r.headers["X-Gateway-Provider"] == "backup"
    assert "gateway_failovers_total" in (await client.get("/metrics")).text


async def test_circuit_opens_so_dead_primary_is_skipped(gateway, mocks):
    client, app = gateway  # threshold 2
    mocks["primary"].state.fail = True
    for i in range(2):
        await client.post("/v1/chat/completions", json=chat(text=f"a{i}"), headers=auth("payments"))
    calls_before = mocks["primary"].state.calls
    await client.post("/v1/chat/completions", json=chat(text="after"), headers=auth("payments"))
    assert mocks["primary"].state.calls == calls_before  # not even tried
    assert app.state.circuits.is_open("primary")


async def test_all_routes_down_is_502_with_attempts(gateway, mocks):
    client, _ = gateway
    mocks["primary"].state.fail = mocks["backup"].state.fail = True
    r = await client.post("/v1/chat/completions", json=chat(), headers=auth("payments"))
    assert r.status_code == 502
    assert "primary: HTTP 503" in r.json()["error"]["message"]


async def test_readyz_degrades_when_every_circuit_is_open(gateway, mocks):
    client, _ = gateway
    mocks["primary"].state.fail = mocks["backup"].state.fail = True
    for i in range(2):
        await client.post("/v1/chat/completions", json=chat(text=f"b{i}"), headers=auth("payments"))
    assert (await client.get("/readyz")).status_code == 503
    assert (await client.get("/livez")).status_code == 200


# Phase 5: cache ------------------------------------------------------------------------------


async def test_repeated_deterministic_prompt_skips_the_provider(gateway, mocks):
    client, _ = gateway
    req = chat(text="same question", temperature=0)
    first = await client.post("/v1/chat/completions", json=req, headers=auth("payments"))
    second = await client.post("/v1/chat/completions", json=req, headers=auth("payments"))
    assert first.headers["X-Gateway-Cache"] == "miss" and second.headers["X-Gateway-Cache"] == "hit"
    assert mocks["primary"].state.calls == 1
    assert second.json()["choices"] == first.json()["choices"]


async def test_cache_is_per_team_and_skips_sampled_calls(gateway, mocks):
    client, _ = gateway
    await client.post("/v1/chat/completions", json=chat(text="q", temperature=0), headers=auth("payments"))
    await client.post("/v1/chat/completions", json=chat(text="q", temperature=0), headers=auth("search"))
    await client.post("/v1/chat/completions", json=chat(text="q", temperature=0.7), headers=auth("payments"))
    assert mocks["primary"].state.calls == 3


# Phase 6: policy -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "secret",
    [
        "AKIAIOSFODNN7EXAMPLE",
        "-----BEGIN RSA PRIVATE KEY-----",
        "ghp_" + "a" * 36,
        "sk-" + "b" * 32,
    ],
)
async def test_prompt_with_a_fake_secret_never_leaves(gateway, mocks, secret):
    client, _ = gateway
    r = await client.post("/v1/chat/completions", json=chat(text=f"debug this: {secret}"), headers=auth("payments"))
    assert r.status_code == 400 and r.json()["error"]["code"] == "secret_detected"
    assert mocks["primary"].state.calls == 0 and mocks["backup"].state.calls == 0


async def test_team_cannot_use_a_model_outside_its_allow_list(gateway, mocks):
    client, _ = gateway
    r = await client.post("/v1/chat/completions", json=chat(model="chat-large"), headers=auth("search"))
    assert r.status_code == 403 and mocks["primary"].state.calls == 0


async def test_unknown_model_and_streaming_are_refused_clearly(gateway):
    client, _ = gateway
    r = await client.post("/v1/chat/completions", json=chat(model="gpt-unknown"), headers=auth("payments"))
    assert r.status_code == 404
    r = await client.post("/v1/chat/completions", json=chat(stream=True), headers=auth("payments"))
    assert r.status_code == 400 and r.json()["error"]["code"] == "stream_not_supported"
