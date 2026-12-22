import { test } from "node:test";
import assert from "node:assert/strict";
import { createDrafts } from "./draft.js";

function memoryStorage() {
  const items = {};
  return {
    getItem: (k) => (k in items ? items[k] : null),
    setItem: (k, v) => { items[k] = String(v); },
    removeItem: (k) => { delete items[k]; },
  };
}

test("a draft is kept per conversation and survives a reload of the page", () => {
  const storage = memoryStorage();
  createDrafts(storage).write("c1", "Which genre?");
  createDrafts(storage).write(null, "A new one");
  assert.equal(createDrafts(storage).read("c1"), "Which genre?");
  assert.equal(createDrafts(storage).read(null), "A new one");
  assert.equal(createDrafts(storage).read("c2"), "");
});

test("a new conversation takes the draft written before it existed", () => {
  const drafts = createDrafts(memoryStorage());
  drafts.write(null, "Which genre?");
  drafts.move(null, "c1");
  assert.equal(drafts.read("c1"), "Which genre?");
  assert.equal(drafts.read(null), "");
});

test("the stored turn clears the question it answered and leaves one typed since", () => {
  const drafts = createDrafts(memoryStorage());
  drafts.write("c1", "Which genre? ");
  drafts.sent("c1", "Which genre?");
  assert.equal(drafts.read("c1"), "");
  drafts.write("c1", "And by country?");
  drafts.sent("c1", "Which genre?");
  assert.equal(drafts.read("c1"), "And by country?");
});

test("blocked storage still keeps the draft while the page is open", () => {
  const refuse = () => { throw new Error("blocked"); };
  const drafts = createDrafts({ getItem: refuse, setItem: refuse, removeItem: refuse });
  drafts.write("c1", "Which genre?");
  assert.equal(drafts.read("c1"), "Which genre?");
});
