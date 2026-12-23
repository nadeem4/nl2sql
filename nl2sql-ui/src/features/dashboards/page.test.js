import { test } from "node:test";
import assert from "node:assert/strict";
import { afterJob, foldLabel } from "./page.js";

const out = (skipped) => ({
  hash: "#/dashboards/d2", dashboard: { id: "d2", title: "Sales" }, ...(skipped && { report: { skipped } }),
});

test("a finished job opens its dashboard only when no dashboard is open", () => {
  assert.deepEqual(afterJob(null, out()), { open: "#/dashboards/d2" });
  assert.deepEqual(afterJob("d1", out()), { ready: { id: "d2", title: "Sales", hash: "#/dashboards/d2" } });
});

test("a build that skipped a question waits on its report, unless another dashboard is open", () => {
  assert.equal(afterJob(null, out([{ question: "q" }])), null);
  assert.ok(afterJob("d1", out([{ question: "q" }])).ready);
});

test("the folded workspace column names the workspace and counts its dashboards", () => {
  assert.equal(foldLabel({ name: "General" }, 2), "General, 2 dashboards");
  assert.equal(foldLabel({ name: "Finance" }, 1), "Finance, 1 dashboard");
  assert.equal(foldLabel(undefined, 0), "Workspaces");
});
