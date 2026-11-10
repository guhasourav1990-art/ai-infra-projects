# 05. RAG incident copilot: faster answers during an incident

> **Status: 🎯 designed, not built.** Numbers are design targets. The point is to **assist** the on-call engineer, never to act on production.

## The problem

> It is 3 a.m. An alert fires. The on-call engineer opens five tools: dashboards, logs, the runbook wiki, last month's incident notes, the deploy history. Twenty minutes later they have the picture. Half of that time was finding things, not thinking.

| Pain | Consequence |
|---|---|
| Knowledge is scattered across tools | Slow diagnosis, longer outages |
| Runbooks exist but are not found at the right moment | Rediscovering known fixes |
| Past incidents are written once and forgotten | The same failure repeats |
| Raw logs are overwhelming | Signal buried in noise |

## What it solves, and how it makes infrastructure easier

| Before | With a copilot |
|---|---|
| Open five tools and correlate by hand | One question returns **the relevant runbook, recent deploys, similar past incidents and a log summary, each with a source link** |
| Tribal knowledge | Runbooks and post-incident reviews become **searchable by meaning** |
| Long log dumps | **Grouped, summarised errors** with counts and first-seen times |
| "Who changed what?" | **Recent changes** next to the alert |

**What it does not do:** restart, scale, roll back or change anything. It reads and summarises. A human acts.

## Architecture

```mermaid
flowchart TB
    AL(["Alert or on-call question"]) --> ORCH["Orchestrator<br/>plans which sources to ask"]
    ORCH --> RET
    subgraph RET["Retrieval, read-only tools"]
      RB["Runbooks<br/>meaning-based search"]
      PI["Past incident reviews<br/>meaning-based search"]
      DP["Deploy and change history"]
      LG["Log and metric summaries<br/>time-boxed, pre-aggregated"]
    end
    RET --> CTX["Assemble context<br/>with source ids and timestamps"]
    CTX --> LLM["Model (through the gateway)"]
    LLM --> OUT["Answer with citations<br/>and a confidence note"]
    OUT --> ENG(["On-call engineer decides"])
    ENG -. "thumbs up/down, corrections" .-> EVAL[("Feedback and eval set")]
    subgraph INDEX["Indexing pipeline, runs continuously"]
      SRC["Wiki, runbooks, incident reviews"] --> CHUNK["Split by section, keep titles"]
      CHUNK --> EMB["Embed"]
      EMB --> VDB[("Vector index plus keyword index<br/>with access labels")]
    end
    VDB --> RB
    VDB --> PI
```

## One incident question

```mermaid
sequenceDiagram
    participant E as On-call engineer
    participant O as Orchestrator
    participant R as Retrieval tools
    participant M as Model
    E->>O: "Checkout error rate jumped at 03:12. What changed and what do we usually do?"
    O->>R: Deploys in the last two hours for checkout
    R-->>O: Deploy at 03:05, version change
    O->>R: Search runbooks and past incidents: "checkout 5xx after deploy"
    R-->>O: Runbook section 4 and incident review from two months ago (with links)
    O->>R: Error summary for checkout, 03:00 to now
    R-->>O: Top three error groups with counts
    O->>M: Question plus retrieved passages, each with a source id
    M-->>E: "Likely related to the 03:05 deploy. A similar incident was fixed by rolling back (source A). Top error: timeout to the payment service (source B). Suggested first check: runbook 4."
    E->>E: Verifies the sources, decides, acts through normal tools
```

## Components and decisions

