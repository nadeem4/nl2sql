import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { STEPS, facts, sampleQuestion } from "./home.js";

test("the plan is the model's; the checks and the SQL are code", () => {
  // The plan is the model's; the checks and the SQL are code. That is the
  // claim the whole page rests on, and it is what the Pipeline page says too.
  assert.equal(STEPS.find((s) => s.name === "Plan").kind, "model");
  assert.equal(STEPS.find((s) => s.name === "Check").kind, "code");
  assert.equal(STEPS.find((s) => s.name === "SQL").kind, "code");
});

const ds = (id, sample_questions, recorded = []) => ({ id, description: "", sample_questions, recorded });

test("the sample question is one a visitor with no key can replay", () => {
  const meta = { datasources: [ds("chinook", ["a", "b", "c"], ["b", "c"])] };
  assert.equal(sampleQuestion(meta), "b");
  // Nothing recorded: the first guided question, which asks for a key.
  assert.equal(sampleQuestion({ datasources: [ds("chinook", ["a", "b", "c"])] }), "a");
  assert.equal(sampleQuestion({ datasources: [ds("chinook", [])] }), null);
  assert.equal(sampleQuestion({}), null);
  assert.equal(sampleQuestion(null), null);
});

test("the sample question is found on the meta read after the demo is added, not on the empty one", () => {
  assert.equal(sampleQuestion({ datasources: [] }), null);
  assert.equal(sampleQuestion({ datasources: [ds("chinook", ["a"], ["a"])] }), "a");
});

test("the facts only promise what this server does", () => {
  const recorded = facts({ mode: "hosted", datasources: [ds("c", ["a"], ["a"])] });
  assert.deepEqual(recorded, ["No sign-in", "Sample databases included", "A key is only needed for your own questions"]);
  // Hosted with nothing recorded, every question needs a key: say that instead.
  assert.equal(facts({ mode: "hosted", datasources: [ds("c", ["a"])] })[2], "Bring your own API key; it stays in this tab");
  // A server whose models replay recordings answers the guided questions with no key too.
  const replaying = { mode: "demo", datasources: [ds("c", ["a"], ["a"])] };
  assert.equal(facts(replaying, { replaying: true })[2], "A key is only needed for your own questions");
  assert.equal(facts({ mode: "demo", datasources: [] }, { replaying: true })[2], "Add an API key to ask a question");
  assert.equal(facts({ mode: "your_data" })[2], "Runs on your machine, with your key");
  assert.deepEqual(facts(null).slice(0, 2), ["No sign-in", "Sample databases included"]);
});

test("no em dash anywhere in the home page's words", () => {
  const source = readFileSync(new URL("./home.js", import.meta.url), "utf8");
  assert.doesNotMatch(source, /[–—]/);
});
