"""Every route the API declares carries a summary, a description and a tag in the schema."""

from fastapi.routing import APIRoute

from nl2sql_api.routes import (answers, approvals, conversations, dashboards, datasources, evals, health, index, jobs, knowledge, query,
                               settings, workspaces)

PREFIX = "/api/v1"


def _routes():
    """Every (method, path) the routers declare, as main.py mounts them under /api/v1."""
    return [(method, PREFIX + route.path) for module in (query, approvals, health, datasources, settings, evals, index, knowledge,
                                                          jobs, conversations, dashboards, workspaces, answers)
            for route in module.router.routes if isinstance(route, APIRoute) for method in sorted(route.methods)]


def test_the_schema_lists_every_route_with_a_summary_and_a_description(api_client):
    client, _ = api_client()
    paths = client.get("/openapi.json").json()["paths"]
    routes = _routes()
    assert len(routes) == 95
    assert sum(len(ops) for ops in paths.values()) == len(routes)
    for method, path in routes:
        operation = paths[path][method.lower()]
        assert operation.get("summary"), f"{method} {path} has no summary"
        assert operation.get("description"), f"{method} {path} has no description"
        assert operation.get("tags"), f"{method} {path} has no tag"


