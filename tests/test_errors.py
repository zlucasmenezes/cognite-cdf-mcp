"""Unit tests: NotFound vs Forbidden when a space is not visible."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from cognite.client.exceptions import CogniteAPIError

from cognite_cdf_mcp.tools.errors import (
    not_found_container,
    not_found_data_model,
    not_found_instance,
    not_found_space,
    not_found_view,
)
from cognite_cdf_mcp.tools.get_space import get_space


def _client_access_unknown() -> MagicMock:
    """Token inspect fails → check_spaces returns AccessUnknown (no ``allowed``)."""
    client = MagicMock()
    client.config.project = "proj-preprod"
    client.iam.token.inspect.side_effect = CogniteAPIError("inspect failed", 500)
    client.data_modeling.spaces.retrieve.return_value = None
    return client


def _cap(
    acl: str,
    actions: list[str],
    *,
    spaces: list[str] | None = None,
    all_spaces: bool = False,
    projects: list[str] | None = None,
) -> SimpleNamespace:
    if all_spaces:
        scope: dict[str, Any] = {"all": {}}
    else:
        scope = {"spaceIdScope": {"spaceIds": spaces or []}}
    dumped: dict[str, Any] = {acl: {"actions": actions, "scope": scope}}
    if projects is not None:
        dumped["projectScope"] = {"projects": projects}
    return SimpleNamespace(dump=lambda camel_case=True, payload=dumped: payload)


def _client(*caps: SimpleNamespace, project: str = "proj-preprod") -> MagicMock:
    client = MagicMock()
    client.config.project = project
    client.iam.token.inspect.return_value = SimpleNamespace(capabilities=list(caps))
    client.data_modeling.spaces.retrieve.return_value = None
    return client


def test_not_found_space_forbidden_when_no_read() -> None:
    client = _client(_cap("dataModelsAcl", ["READ"], spaces=["other"]))
    out = not_found_space(client, "sp_secret")
    assert out["error"] == "Forbidden"
    assert "does not exist" not in out["message"]
    assert "not visible" in out["message"]
    assert out["access"]["allowed"] is False
    assert out["access"]["missingSpaces"] == ["sp_secret"]
    assert out["access"]["acl"] == "dataModelsAcl"
    assert out["access"]["action"] == "READ"


def test_not_found_space_when_read_allowed() -> None:
    client = _client(_cap("dataModelsAcl", ["READ"], all_spaces=True))
    out = not_found_space(client, "sp_missing")
    assert out["error"] == "NotFound"
    assert "Space not found" in out["message"]
    assert "access" not in out


def test_get_space_returns_forbidden_when_no_read() -> None:
    client = _client(_cap("dataModelsAcl", ["READ"], spaces=["other"]))
    client.data_modeling.spaces.retrieve.return_value = None
    out = json.loads(get_space(client, space="sp_secret"))
    assert out["error"] == "Forbidden"
    assert out["access"]["missingSpaces"] == ["sp_secret"]
    assert "does not exist" not in out["message"]


def test_not_found_view_forbidden_when_no_read() -> None:
    client = _client(_cap("dataModelsAcl", ["READ"], spaces=["other"]))
    out = not_found_view(client, space="sp_secret", external_id="Asset", version="v1")
    assert out["error"] == "Forbidden"
    assert "does not exist" not in out["message"]
    assert out["access"]["missingSpaces"] == ["sp_secret"]
    # Must not call spaces.retrieve when access already denies — avoid redundant CDF round-trip.
    client.data_modeling.spaces.retrieve.assert_not_called()


def test_not_found_view_space_absent_when_read_allowed() -> None:
    client = _client(_cap("dataModelsAcl", ["READ"], all_spaces=True))
    client.data_modeling.spaces.retrieve.return_value = None
    out = not_found_view(client, space="sp_missing", external_id="Asset", version="v1")
    assert out["error"] == "NotFound"
    assert "does not exist" in out["message"]


def test_not_found_view_space_exists_wrong_id() -> None:
    client = _client(_cap("dataModelsAcl", ["READ"], all_spaces=True))
    client.data_modeling.spaces.retrieve.return_value = SimpleNamespace(space="sp_ok")
    out = not_found_view(client, space="sp_ok", external_id="Nope", version="v1")
    assert out["error"] == "NotFound"
    assert "exists" in out["message"]
    assert "does not exist" not in out["message"]


def test_not_found_container_forbidden_when_no_read() -> None:
    client = _client(_cap("dataModelsAcl", ["WRITE"], spaces=["sp_secret"]))
    out = not_found_container(client, space="sp_secret", external_id="c1")
    assert out["error"] == "Forbidden"
    assert out["access"]["action"] == "READ"
    assert "does not exist" not in out["message"]


def test_not_found_data_model_forbidden_when_no_read() -> None:
    client = _client()  # no capabilities
    out = not_found_data_model(client, space="sp_x", external_id="DM", version="v1")
    assert out["error"] == "Forbidden"
    assert out["access"]["missingSpaces"] == ["sp_x"]


def test_not_found_instance_forbidden_uses_instances_acl() -> None:
    client = _client(
        _cap("dataModelsAcl", ["READ"], all_spaces=True),
        _cap("dataModelInstancesAcl", ["READ"], spaces=["other"]),
    )
    out = not_found_instance(
        client,
        space="sp_secret",
        external_id="n1",
        instance_type="node",
    )
    assert out["error"] == "Forbidden"
    assert out["access"]["acl"] == "dataModelInstancesAcl"
    assert out["access"]["missingSpaces"] == ["sp_secret"]
    assert out["context"]["spaceVisible"] is False
    assert "does not exist" not in out["message"]
    client.data_modeling.spaces.retrieve.assert_not_called()


def test_not_found_instance_absent_space_when_models_read_allowed() -> None:
    client = _client(
        _cap("dataModelInstancesAcl", ["READ"], all_spaces=True),
        _cap("dataModelsAcl", ["READ"], all_spaces=True),
    )
    client.data_modeling.spaces.retrieve.return_value = None
    out = not_found_instance(
        client,
        space="sp_missing",
        external_id="n1",
        instance_type="node",
    )
    assert out["error"] == "NotFound"
    assert out["context"]["spaceExists"] is False
    assert "does not exist" in out["message"]


def test_not_found_instance_does_not_claim_absent_without_models_read() -> None:
    client = _client(_cap("dataModelInstancesAcl", ["READ"], all_spaces=True))
    out = not_found_instance(
        client,
        space="sp_secret",
        external_id="n1",
        instance_type="node",
    )
    assert out["error"] == "NotFound"
    assert out["context"]["spaceExists"] is None
    assert "does not exist" not in out["message"]
    assert "could not be verified" in out["message"]
    assert "dataModelsAcl" in out["message"]
    client.data_modeling.spaces.retrieve.assert_not_called()


def test_not_found_space_access_unknown_does_not_assert_absence() -> None:
    client = _client_access_unknown()
    out = not_found_space(client, "sp_ambiguous")
    assert out["error"] == "NotFound"
    assert "does not exist" not in out["message"]
    assert "could not be verified" in out["message"]
    assert out["access"]["error"] == "AccessUnknown"
    assert any("get_access" in h for h in out["hints"])
    client.data_modeling.spaces.retrieve.assert_not_called()


def test_not_found_view_access_unknown_skips_space_retrieve() -> None:
    client = _client_access_unknown()
    out = not_found_view(client, space="sp_ambiguous", external_id="Asset", version="v1")
    assert out["error"] == "NotFound"
    assert "does not exist" not in out["message"]
    assert "could not be verified" in out["message"]
    client.data_modeling.spaces.retrieve.assert_not_called()


def test_not_found_instance_access_unknown_space_exists_none() -> None:
    client = _client_access_unknown()
    out = not_found_instance(
        client,
        space="sp_ambiguous",
        external_id="n1",
        instance_type="node",
    )
    assert out["error"] == "NotFound"
    assert out["context"]["spaceExists"] is None
    assert "does not exist" not in out["message"]
    assert "could not be verified" in out["message"]
    client.data_modeling.spaces.retrieve.assert_not_called()
