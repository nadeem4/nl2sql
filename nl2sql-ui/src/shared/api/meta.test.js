import { test } from "node:test";
import assert from "node:assert/strict";
import { inspectIndex, startDemo } from "./meta.js";

test("a search and the demo job send their bodies", async () => {
  const seen = [];
  globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.fetch = async (url, init = {}) => {
    seen.push([init.method, String(url), init.body ? JSON.parse(init.body) : undefined]);
    return new Response("{}", { status: 200, headers: { "content-type": "application/json" } });
  };
  await inspectIndex({ query: "genre", k: 3 });
  await startDemo();
  assert.deepEqual(seen, [
    ["POST", "/api/v1/index/inspect", { query: "genre", k: 3 }],
    ["POST", "/api/v1/jobs/demo", {}],
  ]);
});
