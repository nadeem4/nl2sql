from types import SimpleNamespace

import pytest

from nl2sql.pipeline.nodes.validator.node import LogicalValidatorNode
from nl2sql.pipeline.nodes.ast_planner.schemas import (
    PlanModel,
    TableRef,
    SelectItem,
    Expr,
    GroupByItem,
    JoinSpec,
    OrderItem,
    ASTPlannerResponse,
)
from nl2sql.pipeline.nodes.decomposer.schemas import SubQuery, ExpectedColumn
from nl2sql.pipeline.state import SubgraphExecutionState
from nl2sql.pipeline.nodes.schema_retriever.schema import Table, Column
from nl2sql.policies import UserContext
from nl2sql.common.errors import ErrorCode, ErrorSeverity
from nl2sql.testing.runtime import fake_runtime


def _col(alias: str, name: str):
    return Expr(kind="column", alias=alias, column_name=name)


def _ctx(strict_columns=True):
    return fake_runtime(ds_registry=SimpleNamespace(), policies={"allow_all": True},
                        settings={"pipeline": {"strict_columns": strict_columns}})


def test_logical_validator_rejects_missing_plan():
    # Validates plan presence because validation must fail closed.
    # Arrange
    node = LogicalValidatorNode(_ctx())
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        user_context=UserContext(),
    )

    # Act
    result = node(state)

    # Assert
    assert result["errors"][0].error_code == ErrorCode.MISSING_PLAN


def test_logical_validator_detects_join_alias_mismatch():
    # Validates join alias checks because invalid joins must be blocked.
    # Arrange
    node = LogicalValidatorNode(_ctx())
    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="users", alias="u")],
        select_items=[SelectItem(expr=_col("u", "id"))],
        joins=[
            JoinSpec(
                left_alias="u",
                right_alias="o",
                join_type="inner",
                condition=Expr(kind="binary", op="=", left=_col("u", "id"), right=_col("o", "user_id")),
            )
        ],
    )
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        relevant_tables=[Table(name="users", columns=[Column(name="id", type="int")])],
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(),
    )

    # Act
    result = node(state)

    # Assert
    assert any(e.error_code == ErrorCode.JOIN_TABLE_NOT_IN_PLAN for e in result["errors"])


def test_logical_validator_expected_schema_mismatch():
    # Validates expected schema enforcement because downstream expects strict columns.
    # Arrange
    node = LogicalValidatorNode(_ctx())
    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="users", alias="u")],
        select_items=[SelectItem(expr=_col("u", "id"), alias="user_id")],
        joins=[],
    )
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(
            id="sq1",
            datasource_id="ds1",
            intent="q",
            expected_schema=[ExpectedColumn(name="id", dtype="int")],
        ),
        relevant_tables=[Table(name="users", columns=[Column(name="id", type="int")])],
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(),
    )

    # Act
    result = node(state)

    # Assert
    assert any(e.error_code == ErrorCode.INVALID_PLAN_STRUCTURE for e in result["errors"])


def test_logical_validator_duplicate_aliases():
    # Validates alias collision detection because duplicate aliases break scoping.
    node = LogicalValidatorNode(_ctx())
    plan = PlanModel(
        query_type="READ",
        tables=[
            TableRef(name="users", alias="t"),
            TableRef(name="orders", alias="t"),
        ],
        select_items=[SelectItem(expr=_col("t", "id"))],
        joins=[],
    )
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        relevant_tables=[
            Table(name="users", columns=[Column(name="id", type="int")]),
            Table(name="orders", columns=[Column(name="id", type="int")]),
        ],
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(),
    )

    result = node(state)

    assert any(e.error_code == ErrorCode.INVALID_PLAN_STRUCTURE for e in result["errors"])


