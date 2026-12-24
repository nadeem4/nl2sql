from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Literal, Any
from pydantic import BaseModel, Field
from nl2sql_sdk.schema import TableRef, ColumnRef


@dataclass(frozen=True)
class IndexProgress:
    """One datasource's step in ``engine.index.build``, handed to its ``on_datasource`` callback.

    ``state`` is ``started``, then ``done`` with ``counts`` (the entries
    written, by kind) or ``failed`` with ``reason``. The same value serves a
    console line and a job's status record.
    """

    datasource_id: str
    state: Literal["started", "done", "failed"]
    counts: Dict[str, int] = field(default_factory=dict)
    reason: Optional[str] = None


class BaseChunk(BaseModel):
    """
    Base class for all schema chunks.
    Chunk IDs MUST be deterministic and stable across runs.
    """
    id: str
    type: str

    def get_page_content(self) -> str:
        raise NotImplementedError("Each chunk must implement get_page_content()")

    def get_metadata(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
        }


class DatasourceChunk(BaseChunk):
    type: Literal["schema.datasource"] = Field(
        default="schema.datasource", frozen=True
    )

    datasource_id: str
    description: str
    domains: Optional[List[str]] = None
    schema_version: str

    def get_page_content(self) -> str:
        domains = ", ".join(self.domains) if self.domains else "N/A"
        return (
            f"Datasource: {self.datasource_id}\n"
            f"{self.description}\n"
            f"Domains: {domains}"
        )

    def get_metadata(self) -> Dict[str, Any]:
        return {
            **super().get_metadata(),
            "datasource_id": self.datasource_id,
            "schema_version": self.schema_version,
        }


class DatasourceExampleChunk(BaseChunk):
    """One example question a datasource answers, as an entry of its own.

    One entry per phrasing, so the fifth example moves routing as much as the
    first; in one shared text it barely moved the vector.
    """

    type: Literal["schema.datasource_example"] = Field(
        default="schema.datasource_example", frozen=True
    )

    datasource_id: str
    question: str
    schema_version: str

    def get_page_content(self) -> str:
        return self.question

    def get_metadata(self) -> Dict[str, Any]:
        return {
            **super().get_metadata(),
            "datasource_id": self.datasource_id,
            "schema_version": self.schema_version,
        }


class RouteCandidate(BaseModel):
    """A datasource routing ranked: its fused score, its rank in each signal that ranked it, its best similarity.

    ``ranks`` maps a signal (``description``, ``examples``, ``curated``,
    ``tables``, ``columns``) to the datasource's 1-based rank in it; a signal
    in which the datasource had no entry is absent. ``similarity`` is the
    cosine similarity of its best entry across the signals, which the floor
    compares.
    """

    datasource_id: str
    score: float
    ranks: Dict[str, int] = Field(default_factory=dict)
    similarity: float = 0.0


class TableChunk(BaseChunk):
    type: Literal["schema.table"] = Field(
        default="schema.table", frozen=True
    )

    datasource_id: str
    table: TableRef
    description: Optional[str] = None
    primary_key: List[str] = Field(default_factory=list)
    columns: List[str] = Field(default_factory=list)
    foreign_keys: List[str] = Field(
        default_factory=list,
        description="Human-readable FK summaries (retrieval only)"
    )
    row_count: Optional[int] = None
    schema_version: str

    def get_page_content(self) -> str:
        pk = ", ".join(self.primary_key) if self.primary_key else "None"
        column_list = ", ".join(self.columns) if self.columns else "None"
        return (
            f"Table: {self.table.full_name}\n"
            f"{self.description or ''}\n"
            f"Primary Key: {pk}\n"
            f"Columns: {column_list}"
        )

    def get_metadata(self) -> Dict[str, Any]:
        return {
            **super().get_metadata(),
            "datasource_id": self.datasource_id,
            "table": self.table.full_name,
            "row_count": self.row_count,
            "schema_version": self.schema_version,
            "description": self.description,
            "primary_key": ','.join(self.primary_key),
            "foreign_keys": ','.join(self.foreign_keys),
        }


class ColumnChunk(BaseChunk):
    type: Literal["schema.column"] = Field(
        default="schema.column", frozen=True
    )

    datasource_id: str
    column: ColumnRef
    dtype: str
    description: Optional[str] = None
    column_stats: Dict[str, Any] = Field(default_factory=dict)
    synonyms: Optional[List[str]] = None
    # The role a person gave the column in the glossary; a role derived from the schema is not written.
    role: Optional[str] = None
    pii: bool = False
    schema_version: str

    def get_page_content(self) -> str:
        stats = f"Stats: {self.column_stats}" if self.column_stats else ""
        synonyms = (
            f"Synonyms: {', '.join(self.synonyms)}"
            if self.synonyms
            else ""
        )
        role = f"\nRole: {self.role}" if self.role else ""
        return (
            f"Table: {self.column.table.full_name}\n"
            f"Column: {self.column.column_name}\n"
            f"Type: {self.dtype}\n"
            f"{self.description or ''}\n"
            f"{stats}\n"
            f"{synonyms}{role}"
        )

    def get_metadata(self) -> Dict[str, Any]:
        return {
            **super().get_metadata(),
            "datasource_id": self.datasource_id,
            "column": self.column.column_name,
            "table": self.column.table.full_name,
            "dtype": self.dtype,
            "pii": self.pii,
            "schema_version": self.schema_version,
            "description": self.description,
        }

