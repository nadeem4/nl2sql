import { test } from "node:test";
import assert from "node:assert/strict";
import { needsFixing, rerunApprovalIds, runView } from "./runView.js";

test("a run whose first error is TILE_NEEDS_FIXING needs fixing", () => {
  assert.equal(needsFixing({ errors: [{ error_code: "TILE_NEEDS_FIXING" }, { error_code: "Z" }] }), true);
  assert.equal(needsFixing({ errors: [{ error_code: "Z" }, { error_code: "TILE_NEEDS_FIXING" }] }), false);
  assert.equal(needsFixing({ errors: [] }), false);
  assert.equal(needsFixing({}), false);
});

test("a run is shown as rows, as needing fixing, as waiting for an approval, or as the error it is", () => {
  assert.deepEqual(runView({ status: "success", result_manifest: [{}] }), { kind: "rows" });
  assert.deepEqual(runView({ status: "error", errors: [{ error_code: "TILE_NEEDS_FIXING", message: "m" }] }),
    { kind: "needs_fixing", message: "This answer needs fixing: the schema has changed since it was saved. m" });
  assert.deepEqual(runView({ status: "needs_approval", approvals_needed: [{ id: "r1" }, { id: "r2" }] }),
    { kind: "approval", approvalIds: ["r1", "r2"] });
  assert.deepEqual(runView({ status: "error", errors: [{ error_code: "X", message: "boom" }] }), { kind: "error", message: "boom" });
  assert.deepEqual(runView({ status: "error" }), { kind: "error", message: "The answer could not be run." });
});

test("a stopped or clarifying run shows its sentence, not an empty table", () => {
  assert.deepEqual(runView({ status: "stopped", final_answer: "Stopped at the cost limit." }), { kind: "error", message: "Stopped at the cost limit." });
  assert.deepEqual(runView({ status: "needs_clarification", final_answer: "Which one?" }), { kind: "error", message: "Which one?" });
  assert.deepEqual(runView({ status: "stopped" }), { kind: "error", message: "The answer could not be run." });
});

test("a run again carries the approval ids only when the last run is waiting for them", () => {
  assert.deepEqual(rerunApprovalIds({ status: "needs_approval", approvals_needed: [{ id: "r1" }] }), ["r1"]);
  assert.equal(rerunApprovalIds({ status: "success" }), undefined);
  assert.equal(rerunApprovalIds(undefined), undefined);
});
