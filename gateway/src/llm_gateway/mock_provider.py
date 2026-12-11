"""A fake OpenAI-compatible provider for tests, local demos and overhead benchmarks.

Deterministic replies and token counts. Environment knobs (for demos):
MOCK_LATENCY_MS (default 0) and MOCK_FAIL (set to 1 to answer HTTP 503).
"""

from __future__ import annotations

import asyncio
import json
import os
import time

from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse


async def _sse(reply: str, pt: int, ct: int, model: str | None):
    """OpenAI-style server-sent events: one chunk per word, then usage, then [DONE]."""
    for word in reply.split(" "):
        chunk = {
            "object": "chat.completion.chunk",
            "model": model,
            "choices": [{"index": 0, "delta": {"content": word + " "}}],
        }
        yield f"data: {json.dumps(chunk)}\n\n"
        await asyncio.sleep(0.002)
    usage = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
    yield f"data: {json.dumps({'object': 'chat.completion.chunk', 'choices': [], 'usage': usage})}\n\n"
    yield "data: [DONE]\n\n"


def create_mock(name: str = "mock", latency_ms: float | None = None, fail: bool | None = None) -> FastAPI:
    app = FastAPI(title=f"mock-provider-{name}")
    app.state.calls = 0
    app.state.fail = fail if fail is not None else os.environ.get("MOCK_FAIL") == "1"
    app.state.latency_ms = latency_ms if latency_ms is not None else float(os.environ.get("MOCK_LATENCY_MS", 0))

    @app.post("/v1/chat/completions")
    async def chat(payload: dict):
        app.state.calls += 1
        if app.state.latency_ms:
            await asyncio.sleep(app.state.latency_ms / 1000)
        if app.state.fail:
            return JSONResponse({"error": "provider unavailable"}, status_code=503)
        prompt = " ".join(str(m.get("content", "")) for m in payload.get("messages", []))
        reply = f"[{name}] echo: {prompt[:200]}"
        pt, ct = max(1, len(prompt) // 4), max(1, len(reply) // 4)
        if payload.get("stream"):
            return StreamingResponse(_sse(reply, pt, ct, payload.get("model")), media_type="text/event-stream")
        return {
            "id": f"mock-{app.state.calls}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": payload.get("model"),
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": reply}}],
            "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct},
        }

    return app


app = create_mock(os.environ.get("MOCK_NAME", "mock"))
