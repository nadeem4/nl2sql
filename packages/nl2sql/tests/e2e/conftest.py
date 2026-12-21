from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from demo_support import CLI, PROVIDER_KEYS, _base_env, copy_demo, fake_llm_section, private_storage, project_config

from nl2sql import load_config
from nl2sql.datasets.demo import DEMO_QUESTIONS_BY_DATASOURCE
from nl2sql.runtime import Runtime
from nl2sql.testing.fake_llm import FakeLLMServer

__all__ = ["PROVIDER_KEYS", "_base_env", "copy_demo", "fake_llm_section", "private_storage", "project_config",
           "run_cli", "run_in_process"]


@pytest.fixture
def fake_llm(demo_project, tmp_path):
    """``fake_llm(rules)`` serves ``rules``; returns ``(server, env)`` and writes ``fake.yaml``.

    ``fake.yaml`` points at a private copy of the demo's index and state store
    (``private_storage``), as every test's config must.
    """
    servers = []
    store = private_storage(demo_project, tmp_path / "fake-llm-store")

    def _make(rules):
        server = FakeLLMServer(rules).start()
        servers.append(server)
        project_config(demo_project, "fake.yaml", llm=fake_llm_section(server.base_url), storage=store)
        env = _base_env()
        env["OPENAI_API_KEY"] = "sk-fake"
        return server, env

    yield _make
    for s in servers:
        s.stop()


def run_cli(root, env, *args, config="fake.yaml", timeout=300):
    # The CLI writes UTF-8 (``configure_output_encoding`` forces it). Decoding
    # with the locale encoding instead raises UnicodeDecodeError inside
    # subprocess' reader thread on a Windows box whose code page is cp1252, and
    # leaves ``stdout`` as None, so name the encoding here.
    return subprocess.run(CLI + ["--config", str(Path(root) / config), *args], cwd=root, env=env,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


def run_in_process(monkeypatch, root, question, *, config="fake.yaml", role="admin", key="sk-fake", **kwargs):
    """One question through an engine built in this process, as ``nl2sql run`` would ask it."""
    from nl2sql import NL2SQL, UserContext

    monkeypatch.setenv("OPENAI_API_KEY", key)
    with NL2SQL.from_config(Path(root) / config) as engine:
        user = UserContext(roles=[role], tenant_id=engine.config.settings.tenant_id)
        return engine.run_query(question, user_context=user, **kwargs)


@pytest.fixture(scope="module")
def demo_env(demo_project, tmp_path_factory) -> SimpleNamespace:
    """A runtime over the demo's databases, on a private copy of the session index."""
    root = tmp_path_factory.mktemp("pipeline_e2e")
    llm = {"provider": "openai", "model": "gpt-4o", "api_key": "${env:OPENAI_API_KEY}"}
    path = project_config(demo_project, f"{root.name}.yaml", llm=llm,
                          storage=private_storage(demo_project, root / "store"),
                          settings={"pipeline": {"timeout_s": 180}})
    ctx = Runtime.from_config(load_config(path))
    try:
        yield SimpleNamespace(ctx=ctx)
    finally:
        ctx.close()


@pytest.fixture(scope="module")
def sample_questions() -> dict[str, list[str]]:
    return {ds: list(questions) for ds, questions in DEMO_QUESTIONS_BY_DATASOURCE.items()}
