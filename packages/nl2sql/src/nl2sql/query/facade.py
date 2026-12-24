"""Running a question, and reading what its run saved: ``NL2SQL.run_query``, ``stream_query`` and ``engine.results``.

A run's saved results are readable only by the caller who asked it: every ``ResultsAPI`` method takes the caller as
``user_context``, and another caller's run is the same ``ResultNotFound`` as a missing one."""

from __future__ import annotations

import contextvars
import queue
import threading
from contextlib import nullcontext
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Optional, List, Dict, Any, Iterable, Iterator, Sequence, Tuple, Union

from nl2sql.runtime import Runtime
from nl2sql.pipeline.runtime import run_with_graph, usage_prices
from nl2sql.policies import UserContext
from nl2sql.cancellation import CancellationToken
from nl2sql.errors import ErrorCode, ErrorSeverity, PipelineError
from nl2sql.events import STREAM_EVENTS, RunScope
from nl2sql_sdk.events import Event
from nl2sql.approvals.api import Approvals
from nl2sql.hooks import hooks_of
from nl2sql.hooks.approval import Approval
from nl2sql.limits import Budget
from nl2sql.llm.override import LLMOverride
from nl2sql.llm.request_key import RequestLLMs, use_llm_override, use_request_llms
from nl2sql.execution.artifacts.results import (
    DEFAULT_RESULT_PAGE_SIZE,
    ResultNotFound,
    ResultManifest,
    ResultOwner,
    ResultPage,
    ResultReader,
)
from nl2sql.pipeline.events import RunEvents
from nl2sql.pipeline.nodes.curated_matcher import curated_answers_on
from nl2sql.pipeline.pinned import PinnedRun, SuppliedPlan, check_pinned
from nl2sql.llm.usage import TokenUsageCallback
from nl2sql.charts import ChartSpec
from nl2sql.clarify import ClarificationChoice, choice_problem, pinned_from_choice
from nl2sql.knowledge.scope import caller_knowledge
from nl2sql.query.models import QueryResult
from nl2sql.query.result import result_from_state, tables_read

if TYPE_CHECKING:
    from nl2sql.pipeline.nodes.ast_planner.schemas import PlanModel

# A run's stream ends with exactly one of these.
TERMINAL_EVENTS = frozenset({"run.finished", "run.failed"})


def _pin(plan: Optional[SuppliedPlan], pinned: Optional[PinnedRun], approvals: Optional[Sequence[Approval]],
         datasource_id: Optional[str], *, curated: bool) -> Optional[PinnedRun]:
    """The run's pin from ``plan`` or ``pinned``, checked before the run's scope opens (``check_pinned``)."""
    if plan is not None and pinned is not None:
        raise ValueError("Pass a plan or a pin, not both.")
    pin = PinnedRun.supplied(plan) if plan is not None else pinned
    check_pinned(pin, list(approvals or []), datasource_id, curated=curated)
    return pin


def _refused(question: str, problem: PipelineError, user: Optional[UserContext], trace_id: str) -> Dict[str, Any]:
    """The state of a run that ended before the graph, with ``problem`` as its one error."""
    return {"trace_id": trace_id, "user_query": question, "user_context": user or UserContext(), "errors": [problem]}


