"""The package boundaries, enforced by an AST scan of the source tree.

Every rule here is written down in ``docs/how-it-works/invariants.md`` and
stated in short form in the repo's ``CLAUDE.md``. A failure message names
the rule and the file that broke it.

This module is the one home for the boundary rules. Two neighbours stay where
they are because they belong to the package they constrain, and are not
repeated here:

* ``packages/api/tests/test_architecture.py`` -- the REST API imports only the
  top-level ``nl2sql`` namespace, and its response model *is* the engine's
  ``QueryResult``. It runs where ``nl2sql_api`` is installed.
* ``packages/nl2sql/tests/unit/test_validator_function_names.py`` -- the
  validator's function allow-list, which is the other half of "the model emits
  a plan, never SQL".

The scan is pure ``ast.parse`` over the working tree: no imports of the code
under test, and well under a second for the whole monorepo.
"""
from __future__ import annotations

import ast
import functools
import json
import pathlib
import re
import subprocess
import sys
import tomllib
from importlib.metadata import entry_points

import pytest

RULES = "docs/how-it-works/invariants.md"

PACKAGES = pathlib.Path(__file__).resolve().parents[3]
ENGINE = PACKAGES / "nl2sql" / "src" / "nl2sql"
SDK = PACKAGES / "sdk" / "src" / "nl2sql_sdk"
ADAPTERS = ENGINE / "adapters"
REPO = PACKAGES.parent
# The CLI app is its own distribution at the repository root, not under packages/.
CLI = REPO / "nl2sql-cli" / "src" / "nl2sql_cli"
SOURCES = [ENGINE, SDK, PACKAGES / "api" / "src" / "nl2sql_api", CLI]
SCRIPTS = REPO / "scripts"


# --------------------------------------------------------------------------
# The scan
# --------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def _tree(path: pathlib.Path) -> ast.Module:
    """The parsed file. Cached: every rule below walks the same few hundred files."""
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _module_name(path: pathlib.Path, root: pathlib.Path) -> str:
    parts = [root.name, *path.relative_to(root).with_suffix("").parts]
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


@functools.lru_cache(maxsize=None)
def _lazy_nodes(tree: ast.Module) -> frozenset[int]:
    """The ids of every node inside a function body: a deferred import."""
    lazy: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lazy.update(id(child) for child in ast.walk(node))
    return frozenset(lazy)


def _root_of(path: pathlib.Path) -> pathlib.Path:
    return next(root for root in SOURCES if path.is_relative_to(root))


def imports(path: pathlib.Path):
    """Yield ``(lineno, imported module, at module scope)`` for one file.

    Relative imports are resolved against the file's own package, so
    ``from .adapter import X`` in ``adapters/sqlite/`` reads as
    ``nl2sql.adapters.sqlite.adapter``.
    """
    tree = _tree(path)
    lazy = _lazy_nodes(tree)
    package = _module_name(path, _root_of(path))
    if path.name != "__init__.py":
        package = package.rpartition(".")[0]
    for node in ast.walk(tree):
        at_module_scope = id(node) not in lazy
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, at_module_scope
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".")
                base = ".".join(parts[: len(parts) - node.level + 1] + ([base] if base else []))
            yield node.lineno, base, at_module_scope
            for alias in node.names:
                yield node.lineno, f"{base}.{alias.name}", at_module_scope


@functools.lru_cache(maxsize=None)
def _docstrings(tree: ast.Module) -> frozenset[int]:
    out: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and body:
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                out.add(id(first.value))
    return frozenset(out)


def literals(path: pathlib.Path):
    """Yield ``(lineno, text)`` for every string literal that is not a docstring.

    f-string chunks are included: the date bug this rule exists for was an
    f-string. Comments are not: a comment cannot reach a database.
    """
    tree = _tree(path)
    skip = _docstrings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            yield node.lineno, node.value


@functools.lru_cache(maxsize=None)
def python_files(*roots: pathlib.Path) -> tuple[pathlib.Path, ...]:
    return tuple(path for root in roots for path in sorted(root.rglob("*.py")))


def _where(path: pathlib.Path) -> str:
    """``path`` relative to ``packages/``, or to the repository for a file outside it (``scripts/``)."""
    root = PACKAGES if PACKAGES in path.parents else REPO
    return str(path.relative_to(root)).replace("\\", "/")


def _broke(rule: str, offenders: list[str]) -> str:
    return f"{rule}\nThe rule is written down in {RULES}.\nBroken by:\n  " + "\n  ".join(offenders)


# --------------------------------------------------------------------------
# 1. The SDK depends on nothing
# --------------------------------------------------------------------------

SDK_SQLALCHEMY = SDK / "sqlalchemy"
SDK_TESTING = SDK / "testing"


def test_sdk_core_imports_only_pydantic_and_the_stdlib():
    """An adapter author installs the SDK, not the engine. ``sqlalchemy`` and ``testing`` are its extras."""
    allowed = {"pydantic", "nl2sql_sdk"} | set(sys.stdlib_module_names)
    offenders = [
        f"{_where(path)}:{lineno} {name}"
        for path in python_files(SDK)
        if not path.is_relative_to(SDK_SQLALCHEMY) and not path.is_relative_to(SDK_TESTING)
        for lineno, name, _ in imports(path)
        if name.partition(".")[0] not in allowed
        and not name.startswith(("nl2sql_sdk.sqlalchemy", "nl2sql_sdk.testing"))
    ]
    assert not offenders, _broke(
        "The SDK imports only pydantic and the standard library: it is the "
        "contract a third-party adapter compiles against, so it must not drag in the "
        "engine, SQLAlchemy or a driver. The SQLAlchemy base is nl2sql_sdk.sqlalchemy, "
        "installed with nl2sql-sdk[sqlalchemy], and the core never imports it.", offenders)


def test_the_sdk_sqlalchemy_base_imports_only_sqlalchemy_sqlglot_pydantic_and_the_stdlib():
    """``nl2sql_sdk.sqlalchemy`` is what an adapter on SQLAlchemy builds on: no engine, no driver."""
    allowed = {"pydantic", "nl2sql_sdk", "sqlalchemy", "sqlglot"} | set(sys.stdlib_module_names)
    assert SDK_SQLALCHEMY.is_dir(), "nl2sql_sdk/sqlalchemy/ holds the public SQLAlchemy base."
    offenders = [
        f"{_where(path)}:{lineno} {name}"
        for path in python_files(SDK_SQLALCHEMY)
        for lineno, name, _ in imports(path)
        if name.partition(".")[0] not in allowed
    ]
    assert not offenders, _broke(
        "nl2sql_sdk.sqlalchemy imports only SQLAlchemy, sqlglot, pydantic and the standard "
        "library: an adapter author installs nl2sql-sdk[sqlalchemy], not the engine.", offenders)


def test_the_sdk_conformance_kit_imports_only_pytest_sqlglot_pydantic_and_the_stdlib():
    """``nl2sql_sdk.testing`` is what an adapter's own tests subclass: no engine, no SQLAlchemy, no driver."""
    allowed = {"pydantic", "pytest", "sqlglot"} | set(sys.stdlib_module_names)
    assert SDK_TESTING.is_dir(), "nl2sql_sdk/testing/ holds the adapter conformance kit."
    offenders = [
        f"{_where(path)}:{lineno} {name}"
        for path in python_files(SDK_TESTING)
        for lineno, name, _ in imports(path)
        if name.partition(".")[0] not in allowed
        and not (name.startswith("nl2sql_sdk") and not name.startswith("nl2sql_sdk.sqlalchemy"))
    ]
    assert not offenders, _broke(
        "nl2sql_sdk.testing imports only pytest, sqlglot, pydantic, the SDK core and the standard "
        "library: the kit checks any adapter through DatasourceAdapter, so it needs no SQLAlchemy "
        "and no engine.", offenders)


def test_the_engine_has_no_sqlalchemy_base_of_its_own():
    """The built-ins build on ``nl2sql_sdk.sqlalchemy``, the base any adapter author uses."""
    assert not (ADAPTERS / "sqlalchemy_base").exists(), (
        "nl2sql/adapters/sqlalchemy_base/ moved to nl2sql_sdk/sqlalchemy/ (adapter SDK v2).")


def test_the_sdk_stores_module_imports_only_pydantic():
    """A store plugin (Qdrant, S3) installs the SDK for ``nl2sql_sdk.stores``, not the engine."""
    path = SDK / "stores.py"
    allowed = {"pydantic", "nl2sql_sdk"} | set(sys.stdlib_module_names)
    assert path.is_file(), "nl2sql_sdk/stores.py holds the four store interfaces."
    offenders = [f"{_where(path)}:{lineno} {name}" for lineno, name, _ in imports(path)
                 if name.partition(".")[0] not in allowed]
    assert not offenders, _broke(
        "nl2sql_sdk.stores imports only pydantic and the standard library: a store "
        "plugin compiles against it without the engine.", offenders)


def test_the_sdk_knowledge_module_imports_only_pydantic():
    """A knowledge-source plugin (a wiki, a catalog) installs the SDK for ``nl2sql_sdk.knowledge``, not the
    engine."""
    path = SDK / "knowledge.py"
    allowed = {"pydantic", "nl2sql_sdk"} | set(sys.stdlib_module_names)
    assert path.is_file(), "nl2sql_sdk/knowledge.py holds the glossary's models and KnowledgeSource."
    offenders = [f"{_where(path)}:{lineno} {name}" for lineno, name, _ in imports(path)
                 if name.partition(".")[0] not in allowed]
    assert not offenders, _broke(
        "nl2sql_sdk.knowledge imports only pydantic and the standard library: a knowledge-source "
        "plugin compiles against it without the engine.", offenders)


def test_sdk_discovery_imports_only_pydantic():
    """An adapter author installs the SDK for ``nl2sql_sdk.discovery`` (``DiscoverableAdapter``), not the
    engine."""
    path = SDK / "discovery.py"
    allowed = {"pydantic", "nl2sql_sdk"} | set(sys.stdlib_module_names)
    assert path.is_file(), "nl2sql_sdk/discovery.py holds Found and DiscoverableAdapter."
    offenders = [f"{_where(path)}:{lineno} {name}" for lineno, name, _ in imports(path)
                 if name.partition(".")[0] not in allowed]
    assert not offenders, _broke(
        "nl2sql_sdk.discovery imports only pydantic and the standard library: an adapter "
        "declares what it can be found by without the engine.", offenders)


# --------------------------------------------------------------------------
# 2-4. The adapters are a leaf, and only they touch a database library
# --------------------------------------------------------------------------

# SQLAlchemy is the shared connection and reflection layer every bundled
# adapter is built on; sqlglot is the expression vocabulary the engine hands
# the adapter to render. Both are adapter-layer libraries, not engine ones.
ADAPTER_LIBRARIES = {"nl2sql_sdk", "pydantic", "sqlalchemy", "sqlglot", "nl2sql.adapters"}

