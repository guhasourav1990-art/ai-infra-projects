# ai-infra-projects

A **working LLM gateway** ([`gateway/`](gateway/README.md): run it with `docker compose up`) and in-depth guides to the **AI infrastructure and AI development lifecycle (AIDLC)** projects behind a modern platform. Each guide explains **the problem it solves, how it makes infrastructure easier, the architecture in diagrams, a phased build plan, failure modes, trade-offs, and how to talk about it in a design review or an interview.**

> Original and generic. Every guide is **🎯 designed, not built** unless its status line says otherwise: these are projects to build and learn from, and the repository says so openly. Numbers are design targets or clearly labelled assumptions, never measured results.

## Why these eight

AI in a company is not one system. It is a small set of platform capabilities that turn "someone called a model" into something you can **operate, afford, secure and trust**.

```mermaid
flowchart TB
    subgraph USERS["Who uses AI"]
      APPS["Applications"]
      AGENTS["Agents and copilots"]
    end
    APPS --> GW
    AGENTS --> TG
    subgraph FRONT["Front doors"]
      GW["02 LLM gateway<br/>identity · limits · routing · cache"]
      TG["06 Tool gateway and guardrails<br/>allow-lists · approval · audit"]
    end
    GW --> SERVE
    GW --> HOSTED["Hosted model providers"]
    subgraph RUN["Running models"]
      SERVE["03 Serving on Kubernetes<br/>batching · KV cache · autoscaling"]
      GPU["04 GPU scheduling and fair share<br/>quotas · borrowing · chargeback"]
      GPU --> SERVE
    end
    subgraph QUALITY["Trust and change"]
      EVAL["07 Eval-gated rollout<br/>tests · shadow · canary · rollback"]
    end
    EVAL -. "controls routes" .-> GW
    subgraph OBS["Seeing and paying"]
      OBSV["08 Observability and cost<br/>traces · tokens · quality · budgets"]
    end
    GW -. "telemetry" .-> OBSV
    SERVE -. "telemetry" .-> OBSV
    subgraph USECASES["Applications of the platform"]
      AIDLC["01 AIDLC infrastructure copilot<br/>plain language to a reviewed pull request"]
      RAG["05 RAG incident copilot<br/>faster answers during incidents"]
    end
    AIDLC --> TG
    RAG --> GW
    AIDLC -.-> EVAL
    RAG -.-> EVAL
```

## The guides

| # | Guide | The problem in one line | The idea in one line |
|---|---|---|---|
| 01 | [AIDLC infrastructure copilot](projects/01-aidlc-infrastructure-copilot.md) | Using the module library is slow and review catches avoidable mistakes | An AI that can only open **reviewed pull requests**, using **only approved modules** |
| 02 | [LLM gateway](projects/02-llm-gateway.md) | Ten teams, ten keys, one invoice nobody can explain | One front door: identity, limits, routing, fallback, cost per team |
| 03 | [Serving an LLM on Kubernetes](projects/03-llm-serving-on-kubernetes.md) | A GPU box that falls over at ten users and costs the most in the account | Batching, paged cache, scaling on queue depth, prefix-aware routing |
| 04 | [GPU scheduling and fair share](projects/04-gpu-scheduling-and-fair-share.md) | One team holds most GPUs while others wait | Quotas, borrowing, gang scheduling, chargeback |
| 05 | [RAG incident copilot](projects/05-rag-incident-copilot.md) | Twenty minutes of finding things at 3 a.m. | **Read-only**, cited answers from runbooks, past incidents, changes and logs |
| 06 | [Agent guardrails and tool gateway](projects/06-agent-guardrails-and-mcp-gateway.md) | A poisoned ticket tells an agent to leak data | Break the three-legged danger: private data, untrusted input, outbound channel |
| 07 | [Eval-gated model rollout](projects/07-eval-gated-model-rollout.md) | A prompt tweak silently breaks answers | Scored tests, shadow, canary, automatic rollback |
| 08 | [LLM observability and cost](projects/08-llm-observability-and-cost.md) | The bill doubled and nobody knows why | Tag every request, track tokens, alert on prompt growth, budgets |

## Suggested reading order

1. **Start with 02** (the gateway): it is the base for almost everything else.
2. **Then 03 and 04** if you care about running models; **05 and 06** if you care about agents.
3. **07 and 08** last: they make everything above safe to change and affordable to run.
4. **01** ties it to the platform: the AI works inside the same controls as people.

## How to use a guide

Each guide has the same shape so you can compare them and skim them:

1. The problem, as a scene
2. What it solves and how it makes infrastructure easier (before and after)
3. Architecture and sequence diagrams
4. Components and the decision behind each
5. **Build it in phases**, with a "done when" test for each phase
6. Numbers, with assumptions stated
7. Failure modes: what fails, how you detect it, how you contain it
8. Alternatives and trade-offs
9. Interview talking points
10. Related guides

Use [TEMPLATE.md](TEMPLATE.md) to add a new one. `scripts/check.sh` verifies every guide has all of these parts and that links resolve.

## How this connects to the platform

| This repository | Connects to |
|---|---|
| 01 AIDLC copilot | [`terraform-modules`](https://github.com/guhasourav1990-art/terraform-modules) is the closed vocabulary it may use; [`example-product`](https://github.com/guhasourav1990-art/example-product) is what it edits; [`platform-workflows`](https://github.com/guhasourav1990-art/platform-workflows) applies the result |
| 03 and 04 serving | Run on the clusters [`infra-live`](https://github.com/guhasourav1990-art/infra-live) and [`example-product`](https://github.com/guhasourav1990-art/example-product) create, delivered by [`argocd-platform`](https://github.com/guhasourav1990-art/argocd-platform) and [`gitops-apps`](https://github.com/guhasourav1990-art/gitops-apps) |
| 07 rollout | Uses the same GitOps and canary strategy: [DevOps strategies](https://github.com/guhasourav1990-art/platform-architecture/blob/main/docs/standards/devops-strategies.md) |
| Beginner versions | [`learn-by-building`](https://github.com/guhasourav1990-art/learn-by-building) lists 3, 5 and 7 |

## Status

| Guide | Written | Built | Evidence |
|---|---|---|---|
| 02 LLM gateway | ✅ | ✅ phases 1–6 | [`gateway/`](gateway/README.md): 19 tests in CI, live failover run, overhead measured once (p95 +15.6 ms on a 2-vCPU VM) |
| 01, 03 to 08 | ✅ | 🎯 | Diagrams parse; structure checked by `scripts/check.sh`; not implemented |

Next buildable milestones, small and local: route the gateway to a small model on a local cluster (02 phase 7 and 03), then a retrieval index over a handful of runbooks (05). Each guide's phase 1 says what "done" looks like.

## License

MIT
