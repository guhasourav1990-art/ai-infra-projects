"""The gateway service: an OpenAI-compatible /v1/chat/completions front door for many teams.

Order of checks for each request: identify the team, rate limit, policy (allowed model,
size, secrets), token budget, cache, then route with failover, then meter.
"""

from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import config as cfg
from .cache import ExactCache
from .guards import Limits, Rejected, check_policy, estimate_tokens, identify
from .metering import Meter
from .routing import AllRoutesFailed, Circuits, complete


def _prompt_text(payload: dict) -> str:
    parts = []
    for m in payload.get("messages") or []:
        content = m.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):  # OpenAI content parts
            parts.extend(p.get("text", "") for p in content if isinstance(p, dict))
    return "\n".join(parts)


def _error(status: int, code: str, message: str, retry_after: int | None = None) -> JSONResponse:
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=headers)


def create_app(settings: cfg.Settings, client: httpx.AsyncClient | None = None) -> FastAPI:
    meter = Meter()
    limits = Limits()
    circuits = Circuits(settings.breaker)
    cache = ExactCache(settings.cache.ttl_seconds, settings.cache.max_entries)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.client = client or httpx.AsyncClient()
        yield
        if client is None:
            await app.state.client.aclose()

    app = FastAPI(title="llm-gateway", version="0.1.0", lifespan=lifespan)
    app.state.meter, app.state.limits, app.state.circuits = meter, limits, circuits
    app.state.client = client  # tests inject a client; otherwise lifespan creates one

    @app.exception_handler(Rejected)
    async def _rejected(_: Request, e: Rejected):
        return _error(e.status, e.code, e.message, e.retry_after)

    @app.get("/livez")
    async def livez():
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz():
        # Ready while at least one provider is not circuit-open.
        names = [p.name for p in settings.providers]
        healthy = [n for n in names if not circuits.is_open(n)]
        body = {"status": "ok" if healthy else "degraded", "circuits": circuits.snapshot()}
        return JSONResponse(body, status_code=200 if healthy else 503)

    @app.get("/metrics")
    async def metrics():
        return Response(generate_latest(meter.registry), media_type=CONTENT_TYPE_LATEST)

    @app.get("/v1/models")
    async def models(authorization: str | None = Header(default=None)):
        team = identify(settings, authorization)
        return {
            "object": "list",
            "data": [{"id": m, "object": "model", "owned_by": "gateway"} for m in team.allowed_models],
        }

    @app.get("/v1/usage")
    async def usage(authorization: str | None = Header(default=None)):
        team = identify(settings, authorization)
        return {
            "team": team.name,
            "spent_tokens_today": limits.spent_today(team),
            "daily_token_budget": team.daily_token_budget,
            "by_model": meter.usage(team.name),
        }

    @app.post("/v1/chat/completions")
    async def chat(request: Request, authorization: str | None = Header(default=None)):
        started = time.perf_counter()
        team = identify(settings, authorization)
        payload = await request.json()
        model_name = payload.get("model", "")
        if payload.get("stream"):
            raise Rejected(400, "stream_not_supported", "streaming is not supported in v0.1")
        try:
            limits.take_request(team)
            model = settings.model(model_name)
            if model is None:
                raise Rejected(404, "unknown_model", f"no model named {model_name}")
            prompt = _prompt_text(payload)
            check_policy(settings.policy, team, model_name, prompt)
            limits.check_budget(team, estimate_tokens(prompt, payload.get("max_tokens")))
        except Rejected as e:
            meter.rejected(team.name, model_name, e.code)
            raise

        key = cache.key(team.name, payload) if settings.cache.enabled else None
        if (hit := cache.get(key)) is not None:
            meter.record(team.name, model, "cache", hit.get("usage", {}), cached=True)
            meter.overhead.observe(time.perf_counter() - started)
            return JSONResponse(hit, headers={"X-Gateway-Cache": "hit"})

        before_call = time.perf_counter()
        try:
            result = await complete(settings, circuits, request.app.state.client, model, payload)
        except AllRoutesFailed as e:
            meter.rejected(team.name, model_name, "all_routes_failed")
            return _error(502, "all_routes_failed", "every route for this model failed: " + "; ".join(e.attempts))
        except httpx.HTTPStatusError as e:
            meter.rejected(team.name, model_name, "upstream_rejected")
            return _error(e.response.status_code, "upstream_rejected", e.response.text[:500])
        after_call = time.perf_counter()

        body = result.body
        body["model"] = model_name  # clients see the gateway name, not the provider's
        usage = body.get("usage") or {}
        limits.charge(
            team, int(usage.get("total_tokens") or usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
        )
        cost = meter.record(team.name, model, result.route.provider, usage, cached=False)
        if result.route is not model.routes[0]:
            meter.failovers.labels(model_name, result.route.provider).inc()
        cache.put(key, body)
        done = time.perf_counter()
        meter.latency.labels(model_name).observe(done - started)
        meter.overhead.observe((before_call - started) + (done - after_call))
        return JSONResponse(
            body,
            headers={
                "X-Gateway-Provider": result.route.provider,
                "X-Gateway-Cost-USD": f"{cost:.6f}",
                "X-Gateway-Cache": "miss",
            },
        )

    return app


def app_from_env() -> FastAPI:
    """Entry point for uvicorn --factory: reads GATEWAY_CONFIG (default ./config.yaml)."""
    return create_app(cfg.load(os.environ.get("GATEWAY_CONFIG", "config.yaml")))
