import { test } from "node:test";
import assert from "node:assert/strict";
import { datasourceFor, keyAction, mayTakeFocus, startersToShow } from "./composer.js";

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

test("a conversation keeps its own datasource, whatever is picked", () => {
  const [chinook, support] = [{ id: "chinook" }, { id: "support" }];
  const sources = [chinook, support];
  assert.equal(datasourceFor(sources, null, null), chinook);
  assert.equal(datasourceFor(sources, null, "support"), support);
  assert.equal(datasourceFor(sources, { datasource_id: "support" }, "chinook"), support);
  assert.equal(datasourceFor(sources, { datasource_id: "gone" }, "chinook"), undefined);
});

test("the box takes focus from its own controls and the pressed button, not from another control", () => {
  const at = (patch) => ({ localName: "button", disabled: false, closest: () => null, ...patch });
  assert.equal(mayTakeFocus(at({ localName: "body" })), true);
  assert.equal(mayTakeFocus(at({ disabled: true })), true);
  assert.equal(mayTakeFocus(at({ closest: () => ({}) })), true);
  assert.equal(mayTakeFocus(at({})), false);
});
