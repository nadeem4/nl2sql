from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from demo_support import private_storage, project_config

from nl2sql import load_config
from nl2sql.policies import UserContext
from nl2sql.runtime import Runtime
from nl2sql.llm.models import AgentConfig
from nl2sql.pipeline.nodes.datasource_resolver.node import DatasourceResolverNode
from nl2sql.pipeline.state import GraphState
from nl2sql.testing.fake_llm import FakeLLMServer, Rule

# The resolver's answerability check is an LLM call; a fake model says every
# question here is about Chinook.
_JUDGE = FakeLLMServer([Rule("AnswerabilityResponse",
                             {"answerable_datasource_ids": ["chinook"], "reason": "Chinook data."})])


def _use_fake_judge(ctx: Runtime) -> Runtime:
    ctx.llm_registry.register_llm(AgentConfig(
        provider="openai", model="gpt-4o", name="datasourceresolver",
        base_url=_JUDGE.base_url, api_key="-".join(["fake", "key"]),
    ))
    return ctx


def _project_root() -> Path:
    return Path(__file__).resolve().parents[4]


@pytest.fixture(scope="module")
def indexed_env(demo_project, tmp_path_factory) -> SimpleNamespace:
    root = _project_root()
    tmp_dir = tmp_path_factory.mktemp("resolver_real_data")
    llm = {"provider": "openai", "model": "gpt-4o", "api_key": "${env:OPENAI_API_KEY}"}
    path = project_config(demo_project, f"{tmp_dir.name}.yaml", llm=llm,
                          storage=private_storage(demo_project, tmp_dir / "store"))

    ctx = Runtime.from_config(load_config(path))
    _JUDGE.start()
    _use_fake_judge(ctx)

    try:
        yield SimpleNamespace(ctx=ctx, root=root, tmp_dir=tmp_dir)
    finally:
        _JUDGE.stop()
        ctx.close()


# Chinook is one datasource, so the resolver takes it without a vector search.
# What this still covers is the node against real stores: that every question
# resolves, inside the role's allowlist, with the schema version the store
# holds, and that the answerability check ran on the real description and tables.
@pytest.mark.parametrize(
    ("datasource_id", "user_query"),
    [
        ("chinook", "How many customers do we have, by country?"),
        ("chinook", "Who are the top 5 customers by total spend?"),
        ("chinook", "Which artist has the most albums?"),
        ("chinook", "What is the total revenue per year?"),
        ("chinook", "Which genre sells the most tracks?"),
        ("chinook", "Which employees support the most customers?"),
    ],
)
def test_datasource_resolver_real_queries(
    indexed_env, datasource_id, user_query
) -> None:
    node = DatasourceResolverNode(indexed_env.ctx)
    result = node(
        GraphState(user_query=user_query, user_context=UserContext(roles=["admin"]))
    )

    response = result["datasource_resolver_response"]
    assert response.resolved_datasources
    resolved_ids = {ds.datasource_id for ds in response.resolved_datasources}
    assert resolved_ids
    assert resolved_ids.issubset(set(response.allowed_datasource_ids))
    assert datasource_id in resolved_ids

    for resolved in response.resolved_datasources:
        live = indexed_env.ctx.vector_store.schema_version(resolved.datasource_id)
        assert resolved.schema_version == live

    prompt = "\n".join(m["content"] for m in _JUDGE.calls[-1]["body"]["messages"])
    assert '"id": "chinook"' in prompt and '"InvoiceLine"' in prompt
    # The description comes from the explicit datasource config the fixture
    # writes, not the settings path (tracker 54.1).
    assert "Chinook digital music store" in prompt
    assert prompt.endswith(user_query)