class QueryAPI:
    """Runs questions for ``NL2SQL.run_query`` and ``stream_query``. Internal: reach it through ``NL2SQL``."""

    def __init__(self, ctx: Runtime):
        self._ctx = ctx

    def run_query(
        self,
        question: str,
        *,
        datasource_id: Optional[str] = None,
        execute: bool = True,
        user_context: Optional[UserContext] = None,
        cancellation_token: Optional[CancellationToken] = None,
        scope: Optional[RunScope] = None,
        plan: Optional[SuppliedPlan] = None,
        approvals: Optional[Sequence[Union[Approval, str]]] = None,
        pinned: Optional[PinnedRun] = None,
        clarify: bool = True,
        choice: Optional[ClarificationChoice] = None,
        answer: bool = True,
        llm_override: Optional[LLMOverride] = None,
    ) -> QueryResult:
        """
        Execute a natural language query against the database.

        Args:
            question: The question, in plain language
            datasource_id: Optional specific datasource to query (otherwise auto-resolved)
            execute: Whether to actually execute the SQL against the database
            user_context: Optional user context for permissions
            cancellation_token: Optional token the caller cancels to stop the
                run. It stops before the next step or model call; the one in
                flight finishes, and the result carries a ``CANCELLED`` error.
            scope: A scope :meth:`open_scope` opened (turn); the run
                goes on in it and closes it, instead of opening its own.
            plan: A plan the caller holds: the run skips the curated matcher,
                the resolver, the decomposer and the planner, and validates,
                generates and runs it under ``user_context``'s scope.
            approvals: Approvals for what an earlier run of the question asked
                (its ``approvals_needed``), as ``Approval`` objects or as request ids
                (``engine.approvals``): an id that is unknown, waiting, denied or
                expired ends the run ``APPROVAL_NOT_GRANTED``. The first that is this run's, by a
                holder of the hook's approver roles, pins its decomposition
                and plan.
            pinned: (internal) a pin of another source, such as a chosen plan's
                chosen plan, in place of ``plan``.
            clarify: When the planner reads a phrase two ways and both
                readings pass the validator, end the run ``needs_clarification``
                with the options in ``clarification`` instead of running the
                most likely one (a run of one sub-query, with
                ``settings.clarify.enabled`` on). False runs the default
                reading; the prompts are the same either way.
            choice: The caller's pick from an earlier run's ``clarification``
                (same question, same asker): the run takes the chosen
                option's plan (``plan_source="chosen"``) through the pinned
                entry and the validator, without routing, decomposing or
                planning. A request that is not this run's ends the run
                ``CLARIFICATION_INVALID``; one the data or glossary has
                outdated, ``CLARIFICATION_STALE``. Not with ``approvals``.
            answer: False skips the answer synthesizer: no prose is written,
                ``final_answer`` is None and the run makes no model call for it
                (a dashboard refresh re-runs stored plans this way).
            llm_override: The caller's own keys and models for this call only;
                see ``NL2SQL.run_query``. None keeps the caller's context, if it bound one.

        Returns:
            A :class:`QueryResult` built from the pipeline graph state.

        Raises:
            ValueError: at the call, before anything runs: ``datasource_id``
                is not the plan's datasource, a chosen plan comes with
                approvals, or ``choice`` comes with a ``plan`` or a ``pinned``.
            MissingProviderKey: ``llm_override`` puts a step on a provider it sent no key for.
        """
        with use_llm_override(llm_override, getattr(self._ctx, "registry", None)):
            return self._run_query(question, datasource_id=datasource_id, execute=execute, user_context=user_context,
                                   cancellation_token=cancellation_token, scope=scope, plan=plan,
                                   approvals=approvals, pinned=pinned, clarify=clarify, choice=choice, answer=answer)

    def _run_query(self, question: str, *, datasource_id: Optional[str], execute: bool,
                   user_context: Optional[UserContext], cancellation_token: Optional[CancellationToken],
                   scope: Optional[RunScope], plan: Optional[SuppliedPlan], approvals: Optional[Sequence[Union[Approval, str]]],
                   pinned: Optional[PinnedRun], clarify: bool, choice: Optional[ClarificationChoice],
                   answer: bool) -> QueryResult:
        approvals, refusal = self._granted(approvals, user_context)
        if refusal is None:
            pinned, refusal = self._pin_choice(question, choice, plan, pinned, approvals, datasource_id, user_context)
        scope = scope or self.open_scope(question, datasource_id=datasource_id, execute=execute,
                                         user_context=user_context)
        # Entered here too, not only in the graph's worker, so every log line of the run carries its trace_id.
        with scope.entered():
            try:
                state = _refused(question, refusal, user_context, scope.trace_id) if refusal else run_with_graph(
                    self._ctx,
                    question,
                    datasource_id=datasource_id,
                    execute=execute,
                    user_context=user_context,
                    cancellation_token=cancellation_token,
                    scope=scope,
                    pinned=pinned,
                    approvals=approvals,
                    clarify=clarify,
                    answer=answer,
                )
                result = result_from_state(
                    state,
                    artifact_store=getattr(self._ctx, "artifact_store", None),
                    knowledge=caller_knowledge(self._ctx, state),
                    question=question,
                )
                self._store_requests(result)
            except BaseException as exc:
                # A KeyboardInterrupt too: every scope ends with a terminal event.
                scope.fail(f"The run failed: {exc or type(exc).__name__}", ErrorCode.UNKNOWN_ERROR)
                raise
            self.close_scope(scope, result)
        return result

    def _granted(self, approvals: Optional[Sequence[Union[Approval, str]]], user: Optional[UserContext],
                 ) -> Tuple[Optional[List[Approval]], Optional[PipelineError]]:
        """``approvals`` with each request id replaced by its grant, and, for an id that cannot run, the error that
        ends the run before the graph (``APPROVAL_NOT_GRANTED``)."""
        if not approvals or not any(isinstance(a, str) for a in approvals):
            return approvals, None
        resolved, problem = Approvals(self._ctx).resolve(approvals, user=user)
        if problem is not None:
            return None, PipelineError(node="approvals", message=problem, severity=ErrorSeverity.CRITICAL,
                                       error_code=ErrorCode.APPROVAL_NOT_GRANTED)
        return resolved, None

    def _store_requests(self, result: "QueryResult") -> None:
        """A run that ended ``needs_approval`` keeps its requests for an approver to grant by id."""
        if result.approvals_needed:
            Approvals(self._ctx).submit(result.approvals_needed)

    def _pin_choice(self, question: str, choice: Optional[ClarificationChoice], plan: Optional[SuppliedPlan],
                    pinned: Optional[PinnedRun], approvals: Optional[Sequence[Approval]],
                    datasource_id: Optional[str], user: Optional[UserContext],
                    ) -> Tuple[Optional[PinnedRun], Optional[PipelineError]]:
        """The run's pin and, for a ``choice`` that cannot run, the error that ends it before the graph.

        Raises:
            ValueError: ``choice`` comes with a ``plan`` or a ``pinned``, or the pin breaks ``check_pinned``.
        """
        curated = curated_answers_on(self._ctx)
        if choice is None:
            return _pin(plan, pinned, approvals, datasource_id, curated=curated), None
        if plan is not None or pinned is not None:
            raise ValueError("Pass a choice, a plan or a pin, not more than one.")
        problem = choice_problem(choice, question=question, user=user, ctx=self._ctx, approvals=approvals or ())
        if problem is not None:
            return None, problem
        return _pin(None, pinned_from_choice(choice), None, datasource_id, curated=curated), None

    def open_scope(self, question: str, *, datasource_id: Optional[str] = None, execute: bool = True,
                   user_context: Optional[UserContext] = None) -> RunScope:
        """Open a run's scope on the engine's bus and publish ``run.started``.

        ``run_query`` and ``stream_query`` open one themselves. A caller that
        works in the run before the question runs (rewrite) opens it
        here, makes its model calls with ``scope.callbacks()`` inside
        ``scope.entered()``, then passes it as ``scope=``, or closes it with
        :meth:`close_scope` and a result built without a graph run.

        The scope carries a :class:`~nl2sql.pipeline.events.RunEvents`, so the
        graph publishes the run's steps (``node.*``, ``result.manifest``,
        ``answer.delta``) through it, and the question's
        :class:`~nl2sql.limits.Budget` (``settings.pipeline.max_llm_calls`` and
        ``max_cost_usd``), so every model call of the run, in the graph or
        not, is checked against the caps first.
        """
        scope = RunScope(self._ctx.bus, question=question, user_context=user_context, datasource_id=datasource_id,
                         execute=execute, tenant_id=self._ctx.tenant_id,
                         usage=TokenUsageCallback(prices=usage_prices(self._ctx)))
        # While a hook may withhold the answer at answer.after, the manifest waits for it.
        hooks = hooks_of(self._ctx)
        # (With answer=False the model-free answer gate runs the hook and releases it.)
        scope.attach(RunEvents(scope.publish, hold_manifest=hooks.attached("answer.after")))
        budget = Budget.for_question(self._ctx.settings.pipeline, scope.usage)
        if budget is not None:
            scope.attach(budget)
        scope.start()
        return scope

    def close_scope(self, scope: RunScope, result: QueryResult) -> Optional[Event]:
        """Close ``scope`` with ``run.finished``, the result's summary; ``run.failed`` if that cannot be built.

        ``result`` may be one built without a graph run (failed
        rewrite). A scope closes once; closing it again does nothing and
        returns None. Returns the ``run.finished`` event published.
        """
        try:
            return scope.finish(result, tables=tables_read(result, getattr(self._ctx, "ds_registry", None)))
        except Exception as exc:
            scope.fail(f"The run's summary could not be built: {exc}", ErrorCode.UNKNOWN_ERROR)
            raise

    def stream_query(
        self,
        question: str,
        *,
        datasource_id: Optional[str] = None,
        execute: bool = True,
        user_context: Optional[UserContext] = None,
        cancellation_token: Optional[CancellationToken] = None,
        scope: Optional[RunScope] = None,
        names: Iterable[str] = STREAM_EVENTS,
        plan: Optional[SuppliedPlan] = None,
        approvals: Optional[Sequence[Union[Approval, str]]] = None,
        pinned: Optional[PinnedRun] = None,
        clarify: bool = True,
        choice: Optional[ClarificationChoice] = None,
        answer: bool = True,
        llm_override: Optional[LLMOverride] = None,
    ) -> Iterator[Event]:
        """
        Run a question as :meth:`run_query` does, yielding its events as they are published.

        Yields this run's bus events from the caller-safe allow-list
        (``nl2sql.events.STREAM_EVENTS``), in publish order: ``run.started``,
        ``node.started`` and ``node.finished`` per pipeline step,
        ``result.manifest`` once the aggregator has saved the results,
        ``answer.delta`` per piece of the answer as the model writes it,
        ``sanity.flagged`` and ``run.limit_reached``, and then exactly one of
        ``run.finished`` or ``run.failed``. The stream's ``run.finished`` is
        the bus event's summary plus ``data.result``, the :class:`QueryResult`
        ``run_query`` would have returned, as JSON; the event published on the
        bus never holds it. ``run.failed`` means the run could not start,
        or crashed outside the pipeline. A run that fails inside the pipeline
        -- a refusal, a provider error -- ends in ``run.finished`` with
        ``status: "error"``, as ``run_query`` returns it.

        The run goes on in a thread of its own; the caller's context (a
        request's keys) goes with it. Closing the iterator early -- a client
        that went away -- cancels the run before its next step or model call.
        ``scope`` is as for :meth:`run_query`: the stream starts with what the
        open scope already published (its ``run.started``); a closed one is a
        ``ValueError``, raised at the call. Whatever breaks, the stream ends
        with exactly one terminal event. ``names``
        (internal) is the allow-list; conversation stream adds its
        own events to it. ``plan``, ``approvals``, ``pinned``, ``choice`` and ``answer`` are as
        for :meth:`run_query`, and refused the same way, at the call; so is ``clarify``.
        ``llm_override`` is as for :meth:`run_query`; it is bound in the run's own thread, and a model chosen
        without its provider's key is refused at the call.
        """
        llms = (RequestLLMs.from_override(llm_override, getattr(self._ctx, "registry", None))
                if llm_override is not None and not llm_override.empty else None)
        if scope is not None and scope.closed:
            raise ValueError("This run's scope is already closed; a stream needs an open one.")
        approvals, refusal = self._granted(approvals, user_context)
        if refusal is None:
            pinned, refusal = self._pin_choice(question, choice, plan, pinned, approvals, datasource_id, user_context)
        return self._stream(question, datasource_id=datasource_id, execute=execute, user_context=user_context,
                            token=cancellation_token or CancellationToken(), opened=scope, allowed=frozenset(names),
                            pinned=pinned, approvals=approvals, clarify=clarify, answer=answer, refusal=refusal,
                            llms=llms)

    def _stream(self, question: str, *, datasource_id: Optional[str], execute: bool,
                user_context: Optional[UserContext], token: CancellationToken, opened: Optional[RunScope],
                allowed: frozenset, pinned: Optional[PinnedRun] = None,
                approvals: Optional[Sequence[Approval]] = None, clarify: bool = True, answer: bool = True,
                refusal: Optional[PipelineError] = None, llms: Optional[RequestLLMs] = None) -> Iterator[Event]:
        """:meth:`stream_query`'s run, on a thread of its own, and the events it hands over."""
        events: "queue.Queue[Optional[Event]]" = queue.Queue()
        terminal_sent = threading.Event()

        def deliver(event: Event) -> None:
            if event.name in TERMINAL_EVENTS:
                terminal_sent.set()
            events.put(event)

        def run() -> None:
            scope: Optional[RunScope] = opened
            try:
                scope = scope or self.open_scope(question, datasource_id=datasource_id, execute=execute,
                                                 user_context=user_context)
                # What the scope published before the stream joined it, then the rest as it comes. The
                # stream's own run.finished, with the result, is delivered below.
                scope.follow(deliver, allowed - {"run.finished"})
                with scope.entered():
                    state = _refused(question, refusal, user_context, scope.trace_id) if refusal else run_with_graph(
                        self._ctx,
                        question,
                        datasource_id=datasource_id,
                        execute=execute,
                        user_context=user_context,
                        cancellation_token=token,
                        stream_answer=True,
                        scope=scope,
                        pinned=pinned,
                        approvals=approvals,
                        clarify=clarify,
                        answer=answer,
                    )
                    result = result_from_state(state, artifact_store=getattr(self._ctx, "artifact_store", None),
                                               knowledge=caller_knowledge(self._ctx, state),
                                               question=question)
                    self._store_requests(result)
                    finished = self.close_scope(scope, result)
                if finished is not None and "run.finished" in allowed:
                    deliver(finished.model_copy(update={
                        "data": {**finished.data, "result": result.model_dump(mode="json")}}))
            except BaseException as exc:
                # A KeyboardInterrupt too: every scope, and every stream, ends with a terminal event.
                message = f"The run failed: {exc or type(exc).__name__}"
                if scope is not None:
                    scope.fail(message, ErrorCode.UNKNOWN_ERROR)  # reaches the stream while it is attached
                if not terminal_sent.is_set():
                    # The scope could not open, was already closed, or broke on its terminal event: the
                    # caller still hears how the run ended.
                    deliver(Event(name="run.failed", at=datetime.now(timezone.utc),
                                  trace_id=scope.trace_id if scope is not None else None,
                                  tenant_id=scope.tenant_id if scope is not None
                                  else getattr(self._ctx, "tenant_id", None),
                                  data={"message": message, "error_code": ErrorCode.UNKNOWN_ERROR.value}))
                if not isinstance(exc, Exception):
                    raise
            finally:
                events.put(None)

        def bound_run() -> None:
            with use_request_llms(llms) if llms is not None else nullcontext():
                run()

        worker = threading.Thread(target=contextvars.copy_context().run, args=(bound_run,),
                                  name="nl2sql-stream", daemon=True)
        worker.start()
        finished = False
        try:
            while (event := events.get()) is not None:
                yield event
                # A timed-out run's graph winds down in the background; whatever
                # it reports after the terminal event is not this run's any more.
                if event.name in TERMINAL_EVENTS:
                    finished = True
                    return
        finally:
            if not finished:
                token.cancel()


