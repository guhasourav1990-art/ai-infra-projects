# 03. Serving an LLM on Kubernetes

> **Status: 🎯 designed, not built.** A first milestone is a small model on a local cluster; GPU benchmarking comes later. Every number below is an assumption to replace with a measurement.

## The problem

> The team wants an internal model: data cannot leave, or the hosted price is too high at volume. Somebody starts a model server on a GPU instance. It works for one user. Then ten users arrive, the first token takes twelve seconds, the GPU sits half idle between requests, and the instance bill is the largest line in the account.

LLM serving is not "a web service with a big binary". Its performance depends on how requests are **batched**, how memory for the conversation (the KV cache) is managed, and how scaling follows **queue depth**, not CPU.

## What it solves, and how it makes infrastructure easier

| Before | With a platform for serving |
|---|---|
| One hand-built GPU box per experiment | A **shared, scheduled** pool of GPU nodes |
| Throughput is whatever the default gives | **Continuous batching and paged KV cache** raise requests per GPU |
| Scale by guesswork or not at all | **Autoscale on queue depth**, scale to zero when idle |
| Nobody knows cost per request | **Cost per million tokens** measured per model |
| Model swap = redeploy a VM | Models as **declared resources**, rolled out through GitOps |

## Architecture

```mermaid
flowchart TB
    CL["Callers"] --> GW["LLM gateway<br/>identity, limits, routing"]
    GW --> RT["Router<br/>prefix-aware, health-aware"]
    subgraph POOL["Serving pool on Kubernetes"]
      direction LR
      R1["Replica 1<br/>model server + GPU"]
      R2["Replica 2"]
      R3["Replica 3"]
    end
    RT --> R1
    RT --> R2
    RT --> R3
    subgraph PLAT["Platform pieces"]
      KARP["Node autoscaler<br/>adds GPU nodes on demand"]
      KEDA["Pod autoscaler<br/>scales replicas on queue depth"]
      DP["GPU device plugin and operator"]
      MS[("Model store<br/>object storage, versioned weights")]
    end
    KEDA --> POOL
    KARP --> POOL
    DP --> POOL
    MS --> POOL
    POOL --> MET[("Metrics: first-token latency,<br/>tokens per second, queue depth, GPU memory")]
    MET --> KEDA
```

## What a request goes through

```mermaid
sequenceDiagram
    participant C as Caller
    participant R as Router
    participant S as Model server
    participant G as GPU
    C->>R: Prompt (a long shared prefix plus a question)
    R->>S: Pick the replica most likely to hold this prefix already
    S->>S: Queue, then join the running batch at the next step
    S->>G: Prefill the new part of the prompt
    G-->>S: First token
    S-->>C: Stream first token (time to first token)
    loop each step
      S->>G: Decode one token for every request in the batch
      G-->>S: Tokens
      S-->>C: Stream
    end
```

## Concepts, simply

| Term | Plain meaning | Why you care |
|---|---|---|
| **Time to first token (TTFT)** | Wait until the answer starts | What users feel in chat |
| **Inter-token latency (ITL)** | Gap between tokens | How "fast" streaming looks |
| **Throughput (tokens/s)** | Total tokens produced per second across everyone | What drives cost per token |
| **Prefill vs decode** | Prefill reads the prompt (heavy, parallel); decode writes the answer one token at a time (memory-bound) | They scale and fail differently |
| **KV cache** | The memory of what the model has already read in this conversation | Limits how many requests fit on a GPU |
| **Continuous batching** | New requests join a running batch each step, instead of waiting for a batch to finish | Large throughput gain over static batching |
| **Paged KV cache** | Cache memory in small blocks, like virtual memory | Less waste, more concurrent requests |
| **Quantization** | Store weights in fewer bits | Fits a bigger model or more cache; check quality |

## Components and decisions

| Component | Decision | Why |
|---|---|---|
| **Model server** | A server with continuous batching and a paged KV cache (for example vLLM), exposing a common chat API | Efficient by default; gateway-compatible |
| **GPU access** | Device plugin and operator; one pool per GPU type; taints so only model servers land there | GPUs are expensive; keep other pods off |
| **Node scaling** | A node autoscaler with a GPU node pool, spot where interruption is tolerable | Pay only while needed |
| **Pod scaling** | Scale on **queue depth or concurrent requests**, not CPU | CPU stays low while the GPU is saturated |
| **Scale to zero** | Allowed for low-traffic models, with a warm-up cost accepted | Cold start loads weights: seconds to minutes |
| **Model weights** | Versioned in object storage; pulled at start; cached on node disk | Reproducible; fast restarts |
| **Rollout** | Declared in Git; new model version behind a gateway route with a small percentage | [Eval-gated rollout](07-eval-gated-model-rollout.md) |
| **Router** | Prefer the replica that already holds the request's prefix; spill over when it is hot | Saves repeated prefill; see below |

