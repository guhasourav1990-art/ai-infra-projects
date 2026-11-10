# 01. AIDLC: an infrastructure copilot that opens reviewed pull requests

> **Status: 🎯 designed, not built.** Nothing here has run. The design follows patterns from the [platform-architecture AI orchestrator layer](https://github.com/guhasourav1990-art/platform-architecture/blob/main/docs/03-multi-account-ai-platform-aws/layers/08-ai-orchestrator/README.md). Numbers are design targets.

## What AIDLC means

**AIDLC, the AI Development Lifecycle,** is software delivery in which an AI takes part in every stage (plan, build, review, deploy, operate) **under the same controls as a human.** The AI is a fast junior engineer with no special permissions: it can propose, never bypass.

For infrastructure, that means: a person asks in plain language, and the result is a **normal pull request** that goes through the same checks, the same review, and the same pipeline as anything else.

## The problem

> A product engineer needs "a queue for the orders service, with a dead-letter queue, encrypted, in dev and stage." Today that means finding the right module, learning its inputs, copying an example, getting naming and tags right, and waiting for review. It takes a day, and the platform team answers the same questions again next week.

| Pain | Who feels it |
|---|---|
| Learning the module library is slow | Product engineers |
| Mistakes in names, tags, sizes are found in review, not before | Reviewers |
| The platform team is a help desk for "how do I call this module" | Platform team |
| AI tools that write raw Terraform bypass the paved road | Security |

## What it solves, and how it makes infrastructure easier

| Before | With the copilot |
|---|---|
| Read the contract, copy an example, edit | Describe the need in a sentence |
| Free-form resources slip in | **Only approved modules** can be used; if none fits, it stops and asks for a module |
| Review catches naming and tagging mistakes | The module composes names and tags; the checks run **before** a human looks |
| Platform team answers questions | Platform team reviews finished, valid pull requests |
| An AI with credentials is a risk | The AI has **no cloud credentials**. It can only open a pull request |

## Architecture

```mermaid
flowchart TB
    U(["Engineer: plain-language request"]) --> INT["1. Understand<br/>extract product, environments, capabilities, sizes"]
    INT --> SEL["2. Select modules<br/>only from the approved library, by contract"]
    SEL --> GEN["3. Generate the change<br/>module calls and inputs in the product repository"]
    GEN --> CHK["4. Check, same as any pull request<br/>fmt · validate · policy · security scan · mocked tests · plan"]
    CHK -- "fails: fix and retry, capped" --> GEN
    CHK -- "passes" --> PR["5. Open a pull request<br/>with the plan and the reasoning"]
    PR --> REV{"6. Human review"}
    REV --> PIPE["7. The normal pipeline applies it<br/>dev, stage, then prod under change control"]
    LIB[("Module library and contracts<br/>the only source of truth for what exists")] --> SEL
    POL[("Policy rules and naming standards")] --> CHK
    NOMOD["No module fits"] -.-> ESC["Stops: files a request for a new module"]
    SEL -.-> NOMOD
```

## One request, step by step

```mermaid
sequenceDiagram
    participant E as Engineer
    participant C as Copilot
    participant L as Module library
    participant R as Product repository
    participant CI as Checks
    participant H as Human reviewer
    E->>C: "A queue for orders, with a dead-letter queue, in dev and stage"
    C->>L: Which capability matches? (reads contracts)
    L-->>C: queue module, inputs: name, environment, tags
    C->>R: Branch with module call, pinned to a release tag
    R->>CI: Pull request triggers fmt, validate, scan, plan
    CI-->>C: Plan shows two queues, nothing replaced
    C->>R: Opens the pull request with plan and reasoning
    R->>H: Review request
    H-->>R: Approve
    Note over C,H: The copilot never holds cloud credentials. Applying is the pipeline's job.
```

## Components and the decisions inside them

| Component | Job | Design decision |
|---|---|---|
| **Intent extractor** | Turns text into a structured request | Output must match a schema; ambiguous requests produce a question, not a guess |
| **Module selector** | Maps needs to modules | Reads the **contracts**, not the code. Refuses anything outside the library |
| **Generator** | Writes module calls | Templates plus the model for inputs only. It cannot write raw resources |
| **Check runner** | Runs the exact checks a human's change would face | Same scripts, same versions, as CI. No special path |
| **PR opener** | Creates the pull request | Includes the plan, which modules, and why. Labelled as AI-assisted |
| **Audit log** | Who asked what, what was produced | Request, prompt version, model version, outcome, reviewer |

## Guardrails (what keeps it safe)

1. **No cloud credentials.** The copilot's only write is a pull request.
2. **Closed vocabulary.** It may only call modules in the library, at released versions.
3. **Same gates as humans.** No exemption from review or checks.
4. **Capped retries.** Three attempts, then it hands over with the failure output.
5. **Untrusted input is data.** Text from tickets or chat is never executed as instruction beyond the request itself ([guardrails guide](06-agent-guardrails-and-mcp-gateway.md)).
6. **Human approves prod.** Always.

## Build it in phases

| Phase | Build | Done when |
|---|---|---|
| **1. Read-only advisor** | Given a request, prints which module and inputs it would use, with the contract excerpt | It picks the right module for 20 hand-written requests |
| **2. Generate and check locally** | Writes module calls into a scratch copy and runs `scripts/check.sh` | 15 of 20 requests produce a change that passes all checks first time |
| **3. Open pull requests** | Opens a PR with plan and reasoning | A reviewer can approve without opening the library docs |
| **4. Evaluate continuously** | Eval set of requests with expected modules and inputs, run on every prompt or model change ([eval-gated rollout](07-eval-gated-model-rollout.md)) | A regression in selection accuracy blocks the change |
| **5. Measure adoption** | Track requests, first-pass pass rate, review edits, time saved | Numbers reviewed monthly |

## Measures (targets to adopt, not results)

| Measure | Why it matters |
|---|---|
| First-pass check success rate | Is it producing valid changes |
| Module selection accuracy on the eval set | Is it choosing correctly |
| Share of pull requests approved without edits | Is it saving review time |
| Policy-violation rate (should be 0 reaching review) | Are the gates working |
| Cost per request | The AI must be cheaper than the day it replaces |

## Failure modes

| What goes wrong | Detection | Mitigation |
|---|---|---|
| Picks the wrong module | Eval set, reviewer comment | Contract-based selection, ask when unsure |
| Invents a module that does not exist | Library lookup fails | Closed vocabulary: unknown means stop |
| Produces valid but wasteful sizing | Cost estimate in the plan | Default sizes by environment; large sizes need a reason |
| Prompt injection in the request text | Output validation, no credentials | The worst case is a bad pull request that a human rejects |
| Reviewers rubber-stamp AI pull requests | Review depth sampling | Same review rules; AI label shown; random deep audits |
| Model update silently changes behaviour | Eval set on every change | Pin model and prompt versions |

## Alternatives and trade-offs

| Option | Good | Bad |
|---|---|---|
| **Copilot over a module library (this)** | Safe by construction, teaches the library | Limited to what the library offers |
| Raw Terraform generation by a model | Flexible | Bypasses the paved road; unreviewable at scale |
| A form or portal | Predictable | Needs building and maintaining per capability |
| Better documentation only | Cheap | Still slow; still a help desk |

## Interview talking points

- "AIDLC means the AI sits **inside** the existing controls. It cannot do anything a new joiner could not."
- "I constrained the model to a **closed vocabulary**: the module contracts. Unknown means stop and ask. That is what makes it safe to adopt."
- "The AI holds **no credentials**. The blast radius of a bad answer is one pull request."
- "I treat it like any service: an **eval set**, pinned versions, and a metric for first-pass success."
- "I would not claim time saved until I measured it. The design includes the measurement."

## Related

[Platform architecture: AI orchestrator layer](https://github.com/guhasourav1990-art/platform-architecture/blob/main/docs/03-multi-account-ai-platform-aws/layers/08-ai-orchestrator/README.md) · [terraform-modules](https://github.com/guhasourav1990-art/terraform-modules) (the library it reads) · [example-product](https://github.com/guhasourav1990-art/example-product) (what it would edit)
