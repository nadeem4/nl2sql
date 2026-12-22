// Run with `npm test`. What the transcript reads off a stored Turn (fixtures/Turn.json is the real shape).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  askSteps, errorLine, outputsOf, pendingApprovals, pendingClarification, retryOf, statusLine, statusText, toolArgs, toolButtons,
  toolLabel, waitsOf,
} from "./turns.js";

const turn = (patch = {}) => ({ ...JSON.parse(readFileSync(new URL("./fixtures/Turn.json", import.meta.url), "utf8")), ...patch });
const step = (name, patch = {}) => ({ call: { name, args: {} }, status: "ok", question: null, trace_id: null, result: null, output: null, error: null, ...patch });

test("tool names read as words", () => {
  assert.equal(toolLabel("dashboard_pin"), "Pin to dashboard");
  assert.equal(toolLabel("chart"), "Chart");
  assert.equal(toolLabel("some_tool"), "Some tool");
});

test("ask steps are the ones that ran a question", () => {
  const t = turn({ steps: [step("ask", { question: "a" }), step("chart")] });
  assert.deepEqual(askSteps(t).map((s) => s.question), ["a"]);
});

test("tool outputs are the steps that made one", () => {
  const output = { kind: "chart", title: "T", body: {}, refs: [] };
  assert.deepEqual(outputsOf(turn({ steps: [step("chart", { output }), step("ask")] })), [{ index: 0, output }]);
});

test("tool buttons: only the tools the server lists, pin only inside a dashboard conversation", () => {
  const tools = [{ name: "chart" }, { name: "diagram" }, { name: "report" }, { name: "dashboard_pin" }];
  const t = turn({ steps: [step("ask", { result: { trace_id: "r1" } })] });
  assert.deepEqual(toolButtons(t, { dashboard_id: null }, tools).map((b) => b.name), ["chart", "diagram", "report"]);
  assert.deepEqual(toolButtons(t, { dashboard_id: "d1" }, tools).map((b) => b.name), ["chart", "diagram", "report", "dashboard_pin"]);
  assert.deepEqual(toolButtons(t, { dashboard_id: null }, [{ name: "chart" }]).map((b) => b.name), ["chart"]);
  assert.deepEqual(toolButtons(turn({ status: "error" }), {}, tools), []);
});

test("status lines say what stopped the turn", () => {
  assert.equal(statusLine(turn()), null);
  assert.match(statusLine(turn({ status: "needs_clarification" })), /meaning/i);
  assert.match(statusLine(turn({ status: "needs_approval" })), /approval/i);
  assert.match(statusLine(turn({ status: "stopped" })), /stopped/i);
});

test("a tool button runs on this turn's first answer; a report covers the conversation", () => {
  const t = turn({ index: 3 });
  assert.deepEqual(toolArgs("chart", t), { turn: 3, step: 1 });
  assert.deepEqual(toolArgs("diagram", t), { view: "answer", turn: 3, step: 1 });
  assert.deepEqual(toolArgs("report", t), {});
  assert.deepEqual(toolArgs("dashboard_pin", t), {});
});

const fixture = (name) => JSON.parse(readFileSync(new URL(`./fixtures/${name}`, import.meta.url), "utf8"));

test("a real clarification turn offers its readings, and only while it is the open question", () => {
  const t = fixture("TurnClarification.json");
  const conv = { turns: [t], pending: t.steps[0].result.clarification };
  assert.deepEqual(waitsOf(t, conv).clarification.options.map((o) => o.id), ["a", "b"]);
  assert.equal(waitsOf(t, { turns: [t], pending: null }).clarification, null);
  assert.equal(pendingClarification(turn()), null);
  const later = { ...t, index: 2 };
  assert.equal(waitsOf(t, { turns: [t, later], pending: conv.pending }).clarification, null);
});

test("a real approval turn lists its requests, only on the last turn", () => {
  const t = fixture("TurnApproval.json");
  assert.deepEqual(waitsOf(t, { turns: [t] }).approvals.map((a) => a.id), ["ap-1"]);
  assert.deepEqual(pendingApprovals(turn()), []);
  assert.deepEqual(waitsOf(t, { turns: [t, { ...t, index: 2, status: "answered" }] }).approvals, []);
  assert.equal(statusLine(t, false), null);
  assert.match(statusLine(t, true), /approval/);
});

const errored = (code, patch = {}) => turn({ status: "error", error: { code, message: "The engine's words." }, ...patch });
const HOSTED = { mode: "hosted" };
const SETTINGS = "#/settings";

