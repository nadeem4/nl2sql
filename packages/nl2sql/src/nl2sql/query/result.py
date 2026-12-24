"""Builds a ``QueryResult`` from the pipeline's graph state."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional

from nl2sql.errors import ErrorCode, ErrorSeverity, RunWarning
from nl2sql.llm.usage import QuestionUsage
from nl2sql.pipeline.nodes.decomposer.schemas import DecomposerResponse
from nl2sql.pipeline.nodes.validator.schemas import ValidationCheck
from nl2sql.clarify import ClarificationOption, ClarificationRequest
from nl2sql.explain import ExplainedStep, Explanation
from nl2sql.query.models import AnswerSource, QueryResult, RowSample, SubQueryResult
from nl2sql_sdk.knowledge import DatasourceKnowledge

logger = logging.getLogger(__name__)

DEFAULT_SAMPLE_ROWS = 50


def _field(source: Any, name: str, default: Any = None) -> Any:
    """Read ``name`` off a mapping or an object.

    LangGraph may hand back either dicts or model instances for nested state.
    """
    if source is None:
        return default
    if isinstance(source, dict):
        return source.get(name, default)
    return getattr(source, name, default)


def _enum_value(value: Any) -> str:
    """Render an enum (or plain value) as its string value."""
    if value is None:
        return ""
    return str(getattr(value, "value", value))


def _error_summary(error: Any) -> Dict[str, Any]:
    """Project a PipelineError onto a client-safe summary (no stack traces)."""
    return {
        "node": _field(error, "node", "") or "",
        "message": _field(error, "message", "") or "",
        "error_code": _enum_value(_field(error, "error_code")),
        "severity": _enum_value(_field(error, "severity")),
        # Set for a PROVIDER_* error: who refused the call, and in their words.
        "provider": _field(error, "provider"),
        "provider_response": _field(error, "provider_response"),
    }


def _as_dict(value: Any) -> Optional[Dict[str, Any]]:
    """Render a nested model (or an already-plain dict) as a JSON-ready dict."""
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    dump = getattr(value, "model_dump", None)
    if dump is not None:
        return dump(mode="json")
    return None


def _row_sample(frame: Any, sample_rows: int) -> RowSample:
    """Cap a result frame at ``sample_rows`` while keeping the true total."""
    rows = list(_field(frame, "rows", []) or [])
    return RowSample(
        columns=list(_field(frame, "columns", []) or []),
        rows=[list(row) for row in rows[:sample_rows]],
        total_rows=int(_field(frame, "row_count", len(rows)) or 0),
    )


def _sub_query_results(
    state: Dict[str, Any],
    artifact_store: Any = None,
    sample_rows: int = DEFAULT_SAMPLE_ROWS,
    warnings: Optional[List[RunWarning]] = None,
) -> List[SubQueryResult]:
    """Build the per-sub-query view from ``subgraph_outputs``."""
    results: List[SubQueryResult] = []
    for output in (state.get("subgraph_outputs") or {}).values():
        sub_query = _field(output, "sub_query")
        if not sub_query:
            continue

        artifact = _field(output, "artifact")
        rows: Optional[RowSample] = None
        if artifact_store is not None and artifact is not None:
            try:
                rows = _row_sample(artifact_store.read_result_frame(artifact), sample_rows)
            except Exception as exc:  # the result is still useful without its rows
                if warnings is not None:
                    sub_query_id = _field(sub_query, "id", "") or ""
                    warnings.append(RunWarning(
                        code=ErrorCode.UNKNOWN_ERROR.value,
                        node="query_api",
                        message=f"Could not read result rows for sub-query '{sub_query_id}': {exc}",
                        sub_query_id=sub_query_id or None,
                    ))

        results.append(
            SubQueryResult(
                id=_field(sub_query, "id", "") or "",
                intent=_field(sub_query, "intent", "") or "",
                datasource_id=_field(sub_query, "datasource_id", "") or "",
                schema_version=_field(sub_query, "schema_version", "") or "",
                sql=_field(output, "sql_draft", "") or "",
                plan=_as_dict(_field(output, "plan")),
                validation=[
                    check
                    if isinstance(check, ValidationCheck)
                    else ValidationCheck.model_validate(check)
                    for check in (_field(output, "validation", []) or [])
                ],
                rows=rows,
                status=_field(output, "status", "") or "",
                retry_count=int(_field(output, "retry_count", 0) or 0),
                plan_source=_field(output, "plan_source", "llm") or "llm",
                row_cap=_field(output, "row_cap"),
                truncated=bool(_field(output, "truncated", False)),
                knowledge_used=_field(output, "knowledge_used"),
                estimate=_field(output, "estimate"),
            )
        )
    return results


def _overall_status(
    sub_queries: List[SubQueryResult],
    blocking_errors: List[Dict[str, Any]],
    state: Dict[str, Any],
) -> Optional[str]:
    """Summarise the run for a caller that renders one badge.

    A run that asked for approval, or stopped at a limit, says so before its
    error does: the state's ``approvals_needed`` and ``stop`` are how the
    pipeline reports them.
    """
    if state.get("approvals_needed"):
        return "needs_approval"
    if state.get("stop"):
        return "stopped"
    if any(e.get("error_code") == ErrorCode.NEEDS_CLARIFICATION.value for e in blocking_errors):
        return "needs_clarification"
    if blocking_errors:
        return "error"
    if not sub_queries:
        # Nothing ran, so neither "plan_only" nor "success" would be true.
        return None
    outputs = list((state.get("subgraph_outputs") or {}).values())
    produced_rows = any(sub_query.rows is not None for sub_query in sub_queries) or any(
        _field(output, "artifact") is not None for output in outputs
    )
    return "success" if produced_rows else "plan_only"


# What a hook ends a run with; such a run's result carries none of its data.
_HOOK_ENDINGS = {ErrorCode.HOOK_DENIED.value, ErrorCode.HOOK_FAILED.value, ErrorCode.NEEDS_APPROVAL.value,
                 ErrorCode.COST_LIMIT_EXCEEDED.value}


def results_withheld(state: Dict[str, Any], errors: List[Dict[str, Any]]) -> bool:
    """True when the run's results were not released: a hook ended it, or the results were saved and never reviewed."""
    unreleased = (state.get("results_released", True) is False
                  and bool(_field(state.get("aggregator_response"), "results", None)))
    return unreleased or any(error.get("error_code") in _HOOK_ENDINGS for error in errors)


