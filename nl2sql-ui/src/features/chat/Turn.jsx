import React from "react";
import RowsTable from "../../shared/ui/outputs/RowsTable.jsx";
import Output from "../../shared/ui/outputs/Output.jsx";
import SqlCard from "../../shared/ui/SqlCard.jsx";
import { planSections } from "../../shared/lib/plan.js";
import Approval from "./Approval.jsx";
import Clarify from "./Clarify.jsx";
import Fault from "./Fault.jsx";
import Feedback from "./Feedback.jsx";
import Spine from "./Spine.jsx";
import TracePanel from "./TracePanel.jsx";
import Warnings from "./Warnings.jsx";
import WhyPanel from "./WhyPanel.jsx";
import { stepRef } from "./answers.js";
import { recordedBadge } from "../../shared/lib/firstRun.js";
import {
  answerOf, askSteps, errorLine, offersFor, outputsOf, progressLabel, retryOf, statusLine,
  toolArgs, toolButtons, toolLabel, waitsOf,
} from "./turns.js";

// What the asker said: their words, or the reading they picked, or the action that re-ran or ran something.
function said(turn) {
  if (turn.kind === "choice") return "Picked a meaning";
  if (turn.kind === "retry") return "Ran the question again";
  if (turn.kind === "tool") return (turn.steps[0] && toolLabel(turn.steps[0].call.name)) || "Ran a tool";
  return turn.text;
}

// The folds of an answer as one disclosure, closed so the answer stays first.
function HowMade({ result, fetchTrace }) {
  const sub = (result.sub_queries || [])[0];
  const sections = sub ? planSections(sub.plan) : [];
  const parts = [
    ["why", "Why this answer", <WhyPanel result={result} />],
    sections.length > 0 && ["plan", "Plan", (
      <dl className="plan">
        {sections.map((s) => (
          <div key={s.label} className="clause">
            <dt>{s.label}</dt>
            <dd>{s.items.join("; ")}</dd>
          </div>
        ))}
      </dl>
    )],
    sub && sub.sql && ["SQL", "SQL", <SqlCard sql={sub.sql} />],
    ["trace and cost", "Trace and cost", <TracePanel result={result} fetchTrace={fetchTrace} />],
  ].filter(Boolean);
  return (
    <details className="chat-how">
      <summary>How this answer was made <span>{parts.map(([name]) => name).join(", ")}</span></summary>
      <dl>
        {parts.map(([name, title, part]) => (
          <React.Fragment key={name}>
            <dt>{title}</dt>
            <dd>{part}</dd>
          </React.Fragment>
        ))}
      </dl>
    </details>
  );
}

// One answered question: its rows, the warnings, how it was made, and the rating. `children` goes between the rows
// and how they were made.
function Answer({ step, many, turn, conversationId, meta, calls, results, children }) {
  const result = step.result;
  // A replayed answer says so: the recording's model on every call and no token count (firstRun.js).
  const badge = recordedBadge(result, meta && meta.recorded_with);
  return (
    <div className="chat-step">
      {many && step.question && <p className="chat-step-q">{step.question}</p>}
      {badge && <p className="chat-recorded" title={badge.title}>{badge.label}</p>}
      {(result.result_manifest || []).length > 0 && <RowsTable result={result} results={results} />}
      <Warnings result={result} />
      {children}
      <HowMade result={result} fetchTrace={calls.fetchTrace} />
      <Feedback key={result.trace_id} result={result} conversationId={conversationId} stepRef={stepRef(turn, step)}
        onRate={calls.onRate} onCorrect={calls.onCorrect} onSaveAnswer={calls.onSaveAnswer} />
    </div>
  );
}

export default function Turn({ turn, conversation, tools, busy, pending = null, meta = null, calls, results, onPick, onRetry, onResend, onTool }) {
  const { clarification, approvals } = waitsOf(turn, conversation);
  const open = Boolean(clarification) || approvals.length > 0;
  const steps = askSteps(turn).filter((s) => s.result);
  const outputs = outputsOf(turn);
  const status = statusLine(turn, open);
  const failed = errorLine(turn, meta);
  const retry = retryOf(turn, conversation);
  const actions = [
    ...toolButtons(turn, conversation, tools).map((b) => ({ key: b.name, name: b.name, label: b.label, args: toolArgs(b.name, turn) })),
    ...offersFor(turn).map((call, i) => ({ key: `offer-${i}`, name: call.name, label: toolLabel(call.name), args: call.args })),
  ];
  const extras = (
    <>
      {outputs.map(({ index, output }) => <Output key={index} output={output} results={results} />)}
      {clarification && <Clarify clarification={clarification} disabled={busy} onPick={onPick} onSaveChoice={calls.onSaveChoice} />}
      {approvals.length > 0 && (
        <Approval needed={approvals} disabled={busy} onRetry={onRetry} listApprovals={calls.listApprovals} />
      )}
      {actions.length > 0 && (
        <div className="chat-tools" role="group" aria-label="Do more with this answer">
          {actions.map((a) => (
            <button key={a.key} type="button" className="chat-btn" disabled={busy} onClick={() => onTool(a.name, a.args, a.key)}>
              {pending === a.key ? progressLabel(a.name) : a.label}
            </button>
          ))}
        </div>
      )}
    </>
  );
  return (
    <article className="chat-turn" aria-label={`Turn ${turn.index}`}>
      <p className="chat-said">{said(turn)}</p>
      <div className="chat-reply">
        {answerOf(turn) && <p className="answer-text">{answerOf(turn)}</p>}
        {status && !clarification && !approvals.length && <p className="notice">{status}</p>}
        {failed && <Fault fault={failed} />}
        {retry && (
          <button type="button" className="chat-btn chat-retry" disabled={busy}
            onClick={() => (retry.rerun ? onRetry([]) : onResend(retry.text))}>
            {pending === "retry" ? "Retrying" : "Retry"}
          </button>
        )}
        {steps.map((step, i) => (
          <Answer key={i} step={step} many={steps.length > 1} turn={turn} conversationId={conversation.id} meta={meta} calls={calls} results={results}>
            {i === steps.length - 1 && extras}
          </Answer>
        ))}
        {!steps.length && extras}
      </div>
    </article>
  );
}
