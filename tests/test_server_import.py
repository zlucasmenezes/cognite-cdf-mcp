"""Smoke: MCP server module loads and registers tools (no CDF network)."""

from __future__ import annotations

from cognite_cdf_mcp.tools.params import DEFAULT_DRY_RUN


def test_server_imports_and_registers_core_tools() -> None:
    from cognite_cdf_mcp.server import mcp

    tools = {t.name: t for t in mcp._tool_manager.list_tools()}
    assert "list_environments" in tools
    assert "use_environment" in tools
    assert "get_access" in tools
    assert "query_instances" in tools
    assert "list_record_views" in tools
    assert "query_records" in tools
    assert "get_filter_docs" in tools

    # CDF tools expose optional environment; filter docs does not call CDF.
    assert "environment" in tools["query_instances"].parameters["properties"]
    assert "environment" in tools["list_record_views"].parameters["properties"]
    assert "environment" in tools["query_records"].parameters["properties"]
    assert "environment" in tools["get_access"].parameters["properties"]
    assert "space" in tools["get_access"].parameters["properties"]
    assert "environment" not in tools["get_filter_docs"].parameters.get("properties", {})
    assert "environment" not in tools["list_environments"].parameters.get("properties", {})

    # Session helpers are closed-world and readOnly so write-gated hosts still
    # allow env switching for query workflows.
    for name in ("list_environments", "use_environment"):
        ann = tools[name].annotations
        assert ann.read_only_hint is True, name
        assert ann.open_world_hint is False, name
        assert ann.destructive_hint is False, name

    # Static filter docs do not call CDF; live instance queries stay open-world.
    filter_docs = tools["get_filter_docs"].annotations
    assert filter_docs.open_world_hint is False
    assert filter_docs.read_only_hint is True
    assert tools["query_instances"].annotations.open_world_hint is True
    assert tools["list_record_views"].annotations.read_only_hint is True
    assert tools["query_records"].annotations.read_only_hint is True
    assert tools["query_records"].annotations.open_world_hint is True
    query_records_doc = tools["query_records"].description or ""
    assert "nextCursor" in query_records_doc or "does not paginate" in query_records_doc
    assert "last_updated_time" in tools["query_records"].parameters["properties"]

    # Schema write tools added on feat/schema-writes must stay registered.
    for name in (
        "apply_containers",
        "apply_views",
        "apply_data_models",
        "delete_container_indexes",
        "delete_container_constraints",
        "delete_containers",
        "delete_data_models",
    ):
        assert name in tools, name

    # Write tools share DEFAULT_DRY_RUN (experimental safety switch).
    for name in (
        "apply_spaces",
        "apply_containers",
        "apply_views",
        "apply_data_models",
        "delete_spaces",
        "delete_containers",
        "delete_data_models",
        "delete_container_indexes",
        "delete_container_constraints",
        "apply_instances",
        "delete_instances",
        "delete_view",
    ):
        props = tools[name].parameters["properties"]
        assert props["dry_run"].get("default") is DEFAULT_DRY_RUN, name
        assert "environment" in props, name

    for name in ("apply_containers", "apply_views", "apply_data_models"):
        doc = tools[name].description or ""
        assert "100" in doc, name
        assert "completedBatches" in doc, name
        assert tools[name].annotations.destructive_hint is False, name

    apply_containers_doc = tools["apply_containers"].description or ""
    assert "indexes" in apply_containers_doc
    assert "constraints" in apply_containers_doc
    assert "delete_container_indexes" in apply_containers_doc
    assert "delete_container_constraints" in apply_containers_doc

    delete_indexes = tools["delete_container_indexes"]
    delete_indexes_doc = delete_indexes.description or ""
    assert "10" in delete_indexes_doc
    assert "completedBatches" in delete_indexes_doc
    assert delete_indexes.annotations.destructive_hint is True

    delete_constraints = tools["delete_container_constraints"]
    delete_constraints_doc = delete_constraints.description or ""
    assert "10" in delete_constraints_doc
    assert "completedBatches" in delete_constraints_doc
    assert "apply_containers" in delete_constraints_doc
    assert delete_constraints.annotations.destructive_hint is True

    delete_containers = tools["delete_containers"]
    delete_containers_doc = delete_containers.description or ""
    assert "100" in delete_containers_doc
    assert "completedBatches" in delete_containers_doc
    assert "does not validate dependency conflicts" in " ".join(delete_containers_doc.split())
    assert delete_containers.annotations.destructive_hint is True

    delete_data_models = tools["delete_data_models"]
    delete_data_models_doc = delete_data_models.description or ""
    assert "100" in delete_data_models_doc
    assert "completedBatches" in delete_data_models_doc
    assert "does not delete its referenced views" in " ".join(delete_data_models_doc.split())
    assert delete_data_models.annotations.destructive_hint is True

    apply_doc = tools["apply_instances"].description or ""
    assert "replace=true" in apply_doc
    assert "clears omitted properties" in apply_doc
    assert "auto_create_direct_relations" in apply_doc
    assert "empty target nodes" in apply_doc
    assert tools["apply_instances"].annotations.destructive_hint is False

    aggregate = tools["aggregate_instances"]
    aggregate_doc = " ".join((aggregate.description or "").split())
    assert "operator" not in aggregate.parameters["properties"]
    assert "no operator parameter" in aggregate_doc
    assert "defaults to AND" in aggregate_doc

    for name in ("apply_spaces", "delete_spaces"):
        doc = tools[name].description or ""
        assert "100" in doc, name
        assert "completedBatches" in doc, name
    delete_spaces_doc = " ".join((tools["delete_spaces"].description or "").split())
    assert "does not validate dependency conflicts" in delete_spaces_doc
    assert "skip ids that do not exist" in delete_spaces_doc
    assert "missing" in delete_spaces_doc

    delete_view_doc = " ".join((tools["delete_view"].description or "").split())
    assert "wouldDelete" in delete_view_doc
    assert "access" in delete_view_doc