### Prefix-aware routing in one picture

```mermaid
flowchart LR
    Q1["Request with prefix P"] --> R{"Router"}
    Q2["Another request with prefix P"] --> R
    Q3["Request with a different prefix"] --> R
    R -- "P seen here before" --> A["Replica A<br/>P already in cache: skip re-reading"]
    R -- "no cache anywhere" --> B["Replica B<br/>least loaded"]
    A -. "too hot: spill over" .-> B
```

Many requests start with the same long instructions or document. If they land on the replica that already read that prefix, the first token comes faster and the GPU does less work. The catch: one popular prefix can overload one replica, so the router needs a spill-over rule.

## Build it in phases

| Phase | Build | Done when |
|---|---|---|
| **1. Local** | A small open model with a local runner; same chat API | A call works on a laptop; you can read the metrics |
| **2. On kind** | Same server in a local Kubernetes cluster, declared with manifests | Rollout by Git change; restart reuses the cached weights |
| **3. Autoscale** | Scale replicas on queue depth with a test load | Load doubles, replicas follow, latency recovers |
| **4. GPU for an hour** | Rent one GPU briefly; run a benchmark: TTFT, ITL, tokens/s at several concurrencies | A table of measured numbers, with cost per million tokens |
| **5. Router** | Prefix-aware routing with spill-over | A test with shared prefixes shows lower TTFT and a hit rate you can quote |
| **6. Platform fit** | Behind the gateway; GitOps rollout; dashboards | A model version changes by pull request |

Keep spend tiny: a budget alarm first, one short GPU session, shut it down.

## Cost model (formula and an illustrative example)

```
cost per 1M tokens = GPU price per hour / (tokens per second x 3600) x 1,000,000
```

Illustrative assumptions (not measurements): a GPU at 4 dollars per hour producing 2,500 tokens per second across all concurrent requests gives 4 / 9,000,000 x 1,000,000, about **0.44 dollars per million tokens** while the GPU is busy. At 25% utilisation the same GPU costs about four times as much per token. **Utilisation is the lever**, which is why batching, routing and scale-to-zero matter more than the sticker price.

| Lever | Effect |
|---|---|
| Continuous batching | More tokens per GPU-second |
| Prefix caching and routing | Less repeated prefill |
| Quantization | Smaller footprint, more cache room (verify quality) |
| Scale to zero for quiet models | No idle GPU spend |
| Spot capacity for batch work | Cheaper, with interruptions |
| Right-sized GPU per model | Do not run a small model on a large card |

## Failure modes

| What fails | Detection | Mitigation |
|---|---|---|
| GPU runs out of cache memory | Queue growth, rejected requests, memory metric | Limit concurrent requests, smaller context cap, quantization |
| Cold start too slow on scale-up | TTFT spike after scale event | Keep a minimum replica count; cache weights on node disk; pre-warm |
| One hot prefix overloads a replica | Per-replica load skew | Spill-over rule in the router |
| Spot interruption | Pod eviction | Replicas across nodes, retry in the gateway, on-demand floor |
| Model version regresses quality | Eval set, sampled review | [Eval-gated rollout](07-eval-gated-model-rollout.md) |
| Autoscaler flaps | Replica count oscillation | Cool-down windows; scale on a smoothed signal |

## Alternatives and trade-offs

| Option | Good | Bad |
|---|---|---|
| **Self-hosted on Kubernetes (this)** | Control, data stays, cost at scale | You operate GPUs and the stack |
| Managed model endpoints | Least operations | Per-token price, less control over placement and caching |
| Hosted provider API only | Simplest | Data leaves; cost scales linearly; vendor outage |
| Dedicated GPU boxes per team | Simple | Idle waste; no sharing |

Most organisations end up **hybrid**: a gateway routes simple or sensitive traffic to self-hosted models and hard tasks to hosted ones.

## Interview talking points

- "LLM serving cost is a **utilisation** problem. I look at batching, caching and scaling before I look at price."
- "I scale on **queue depth**, because CPU tells you nothing when the GPU is the bottleneck."
- "Cold start is the cost of scale-to-zero. I decide per model whether to pay it."
- "I will quote **numbers I measured**, with the setup. Until then I label them assumptions."

## Related

[02 LLM gateway](02-llm-gateway.md) · [04 GPU scheduling](04-gpu-scheduling-and-fair-share.md) · [07 Eval-gated rollout](07-eval-gated-model-rollout.md) · [08 Observability and cost](08-llm-observability-and-cost.md)
