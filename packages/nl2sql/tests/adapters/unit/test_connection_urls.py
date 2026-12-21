"""Credentials with URL-reserved characters survive URL construction.

A password such as ``p@ss:w/rd#%`` written raw into ``user:pass@host`` moves
the host boundary (``@``), the port boundary (``:``), the path (``/``) and the
fragment (``#``), so the driver dials the wrong host or rejects the URL. Each
adapter must escape them; parsing the URL back gives the original values.
"""

import sys
import types

import pytest
from sqlalchemy.engine import make_url

from nl2sql.adapters.mssql.adapter import MssqlAdapter, MssqlConnection
from nl2sql.adapters.mysql.adapter import MysqlAdapter
from nl2sql.adapters.postgres.adapter import PostgresAdapter, PostgresConnection

PASSWORD = "p@ss:w/rd#%?&="
USER = "an@lyst:1/x"


@pytest.fixture(autouse=True)
def odbc_driver_18(monkeypatch):
    """pyodbc as a machine with ODBC Driver 18 sees it: the SQL Server URL names the driver it picks."""
    fake = types.SimpleNamespace(drivers=lambda: ["SQL Server", "ODBC Driver 18 for SQL Server"])
    monkeypatch.setitem(sys.modules, "pyodbc", fake)


@pytest.mark.parametrize(
    "adapter_cls, port",
    [(PostgresAdapter, 5432), (MysqlAdapter, 3306), (MssqlAdapter, 1433)],
    ids=["postgres", "mysql", "mssql"],
)
def test_reserved_characters_in_credentials_round_trip(adapter_cls, port):
    # Arrange
    adapter = adapter_cls.__new__(adapter_cls)
    connection = adapter_cls.connection_model(host="db.internal", user=USER, password=PASSWORD, database="sales")

    # Act
    url = make_url(adapter.url(connection).render_as_string(hide_password=False))

    # Assert
    assert url.username == USER
    assert url.password == PASSWORD
    assert url.host == "db.internal"
    assert url.port == port
    assert url.database == "sales"


def test_sslmode_survives_alongside_escaped_credentials():
    # Arrange
    adapter = PostgresAdapter.__new__(PostgresAdapter)
    connection = PostgresConnection(host="h", user="u", password=PASSWORD, database="d", sslmode="require")

    # Act
    url = make_url(adapter.url(connection).render_as_string(hide_password=False))

    # Assert
    assert url.password == PASSWORD
    assert url.query == {"sslmode": "require"}


def test_mssql_keeps_driver_and_trusted_connection_without_credentials():
    # Arrange
    adapter = MssqlAdapter.__new__(MssqlAdapter)

    # Act
    url = adapter.url(MssqlConnection(host="h", database="d", trusted_connection=True))

    # Assert
    assert url.username is None and url.password is None
    assert url.query["driver"] == "ODBC Driver 18 for SQL Server"
    assert url.query["Trusted_Connection"] == "yes"


def test_uri_names_the_driver_the_postgres_extra_installs():
    # A bare `postgresql://` leaves the driver to SQLAlchemy's default, which
    # changed from psycopg2 to psycopg (v3) in SQLAlchemy 2.1. The `postgres`
    # extra installs psycopg2-binary, so the URI must name psycopg2.
    # Arrange
    adapter = PostgresAdapter.__new__(PostgresAdapter)

    # Act
    url = adapter.url(PostgresConnection(host="db.internal", user="analyst", password="pw", database="sales"))

    # Assert
    assert url.render_as_string(hide_password=False) == (
        "postgresql+psycopg2://analyst:pw@db.internal:5432/sales?sslmode=prefer")
