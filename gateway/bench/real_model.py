#!/usr/bin/env python3
"""Phase 7 benchmark: a real model, served directly and through the gateway.

Direct (streaming) gives time to first token and decode speed. Through the gateway
(non-streaming in v0.1) gives end-to-end latency and the gateway's added cost on a real
model. Prints a Markdown table to paste into the README.

Usage:
  python bench/real_model.py --direct http://localhost:11434 --upstream-model llama3.2:1b \
      --gateway http://localhost:8080 --token demo-payments-token --model local-llama -n 10
"""

import argparse
import json
import platform
import statistics
import time

import httpx

PROMPTS = [
    "Explain what a Kubernetes readiness probe is in two sentences.",
    "Give three reasons to pin container images by digest.",
    "What does a Terraform plan show? Answer briefly.",
    "Name two risks of long-lived cloud credentials in CI.",
    "Summarise blue-green deployment in one paragraph.",
]


def direct_stream(client, base, model, prompt, max_tokens):
    """One streamed call. Returns (ttft_s, total_s, completion_tokens)."""
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": 0.2,
    }
    start = time.perf_counter()
    ttft, chunks, usage = None, 0, None
    with client.stream("POST", f"{base}/v1/chat/completions", json=body) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            data = json.loads(line[6:])
            if data.get("usage"):
                usage = data["usage"]
            for ch in data.get("choices", []):
                if ch.get("delta", {}).get("content"):
                    chunks += 1
                    if ttft is None:
                        ttft = time.perf_counter() - start
    total = time.perf_counter() - start
    tokens = (usage or {}).get("completion_tokens") or chunks
    return ttft or total, total, tokens


def via_gateway(client, base, token, model, prompt, max_tokens):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    start = time.perf_counter()
    r = client.post(f"{base}/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {token}"})
    total = time.perf_counter() - start
    r.raise_for_status()
    return total, r.json()["usage"]["completion_tokens"], r.headers.get("x-gateway-provider")


def p(values, q):
    s = sorted(values)
    return s[min(len(s) - 1, int(round(q / 100 * (len(s) - 1))))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--direct", required=True)
    ap.add_argument("--upstream-model", required=True)
    ap.add_argument("--gateway", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--model", default="local-llama")
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("--max-tokens", type=int, default=128)
    a = ap.parse_args()

    with httpx.Client(timeout=300) as c:
        direct_stream(c, a.direct, a.upstream_model, "warm up", 8)  # loads the model; not counted
        d = [direct_stream(c, a.direct, a.upstream_model, PROMPTS[i % 5], a.max_tokens) for i in range(a.n)]
        g = [via_gateway(c, a.gateway, a.token, a.model, PROMPTS[i % 5], a.max_tokens) for i in range(a.n)]

    ttft = [x[0] for x in d]
    d_total = [x[1] for x in d]
    decode = [x[2] / (x[1] - x[0]) for x in d if x[1] > x[0] and x[2] > 1]
    g_total = [x[0] for x in g]
    g_tps = [x[1] / x[0] for x in g if x[0] > 0]
    providers = {x[2] for x in g}

    print(f"Model: {a.upstream_model} · requests per side: {a.n} · max_tokens: {a.max_tokens} · sequential")
    print(f"Machine: {platform.platform()} · {platform.processor() or platform.machine()}")
    print(f"Gateway provider header seen: {', '.join(sorted(p for p in providers if p))}")
    print()
    print("| Measure | p50 | p95 |")
    print("|---|---|---|")
    print(f"| Time to first token, direct (s) | {p(ttft, 50):.2f} | {p(ttft, 95):.2f} |")
    print(f"| Decode speed, direct (tokens/s) | {p(decode, 50):.1f} | {p(decode, 5):.1f} (slowest 5%) |")
    print(f"| Full response, direct (s) | {p(d_total, 50):.2f} | {p(d_total, 95):.2f} |")
    print(f"| Full response, through gateway (s) | {p(g_total, 50):.2f} | {p(g_total, 95):.2f} |")
    print(f"| Throughput through gateway (tokens/s) | {p(g_tps, 50):.1f} | {p(g_tps, 5):.1f} (slowest 5%) |")
    added_ms = (p(g_total, 50) - p(d_total, 50)) * 1000
    print(f"| Gateway added, full response (ms) | {added_ms:.0f} | (noise at this size) |")
    print()
    print(f"mean TTFT {statistics.mean(ttft):.2f}s, mean decode {statistics.mean(decode):.1f} tok/s")


if __name__ == "__main__":
    main()