def result_from_state(
    state: Dict[str, Any],
    artifact_store: Any = None,
    sample_rows: int = DEFAULT_SAMPLE_ROWS,
    knowledge: Optional[Mapping[str, DatasourceKnowledge]] = None,
    question: Optional[str] = None,
) -> QueryResult:
    """Build a typed :class:`QueryResult` from a raw pipeline graph state.

    ``explanation`` is rendered here from the state's plans, with no model
    call (``nl2sql.explain``); ``knowledge`` maps a datasource id to its
    glossary, which names tables and columns and tells a glossary join from
    a declared key. ``question`` is the question as the caller passed it,
    before any ``run.before`` hook (the state's own when not given): a
    ``clarification`` request records it.
    """
    state = state or {}

    warnings: List[RunWarning] = [RunWarning.model_validate(w) for w in state.get("warnings") or []]
    errors: List[Dict[str, Any]] = []
    for error in state.get("errors") or []:
        summary = _error_summary(error)
        if summary["severity"] == ErrorSeverity.WARNING.value:
            warnings.append(RunWarning(code=summary["error_code"] or "", node=summary["node"],
                                       message=summary["message"]))
        else:
            errors.append(summary)

    # A hook that ended the run withholds its data as well as its answer:
    # no rows, no artifact references, no result manifest.
    # So does a run whose results were saved but never released (the answer failed while a hook sits at
    # answer.after): the hook never reviewed them. A state without the field is a released one.
    withheld = results_withheld(state, errors)
    sub_queries = _sub_query_results(state, None if withheld else artifact_store, sample_rows, warnings)
    usage = QuestionUsage.model_validate(state.get("usage") or {})
    usage.plan_cache_hits = sum(1 for sq in sub_queries if sq.plan_source == "cache")
    clarification = _clarification(state, question, knowledge)
    final_answer = _field(state.get("answer_synthesizer_response"), "final_answer")
    if clarification is not None:
        final_answer = _choose_one(clarification)

    return QueryResult(
        sub_queries=sub_queries,
        final_answer=final_answer,
        errors=errors,
        trace_id=state.get("trace_id") or "",
        reasoning=list(state.get("reasoning") or []),
        warnings=warnings,
        artifact_refs={} if withheld else state.get("artifact_refs") or {},
        status=_overall_status(sub_queries, errors, state),
        timings=dict(state.get("timings") or {}),
        usage=usage,
        trace_path=state.get("trace_path"),
        truncated=any(sq.truncated for sq in sub_queries),
        result_manifest=[] if withheld else list(_field(state.get("aggregator_response"), "results", None) or []),
        source=_source(state.get("verified_match")),
        stop=state.get("stop"),
        approvals_needed=list(state.get("approvals_needed") or []),
        clarification=clarification,
        explanation=None if withheld else _explanation(state, warnings, knowledge),
        decomposition=None if withheld else _decomposition(state),
    )


def _decomposition(state: Dict[str, Any]) -> Optional[DecomposerResponse]:
    """The run's decomposition, which LangGraph may hand back as a model or as a plain dict."""
    found = state.get("decomposer_response")
    if found is None or isinstance(found, DecomposerResponse):
        return found
    return DecomposerResponse.model_validate(found)


