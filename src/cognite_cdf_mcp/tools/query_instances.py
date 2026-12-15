"""Tool: query CDF instances by view and optional filter (with cursor)."""

from __future__ import annotations

import json
import logging
from typing import Any

from cognite.client import CogniteClient
from cognite.client.data_classes.data_modeling.query import (
    EdgeResultSetExpression,
    NodeResultSetExpression,
    Query,
    Select,
    SourceSelector,
)
from cognite.client.exceptions import CogniteAPIError, CogniteException

from cognite_cdf_mcp.tools.instances_common import (
    InstanceType,
    build_instance_filter,
    dump_typing,
    serialize_instance,
    view_id,
)
from cognite_cdf_mcp.tools.params import DEFAULT_LIMIT, optional_str, parse_filter

logger = logging.getLogger(__name__)

_RESULT_SET = "items"


def query_instances(
    client: CogniteClient,
    *,
    view_space: str,
    view_external_id: str,
    view_version: str,
    instance_space: str | None = None,
    instance_type: InstanceType = "node",
    filter: dict[str, Any] | str | None = None,  # noqa: A002
    properties: list[str] | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    include_typing: bool = False,
) -> str:
    """Query instances through a view, with optional space, filter, and cursor.

    Passing a view applies a ``hasData`` filter automatically.
    ``properties`` selects which view properties to return (default ``["*"]``);
    prefer an explicit list when hydrating graph steps to keep payloads small.

    For free-text discovery, prefer ``search_instances`` first, then query with
    an ``in`` filter on the candidate externalIds (search-then-query).
    Multi-hop graph traversal is not exposed as a single tool call yet — use
    successive queries keyed by relation / edge filters (see get_filter_docs).

    Requires ``dataModelInstancesAcl:READ``.
    """
    try:
        source = view_id(
            view_space=view_space,
            view_external_id=view_external_id,
            view_version=view_version,
        )
        parsed_filter = parse_filter(filter)
        combined = build_instance_filter(
            source=source,
            instance_type=instance_type,
            instance_space=instance_space,
            extra_filter=parsed_filter,
        )
        result_expr: NodeResultSetExpression | EdgeResultSetExpression
        if instance_type == "edge":
            result_expr = EdgeResultSetExpression(filter=combined, limit=limit)
        else:
            result_expr = NodeResultSetExpression(filter=combined, limit=limit)

        cursors: dict[str, str | None] = {}
        cursor_value = optional_str(cursor)
        if cursor_value is not None:
            cursors[_RESULT_SET] = cursor_value

        selected = properties if properties else ["*"]
        query = Query(
            with_={_RESULT_SET: result_expr},
            select={
                _RESULT_SET: Select(
                    sources=[SourceSelector(source, properties=selected)],
                )
            },
            cursors=cursors,
        )
        result = client.data_modeling.instances.query(
            query,
            include_typing=include_typing,
        )
        result_set = result.get(_RESULT_SET)
        items = list(result_set or [])
        next_cursor = None
        if getattr(result, "cursors", None):
            next_cursor = result.cursors.get(_RESULT_SET)

        payload: dict[str, Any] = {
            "count": len(items),
            "limit": limit,
            "nextCursor": next_cursor,
            "properties": selected,
            "items": [serialize_instance(item) for item in items],
        }
        if include_typing:
            payload["typing"] = dump_typing(result_set)
        return json.dumps(payload, indent=2)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        return json.dumps({"error": "InvalidArgument", "message": str(exc)})
    except CogniteAPIError as exc:
        logger.exception("CDF API error querying instances")
        return json.dumps(
            {
                "error": "CogniteAPIError",
                "code": getattr(exc, "code", None),
                "message": str(exc),
            }
        )
    except CogniteException as exc:
        logger.exception("Cognite error querying instances")
        return json.dumps({"error": type(exc).__name__, "message": str(exc)})
    except Exception as exc:
        logger.exception("Unexpected error querying instances")
        return json.dumps({"error": type(exc).__name__, "message": str(exc)})
