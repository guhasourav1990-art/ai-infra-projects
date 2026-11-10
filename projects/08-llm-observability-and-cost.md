# 08. LLM observability and cost

> **Status: 🎯 designed, not built.** Numbers are illustrative.

## The problem

> The monthly AI bill doubles. Finance asks which team. The platform team looks at the provider invoice: one line per model, no team names. Meanwhile users say the assistant "feels slow lately" and the dashboards show healthy servers, because the servers are fine. The problem is that one prompt template quietly grew from 800 to 9,000 tokens.

Classic monitoring watches servers. AI systems fail in new ways: answers get worse without any error, costs track **tokens**, not requests, and latency depends on prompt size and queueing.

## What it solves, and how it makes infrastructure easier

| Before | With LLM observability and cost tracking |
|---|---|
| One invoice | **Cost per team, app, feature, model, and per request class** |
| "It feels slow" | **Time to first token and token rate**, split by model and route |
| Quality drift unseen | **Sampled quality scores** over time, tied to versions |
| A prompt grows silently | **Tokens per request** tracked; alerts on growth |
| Debugging a bad answer is guesswork | A **trace** shows prompt version, retrieved sources, tool calls and timings |

## Architecture

```mermaid
flowchart TB
    subgraph APPS["Applications and agents"]
      A1["App"]
      A2["Agent"]
    end
    APPS --> GW["LLM gateway<br/>adds identity, version and cost tags"]
    GW --> MODELS["Models<br/>hosted and self-hosted"]
    GW -- "traces and metrics" --> OT["Telemetry collector"]
    A2 -- "traces: retrieval, tool calls" --> OT
    MODELS -- "server metrics: queue depth,<br/>first-token time, GPU use" --> OT
    OT --> TR[("Traces store")]
    OT --> MS[("Metrics store")]
    OT --> LGS[("Redacted logs, short retention")]
    subgraph SIGNALS["What is derived"]
      COST["Cost per team, app, model"]
      LAT["Latency and throughput"]
      QUAL["Quality samples and feedback"]
      DRIFT["Prompt size and retrieval drift"]
    end
    TR --> SIGNALS
    MS --> SIGNALS
    LGS --> QUAL
    SIGNALS --> DASH["Dashboards"]
    SIGNALS --> ALR["Alerts"]
    COST --> FIN["Showback and chargeback report"]
```

## The four questions to answer at any moment

| Question | Signals that answer it |
|---|---|
| **Is it up and fast?** | Error rate, time to first token, inter-token latency, queue depth, saturation |
| **Is it right?** | Sampled quality scores, thumbs up or down, groundedness, escalation rate |
| **What does it cost, and who spends it?** | Tokens in and out per team, app, model; cost per task |
| **Is it safe?** | Blocked prompts, redactions, refused tool calls, unusual tool use |

## What to record on every request

