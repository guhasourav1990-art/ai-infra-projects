# 04. GPU scheduling and fair share

> **Status: 🎯 designed, not built.** Numbers are illustrative.

## The problem

> The company bought forty GPUs. Within a month, one team's training job has taken thirty of them for two weeks, three inference services sit on GPUs at 8% utilisation, and a researcher waits five days for a single card. Everyone is sure they need more GPUs. Nobody can prove it.

GPUs are the scarcest, most expensive resource in the platform. Default Kubernetes scheduling hands them out first come, first served, and holds them until the pod ends.

## What it solves, and how it makes infrastructure easier

| Before | With quotas and fair share |
|---|---|
| First come, first served; big jobs starve small ones | **Guaranteed share per team**, with **borrowing** of idle capacity |
| Idle GPUs are invisible | **Utilisation per team** is measured and visible |
| Training and inference fight on the same cards | **Separate pools** and priorities |
| A card per small model, wasted | **Sharing**: time-slicing or hardware partitions for small workloads |
| "We need more GPUs" is an argument | A **chargeback table** shows who used what |

## Architecture

```mermaid
flowchart TB
    subgraph TEAMS["Teams submit work"]
      T1["Team A: training"]
      T2["Team B: inference"]
      T3["Team C: experiments"]
    end
    TEAMS --> Q
    subgraph Q["Queueing and quotas"]
      CQA["Queue A<br/>guaranteed: 12 GPUs"]
      CQB["Queue B<br/>guaranteed: 8 GPUs"]
      CQC["Queue C<br/>guaranteed: 4 GPUs"]
      COH["Shared cohort: unused guarantee can be borrowed,<br/>and is reclaimed when its owner needs it"]
      CQA --- COH
      CQB --- COH
      CQC --- COH
    end
    Q --> SCHED["Scheduler admits a job only when its whole gang fits"]
    SCHED --> NODES
    subgraph NODES["GPU node pools"]
      direction LR
      P1["Pool: large GPUs<br/>training, on-demand or reserved"]
      P2["Pool: mid GPUs<br/>inference, mixed spot"]
      P3["Pool: shared small GPUs<br/>time-sliced or partitioned"]
    end
    NODES --> MET[("Utilisation, queue wait, cost per team")]
```

## How a job gets admitted

```mermaid
sequenceDiagram
    participant U as Researcher
    participant Q as Queue (team quota)
    participant S as Scheduler
    participant N as Nodes
    U->>Q: Submit a job needing 8 GPUs as one gang
    Q->>Q: Is the team within its guarantee?
    alt within guarantee
      Q->>S: Admit
    else over guarantee but cohort has idle GPUs
      Q->>S: Admit by borrowing (can be preempted later)
    else nothing free
      Q-->>U: Wait in queue (position and estimate shown)
    end
    S->>N: Place all 8 together, or none
    N-->>U: Running
```

## Concepts, simply

| Term | Plain meaning |
|---|---|
| **Gang scheduling** | All workers of a distributed job start together, or not at all. Half-started jobs waste GPUs while waiting for the rest |
| **Quota / guarantee** | The share a team can always get |
| **Borrowing** | Using another team's idle share, with the right to be reclaimed |
| **Preemption** | Stopping a borrowing or low-priority job when the owner needs capacity back. Needs checkpointing |
| **Time-slicing** | Several pods share one GPU in turns. Simple, no memory isolation |
| **Hardware partitioning** | A GPU split into isolated slices (where supported). Memory-isolated, fixed sizes |
| **Topology awareness** | Place multi-GPU jobs on GPUs connected by fast links, in the same zone |

## Components and decisions

| Component | Decision | Why |
|---|---|---|
| **Queueing and quotas** | A job-queueing layer with per-team queues and a shared cohort (Kueue-style) | Fair share and borrowing without replacing the scheduler |
| **GPU enablement** | Device plugin and operator; node labels by GPU type | Pods request `gpu` as a resource; the right card is chosen by label |
| **Pools** | Separate pools for training, inference and shared small workloads | Different failure and cost profiles |
| **Taints** | GPU nodes tainted so only GPU workloads land | Never waste a GPU node on a web pod |
| **Sharing** | Time-slicing for dev notebooks; hardware partitions for small production models where supported | Matches isolation to risk |
| **Priority** | Inference above training above experiments | A customer-facing model must not wait behind an experiment |
| **Checkpointing** | Training jobs checkpoint regularly | Preemption and spot interruption cost minutes, not days |
| **Visibility** | Per-team dashboard: guaranteed, used, borrowed, wait time, cost | Turns "we need more" into evidence |

## Build it in phases

| Phase | Build | Done when |
|---|---|---|
| **1. Simulate** | Run the queueing layer with fake GPU resources on a local cluster | Three queues with quotas; jobs borrow and get reclaimed in a test |
| **2. Measure** | Capture utilisation and wait time per queue | A one-page report per team |
| **3. Priorities** | Add priority classes for inference, training, experiments | An inference deployment preempts an experiment |
| **4. Gang jobs** | Submit a multi-worker job that needs all-or-nothing | No half-started jobs hold GPUs |
| **5. Sharing** | Time-slicing for notebooks | Four notebooks share one card |
| **6. Chargeback** | Cost per team from utilisation and price | A monthly table that finance can read |

## Numbers (illustrative)

| Item | Example | Note |
|---|---|---|
| Total GPUs | 40 | Assumption |
| Guarantees | A 20, B 12, C 8 | Sum equals the pool |
| Target utilisation | Above 60% on average before buying more | A common sanity bar; set your own |
| Idle detection | A GPU under 10% for a day is a reclaim candidate | Policy choice |

## Failure modes

| What fails | Effect | Mitigation |
|---|---|---|
| Borrowers never give back | Owner starves | Preemption with a grace period; checkpointing required |
| Preempting a job with no checkpoint | Days of work lost | Mandatory checkpoint interval for borrowing jobs |
| Fragmentation: free GPUs scattered across nodes | Big jobs cannot start | Topology-aware placement; defragment by consolidating |
| Priority inversion: low-priority holds a key resource | Inference stalls | Priorities apply to all shared resources, not only GPUs |
| Quota set once, never revisited | Waste and unfairness | Quarterly review driven by the usage data |
| Time-sliced GPUs without memory isolation | One pod can crash neighbours | Only for trusted, low-risk workloads; partition for production |

## Alternatives and trade-offs

| Option | Good | Bad |
|---|---|---|
| **Queueing layer with quotas and cohorts (this)** | Fair, transparent, works with standard Kubernetes | A new component to run |
| Static GPU nodes per team | Simple, predictable | Idle waste, no borrowing |
| A batch scheduler built for HPC | Rich features | Different operations model |
| Managed ML platform | Least to run | Less control, platform lock-in |

## Interview talking points

- "GPUs are a **shared scarce resource**, so I treat them like a budget: guarantees, borrowing, and a chargeback report."
- "Gang scheduling prevents **half-started jobs** from holding cards while they wait for the rest."
- "I would not buy more GPUs until **utilisation data** says the pool is the limit. Usually it is placement and idle time."
- "Preemption is only acceptable if jobs **checkpoint**. I make that a rule of admission."

## Related

[03 Serving on Kubernetes](03-llm-serving-on-kubernetes.md) · [08 Observability and cost](08-llm-observability-and-cost.md) · [learn-by-building list 7](https://github.com/guhasourav1990-art/learn-by-building/blob/main/07-industry-ai-infrastructure.md)
