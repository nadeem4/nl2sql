import { test } from "node:test";
import assert from "node:assert/strict";
import { asText, inspectBody, retrievalOptions, typeCounts } from "./retrieval.js";

const entry = (rank, label, similarity, pick_order = null, extra = {}) => ({
  rank, id: `schema.table:${label}:v1`, label, type: "schema.table", similarity,
  picked: pick_order !== null, pick_order, mmr_score: pick_order ? similarity : null, ...extra,
});

const search = {
  search: "tables",
  query: "Which genre sells the most tracks?",
  k: 2, fetch_k: 8, lambda_mult: 0.7,
  filter: { datasource_id: "chinook", types: ["schema.table", "schema.metric"] },
  pool: [entry(1, "Genre", 0.61, 1), entry(2, "Track", 0.58), entry(3, "InvoiceLine", 0.44, 2)],
  picks: ["schema.table:Genre:v1", "schema.table:InvoiceLine:v1"],
  dropped: ["schema.table:Track:v1"],
};

test("type counts summarise a mixed pool", () => {
  assert.deepEqual(typeCounts([{ type: "schema.table" }, { type: "schema.column" }, { type: "schema.table" }]),
    [{ type: "table", count: 2 }, { type: "column", count: 1 }]);
});

test("the text form is one fixed-width line per entry, for diffing", () => {
  const text = asText(search).split("\n");
  assert.equal(text[0], "query: Which genre sells the most tracks?");
  assert.equal(text[2], "filter: chinook table metric");
  assert.equal(text[5], "  1  pick 1    0.610   0.610  table       Genre");
  assert.equal(text[6], "  2  drop      0.580       -  table       Track");
});

// --- the inspector's options and request (GET and POST /index/inspect) ---------

test("the options are the server's defaults plus the datasources the caller may reach", () => {
  const defaults = { k: 8, lambda_mult: 0.7, fetch_multiplier: 4, types: ["schema.table", "schema.column"] };
  const meta = { datasources: [{ id: "chinook" }, { id: "support" }] };
  assert.deepEqual(retrievalOptions(defaults, meta), {
    defaults: { k: 8, lambda_mult: 0.7, fetch_multiplier: 4 },
    types: ["schema.table", "schema.column"],
    datasources: ["chinook", "support"],
  });
  assert.deepEqual(retrievalOptions(defaults, null).datasources, []);
});

test("the request names only what the page set, and asks as the caller (no role)", () => {
  assert.deepEqual(inspectBody({ query: " genre ", k: "5", lambda: 0.5, types: ["schema.table"], datasource: "chinook" }),
    { query: "genre", k: 5, lambda_mult: 0.5, types: ["schema.table"], datasource_id: "chinook" });
  assert.deepEqual(inspectBody({ query: "x", k: 8, lambda: 0.7, types: [], datasource: "" }),
    { query: "x", k: 8, lambda_mult: 0.7, types: [], datasource_id: null });
});
