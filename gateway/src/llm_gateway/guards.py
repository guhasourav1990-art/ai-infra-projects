"""The checks a request passes before it may reach a provider: identity, limits, policy."""

from __future__ import annotations

import hmac
import re
import threading
import time
from dataclasses import dataclass, field

from .config import Policy, Settings, Team, hash_token


class Rejected(Exception):
    """A request the gateway refuses. Carries the HTTP status and an error code."""

    def __init__(self, status: int, code: str, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.retry_after = status, code, message, retry_after


def identify(settings: Settings, authorization: str | None) -> Team:
    if not authorization or not authorization.startswith("Bearer "):
        raise Rejected(401, "missing_token", "send Authorization: Bearer <team token>")
    digest = hash_token(authorization.removeprefix("Bearer ").strip())
    for team in settings.teams:
        if hmac.compare_digest(digest, team.token_sha256):
            return team
    raise Rejected(401, "invalid_token", "unknown team token")


@dataclass
class _Bucket:
    tokens: float
    updated: float


@dataclass
class Limits:
    """Per-team request rate (token bucket) and daily token budget, in memory.

    In memory is a deliberate v1 choice: one replica, no extra dependency.
    Several replicas need a shared store; see system-design design 02.
    """

    clock: callable = time.monotonic
    day: callable = lambda: time.strftime("%Y-%m-%d", time.gmtime())
    _buckets: dict[str, _Bucket] = field(default_factory=dict)
    _spent: dict[tuple[str, str], int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def take_request(self, team: Team) -> None:
        rate = team.requests_per_minute / 60.0
        now = self.clock()
        with self._lock:
            b = self._buckets.get(team.name) or _Bucket(team.requests_per_minute, now)
            b.tokens = min(team.requests_per_minute, b.tokens + (now - b.updated) * rate)
            b.updated = now
            if b.tokens < 1:
                self._buckets[team.name] = b
                raise Rejected(
                    429,
                    "rate_limited",
                    "request rate limit reached",
                    retry_after=max(1, int((1 - b.tokens) / rate) + 1),
                )
            b.tokens -= 1
            self._buckets[team.name] = b

    def spent_today(self, team: Team) -> int:
        return self._spent.get((team.name, self.day()), 0)

    def check_budget(self, team: Team, estimated_tokens: int) -> None:
        if self.spent_today(team) + estimated_tokens > team.daily_token_budget:
            raise Rejected(
                429, "budget_exhausted", f"daily token budget of {team.daily_token_budget} would be exceeded"
            )

    def charge(self, team: Team, tokens: int) -> None:
        key = (team.name, self.day())
        with self._lock:
            self._spent[key] = self._spent.get(key, 0) + tokens


# Shapes of credentials that must never be sent to a model provider.
SECRET_PATTERNS = {
    "aws_access_key": re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "api_key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
}


def check_policy(policy: Policy, team: Team, model: str, prompt_text: str) -> None:
    if model not in team.allowed_models:
        raise Rejected(403, "model_not_allowed", f"team {team.name} may not use model {model}")
    if len(prompt_text) > policy.max_prompt_chars:
        raise Rejected(413, "prompt_too_large", f"prompt over {policy.max_prompt_chars} characters")
    if policy.block_secrets:
        for kind, pattern in SECRET_PATTERNS.items():
            if pattern.search(prompt_text):
                raise Rejected(
                    400, "secret_detected", f"prompt looks like it contains a credential ({kind}); not forwarded"
                )


def estimate_tokens(prompt_text: str, max_tokens: int | None) -> int:
    """Rough pre-flight estimate (about 4 characters a token) used only for the budget check.

    The real count comes from the provider's usage field after the call.
    """
    return len(prompt_text) // 4 + (max_tokens or 256)