def test_logical_validator_ambiguous_column_without_alias():
    # Validates ambiguous column detection when alias is omitted.
    node = LogicalValidatorNode(_ctx())
    plan = PlanModel(
        query_type="READ",
        tables=[
            TableRef(name="users", alias="u"),
            TableRef(name="orders", alias="o"),
        ],
        select_items=[SelectItem(expr=Expr(kind="column", column_name="id"))],
        joins=[],
    )
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        relevant_tables=[
            Table(name="users", columns=[Column(name="id", type="int")]),
            Table(name="orders", columns=[Column(name="id", type="int")]),
        ],
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(),
    )

    result = node(state)

    assert any(e.error_code == ErrorCode.COLUMN_NOT_FOUND for e in result["errors"])


def test_logical_validator_column_not_found_strict_vs_warning():
    # Validates strict columns toggle because severity depends on settings.
    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="users", alias="u")],
        select_items=[SelectItem(expr=_col("u", "missing"))],
        joins=[],
    )
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        relevant_tables=[Table(name="users", columns=[Column(name="id", type="int")])],
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(),
    )

    node = LogicalValidatorNode(_ctx(strict_columns=False))
    result = node(state)
    assert any(e.error_code == ErrorCode.COLUMN_NOT_FOUND and e.severity.value == "WARNING" for e in result["errors"])

    node = LogicalValidatorNode(_ctx(strict_columns=True))
    result = node(state)
    assert any(e.error_code == ErrorCode.COLUMN_NOT_FOUND and e.severity.value == "ERROR" for e in result["errors"])


def test_logical_validator_rejects_join_not_in_relationships():
    # Validates join relationship enforcement for deterministic planning.
    node = LogicalValidatorNode(_ctx())
    plan = PlanModel(
        query_type="READ",
        tables=[
            TableRef(name="users", alias="u"),
            TableRef(name="orders", alias="o"),
        ],
        select_items=[SelectItem(expr=_col("u", "id"))],
        joins=[
            JoinSpec(
                left_alias="u",
                right_alias="o",
                join_type="inner",
                condition=Expr(
                    kind="binary",
                    op="=",
                    left=_col("u", "id"),
                    right=_col("o", "account_id"),
                ),
            )
        ],
    )
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        relevant_tables=[
            Table(
                name="users",
                columns=[Column(name="id", type="int")],
                relationships=[
                    {
                        "from_table": "users",
                        "to_table": "orders",
                        "from_columns": ["id"],
                        "to_columns": ["user_id"],
                    }
                ],
            ),
            Table(name="orders", columns=[Column(name="user_id", type="int")]),
        ],
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(),
    )

    result = node(state)

    assert any(e.error_code == ErrorCode.INVALID_PLAN_STRUCTURE for e in result["errors"])


def _album_artist_snapshot():
    """Snapshot shaped exactly like a real one: keys and FK refs are
    ``TableRef.full_name`` (``[schema].[Table]``), not bare table names.

    Mirrors Chinook's ``Album.ArtistId -> Artist.ArtistId`` foreign key.
    """
    from nl2sql_sdk.schema import (
        ColumnContract,
        ForeignKeyContract,
        SchemaContract,
        SchemaMetadata,
        SchemaSnapshot,
        TableContract,
        TableMetadata,
    )
    from nl2sql_sdk.schema import TableRef as SdkTableRef

    album = SdkTableRef(schema_name="main", table_name="Album")
    artist = SdkTableRef(schema_name="main", table_name="Artist")

    return SchemaSnapshot(
        contract=SchemaContract(
            datasource_id="chinook",
            engine_type="sqlite",
            tables={
                album.full_name: TableContract(
                    table=album,
                    columns={
                        "AlbumId": ColumnContract(
                            name="AlbumId", data_type="int", is_primary_key=True
                        ),
                        "ArtistId": ColumnContract(name="ArtistId", data_type="int"),
                    },
                    foreign_keys=[
                        ForeignKeyContract(
                            constrained_columns=["ArtistId"],
                            referred_table=artist,
                            referred_columns=["ArtistId"],
                        )
                    ],
                ),
                artist.full_name: TableContract(
                    table=artist,
                    columns={
                        "ArtistId": ColumnContract(
                            name="ArtistId", data_type="int", is_primary_key=True
                        ),
                        "Name": ColumnContract(name="Name", data_type="string"),
                    },
                    foreign_keys=[],
                ),
            },
        ),
        metadata=SchemaMetadata(
            datasource_id="chinook",
            engine_type="sqlite",
            tables={
                album.full_name: TableMetadata(table=album, row_count=347, columns={}),
                artist.full_name: TableMetadata(table=artist, row_count=275, columns={}),
            },
        ),
    )


