"""Typed configuration loaded from environment variables."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache

from dotenv import dotenv_values
from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

DEFAULT_ENVIRONMENT = "default"
PROJECT_ALIAS_PREFIX = "CDF_PROJECT_"
CLUSTER_ALIAS_PREFIX = "CDF_CLUSTER_"
TOKEN_ALIAS_PREFIX = "CDF_TOKEN_"

_warned_reserved: set[str] = set()

# Tokens given in chat for this process only (never written to disk). Keyed by alias.
_session_tokens: dict[str, str] = {}
_session_tokens_lock = threading.Lock()


class UnknownEnvironmentError(ValueError):
    """Raised when an environment alias is not configured."""

    def __init__(self, name: str, available: list[str]) -> None:
        self.name = name
        self.available = available
        super().__init__(
            f"Unknown environment {name!r}. Available: {', '.join(available)}. "
            "Call list_environments to see configured aliases."
        )


class Settings(BaseSettings):
    """CDF settings for the MCP server (the ``default`` profile)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    cdf_project: str = Field(..., description="CDF project name")
    cdf_cluster: str = Field(..., description="CDF cluster, e.g. westeurope-1")
    cdf_token: str = Field(
        default="",
        description="Bearer access token for CDF (optional if set_session_token is used)",
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def base_url(self) -> str:
        return f"https://{self.cdf_cluster}.cognitedata.com"


@lru_cache
def get_settings() -> Settings:
    """Load settings once; fails early if project/cluster env vars are missing.

    ``cdf_token`` may be empty when auth will come from ``set_session_token``.
    """
    return Settings()  # type: ignore[call-arg]


@dataclass(frozen=True)
class EnvironmentOverrides:
    """Alias-specific values discovered from flat ``CDF_*_<ALIAS>`` variables."""

    alias: str
    project: str
    cluster: str | None = None
    token: str | None = None


@dataclass(frozen=True)
class ResolvedSettings:
    """Fully merged settings for one environment (alias over defaults).

    Exposes the same attribute names as :class:`Settings` so credential
    providers can use either.
    """

    environment: str
    cdf_project: str
    cdf_cluster: str
    cdf_token: str
    # "session" when the token came from set_session_token, otherwise "env".
    token_source: str = "env"

    @property
    def base_url(self) -> str:
        return f"https://{self.cdf_cluster}.cognitedata.com"

    @property
    def client_cache_key(self) -> tuple[str, str, str]:
        """Identity of the underlying client (project, cluster, token)."""
        return (self.cdf_project, self.cdf_cluster, self.cdf_token)


def remember_session_token(
    name: str | None,
    token: str,
    *,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Keep a token in memory for one environment. Returns the normalized alias.

    The token is never persisted and never returned by tools. Clears on process restart.
    """
    alias = normalize_environment_name(name)
    cleaned = (token or "").strip()
    if not cleaned:
        raise ValueError("token must not be empty")
    if alias != DEFAULT_ENVIRONMENT:
        aliases = discover_environments(environ)
        if alias not in aliases:
            raise UnknownEnvironmentError(alias, [DEFAULT_ENVIRONMENT, *sorted(aliases)])
    with _session_tokens_lock:
        _session_tokens[alias] = cleaned
    return alias


def forget_session_token(name: str | None) -> str:
    """Drop the in-memory token for one environment. Returns the normalized alias."""
    alias = normalize_environment_name(name)
    with _session_tokens_lock:
        _session_tokens.pop(alias, None)
    return alias


def get_session_token(name: str | None) -> str | None:
    """In-memory token for one environment, if one was set in this process."""
    alias = normalize_environment_name(name)
    with _session_tokens_lock:
        return _session_tokens.get(alias)


def normalize_environment_name(name: str | None) -> str:
    """Lowercase/trim an alias; empty or ``None`` means ``default``."""
    cleaned = (name or "").strip().lower()
    return cleaned or DEFAULT_ENVIRONMENT


def _environ_snapshot(environ: Mapping[str, str] | None) -> dict[str, str]:
    """Process env, plus ``.env`` values (process env wins) when not injected."""
    if environ is not None:
        return {k.upper(): v for k, v in environ.items()}
    merged: dict[str, str] = {}
    for key, value in dotenv_values(".env").items():
        if value is not None:
            merged[key.upper()] = value
    merged.update({k.upper(): v for k, v in os.environ.items()})
    return merged


def discover_environments(
    environ: Mapping[str, str] | None = None,
) -> dict[str, EnvironmentOverrides]:
    """Scan ``CDF_PROJECT_<ALIAS>`` (plus optional cluster/token) into an alias map.

    Alias names are lowercased. The bare ``CDF_PROJECT`` is the ``default`` profile
    and is not returned here. Pass ``environ`` to avoid reading the real environment.
    """
    env = _environ_snapshot(environ)
    found: dict[str, EnvironmentOverrides] = {}
    for key in sorted(env):
        if not key.startswith(PROJECT_ALIAS_PREFIX):
            continue
        suffix = key[len(PROJECT_ALIAS_PREFIX) :]
        project = env[key].strip()
        if not suffix or not project:
            continue
        alias = suffix.lower()
        if alias == DEFAULT_ENVIRONMENT:
            if key not in _warned_reserved:
                _warned_reserved.add(key)
                logger.warning(
                    "Ignoring %s: 'default' is reserved for the base CDF_PROJECT profile", key
                )
            continue
        cluster = (env.get(CLUSTER_ALIAS_PREFIX + suffix) or "").strip() or None
        token = (env.get(TOKEN_ALIAS_PREFIX + suffix) or "").strip() or None
        found[alias] = EnvironmentOverrides(
            alias=alias, project=project, cluster=cluster, token=token
        )
    return found


def available_environments(
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """``default`` first, then discovered aliases (sorted)."""
    return [DEFAULT_ENVIRONMENT, *sorted(discover_environments(environ))]


def resolve_environment(
    name: str | None = None,
    *,
    base: Settings | None = None,
    environ: Mapping[str, str] | None = None,
) -> ResolvedSettings:
    """Merge an alias over the base settings.

    ``None``/``"default"`` returns the base ``CDF_PROJECT`` profile. Cluster and
    token fall back to the base values.
    Does not touch the network.
    """
    cfg = base or get_settings()
    alias = normalize_environment_name(name)
    session_token = get_session_token(alias)

    if alias == DEFAULT_ENVIRONMENT:
        token = session_token or (cfg.cdf_token or "").strip()
        if not token:
            raise ValueError("default needs a token: call set_session_token or set CDF_TOKEN")
        return ResolvedSettings(
            environment=DEFAULT_ENVIRONMENT,
            cdf_project=cfg.cdf_project,
            cdf_cluster=cfg.cdf_cluster,
            cdf_token=token,
            token_source="session" if session_token else "env",
        )

    aliases = discover_environments(environ)
    override = aliases.get(alias)
    if override is None:
        raise UnknownEnvironmentError(alias, [DEFAULT_ENVIRONMENT, *sorted(aliases)])

    env_token = (override.token or cfg.cdf_token or "").strip()
    token = session_token or env_token
    if not token:
        raise ValueError(
            f"Environment {alias!r} needs a token: call set_session_token(environment={alias!r}) "
            f"or set CDF_TOKEN_{alias.upper()} or CDF_TOKEN"
        )

    return ResolvedSettings(
        environment=alias,
        cdf_project=override.project,
        cdf_cluster=override.cluster or cfg.cdf_cluster,
        cdf_token=token,
        token_source="session" if session_token else "env",
    )
