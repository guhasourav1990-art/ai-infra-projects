#!/usr/bin/env python3
"""Measure what the gateway adds on top of a provider call.

Sends the same requests directly to a mock provider and through the gateway, then
reports latency percentiles for both and the difference. Cache is defeated (each
prompt is unique), so every gateway request does the full path: identify, limits,
policy, budget, route, meter.

Usage: python bench/overhead.py --gateway http://localhost:8080 --direct http://localhost:8001 \
           --token demo-payments-token --model chat-small -n 500 -c 10
"""

import argparse
import asyncio
import statistics
import time

import httpx


def pct(values, p):
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))] * 1000


async def run(url, headers, model, n, concurrency, tag):
    sem = asyncio.Semaphore(concurrency)
    times, errors = [], 0
    async with httpx.AsyncClient(timeout=30) as client:

        async def one(i):
            nonlocal errors
            body = {"model": model, "messages": [{"role": "user", "content": f"{tag} request {i} {time.time_ns()}"}]}
            async with sem:
                t = time.perf_counter()
                r = await client.post(f"{url}/v1/chat/completions", json=body, headers=headers)
                dt = time.perf_counter() - t
            if r.status_code == 200:
                times.append(dt)
            else:
                errors += 1

        await asyncio.gather(*(one(i) for i in range(20)))  # warm-up, discarded
        times.clear()
        start = time.perf_counter()
        await asyncio.gather(*(one(i) for i in range(n)))
        wall = time.perf_counter() - start
    return times, errors, wall


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gateway", required=True)
    ap.add_argument("--direct", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--model", default="chat-small")
    ap.add_argument("--upstream-model", default="small-v1")
    ap.add_argument("-n", type=int, default=500)
    ap.add_argument("-c", type=int, default=10)
    a = ap.parse_args()

    d, de, dw = await run(a.direct, {}, a.upstream_model, a.n, a.c, "direct")
    g, ge, gw = await run(a.gateway, {"Authorization": f"Bearer {a.token}"}, a.model, a.n, a.c, "gateway")

    print(f"requests per side: {a.n}, concurrency: {a.c}, errors: direct {de}, gateway {ge}")
    print("| Path | p50 ms | p95 ms | p99 ms | mean ms | requests/s |")
    print("|---|---|---|---|---|---|")
    for name, t, w in (("Direct to provider", d, dw), ("Through gateway", g, gw)):
        print(
            f"| {name} | {pct(t, 50):.2f} | {pct(t, 95):.2f} | {pct(t, 99):.2f} "
            f"| {statistics.mean(t) * 1000:.2f} | {len(t) / w:.0f} |"
        )
    print(
        f"| **Added by gateway** | {pct(g, 50) - pct(d, 50):.2f} | {pct(g, 95) - pct(d, 95):.2f} "
        f"| {pct(g, 99) - pct(d, 99):.2f} | {(statistics.mean(g) - statistics.mean(d)) * 1000:.2f} | |"
    )


if __name__ == "__main__":
    asyncio.run(main())
