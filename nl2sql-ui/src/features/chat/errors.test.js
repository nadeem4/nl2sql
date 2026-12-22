import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../shared/api/http.js";
import { describe, loadFault, thrownFault } from "./errors.js";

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

test("a refused call with a provider's code reads like the same code on a turn", () => {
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
