import React, { useEffect, useRef, useState } from "react";
import { inspectIndex } from "../../shared/api/meta.js";
import { asText, inspectBody } from "./retrieval.js";
import { shortType } from "../../shared/lib/retrieval.js";
import { SearchTable } from "../../shared/ui/RetrievalRecord.jsx";

const TYPE_LABELS = { "schema.datasource": "Datasources", "schema.table": "Tables", "schema.column": "Columns",
  "schema.relationship": "Joins", "schema.metric": "Metrics" };

// The Retrieval inspector: any text against the live index, with the knobs the
// engine fixes (k, lambda, which entry types, which datasource) exposed. The
// embedder is local, so every search is free; after the first one, changing a
// knob searches again.
// `options` is `retrievalOptions(defaults, meta)` (retrieval.js); the search runs as the caller.
export default function RetrievalInspector({ options, error, question }) {
  const defaults = (options && options.defaults) || { k: 8, lambda_mult: 0.7, fetch_multiplier: 4 };
  const [query, setQuery] = useState(question || "");
  const [k, setK] = useState(defaults.k);
  const [lambda, setLambda] = useState(defaults.lambda_mult);
  const [types, setTypes] = useState(["schema.table", "schema.column"]);
  const [datasource, setDatasource] = useState("");
  const [result, setResult] = useState(null);
  const [fault, setFault] = useState(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const searched = useRef(false);

  const search = async () => {
    const text = query.trim();
    if (!text) return;
    setBusy(true);
    setFault(null);
    try {
      const reply = await inspectIndex(inspectBody({ query: text, k, lambda, types, datasource }));
      setResult(reply);
      setCopied(false);
      searched.current = true;
    } catch (err) {
      setFault(err.message);
    } finally {
      setBusy(false);
    }
  };

  // Once there is a result, each knob re-runs the search, shortly after the
  // last change so dragging lambda does not send a request per step.
  useEffect(() => {
    if (!searched.current) return undefined;
    const timer = setTimeout(search, 250);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [k, lambda, types, datasource]);

  if (error) return <p className="fault">The inspector could not be read: {error}</p>;
  if (!options) return <p className="quiet">Checking the index.</p>;
  if (!options.datasources.length) {
    return (
      <div className="settings-off" id="retrieval-unavailable">
        <h3>There is nothing here you can search yet</h3>
        <p>No datasource you can reach has been added. An administrator can try the demo on Home or connect a database.</p>
      </div>
    );
  }

  const toggleType = (t) => setTypes((now) => options.types.filter((x) => (x === t ? !now.includes(t) : now.includes(x))));
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(asText(result));
      setCopied(true);
    } catch {
      setFault("The browser did not allow copying. Select the table and copy it instead.");
    }
  };

  return (
    <div className="inspector">
      <form className="inspector-form" onSubmit={(e) => { e.preventDefault(); search(); }}>
        <label className="settings-label" htmlFor="retrieval-query">Text to embed</label>
        <div className="settings-row">
          <input id="retrieval-query" value={query} autoComplete="off" spellCheck={false}
            placeholder="Which genre sells the most tracks?" onChange={(e) => setQuery(e.target.value)} />
          <button id="retrieval-search" className="settings-save" type="submit" disabled={busy || !query.trim()}>
            {busy ? "Searching" : "Search"}
          </button>
        </div>
        <div className="knobs">
          <div className="knob">
            <label htmlFor="retrieval-k">Picks (k)</label>
            <input id="retrieval-k" type="number" min={1} max={50} value={k}
              onChange={(e) => setK(Math.max(1, Math.min(50, Number(e.target.value) || 1)))} />
            <span className="knob-help">pool {k * defaults.fetch_multiplier}</span>
          </div>
          <div className="knob knob-lambda">
            <label htmlFor="retrieval-lambda">Lambda <output htmlFor="retrieval-lambda">{Number(lambda).toFixed(2)}</output></label>
            <input id="retrieval-lambda" type="range" min={0} max={1} step={0.05} value={lambda}
              aria-describedby="retrieval-lambda-help" onChange={(e) => setLambda(Number(e.target.value))} />
            <span className="knob-help" id="retrieval-lambda-help">0 favours difference, 1 favours similarity. The engine uses {defaults.lambda_mult}.</span>
          </div>
          <div className="knob">
            <label htmlFor="retrieval-datasource">Datasource</label>
            <select id="retrieval-datasource" value={datasource} onChange={(e) => setDatasource(e.target.value)}>
              <option value="">All datasources</option>
              {(options.datasources || []).map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </div>
          <fieldset className="knob types">
            <legend>Entry types</legend>
            {options.types.map((t) => (
              <label className="check" key={t} htmlFor={`retrieval-type-${shortType(t)}`}>
                <input id={`retrieval-type-${shortType(t)}`} type="checkbox" checked={types.includes(t)} onChange={() => toggleType(t)} />
                {TYPE_LABELS[t] || shortType(t)}
              </label>
            ))}
            {types.length === 0 && <span className="knob-help">none ticked searches every type</span>}
          </fieldset>
        </div>
      </form>
      {fault && <p className="fault" id="retrieval-error">{fault}</p>}
      {result && (
        <div className="inspector-result" id="retrieval-result" aria-live="polite" aria-busy={busy}>
          <div className="inspector-result-head">
            <p className="search-line">Query embedded: <code className="query">{result.query}</code></p>
            <button id="retrieval-copy" type="button" className="inspect-close" onClick={copy} disabled={!result.pool.length}>
              {copied ? "Copied" : "Copy as text"}
            </button>
          </div>
          <SearchTable search={result} withText />
        </div>
      )}
    </div>
  );
}