def _explanation(state: Dict[str, Any], warnings: List[RunWarning],
                 knowledge: Optional[Mapping[str, DatasourceKnowledge]]) -> Optional[Explanation]:
    """The run's explanation, or None when it cannot be rendered: an explanation never fails a run."""
    from nl2sql.explain import explain_state  # the renderer loads only when a run is assembled

    try:
        return explain_state(state, warnings, knowledge)
    except Exception:
        logger.warning("Could not render the run's explanation.", exc_info=True)
        return None


def _clarification(state: Dict[str, Any], question: Optional[str],
                   knowledge: Optional[Mapping[str, DatasourceKnowledge]]) -> Optional[ClarificationRequest]:
    """The request the clarifier's ``NEEDS_CLARIFICATION`` asks, with each option explained; None without one.

    The clarifier put the options (labels and plans) and what pins them in
    the error's ``details``; the question, the asker and each option's
    explanation (X1's ``explain_plan``, with the knowledge the step's prompts
    carried) are added here. The default reading, ``a``, has no label from
    the planner: it is named by the glossary term its plan reads, else its
    first measure, filter or table.
    """
    asked = next((e for e in state.get("errors") or []
                  if _enum_value(_field(e, "error_code")) == ErrorCode.NEEDS_CLARIFICATION.value), None)
    if asked is None:
        return None
    from nl2sql.explain import explain_plan  # the renderer loads only when a run is assembled
    from nl2sql.pipeline.nodes.ast_planner.schemas import PlanModel

    details = dict(_field(asked, "details") or {})
    sub_query = details["sub_query"]
    datasource_id = details["datasource_id"]
    output = next((o for o in (state.get("subgraph_outputs") or {}).values()
                   if _field(_field(o, "sub_query"), "id") == sub_query.get("id")), None)
    used = _field(output, "knowledge_used")
    options = []
    for option in details["options"]:
        step = explain_plan(PlanModel.model_validate(option["plan"]), datasource_id=datasource_id,
                            sub_query_id=sub_query.get("id"), knowledge_used=used,
                            knowledge=(knowledge or {}).get(datasource_id))
        options.append(ClarificationOption(id=option["id"], label=option["label"] or _default_label(step),
                                           plan=option["plan"], explanation=step))
    asker = state.get("user_context")
    return ClarificationRequest.build(
        question=question if question is not None else state.get("user_query") or "",
        asker_user_id=_field(asker, "user_id"), asker_tenant_id=_field(asker, "tenant_id"),
        phrase=details["phrase"], datasource_id=datasource_id, schema_version=details["schema_version"],
        knowledge_digest=details["knowledge_digest"], sub_query=sub_query, options=options)


def _default_label(step: ExplainedStep) -> str:
    """A label for the default reading, at most 60 characters, from its explanation."""
    if len(step.terms) == 1:
        text = step.terms[0].term
    else:
        text = next(iter(step.measures or step.filters or step.tables), "The most likely reading")
    text = text[:1].upper() + text[1:]
    return text if len(text) <= 60 else text[:59].rstrip() + "…"


def _choose_one(request: ClarificationRequest) -> Dict[str, Any]:
    """The fixed answer of a run that asked: the options by label, in order."""
    text = ("This question can be read more than one way. Choose one: "
            + "; ".join(option.label for option in request.options) + ".")
    return {"summary": text, "format_type": "text", "content": text, "warnings": []}


def tables_read(result: QueryResult, ds_registry: Any = None) -> List[str]:
    """The tables ``result``'s sub-queries read, as ``datasource.schema.table``, for the run's summary.

    From each sub-query's plan or, on the verified path, from its SQL parsed
    in the adapter's dialect. A table with no schema is in the adapter's
    default schema. A sub-query whose tables cannot be read is left out: a
    summary never fails a run over a table name.
    """
    from nl2sql.config.curated import inspect_verified_sql
    from nl2sql.policies.scope import default_schema

    tables = set()
    for sq in result.sub_queries:
        ds_id = sq.datasource_id
        if not ds_id:
            continue
        pairs: List[Any] = []
        if sq.plan:
            pairs = [(t.get("schema_name"), t.get("name")) for t in sq.plan.get("tables") or []]
        elif sq.sql and ds_registry is not None:
            try:
                pairs = list(inspect_verified_sql(sq.sql, ds_registry.get_dialect(ds_id)).tables)
            except Exception:
                pairs = []
        for schema, table in pairs:
            if table:
                tables.add(f"{ds_id}.{schema or default_schema(ds_registry, ds_id)}.{table}")
    return sorted(tables)


def _source(match: Any) -> AnswerSource:
    """The run's provenance: the verified query that answered it, if one did."""
    if not match:
        return AnswerSource()
    return AnswerSource(type="verified", id=_field(match, "query_id"),
                        datasource_id=_field(match, "datasource_id"),
                        params=dict(_field(match, "params", None) or {}))