# The database libraries only an adapter may import.
DATABASE_LIBRARIES = {"sqlalchemy", "psycopg", "psycopg2", "pymysql", "MySQLdb", "pyodbc", "duckdb",
                      "snowflake", "cx_Oracle", "oracledb", "asyncpg", "aiosqlite"}

# The engine's own in-process compute engine: DuckDB combines sub-query results
# that have already been fetched. It is not a datasource.
DATABASE_LIBRARY_EXCEPTIONS = {"nl2sql/src/nl2sql/aggregation/engines/polars_duckdb.py": {"duckdb"}}


def test_the_adapters_import_only_the_sdk_their_driver_and_the_shared_sql_layer():
    """No adapter may reach back into the engine, or the layering is a circle."""
    offenders = []
    for path in python_files(ADAPTERS):
        for lineno, name, _ in imports(path):
            top = name.partition(".")[0]
            if top in sys.stdlib_module_names or name.startswith("nl2sql.adapters"):
                continue
            if top in DATABASE_LIBRARIES or any(name == lib or name.startswith(lib + ".")
                                                for lib in ADAPTER_LIBRARIES):
                continue
            offenders.append(f"{_where(path)}:{lineno} {name}")
    assert not offenders, _broke(
        "An adapter imports only the SDK, its driver, SQLAlchemy, sqlglot, pydantic and "
        "the standard library. The engine reaches adapters through the "
        "'nl2sql.adapters' entry points, never the other way round.", offenders)


def test_nothing_outside_the_adapters_imports_an_adapter():
    """Adapters are discovered, never named: that is what makes them pluggable."""
    offenders = [
        f"{_where(path)}:{lineno} {name}"
        for path in python_files(*SOURCES)
        if not path.is_relative_to(ADAPTERS)
        for lineno, name, _ in imports(path)
        if name == "nl2sql.adapters" or name.startswith("nl2sql.adapters.")
    ]
    assert not offenders, _broke(
        "Nothing outside nl2sql/adapters/ imports an adapter. Adapters are loaded through "
        "the 'nl2sql.adapters' entry points and used through DatasourceAdapter, so "
        "a datasource the repo has never heard of works the same way the bundled ones do.",
        offenders)


def test_nothing_outside_the_adapters_imports_a_database_library():
    """SQLAlchemy in the pipeline would be a second, unpluggable way to reach a database."""
    offenders = []
    for path in python_files(*SOURCES):
        if path.is_relative_to(ADAPTERS) or path.is_relative_to(SDK_SQLALCHEMY):
            continue
        allowed = DATABASE_LIBRARY_EXCEPTIONS.get(_where(path), set())
        offenders += [f"{_where(path)}:{lineno} {name}"
                      for lineno, name, _ in imports(path)
                      if name.partition(".")[0] in DATABASE_LIBRARIES - allowed]
    assert not offenders, _broke(
        "Only nl2sql/adapters/ (and the SDK's SQLAlchemy base, nl2sql_sdk/sqlalchemy/) "
        "imports SQLAlchemy or a database driver. sqlite3 is not on "
        "this list: it is the standard library behind the engine's own schema and feedback "
        "stores, which are metadata, not a datasource.", offenders)


STORAGE = ENGINE / "storage"

# The vector library and its LangChain wrapper. The local embedder is the one
# exception: its model is the ONNX all-MiniLM-L6-v2 that ships inside chromadb,
# so it borrows chromadb's embedding function, not its index.
INDEX_LIBRARIES = {"chromadb", "langchain_chroma"}
INDEX_LIBRARY_EXCEPTIONS = {"nl2sql/src/nl2sql/embeddings/local.py": {"chromadb"}}


def test_only_storage_imports_chromadb():
    """The engine reaches its index through ``IndexStore``; Chroma is one store among any."""
    offenders = []
    for path in python_files(*SOURCES):
        if path.is_relative_to(STORAGE):
            continue
        allowed = INDEX_LIBRARY_EXCEPTIONS.get(_where(path), set())
        offenders += [f"{_where(path)}:{lineno} {name}"
                      for lineno, name, _ in imports(path)
                      if name.partition(".")[0] in INDEX_LIBRARIES - allowed]
    assert not offenders, _broke(
        "Only nl2sql/storage/ imports chromadb. The engine embeds, ranks and filters through "
        "the IndexStore interface (nl2sql_sdk.stores), so a plugin index store works the same "
        "way as the built-in one.", offenders)


# The SQLite adapter's driver is sqlite3: it reads a datasource, not the
# engine's own state. Nothing else is excepted: an eval suite's expected rows
# come through the datasource's adapter.
def test_only_storage_imports_sqlite3():
    """The engine keeps its state through ``StateStore``; SQLite is one state store among any."""
    offenders = []
    for path in python_files(*SOURCES):
        if path.is_relative_to(STORAGE) or path.is_relative_to(ADAPTERS):
            continue
        offenders += [f"{_where(path)}:{lineno} {name}"
                      for lineno, name, _ in imports(path)
                      if name.partition(".")[0] == "sqlite3"]
    assert not offenders, _broke(
        "Only nl2sql/storage/ imports sqlite3. Snapshots, the plan cache, feedback and the lock "
        "are reached through the StateStore interface (nl2sql_sdk.stores), so a plugin state "
        "store works the same way as the built-in one.", offenders)


# --------------------------------------------------------------------------
# 5-6. Dialect knowledge lives in the adapter
# --------------------------------------------------------------------------

# Where a dialect name or a dialect's SQL would be a boundary break. The CLI is
# not here: it names adapters to install and configure them, which is registry
# knowledge, not SQL. Neither is datasets/, whose literals are file names.
DIALECT_SCAN = ["pipeline", "execution", "indexing", "evaluation", "api", "llm", "aggregation",
                "schema", "services", "datasources", "policies", "tracing", "storage", "runtime.py",
                "public_api.py",
                # The profiler's probe and the cost
                # estimate are adapter methods, so none of these names a dialect either.
                "knowledge", "review", "profiler", "clarify", "explain",
                # The conversation agent's prompt, the chart
                # rules, the dashboard templates and the chat tools name no dialect either; a column's role
                # and a chart's kind come from the plan and the result's types.
                "conversations", "charts", "dashboards", "chat_tools"]

DIALECT_NAMES = re.compile(r"(?i)\b(sqlite|postgres|postgresql|mysql|mssql|tsql|duckdb|snowflake|bigquery)\b")

# Functions one database has and the next spells differently. The engine plans
# with portable operations (DATE_PART, DATE_TRUNC); rendering these is the
# adapter's job, through sqlglot or render_sql().
DIALECT_ONLY_SQL = re.compile(
    r"(?i)\b(STRFTIME|JULIANDAY|GETDATE|SYSDATE|DATEADD|DATEDIFF|DATEPART|DATE_FORMAT|TO_CHAR"
    r"|ILIKE|NVL|IIF|GROUP_CONCAT|STRING_AGG|LISTAGG)\b")

# Two things that carry a database's name without being a datasource: the
# engine's own state store, a SQLite file by default (the built-in ``sqlite``
# store), and the in-process polars/DuckDB compute engine that combines
# sub-query results already fetched through an adapter.
DIALECT_NAME_EXCEPTIONS = {
    "nl2sql/src/nl2sql/storage/sqlite.py",
    "nl2sql/src/nl2sql/aggregation/engines/polars_duckdb.py",
}

# The plan's one function vocabulary: the allow-list the validator enforces, and
# the only place in the engine where a function name may be written down.
# STRFTIME is on it because a SQLite plan may still call it by name; every other
# module -- prompt, generator, validator message -- must say DATE_PART instead.
DIALECT_SQL_EXCEPTIONS = {"nl2sql/src/nl2sql/pipeline/nodes/ast_planner/functions.py"}


def _dialect_scan_files():
    for name in DIALECT_SCAN:
        target = ENGINE / name
        yield from (python_files(target) if target.is_dir() else [target])


def test_no_dialect_name_outside_the_adapters():
    offenders = [
        f"{_where(path)}:{lineno} {match.group(0)!r} in {text[:60]!r}"
        for path in _dialect_scan_files()
        if _where(path) not in DIALECT_NAME_EXCEPTIONS
        for lineno, text in literals(path)
        if (match := DIALECT_NAMES.search(text))
    ]
    assert not offenders, _broke(
        "No engine module names a database dialect. The adapter declares its dialect "
        "through get_dialect(); the engine passes that name to sqlglot and never "
        "branches on it. A branch on the name is a switch that every new adapter has "
        "to be added to.", offenders)


def test_no_dialect_specific_sql_outside_the_adapters():
    offenders = [
        f"{_where(path)}:{lineno} {match.group(0)!r} in {text[:60]!r}"
        for path in _dialect_scan_files()
        if _where(path) not in DIALECT_SQL_EXCEPTIONS
        for lineno, text in literals(path)
        if (match := DIALECT_ONLY_SQL.search(text))
    ]
    assert not offenders, _broke(
        "No engine module writes one database's SQL -- not in a prompt, not in an error "
        "message, not in generated SQL. The plan says what ('the year of this date'); "
        "the adapter says how (STRFTIME on SQLite, EXTRACT on Postgres). SQL that only "
        "one database understands, written in the engine, is wrong for every other.",
        offenders)


# --------------------------------------------------------------------------
# 7. get_dialect() is a name sqlglot knows (moved from
#    tests/adapters/unit/test_adapter_dialect_names.py)
# --------------------------------------------------------------------------

# One per name: an editable install next to a checkout can list a name twice.
ENTRY_POINTS = sorted({ep.name: ep for ep in entry_points(group="nl2sql.adapters")}.values(),
                      key=lambda ep: ep.name)


@pytest.mark.parametrize("entry_point", ENTRY_POINTS, ids=lambda ep: ep.name)
def test_get_dialect_is_a_sqlglot_dialect(entry_point):
    """The generator renders with ``query.sql(dialect=adapter.get_dialect())``.

    Postgres and SQL Server used to return SQLAlchemy's names (``postgresql``,
    ``mssql``), which sqlglot rejects, so no SQL could be generated for either.
    """
    from sqlglot.dialects.dialect import Dialect

    cls = entry_point.load()
    adapter = cls.__new__(cls)  # no connection: the dialect is a constant

    try:
        Dialect.get_or_raise(adapter.get_dialect())
    except Exception as exc:  # noqa: BLE001 -- the message is the point
        pytest.fail(_broke(f"{entry_point.name}: get_dialect() must return a name sqlglot accepts, "
                           f"not SQLAlchemy's. {exc}", [entry_point.value]))


