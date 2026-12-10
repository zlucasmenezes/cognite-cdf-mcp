"""Actionable NotFound / Forbidden helpers for tool responses.

CDF retrieve-by-id returns empty both when a space is missing and when the
token lacks READ on that space. These helpers call token inspect (via
``check_spaces``) so agents are not told a space "does not exist" when the
real issue is missing access.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from cognite.client import CogniteClient
from cognite.client.data_classes.data_modeling import ViewId
from cognite.client.exceptions import CogniteAPIError, CogniteException

from cognite_cdf_mcp.tools.access import (
    INSTANCES_ACL,
    MODELS_ACL,
    check_spaces,
    denial_detail,
    is_denied,
)

logger = logging.getLogger(__name__)

InstanceType = Literal["node", "edge"]


def _space_exists(client: CogniteClient, space: str) -> bool | None:
    """Return True/False if known; None if the check itself failed."""
    try:
        result = client.data_modeling.spaces.retrieve(spaces=space)
        if result is None:
            return False
        if hasattr(result, "space"):
            return True
        return bool(list(result))
    except (CogniteAPIError, CogniteException):
        logger.exception("Failed checking whether space exists: %s", space)
        return None


def _view_exists(client: CogniteClient, space: str, external_id: str, version: str) -> bool | None:
    try:
        views = client.data_modeling.views.retrieve(
            ids=ViewId(space=space, external_id=external_id, version=version),
            include_inherited_properties=False,
        )
        return bool(views)
    except (CogniteAPIError, CogniteException):
        logger.exception("Failed checking whether view exists")
        return None


def _read_access(client: CogniteClient, *, acl: str, space: str) -> dict[str, Any]:
    return check_spaces(client, acl=acl, action="READ", spaces=[space])


def _access_unknown(access: dict[str, Any]) -> bool:
    return access.get("error") == "AccessUnknown"


def _forbidden_space(
    *,
    resource: str,
    space: str,
    detail: str,
    access: dict[str, Any],
    extra_hints: list[str] | None = None,
) -> dict[str, Any]:
    """Empty retrieve + missing READ: do not claim the space is absent."""
    hints = [
        (
            f"Call get_access(space={space!r}, acl={access.get('acl')!r}) "
            "to see READ/WRITE for this space."
        ),
        "CDF returns empty for both missing spaces and spaces outside your READ scope.",
        "list_spaces only returns spaces your token can read.",
    ]
    if extra_hints:
        hints.extend(extra_hints)
    return {
        "error": "Forbidden",
        "message": (
            f"{detail} Space {space!r} is not visible. {denial_detail(access)} "
            "It may be missing or outside your READ scope."
        ),
        "access": access,
        "hints": hints,
        "context": {
            "resource": resource,
            "space": space,
            "spaceVisible": False,
        },
    }


def not_found_space(client: CogniteClient, space: str) -> dict[str, Any]:
    access = _read_access(client, acl=MODELS_ACL, space=space)
    if is_denied(access):
        return _forbidden_space(
            resource="space",
            space=space,
            detail=f"Space not retrieved: space={space!r}.",
            access=access,
        )
    if _access_unknown(access):
        return {
            "error": "NotFound",
            "message": (
                f"Space not found: space={space!r}. "
                "Token access could not be verified — the space may be missing "
                "or outside your READ scope."
            ),
            "hints": [
                "Call get_access to retry token inspect.",
                "Use list_spaces to browse available spaces.",
                "Space ids are case-sensitive.",
            ],
            "access": access,
        }
    return {
        "error": "NotFound",
        "message": (
            f"Space not found: space={space!r}. "
            "Call list_spaces (with cursor if needed) to discover valid space ids."
        ),
        "hints": [
            "Use list_spaces to browse available spaces.",
            "Space ids are case-sensitive.",
        ],
    }


def not_found_view(
    client: CogniteClient,
    *,
    space: str,
    external_id: str,
    version: str,
) -> dict[str, Any]:
    access = _read_access(client, acl=MODELS_ACL, space=space)
    detail = f"View not found: space={space!r}, externalId={external_id!r}, version={version!r}."
    if is_denied(access):
        return _forbidden_space(
            resource="view",
            space=space,
            detail=detail,
            access=access,
            extra_hints=[
                "View ids are case-sensitive; version must match exactly (e.g. v1 / v1.0.0).",
            ],
        )

    # Empty spaces.retrieve is ambiguous without a successful access check.
    space_ok: bool | None = None if _access_unknown(access) else _space_exists(client, space)
    hints: list[str] = [
        "View ids are case-sensitive; version must match exactly (e.g. v1 / v1.0.0).",
        "Call list_views with the space filter to see available externalId/version pairs.",
    ]
    if space_ok is False:
        message = f"{detail} Space {space!r} does not exist."
        hints.insert(0, "Create or pick an existing space before retrieving the view.")
    elif space_ok is True:
        message = f"{detail} Space {space!r} exists — check externalId/version via list_views."
    elif _access_unknown(access):
        message = (
            f"{detail} Space {space!r} existence could not be verified "
            "(token access inspect failed)."
        )
        hints.insert(0, "Call get_access to retry token inspect.")
    else:
        message = detail
    return {"error": "NotFound", "message": message, "hints": hints}


def not_found_data_model(
    client: CogniteClient,
    *,
    space: str,
    external_id: str,
    version: str,
) -> dict[str, Any]:
    access = _read_access(client, acl=MODELS_ACL, space=space)
    detail = (
        f"Data model not found: space={space!r}, externalId={external_id!r}, version={version!r}."
    )
    if is_denied(access):
        return _forbidden_space(
            resource="dataModel",
            space=space,
            detail=detail,
            access=access,
            extra_hints=[
                "Call list_data_models with the space filter to see externalId/version pairs.",
            ],
        )

    space_ok: bool | None = None if _access_unknown(access) else _space_exists(client, space)
    hints = [
        "Call list_data_models with the space filter to see externalId/version pairs.",
        "Versions are exact strings (e.g. v1).",
    ]
    if space_ok is False:
        message = f"{detail} Space {space!r} does not exist."
    elif space_ok is True:
        message = f"{detail} Space {space!r} exists — verify externalId/version."
    elif _access_unknown(access):
        message = (
            f"{detail} Space {space!r} existence could not be verified "
            "(token access inspect failed)."
        )
        hints.insert(0, "Call get_access to retry token inspect.")
    else:
        message = detail
    return {"error": "NotFound", "message": message, "hints": hints}


def not_found_container(
    client: CogniteClient,
    *,
    space: str,
    external_id: str,
) -> dict[str, Any]:
    access = _read_access(client, acl=MODELS_ACL, space=space)
    detail = f"Container not found: space={space!r}, externalId={external_id!r}."
    if is_denied(access):
        return _forbidden_space(
            resource="container",
            space=space,
            detail=detail,
            access=access,
            extra_hints=[
                "Call list_containers with the space filter to discover container externalIds.",
            ],
        )

    space_ok: bool | None = None if _access_unknown(access) else _space_exists(client, space)
    hints = [
        "Call list_containers with the space filter to discover container externalIds.",
    ]
    if space_ok is False:
        message = f"{detail} Space {space!r} does not exist."
    elif space_ok is True:
        message = f"{detail} Space {space!r} exists — verify the container externalId."
    elif _access_unknown(access):
        message = (
            f"{detail} Space {space!r} existence could not be verified "
            "(token access inspect failed)."
        )
        hints.insert(0, "Call get_access to retry token inspect.")
    else:
        message = detail
    return {"error": "NotFound", "message": message, "hints": hints}


def not_found_instance(
    client: CogniteClient,
    *,
    space: str,
    external_id: str,
    instance_type: InstanceType,
    view_space: str | None = None,
    view_external_id: str | None = None,
    view_version: str | None = None,
) -> dict[str, Any]:
    access = _read_access(client, acl=INSTANCES_ACL, space=space)
    detail = (
        f"Instance not found: type={instance_type!r}, space={space!r}, externalId={external_id!r}."
    )
    if is_denied(access):
        body = _forbidden_space(
            resource="instance",
            space=space,
            detail=detail,
            access=access,
            extra_hints=[
                "Try search_instances or query_instances on a space your token can read.",
                "Call inspect_instance only after confirming dataModelInstancesAcl:READ.",
            ],
        )
        body["context"] = {
            **body["context"],
            "instanceType": instance_type,
            "externalId": external_id,
        }
        return body

    # spaces.retrieve needs dataModelsAcl:READ — do not infer absence from an empty
    # result when the token only has dataModelInstancesAcl:READ, or when inspect failed.
    space_models_access = _read_access(client, acl=MODELS_ACL, space=space)
    space_ok: bool | None
    if is_denied(space_models_access) or _access_unknown(space_models_access):
        space_ok = None
    else:
        space_ok = _space_exists(client, space)

    hints: list[str] = [
        "Try search_instances or query_instances on the expected view.",
        "If you projected through a view, the node may exist without properties for that view "
        "(view filter / wrong version) — call inspect_instance to see involved views/containers.",
    ]

    view_parts = (view_space, view_external_id, view_version)
    if any(view_parts) and all(view_parts):
        view_ok = _view_exists(client, view_space, view_external_id, view_version)  # type: ignore[arg-type]
        if view_ok is False:
            hints.insert(
                0,
                (
                    f"Requested view {view_space}/{view_external_id}/{view_version} was not found; "
                    "retrieve without view_* or fix the view reference."
                ),
            )

    if space_ok is False:
        message = f"{detail} Space {space!r} does not exist."
        hints.insert(0, "Pick an existing instance space (list_spaces / get_space).")
    elif space_ok is True:
        message = (
            f"{detail} Space {space!r} exists — the id may be wrong, "
            "or a view projection/filter hid the instance."
        )
    elif is_denied(space_models_access):
        message = (
            f"{detail} Space {space!r} existence could not be verified. "
            f"{denial_detail(space_models_access)}"
        )
        hints.insert(
            0,
            "Call get_access(space=..., acl='dataModelsAcl') — spaces.retrieve needs READ there.",
        )
    elif _access_unknown(space_models_access):
        message = (
            f"{detail} Space {space!r} existence could not be verified "
            "(token access inspect failed)."
        )
        hints.insert(0, "Call get_access to retry token inspect.")
    else:
        message = detail

    return {
        "error": "NotFound",
        "message": message,
        "hints": hints,
        "context": {
            "space": space,
            "spaceExists": space_ok,
            "instanceType": instance_type,
            "externalId": external_id,
        },
    }
