"""The admin routes (anything that changes datasources, LLMs or the index) need an admin role.

The role comes from the same source as ``/query`` (``nl2sql_api.identity``, ``api.auth`` in ``nl2sql.yaml``). A
request is admin when one of its roles is in ``policies.admin_roles`` (default ``admin``). With ``api.auth: none``
the admin routes answer the local operator only: a request made directly to localhost.
"""
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from datetime import datetime, timezone

from nl2sql import AcceptReport, ApiKey, DatasourceStatus, EvalReport, LLMChange, Proposal

from nl2sql.testing.config import make_config
from nl2sql_api.dependencies import get_engine
from nl2sql_api.jobs import Jobs
from nl2sql_api.main import app

DATASOURCE = {"id": "ds", "type": "sqlite", "connection": {"database": "ds.db"}}

ADMIN_ROUTES = [
    ("post", "/api/v1/datasources", {"config": DATASOURCE}),
    ("post", "/api/v1/datasources", {"config": DATASOURCE, "save": True}),
    ("post", "/api/v1/datasources/test", {"config": DATASOURCE}),
    ("get", "/api/v1/datasource-types", None),
    ("delete", "/api/v1/datasources/ds", None),
    ("put", "/api/v1/settings/llm", {"provider": "openai", "model": "gpt-test"}),
    ("patch", "/api/v1/settings/llm", {"default": {"provider": "openai", "model": "gpt-test"}}),
    ("post", "/api/v1/jobs/index", {}),
    ("post", "/api/v1/jobs/profile", {}),
    ("post", "/api/v1/jobs/eval", {"mode": "plans"}),
    ("post", "/api/v1/jobs/demo", {}),
    ("get", "/api/v1/evals/suites", None),
    ("get", "/api/v1/evals/scorers", None),
    ("get", "/api/v1/api-keys", None),
    ("post", "/api/v1/api-keys", {"user_id": "ann", "roles": ["analyst"]}),
    ("delete", "/api/v1/api-keys/ab12cd34", None),
    ("delete", "/api/v1/index", None),
    ("get", "/api/v1/index/check", None),
    ("post", "/api/v1/knowledge/reload", None),
    ("get", "/api/v1/proposals", None),
    ("get", "/api/v1/proposals/p1", None),
    ("post", "/api/v1/proposals/accept", {"ids": ["p1"]}),
    ("post", "/api/v1/proposals/reject", {"ids": ["p1"]}),
    ("post", "/api/v1/proposals/examples", {"datasource_id": "ds", "questions": ["How many orders?"]}),
]
ADMIN_IDS = [f"{method.upper()} {path}" for method, path, _ in ADMIN_ROUTES]

PROXY = {"auth": "proxy", "proxy": {"trusted_from": ["127.0.0.1/32", "203.0.113.7/32"]}}


def _as(roles):
    return {"X-Forwarded-User": "ann", "X-NL2SQL-Roles": roles}


READ_ONLY_ROUTES = ["/api/v1/health", "/api/v1/datasources", "/api/v1/index"]


class _Recorder:
    """One namespace of the fake engine: each listed call is recorded, then answered."""

    def __init__(self, engine, answers):
        self._engine = engine
        self._answers = answers

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self._engine.calls.append(name)
            answer = self._answers[name]
            if isinstance(answer, Exception):
                raise answer
            return answer() if callable(answer) else answer
        return call


class AdminEngine:
    """Records every admin call so a refused request can be shown to do nothing."""

    def __init__(self, config):
        self.config = config
        self.calls = []
        self.datasources = _Recorder(self, {
            "add": None, "remove": None, "list": list, "types": list, "save": Path("datasources/ds.yaml"),
            "test": DatasourceStatus(id="ds", status="ready")})
        self.llm = _Recorder(self, {"replace": lambda: LLMChange(), "set_models": lambda: LLMChange()})
        self.evals = _Recorder(self, {"load": list, "scorers": list, "run": lambda: EvalReport(mode="plans")})
        self.api_keys = _Recorder(self, {"list": list, "revoke": None, "create": lambda: (ApiKey(
            id="ab12cd34", label="", user_id="ann", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc)), "t")})
        self.add_demo = lambda **kwargs: SimpleNamespace(ok=True, stats=[], empty=[], errors=[])
        self.index = _Recorder(self, {"build": lambda: SimpleNamespace(ok=True, stats=[], empty=[], errors=[],
                                                                       cancelled=False),
                                      "clear": None, "health": lambda: {"status": "ok"}, "check": list})
        self.knowledge = _Recorder(self, {"reload": list, "profile": list})
        self.proposals = _Recorder(self, {"list": list, "get": lambda: Proposal(
            id="p1", kind="term", datasource_id="ds", target="revenue", change={"definition": "x"},
            origin="clarification", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc)), "accept": AcceptReport, "reject": list, "propose_examples": list})