@pytest.mark.parametrize("name, dialect", [
    ("postgres", "postgres"), ("mssql", "tsql"), ("mysql", "mysql"), ("duckdb", "duckdb"), ("sqlite", "sqlite"),
])
def test_bundled_adapter_dialects(name, dialect):
    cls = next(ep for ep in ENTRY_POINTS if ep.name == name).load()

    assert cls.__new__(cls).get_dialect() == dialect


# --------------------------------------------------------------------------
# 8. The CLI is a client, not a library (moved from
#    tests/unit/test_cli_demo_boundaries.py, long since folded in here)
# --------------------------------------------------------------------------

def test_the_engine_has_no_cli_package():
    """The CLI moved out of the engine to ``nl2sql-cli/``; nothing is left behind, and no alias."""
    assert not (ENGINE / "cli").exists(), "nl2sql/cli/ moved to nl2sql-cli/src/nl2sql_cli/"
    assert CLI.is_dir() and (CLI / "main.py").is_file()


def test_the_engine_and_the_api_never_import_nl2sql_cli():
    """The engine is a library first: the CLI, the API and the MCP server are its callers, and it never names them."""
    offenders = [
        f"{_where(path)}:{lineno} {name}"
        for path in python_files(*SOURCES)
        if not path.is_relative_to(CLI)
        for lineno, name, _ in imports(path)
        if name in {"nl2sql_cli", "nl2sql.cli"} or name.startswith(("nl2sql_cli.", "nl2sql.cli."))
    ]
    assert not offenders, _broke(
        "Nothing outside nl2sql-cli/ imports the CLI. Knowledge an SDK or REST caller also "
        "needs -- providers, models, key variables -- belongs in the engine (nl2sql/llm/), "
        "with the CLI reading it from there.", offenders)


def test_nl2sql_cli_imports_only_the_engine():
    """The CLI sits on the engine's facade alone: not the SDK, and not the API, even lazily.

    ``nl2sql demo`` starts the web server as a child process (``python -m nl2sql_api serve``), so the API is an
    extra it finds with ``find_spec``, never an import. Its distribution names the engine and no other ``nl2sql-*``
    package but that extra.
    """
    offenders = [f"{_where(path)}:{lineno} {name}"
                 for path in python_files(CLI) for lineno, name, _ in imports(path)
                 if name.partition(".")[0] in {"nl2sql_sdk", "nl2sql_api"}]
    project = tomllib.loads((REPO / "nl2sql-cli" / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    named = {re.split(r"[\s<>=~!\[;]", d, maxsplit=1)[0] for d in project["dependencies"]}
    assert not offenders, _broke(
        "nl2sql_cli imports only the top-level nl2sql: the SDK is for adapter authors and the API is a child process.",
        offenders)
    assert {n for n in named if n.startswith("nl2sql")} == {"nl2sql-engine"}, named
    assert project["optional-dependencies"]["web"][0].startswith("nl2sql-api~="), project["optional-dependencies"]


def test_only_the_chat_package_imports_textual():
    """The terminal app (``nl2sql chat``) is the one user of ``textual``, and the rest of the CLI loads it lazily.

    ``textual`` is a normal dependency of ``nl2sql-cli``, but every other command starts without paying
    for it: ``commands/chat.py`` imports the app inside its function, never at module scope.
    """
    chat = CLI / "chat"
    offenders = [f"{_where(path)}:{lineno} {name}"
                 for path in python_files(*SOURCES, CLI) if not path.is_relative_to(chat)
                 for lineno, name, module_scope in imports(path)
                 if name.partition(".")[0] == "textual"
                 or (module_scope and name.startswith("nl2sql_cli.chat"))]
    assert not offenders, _broke(
        "Only nl2sql_cli/chat/ imports textual, and nothing outside it imports nl2sql_cli.chat at module scope, so "
        "`import nl2sql_cli` and every other command load no terminal-UI library.", offenders)


MCP_SERVER = ENGINE / "mcp"


def test_the_cli_the_mcp_server_and_the_api_use_only_the_public_api():
    """The CLI, the MCP server and nl2sql-api are clients of the facade, like any SDK caller.

    None of them reaches the runtime behind it (``engine._runtime``, the
    removed ``engine.context``, a namespace's ``_ctx``): what one of them needs
    is a facade method every caller can use.
    """
    hidden = {"context", "_ctx", "_runtime"}
    offenders = []
    for path in python_files(CLI, MCP_SERVER, PACKAGES / "api" / "src" / "nl2sql_api"):
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Attribute) and node.attr in hidden:
                offenders.append(f"{_where(path)}:{node.lineno} .{node.attr}")
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
                  and len(node.args) > 1 and isinstance(node.args[1], ast.Constant)
                  and node.args[1].value in hidden):
                offenders.append(f"{_where(path)}:{node.lineno} getattr(..., {node.args[1].value!r})")
    assert not offenders, _broke(
        "The CLI, the MCP server and nl2sql-api reach the engine only through NL2SQL's public "
        "methods and namespaces, never engine._runtime. Anything they need from the runtime is "
        "a facade method every caller can use.", offenders)


def _engine_imports(path: pathlib.Path):
    """``(lineno, module)`` for every import of an ``nl2sql`` module, at any scope."""
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module]
        else:
            continue
        yield from ((node.lineno, name) for name in names if name == "nl2sql" or name.startswith("nl2sql."))


def _outside_the_cli(path):
    """The ``nl2sql`` modules a file imports, relative imports resolved, other than ``nl2sql`` itself.

    ``imports`` yields ``from nl2sql import X`` as ``nl2sql`` and ``nl2sql.X``; the second is a facade
    export, not a module, so it is skipped when the same line also imported the bare ``nl2sql``.
    """
    found = list(imports(path))
    facade_lines = {lineno for lineno, name, _ in found if name == "nl2sql"}
    return [(lineno, name) for lineno, name, _ in found
            if name.partition(".")[0] == "nl2sql" and name != "nl2sql"
            and not (lineno in facade_lines and name.count(".") == 1)]


def test_the_cli_and_the_api_import_only_the_public_nl2sql():
    """They are clients of the facade: ``from nl2sql import ...``, never the engine's internals, with no exception.

    Feedback, traces, the pipeline's steps, the index's defaults and the
    provider list are facade methods (``engine.feedback``, ``engine.traces``,
    ``engine.about()``, ``engine.index``, ``engine.llm.providers()``), so
    ``nl2sql.feedback``, ``nl2sql.tracing``, ``nl2sql.pipeline``,
    ``nl2sql.indexing`` and ``PROVIDER_PRESETS`` are out of reach. The CLI
    (``nl2sql_cli``, its own distribution) also never names ``nl2sql_sdk``.
    """
    api = PACKAGES / "api" / "src" / "nl2sql_api"
    offenders = [f"{_where(path)}:{lineno} {name}"
                 for path in python_files(api) for lineno, name in _engine_imports(path) if name != "nl2sql"]
    for path in python_files(CLI):
        offenders += [f"{_where(path)}:{lineno} {name}" for lineno, name in _outside_the_cli(path)]
        offenders += [f"{_where(path)}:{lineno} {name}" for lineno, name, _ in imports(path)
                      if name.partition(".")[0] == "nl2sql_sdk"]
    assert not offenders, _broke(
        "The CLI and nl2sql-api import only the top-level nl2sql (the CLI is its own package, nl2sql_cli), never "
        "the engine's internals, and the CLI never nl2sql_sdk. There is no list of exceptions: what a command or a "
        "route needs is a facade method or export every caller can use.", offenders)


def test_mcp_uses_only_the_public_api():
    """The MCP server is a client of the facade, and the only user of ``mcp``.

    ``nl2sql/mcp/`` imports the top-level ``nl2sql`` and nothing else of the
    engine; ``mcp`` is the ``mcp`` extra, imported nowhere else.
    """
    offenders = [f"{_where(path)}:{lineno} {name}"
                 for path in python_files(MCP_SERVER)
                 for lineno, name in _engine_imports(path) if name != "nl2sql"]
    offenders += [f"{_where(path)}:{lineno} {name}"
                  for path in python_files(*SOURCES) if not path.is_relative_to(MCP_SERVER)
                  for lineno, name, _ in imports(path) if name.partition(".")[0] == "mcp"]
    assert not offenders, _broke(
        "nl2sql/mcp/ imports only the top-level nl2sql: what the server needs is a facade method "
        "every caller can use. Nothing outside it imports mcp, the mcp extra.", offenders)


# The apps, and the engine's reads that name an asker. `engine.results.<method>` and
# `engine.traces.get` return a run's rows or trace only to the caller who asked it; a call without
# `user_context=` reads as the trusted operator. An app passes the caller on every call, so the CLI, the one
# operator, says `user_context=None` where it means it.
APPS = (PACKAGES / "api" / "src" / "nl2sql_api", MCP_SERVER, CLI)
RESULT_READS = {"manifest", "page", "csv", "chart"}


def test_apps_always_pass_the_caller():
    offenders = []
    for path in python_files(*APPS):
        for node in ast.walk(_tree(path)):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Attribute)):
                continue
            owner, method = node.func.value.attr, node.func.attr
            if (owner == "results" and method in RESULT_READS) or (owner == "traces" and method == "get"):
                if "user_context" not in {k.arg for k in node.keywords}:
                    offenders.append(f"{_where(path)}:{node.lineno} {owner}.{method}(...) names no user_context")
    assert not offenders, _broke(
        "Every app passes the caller to a read of a run's results or trace: a call without user_context= "
        "is the trusted operator, who sees every run. The CLI says user_context=None where it means that.",
        offenders)


def test_the_rest_api_and_mcp_never_act_as_the_operator():
    """``as_operator`` is the CLI's (``nl2sql feedback correct``): a REST or MCP caller is always a scoped user."""
    offenders = []
    for path in python_files(PACKAGES / "api" / "src" / "nl2sql_api", MCP_SERVER):
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.keyword) and node.arg == "as_operator":
                offenders.append(f"{_where(path)}:{node.value.lineno} as_operator=")
            elif isinstance(node, ast.Name) and node.id == "as_operator":
                offenders.append(f"{_where(path)}:{node.lineno} as_operator")
    assert not offenders, _broke(
        "nl2sql_api and nl2sql/mcp never pass as_operator: it reads any run and may correct it as no one in "
        "particular, which only the CLI (the operator at a terminal) is.", offenders)


CHAT_TOOLS = ENGINE / "chat_tools"

# What `chat_tools/__init__.py`, the interface module, imports besides the top-level nl2sql: the strict model
# base and the conversation shapes a tool sees. `ToolOutput` lives in conversations/models.py because a stored
# step holds one (importing it the other way round would be a cycle).
CHAT_TOOLS_INIT_MAY_IMPORT = {"nl2sql.common.strict", "nl2sql.conversations.models"}


