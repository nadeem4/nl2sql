from types import SimpleNamespace

import pytest

from nl2sql.common.errors import ErrorCode
from nl2sql.config import Datasource, Limits
from nl2sql.datasources.registry import DatasourceRegistry
from nl2sql.execution.contracts import ExecutorRequest, ExecutorResponse
from nl2sql.execution.executor.sql_executor import SqlExecutorService
from nl2sql.pipeline.nodes.executor.node import ExecutorNode
from nl2sql.secrets.manager import SecretManager
from nl2sql_sdk.capabilities import DatasourceCapability
from nl2sql.testing import OpenConnection, adapter_registry
from nl2sql.testing.runtime import fake_runtime


class FakeAdapter:
    interface_version = 2
    title = "Fake"
    connection_model = OpenConnection
    driver_modules = ()
    install_hint = ""

    def __init__(self, capabilities):
        self._capabilities = capabilities

    def __call__(self, *args, **kwargs):
        # The registry builds adapters from a class; this stands in for one.
        return self

    def capabilities(self):
        if isinstance(self._capabilities, Exception):
            raise self._capabilities
        return self._capabilities


def _ctx(adapters, monkeypatch):
    # A real registry, so the node goes through its one capability check.
    registry = DatasourceRegistry(SecretManager(), adapter_registry(dict(adapters)))
    for ds_id in adapters:
        registry.register_datasource(Datasource(id=ds_id, type=ds_id))
    return fake_runtime(ds_registry=registry, settings={"tenant_id": "t1"})


def _state(datasource_id):
    return SimpleNamespace(
        trace_id="trace-1",
        subgraph_name="sql_agent",
        user_context=None,
        sub_query=SimpleNamespace(id="sq_1", datasource_id=datasource_id, schema_version="v1"),
        generator_response=SimpleNamespace(sql_draft="SELECT 1"),
    )


def _patch_execute(monkeypatch):
    def fake_execute(self, request: ExecutorRequest) -> ExecutorResponse:
        return ExecutorResponse(
            executor_name="fake-sql",
            subgraph_name=request.subgraph_name,
            node_id=request.node_id,
            trace_id=request.trace_id,
            tenant_id="t1",
        )

    monkeypatch.setattr(SqlExecutorService, "execute", fake_execute)


def test_executor_node_runs_sql_executor_for_sql_capable_datasource(monkeypatch):
    # Pins the capability gate: SUPPORTS_SQL reaches the SQL executor.
    # Arrange
    _patch_execute(monkeypatch)
    node = ExecutorNode(_ctx({"sql_ds": FakeAdapter({DatasourceCapability.SUPPORTS_SQL})}, monkeypatch))

    # Act
    result = node(_state("sql_ds"))

    # Assert
    assert result["executor_response"].executor_name == "fake-sql"
    assert not result["errors"]


@pytest.mark.parametrize("ds_id, adapter", [("rest_ds", FakeAdapter({"supports_rest"})),
                                            ("broken_ds", FakeAdapter(RuntimeError("boom")))],
                         ids=["without_sql_capability", "capability_lookup_raises"])
def test_executor_node_refuses_datasource_without_sql_capability_or_when_the_lookup_raises(monkeypatch, ds_id, adapter):
    # Pins the capability gate: no SUPPORTS_SQL, or a failing capabilities() call, means no executor, not a SQL run.
    # Arrange
    _patch_execute(monkeypatch)
    node = ExecutorNode(_ctx({ds_id: adapter}, monkeypatch))

    # Act
    result = node(_state(ds_id))

    # Assert
    assert result["executor_response"] is None
    assert len(result["errors"]) == 1
    error = result["errors"][0]
    assert error.message == f"No executor available for datasource '{ds_id}'."
    assert error.error_code == ErrorCode.INVALID_STATE
