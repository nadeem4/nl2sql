import { test } from "node:test";
import assert from "node:assert/strict";
import { keyAction, startersToShow } from "./composer.js";

test("Enter and Ctrl or Cmd with Enter send, Shift with Enter adds a line", () => {
  assert.equal(keyAction({ key: "Enter" }), "send");
  assert.equal(keyAction({ key: "Enter", ctrlKey: true }), "send");
  assert.equal(keyAction({ key: "Enter", metaKey: true }), "send");
  assert.equal(keyAction({ key: "Enter", shiftKey: true }), "newline");
  assert.equal(keyAction({ key: "a" }), null);
});

test("Enter that confirms an input method composition does nothing", () => {
  assert.equal(keyAction({ key: "Enter", isComposing: true }), null);
  assert.equal(keyAction({ key: "Enter", keyCode: 229 }), null);
});

test("four starters show, with a count of the rest, until they are expanded", () => {
  const questions = ["a", "b", "c", "d", "e", "f"];
  assert.deepEqual(startersToShow(questions, false), { shown: ["a", "b", "c", "d"], hidden: 2 });
  assert.deepEqual(startersToShow(questions, true), { shown: questions, hidden: 0 });
});
