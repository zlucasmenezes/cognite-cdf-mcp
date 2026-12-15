"""Unit tests for Streams & Records tools (list_record_views / query_records)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cognite.client.data_classes.data_modeling.records import RecordSourceSelector, TimeRange

from cognite_cdf_mcp.tools.get_view import _serialize_view_detail
from cognite_cdf_mcp.tools.list_record_views import list_record_views
from cognite_cdf_mcp.tools.params import MAX_RECORDS_FILTER_LIMIT
from cognite_cdf_mcp.tools.query_records import query_records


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
            "streamId": ["alarm-stream"],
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
    # REST / SDK expose streamId as a list (at most one stream in v1).
    assert out["items"][0]["streamId"] == ["alarm-stream"]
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


def _record_view(*, stream_id: str | list[str] | None = "alarm-stream") -> SimpleNamespace:
    return SimpleNamespace(
        space="sp_r",
        external_id="AlarmEvent",
        version="v1",
        used_for="record",
        stream_id=stream_id,
    )


def test_query_records_resolves_stream_and_builds_selector() -> None:
    client = MagicMock()
    client.data_modeling.views.retrieve.return_value = [_record_view()]

    record = MagicMock()
    record.dump.return_value = {
        "space": "sp_r",
        "externalId": "rec-1",
        "properties": {"severity": "high"},
    }
    client.data_modeling.records.filter.return_value = [record]

    out = json.loads(
        query_records(
            client,
            view_space="sp_r",
            view_external_id="AlarmEvent",
            view_version="v1",
            filter={"equals": {"property": ["sp_r", "AlarmEvent/v1", "severity"], "value": "high"}},
            last_updated_time={"gte": 1700000000000},
            properties=["severity"],
            limit=25,
        )
    )

    client.data_modeling.views.retrieve.assert_called_once()
    kwargs = client.data_modeling.records.filter.call_args.kwargs
    assert kwargs["stream_id"] == "alarm-stream"
    assert isinstance(kwargs["last_updated_time"], TimeRange)
    assert kwargs["last_updated_time"].gte == 1700000000000
    assert kwargs["limit"] == 25
    sources = kwargs["sources"]
    assert len(sources) == 1
    assert isinstance(sources[0], RecordSourceSelector)
    assert sources[0].source.space == "sp_r"
    assert sources[0].source.external_id == "AlarmEvent"
    assert sources[0].source.version == "v1"
    assert list(sources[0].properties) == ["severity"]
    assert kwargs["filter"] is not None

    assert out["streamId"] == "alarm-stream"
    assert out["view"] == {
        "space": "sp_r",
        "externalId": "AlarmEvent",
        "version": "v1",
    }
    assert out["count"] == 1
    assert out["items"][0]["externalId"] == "rec-1"
    assert "nextCursor" not in out
    assert "typing" not in out


def test_query_records_include_typing_in_response() -> None:
    client = MagicMock()
    client.data_modeling.views.retrieve.return_value = [_record_view()]

    typing_info = MagicMock()
    typing_info.dump.return_value = {
        "sp_r": {"AlarmEvent/v1": {"severity": {"type": {"type": "text"}}}}
    }
    records = MagicMock()
    records.__iter__ = lambda self: iter([])
    records.__len__ = lambda self: 0
    records.typing = typing_info
    client.data_modeling.records.filter.return_value = records

    out = json.loads(
        query_records(
            client,
            view_space="sp_r",
            view_external_id="AlarmEvent",
            view_version="v1",
            include_typing=True,
        )
    )

    assert client.data_modeling.records.filter.call_args.kwargs["include_typing"] is True
    assert out["typing"] == {"sp_r": {"AlarmEvent/v1": {"severity": {"type": {"type": "text"}}}}}


def test_query_records_stream_id_override() -> None:
    client = MagicMock()
    client.data_modeling.views.retrieve.return_value = [_record_view(stream_id="from-view")]
    client.data_modeling.records.filter.return_value = []

    out = json.loads(
        query_records(
            client,
            view_space="sp_r",
            view_external_id="AlarmEvent",
            view_version="v1",
            stream_id="override-stream",
        )
    )
    assert client.data_modeling.records.filter.call_args.kwargs["stream_id"] == "override-stream"
    assert out["streamId"] == "override-stream"


def test_query_records_rejects_non_record_view() -> None:
    client = MagicMock()
    client.data_modeling.views.retrieve.return_value = [
        SimpleNamespace(
            space="cdf_cdm",
            external_id="CogniteAsset",
            version="v1",
            used_for="node",
            stream_id=None,
        )
    ]
    out = json.loads(
        query_records(
            client,
            view_space="cdf_cdm",
            view_external_id="CogniteAsset",
            view_version="v1",
        )
    )
    assert out["error"] == "InvalidArgument"
    assert "usedFor" in out["message"]
    assert client.data_modeling.records.filter.call_count == 0


def test_query_records_rejects_limit_over_max() -> None:
    client = MagicMock()
    out = json.loads(
        query_records(
            client,
            view_space="sp_r",
            view_external_id="AlarmEvent",
            view_version="v1",
            limit=MAX_RECORDS_FILTER_LIMIT + 1,
        )
    )
    assert out["error"] == "InvalidArgument"
    assert str(MAX_RECORDS_FILTER_LIMIT) in out["message"]
    assert client.data_modeling.views.retrieve.call_count == 0


def test_query_records_rejects_missing_stream() -> None:
    client = MagicMock()
    client.data_modeling.views.retrieve.return_value = [_record_view(stream_id=None)]
    out = json.loads(
        query_records(
            client,
            view_space="sp_r",
            view_external_id="AlarmEvent",
            view_version="v1",
        )
    )
    assert out["error"] == "InvalidArgument"
    assert "streamId" in out["message"]


def test_query_records_rejects_last_updated_time_without_lower_bound() -> None:
    client = MagicMock()
    client.data_modeling.views.retrieve.return_value = [_record_view()]
    out = json.loads(
        query_records(
            client,
            view_space="sp_r",
            view_external_id="AlarmEvent",
            view_version="v1",
            last_updated_time={"lte": 1700000000000},
        )
    )
    assert out["error"] == "InvalidArgument"
    assert "gte" in out["message"] or "gt" in out["message"]
    assert "lower bound" in out["message"]
    assert client.data_modeling.records.filter.call_count == 0


def test_query_records_rejects_unknown_last_updated_time_keys() -> None:
    client = MagicMock()
    client.data_modeling.views.retrieve.return_value = [_record_view()]
    out = json.loads(
        query_records(
            client,
            view_space="sp_r",
            view_external_id="AlarmEvent",
            view_version="v1",
            last_updated_time={"gte": 1, "since": 2},
        )
    )
    assert out["error"] == "InvalidArgument"
    assert "unknown keys" in out["message"]
    assert client.data_modeling.records.filter.call_count == 0


def test_query_records_rejects_multi_stream_view_without_override() -> None:
    client = MagicMock()
    client.data_modeling.views.retrieve.return_value = [
        _record_view(stream_id=["stream-a", "stream-b"])
    ]
    out = json.loads(
        query_records(
            client,
            view_space="sp_r",
            view_external_id="AlarmEvent",
            view_version="v1",
        )
    )
    assert out["error"] == "InvalidArgument"
    assert "multiple streams" in out["message"]
    assert client.data_modeling.records.filter.call_count == 0