def test_chat_tools_use_only_the_public_api():
    """A chat tool gets the ``NL2SQL`` facade, not the runtime.

    Each tool module imports the top-level ``nl2sql`` and its own interface module (``nl2sql.chat_tools``)
    and nothing else of the engine; the runner that builds tools lives in ``nl2sql/conversations/``.
    """
    offenders = []
    for path in python_files(CHAT_TOOLS):
        allowed = {"nl2sql", "nl2sql.chat_tools"}
        if path.name == "__init__.py":
            allowed |= CHAT_TOOLS_INIT_MAY_IMPORT
        offenders += [f"{_where(path)}:{lineno} {name}" for lineno, name in _engine_imports(path)
                      if name not in allowed]
        offenders += [f"{_where(path)}:{node.lineno} .{node.attr}" for node in ast.walk(_tree(path))
                      if isinstance(node, ast.Attribute) and node.attr in {"_runtime", "_ctx"}]
    assert not offenders, _broke(
        "nl2sql/chat_tools/ imports only the top-level nl2sql and its own interface module (its __init__ may "
        "also import CHAT_TOOLS_INIT_MAY_IMPORT), and never reaches engine._runtime: a tool uses the public "
        "facade, as an SDK caller does.", offenders)


# What a chart is drawn from: the plan's shapes and function lists, nothing that can call a model.
NO_MODEL_PREFIXES = ("nl2sql.llm", "nl2sql.services", "nl2sql.agents", "langchain", "openai", "anthropic")


def test_charts_make_no_model_call():
    """A chart is chosen by rules and its takeaway is a template: the chart code and the
    ``chart`` tool import no LLM client, callback or provider."""
    offenders = []
    for path in [*python_files(ENGINE / "charts"), CHAT_TOOLS / "chart.py"]:
        offenders += [f"{_where(path)}:{lineno} {name}" for lineno, name, _ in imports(path)
                      if name.startswith(NO_MODEL_PREFIXES)]
    assert not offenders, _broke(
        "nl2sql/charts/ and the chart tool make no model call: no import of nl2sql.llm, nl2sql.services or a "
        "provider SDK. The chart is chosen by rules and the takeaway is a template.", offenders)


def test_registry_tools_and_the_report_make_no_model_call():
    """The five built-in chat tools, the runner that calls them and the report transform what a conversation
    already has: none imports an LLM client, callback or provider. Only the agent loop
    in ``conversations/agent.py`` calls a model."""
    conversations = ENGINE / "conversations"
    offenders = []
    for path in [*python_files(CHAT_TOOLS), conversations / "tools.py", conversations / "report.py"]:
        offenders += [f"{_where(path)}:{lineno} {name}" for lineno, name, _ in imports(path)
                      if name.startswith(NO_MODEL_PREFIXES)]
    assert not offenders, _broke(
        "The chat tools, their runner (conversations/tools.py) and the report (conversations/report.py) make "
        "no model call: no import of nl2sql.llm, nl2sql.services or a provider SDK.", offenders)


DASHBOARDS = ENGINE / "dashboards"
# The one shape from the model-side packages a dashboard may import: QuestionUsage, a pydantic model of tokens.
DASHBOARDS_MAY_IMPORT = {"nl2sql.services.callbacks.token_handler"}
# The guided builder is the one dashboards module that asks the model, once, for new question text when the
# caller types what matters; a refresh, an edit and a pin never reach it. It still runs no plan itself: new
# questions go through the conversation's ask step.
DASHBOARDS_MODEL_MODULES = {"builder.py"}


def _run_query_problems(source: str) -> list[str]:
    """What is wrong with each ``run_query`` call in ``source``: it must pass ``plan=`` and ``answer=False``."""
    problems = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run_query":
            keywords = {k.arg: k.value for k in node.keywords}
            if "plan" not in keywords:
                problems.append(f"line {node.lineno}: no plan=")
            answer = keywords.get("answer")
            if not (isinstance(answer, ast.Constant) and answer.value is False):
                problems.append(f"line {node.lineno}: no answer=False")
    return problems


def test_the_run_query_scan_sees_a_call_that_may_replan_or_write_prose():
    assert _run_query_problems("api.run_query(q, user_context=u)") == ["line 1: no plan=", "line 1: no answer=False"]
    assert _run_query_problems("api.run_query(q, plan=p)") == ["line 1: no answer=False"]
    assert _run_query_problems("api.run_query(q, plan=p, answer=False)") == []


def test_dashboards_make_no_model_call():
    """A refresh re-runs stored plans and costs no tokens: ``nl2sql/dashboards/`` imports no LLM
    client, callback or provider, and every ``run_query`` call in it passes ``plan=`` and ``answer=False``, so a
    call cannot replan the question or write prose."""
    offenders, calls = [], 0
    for path in python_files(DASHBOARDS):
        offenders += [f"{_where(path)}:{lineno} {name}" for lineno, name, _ in imports(path)
                      if path.name not in DASHBOARDS_MODEL_MODULES and name.startswith(NO_MODEL_PREFIXES) and not name.startswith(tuple(DASHBOARDS_MAY_IMPORT))]
        source = path.read_text(encoding="utf-8")
        calls += source.count(".run_query(")
        offenders += [f"{_where(path)}: {problem}" for problem in _run_query_problems(source)]
    assert calls, "the scan found no run_query call to hold"
    assert not offenders, _broke(
        "nl2sql/dashboards/ makes no model call: no import of nl2sql.llm, nl2sql.services (but the QuestionUsage "
        "shape), nl2sql.agents or a provider SDK, and every run_query passes plan= and answer=False.", offenders)


# Where an entry point may reach data: run_query, and engine.results for a chart. Not an adapter, a datasource, the
# result store or the executor.
DATA_PATHS = ("nl2sql.adapters", "nl2sql.datasources", "nl2sql.execution", "nl2sql_sdk.sqlalchemy")
DATA_ATTRIBUTES = {"ds_registry", "artifact_store", "get_adapter"}


def test_every_entry_point_reaches_data_through_run_query():
    """One access rule: the conversation loop, the dashboards and the MCP tools read data through the
    facade's methods, so the caller's scope, the hooks and the validator apply to all of them. Nothing in
    ``nl2sql/conversations/``, ``nl2sql/dashboards/`` or ``nl2sql/mcp/`` imports an adapter, a datasource, the executor
    or the result store, or reaches the datasource registry or the artifact store."""
    offenders = []
    for path in python_files(ENGINE / "conversations", DASHBOARDS, ENGINE / "mcp"):
        offenders += [f"{_where(path)}:{lineno} {name}" for lineno, name, _ in imports(path)
                      if name.startswith(DATA_PATHS) or name.partition(".")[0] in DATABASE_LIBRARIES]
        offenders += [f"{_where(path)}:{node.lineno} .{node.attr}" for node in ast.walk(_tree(path))
                      if isinstance(node, ast.Attribute) and node.attr in DATA_ATTRIBUTES]
    assert not offenders, _broke(
        "Nothing in nl2sql/conversations/, nl2sql/dashboards/ or nl2sql/mcp/ reads a database, an adapter or the "
        "result store except through run_query and engine.results: one access rule for every entry point.", offenders)


# Only these serve HTTP, and so only these import a web framework or server.
WEB_SERVER_LIBRARIES = {"starlette", "uvicorn", "fastapi"}
WEB_SERVER_MODULES = ("nl2sql/src/nl2sql/mcp/",)


def test_only_mcp_imports_starlette_or_uvicorn():
    offenders = [f"{_where(path)}:{lineno} {name}"
                 for path in python_files(ENGINE, SDK) if not _where(path).startswith(WEB_SERVER_MODULES)
                 for lineno, name, _ in imports(path) if name.partition(".")[0] in WEB_SERVER_LIBRARIES]
    assert not offenders, _broke(
        "Only nl2sql/mcp/ (MCP over HTTP) imports Starlette, FastAPI or Uvicorn: the engine and the SDK "
        "stay free of a web framework. nl2sql-api is its own package.", offenders)


def test_engine_never_imports_the_api():
    """``nl2sql-api`` depends on the engine; the engine reaches the API only as a child process (``nl2sql demo``)."""
    offenders = [f"{_where(path)}:{lineno} {name}"
                 for path in python_files(ENGINE, SDK)
                 for lineno, name, _ in imports(path) if name.partition(".")[0] == "nl2sql_api"]
    assert not offenders, _broke(
        "Nothing in the engine or the SDK imports nl2sql_api: the dependency runs one way, API to engine. A command "
        "that needs the server starts it as a child process (cli/commands/serve.py).", offenders)


# --------------------------------------------------------------------------
# 9. The runtime does not pay for evals (moved from
#    tests/unit/test_import_hygiene.py)
# --------------------------------------------------------------------------

RUNTIME = ["pipeline", "execution", "indexing", "datasources", "llm", "policies", "aggregation", "schema",
           "services", "runtime.py", "public_api.py"]


def test_the_runtime_never_imports_evaluation_or_feedback_at_module_scope():
    """Answering a question must not load the evals or the feedback store."""
    offenders = []
    for name in RUNTIME:
        target = ENGINE / name
        for path in python_files(target) if target.is_dir() else [target]:
            offenders += [f"{_where(path)}:{lineno} {imported}"
                          for lineno, imported, at_module_scope in imports(path)
                          if at_module_scope and re.match(r"nl2sql\.(evaluation|feedback)\b", imported)]
    assert not offenders, _broke(
        "The runtime never imports nl2sql.evaluation or nl2sql.feedback at module scope. "
        "Both are opt-in tools; importing one costs every SDK user the YAML loaders, the "
        "eval suites and the fake LLM. A deferred import inside a function is fine.",
        offenders)


def _run(code: str) -> str:
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    return out.stdout.strip()


FORBIDDEN_AT_IMPORT = ("chromadb", "onnxruntime", "sqlalchemy", "psycopg2", "psycopg", "pymysql",
                       "pyodbc", "pymssql", "duckdb", "duckdb_engine", "textual", "opentelemetry", "mcp")

IMPORT_BUDGET_US = 500_000


