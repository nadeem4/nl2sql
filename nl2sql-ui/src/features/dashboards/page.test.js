import { test } from "node:test";
import assert from "node:assert/strict";
import { afterFailure, afterJob, foldLabel, skippedNote } from "./page.js";

const out = (skipped) => ({
  hash: "#/dashboards/d2", dashboard: { id: "d2", title: "Sales" }, ...(skipped && { report: { skipped } }),
});

test("a finished job opens its dashboard only when no dashboard is open", () => {
  assert.deepEqual(afterJob(null, out()), { open: "#/dashboards/d2" });
  assert.deepEqual(afterJob("d1", out()), { ready: { id: "d2", title: "Sales", hash: "#/dashboards/d2", skipped: 0 } });
});

test("a build that skipped a question waits on its report, unless another dashboard is open", () => {
  assert.equal(afterJob(null, out([{ question: "q" }])), null);
  assert.equal(afterJob("d1", out([{ question: "q" }])).ready.skipped, 1);
  assert.equal(skippedNote(1), "1 question could not be answered; the reasons are in Build a dashboard, under New dashboard.");
  assert.equal(skippedNote(2), "2 questions could not be answered; the reasons are in Build a dashboard, under New dashboard.");
  assert.equal(skippedNote(0), "");
});

test("a failed job is told above the open dashboard, since its own panel is hidden there", () => {
  assert.deepEqual(afterFailure("d1", "Database is down."), { failed: "Database is down." });
  assert.equal(afterFailure(null, "Database is down."), null);
});

test("the folded workspace column names the workspace and counts its dashboards", () => {
  assert.equal(foldLabel({ name: "General" }, 2), "General, 2 dashboards");
  assert.equal(foldLabel({ name: "Finance" }, 1), "Finance, 1 dashboard");
  assert.equal(foldLabel(undefined, 0), "Workspaces");
});
