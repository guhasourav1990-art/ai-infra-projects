# llm-gateway

**One front door for every model.** Teams call one OpenAI-compatible endpoint with their own token. The gateway decides whether they may, which provider serves them, what it cost, and what happens when a provider is down.

This is the built version of [guide 02](../projects/02-llm-gateway.md) (phases 1 to 6) and of [system design 03](https://github.com/guhasourav1990-art/system-design/blob/main/03-llm-inference-gateway.md).

## Verified status

| Claim | Evidence | Status |
|---|---|---|
| Phase 1: a team token works; the client never holds a provider key | `tests/test_gateway.py`, phase 1 tests | ✅ runs locally, ran in CI |
| Phase 2: tokens and cost attributed per team and model | `/v1/usage`, `gateway_tokens_total`, `gateway_cost_usd_total` | ✅ runs locally, ran in CI |
| Phase 3: a runaway loop is stopped (rate limit with `Retry-After`; daily token budget) | phase 3 tests | ✅ runs locally, ran in CI |
| Phase 4: killing the primary provider moves traffic to the backup; a dead provider is skipped by a circuit breaker | phase 4 tests, and a manual run: primary process killed, next call served by `backup` | ✅ runs locally |
| Phase 5: a repeated deterministic prompt is answered without a provider call, per team | phase 5 tests | ✅ runs locally, ran in CI |
| Phase 6: a prompt containing a fake credential never leaves; per-team model allow-list | phase 6 tests (4 credential shapes) | ✅ runs locally, ran in CI |
| Gateway overhead under 20 ms at p95 | `bench/overhead.py`, see [Measured](#measured) | ✅ measured once, on one machine |
| Phase 7: serve the same call from a self-hosted model | `scripts/phase7.sh` (Ollama + `llama3.2:1b`) and `bench/real_model.py` | 🎯 runner written and tested against a streaming mock; not yet run on a real model |
| Streaming responses | none | 🎯 not built: refused with a clear error |
| Several replicas sharing limits and budgets | none | 🎯 not built: state is in memory (see [Limits of v0.1](#limits-of-v01)) |

## Run it in two minutes

```bash
cd gateway
docker compose up --build
```

```bash
# A normal call: the response headers say which provider served it and what it cost
curl -s -D- localhost:8080/v1/chat/completions \
  -H 'Authorization: Bearer demo-payments-token' -H 'content-type: application/json' \
  -d '{"model":"chat-small","messages":[{"role":"user","content":"hello gateway"}]}'

# A prompt with a credential in it is refused before it leaves
curl -s localhost:8080/v1/chat/completions \
  -H 'Authorization: Bearer demo-payments-token' -H 'content-type: application/json' \
  -d '{"model":"chat-small","messages":[{"role":"user","content":"key AKIAIOSFODNN7EXAMPLE"}]}'

# Kill the primary provider and call again: X-Gateway-Provider becomes "backup"
docker compose stop mock-primary

# What this team has used today, and the Prometheus metrics
curl -s localhost:8080/v1/usage -H 'Authorization: Bearer demo-payments-token'
curl -s localhost:8080/metrics | grep gateway_
```

Without Docker: `pip install -e '.[dev]'`, start two mock providers with `MOCK_NAME=primary uvicorn llm_gateway.mock_provider:app --port 8001` (and `backup` on 8002), point a copy of the config at `127.0.0.1`, then `GATEWAY_CONFIG=<copy> uvicorn llm_gateway.app:app_from_env --factory --port 8080`.

**A real local model (phase 7):** with [Ollama](https://ollama.com) installed, run `./scripts/phase7.sh`. It pulls `llama3.2:1b` (about 1.3 GB, first run only), starts the gateway in front of it, makes one call, and benchmarks time to first token, decode speed and end-to-end latency direct and through the gateway. Results go to `bench/phase7-results.md`. With Docker instead: `docker compose --profile ollama up --build`, then `docker compose exec ollama ollama pull llama3.2:1b`, and call model `local-llama`. Clients don't change, because Ollama and vLLM both speak the same API.

## How a request flows

```mermaid
flowchart LR
    C["Team client<br/>Bearer team token"] --> ID["1. Identify<br/>sha256 hash match"]
    ID --> RL["2. Rate limit<br/>token bucket per team"]
    RL --> POL["3. Policy<br/>allowed model · size · secrets"]
    POL --> BUD["4. Budget<br/>daily tokens per team"]
    BUD --> CA{"5. Cache<br/>exact, per team"}
    CA -->|"hit"| OUT["Response"]
    CA -->|"miss"| RT["6. Route<br/>first healthy provider"]
    RT --> P1["Primary"]
    RT -.->|"5xx · 429 · timeout<br/>or circuit open"| P2["Backup"]
    P1 --> M["7. Meter<br/>tokens · cost · latency"]
    P2 --> M
    M --> OUT
```

| Decision | Choice | Why |
|---|---|---|
| API shape | OpenAI-compatible `/v1/chat/completions` | Every SDK, vLLM and Ollama already speak it, so teams change one base URL |
| Team identity | Bearer token, stored only as a SHA-256 hash, compared in constant time | A leaked config file leaks no usable tokens |
| Provider keys | Read from environment variables named in config | Keys live in one place, never in clients or in the file |
| Rate limit | Token bucket per team | Short bursts pass and sustained loops stop; same algorithm as [design 02](https://github.com/guhasourav1990-art/system-design/blob/main/02-rate-limiter.md) |
| Budget | Pre-flight estimate, then charge the provider's real `usage` | Refuse early without trusting the estimate for billing |
| Failover | Ordered routes; retry on 5xx, 429 and connection errors only | A bad request (4xx) fails the same on every provider, so it is not retried |
| Circuit breaker | Open after N failures, skip for a cooldown | A dead provider costs one timeout per cooldown instead of one per request |
| Cache | Exact match, per team, only when `temperature` is 0 | Sampled answers are meant to vary; teams never see each other's answers |
| Secret check | Regexes for AWS keys, private keys, GitHub tokens, `sk-` keys; block, don't redact | Silent redaction changes meaning; a clear refusal teaches the caller |

## Measured

One run of `bench/overhead.py` on 2026-12-11: 1,000 requests per side, concurrency 10, against a mock provider with no artificial delay. Client, gateway and provider all ran on one 2-vCPU Linux VM and competed for CPU, so treat this as an upper bound, not a production figure.

| Path | p50 ms | p95 ms | p99 ms | mean ms | requests/s |
|---|---|---|---|---|---|
| Direct to provider | 7.12 | 19.62 | 69.38 | 9.08 | 1058 |
| Through gateway | 13.31 | 35.21 | 45.16 | 16.11 | 612 |
| **Added by gateway** | **6.19** | **15.60** | (noise) | **7.03** | |

- **Time inside the gateway's own code** (from `gateway_overhead_seconds`): 0.16 ms on average over 1,020 requests. Most of the end-to-end difference is the extra HTTP hop and JSON handling on a single worker.
- **The p99 difference was negative** in this run, which only means p99 is noisy at this sample size. It's not a speed-up.
- Not measured yet: time to first token and tokens per second with a real model (run `scripts/phase7.sh`), and throughput with more than one worker.

Reproduce: start the stack, then `python bench/overhead.py --gateway http://localhost:8080 --direct http://localhost:8001 --token demo-payments-token -n 1000 -c 10`.

## Limits of v0.1

- **State is in memory:** rate limits, budgets, cache and usage reset on restart and aren't shared between replicas. Next step: a shared store (Redis) with an atomic refill-and-spend script, as in [design 02](https://github.com/guhasourav1990-art/system-design/blob/main/02-rate-limiter.md).
- **No streaming.** Requests with `stream: true` are refused with `stream_not_supported` instead of half-working.
- **Prices are configuration.** Cost is tokens × the configured price, not the provider's invoice.
- **The secret check is pattern-based.** It catches common credential shapes, not every secret.

## Layout

```
gateway/
  src/llm_gateway/
    app.py            FastAPI app: request flow, endpoints
    config.py         YAML config, validated with pydantic
    guards.py         identity, rate limit, budget, policy
    routing.py        ordered routes, failover, circuit breaker
    cache.py          exact-match cache, per team
    metering.py       Prometheus metrics and per-team usage
    mock_provider.py  fake OpenAI-compatible provider for tests and demos
  tests/              19 tests, one or more per "done when" line in the guide
  bench/overhead.py   gateway overhead benchmark
  bench/real_model.py phase 7 benchmark: TTFT, decode speed, gateway on a real model
  scripts/phase7.sh   one command: Ollama + model + gateway + benchmark
  config.example.yaml, Dockerfile, docker-compose.yml
```

## Questions to be ready for

1. Why charge the provider's `usage` instead of your own token estimate, and what happens if a provider returns no usage?
2. The circuit breaker is per process. What changes with three replicas behind a load balancer?
3. Why retry on 429 from a provider but not on 400? What stops a retry storm across providers?
4. Why is the cache keyed per team, and why only at temperature 0?
