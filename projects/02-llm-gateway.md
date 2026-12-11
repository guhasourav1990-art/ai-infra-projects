# 02. LLM gateway: one front door for every model

> **Status: phases 1 to 6 built and tested in [`gateway/`](../gateway/README.md); phase 7 configured, not yet run.** Numbers in this guide are design targets; the measured ones are in the gateway README.

## The problem

> Ten teams each call a model provider with their own API key. One invoice arrives and nobody can say which team caused it. A provider has an outage and ten services fail in ten different ways. A team pastes customer data into a prompt and nobody can find out afterwards.

| Pain | Consequence |
|---|---|
| Keys scattered across repositories | Leaks, no rotation, no revocation per team |
| No per-team accounting | Cost cannot be attributed or capped |
| Every team builds retries and fallbacks | Inconsistent, usually wrong |
| No central record of prompts and tool use | Audit and incident response are guesswork |
| Switching or adding a model means editing every service | Lock-in by inertia |

## What it solves, and how it makes infrastructure easier

| Before | With a gateway |
|---|---|
| Teams hold provider keys | Teams hold a **gateway identity**; provider keys live in one place |
| One bill | **Cost per team, per app, per model**, with budgets and alerts |
| Each service handles provider outages | **Routing and fallback** in one place |
| Hard to enforce data rules | **Policy at the door**: redaction, allowed models per team, size limits |
| Changing model = many pull requests | Change a **route**; clients keep the same API |

It is a small service, but it is the base for almost every other AI-infrastructure decision: caching, routing, rollout, guardrails and cost.

## Architecture

```mermaid
flowchart LR
    subgraph CLIENTS["Teams and services"]
      A["Service A"]
      B["Service B"]
      C["Notebook / agent"]
    end
    CLIENTS --> GW
    subgraph GW["Gateway"]
      AUTH["1. Identify caller<br/>team, app, environment"]
      LIM["2. Limits<br/>rate, token budget, size"]
      POL["3. Policy<br/>redaction, allowed models"]
      CACHE["4. Cache<br/>exact, optionally semantic"]
      ROUTE["5. Route<br/>choose model and provider"]
      LOG["6. Record<br/>tokens, cost, latency, outcome"]
      AUTH --> LIM --> POL --> CACHE --> ROUTE
      ROUTE --> LOG
    end
    ROUTE --> P1["Hosted provider 1"]
    ROUTE --> P2["Hosted provider 2"]
    ROUTE --> SELF["Self-hosted model<br/>(see serving guide)"]
    LOG --> OBS[("Metrics, traces, cost store")]
    KEYS[("Secrets store<br/>provider keys")] --> ROUTE
```

## One request

```mermaid
sequenceDiagram
    participant S as Service
    participant G as Gateway
    participant Ca as Cache
    participant P as Provider 1
    participant F as Provider 2 (fallback)
    S->>G: POST /v1/chat (team token)
    G->>G: Identify team, check rate and token budget
    G->>G: Redact secrets and personal data per policy
    G->>Ca: Lookup (exact match, per team)
    Ca-->>G: Miss
    G->>P: Forward with provider key
    P--xG: Timeout or 5xx
    G->>F: Retry on fallback route
    F-->>G: Response
    G->>G: Record tokens in and out, cost, latency, route taken
    G-->>S: Response in the same API shape
```

## Components and decisions

| Component | Decision | Why |
|---|---|---|
| **API shape** | Offer one stable, widely used chat API; translate behind it | Clients never change when the provider does |
| **Identity** | Short-lived gateway tokens per team and app, from the platform's identity, not shared keys | Revocable, attributable |
| **Budgets** | Daily token budget per team, soft alert at 80%, hard stop at 100% (configurable) | A bug loop cannot spend a month's budget overnight |
| **Rate limits** | Per team and per model, token-based not only request-based | Request counts hide long prompts |
| **Redaction** | Pattern-based removal of secrets and obvious personal data before leaving | Cheap first layer; not a guarantee |
| **Cache** | Exact-match first. Semantic cache only for low-risk, per-team, with a high similarity threshold | A wrong semantic hit returns a confident wrong answer |
| **Routing** | Rules by team, task and cost; health-aware failover; weighted split for rollouts | Enables [safe rollout](07-eval-gated-model-rollout.md) |
| **Streaming** | Pass through, count tokens as they stream | Latency matters for chat |
| **Records** | Metadata always; prompt and response bodies only where policy allows, redacted, short retention | Auditable without becoming a data hoard |

