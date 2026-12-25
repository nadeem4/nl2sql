// Pure helpers for the Retrieval inspector: a search as text, the inspector's
// options and its request. No React here, so `npm test` covers them with
// node's own test runner.

import { score, shortType } from "../../shared/lib/retrieval.js";

// Entry types present in a pool, with counts, for a one-line summary.
export function typeCounts(pool) {
  const counts = {};
  for (const e of pool || []) {
    const t = shortType(e.type);
    counts[t] = (counts[t] || 0) + 1;
  }
  return Object.entries(counts).map(([type, count]) => ({ type, count }));
}

// The search as fixed-width plain text, so two runs (before and after a
// chunking change) can be diffed line by line.
export function asText(search) {
  if (!search) return "";
  const head = [
    `query: ${search.query}`,
    `k ${search.k}  fetch_k ${search.fetch_k}  lambda ${search.lambda_mult}`,
  ];
  const f = search.filter || {};
  if (f.datasource_id || (f.types && f.types.length)) {
    head.push(`filter: ${[f.datasource_id, ...(f.types || []).map(shortType)].filter(Boolean).join(" ")}`);
  }
  const rows = (search.pool || []).map((e) => [
    String(e.rank).padStart(3),
    (e.picked ? `pick ${e.pick_order}` : "drop").padEnd(7),
    score(e.similarity).padStart(6),
    score(e.mmr_score).padStart(6),
    shortType(e.type).padEnd(10),
    e.label || e.id,
  ].join("  "));
  return [...head, "", "  #  result     sim     mmr  type        entry", ...rows].join("\n");
}

// The inspector's options: the server's defaults (GET /index/inspect) and the datasources `GET /meta` lists for the
// caller, which is who the search runs as.
export function retrievalOptions(defaults, meta) {
  const { types, ...knobs } = defaults;
  return {
    defaults: knobs,
    types,
    datasources: ((meta && meta.datasources) || []).map((d) => d.id),
  };
}

// The body of POST /index/inspect. There is no role: the search runs as the caller.
export function inspectBody({ query, k, lambda, types, datasource }) {
  return {
    query: query.trim(),
    k: Number(k),
    lambda_mult: Number(lambda),
    types,
    datasource_id: datasource || null,
  };
}