@pytest.fixture
def make_client(tmp_path):
    clients = []

    def _make(host="127.0.0.1", **sections):
        sections.setdefault("evals", {"suites": ["evals/chinook.yaml"]})  # an eval job needs a suite to run
        engine = AdminEngine(make_config(tmp_path / f"project-{len(clients)}", **sections))
        app.dependency_overrides[get_engine] = lambda: engine
        if hasattr(app.state, "jobs"):
            app.state.jobs.close()
        app.state.jobs = Jobs(poll_s=0.01)
        client = TestClient(app, base_url="http://localhost", client=(host, 50000), raise_server_exceptions=False)
        clients.append(client)
        return client, engine

    yield _make
    app.dependency_overrides.clear()
    if hasattr(app.state, "jobs"):
        app.state.jobs.close()
        del app.state.jobs
    for client in clients:
        client.close()


def _call(client, method, path, body, headers=None):
    kwargs = {"headers": headers or {}}
    if body is not None:
        kwargs["json"] = body
    return client.request(method.upper(), path, **kwargs)


@pytest.mark.parametrize("method,path,body", [
    ("post", "/api/v1/datasources", {"config": DATASOURCE}),
    ("put", "/api/v1/settings/llm", {"provider": "openai", "model": "gpt-test"}),
], ids=["POST /api/v1/datasources", "PUT /api/v1/settings/llm"])
def test_auth_none_refuses_a_foreign_host_header(make_client, method, path, body):
    client, engine = make_client()
    response = _call(client, method, path, body, headers={"Host": "example.com"})
    assert response.status_code == 403, response.text
    assert "api.auth" in response.json()["error"]["message"]
    assert engine.calls == []


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
@pytest.mark.parametrize("method,path,body", [("post", "/api/v1/datasources", {"config": DATASOURCE})], ids=["POST /api/v1/datasources"])
def test_auth_none_allows_the_local_operator(make_client, method, path, body, host):
    client, _ = make_client()
    response = _call(client, method, path, body, headers={"Host": host})
    assert response.status_code in (200, 201, 202, 204), response.text


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES, ids=ADMIN_IDS)
def test_a_role_that_is_not_admin_is_a_403(make_client, method, path, body):
    client, engine = make_client(api={"auth": "static", "static_role": "analyst"})
    response = _call(client, method, path, body)
    assert response.status_code == 403, response.text
    assert "policies.admin_roles" in response.json()["error"]["fix"]
    assert engine.calls == []


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES, ids=ADMIN_IDS)
def test_the_admin_role_is_accepted(make_client, method, path, body):
    client, _ = make_client(host="203.0.113.7", api=PROXY)
    response = _call(client, method, path, body, headers=_as("viewer, admin"))
    assert response.status_code in (200, 201, 202, 204), response.text


def test_a_proxy_request_without_a_user_header_is_a_401(make_client):
    client, engine = make_client(host="127.0.0.1", api=PROXY)
    assert client.post("/api/v1/jobs/index", json={}).status_code == 401
    assert engine.calls == []


def test_the_admin_roles_come_from_the_policies(make_client, monkeypatch):
    # NL2SQL_API_ADMIN_ROLES is not read any more: policies.admin_roles is the list.
    monkeypatch.setenv("NL2SQL_API_ADMIN_ROLES", "admin")
    client, _ = make_client(host="127.0.0.1", api=PROXY, policies={"allow_all": True, "admin_roles": ["ops", "owner"]})
    assert client.post("/api/v1/jobs/index", json={}, headers=_as("owner")).status_code == 202
    assert client.post("/api/v1/jobs/index", json={}, headers=_as("admin")).status_code == 403


def test_the_body_never_carries_the_role(make_client):
    client, engine = make_client(api={"auth": "static", "static_role": "viewer"})
    body = {"config": DATASOURCE, "user_context": {"roles": ["admin"]}}
    assert client.post("/api/v1/datasources", json=body).status_code == 403
    assert engine.calls == []


@pytest.mark.parametrize("path", READ_ONLY_ROUTES)
def test_read_only_routes_stay_open(make_client, path):
    client, _ = make_client(api={"auth": "static", "static_role": "viewer"})
    assert client.get(path).status_code == 200


def test_a_failed_add_datasource_does_not_echo_the_exception(make_client):
    client, engine = make_client()
    engine.datasources._answers["add"] = RuntimeError(
        "could not connect to postgresql://app:hunter2@db.internal:5432/sales")
    response = client.post("/api/v1/datasources", json={"config": {**DATASOURCE, "id": "sales"}})
    assert response.status_code == 500
    assert "hunter2" not in response.text and "db.internal" not in response.text
    assert response.json()["error"]["request_id"]