## Build it in phases

| Phase | Build | Done when |
|---|---|---|
| **1. Pass-through with identity** | A small service that authenticates a team and forwards to one provider | A call works with a team token and no provider key in the client |
| **2. Count and attribute** | Record tokens and cost per team and model; dashboard | A day of traffic is attributable to teams |
| **3. Limits** | Token budgets and rate limits, with alerts | A runaway loop is stopped and the team is told |
| **4. Fallback** | Second provider with health-based failover | Killing provider 1 in a test moves traffic within seconds |
| **5. Cache** | Exact-match cache per team | A repeated prompt returns without a provider call |
| **6. Policy** | Redaction and per-team model allow-lists | A test prompt with a fake secret never leaves |
| **7. Self-hosted route** | Route a class of traffic to the [serving platform](03-llm-serving-on-kubernetes.md) | The same client call can be served by either |

## Numbers (assumptions, to be replaced by measurements)

| Item | Assumption | Notes |
|---|---|---|
| Gateway overhead | Target under 20 ms added at p95, excluding provider time | Measure; streaming makes it feel smaller |
| Cache hit rate | Unknown until measured; for repeated internal prompts it can be material | Do not promise a number |
| Failover time | Seconds, with health checks | Test it |
| Cost accounting | Cost = tokens in x input price + tokens out x output price, per model | Prices change; keep them in config |

## Failure modes

| What fails | Effect | Mitigation |
|---|---|---|
| The gateway is down | Every AI feature fails | Run several replicas; client library with a small direct-fallback only for non-sensitive paths (decision for the owner); SLO and paging |
| A single bad route sends everything to a weak model | Quality drops silently | Eval-gated route changes, quality sampling |
| Cache serves a stale or wrong answer | Wrong outputs | Exact-match default, TTLs, per-team partition |
| Redaction misses a secret | Leak | Defence in depth: no secrets in prompts by policy, scanning of logs |
| Logs hold sensitive prompts | Data exposure | Metadata-only by default, redaction, short retention, access control |
| Budget misconfiguration blocks a team | Outage for them | Soft alerts first, emergency override with audit |

## Alternatives and trade-offs

| Option | Good | Bad |
|---|---|---|
| **Own gateway (this)** | Full control, fits the platform | You operate it |
| Off-the-shelf open-source gateway | Faster start | Still operated by you; may not fit identity and policy |
| Cloud provider's managed gateway | Least to run | Provider-specific; less control |
| No gateway | Nothing to run | All the pains above |

Reasonable path: start with an open-source gateway behind the platform's identity, replace pieces when the limits show.

## Interview talking points

- "A gateway turns AI usage into something I can **attribute, limit, and audit**. Without it AI spend is a black box."
- "I keep clients on **one stable API** so I can change providers or add self-hosted models without touching ten services."
- "Semantic caching is attractive and risky. I start with **exact match**, and only add semantic for low-risk traffic with a high threshold and per-team partitions."
- "The gateway is now a **critical dependency**, so it gets replicas, an SLO and paging like any tier-one service."

## Related

[03 Serving on Kubernetes](03-llm-serving-on-kubernetes.md) · [06 Guardrails and the MCP gateway](06-agent-guardrails-and-mcp-gateway.md) · [07 Eval-gated rollout](07-eval-gated-model-rollout.md) · [08 Observability and cost](08-llm-observability-and-cost.md)
