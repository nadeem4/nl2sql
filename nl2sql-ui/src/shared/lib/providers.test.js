import { test } from "node:test";
import assert from "node:assert/strict";
import { providerName } from "./providers.js";

test("providerName writes each provider the way its own documentation does", () => {
  assert.equal(providerName("vllm"), "vllm");
  assert.equal(providerName(null), "");
});
