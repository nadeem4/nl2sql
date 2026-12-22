import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../shared/api/http.js";
import { describe, endedFault, loadFault, thrownFault } from "./errors.js";

const HOSTED = { mode: "hosted" };

test("describe gives the message, the fix and the request id the error has", () => {
  const error = new ApiError({ status: 500, code: "X", message: "It broke.", fix: "Try again.", requestId: "7f3a9c" });
  assert.equal(describe(error), "It broke. Try again. (request 7f3a9c)");
  assert.equal(describe(new Error("It broke.")), "It broke.");
  assert.equal(describe(null), "Something went wrong.");
});

test("a busy conversation says to wait", () => {
  const busy = new ApiError({ status: 409, code: "CONFLICT", message: "Conversation 'x' is running a turn." });
  assert.match(thrownFault(busy, null).body, /Wait for it to finish/);
});

test("a refused replay miss says no answer is recorded and links to Settings", () => {
  const error = new ApiError({ status: 422, code: "REPLAY_MISS", message: "No recording." });
  assert.equal(thrownFault(error, HOSTED).headline, "No recorded answer for this question.");
  assert.equal(thrownFault(error, HOSTED).action.route, "#/settings");
});

test("loads that failed make one notice, the conversation list first", () => {
  assert.equal(loadFault({}), null);
  assert.equal(loadFault({ tools: new Error("a"), list: null }).headline, "Could not load the tool buttons.");
  const both = loadFault({ tools: new Error("a"), list: new Error("b") });
  assert.deepEqual(both, { headline: "Could not load your conversations.", body: "b", action: null });
});

test("a dropped connection is one sentence that points at the box only while it holds the question", () => {
  const body = (sent, inBox) => endedFault(sent, inBox).body;
  const lead = "The connection ended before the answer arrived.";
  assert.equal(endedFault({ text: "Which genre?" }, true).headline, null);
  assert.equal(body({ text: "Which genre?" }, true), `${lead} Your question is still in the box below.`);
  assert.equal(body({ text: "Which genre?" }, false), `${lead} Ask the question above again.`);
  assert.equal(body({ choice: "a" }, false), `${lead} Try again.`);
});
