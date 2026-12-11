"""Unit tests for list_record_views and record view serialization."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cognite_cdf_mcp.tools.get_view import _serialize_view_detail
from cognite_cdf_mcp.tools.list_record_views import list_record_views


def test_list_record_views_passes_used_for_and_serializes_stream_id() -> None:
    client = MagicMock()
    items = [
        {
            "space": "sp_r",
            "externalId": "AlarmEvent",
            "version": "v1",
            "name": "Alarm",
            "description": "alarms",
            "usedFor": "record",
            "streamId": "alarm-stream",
            "isGlobal": False,
            "writable": True,
        }
    ]
    with patch(
        "cognite_cdf_mcp.tools.list_record_views.fetch_schema_page",
        return_value=(items, "next-cursor"),
    ) as fetch:
        out = json.loads(list_record_views(client, space="sp_r", limit=50))

    assert fetch.call_args.kwargs["params"]["usedFor"] == ["record"]
    assert fetch.call_args.kwargs["params"]["space"] == "sp_r"
    assert fetch.call_args.kwargs["limit"] == 50
    assert out["count"] == 1
    assert out["nextCursor"] == "next-cursor"
    assert out["items"][0]["streamId"] == "alarm-stream"
    assert out["items"][0]["usedFor"] == "record"
    assert out["items"][0]["externalId"] == "AlarmEvent"


def test_get_view_serialize_includes_stream_id() -> None:
    view = SimpleNamespace(
        space="sp_r",
        external_id="AlarmEvent",
        version="v1",
        name="Alarm",
        description=None,
        used_for="record",
        stream_id=["alarm-stream"],
        is_global=False,
        writable=True,
        created_time=1,
        last_updated_time=2,
        implements=[],
        properties={},
    )
    detail = _serialize_view_detail(view)
    assert detail["streamId"] == ["alarm-stream"]
    assert detail["usedFor"] == "record"