def test_importing_nl2sql_loads_nothing_heavy_and_each_lazy_name_loads_on_demand(tmp_path):
    """One process, in this order: building an engine loads sqlalchemy and chromadb, so it comes last, and the
    evaluation check comes before the name that loads it."""
    code = (
        "import sys, json, pathlib\n"
        f"heavy = set({FORBIDDEN_AT_IMPORT!r})\n"
        "def loaded(): return sorted({m.split('.')[0] for m in sys.modules} & heavy)\n"
        "seen = {}\n"
        "import nl2sql\n"
        "seen['import nl2sql'] = loaded()\n"
        "seen['evaluation after import'] = 'nl2sql.evaluation' in sys.modules\n"
        "from nl2sql import load_config, Registry; Registry.default()\n"
        "seen['from nl2sql import load_config, Registry; Registry.default()'] = loaded()\n"
        "from nl2sql import Config, Datasource, CheckReport, EngineNotReady\n"
        "seen['from nl2sql import Config, Datasource, CheckReport, EngineNotReady'] = loaded()\n"
        "from nl2sql import EvalReport\n"
        "seen['eval name'] = ['nl2sql.evaluation' in sys.modules, EvalReport.__module__]\n"
        "from nl2sql import NL2SQL\n"
        "from nl2sql.testing.config import make_config\n"
        f"engine = NL2SQL(make_config(pathlib.Path({str(tmp_path)!r})))\n"
        "seen['observers'] = [sorted(type(o).__name__ for o in engine._runtime.observers), "
        "'nl2sql.observers.otel' in sys.modules]\n"
        "engine.close()\n"
        "print(json.dumps(seen))")
    seen = json.loads(_run(code))

    assert seen.pop("evaluation after import") is False, \
        f"import nl2sql loaded nl2sql.evaluation. The rule is written down in {RULES}."
    assert seen.pop("eval name") == [True, "nl2sql.evaluation.report"]
    # Not "loads no opentelemetry": chromadb, a core dependency, installs the OpenTelemetry SDK, and langsmith
    # (under langchain) imports it whenever it is installed. What the engine controls is that none of its own
    # code does: the default observers are log and audit, and the otel observer loads only when configured.
    assert seen.pop("observers") == [["AuditObserver", "LogObserver"], False], (
        f"Building an engine without an otel observer loaded nl2sql.observers.otel. The rule is in {RULES}.")
    for statement, loaded in seen.items():
        assert loaded == [], (
            f"{statement} loaded {loaded}. Import heavy libraries where they are used, "
            f"not at module scope on the import path of nl2sql. The rule is in {RULES}.")


OTEL_OBSERVER = ENGINE / "observers" / "otel.py"


def test_only_the_otel_observer_imports_opentelemetry():
    """OpenTelemetry is the ``otel`` extra: one observer among any."""
    offenders = [f"{_where(path)}:{lineno} {name}"
                 for path in python_files(*SOURCES) if path != OTEL_OBSERVER
                 for lineno, name, _ in imports(path)
                 if name.partition(".")[0] == "opentelemetry"]
    assert not offenders, _broke(
        "Only nl2sql/observers/otel.py imports opentelemetry. It is the otel extra, not a "
        "dependency of the engine: metrics and spans come from the event bus through the otel "
        "observer, so an engine without it never loads the library.", offenders)


def test_the_otel_observer_imports_opentelemetry_only_when_it_is_built():
    at_module_scope = [f"{_where(OTEL_OBSERVER)}:{lineno} {name}"
                       for lineno, name, module_scope in imports(OTEL_OBSERVER)
                       if module_scope and name.partition(".")[0] == "opentelemetry"]
    assert not at_module_scope, _broke(
        "nl2sql/observers/otel.py imports opentelemetry inside the observer, not at module scope: "
        "the registry imports the module to check its interface and install hint before the "
        "extra is known to be installed.", at_module_scope)


def _import_us(module: str) -> int:
    """The cumulative microseconds ``python -X importtime`` reports for ``module``."""
    out = subprocess.run([sys.executable, "-X", "importtime", "-c", f"import {module}"],
                         capture_output=True, text=True, check=True)
    for line in out.stderr.splitlines():
        # "import time: <self us> | <cumulative us> | <module>"
        fields = line.split("|")
        if len(fields) == 3 and fields[2].strip() == module:
            return int(fields[1].strip())
    raise AssertionError(f"-X importtime reported no line for {module}:\n{out.stderr[-2000:]}")


def test_import_nl2sql_stays_within_its_time_budget():
    # Imports only, not wall-clock time, and the best of five, so a busy CI
    # runner that slows one run down does not fail the build.
    best = min(_import_us("nl2sql") for _ in range(5))
    assert best < IMPORT_BUDGET_US, (
        f"import nl2sql took {best / 1000:.0f} ms of imports, over the "
        f"{IMPORT_BUDGET_US / 1000:.0f} ms budget. Something on the import path of nl2sql "
        f"pulls in the runtime at module scope. The rule is in {RULES}.")


def test_gold_does_not_import_sqlite3():
    """No evaluation module runs SQL with a driver of its own; regenerate goes through the adapter."""
    offenders = [f"{_where(path)}:{lineno} {name}"
                 for path in python_files(ENGINE / "evaluation")
                 for lineno, name, _ in imports(path) if name.partition(".")[0] == "sqlite3"]
    assert not offenders, _broke(
        "nl2sql.evaluation never imports sqlite3: engine.evals.regenerate runs a suite's SQL "
        "through the datasource's adapter, the same one questions run on.", offenders)


def test_the_plan_cache_imports_without_the_nodes_package_importing_it_back():
    """``plan_cache`` needs ``PlanModel``; ``ast_planner.node`` needs ``PlanCache``.

    While ``nodes/__init__`` and ``nodes/ast_planner/__init__`` re-exported the
    node classes, importing the schemas ran the node first, and the pair was a
    cycle that only stayed hidden because some earlier import happened to load
    them in the lucky order. Importing the cache on its own is the test.
    """
    assert _run("import nl2sql.pipeline.plan_cache; print('ok')") == "ok",         f"nl2sql.pipeline.plan_cache cannot be imported on its own. The rule is written down in {RULES}."


def test_aggregation_never_imports_the_pipeline():
    """The pipeline's aggregator node calls the aggregation service; the reverse was a cycle."""
    offenders = [f"{_where(path)}:{lineno} {name}"
                 for path in python_files(ENGINE / "aggregation")
                 for lineno, name, _ in imports(path)
                 if name.startswith("nl2sql.pipeline")]
    assert not offenders, _broke(
        "nl2sql.aggregation never imports nl2sql.pipeline. The DAG models both need live "
        "in nl2sql.execution.dag.", offenders)


# --------------------------------------------------------------------------
# 9b. Every access decision goes through a Scope
# --------------------------------------------------------------------------

POLICIES = ENGINE / "policies"
# The places that decide table access. Each asks the caller's Scope.
ACCESS_DECISIONS = [
    "pipeline/nodes/datasource_resolver/node.py",
    "pipeline/nodes/curated_matcher/node.py",
    "pipeline/nodes/schema_retriever/node.py",
    "pipeline/nodes/validator/node.py",
    "pipeline/nodes/executor/node.py",
    "api/policy_api.py",
    "api/datasource_api.py",
    "api/indexing_api.py",  # schema drift: a caller sees drift only in tables it may read
    "review/queue.py",  # a proposal is visible only when the caller reaches every table it names
    "feedback/corrections.py",  # a correction's SQL reads only tables the corrector may read
]
# The 0.5 access helpers. A second way to decide is how two nodes come to disagree.
OLD_ACCESS_NAMES = {"table_allowed", "get_allowed_tables", "get_allowed_datasources", "RBAC", "RolePolicy"}


def test_every_access_decision_goes_through_scope():
    engine_files = [p for p in python_files(ENGINE) if POLICIES not in p.parents and ADAPTERS not in p.parents]
    offenders = []
    for path in engine_files:
        for lineno, imported, _ in imports(path):
            # Pattern matching is the policies package's alone; the config only
            # asks it whether a pattern is well formed. Its public functions
            # (``nl2sql.policies.patterns_matching``, which drift's impact asks)
            # are the package's door, not the module.
            in_patterns = imported == "nl2sql.policies.patterns" or imported.startswith("nl2sql.policies.patterns.")
            if imported == "fnmatch" or (in_patterns and _where(path) != "nl2sql/src/nl2sql/config/models.py"):
                offenders.append(f"{_where(path)}:{lineno} imports {imported}")
            if imported.startswith("nl2sql.auth"):
                offenders.append(f"{_where(path)}:{lineno} imports {imported}")
        for node in ast.walk(_tree(path)):
            name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
            if name in OLD_ACCESS_NAMES:
                offenders.append(f"{_where(path)}:{node.lineno} uses {name}")
    for relative in ACCESS_DECISIONS:
        path = ENGINE / relative
        calls = [n for n in ast.walk(_tree(path))
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "scope"]
        if not calls:
            offenders.append(f"{_where(path)} decides access without asking a Scope")
    assert not offenders, _broke(
        "Every place that decides table access asks the caller's Scope "
        "(PolicyEngine.scope), and nothing outside nl2sql/policies/ matches policy patterns. "
        "One decision, made one way, is what keeps the planner, the validator and the "
        "executor from disagreeing about a table.", offenders)


# Methods that show knowledge, proposals or schema, by file and
# class. Each takes the caller as a required keyword: no admin default, as the access rule made
# ``datasources.schema()`` do.
KNOWLEDGE_READ_METHODS = {
    ("api/knowledge_api.py", "KnowledgeAPI"): ("sources", "show", "export", "reload", "profile", "save_choice"),
    ("api/proposals_api.py", "ProposalsAPI"): ("list", "get", "current", "export"),
    ("api/feedback_api.py", "FeedbackAPI"): ("correct",),  # checked as the corrector, so it names one
}


def test_knowledge_read_methods_require_a_caller():
    offenders = []
    for (relative, class_name), methods in KNOWLEDGE_READ_METHODS.items():
        cls = next(n for n in _tree(ENGINE / relative).body if isinstance(n, ast.ClassDef) and n.name == class_name)
        found = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}
        for method in methods:
            node = found.get(method)
            if node is None:
                offenders.append(f"{relative}: {class_name}.{method} is missing")
                continue
            names = [a.arg for a in node.args.kwonlyargs]
            if "user_context" not in names:
                offenders.append(f"{relative}: {class_name}.{method} has no keyword-only user_context")
            elif node.args.kw_defaults[names.index("user_context")] is not None:
                offenders.append(f"{relative}: {class_name}.{method} gives user_context a default")
            else:
                annotation = node.args.kwonlyargs[names.index("user_context")].annotation
                text = ast.unparse(annotation) if annotation is not None else ""
                if "UserContext" not in text or re.search(r"\bOptional\b|\bNone\b|\|", text):
                    offenders.append(f"{relative}: {class_name}.{method} annotates user_context as {text!r}; "
                                     "it is a UserContext, never Optional or None")
    assert not offenders, _broke(
        "Every knowledge, review and profiler method that shows knowledge, proposals or schema takes the caller as a required "
        "keyword: an app that forgot the caller fails rather than seeing everything.", offenders)


