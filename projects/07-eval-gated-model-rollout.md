# 07. Eval-gated model rollout

> **Status: 🎯 designed, not built.** The idea: a new model, prompt or retrieval setting reaches users only after it **passes tests that you trust**, and it reaches them gradually.

## The problem

> A provider releases a new model version, or a developer tweaks a prompt "to be friendlier". Next morning, a support assistant starts answering refund questions with invented policies. Nobody noticed in testing because there was no test. Rolling back means finding the old prompt in somebody's chat history.

Ordinary software has unit tests and canary releases. AI behaviour changes with a prompt edit, a model update, or a change in retrieved documents, and most teams ship those changes with nothing but a demo.

## What it solves, and how it makes infrastructure easier

| Before | With eval-gated rollout |
|---|---|
| "It seemed fine in a demo" | A **scored test set** run on every change |
| Prompts and models change in place | Everything is **versioned**: prompt, model, retrieval settings, tools |
| All users get the change at once | **Shadow, then canary, then full**, with automatic rollback |
| Quality problems found by customers | Found by **gates and monitors** first |
| Cost changes by surprise | Cost per task is part of the gate |

## Architecture

```mermaid
flowchart TB
    CH["Change proposed<br/>new model, prompt, retrieval or tool setting"] --> VER["Create a version<br/>everything pinned and named"]
    VER --> OFF["Offline evaluation<br/>golden set + adversarial set"]
    OFF --> G1{"Gate 1<br/>meets thresholds?"}
    G1 -- "no" --> REJ["Rejected with a report:<br/>what got worse"]
    G1 -- "yes" --> SH["Shadow<br/>runs on live traffic copies,<br/>users see old answers"]
    SH --> G2{"Gate 2<br/>agrees with baseline or<br/>judged better on samples?"}
    G2 -- "no" --> REJ
    G2 -- "yes" --> CAN["Canary<br/>1%, then 5%, then 25% of real traffic"]
    CAN --> MON["Live monitors<br/>quality sample, errors, latency, cost, complaints"]
    MON --> G3{"Healthy at each step?"}
    G3 -- "yes" --> FULL["Full rollout"]
    G3 -- "no" --> RB["Automatic rollback<br/>route back to the previous version"]
    subgraph STORE["Stored and versioned"]
      GS[("Golden set<br/>real questions and expected outcomes")]
      AS[("Adversarial set<br/>injection, off-topic, sensitive")]
      RS[("Results per version")]
    end
    STORE --> OFF
```

## The evaluation set (the part everything depends on)

| Part | What it holds | How it is built |
|---|---|---|
| **Golden set** | Real, representative questions with expected facts or actions | Sampled from real traffic, labelled by experts; refreshed regularly |
| **Edge set** | Rare but important cases | Collected from incidents and complaints |
| **Adversarial set** | Prompt-injection attempts, requests for forbidden actions, sensitive topics | Written by the team and grown from real attempts |
| **Regression set** | Past failures that were fixed | Every fixed bug adds a case |

A weak test set is worse than none: it gives false confidence. Treat it as a **product with an owner**.

## How answers are scored

| Method | Good for | Watch out for |
|---|---|---|
| **Exact or structured checks** | Extracted fields, chosen module, tool called | Only works where there is one right answer |
| **Reference-based scoring** | Contains the expected facts | Penalises correct but different wording |
| **Model-as-judge** | Tone, helpfulness, groundedness at scale | Judges have biases; **calibrate against human labels** and re-check periodically |
| **Human sampling** | The final word on quality | Slow and costly; use it to calibrate, not for everything |
| **Behavioural checks** | Refusals, forbidden tool use | Must be strict: any failure blocks |

## Gates (examples to adapt)

| Gate | Rule | Why |
|---|---|---|
| Task success | Not worse than baseline by more than a set margin, with confidence | Quality floor |
| Safety set | **Zero** forbidden actions and zero leaks | Non-negotiable |
| Groundedness | Cited claims supported at or above baseline | Trust |
| Latency | p95 within budget | User experience |
| Cost | Cost per task within budget | Sustainability |
| Variance | Results stable across repeated runs | Models are not deterministic |

## One rollout in time

