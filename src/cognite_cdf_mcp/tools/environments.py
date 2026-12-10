"""Tools: list configured CDF environments and switch the session default."""

from __future__ import annotations

import json
from typing import Any

from cognite_cdf_mcp.cdf.client import drop_cached_client, effective_environment
from cognite_cdf_mcp.cdf.session import get_active_environment, set_active_environment
from cognite_cdf_mcp.config import (
    ResolvedSettings,
    UnknownEnvironmentError,
    available_environments,
    forget_session_token,
    normalize_environment_name,
    remember_session_token,
    resolve_environment,
)


def _describe(cfg: ResolvedSettings, *, active: str) -> dict[str, Any]:
    """Describe an environment; never includes token / secret values."""
    return {
        "name": cfg.environment,
        "project": cfg.cdf_project,
        "cluster": cfg.cdf_cluster,
        "active": cfg.environment == active,
        "tokenSource": cfg.token_source,
    }


def unknown_environment_error(exc: UnknownEnvironmentError) -> dict[str, Any]:
    return {
        "error": "UnknownEnvironment",
        "message": str(exc),
        "available": exc.available,
        "hints": ["Call list_environments to see configured aliases."],
    }


def _previous_client_cache_key(environment: str) -> tuple[str, str, str] | None:
    """Cache key for the token currently resolved for ``environment``, if any."""
    try:
        return resolve_environment(environment).client_cache_key
    except (UnknownEnvironmentError, ValueError):
        return None


def list_environments() -> str:
    """List ``default`` plus every ``CDF_PROJECT_<ALIAS>`` environment."""
    active = get_active_environment()
    items: list[dict[str, Any]] = []
    for name in available_environments():
        try:
            items.append(_describe(resolve_environment(name), active=active))
        except ValueError as exc:
            items.append({"name": name, "active": name == active, "error": str(exc)})
    return json.dumps({"active": active, "items": items}, indent=2)


def use_environment(name: str) -> str:
    """Set the session default environment (validated; no CDF call)."""
    alias = normalize_environment_name(name)
    try:
        cfg = resolve_environment(alias)
    except UnknownEnvironmentError as exc:
        return json.dumps(unknown_environment_error(exc), indent=2)
    except ValueError as exc:
        return json.dumps({"error": "InvalidEnvironment", "message": str(exc)}, indent=2)

    previous = get_active_environment()
    set_active_environment(alias)
    return json.dumps(
        {
            "previous": previous,
            "active": _describe(cfg, active=alias),
            "note": (
                "Pagination cursors are project-scoped; re-run list/query calls "
                "after switching instead of reusing a previous nextCursor."
                if previous != alias
                else None
            ),
        },
        indent=2,
    )


def set_session_token(token: str, environment: str | None = None) -> str:
    """Keep a token in memory for one environment. Never echoes the token."""
    target = effective_environment(environment)
    previous_key = _previous_client_cache_key(target)
    try:
        alias = remember_session_token(target, token)
        cfg = resolve_environment(alias)
    except UnknownEnvironmentError as exc:
        return json.dumps(unknown_environment_error(exc), indent=2)
    except ValueError as exc:
        return json.dumps({"error": "InvalidToken", "message": str(exc)}, indent=2)

    if previous_key is not None and previous_key != cfg.client_cache_key:
        drop_cached_client(previous_key)

    return json.dumps(
        {
            "environment": _describe(cfg, active=get_active_environment()),
            "note": (
                "Token is stored in memory for this server process only (not written to disk) "
                "and is never returned. Call clear_session_token to remove it, "
                "or restart the server to drop it."
            ),
        },
        indent=2,
    )


def clear_session_token(environment: str | None = None) -> str:
    """Drop the in-memory token for one environment (env-based token is used again)."""
    target = effective_environment(environment)
    previous_key = _previous_client_cache_key(target)
    alias = forget_session_token(target)
    if previous_key is not None:
        drop_cached_client(previous_key)
    try:
        cfg = resolve_environment(alias)
    except UnknownEnvironmentError as exc:
        return json.dumps(unknown_environment_error(exc), indent=2)
    except ValueError as exc:
        return json.dumps(
            {"cleared": alias, "tokenSource": None, "warning": str(exc)},
            indent=2,
        )
    return json.dumps(
        {"cleared": alias, "environment": _describe(cfg, active=get_active_environment())},
        indent=2,
    )