def _album_artist_plan():
    """The plan for "Which artist has the most albums?" -- a legitimate FK join."""
    return PlanModel(
        query_type="READ",
        tables=[
            TableRef(name="Artist", alias="ar"),
            TableRef(name="Album", alias="al"),
        ],
        select_items=[SelectItem(expr=_col("ar", "Name"))],
        joins=[
            JoinSpec(
                left_alias="ar",
                right_alias="al",
                join_type="inner",
                condition=Expr(
                    kind="binary",
                    op="=",
                    left=_col("ar", "ArtistId"),
                    right=_col("al", "ArtistId"),
                ),
            )
        ],
    )


def test_logical_validator_accepts_fk_join_from_retriever_output():
    # A genuine FK join must validate against the relationships the schema
    # retriever actually emits, which carry qualified ``[schema].[Table]``
    # names while plan tables carry bare names.
    # Arrange
    from nl2sql.pipeline.nodes.schema_retriever.node import SchemaRetrieverNode

    snapshot = _album_artist_snapshot()
    retriever = SchemaRetrieverNode(
        fake_runtime(
            vector_store=SimpleNamespace(snapshot=lambda _id: snapshot),
            state=SimpleNamespace(get_snapshot=lambda _id, _version: snapshot),
            policies={"allow_all": True},
        )
    )
    relevant_tables = retriever(
        SubgraphExecutionState(
            trace_id="t",
            sub_query=SubQuery(
                id="sq1", datasource_id="chinook", intent="which artist has the most albums"
            ),
        )
    )["relevant_tables"]

    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="chinook", intent="q"),
        relevant_tables=relevant_tables,
        ast_planner_response=ASTPlannerResponse(plan=_album_artist_plan()),
        user_context=UserContext(),
    )

    # Act
    result = LogicalValidatorNode(_ctx())(state)

    # Assert
    assert not [
        e
        for e in result["errors"]
        if e.error_code == ErrorCode.INVALID_PLAN_STRUCTURE
    ], [e.message for e in result["errors"]]


def test_logical_validator_still_rejects_non_fk_join_with_qualified_names():
    # The de-quoting normalization must not make the check permissive: a join
    # on a column pair that is NOT the foreign key is still rejected.
    # Arrange
    from nl2sql.pipeline.nodes.schema_retriever.node import SchemaRetrieverNode

    snapshot = _album_artist_snapshot()
    retriever = SchemaRetrieverNode(
        fake_runtime(
            vector_store=SimpleNamespace(snapshot=lambda _id: snapshot),
            state=SimpleNamespace(get_snapshot=lambda _id, _version: snapshot),
            policies={"allow_all": True},
        )
    )
    relevant_tables = retriever(
        SubgraphExecutionState(
            trace_id="t",
            sub_query=SubQuery(id="sq1", datasource_id="chinook", intent="x"),
        )
    )["relevant_tables"]

    plan = _album_artist_plan()
    # Artist.ArtistId = Album.AlbumId is not the declared foreign key.
    plan.joins[0].condition.right = _col("al", "AlbumId")

    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="chinook", intent="q"),
        relevant_tables=relevant_tables,
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(),
    )

    # Act
    result = LogicalValidatorNode(_ctx())(state)

    # Assert
    assert any(
        e.error_code == ErrorCode.INVALID_PLAN_STRUCTURE
        and e.message.startswith("Join does not match any allowed relationship.")
        for e in result["errors"]
    )


# --- plans the validator once crashed on or wrongly rejected ---


def _defects_ctx():
    return fake_runtime(ds_registry=SimpleNamespace(), policies={"allow_all": True})


