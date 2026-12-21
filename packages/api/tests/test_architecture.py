"""The REST API returns the engine's own result model, so the two cannot drift."""
import nl2sql


def test_the_query_response_is_the_engine_result_so_the_two_cannot_drift():
    from nl2sql_api.routes import query

    route = next(r for r in query.router.routes if r.path == "/query" and "POST" in r.methods)
    assert route.response_model is nl2sql.QueryResult