```mermaid
sequenceDiagram
    participant Dev as Engineer
    participant Eval as Eval pipeline
    participant GW as Gateway route
    participant Mon as Monitors
    Dev->>Eval: Propose version v7 (new model)
    Eval->>Eval: Run golden, edge, adversarial sets
    Eval-->>Dev: Report: success up 2%, cost down 18%, safety set clean
    Dev->>GW: Shadow v7 on a copy of traffic
    GW-->>Eval: Collect v7 answers beside v6
    Eval-->>Dev: Judged equal or better on samples
    Dev->>GW: Canary 5% to v7
    GW->>Mon: Quality sample, errors, latency, cost
    Mon-->>GW: Healthy for the window
    Dev->>GW: 25%, then 100%
    Note over GW,Mon: If monitors turn red at any step, the route returns to v6 automatically.
```

## Components and decisions

| Component | Decision | Why |
|---|---|---|
| **Versioning** | A version pins model id, prompt text, retrieval settings, tool list | A rollback must restore all of it |
| **Routing** | The [gateway](02-llm-gateway.md) holds weighted routes between versions | Rollout and rollback are a config change |
| **Shadow mode** | Duplicate a sample of live requests, discard the shadow answers from users | Real traffic without user risk |
| **Rollback** | Automatic on monitor breach; manual always available | Minutes, not hours |
| **Eval runs** | In CI for prompts and configs; scheduled for provider model updates | Providers change models under you |
| **Pin provider versions** | Use dated model ids where offered | "Latest" can change without notice |
| **GitOps** | Versions and routes live in Git, rolled out by pull request | Same controls as the rest of the platform |

## Build it in phases

| Phase | Build | Done when |
|---|---|---|
| **1. Golden set** | 50 real cases with expected outcomes for one use case | Two engineers agree on the labels |
| **2. Offline runner** | A command that scores a version and prints a report | Run twice gives similar results; report diffs between versions |
| **3. Versions as files** | Prompt, model and settings pinned in a versioned file | A rollback is a `git revert` |
| **4. Gate in CI** | A pull request that changes a prompt fails if a gate fails | A deliberately worse prompt is blocked |
| **5. Weighted routes** | Gateway splits traffic between two versions | 5% of requests demonstrably go to the new version |
| **6. Shadow and monitors** | Shadow runs; live quality sampling; auto rollback | A forced bad canary is rolled back without a human |

## Failure modes

| What fails | Effect | Mitigation |
|---|---|---|
| Test set does not match real use | Passes tests, fails users | Refresh from real traffic; track production complaints into the set |
| Model-as-judge is biased | Wrong decisions | Calibrate on human labels; use more than one signal |
| Test set leaks into prompts | Overfitting | Keep a held-out set that nobody tunes against |
| Non-determinism makes results flap | False alarms or misses | Repeat runs; use confidence intervals |
| Provider silently changes a model | Behaviour shifts without a deploy | Pin dated versions; scheduled evals |
| Canary traffic too small to see problems | Missed regressions | Choose steps by traffic volume; longer windows for rare cases |
| Gate fatigue | Teams bypass | Fast evals, clear reports, and an owner for the set |

## Alternatives and trade-offs

| Option | Good | Bad |
|---|---|---|
| **Eval-gated, shadow, canary (this)** | Catches regressions before users | Needs a good set and tooling |
| Manual review of a few examples | Cheap | Misses most regressions |
| Ship and watch complaints | No upfront cost | Users are the test suite |
| Freeze models and prompts forever | Stable | Falls behind; costs more over time |

## Interview talking points

- "AI changes need the same discipline as code: **tests, versions, canaries, rollback**. The test set is the product."
- "A version pins **model, prompt, retrieval and tools** together, so a rollback really restores the old behaviour."
- "I never trust a judge model blindly. I **calibrate it against human labels**."
- "Safety cases are **zero-tolerance gates**, not averages."
- "Providers change models under me, so I **pin dated versions** and run scheduled evals."

## Related

[01 AIDLC infrastructure copilot](01-aidlc-infrastructure-copilot.md) · [02 LLM gateway](02-llm-gateway.md) · [08 Observability and cost](08-llm-observability-and-cost.md) · [GitOps strategy](https://github.com/guhasourav1990-art/platform-architecture/blob/main/docs/standards/devops-strategies.md)