def _defects_state(plan, tables):
    return SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        relevant_tables=tables,
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(roles=["admin"]),
    )


def _codes(result):
    return [e.error_code for e in result["errors"]]


def test_order_by_over_a_function_does_not_crash_the_validator():
    tables = [Table(name="orders", columns=[Column(name="id", type="int")])]
    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="orders", alias="o")],
        select_items=[
            SelectItem(
                alias="n",
                expr=Expr(
                    kind="func",
                    func_name="COUNT",
                    is_aggregate=True,
                    args=[Expr(kind="column", alias="o", column_name="id")],
                ),
            )
        ],
        group_by=[GroupByItem(expr=Expr(kind="column", alias="o", column_name="id"))],
        order_by=[
            OrderItem(
                direction="desc",
                expr=Expr(
                    kind="func",
                    func_name="COUNT",
                    is_aggregate=True,
                    args=[Expr(kind="column", alias="o", column_name="id")],
                ),
            )
        ],
    )

    result = LogicalValidatorNode(_defects_ctx())(_defects_state(plan, tables))

    assert ErrorCode.VALIDATOR_CRASH not in _codes(result), _codes(result)


def test_an_equality_filter_on_a_real_value_outside_the_sample_is_not_rejected():
    tables = [
        Table(
            name="artist",
            columns=[
                Column(name="artistid", type="int"),
                Column(
                    name="name",
                    type="string",
                    # Exactly what the adapter records: five of 275 real values.
                    stats={"sample_values": ["AC/DC", "Accept", "Aerosmith", "Alanis Morissette", "Alice In Chains"]},
                ),
            ],
        )
    ]
    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="artist", alias="a")],
        select_items=[SelectItem(expr=Expr(kind="column", alias="a", column_name="artistid"))],
        where=Expr(
            kind="binary",
            op="=",
            left=Expr(kind="column", alias="a", column_name="name"),
            # A real Artist.Name, simply not one of the five sampled.
            right=Expr(kind="literal", value="Iron Maiden"),
        ),
    )

    result = LogicalValidatorNode(_defects_ctx())(_defects_state(plan, tables))

    assert ErrorCode.INVALID_PLAN_STRUCTURE not in _codes(result), [e.message for e in result["errors"]]


def test_ascending_order_by_terms_validate_with_the_dialects_null_placement():
    """Plan terms now carry ``nulls_first``; the validator must still accept them."""
    tables = [Table(name="orders", columns=[Column(name="id", type="int"), Column(name="city", type="text")])]
    count = Expr(kind="func", func_name="COUNT", is_aggregate=True,
                 args=[Expr(kind="column", alias="o", column_name="id")])
    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="orders", alias="o")],
        select_items=[
            SelectItem(expr=Expr(kind="column", alias="o", column_name="city")),
            SelectItem(alias="n", expr=count),
        ],
        group_by=[GroupByItem(expr=Expr(kind="column", alias="o", column_name="city"))],
        order_by=[
            OrderItem(direction="asc", expr=count),
            OrderItem(direction="asc", expr=Expr(kind="column", alias="o", column_name="city")),
        ],
    )

    result = LogicalValidatorNode(_defects_ctx())(_defects_state(plan, tables))

    assert _codes(result) == [], _codes(result)


# --- policy ---


def test_logical_validator_enforces_policy_namespace():
    # Validates security enforcement because unauthorized tables must be blocked.
    # Arrange
    ctx = fake_runtime(ds_registry=SimpleNamespace(),
                       policies={"roles": {"user": {"description": "d", "allow": ["ds1.main.allowed"]}}})
    node = LogicalValidatorNode(ctx)

    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="secret", alias="s")],
        select_items=[SelectItem(expr=Expr(kind="column", alias="s", column_name="id"))],
        joins=[],
    )
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        relevant_tables=[Table(name="secret", columns=[Column(name="id", type="int")])],
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(roles=["user"]),
    )

    # Act
    result = node(state)

    # Assert
    assert any(e.error_code == ErrorCode.SECURITY_VIOLATION for e in result["errors"])


