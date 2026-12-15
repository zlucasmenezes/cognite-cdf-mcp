"""Tool: query CDF records through a record view (Streams & Records)."""

from __future__ import annotations

import json
import logging
from typing import Any

from cognite.client import CogniteClient
from cognite.client.data_classes.data_modeling import ViewId
from cognite.client.data_classes.data_modeling.records import RecordSourceSelector, TimeRange
from cognite.client.data_classes.filters import Filter
from cognite.client.exceptions import CogniteAPIError, CogniteException

from cognite_cdf_mcp.tools.errors import not_found_view
from cognite_cdf_mcp.tools.instances_common import dump_typing
from cognite_cdf_mcp.tools.params import (
    DEFAULT_LIMIT,
    MAX_RECORDS_FILTER_LIMIT,
    optional_str,
    parse_filter,
    parse_json_object,
)

logger = logging.getLogger(__name__)


def _normalize_stream_ids(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        stripped = value.strip()
        return [stripped] if stripped else []
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
        return out
    return []


def _resolve_stream_id(
    *,
    view: Any,
    stream_id_override: str | None,
) -> str:
    override = optional_str(stream_id_override)
    if override is not None:
        return override

    stream_ids = _normalize_stream_ids(getattr(view, "stream_id", None))
    if not stream_ids:
        raise ValueError(
            "Record view has no streamId; pass stream_id explicitly or use a view "
            "bound to a stream."
        )
    if len(stream_ids) > 1:
        raise ValueError(
            f"Record view is bound to multiple streams {stream_ids!r}; pass stream_id "
            "to select one."
        )
    return stream_ids[0]


def _parse_last_updated_time(
    value: dict[str, Any] | str | None,
) -> TimeRange | None:
    parsed = parse_json_object(value)
    if parsed is None:
        return None
    if not isinstance(parsed, dict):
        raise TypeError("last_updated_time must be a JSON object with gte/gt/lte/lt")
    allowed = {"gte", "gt", "lte", "lt"}
    unknown = set(parsed) - allowed
    if unknown:
        raise ValueError(
            f"last_updated_time has unknown keys {sorted(unknown)}; allowed: {sorted(allowed)}"
        )
    if not any(parsed.get(key) is not None for key in allowed):
        raise ValueError("last_updated_time must include at least one of gte, gt, lte, lt")
    # CDF requires a lower bound whenever lastUpdatedTime is sent (immutable streams
    # always need it; the filter API rejects upper-bound-only ranges).
    if parsed.get("gte") is None and parsed.get("gt") is None:
        raise ValueError(
            "last_updated_time must include a lower bound (gte or gt); "
            "immutable streams require it and upper-bound-only ranges are rejected"
        )
    return TimeRange(
        gte=parsed.get("gte"),
        gt=parsed.get("gt"),
        lte=parsed.get("lte"),
        lt=parsed.get("lt"),
    )


def query_records(
    client: CogniteClient,
    *,
    view_space: str,
    view_external_id: str,
    view_version: str,
    stream_id: str | None = None,
    filter: dict[str, Any] | str | None = None,  # noqa: A002
    last_updated_time: dict[str, Any] | str | None = None,
    properties: list[str] | None = None,
    limit: int = DEFAULT_LIMIT,
    include_typing: bool = False,
) -> str:
    """Filter records through a record view (Streams & Records).

    Resolves ``streamId`` from the view (``usedFor`` must be ``record``) unless
    ``stream_id`` is passed as an override. The filter endpoint returns a single
    page and does **not** paginate — ``limit`` max is 1000 and there is no
    ``nextCursor``. Immutable streams require ``last_updated_time`` with a lower
    bound (``gte`` or ``gt``).

    Requires ``streamRecordsAcl:READ`` and ``dataModelsAcl:READ``.
    """
    try:
        if limit < 1 or limit > MAX_RECORDS_FILTER_LIMIT:
            raise ValueError(
                f"limit must be between 1 and {MAX_RECORDS_FILTER_LIMIT} "
                "(records filter does not paginate)"
            )

        view_ref = ViewId(
            space=view_space,
            external_id=view_external_id,
            version=view_version,
        )
        views = client.data_modeling.views.retrieve(
            ids=view_ref,
            include_inherited_properties=False,
        )
        if not views:
            return json.dumps(
                not_found_view(
                    client,
                    space=view_space,
                    external_id=view_external_id,
                    version=view_version,
                ),
                indent=2,
            )

        view = views[0]
        used_for = getattr(view, "used_for", None)
        if used_for != "record":
            raise ValueError(
                f"View {view_space}/{view_external_id}/{view_version} has usedFor="
                f"{used_for!r}; query_records requires usedFor='record'. "
                "Use query_instances for node/edge views, or list_record_views "
                "to find record views."
            )

        resolved_stream = _resolve_stream_id(view=view, stream_id_override=stream_id)
        selected = properties if properties else ["*"]
        parsed_filter = parse_filter(filter)
        time_range = _parse_last_updated_time(last_updated_time)

        records = client.data_modeling.records.filter(
            stream_id=resolved_stream,
            last_updated_time=time_range,
            filter=Filter.load(parsed_filter) if parsed_filter else None,
            sources=[RecordSourceSelector(source=view_ref, properties=selected)],
            limit=limit,
            include_typing=include_typing,
        )

        payload: dict[str, Any] = {
            "streamId": resolved_stream,
            "view": {
                "space": view_space,
                "externalId": view_external_id,
                "version": view_version,
            },
            "count": len(records),
            "limit": limit,
            "properties": selected,
            "items": [item.dump(camel_case=True) for item in records],
        }
        if include_typing:
            payload["typing"] = dump_typing(records)
        return json.dumps(payload, indent=2)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        return json.dumps({"error": "InvalidArgument", "message": str(exc)})
    except CogniteAPIError as exc:
        logger.exception("CDF API error querying records")
        return json.dumps(
            {
                "error": "CogniteAPIError",
                "code": getattr(exc, "code", None),
                "message": str(exc),
            }
        )
    except CogniteException as exc:
        logger.exception("Cognite error querying records")
        return json.dumps({"error": type(exc).__name__, "message": str(exc)})
    except Exception as exc:
        logger.exception("Unexpected error querying records")
        return json.dumps({"error": type(exc).__name__, "message": str(exc)})
