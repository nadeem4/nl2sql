// What the transcript reads off a stored `Turn` (nl2sql/chat/models.py). Plain data in, plain data out.
import { faultOf } from "./errors.js";

const LABELS = { chart: "Chart", diagram: "Diagram", report: "Report", dashboard_pin: "Pin to dashboard", dashboard_edit: "Edit dashboard" };

export function toolLabel(name) {
  if (LABELS[name]) return LABELS[name];
  const words = String(name || "").replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const answerOf = (turn) => turn.reply || "";

export const askSteps = (turn) => (turn.steps || []).filter((s) => s.call && s.call.name === "ask");

export function pendingClarification(turn) {
  if (turn.status !== "needs_clarification") return null;
  for (const s of askSteps(turn)) if (s.result && s.result.clarification) return s.result.clarification;
  return null;
}

export function pendingApprovals(turn) {
  if (turn.status !== "needs_approval") return [];
  return askSteps(turn).flatMap((s) => (s.result && s.result.approvals_needed) || []);
}

// What the asker can act on now. A pick answers only the conversation's pending question, and a retry re-runs the last
// question, so a clarification or an approval wait is live on the last turn alone.
export function waitsOf(turn, conversation) {
  const turns = (conversation && conversation.turns) || [];
  const last = turns.length > 0 && turns[turns.length - 1].index === turn.index;
  return {
    clarification: last && conversation.pending ? pendingClarification(turn) : null,
    approvals: last ? pendingApprovals(turn) : [],
  };
}

export const outputsOf = (turn) =>
  (turn.steps || []).flatMap((s, index) => (s.output ? [{ index, output: s.output }] : []));

export const offersFor = (turn) => turn.offers || [];

// The tools worth a button on an answered turn: those the server lists. Pinning needs a dashboard to pin to.
const BUTTON_ORDER = ["chart", "diagram", "report", "dashboard_pin"];

export function toolButtons(turn, conversation, tools) {
  if (turn.status !== "answered" || !askSteps(turn).length) return [];
  const listed = new Set((tools || []).map((t) => t.name));
  return BUTTON_ORDER.filter((name) => listed.has(name) && (name !== "dashboard_pin" || conversation.dashboard_id))
    .map((name) => ({ name, label: toolLabel(name) }));
}

// `open` is false for an earlier turn whose question or approval has been superseded: it then says nothing about it.
export function statusLine(turn, open = true) {
  switch (turn.status) {
    case "needs_clarification": return open ? "The model needs you to pick the meaning of the question." : null;
    case "needs_approval": return open ? "This answer is waiting for an approval." : null;
    case "stopped": return "The turn stopped before it could answer.";
    default: return null;
  }
}

const PROGRESS = { chart: "Charting", diagram: "Drawing", report: "Writing report", dashboard_pin: "Pinning", dashboard_edit: "Editing" };

export const progressLabel = (name) => PROGRESS[name] || "Running";

// What a screen reader is told about the latest run: `running`, or how it ended (`kind` as `sendTurn` returns it).
export function statusText(run) {
  if (!run) return "";
  if (run.running) return "Running";
  const status = run.turn && run.turn.status;
  if (run.kind === "stopped" || status === "stopped") return "Stopped";
  if (status === "answered") return "Answer ready";
  return (run.turn && statusLine(run.turn)) || "The answer failed";
}

// The server's retry re-runs the conversation's last asked question, so a turn that failed before asking has its
// own words sent again instead.
export function retryOf(turn, conversation) {
  const turns = (conversation && conversation.turns) || [];
  const last = turns.length > 0 && turns[turns.length - 1].index === turn.index;
  if (!last || !["error", "stopped"].includes(turn.status)) return null;
  if (askSteps(turn).some((s) => s.question)) return { rerun: true };
  return turn.kind === "message" ? { text: turn.text } : null;
}

// The turn's own error, else that of the first step that failed or reached a limit, with the provider the run recorded.
// Only a turn that reached no step can say nothing ran.
function errorOf(turn) {
  const steps = turn.steps || [];
  if (turn.error) return { ...turn.error, nothingRan: !steps.length };
  const failed = steps.find((s) => s.status === "stopped" || (turn.status !== "stopped" && s.error));
  const [recorded] = (failed && failed.result && failed.result.errors) || [];
  if (turn.status === "stopped") return recorded ? { ...recorded, code: recorded.error_code } : null;
  return failed ? { ...failed.error, provider: recorded && recorded.provider } : { message: "The turn failed." };
}

export function errorLine(turn, meta) {
  const error = ["error", "stopped"].includes(turn.status) ? errorOf(turn) : null;
  return error && faultOf(error, meta);
}

// The arguments a tool button sends: turns and steps count from 1, and a step is one of the turn's answers.
export function toolArgs(name, turn) {
  if (name === "chart") return { turn: turn.index, step: 1 };
  if (name === "diagram") return { view: "answer", turn: turn.index, step: 1 };
  return {};
}
