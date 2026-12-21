import { test } from "node:test";
import assert from "node:assert/strict";
import { listAnswers, runAnswer } from "./answers.js";
import { fakeApi } from "../dashboards/fakeApi.js";

test("the list is the caller's, or one datasource's", async () => {
  const calls = fakeApi([]);
  await listAnswers();
  await listAnswers("pagila db");
  assert.deepEqual(calls.map((c) => [c.method, c.path]), [["GET", "/answers"], ["GET", "/answers?datasource_id=pagila%20db"]]);
});

test("a run carries the approvals only when there are some", async () => {
  const calls = fakeApi({ status: "success" });
  await runAnswer("a1");
  await runAnswer("a1", ["r1"]);
  assert.deepEqual(calls.map((c) => c.body), [undefined, { approval_ids: ["r1"] }]);
  assert.equal(calls[0].path, "/answers/a1/run");
});
