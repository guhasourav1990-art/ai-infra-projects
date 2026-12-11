"""Exact-match response cache, scoped per team so one team never sees another's answers."""

from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict


class ExactCache:
    def __init__(self, ttl_seconds: int, max_entries: int, clock=time.monotonic):
        self.ttl, self.max, self.clock = ttl_seconds, max_entries, clock
        self._data: OrderedDict[str, tuple[float, dict]] = OrderedDict()

    @staticmethod
    def key(team: str, payload: dict) -> str | None:
        # Sampling with temperature > 0 is meant to vary, so only deterministic calls are cached.
        if payload.get("temperature", 1) != 0 or payload.get("stream"):
            return None
        relevant = {k: payload.get(k) for k in ("model", "messages", "max_tokens", "top_p", "stop")}
        blob = json.dumps({"team": team, **relevant}, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()

    def get(self, key: str | None) -> dict | None:
        if key is None or key not in self._data:
            return None
        stored, body = self._data[key]
        if self.clock() - stored > self.ttl:
            del self._data[key]
            return None
        self._data.move_to_end(key)
        return body

    def put(self, key: str | None, body: dict) -> None:
        if key is None:
            return
        self._data[key] = (self.clock(), body)
        self._data.move_to_end(key)
        while len(self._data) > self.max:
            self._data.popitem(last=False)