test("an error turn says its code's sentence and, on the hosted demo, links to Settings", () => {
  const miss = errorLine(errored("REPLAY_MISS"), HOSTED);
  assert.equal(miss.headline, "No recorded answer for this question.");
  assert.equal(miss.action.label, "Add your API key in Settings");
  const refused = errorLine(errored("PROVIDER_AUTH_FAILED", { error: { code: "PROVIDER_AUTH_FAILED", provider: "Anthropic" }, steps: [] }), HOSTED);
  assert.equal(refused.headline, "Anthropic rejected this key.");
  assert.equal(refused.body, "Nothing was planned or run, and nothing was charged.");
  assert.deepEqual(refused.action, { label: "Replace the key", route: SETTINGS });
  const limited = errorLine(errored("PROVIDER_RATE_LIMITED"), HOSTED);
  assert.equal(limited.headline, "Rate limited.");
  assert.deepEqual(limited.action, { label: "Add a key in Settings", route: SETTINGS });
  assert.equal(errorLine(errored("PROVIDER_RATE_LIMITED"), { mode: "demo" }).action, null);
});

test("an error with no sentence of its own shows the engine's message", () => {
  const fault = errorLine(errored("MODEL_STEP_INVALID"), HOSTED);
  assert.equal(fault.body, "The engine's words.");
  assert.equal(fault.action, null);
  assert.equal(errorLine(turn(), HOSTED), null);
});

test("a turn whose step failed takes that step's error", () => {
  const refused = { error_code: "PROVIDER_AUTH_FAILED", message: "m", provider: "OpenAI", node: "answer_synthesizer" };
  const asked = step("ask", { status: "error", error: { code: refused.error_code, message: "m" }, result: { errors: [refused] } });
  const fault = errorLine(turn({ status: "error", error: null, steps: [asked] }), HOSTED);
  assert.equal(fault.headline, "OpenAI rejected this key.");
  assert.match(fault.body, /stopped at this step/);
  const tool = step("chart", { status: "error", error: { code: "TOOL_FAILED", message: "No chart for one value." } });
  const failedTool = errorLine(turn({ status: "error", error: null, steps: [tool] }), null);
  assert.equal(failedTool.body, "No chart for one value.");
  assert.equal(failedTool.headline, null);
});

test("a rejected key claims nothing ran only for a turn that reached no step", () => {
  const error = { code: "PROVIDER_AUTH_FAILED", message: "m", provider: "OpenAI" };
  const refused = step("ask", { status: "error", error: { code: error.code, message: "m" }, result: { errors: [{ provider: "OpenAI" }] } });
  for (const failed of [turn({ status: "error", error: null, steps: [refused] }), turn({ status: "error", error, steps: [step("ask")] })]) {
    const fault = errorLine(failed, null);
    assert.equal(fault.headline, "OpenAI rejected this key.");
    assert.match(fault.body, /stopped at this step/);
  }
});

test("a stopped turn that stored why says it", () => {
  const error = { code: "RUN_LIMIT_REACHED", message: "The run reached its limit." };
  const fault = errorLine(turn({ status: "stopped", error, steps: [] }), null);
  assert.deepEqual(fault, { headline: null, body: "The run reached its limit.", action: null });
  assert.equal(errorLine(turn({ status: "stopped", error: null }), null), null);
  const limit = { error_code: "RUN_LIMIT_REACHED", message: "The question reached its limit of 5 model calls." };
  const stopped = step("ask", { status: "stopped", result: { errors: [limit] } });
  assert.equal(errorLine(turn({ status: "stopped", error: null, steps: [stopped] }), null).body, limit.message);
  const failed = step("chart", { status: "error", error: { code: "X", message: "No chart." } });
  assert.equal(errorLine(turn({ status: "stopped", error: null, steps: [failed, stopped] }), null).body, limit.message);
});

test("the status line says whether a turn is running, answered, failed or stopped", () => {
  assert.equal(statusText(null), "");
  assert.equal(statusText({ running: true }), "Running");
  assert.equal(statusText({ kind: "stored", turn: { status: "answered" } }), "Answer ready");
  assert.equal(statusText({ kind: "stored", turn: { status: "error" } }), "The answer failed");
  assert.equal(statusText({ kind: "ended" }), "The answer failed");
  assert.equal(statusText({ kind: "stopped" }), "Stopped");
  assert.equal(statusText({ kind: "stored", turn: { status: "stopped" } }), "Stopped");
  assert.equal(statusText({ kind: "stored", turn: { status: "needs_approval" } }), "This answer is waiting for an approval.");
});

test("Retry re-runs the failed turn's own question, or sends its text again when nothing ran", () => {
  const asked = { index: 2, kind: "message", text: "and by year?", status: "error", steps: [{ call: { name: "ask" }, question: "Sales by year?" }] };
  const unasked = { ...asked, steps: [] };
  const last = (turn) => ({ turns: [{ index: 1 }, turn] });
  assert.deepEqual(retryOf(asked, last(asked)), { rerun: true });
  assert.deepEqual(retryOf(unasked, last(unasked)), { text: "and by year?" });
  assert.equal(retryOf(asked, { turns: [asked, { index: 3 }] }), null);
  assert.equal(retryOf({ ...asked, status: "answered" }, last(asked)), null);
  assert.equal(retryOf({ ...unasked, kind: "tool" }, last(unasked)), null);
});
