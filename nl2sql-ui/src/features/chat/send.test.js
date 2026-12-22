import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../shared/api/http.js";
import { createDrafts } from "./draft.js";
import { liveFor, runningTurn, sendTurn } from "./send.js";

const QUESTION = "Which genre?";
const TURN = { index: 1, status: "answered" };
const frame = (event, data = {}) => ({ event, data: { name: event, data } });
const busy = () => new ApiError({ status: 409, code: "CONFLICT", message: "Running a turn." });
const emptyStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };

// `streams` is one function per attempt, each a stand-in for `streamTurn`.
function harness(streams, patch = {}) {
  const calls = { started: 0, reloaded: [], waited: 0 };
  const drafts = createDrafts(emptyStorage);
  const options = {
    body: { text: QUESTION },
    label: QUESTION,
    conversationId: "c1",
    drafts,
    start: async () => { calls.started += 1; return { id: "c9", turns: [] }; },
    stream: (id, body, onFrame, signal, onOpen) => streams.shift()(onFrame, onOpen),
    reload: async (id) => { calls.reloaded.push(id); return { id, turns: [] }; },
    wait: async () => { calls.waited += 1; },
    ...patch,
  };
  return { calls, drafts, run: () => sendTurn(options) };
}

const answers = (...frames) => async (onFrame) => frames.forEach(onFrame);
const fails = (error) => async () => { throw error; };

test("a stored turn clears the draft", async () => {
  const { drafts, calls, run } = harness([answers(frame("conversation.turn", { stored: TURN }))]);
  const outcome = await run();
  assert.equal(outcome.kind, "stored");
  assert.deepEqual(outcome.turn, TURN);
  assert.equal(drafts.read("c1"), "");
  assert.deepEqual(calls.reloaded, ["c1"]);
  assert.deepEqual(outcome.conversation, { id: "c1", turns: [] });
  assert.equal(outcome.unfinished, false);
});

test("a failed start keeps the question", async () => {
  const error = new Error("down");
  const { drafts, run } = harness([], { conversationId: null, start: fails(error) });
  assert.deepEqual(await run(), { kind: "refused", id: null, error, conversation: null, unfinished: false });
  assert.equal(drafts.read(null), QUESTION);
});

test("a new conversation takes the draft with it", async () => {
  const { drafts, run } = harness([fails(busy())], { conversationId: null });
  assert.equal((await run()).id, "c9");
  assert.equal(drafts.read("c9"), QUESTION);
  assert.equal(drafts.read(null), "");
});

test("without a stop, a 409 refuses at once and the question stays in the box", async () => {
  const { drafts, calls, run } = harness([fails(busy())]);
  const outcome = await run();
  assert.equal(outcome.kind, "refused");
  assert.equal(outcome.error.status, 409);
  assert.equal(drafts.read("c1"), QUESTION);
  assert.equal(calls.waited, 0);
});

test("after a stop, a busy conversation is waited for and the question then runs", async () => {
  const seen = [];
  const accepted = async (onFrame, onOpen) => {
    onOpen();
    onFrame(frame("conversation.turn", { stored: TURN }));
  };
  const { drafts, calls, run } = harness([fails(busy()), fails(busy()), accepted],
    { held: true, onWaiting: () => seen.push("waiting"), onAccepted: () => seen.push("accepted") });
  const outcome = await run();
  assert.equal(outcome.kind, "stored");
  assert.deepEqual(calls.reloaded, ["c1"]);
  assert.ok(outcome.conversation);
  assert.equal(calls.waited, 2);
  assert.deepEqual(seen, ["waiting", "waiting", "accepted"]);
  assert.equal(drafts.read("c1"), "");
});

test("cancelling the wait for a stopped turn keeps the question unsent", async () => {
  const aborted = Object.assign(new Error("aborted"), { name: "AbortError" });
  const { drafts, run } = harness([fails(busy()), fails(aborted)], { held: true });
  assert.equal((await run()).kind, "stopped");
  assert.equal(drafts.read("c1"), QUESTION);
});

test("a stopped stream keeps the question and reads the stored turns again", async () => {
  const abort = Object.assign(new Error("aborted"), { name: "AbortError" });
  const { drafts, calls, run } = harness([fails(abort)]);
  assert.equal((await run()).kind, "stopped");
  assert.equal(drafts.read("c1"), QUESTION);
  assert.deepEqual(calls.reloaded, ["c1"]);
});