# Methods that read or write something owned, scoped or privileged,
# by file and class: the caller is a required keyword-only argument, `user_context` (or `by`, for a writer or a
# manager of keys) with no default, so an app that forgot it fails closed. Every other public method of these
# classes is listed in CONVERSATION_WITHOUT_A_CALLER, so a method added later must say which kind it is.
CONVERSATION_CALLER_METHODS = {
    ("api/conversations_api.py", "ConversationsAPI"): ("user_context", (
        "start", "ask", "stream", "retry", "tool", "ask_only", "report", "get", "list", "delete")),
    ("api/workspaces_api.py", "WorkspacesAPI"): ("user_context", ("create", "rename", "list", "delete")),
    ("api/dashboards_api.py", "DashboardsAPI"): ("user_context", (
        "get", "list", "open", "refresh", "edit", "rename", "rename_tile", "set_tile_chart", "remove_tile",
        "arrange", "set_filters", "set_schedule", "move", "pin", "delete", "generate", "filter_values",
        "suggest_questions", "create_draft", "builder_options", "propose_tiles", "build")),
    ("api/answers_api.py", "AnswersAPI"): ("user_context", ("save", "list", "get", "delete", "run")),
    ("api/api_keys_api.py", "ApiKeysAPI"): ("by", ("create", "list", "revoke")),
    ("api/datasource_api.py", "DatasourcesAPI"): ("user_context", ("diagram",)),
}
# `save` writes a datasource file: `by` must hold an admin role.
CONVERSATION_WRITERS = {("api/datasource_api.py", "DatasourcesAPI"): ("by", ("save",))}
# The few that take no caller, and why: a list of names, the key lookups (they are how a caller is found, and
# `record_denied` only audits a refusal), and the scheduler, which runs each dashboard as its stored owner.
CONVERSATION_WITHOUT_A_CALLER = {
    ("api/chat_tools_api.py", "ChatToolsAPI"): ("list",),
    ("api/api_keys_api.py", "ApiKeysAPI"): ("verify", "check", "record_denied"),
    ("api/dashboards_api.py", "DashboardsAPI"): ("run_scheduled",),
}


def _methods(relative: str, class_name: str) -> dict:
    cls = next(n for n in _tree(ENGINE / relative).body if isinstance(n, ast.ClassDef) and n.name == class_name)
    return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")}


def _caller_problem(node: ast.FunctionDef, parameter: str):
    names = [a.arg for a in node.args.kwonlyargs]
    if parameter not in names:
        return f"has no keyword-only {parameter}"
    if node.args.kw_defaults[names.index(parameter)] is not None:
        return f"gives {parameter} a default"
    annotation = node.args.kwonlyargs[names.index(parameter)].annotation
    text = ast.unparse(annotation) if annotation is not None else ""
    if "UserContext" not in text or re.search(r"\bOptional\b|\bNone\b|\|", text):
        return f"annotates {parameter} as {text!r}; it is a UserContext, never Optional or None"
    return None


def test_owned_and_privileged_methods_require_a_caller():
    offenders = []
    for table in (CONVERSATION_CALLER_METHODS, CONVERSATION_WRITERS):
        for (relative, class_name), (parameter, methods) in table.items():
            found = _methods(relative, class_name)
            for method in methods:
                if method not in found:
                    offenders.append(f"{relative}: {class_name}.{method} is missing")
                elif (problem := _caller_problem(found[method], parameter)):
                    offenders.append(f"{relative}: {class_name}.{method} {problem}")
    for (relative, class_name), methods in CONVERSATION_WITHOUT_A_CALLER.items():
        found = _methods(relative, class_name)
        for method in methods:
            if method not in found:
                offenders.append(f"{relative}: {class_name}.{method} is missing")
            elif {a.arg for a in found[method].args.kwonlyargs} & {"user_context", "by"}:
                offenders.append(f"{relative}: {class_name}.{method} takes a caller, but is listed as having none")
    # Nothing public is unclassified.
    classified = {}
    for table in (CONVERSATION_CALLER_METHODS, CONVERSATION_WRITERS):
        for key, (_, methods) in table.items():
            classified.setdefault(key, set()).update(methods)
    for key, methods in CONVERSATION_WITHOUT_A_CALLER.items():
        classified.setdefault(key, set()).update(methods)
    for (relative, class_name) in {k for k in classified if k[1] != "DatasourcesAPI"}:
        extra = set(_methods(relative, class_name)) - classified[(relative, class_name)]
        offenders += [f"{relative}: {class_name}.{m} is not classified as taking a caller or not" for m in sorted(extra)]
    assert not offenders, _broke(
        "Every conversation, dashboard and key method that reads or writes something owned, scoped or privileged takes the caller as a "
        "required keyword (user_context, or by for a writer), with no default and no Optional: an app "
        "that forgot the caller fails rather than seeing or changing everything. Only run_scheduled, verify, check, record_denied and "
        "chat_tools.list take none.", offenders)


# The writers of a file a person owns, and the only modules that may call each.
# The glossary's is written by the review queue's accept alone; so is the curated section's, except that
# `add_demo` (api/datasource_api.py) writes the demo's verified queries into it, only the entries the file lacks, with the same
# hash check. A new project is
# written once, by `nl2sql init` (`init_project`) and `nl2sql launch` (new files only: `write_project` refuses
# an existing one); the `.env` by `write_project` (for a literal secret, when its caller allows it), by
# `nl2sql launch` and by `datasources.save(env_file=True)`. `datasources.save` is a method name too common to
# scan for: it checks `by` (held by test_owned_and_privileged_methods_require_a_caller) and the hash of the
# file it replaces (held by test_datasources_save.py).
_ACCEPT = "nl2sql/src/nl2sql/review/accept.py"
_PROJECT = "nl2sql/src/nl2sql/config/project.py"
_LAUNCH = "nl2sql-cli/src/nl2sql_cli/commands/launch.py"
PERSONS_FILE_WRITERS = {
    "write_glossary": {_ACCEPT},
    "write_curated": {_ACCEPT, "nl2sql/src/nl2sql/api/datasource_api.py"},
    "write_project": {_PROJECT, _LAUNCH},
    "write_env_values": {_PROJECT, "nl2sql/src/nl2sql/api/datasource_api.py", _LAUNCH},
}


def test_only_accept_writes_a_persons_file():
    offenders = []
    for path in python_files(ENGINE):
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
                if name in PERSONS_FILE_WRITERS and _where(path) not in PERSONS_FILE_WRITERS[name]:
                    offenders.append(f"{_where(path)}:{node.lineno} calls {name}")
    assert not offenders, _broke(
        "Only an accept writes a person's glossary or curated file (write_glossary is called from "
        "nl2sql/review/accept.py alone, write_curated from there and from add_demo, under the hash check). write_project (new files only) and write_env_values are called from init_project, "
        "nl2sql launch and datasources.save, alone.", offenders)


def test_the_writers_of_a_persons_file_are_still_called_where_the_list_says():
    """A writer the list names but nobody calls is a stale entry; one called nowhere has lost its caller."""
    called = {name: set() for name in PERSONS_FILE_WRITERS}
    for path in python_files(ENGINE):
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
                if name in called:
                    called[name].add(_where(path))
    # nl2sql launch is not built yet: its callers are allowed but need not exist.
    missing = [f"{name} has no caller in {sorted(PERSONS_FILE_WRITERS[name] - {_LAUNCH})}"
               for name in PERSONS_FILE_WRITERS if not called[name] & (PERSONS_FILE_WRITERS[name] - {_LAUNCH})]
    assert not missing, _broke("PERSONS_FILE_WRITERS lists a writer none of its callers calls.", missing)


# --------------------------------------------------------------------------
# 10. Provider knowledge has one home
# --------------------------------------------------------------------------

PROVIDER_KEY_VARIABLE = re.compile(r"^[A-Z0-9]+_API_KEY$")

def _environment_reads(path: pathlib.Path):
    """Yield ``(lineno, name)`` for every read of ``os.environ``/``os.getenv``."""
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) \
                and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str) \
                and ast.unparse(node.value).endswith("environ"):
            yield node.lineno, node.slice.value
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str) \
                and ast.unparse(node.func).endswith(("os.getenv", "environ.get")):
            yield node.lineno, node.args[0].value


def test_every_provider_key_variable_is_read_through_the_llm_presets():
    """One table maps a provider to its key variable: PROVIDER_PRESETS in llm/registry.py.

    Everything that needs a key -- the embeddings providers, the demo, the
    settings panel -- asks ``nl2sql.llm.providers`` for it.
    """
    offenders = [
        f"{_where(path)}:{lineno} {name}"
        for path in python_files(*SOURCES)
        if not path.is_relative_to(ENGINE / "llm")
        for lineno, name in _environment_reads(path)
        if PROVIDER_KEY_VARIABLE.match(name)
    ]
    assert not offenders, _broke(
        "A provider's API-key environment variable is read in nl2sql/llm/ only. The name "
        "lives in PROVIDER_PRESETS (llm/registry.py) and everything the CLI, the "
        "playground, evaluation and the REST API know about providers derives from it "
        "through llm/providers.py.", offenders)


# --------------------------------------------------------------------------
# 12. No process globals: the environment is read from an allow-list and
#     never written
# --------------------------------------------------------------------------

# Where ``os.environ``/``os.getenv`` may be read, and why. A folder entry ends
# in "/". Anything else is configuration, and is written in nl2sql.yaml, as
# ``${env:VAR}`` where it should come from the environment.
READS_THE_ENVIRONMENT = {
    "nl2sql/src/nl2sql/config/": "NL2SQL_CONFIG, and ${env:...} references",
    "nl2sql/src/nl2sql/llm/": "the provider key variables, through PROVIDER_PRESETS",
    "nl2sql/src/nl2sql/secrets/providers/env.py": "the env secret provider: ${env:...}",
    "nl2sql/src/nl2sql/common/logger.py": "NL2SQL_LOG_LEVEL and NL2SQL_LOG_FORMAT",
    "nl2sql/src/nl2sql/tracing/trace.py": "the redactor masks every value the environment holds",
    "nl2sql-cli/src/nl2sql_cli/commands/eval.py": "CI detection, not configuration: mode full never runs in CI",
    "nl2sql-cli/src/nl2sql_cli/commands/launch.py": "DATABASE_URL, the one URL nl2sql launch offers as a candidate",
    "api/src/nl2sql_api/serve.py": "NL2SQL_MODE, the mode of this process",
}

# The one function that loads a .env file, and the entry points that call it.
LOADS_DOTENV = "nl2sql/src/nl2sql/config/loader.py"
ENTRY_POINTS_LOADING_DOTENV = {
    "nl2sql-cli/src/nl2sql_cli/main.py",
    "nl2sql-cli/src/nl2sql_cli/commands/launch.py",  # reloads the .env it has just written
    "nl2sql-cli/src/nl2sql_cli/commands/chat.py",  # --demo: the demo folder's own .env, read before the engine is built
    "api/src/nl2sql_api/serve.py",  # the demo's own .env, read before it picks the demo's model
}

_ENVIRON_WRITERS = {"pop", "popitem", "setdefault", "update", "clear", "__setitem__", "__delitem__"}


def _is_environ(node: ast.AST) -> bool:
    return ast.unparse(node) in {"os.environ", "environ"}