def test_logical_validator_missing_datasource_id_fails_closed():
    # Validates security enforcement when datasource_id is missing.
    ctx = fake_runtime(ds_registry=SimpleNamespace(), policies={"allow_all": True})
    node = LogicalValidatorNode(ctx)

    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="users", alias="u")],
        select_items=[SelectItem(expr=Expr(kind="column", alias="u", column_name="id"))],
        joins=[],
    )
    state = SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        relevant_tables=[Table(name="users", columns=[Column(name="id", type="int")])],
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(roles=["user"]),
    )
    state.sub_query.datasource_id = None

    result = node(state)

    assert any(e.error_code == ErrorCode.SECURITY_VIOLATION for e in result["errors"])


# --- column resolution ---


USERS_TO_ORDERS = {
    "from_table": "users",
    "to_table": "orders",
    "from_columns": ["id"],
    "to_columns": ["user_id"],
}


def _parity_ctx(allowed=("*",)):
    roles = {"admin": {"description": "d", "allow": list(allowed)}}
    return fake_runtime(ds_registry=SimpleNamespace(), policies={"roles": roles})


def _parity_tables():
    return [
        Table(
            name="users",
            columns=[Column(name="id", type="int"), Column(name="name", type="string")],
            relationships=[USERS_TO_ORDERS],
        ),
        Table(
            name="orders",
            columns=[
                Column(name="id", type="int"),
                Column(name="user_id", type="int"),
                Column(name="total", type="float"),
            ],
        ),
    ]


def _parity_state(plan, tables=None, roles=("admin",)):
    return SubgraphExecutionState(
        trace_id="t",
        sub_query=SubQuery(id="sq1", datasource_id="ds1", intent="q"),
        relevant_tables=_parity_tables() if tables is None else tables,
        ast_planner_response=ASTPlannerResponse(plan=plan),
        user_context=UserContext(roles=list(roles)),
    )


def _parity_joined_plan(select_items, joins=None):
    return PlanModel(
        query_type="READ",
        tables=[
            TableRef(name="users", alias="u"),
            TableRef(name="orders", alias="o"),
        ],
        select_items=select_items,
        joins=[
            JoinSpec(
                left_alias="u",
                right_alias="o",
                join_type="inner",
                condition=Expr(
                    kind="binary", op="=", left=_col("u", "id"), right=_col("o", "user_id")
                ),
            )
        ]
        if joins is None
        else joins,
    )


def _parity_messages(result):
    return " | ".join(e.message for e in result["errors"])


def test_unknown_column_is_reported_with_column_and_alias():
    # Validates that a qualified column missing from the schema is rejected.
    node = LogicalValidatorNode(_parity_ctx())
    plan = _parity_joined_plan([SelectItem(expr=_col("o", "nope"))])

    result = node(_parity_state(plan))

    assert ErrorCode.COLUMN_NOT_FOUND in _codes(result)
    message = _parity_messages(result)
    assert "nope" in message
    assert "o" in message


def test_ambiguous_column_across_join_is_reported():
    # Validates ambiguity detection: 'id' exists in both joined tables.
    node = LogicalValidatorNode(_parity_ctx())
    plan = _parity_joined_plan(
        [SelectItem(expr=Expr(kind="column", column_name="id"))]
    )

    result = node(_parity_state(plan))

    assert ErrorCode.COLUMN_NOT_FOUND in _codes(result)
    message = _parity_messages(result)
    assert "id" in message
    assert "mbiguous" in message


def test_valid_qualified_reference_across_join_passes():
    # Validates that a correct plan produces no blocking errors.
    node = LogicalValidatorNode(_parity_ctx())
    plan = _parity_joined_plan(
        [
            SelectItem(expr=_col("u", "name")),
            SelectItem(expr=_col("o", "total")),
        ]
    )

    result = node(_parity_state(plan))

    assert not [
        e
        for e in result["errors"]
        if e.severity in (ErrorSeverity.ERROR, ErrorSeverity.CRITICAL)
    ]


