// The bodies the chat client sends, pinned to what the server reads (routes/conversations.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { retryTurn, runTool } from "./api.js";

let calls;
function fakeFetch() {
  calls = [];
  globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), method: init.method, body: init.body ? JSON.parse(init.body) : undefined });
    return new Response("{}", { status: 200, headers: { "content-type": "application/json" } });
  };
}

test("a retry names the granted requests", async () => {
  fakeFetch();
  await retryTurn("c1", ["ap-1"]);
  assert.deepEqual(calls[0], { url: "/api/v1/conversations/c1/retry", method: "POST", body: { approval_ids: ["ap-1"] } });
});

test("a tool call wraps its arguments", async () => {
  fakeFetch();
  await runTool("c1", "chart", { turn: 2, step: 1 });
  assert.deepEqual(calls[0], { url: "/api/v1/conversations/c1/tools/chart", method: "POST", body: { args: { turn: 2, step: 1 } } });
});