| Field | Why |
|---|---|
| Team, app, environment, user class (not the person's identity unless required) | Attribution |
| Model, route, prompt version | Link behaviour to a change |
| Tokens in, tokens out, cached tokens | Cost |
| Latency: time to first token, total | Experience |
| Outcome: success, error type, retry, fallback used | Reliability |
| Retrieved source ids and tool names | Debugging |
| Prompt and response **bodies**: only where policy allows, redacted, short retention | Investigation without a data hoard |

Telemetry standards for generative AI are emerging (for example the OpenTelemetry GenAI conventions). Prefer open conventions so that dashboards and tools interoperate.

## One trace

```mermaid
sequenceDiagram
    participant U as User
    participant App as Application
    participant GW as Gateway
    participant R as Retrieval
    participant M as Model
    U->>App: Question
    App->>R: Search (span: 140 ms, 6 sources)
    R-->>App: Passages
    App->>GW: Prompt (version p-12, 2,400 tokens)
    GW->>M: Route to model A (span: first token 0.9 s)
    M-->>GW: Answer (380 tokens, total 4.1 s)
    GW-->>App: Answer + cost 0.0062 (units: currency, illustrative)
    App-->>U: Answer
    Note over App,M: One trace id links all spans, so a slow or wrong answer can be explained.
```

## Cost model

```
cost of a request = input tokens x input price + output tokens x output price   (hosted)
cost per 1M tokens = GPU price per hour / (tokens per second x 3600) x 1,000,000  (self-hosted, while busy)
```

Illustrative: a prompt grows from 800 to 9,000 input tokens. At the same price per token, the input part of each request costs about **11 times as much**. If a team makes 100,000 such requests a day, the change is visible within hours on a per-team dashboard, and invisible on a monthly invoice.

| Cost lever | Effect |
|---|---|
| Shorter prompts and tighter retrieval | Fewer input tokens |
| Prompt caching (provider or prefix cache) | Cheaper repeated prefixes |
| Smaller model for easy tasks (routing) | Large savings on volume |
| Output length limits | Cap runaway answers |
| Batch or off-peak for non-urgent work | Lower unit price |
| Self-hosting at high utilisation | Lower marginal cost, higher fixed cost |
| Budgets and alerts at the gateway | Stops runaway loops |

## Alerts worth having

| Alert | When | Why |
|---|---|---|
| **Token growth per request** | A prompt template's average input tokens up more than a set percentage in a day | Silent prompt bloat |
| **Budget burn** | A team reaches 80% of its daily budget before mid-day | A loop or a launch |
| **Time to first token** | p95 above target for ten minutes | Capacity or queueing |
| **Error and fallback rate** | Fallbacks above a threshold | A provider is unhealthy |
| **Quality sample drop** | Sampled score down against the version baseline | A bad version or data change |
| **Safety events** | Spike in blocked prompts or refused tool calls | An attack or a misconfiguration |

## Build it in phases

| Phase | Build | Done when |
|---|---|---|
| **1. Tags at the gateway** | Every request tagged with team, app, version, model | A query returns tokens by team for yesterday |
| **2. Cost dashboard** | Cost per team, app and model, daily | Finance can read it without help |
| **3. Latency and saturation** | First-token time, token rate, queue depth | You can tell a slow model from a long prompt |
| **4. Traces** | One trace per request with retrieval and tool spans | A bad answer can be explained from its trace |
| **5. Quality sampling** | A small percentage of responses scored and stored by version | Quality is a line on a chart |
| **6. Budgets and alerts** | Soft and hard limits; the alert table above | A forced loop is stopped and the team is told |
| **7. Chargeback** | Monthly report per team | Teams see and own their spend |

## Failure modes

| What fails | Effect | Mitigation |
|---|---|---|
| Logging full prompts | Sensitive data retained | Metadata by default, redact, short retention, access control |
| Telemetry cost exceeds value | Wasted money | Sample traces; keep metrics unsampled |
| Cost attributed to the wrong team | Mistrust | One identity per call, validated at the gateway |
| Quality scores drift with the judge | False alarms | Calibrate; use more than one signal |
| Alert noise | Ignored alerts | Few, actionable alerts with owners |
| Provider prices change | Wrong reports | Prices in config, versioned, reviewed |

## Alternatives and trade-offs

| Option | Good | Bad |
|---|---|---|
| **Gateway-centred telemetry (this)** | One place sees everything | The gateway must be reliable |
| Per-app instrumentation | Detailed | Inconsistent and incomplete |
| A hosted LLM observability product | Fast to start | Data leaves; another vendor |
| Invoice only | Free | Blind |

## Interview talking points

- "AI cost follows **tokens**, so I track tokens per request by team and watch for **prompt growth**, which is the usual silent cause of a bill spike."
- "I record **version, model and route** on every request so a quality change can be tied to a change."
- "Traces show **retrieval and tool spans**, which is how you debug a wrong answer."
- "I keep **bodies off by default**, redacted and short-lived when on."
- "Budgets at the gateway turn a runaway loop into an alert, not an invoice."

## Related

[02 LLM gateway](02-llm-gateway.md) · [03 Serving on Kubernetes](03-llm-serving-on-kubernetes.md) · [04 GPU scheduling](04-gpu-scheduling-and-fair-share.md) · [07 Eval-gated rollout](07-eval-gated-model-rollout.md)
