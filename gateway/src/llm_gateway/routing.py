"""Send a request to the first healthy provider route; fail over on provider errors.

A small circuit breaker per provider skips one that keeps failing, so a dead
provider costs one timeout per cooldown instead of one per request.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import httpx

from .config import Breaker, Model, Route, Settings


@dataclass
class _Circuit:
    failures: int = 0
    open_until: float = 0.0


@dataclass
class Circuits:
    breaker: Breaker
    clock: callable = time.monotonic
    _state: dict[str, _Circuit] = field(default_factory=dict)

    def is_open(self, provider: str) -> bool:
        return self._state.get(provider, _Circuit()).open_until > self.clock()

    def success(self, provider: str) -> None:
        self._state[provider] = _Circuit()

    def failure(self, provider: str) -> None:
        c = self._state.setdefault(provider, _Circuit())
        c.failures += 1
        if c.failures >= self.breaker.failure_threshold:
            c.open_until = self.clock() + self.breaker.cooldown_seconds
            c.failures = 0

    def snapshot(self) -> dict[str, str]:
        return {p: ("open" if self.is_open(p) else "closed") for p in self._state}


class AllRoutesFailed(Exception):
    def __init__(self, attempts: list[str]):
        super().__init__("; ".join(attempts))
        self.attempts = attempts


@dataclass
class Result:
    body: dict
    route: Route
    attempts: list[str]


def _retryable(status: int) -> bool:
    return status == 429 or status >= 500


async def complete(
    settings: Settings, circuits: Circuits, client: httpx.AsyncClient, model: Model, payload: dict
) -> Result:
    attempts: list[str] = []
    for route in model.routes:
        if circuits.is_open(route.provider):
            attempts.append(f"{route.provider}: circuit open, skipped")
            continue
        provider = settings.provider(route.provider)
        headers = {"Authorization": f"Bearer {key}"} if (key := provider.api_key()) else {}
        try:
            r = await client.post(
                f"{provider.base_url.rstrip('/')}/chat/completions",
                json={**payload, "model": route.upstream_model},
                headers=headers,
                timeout=provider.timeout_seconds,
            )
        except httpx.HTTPError as e:
            circuits.failure(route.provider)
            attempts.append(f"{route.provider}: {type(e).__name__}")
            continue
        if _retryable(r.status_code):
            circuits.failure(route.provider)
            attempts.append(f"{route.provider}: HTTP {r.status_code}")
            continue
        circuits.success(route.provider)
        if r.status_code >= 400:
            # The caller's request was bad (4xx other than 429): failing over will not help.
            raise httpx.HTTPStatusError(r.text, request=r.request, response=r)
        attempts.append(f"{route.provider}: ok")
        return Result(r.json(), route, attempts)
    raise AllRoutesFailed(attempts)