class RelationshipChunk(BaseChunk):
    type: Literal["schema.relationship"] = Field(
        default="schema.relationship", frozen=True
    )

    datasource_id: str
    from_table: TableRef
    to_table: TableRef

    from_columns: Optional[List[str]] = None
    to_columns: Optional[List[str]] = None

    cardinality: Literal[
        "one-to-one",
        "one-to-many",
        "many-to-one",
        "many-to-many",
        "unknown"
    ] = "unknown"

    business_meaning: Optional[str] = None
    # ``glossary``: a join a person wrote in the glossary (the database declares no such key).
    origin: Literal["database", "glossary"] = "database"
    schema_version: str

    def get_page_content(self) -> str:
        text = (
            f"Relationship between {self.from_table.full_name} "
            f"and {self.to_table.full_name}.\n"
            f"{self.business_meaning or ''}"
        )
        if self.origin == "glossary":
            text += f"\nJoin cardinality: {self.cardinality}"
        return text

    def get_metadata(self) -> Dict[str, Any]:
        return {
            **super().get_metadata(),
            "datasource_id": self.datasource_id,
            "from_table": self.from_table.full_name,
            "to_table": self.to_table.full_name,
            "table": self.from_table.full_name,
            # Joined: an index entry holds scalars only. The retriever splits them.
            "from_columns": ",".join(self.from_columns or []),
            "to_columns": ",".join(self.to_columns or []),
            "cardinality": self.cardinality,
            "origin": self.origin,
            "schema_version": self.schema_version,
        }


class VerifiedQueryChunk(BaseChunk):
    """One phrasing, or the description, of a verified query in ``curated.yaml``.

    Placeholders are already filled (see ``indexing.curated``); the SQL is
    never indexed.
    """

    type: Literal["curated.verified_query"] = Field(
        default="curated.verified_query", frozen=True
    )

    datasource_id: str
    query_id: str
    text: str
    schema_version: str

    def get_page_content(self) -> str:
        return self.text

    def get_metadata(self) -> Dict[str, Any]:
        return {
            **super().get_metadata(),
            "datasource_id": self.datasource_id,
            "query_id": self.query_id,
            "schema_version": self.schema_version,
        }


class VerifiedQueryCandidate(BaseModel):
    """A verified query a question resembles: its best phrasing and that phrasing's cosine similarity."""

    datasource_id: str
    query_id: str
    score: float
    text: str


class TermChunk(BaseChunk):
    """One glossary term: its name, synonyms and definition, so a question that never says the word still finds it."""

    type: Literal["knowledge.term"] = Field(
        default="knowledge.term", frozen=True
    )

    datasource_id: str
    term: str
    synonyms: List[str] = Field(default_factory=list)
    definition: Optional[str] = None
    schema_version: str

    def get_page_content(self) -> str:
        synonyms = f"\nSynonyms: {', '.join(self.synonyms)}" if self.synonyms else ""
        return f"Term: {self.term}{synonyms}\n{self.definition or ''}"

    def get_metadata(self) -> Dict[str, Any]:
        return {
            **super().get_metadata(),
            "datasource_id": self.datasource_id,
            "term": self.term,
            "schema_version": self.schema_version,
        }


class TermCandidate(BaseModel):
    """A glossary term a question resembles: its name and the cosine similarity of its entry."""

    datasource_id: str
    term: str
    score: float


class MetricChunk(BaseChunk):
    type: Literal["schema.metric"] = Field(
        default="schema.metric", frozen=True
    )

    datasource_id: str
    name: str
    definition: Optional[str] = None
    grain: Optional[str] = None
    business_meaning: Optional[str] = None
    owner: Optional[str] = None
    version: str = "v1"
    schema_version: str

    def get_page_content(self) -> str:
        return (
            f"Metric: {self.name}\n"
            f"{self.business_meaning or ''}\n"
            f"Definition: {self.definition or ''}\n"
            f"Grain: {self.grain or 'N/A'}"
        )

    def get_metadata(self) -> Dict[str, Any]:
        return {
            **super().get_metadata(),
            "datasource_id": self.datasource_id,
            "name": self.name,
            "version": self.version,
            "schema_version": self.schema_version,
        }
