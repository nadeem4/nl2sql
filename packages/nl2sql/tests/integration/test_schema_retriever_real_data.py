from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from demo_support import private_storage, project_config

from nl2sql import load_config
from nl2sql.runtime import Runtime
from nl2sql.pipeline.nodes.decomposer.schemas import SubQuery
from nl2sql.pipeline.nodes.schema_retriever.node import SchemaRetrieverNode
from nl2sql.pipeline.state import SubgraphExecutionState
from nl2sql.policies import UserContext


def _project_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _load_sample_questions(root: Path) -> dict[str, list[str]]:
    """The demo's guided questions, by datasource (``nl2sql.datasets.demo``)."""
    from nl2sql.datasets.demo import DEMO_QUESTIONS_BY_DATASOURCE

    return {ds: list(questions) for ds, questions in DEMO_QUESTIONS_BY_DATASOURCE.items()}


@pytest.fixture(scope="module")
def indexed_env(demo_project, tmp_path_factory) -> SimpleNamespace:
    root = _project_root()
    tmp_dir = tmp_path_factory.mktemp("schema_retriever_real_data")
    path = project_config(demo_project, f"{tmp_dir.name}.yaml", llm={"provider": "openai", "model": "gpt-4o", "api_key": "${env:OPENAI_API_KEY}"},
                          storage=private_storage(demo_project, tmp_dir / "store"))

    ctx = Runtime.from_config(load_config(path))
    try:
        yield SimpleNamespace(ctx=ctx, root=root, tmp_dir=tmp_dir)
    finally:
        ctx.close()


def pytest_generate_tests(metafunc):
    if "datasource_id" in metafunc.fixturenames and "user_query" in metafunc.fixturenames:
        root = _project_root()
        questions = _load_sample_questions(root)
        # Chinook is a single datasource, so take several of its questions
        # rather than one per datasource: otherwise this shrinks to one case.
        cases = []
        for ds_id, items in questions.items():
            for question in (items or [])[:4]:
                cases.append((ds_id, question))
        metafunc.parametrize(("datasource_id", "user_query"), cases)


def test_schema_retriever_real_data(indexed_env, datasource_id, user_query) -> None:
    node = SchemaRetrieverNode(indexed_env.ctx)
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id=datasource_id, intent=user_query),
        # The demo has no default role, and a caller with none reads nothing.
        user_context=UserContext(roles=["admin"]),
    )

    result = node(state)

    tables = result["relevant_tables"]
    assert tables
    assert all(t.name for t in tables)