@pytest.mark.parametrize("star_alias", [None, "u"])
def test_select_star_is_accepted(star_alias):
    # Validates that wildcards are not treated as missing columns.
    node = LogicalValidatorNode(_parity_ctx())
    plan = _parity_joined_plan(
        [SelectItem(expr=Expr(kind="column", alias=star_alias, column_name="*"))]
    )

    result = node(_parity_state(plan))

    assert ErrorCode.COLUMN_NOT_FOUND not in _codes(result)


def test_undeclared_alias_is_reported():
    # Validates that a column bound to an alias absent from the plan is rejected.
    node = LogicalValidatorNode(_parity_ctx())
    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="users", alias="u")],
        select_items=[SelectItem(expr=_col("x", "id"))],
        joins=[],
    )

    result = node(_parity_state(plan))

    assert ErrorCode.COLUMN_NOT_FOUND in _codes(result)
    message = _parity_messages(result)
    assert "x" in message
    assert "id" in message


def test_column_present_in_only_one_joined_table_resolves_without_alias():
    # Validates that an unambiguous unqualified column is accepted.
    node = LogicalValidatorNode(_parity_ctx())
    plan = _parity_joined_plan(
        [SelectItem(expr=Expr(kind="column", column_name="total"))]
    )

    result = node(_parity_state(plan))

    assert ErrorCode.COLUMN_NOT_FOUND not in _codes(result)


def test_column_errors_in_where_and_having_are_reported():
    # Validates that resolution covers predicate clauses, not just SELECT.
    node = LogicalValidatorNode(_parity_ctx())
    plan = _parity_joined_plan([SelectItem(expr=_col("u", "name"))])
    plan.where = Expr(
        kind="binary",
        op="=",
        left=_col("u", "ghost"),
        right=Expr(kind="literal", value=1),
    )

    result = node(_parity_state(plan))

    assert ErrorCode.COLUMN_NOT_FOUND in _codes(result)
    assert "ghost" in _parity_messages(result)


def test_rbac_denial_still_fires_when_column_resolution_fails():
    # Security: policy enforcement must never be skipped because logical
    # validation already failed.
    node = LogicalValidatorNode(_parity_ctx(allowed=["ds1.main.allowed"]))
    plan = _parity_joined_plan([SelectItem(expr=_col("o", "nope"))])

    result = node(_parity_state(plan, roles=["user"]))

    codes = _codes(result)
    assert ErrorCode.SECURITY_VIOLATION in codes
    assert ErrorCode.COLUMN_NOT_FOUND in codes
    assert any(
        e.error_code == ErrorCode.SECURITY_VIOLATION
        and e.severity == ErrorSeverity.CRITICAL
        for e in result["errors"]
    )


def test_missing_table_is_reported_as_table_not_found():
    # sqlglot's qualify() ignores relations absent from the schema, so the
    # validator keeps its own table-existence check.
    node = LogicalValidatorNode(_parity_ctx())
    plan = PlanModel(
        query_type="READ",
        tables=[TableRef(name="ghosts", alias="g")],
        select_items=[SelectItem(expr=_col("g", "id"))],
        joins=[],
    )

    result = node(_parity_state(plan))

    assert ErrorCode.TABLE_NOT_FOUND in _codes(result)
    assert "ghosts" in _parity_messages(result)


def test_rbac_denial_still_fires_when_static_validation_crashes(monkeypatch):
    # Security: an unexpected failure inside structural/column validation must
    # not short-circuit policy enforcement.
    node = LogicalValidatorNode(_parity_ctx(allowed=["ds1.main.allowed"]))
    monkeypatch.setattr(
        LogicalValidatorNode,
        "_validate_static",
        lambda self, state: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    plan = _parity_joined_plan([SelectItem(expr=_col("u", "name"))])

    result = node(_parity_state(plan, roles=["user"]))

    codes = _codes(result)
    assert ErrorCode.SECURITY_VIOLATION in codes
    assert ErrorCode.VALIDATOR_CRASH in codes
