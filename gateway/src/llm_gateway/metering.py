"""Prometheus metrics and per-team usage: who used which model, how many tokens, what it cost."""

from __future__ import annotations

from collections import defaultdict

from prometheus_client import CollectorRegistry, Counter, Histogram

from .config import Model


class Meter:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.requests = Counter(
            "gateway_requests_total",
            "Requests by outcome",
            ["team", "model", "provider", "outcome"],
            registry=self.registry,
        )
        self.tokens = Counter(
            "gateway_tokens_total", "Tokens by direction", ["team", "model", "direction"], registry=self.registry
        )
        self.cost = Counter(
            "gateway_cost_usd_total",
            "Estimated cost in USD from configured prices",
            ["team", "model"],
            registry=self.registry,
        )
        self.latency = Histogram(
            "gateway_request_seconds",
            "End-to-end request time",
            ["model"],
            registry=self.registry,
            buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
        )
        self.overhead = Histogram(
            "gateway_overhead_seconds",
            "Time spent in the gateway itself, excluding the provider call",
            registry=self.registry,
            buckets=(0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1),
        )
        self.failovers = Counter(
            "gateway_failovers_total",
            "Requests served by a fallback route",
            ["model", "provider"],
            registry=self.registry,
        )
        self._usage: dict[str, dict[str, dict[str, float]]] = defaultdict(
            lambda: defaultdict(
                lambda: {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "cache_hits": 0}
            )
        )

    def record(self, team: str, model: Model, provider: str, usage: dict, cached: bool) -> float:
        tin = int(usage.get("prompt_tokens", 0))
        tout = int(usage.get("completion_tokens", 0))
        cost = 0.0 if cached else (tin * model.usd_per_1k_input + tout * model.usd_per_1k_output) / 1000
        self.requests.labels(team, model.name, provider, "cache_hit" if cached else "ok").inc()
        if not cached:
            self.tokens.labels(team, model.name, "input").inc(tin)
            self.tokens.labels(team, model.name, "output").inc(tout)
            self.cost.labels(team, model.name).inc(cost)
        u = self._usage[team][model.name]
        u["requests"] += 1
        u["cache_hits"] += int(cached)
        if not cached:
            u["input_tokens"] += tin
            u["output_tokens"] += tout
            u["cost_usd"] = round(u["cost_usd"] + cost, 6)
        return cost

    def rejected(self, team: str, model: str, code: str) -> None:
        self.requests.labels(team, model, "-", code).inc()

    def usage(self, team: str) -> dict:
        return {m: dict(v) for m, v in self._usage.get(team, {}).items()}
