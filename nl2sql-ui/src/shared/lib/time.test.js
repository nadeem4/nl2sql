import { test } from "node:test";
import assert from "node:assert/strict";
import { secs } from "./time.js";

test("secs formats like the ledger", () => {
  assert.equal(secs(5.04), "5.04 s");
  assert.equal(secs(0.004), "4 ms");
  assert.equal(secs(0.0001), "<1 ms");
  assert.equal(secs(undefined), "-");
});