| Component | Decision | Why |
|---|---|---|
| **Chunking** | Split by section; keep the document title and heading in every chunk | A chunk without its title loses meaning |
| **Retrieval** | **Hybrid**: meaning-based (embeddings) plus keyword, then re-rank | Error codes and service names need exact match; descriptions need meaning |
| **Citations** | Every claim carries a source id and link; the answer is rejected if it has none | Engineers must verify under pressure |
| **Freshness** | Re-index on change; show the source's last-updated date | A stale runbook is worse than none |
| **Access control** | Index labels per document; filter at query time by the asker's rights | The copilot must not leak what the user cannot read |
| **Log access** | Pre-aggregated summaries, time-boxed, rate-limited; no raw log dump into the prompt | Cost, noise and privacy |
| **Tools** | **Read-only**, allow-listed | The worst a manipulated model can do is say something wrong |
| **Model route** | Through the [gateway](02-llm-gateway.md); sensitive data stays on self-hosted models if policy requires | Attribution, limits, policy |
| **Uncertainty** | When retrieval is weak, say "I found nothing relevant" | A confident guess at 3 a.m. is dangerous |

## Build it in phases

| Phase | Build | Done when |
|---|---|---|
| **1. Runbook search** | Index runbooks; answer "which runbook for X" with the link | 20 test questions find the right runbook in the top 3 |
| **2. Add past incidents** | Index incident reviews with dates and services | Similar-incident lookup returns a useful one for most test cases |
| **3. Add change history** | Read deploy and change events for the service and window | The answer names the latest relevant deploy |
| **4. Add log summaries** | Pre-aggregated error groups for a time window | Top error groups appear with counts |
| **5. Evaluate** | Eval set from real past incidents: expected sources, expected hint | Retrieval hit rate and groundedness tracked on every change |
| **6. Pilot** | A few on-call engineers, feedback buttons | Feedback reviewed weekly; wrong answers feed the eval set |

## How to measure it

| Measure | Meaning |
|---|---|
| **Retrieval hit rate** | The right source is in the top results |
| **Groundedness** | Every claim is supported by a cited source |
| **Time to first useful pointer** | The real goal, compared with a baseline |
| **Wrong-confident rate** | Confident answers that were wrong (should approach zero) |
| **Adoption and feedback** | Do engineers actually use it |

Do not state a time saved until a pilot measured it.

## Failure modes

| What fails | Effect | Mitigation |
|---|---|---|
| Hallucinated cause stated confidently | Wrong action during an outage | Citations required; "nothing found" allowed; read-only; human decides |
| Stale or wrong runbook retrieved | Bad guidance | Show last-updated; prompt owners to review; flag old documents |
| **Indirect prompt injection**: a log line or ticket contains instructions | Model manipulated | Treat retrieved text as data; read-only tools; no outbound actions ([guardrails guide](06-agent-guardrails-and-mcp-gateway.md)) |
| Leaks restricted content | Data exposure | Per-document access labels, filtered at query time |
| Retrieval returns near-duplicates | Context wasted | De-duplicate; re-rank for diversity |
| The copilot is down during the incident | No help, but no harm | Keep the normal tools fully usable; it is an accelerator, not a dependency |
| Cost spikes in a storm of alerts | Bill | Gateway budgets; summarise before prompting |

## Alternatives and trade-offs

| Option | Good | Bad |
|---|---|---|
| **RAG over runbooks, incidents, changes (this)** | Cheap, grounded, no retraining | Quality depends on document quality |
| Fine-tuning a model on incident history | Absorbs style | Expensive, goes stale, no citations |
| Better search only | Predictable | No synthesis across sources |
| Fully autonomous remediation | Fastest on paper | High risk; trust must be earned step by step |

A sensible maturity path: **explain** (this), then **propose** a fix with the exact command, then **execute** with approval for low-risk actions, each stage proven by evals and history.

## Interview talking points

- "It is **read-only** by design. The first version only tells you where to look. Trust is earned stage by stage."
- "Every statement has a **citation**. Under pressure an engineer needs to verify in seconds."
- "I use **hybrid retrieval**: exact match for error codes, meaning for descriptions."
- "Logs are a **prompt-injection channel**. Retrieved text is data, never instructions, and the tools cannot change anything."
- "I would judge it by **time to first useful pointer** in a pilot, not by demos."

## Related

[02 LLM gateway](02-llm-gateway.md) · [06 Guardrails](06-agent-guardrails-and-mcp-gateway.md) · [07 Eval-gated rollout](07-eval-gated-model-rollout.md) · [08 Observability](08-llm-observability-and-cost.md)
