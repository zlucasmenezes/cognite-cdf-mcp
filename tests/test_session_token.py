"""Unit tests: in-memory session tokens (no CDF network, no env var needed for the token)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from cognite_cdf_mcp import config
from cognite_cdf_mcp.config import (
    Settings,
    UnknownEnvironmentError,
    forget_session_token,
    remember_session_token,
    resolve_environment,
)
from cognite_cdf_mcp.tools import environments


@pytest.fixture(autouse=True)
def _reset_session_tokens() -> None:
    from cognite_cdf_mcp.cdf import client as cdf_client

    config._session_tokens.clear()
    cdf_client.clear_client_cache()
    yield
    config._session_tokens.clear()
    cdf_client.clear_client_cache()


def _base(**overrides: str) -> Settings:
    values = {
        "cdf_project": "proj-default",
        "cdf_cluster": "cluster-a",
        "cdf_token": "token-default",
    }
    values.update(overrides)
    return Settings(**values)


def test_session_token_takes_precedence_over_env_token() -> None:
    environ = {"CDF_PROJECT_QA": "proj-qa", "CDF_TOKEN_QA": "env-token-qa"}
    remember_session_token("qa", "session-token", environ=environ)

    cfg = resolve_environment("qa", base=_base(), environ=environ)
    assert cfg.cdf_token == "session-token"
    assert cfg.token_source == "session"


def test_forget_session_token_falls_back_to_env_token() -> None:
    environ = {"CDF_PROJECT_QA": "proj-qa", "CDF_TOKEN_QA": "env-token-qa"}
    remember_session_token("qa", "session-token", environ=environ)
    forget_session_token("qa")

    cfg = resolve_environment("qa", base=_base(), environ=environ)
    assert cfg.cdf_token == "env-token-qa"
    assert cfg.token_source == "env"


def test_session_token_for_default_works_without_cdf_token_env() -> None:
    base = _base(cdf_token="")
    with pytest.raises(ValueError, match="default needs a token"):
        resolve_environment(None, base=base)

    remember_session_token("default", "session-token")
    cfg = resolve_environment(None, base=base)
    assert cfg.cdf_token == "session-token"
    assert cfg.token_source == "session"


def test_alias_without_any_token_raises_with_hint() -> None:
    environ = {"CDF_PROJECT_QA": "proj-qa"}
    with pytest.raises(ValueError, match="set_session_token"):
        resolve_environment("qa", base=_base(cdf_token=""), environ=environ)


def test_session_token_is_per_environment() -> None:
    environ = {"CDF_PROJECT_QA": "proj-qa", "CDF_PROJECT_PROD": "proj-prod"}
    remember_session_token("qa", "token-qa", environ=environ)

    qa = resolve_environment("qa", base=_base(), environ=environ)
    prod = resolve_environment("prod", base=_base(), environ=environ)
    assert qa.cdf_token == "token-qa"
    assert prod.cdf_token == "token-default"
    assert prod.token_source == "env"


def test_remember_rejects_blank_and_unknown_alias() -> None:
    with pytest.raises(ValueError):
        remember_session_token("default", "   ")
    with pytest.raises(UnknownEnvironmentError):
        remember_session_token("not-configured-xyz", "t", environ={"CDF_PROJECT_QA": "p"})


def test_tool_output_never_contains_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "get_settings", lambda: _base(cdf_token=""))

    out = environments.set_session_token("super-secret-value", "default")
    assert "super-secret-value" not in out
    assert json.loads(out)["environment"]["tokenSource"] == "session"

    cleared = environments.clear_session_token("default")
    assert "super-secret-value" not in cleared
    assert json.loads(cleared)["cleared"] == "default"
    assert "warning" in json.loads(cleared)  # no env token left after clearing


def test_list_environments_includes_token_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "get_settings", lambda: _base())
    remember_session_token("default", "session-token")

    out = json.loads(environments.list_environments())
    default = next(item for item in out["items"] if item["name"] == "default")
    assert default["tokenSource"] == "session"

    forget_session_token("default")
    out = json.loads(environments.list_environments())
    default = next(item for item in out["items"] if item["name"] == "default")
    assert default["tokenSource"] == "env"


def test_set_and_clear_session_token_drop_cached_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cognite_cdf_mcp.cdf import client as cdf_client

    monkeypatch.setattr(config, "get_settings", lambda: _base())
    monkeypatch.setattr(
        cdf_client,
        "create_cognite_client",
        lambda settings=None: MagicMock(token=settings.cdf_token if settings else None),
    )

    env_key = ("proj-default", "cluster-a", "token-default")
    session_key = ("proj-default", "cluster-a", "session-token")

    first = cdf_client.get_cognite_client("default")
    assert env_key in cdf_client._clients
    assert cdf_client._clients[env_key] is first

    environments.set_session_token("session-token", "default")
    assert env_key not in cdf_client._clients

    second = cdf_client.get_cognite_client("default")
    assert session_key in cdf_client._clients
    assert second.token == "session-token"
    assert second is not first

    environments.clear_session_token("default")
    assert session_key not in cdf_client._clients

    third = cdf_client.get_cognite_client("default")
    assert env_key in cdf_client._clients
    assert third.token == "token-default"
    assert third is not second
