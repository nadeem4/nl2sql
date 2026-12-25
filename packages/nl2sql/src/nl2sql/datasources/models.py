"""The datasource's config models, and the values ``engine.datasources`` returns.

They import nothing heavy, so ``from nl2sql import DatasourceInfo`` costs
nothing at import (docs/how-it-works/invariants.md, the import rule).
``Candidate`` is a pydantic model: it is also JSON on the wire.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator, model_validator

from nl2sql.strict import StrictModel
from nl2sql_sdk.discovery import Found
from nl2sql_sdk.schema import TableRef

# Limits a datasource may set beside ``connection`` or under ``options``.
LIMIT_KEYS = ("row_limit", "statement_timeout_ms", "max_bytes")


class ConnectionConfig(BaseModel):
    """Database connection details.

    Once resolved, extras such as ``password`` hold plaintext, which the
    registry passes to the adapter via ``model_dump()``. ``repr``/``str`` mask
    them so a log line or traceback holding the config never shows them.
    """
    type: str

    model_config = {"extra": "allow"}

    def __repr_args__(self):
        # Connection args are free-form extras, so secrets are recognised by name,
        # by the same rule the config masks them with.
        from nl2sql.config.models import is_secret_key as _is_secret_arg

        for key, value in super().__repr_args__():
            if key and _is_secret_arg(key) and value:
                value = "**********"
            yield key, value

class DatasourceConfig(BaseModel):
    """Configuration for a single datasource."""
    id: str
    description: Optional[str] = None
    connection: ConnectionConfig
    options: Dict[str, Any] = Field(default_factory=dict)
    # Tables (usually views the data team built) the planner should reach for
    # first. The schema retriever ranks them first and marks them preferred.
    preferred_tables: List[str] = Field(default_factory=list)

    @field_validator("preferred_tables")
    @classmethod
    def _no_blank_preferred_tables(cls, value: List[str]) -> List[str]:
        names = [name.strip() for name in value]
        if any(not name for name in names):
            raise ValueError("preferred_tables holds a blank name")
        return names

    @model_validator(mode="before")
    @classmethod
    def _fold_top_level_limits(cls, data: Any) -> Any:
        """Move ``row_limit``, ``statement_timeout_ms`` and ``max_bytes`` into ``options``.

        A limit may be written beside ``connection`` or under ``options``; when
        both are set, the lower value wins.
        """
        if not isinstance(data, dict) or not any(k in data for k in LIMIT_KEYS):
            return data
        data = dict(data)
        options = dict(data.get("options") or {})
        for key in LIMIT_KEYS:
            top = data.pop(key, None)
            if top is None:
                continue
            nested = options.get(key)
            options[key] = top if nested is None else min(int(top), int(nested))
        data["options"] = options
        return data


def matches_table(name: str, ref: TableRef) -> bool:
    """Whether a ``preferred_tables`` entry names ``ref``.

    An entry is a bare table name, ``schema.table``, or the snapshot's
    ``[schema].[table]`` key; case is ignored.
    """
    name = name.strip().lower()
    table, schema = ref.table_name.lower(), (ref.schema_name or "").lower()
    return name in (table, f"{schema}.{table}", f"[{schema}].[{table}]")


@dataclass(frozen=True)
class DatasourceInfo:
    """One configured datasource, as ``engine.datasources.list()`` and ``get()`` report it.

    ``status`` is ``ready`` once ``check()`` (or ``datasources.test``)
    connected to it, ``failed`` when it did not (``reason`` says why), and
    ``unchecked`` before either ran. ``connection`` is the configured
    connection with every secret masked. A failed datasource has no
    ``capabilities``: nothing is routed to it. ``sample_questions`` are the
    datasource's own, then the glossary ``examples`` a person accepted (not
    scoped to a caller: a caller-facing route filters by the datasource).
    """

    id: str
    type: str
    description: Optional[str]
    status: Literal["ready", "failed", "unchecked"]
    capabilities: List[str] = field(default_factory=list)
    connection: Dict[str, Any] = field(default_factory=dict)
    reason: Optional[str] = None
    sample_questions: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class DatasourceType:
    """One adapter the engine's registry can name, as ``engine.datasources.types()`` reports it.

    ``installed`` is whether every one of its driver modules is found; when
    one is not, ``install_hint`` says what to install. ``connection_schema``
    is the JSON Schema of its connection model: the Connect a database form.
    A secret field is ``"format": "password", "writeOnly": true``, and a field
    in the ``advanced`` group carries ``"group": "advanced"``.
    """

    name: str
    title: str
    installed: bool
    install_hint: str
    connection_schema: Dict[str, Any] = field(default_factory=dict)


class Candidate(StrictModel):
    """A database `engine.datasources.scan()` found, with the connection fields it could fill in.

    `connection` carries the URL's password: `repr` and `str` mask it, but `model_dump()` and
    `model_dump_json()` do not. Never log or serialise a Candidate; there is no REST route for scan.
    """

    type: str  # the adapter's registry name
    title: str
    found: Found
    connection: Dict[str, Any]  # what was filled in; repr masks secret fields
    missing: List[str]  # required fields the form still needs
    installed: bool
    install_hint: str

    def __repr_args__(self) -> Iterator[Tuple[str, Any]]:
        from nl2sql.config.models import is_secret_key, masked

        for key, value in super().__repr_args__():
            if key == "connection" and isinstance(value, dict):
                value = {k: masked(v) if is_secret_key(k) else v for k, v in value.items()}
            yield key, value
