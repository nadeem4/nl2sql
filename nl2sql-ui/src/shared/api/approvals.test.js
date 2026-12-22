// The bodies the approvals client sends, pinned to what the server reads (routes/approvals.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { denyApproval, grantApproval } from "./approvals.js";

let calls;
function fakeFetch() {
  calls = [];
  globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init.method, body: init.body ? JSON.parse(init.body) : undefined });
    return new Response("{}", { status: 200, headers: { "content-type": "application/json" } });
  };
}

test("a decision sends a reason only when there is one", async () => {
  fakeFetch();
  await denyApproval("ap-1");
  await denyApproval("ap-1", "too broad");
  await grantApproval("ap-1");
  assert.deepEqual(calls.map((c) => [c.url, c.body]), [
    ["/api/v1/approvals/ap-1/deny", {}],
    ["/api/v1/approvals/ap-1/deny", { reason: "too broad" }],
    ["/api/v1/approvals/ap-1/grant", {}],
  ]);
});