def _environment_writes(path: pathlib.Path):
    """Yield ``(lineno, what)`` for every write to the process environment."""
    for node in ast.walk(_tree(path)):
        targets = []
        if isinstance(node, (ast.Assign, ast.Delete)):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        for target in targets:
            if isinstance(target, ast.Subscript) and _is_environ(target.value):
                yield node.lineno, ast.unparse(target)
            elif _is_environ(target):
                yield node.lineno, "os.environ = ..."
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in _ENVIRON_WRITERS and _is_environ(func.value):
                yield node.lineno, ast.unparse(func)
            elif ast.unparse(func) in {"os.putenv", "os.unsetenv", "putenv", "unsetenv"}:
                yield node.lineno, ast.unparse(func)
            elif ast.unparse(func).endswith("load_dotenv") and _where(path) != LOADS_DOTENV:
                yield node.lineno, ast.unparse(func)


def _environment_access(path: pathlib.Path):
    """Yield ``(lineno, what)`` for every use of ``os.environ`` or ``os.getenv``."""
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.Attribute) and ast.unparse(node) in {"os.environ", "os.getenv", "os.environb",
                                                                       "os.getenvb"}:
            yield node.lineno, ast.unparse(node)
        elif isinstance(node, ast.ImportFrom) and node.module == "os":
            for alias in node.names:
                if alias.name in {"environ", "getenv", "environb", "getenvb", "putenv", "unsetenv"}:
                    yield node.lineno, f"from os import {alias.name}"


def _may_read_the_environment(path: pathlib.Path) -> bool:
    where = _where(path)
    return any(where.startswith(allowed) if allowed.endswith("/") else where == allowed
               for allowed in READS_THE_ENVIRONMENT)


def test_no_module_writes_the_environment():
    offenders = [f"{_where(path)}:{lineno} {what}"
                 for path in python_files(*SOURCES, SCRIPTS)
                 for lineno, what in _environment_writes(path)]
    assert not offenders, _broke(
        "No module, and no script under scripts/, writes the process environment: no os.environ "
        "assignment, pop or update, no os.putenv, no load_dotenv outside "
        "nl2sql.config.load_env_file. Keys and options travel in the engine's Config (a script "
        "passes them as arguments), so two engines in one process share nothing.", offenders)


def test_environment_reads_only_from_the_allow_list():
    offenders = [f"{_where(path)}:{lineno} {what}"
                 for path in python_files(*SOURCES) if not _may_read_the_environment(path)
                 for lineno, what in _environment_access(path)]
    assert not offenders, _broke(
        "The environment is read only for NL2SQL_CONFIG (nl2sql/config/), NL2SQL_LOG_LEVEL and NL2SQL_LOG_FORMAT "
        "(configure_logging), the provider key variables (nl2sql/llm/), ${env:...} references, "
        "the trace redactor and CI detection. Anything else is configuration: put it in "
        "nl2sql.yaml, as ${env:VAR} if it should come from the environment.", offenders)


def test_database_url_is_read_only_by_launch():
    """``DATABASE_URL`` is the one environment variable an entry point offers as a candidate; nothing else names it."""
    launch = "nl2sql-cli/src/nl2sql_cli/commands/launch.py"
    readers = {_where(path) for path in python_files(*SOURCES)
               for node in ast.walk(_tree(path))
               if isinstance(node, ast.Constant) and node.value == "DATABASE_URL"}
    assert readers == {launch}, _broke(
        "DATABASE_URL is read by nl2sql launch only: it is offered as a candidate "
        "to scan(url=...). A library or another command that wants a connection URL takes it as a "
        "parameter or reads ${env:VAR} from nl2sql.yaml.", sorted(readers ^ {launch}))


def test_the_environment_variable_is_read_only_at_the_entry_point():
    """``NL2SQL_MODE`` is named in ``nl2sql_api/serve.py`` and nowhere else: the mode travels in ``Config``."""
    entry = "api/src/nl2sql_api/serve.py"
    readers = {_where(path) for path in python_files(*SOURCES)
               for node in ast.walk(_tree(path))
               if isinstance(node, ast.Constant) and node.value == "NL2SQL_MODE"}
    assert readers == {entry}, _broke(
        "NL2SQL_MODE is read by `nl2sql-api serve` only. It decides the mode once, with "
        "nl2sql.resolve_mode, and the result travels in Config.mode: the engine and the page read no environment.",
        sorted(readers ^ {entry}))


def test_only_entry_points_load_dotenv():
    loaders, callers = [], []
    for path in python_files(*SOURCES):
        for node in ast.walk(_tree(path)):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func).rpartition(".")[2]
            if name == "load_dotenv" and _where(path) != LOADS_DOTENV:
                loaders.append(f"{_where(path)}:{node.lineno} load_dotenv")
            elif name == "load_env_file" and _where(path) not in ENTRY_POINTS_LOADING_DOTENV:
                callers.append(f"{_where(path)}:{node.lineno} load_env_file")
    assert not loaders + callers, _broke(
        "Only the entry points -- the CLI, nl2sql demo and nl2sql-api -- load a .env file, through "
        "nl2sql.config.load_env_file, the one place that calls load_dotenv. The library never "
        "reads a .env file; a Python caller who wants one loads it before NL2SQL.from_config().",
        loaders + callers)


def test_no_tracked_file_holds_a_merge_conflict_marker():
    """A conflict left in a rebase must fail CI, not render on the docs site."""
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.split()
    marker = re.compile(r"^(<{7}|>{7})( |$)", re.MULTILINE)
    found = []
    for name in tracked:
        path = REPO / name
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if marker.search(text):
            found.append(name)
    assert not found, f"Merge conflict markers in: {found}"


# The plan lives outside the repo (CLAUDE.md, "How to change things"): code, tests and docs describe what is, in the
# present tense, and cite neither the design documents nor the plan's row and decision ids.
_DESIGN_DOC = re.compile(r"\b(?:wave_[a-d]|phase2|configuration_v2)(?:\.md)?\b")
_PLAN_ID = re.compile(
    r"(?<![\w.])\((?:[A-D]-[A-Z]+\d+[a-z]?|DB\d[a-e]?|CL\d[ab]?|X1[ab]|[A-Z]{1,2}\d{1,2}[a-z]?|D\d{1,3}[a-z]?)"
    r"(?:,\s*[A-Z]{0,2}\d+[a-z]?)*\)")
_PLAN_ID_OK = {"(S3)"}  # S3 is the storage service, not a row
# An id inside a sentence in parentheses, such as "(read from K1 and K2)" or "(boundary audit F12)". Only a group that
# starts with a lowercase word counts, so a call such as f(Q1, tables) or a tuple such as (T0, T1) is left alone.
_PLAN_ID_TOKEN = r"(?:[A-D]-[A-Z]+\d+[a-z]?|DB\d[a-e]?|CL\d[ab]?|X1[ab]|[A-Z]{1,2}\d{1,3}[a-z]?|D\d{1,3}[a-z]?)"
_PLAN_ID_PROSE = re.compile(r"\((?=[a-z])[^()]*?(?<=[\s(])(" + _PLAN_ID_TOKEN + r")(?=[\s,;:.)])[^()]*\)")
_PLAN_ID_PROSE_OK = {"S3", "L1", "L2"}  # the storage service and the vector norms
_PLAN_ID_SCANNED = (".py", ".md", ".js", ".jsx")
# The shipped eval suites are yaml with long comments, so they are scanned too; other yaml is not.
_PLAN_ID_SUITES = "packages/nl2sql/src/nl2sql/evaluation/suites/"
# docs/benchmarks.md mirrors recorded runs; CLAUDE.md states the rule with examples.
_PLAN_ID_SKIPPED = (
    "docs/releases/", "benchmarks/", "docs/benchmarks.md", "CLAUDE.md", ".claude/",
    "packages/nl2sql/tests/architecture/test_boundaries.py",
)


def test_no_tracked_file_cites_a_design_doc_or_a_plan_id():
    """A design document or a plan row is not in the repo, so a citation of one points at nothing."""
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    offenders = []
    for name in tracked:
        is_suite = name.startswith(_PLAN_ID_SUITES) and name.endswith(".yaml")
        if (not (name.endswith(_PLAN_ID_SCANNED) or is_suite) or name.startswith(_PLAN_ID_SKIPPED)
                or "CHANGELOG" in name or "node_modules" in name):
            continue
        try:
            lines = (REPO / name).read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(lines, 1):
            found = [m.group(0) for m in _PLAN_ID.finditer(line) if m.group(0) not in _PLAN_ID_OK]
            found += [m.group(0) for m in _PLAN_ID_PROSE.finditer(line) if m.group(1) not in _PLAN_ID_PROSE_OK]
            found += [m.group(0) for m in _DESIGN_DOC.finditer(line)]
            if found:
                offenders.append(f"{name}:{number} {', '.join(found)}")
    assert not offenders, _broke(
        "Code, tests and docs cite no design document (wave_*.md, phase2.md, configuration_v2.md) and no plan "
        "row or decision id such as (D15), (K1) or (C-W4): the plan is not in the repo. Say what the code does "
        "instead.", offenders)


def test_the_prose_plan_id_pattern_flags_sentences_and_spares_code():
    flagged = ["# (read from K1 and K2)", "(boundary audit F12)", "x  # (see D15, and C-W4)", "(kept, B106)"]
    spared = [
        "f(Q1)", "render(Q1, tables)", "(Q1, Q2)", "(T0, T1)", "(squared L2)", "(stored in S3)", "(UTF8)",
        "(HTTP 429)", "(sha256 of the file)", "(see ISO 8601)", "(const hash of ['#/chat/%E0%A4%A'])",
        "(the number of columns)",
    ]
    for text in flagged:
        match = _PLAN_ID_PROSE.search(text)
        assert match and match.group(1) not in _PLAN_ID_PROSE_OK, text
    for text in spared:
        match = _PLAN_ID_PROSE.search(text)
        assert not match or match.group(1) in _PLAN_ID_PROSE_OK, text


# --------------------------------------------------------------------------
# Architecture: feature packages, layering and shared code
# --------------------------------------------------------------------------
# Each allow-list holds the places that break a rule today. An entry leaves when the code is fixed; none is added.

# ``api`` is not a feature: it holds the facades that have not moved into theirs, and is checked the same way.
FEATURE_PACKAGES = (
    "conversations", "chat_tools", "clarify", "approvals", "dashboards", "answers", "charts", "datasources",
    "datasets", "indexing", "schema", "knowledge", "review", "profiler", "tracing", "evaluation", "policies",
    "feedback", "explain", "api",
)
NON_FEATURE_PACKAGES = (
    "adapters", "aggregation", "common", "config", "embeddings", "events", "execution", "hooks", "llm", "mcp",
    "observers", "pipeline", "secrets", "services", "storage", "testing",
)

