"""Gateway configuration: teams, providers and models, loaded from one YAML file.

Secrets never live in the file. Team tokens are stored as SHA-256 hashes, and
provider API keys are read from environment variables named in the file.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator


class Team(BaseModel):
    name: str
    token_sha256: str = Field(description="sha256 hex of the team's bearer token")
    allowed_models: list[str]
    requests_per_minute: int = Field(gt=0)
    daily_token_budget: int = Field(gt=0)


class Provider(BaseModel):
    name: str
    base_url: str = Field(description="OpenAI-compatible base URL, e.g. http://ollama:11434/v1")
    api_key_env: str | None = Field(default=None, description="env var holding the key, if any")
    timeout_seconds: float = 30.0

    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env) if self.api_key_env else None


class Route(BaseModel):
    provider: str
    upstream_model: str


class Model(BaseModel):
    name: str = Field(description="the name clients ask for")
    routes: list[Route] = Field(min_length=1, description="tried in order; later ones are fallbacks")
    usd_per_1k_input: float = 0.0
    usd_per_1k_output: float = 0.0


class Policy(BaseModel):
    max_prompt_chars: int = 32_000
    block_secrets: bool = True


class Cache(BaseModel):
    enabled: bool = True
    ttl_seconds: int = 300
    max_entries: int = 1_000


class Breaker(BaseModel):
    failure_threshold: int = 3
    cooldown_seconds: float = 30.0


class Settings(BaseModel):
    teams: list[Team]
    providers: list[Provider]
    models: list[Model]
    policy: Policy = Policy()
    cache: Cache = Cache()
    breaker: Breaker = Breaker()

    @model_validator(mode="after")
    def _references_resolve(self) -> Settings:
        providers = {p.name for p in self.providers}
        models = {m.name for m in self.models}
        for m in self.models:
            for r in m.routes:
                if r.provider not in providers:
                    raise ValueError(f"model {m.name}: unknown provider {r.provider}")
        for t in self.teams:
            unknown = set(t.allowed_models) - models
            if unknown:
                raise ValueError(f"team {t.name}: unknown models {sorted(unknown)}")
        return self

    def provider(self, name: str) -> Provider:
        return next(p for p in self.providers if p.name == name)

    def model(self, name: str) -> Model | None:
        return next((m for m in self.models if m.name == name), None)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def load(path: str | Path) -> Settings:
    return Settings.model_validate(yaml.safe_load(Path(path).read_text()))