def _single_plan(result: "QueryResult") -> Optional["PlanModel"]:
    """The plan of a run with exactly one sub-query: it refines the result's column kinds. With several
    sub-queries (an aggregated result), or none (a verified query), there is none."""
    if len(result.sub_queries) != 1 or not result.sub_queries[0].plan:
        return None
    from pydantic import ValidationError

    from nl2sql.pipeline.nodes.ast_planner.schemas import PlanModel

    try:
        return PlanModel.model_validate(result.sub_queries[0].plan)
    except ValidationError:
        return None


def _single_intent(result: "QueryResult") -> str:
    return (result.sub_queries[0].intent if len(result.sub_queries) == 1 else "") or "Result"


class ResultsAPI:
    """``engine.results``. Internal: reach it through ``NL2SQL``."""

    def __init__(self, ctx: Runtime):
        self._ctx = ctx

    def _reader(self, user_context: "UserContext") -> ResultReader:
        """A reader of the runs ``user_context`` asked, in the engine's tenant folder (where every run saves).

        Raises:
            TypeError: ``user_context`` is not a ``UserContext``. There is no default caller: failing open would
                let anyone read a run whose trace id they saw.
        """
        from nl2sql.policies import UserContext

        if not isinstance(user_context, UserContext):
            raise TypeError("user_context is required: pass the caller's UserContext. A run's results are "
                            "readable only by the caller who asked it.")
        tenant = getattr(self._ctx, "tenant_id", None)
        # The owner is worked out exactly as the writer works it out (``write_manifest``).
        return ResultReader(self._ctx.artifact_store, tenant or "", ResultOwner.of(user_context, tenant))

    def manifest(self, run_id: str, *, user_context: "UserContext") -> ResultManifest:
        """Which results the run ``run_id`` (its ``trace_id``) saved: per result,
        its node id, columns, row count and truncated flag, and who asked. Never the rows.

        Raises:
            ResultNotFound: no such run, a run another caller asked (another user, or the same user id in
                another tenant), or ``run_id`` is not a plain token.
            TypeError: ``user_context`` is not a ``UserContext``.
        """
        return self._reader(user_context).manifest(run_id)

    def page(self, run_id: str, result_id: str, offset: int = 0, limit: int = DEFAULT_RESULT_PAGE_SIZE, *,
             user_context: "UserContext") -> ResultPage:
        """Rows ``offset`` to ``offset + limit`` of one saved result, read lazily
        from its parquet file. ``result_id`` is a node id from
        ``QueryResult.result_manifest``. ``limit`` is capped at
        ``MAX_RESULT_PAGE_SIZE`` (1,000); a page past the end is empty.
        ``next_offset`` is where the next page starts, or None at the end.

        Raises:
            ResultNotFound: no such run or result for this caller.
            TypeError: ``user_context`` is not a ``UserContext``.
            ValueError: a negative ``offset`` or a ``limit`` below 1.
        """
        return self._reader(user_context).page(run_id, result_id, offset=offset, limit=limit)

    def csv(self, run_id: str, result_id: str, *, user_context: "UserContext") -> Iterator[bytes]:
        """The whole of one saved result as UTF-8 CSV, header first, yielded a
        slice at a time so it is never built in memory. The ids and the caller are
        checked before the iterator is returned.

        Raises:
            ResultNotFound: no such run or result for this caller.
            TypeError: ``user_context`` is not a ``UserContext``.
        """
        return self._reader(user_context).csv(run_id, result_id)

    def chart(self, result: Union["QueryResult", str], result_id: Optional[str] = None, *,
              user_context: "UserContext", kind: Optional[str] = None) -> ChartSpec:
        """The chart the data of ``result`` (a ``QueryResult``, or a ``trace_id``) is drawn as.

        Five rules choose a line, a bar, a big number or a table from the saved result's column kinds, with no
        model call; a ``QueryResult`` that had one sub-query also lets its plan refine the kinds. The rows are
        read as ``page`` reads them, by ``trace_id`` and caller, up to ``settings.charts.max_points``.
        ``result_id`` names the saved result (a node id) and may be left out when the run saved one.
        ``kind`` forces a kind the data can draw.

        Raises:
            ResultNotFound: no such run or result for this caller.
            TypeError: ``user_context`` is not a ``UserContext``.
            ValueError: ``kind`` is one the data cannot draw (the message names those it can), or the run saved
                several results and ``result_id`` names none.
        """
        from nl2sql.charts import choose_chart

        reader = self._reader(user_context)
        if isinstance(result, str):
            trace_id, plan, title = result, None, "Result"
            saved = [r.node_id for r in reader.manifest(trace_id).results]
        else:
            # A run a hook withheld has an empty `result_manifest` though its files are on disk: only the
            # results the caller was given may be charted.
            trace_id, plan, title = result.trace_id, _single_plan(result), _single_intent(result)
            saved = [r.node_id for r in result.result_manifest]
            if not saved or (result_id is not None and result_id not in saved):
                raise ResultNotFound(f"No result '{result_id or ''}' for request '{trace_id}'.")
        if result_id is None and len(saved) > 1:
            raise ValueError(f"Run '{trace_id}' saved several results; name one of: {', '.join(saved)}.")
        wanted = result_id if result_id is not None else (saved[0] if saved else "")
        settings = self._ctx.settings.charts
        summary, rows = reader.head(trace_id, wanted, settings.max_points)
        return choose_chart(columns=summary.columns, kinds=summary.column_kinds,
                            rows=[[float(v) if isinstance(v, Decimal) else v for v in row] for row in rows],
                            row_count=summary.row_count, title=title, trace_id=trace_id, result_id=summary.node_id,
                            settings=settings, plan=plan, kind=kind, cut=summary.truncated)