FACADES_OUTSIDE_THEIR_FEATURE = {
    "api/answers_api.py", "api/api_keys_api.py", "api/chat_tools_api.py", "api/conversations_api.py",
    "api/curated_api.py", "api/dashboards_api.py", "api/datasource_api.py", "api/evals_api.py", "api/events_api.py",
    "api/feedback_api.py", "api/indexing_api.py", "api/knowledge_api.py", "api/llm_api.py", "api/policy_api.py",
    "api/proposals_api.py", "api/query_api.py", "api/results_api.py", "api/storage_api.py", "api/traces_api.py",
    "api/types.py", "api/workspaces_api.py",
}

STATE_CALLS_OUTSIDE_STORES = {
    "answers/service.py", "api/api_keys_api.py", "api/feedback_api.py", "api/proposals_api.py", "api/storage_api.py",
    "approvals/api.py", "conversations/api.py", "dashboards/api.py", "dashboards/run.py", "feedback/corrections.py",
    "indexing/health.py", "indexing/orchestrator.py", "indexing/rebuild.py", "indexing/retrieval.py",
    "pipeline/nodes/schema_retriever/node.py", "profiler/run.py", "public_api.py", "review/accept.py",
    "review/queue.py", "runtime.py", "schema/drift.py",
}

DEEP_FEATURE_IMPORTS: dict[str, tuple[str, ...]] = {
    "answers.models": ("dashboards.models",),
    "answers.service": (
        "api.feedback_api", "api.query_api", "conversations.store", "dashboards.edits", "dashboards.filters",
        "dashboards.models", "dashboards.run",
    ),
    "answers.store": ("conversations.store",),
    "api.answers_api": ("answers.models", "answers.service", "dashboards.models"),
    "api.api_keys_api": ("policies.keys",),
    "api.chat_tools_api": ("conversations.tools",),
    "api.conversations_api": ("conversations.api", "conversations.models"),
    "api.dashboards_api": (
        "approvals.api", "conversations.api", "conversations.models", "dashboards.api", "dashboards.builder",
        "dashboards.models", "dashboards.roles",
    ),
    "api.datasource_api": (
        "charts.diagram", "datasets.demo", "datasources.discovery", "datasources.registry", "knowledge.scope",
        "review.curated_file", "review.models", "schema.view", "tracing.trace",
    ),
    "api.evals_api": (
        "evaluation.gate", "evaluation.records", "evaluation.regenerate", "evaluation.report", "evaluation.run",
        "evaluation.seed", "evaluation.suite",
    ),
    "api.feedback_api": (
        "evaluation.suite", "feedback.corrections", "review.queue", "tracing.document", "tracing.trace",
    ),
    "api.indexing_api": (
        "indexing.curated", "indexing.health", "indexing.rebuild", "indexing.retrieval", "knowledge.merge",
        "knowledge.scope", "schema.drift",
    ),
    "api.knowledge_api": (
        "clarify.choice", "clarify.models", "knowledge.merge", "knowledge.models", "knowledge.resolve",
        "knowledge.scope", "knowledge.yaml_source", "profiler.models", "profiler.run", "review.models",
        "review.queue",
    ),
    "api.proposals_api": ("review.accept", "review.models", "review.queue", "review.review_file"),
    "api.query_api": (
        "approvals.api", "clarify.choice", "clarify.models", "explain.models", "explain.render", "knowledge.models",
        "knowledge.scope", "policies.scope",
    ),
    "api.results_api": ("charts.choose", "charts.spec"),
    "api.traces_api": ("tracing.document", "tracing.replay"),
    "api.workspaces_api": ("dashboards.models", "dashboards.store", "dashboards.workspaces"),
    "charts.diagram": ("api.query_api",),
    "chat_tools": ("conversations.models",),
    "clarify.choice": ("review.queue",),
    "clarify.models": ("explain.models",),
    "conversations.agent": ("api.query_api", "clarify.models", "dashboards.models"),
    "conversations.api": ("api.query_api", "api.results_api", "clarify.models", "dashboards.store"),
    "conversations.models": ("api.query_api", "clarify.models"),
    "conversations.store": ("api.query_api",),
    "dashboards.api": (
        "answers.service", "api.curated_api", "api.types", "conversations.models", "conversations.store",
    ),
    "dashboards.builder": ("answers.service", "api.curated_api", "api.types", "knowledge.resolve"),
    "dashboards.edits": ("charts.choose", "charts.spec", "conversations.models"),
    "dashboards.models": ("charts.spec",),
    "dashboards.roles": ("knowledge.resolve", "profiler.roles"),
    "dashboards.run": ("api.query_api", "api.results_api", "charts.spec"),
    "dashboards.store": ("conversations.store",),
    "dashboards.workspaces": ("conversations.store",),
    "datasources.discovery": ("api.types",),
    "evaluation.records": ("schema.fingerprint",),
    "evaluation.run": ("api.query_api", "knowledge.scope"),
    "evaluation.scorers": ("api.query_api",),
    "evaluation.seed": ("api.query_api", "policies.scope"),
    "explain.render": ("knowledge.models",),
    "feedback.corrections": ("api.query_api", "api.traces_api", "review.queue", "tracing.document"),
    "feedback.drafts": ("evaluation.suite",),
    "feedback.stats": ("tracing.document",),
    "indexing.chunk_builder": ("knowledge.resolve",),
    "indexing.health": ("datasources.models", "knowledge.merge"),
    "indexing.orchestrator": (
        "datasources.protocols", "knowledge.merge", "schema.diff", "schema.drift", "tracing.trace",
    ),
    "indexing.rebuild": ("api.types", "tracing.trace"),
    "knowledge.yaml_source": ("review.models",),
    "profiler.run": ("evaluation.run", "knowledge.resolve", "review.queue"),
    "review.accept": ("indexing.rebuild", "knowledge.apply", "knowledge.yaml_source"),
    "review.queue": ("api.knowledge_api", "dashboards.templates", "policies.scope"),
    "schema.drift": ("tracing.trace",),
    "schema.impact": ("datasources.models", "knowledge.scope"),
    "tracing.replay": ("api.query_api", "knowledge.scope"),
    "tracing.trace": ("api.query_api", "knowledge.scope"),
}

COMMON_AND_SERVICES_FILES = {
    "common/__init__.py", "common/cancellation.py", "common/context.py", "common/dates.py", "common/errors.py",
    "common/exceptions.py", "common/logger.py", "common/resilience.py", "common/strict.py", "services/__init__.py",
    "services/callbacks/__init__.py", "services/callbacks/node_context.py", "services/callbacks/node_metrics.py",
    "services/callbacks/token_handler.py",
}

TESTING_IMPORTS_IN_PRODUCTION = {
    "evaluation/gold_llm.py", "llm/replay.py", "tracing/replay.py",
}


def _only_shrinks(rule: str, found: set[str], allowed: set[str]) -> None:
    broke, fixed = sorted(found - allowed), sorted(allowed - found)
    assert not broke, _broke(rule, broke)
    assert not fixed, f"{rule}\nNo longer broken, so remove from the allow-list:\n  " + "\n  ".join(fixed)


def _in_engine(path: pathlib.Path) -> str:
    return path.relative_to(ENGINE).as_posix()


def test_a_facade_lives_in_its_feature_package():
    found = {_in_engine(path) for path in python_files(ENGINE / "api")
             if any(isinstance(node, ast.ClassDef) for node in ast.walk(_tree(path)))}
    _only_shrinks(
        "One package per feature: nl2sql/<feature>/ owns its facade class; none is added to nl2sql/api/.",
        found, FACADES_OUTSIDE_THEIR_FEATURE)


def test_only_a_store_calls_the_state_layer():
    methods = {
        method.name
        for node in ast.walk(_tree(SDK / "stores.py")) if isinstance(node, ast.ClassDef) and node.name == "StateStore"
        for method in node.body if isinstance(method, ast.FunctionDef)
    }
    # shortcut: a state store held under another name is not seen (pipeline/plan_cache.py, the pipeline's
    # store, holds it as _store), match on its type when a module that is no store does the same.
    found = {
        _in_engine(path)
        for path in python_files(ENGINE) if path.name != "store.py" and not path.is_relative_to(STORAGE)
        for node in ast.walk(_tree(path))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in methods
        and getattr(node.func.value, "attr", getattr(node.func.value, "id", None)) in ("state", "_state")
    }
    _only_shrinks(
        "Only a feature's store.py calls the state layer (.state.<method>); calls run facade, service, store.",
        found, STATE_CALLS_OUTSIDE_STORES)


def test_a_feature_imports_another_only_through_its_surface():
    modules = {_module_name(path, ENGINE) for path in python_files(ENGINE)}
    packages = {path.relative_to(ENGINE).parts[0] for path in python_files(ENGINE) if path.parent != ENGINE}
    named = {*FEATURE_PACKAGES, *NON_FEATURE_PACKAGES}
    assert packages == named, (
        "Every engine package is in FEATURE_PACKAGES or NON_FEATURE_PACKAGES, so no feature goes unchecked.\n"
        f"In neither: {sorted(packages - named)}. Named but gone: {sorted(named - packages)}.")
    found = set()
    for path in python_files(*(ENGINE / name for name in FEATURE_PACKAGES)):
        importer = _module_name(path, ENGINE).removeprefix("nl2sql.")
        for _, name, _ in imports(path):
            while name not in modules and "." in name:
                name = name.rpartition(".")[0]
            parts = name.split(".")
            if (len(parts) > 2 and parts[0] == "nl2sql" and parts[1] in FEATURE_PACKAGES
                    and parts[1] != importer.partition(".")[0]):
                found.add(f"{importer} -> {name.removeprefix('nl2sql.')}")
    _only_shrinks(
        "A feature imports another feature only through that feature's __init__.",
        found, {f"{importer} -> {name}" for importer, names in DEEP_FEATURE_IMPORTS.items() for name in names})


def test_shared_code_is_named_for_what_it_is():
    rule = ("Shared code lives in a module named for what it is, never util, utils, helper, helpers or misc; "
            "no new files in common/ or services/.")
    vague = [_where(path) for root in SOURCES for path in root.rglob("*")
             if path.stem in ("util", "utils", "helper", "helpers", "misc") and (path.suffix == ".py" or path.is_dir())]
    assert not vague, _broke(rule, vague)
    _only_shrinks(rule, {_in_engine(path) for path in python_files(ENGINE / "common", ENGINE / "services")},
                  COMMON_AND_SERVICES_FILES)


def test_production_code_does_not_import_the_test_doubles():
    found = {
        _where(path).removeprefix("nl2sql/src/nl2sql/")
        for path in python_files(*SOURCES) if not path.is_relative_to(ENGINE / "testing")
        for _, name, _ in imports(path) if name == "nl2sql.testing" or name.startswith("nl2sql.testing.")
    }
    _only_shrinks("Production code never imports nl2sql.testing.", found, TESTING_IMPORTS_IN_PRODUCTION)
