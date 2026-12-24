"""What a question returns: ``QueryResult`` and the shapes it carries."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field
from nl2sql.errors import RunWarning
from nl2sql.events import RunStatus
from nl2sql.hooks.approval import ApprovalRequest
from nl2sql.limits import RunStop
from nl2sql.execution.artifacts.results import ResultSummary
from nl2sql.execution.contracts import ArtifactRef
from nl2sql.pipeline.nodes.decomposer.schemas import DecomposerResponse
from nl2sql.pipeline.nodes.validator.schemas import ValidationCheck
from nl2sql.llm.usage import QuestionUsage
from nl2sql.clarify import ClarificationRequest
from nl2sql.explain import Explanation
from nl2sql.knowledge.models import KnowledgeUsed
from nl2sql_sdk.models import Estimate


class RowSample(BaseModel):
    """A bounded window onto a sub-query's result set."""
    columns: List[str] = Field(default_factory=list)
    rows: List[List[Any]] = Field(default_factory=list)
    total_rows: int = 0


class SubQueryResult(BaseModel):
    """Represents the result of a sub-query execution."""
    id: str = Field(default="")
    intent: str = Field(default="")
    sql: str = Field(default="")
    datasource_id: str = Field(default="")
    schema_version: str = Field(default="")
    plan: Optional[Dict[str, Any]] = None
    validation: List[ValidationCheck] = Field(default_factory=list)
    rows: Optional[RowSample] = None
    status: str = Field(default="")
    retry_count: int = Field(default=0)
    # "cache" when the plan came from the plan cache (no planner LLM call; it
    # was still validated, generated and executed), "verified" when there was
    # no plan because a verified query's SQL ran, "supplied" for a plan passed
    # to run_query(plan=...), "approved" for an approval's pinned plan
    # ("chosen" is reserved), else "llm".
    plan_source: Literal["llm", "cache", "verified", "supplied", "approved", "chosen"] = "llm"
    # The row ceiling that bounded this sub-query's SQL, when the plan asked for
    # no smaller LIMIT; ``truncated`` is True when the result reached it, so
    # rows may be missing.
    row_cap: Optional[int] = None
    truncated: bool = False
    # The knowledge this sub-query's prompts carried (glossary terms and rules), and the database's
    # estimate of the rows it reads, when the cost rule asked for one. knowledge_used holds only items
    # within the caller's scope: nothing on, or mentioning, a table the caller cannot read, so
    # returning it names no denied table.
    knowledge_used: Optional[KnowledgeUsed] = None
    estimate: Optional[Estimate] = None


class AnswerSource(BaseModel):
    """Where an answer came from.

    ``{"type": "verified", "id", "datasource_id", "params"}`` when a verified
    query from ``curated.yaml`` answered, with the values it ran with;
    ``{"type": "generated"}`` (the other fields None) when the pipeline
    planned and generated the SQL.
    """
    type: Literal["verified", "generated"] = "generated"
    id: Optional[str] = None
    datasource_id: Optional[str] = None
    params: Optional[Dict[str, Any]] = None


class QueryResult(BaseModel):
    """Represents the result of a query execution.

    Carries everything a UI renders: the plan, the validation checks, a capped
    row sample, the SQL, per-node timings and the question's LLM token usage.
    The full result set still lives in artifact storage, addressable through
    ``artifact_refs``. ``result_manifest`` lists the run's saved results (its
    manifest: node id, columns, row count, truncated), never their rows; read
    those by ``trace_id`` with ``engine.results.page`` or ``engine.results.csv``,
    as the caller who asked (``user_context``): nobody else can read them.
    ``trace_path`` is where this run's trace file was written, or None when
    ``settings.traces.mode`` did not keep one or the trace store is not the
    ``files`` store (read it with ``engine.traces.get(trace_id)``).
    """
    sub_queries: List[SubQueryResult] = Field(default_factory=list)
    final_answer: Optional[Dict[str, Any]] = None
    errors: List[Dict[str, Any]] = Field(default_factory=list)
    trace_id: str = Field(default="")
    reasoning: List[Dict[str, Any]] = Field(default_factory=list)
    # What the answer should say without failing the run: a missing filter value, a join
    # fan-out, an all-null column, a cut or unconverted result, an earlier attempt a retry replaced.
    warnings: List[RunWarning] = Field(default_factory=list)
    artifact_refs: Dict[str, ArtifactRef] = Field(default_factory=dict)
    # How the run ended: success, plan_only, error, needs_approval (see
    # approvals_needed), stopped (see stop), or needs_clarification (see
    # clarification). None when nothing ran and nothing failed.
    status: Optional[RunStatus] = None
    timings: Dict[str, float] = Field(default_factory=dict)
    usage: QuestionUsage = Field(default_factory=QuestionUsage)
    trace_path: Optional[str] = None
    # True when any sub-query's result was cut at its row ceiling.
    truncated: bool = False
    # The run's saved results, one per terminal DAG node: the manifest, not the rows.
    result_manifest: List[ResultSummary] = Field(default_factory=list)
    # A verified query's answer, or a generated one.
    source: AnswerSource = Field(default_factory=AnswerSource)
    # Why the run stopped at a limit (settings.pipeline.max_llm_calls or max_cost_usd), when status is "stopped".
    stop: Optional[RunStop] = None
    # What a person must approve before the question runs, one per pending sub-query, when status is
    # "needs_approval". Re-run the question with an Approval for each.
    approvals_needed: List[ApprovalRequest] = Field(default_factory=list)
    # The readings to choose from, when status is "needs_clarification": nothing was executed, and
    # final_answer is a fixed sentence naming the options.
    clarification: Optional[ClarificationRequest] = None
    # The run's plan in plain English, rendered from the typed plans with no model call: one step per
    # sub-query with a plan or a verified answer; None when the run has neither.
    explanation: Optional[Explanation] = None
    # The run's whole decomposition (sub-queries and combine groups), set on every run that has one, so a
    # stored turn can rebuild the run: a dashboard chart keeps it with each sub-query's plan.
    decomposition: Optional[DecomposerResponse] = None