test("a stream that ends with no last frame is 'ended early', with the steps it reached and a reload", async () => {
  const step = frame("node.finished", { node: "ast_planner", seconds: 1 });
  const cut = new ApiError({ status: 200, code: "NETWORK", message: "Cut." });
  for (const stream of [answers(step), async (onFrame) => { onFrame(step); throw cut; }]) {
    const { drafts, calls, run } = harness([stream]);
    const outcome = await run();
    assert.equal(outcome.kind, "ended");
    assert.deepEqual(outcome.spine.finished, ["ast_planner"]);
    assert.equal(outcome.conversation.id, "c1");
    assert.deepEqual(calls.reloaded, ["c1"]);
    assert.equal(drafts.read("c1"), QUESTION);
  }
});

test("a server that cannot be reached is a refusal, not a cut stream", async () => {
  const unreachable = new ApiError({ status: 0, code: "NETWORK", message: "Not reached." });
  assert.equal((await harness([fails(unreachable)]).run()).kind, "refused");
});

test("run.failed keeps the question and gives the failure's code and message", async () => {
  const { drafts, run } = harness([answers(frame("run.failed", { message: "No key.", error_code: "MISSING_LLM" }))],
    { reload: fails(new Error("down")) });
  const outcome = await run();
  assert.equal(outcome.kind, "failed");
  assert.deepEqual(outcome.failed, { message: "No key.", code: "MISSING_LLM" });
  assert.equal(outcome.conversation, null);
  assert.equal(drafts.read("c1"), QUESTION);
});

test("the wait for a busy conversation ends as soon as it is cancelled", async () => {
  const controller = new AbortController();
  const aborted = Object.assign(new Error("aborted"), { name: "AbortError" });
  const { run } = harness([fails(busy()), fails(aborted)],
    { held: true, controller, wait: undefined, onWaiting: () => setTimeout(() => controller.abort(), 5) });
  const before = Date.now();
  assert.equal((await run()).kind, "stopped");
  assert.ok(Date.now() - before < 500);
});

test("a question sent past other text in the box leaves that text, and stays visible if it fails", async () => {
  const { drafts, run } = harness([fails(busy())]);
  drafts.write("c1", "half a ques");
  const outcome = await run();
  assert.equal(drafts.read("c1"), "half a ques");
  assert.equal(outcome.unfinished, true);
});

test("a stored turn leaves other text in the box", async () => {
  const { drafts, run } = harness([answers(frame("conversation.turn", { stored: TURN }))]);
  drafts.write("c1", "half a ques");
  assert.equal((await run()).unfinished, false);
  assert.equal(drafts.read("c1"), "half a ques");
});

test("an accepted turn is known to be running until it ends", async () => {
  let finish;
  const open = async (onFrame, onOpen) => {
    onOpen();
    await new Promise((resolve) => { finish = resolve; });
    onFrame(frame("conversation.turn", { stored: TURN }));
  };
  const { run } = harness([open]);
  const sent = run();
  await new Promise((resolve) => setImmediate(resolve));
  const running = runningTurn("c1");
  assert.equal(running.label, QUESTION);
  finish();
  assert.equal((await running.done).kind, "stored");
  assert.equal(runningTurn("c1"), undefined);
  await sent;
});

test("a refused second send leaves the turn that is running known", async () => {
  let finish;
  const open = async (onFrame, onOpen) => {
    onOpen();
    await new Promise((resolve) => { finish = resolve; });
  };
  const sent = harness([open]).run();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal((await harness([fails(busy())]).run()).kind, "refused");
  assert.equal(runningTurn("c1").label, QUESTION);
  finish();
  await sent;
});

test("a choice leaves the box alone", async () => {
  const { drafts, run } = harness([answers(frame("conversation.turn", { stored: TURN }))], { body: { choice: "a" } });
  drafts.write("c1", "typed");
  await run();
  assert.equal(drafts.read("c1"), "typed");
});

test("the running turn shows only under the conversation it was sent for", () => {
  const live = { conversationId: "c1" };
  assert.equal(liveFor(live, "c1"), live);
  assert.equal(liveFor(live, "c2"), null);
  assert.equal(liveFor(live, null), null);
  assert.equal(liveFor(null, "c1"), null);
});
