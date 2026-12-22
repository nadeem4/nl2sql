import React from "react";
import { minMaxShares } from "../lib/artifacts.js";
import { mmrLine, passedOver, picksInOrder, score, searchTitle, shortType } from "../lib/retrieval.js";

// What a vector search saw and how MMR chose: the pool nearest first, the
// picks marked in the accent (as the Database marks the tables a plan reads),
// the dropped entries quiet. The same table serves a run's trace (Debug) and
// the Retrieval inspector.

// The bar places a similarity within this pool's own range, nearest full and
// farthest empty: raw cosines bunch together, so against 0..1 every bar looked
// the same length.
function Similarity({ value, withheld, share }) {
  if (withheld) return <span className="quiet" title={withheld}>withheld</span>;
  return (
    <span className="simcell">
      <span className="bar" aria-hidden="true">{share !== null && <i style={{ "--share": share }} />}</span>
      <span>{score(value)}</span>
    </span>
  );
}

// An ordered row of mono chips: MMR's picks, or the entries it passed over.
function Chips({ entries, label, picks }) {
  return (
    <ol className={picks ? "chips picks" : "chips"} aria-label={label}>
      {entries.map((e) => <li key={e.id}><code>{e.label || e.id}</code></li>)}
    </ol>
  );
}

export function SearchTable({ search, withText }) {
  const pool = search.pool || [];
  const skipped = passedOver(search);
  const picks = picksInOrder(search);
  const shares = minMaxShares(pool.map((e) => (e.withheld ? null : e.similarity)));
  return (
    <div className="search">
      <p className="search-line">{mmrLine(search)}</p>
      {picks.length > 0 && (
        <div className="chip-line">
          <span className="chip-label">Picks in order</span>
          <Chips entries={picks} label="Picks in order" picks />
        </div>
      )}
      {picks.length > 0 && skipped.length > 0 && (
        <div className="chip-line">
          <span className="chip-label">
            Passed over, although closer to the query, because {skipped.length === 1 ? "it repeats" : "each repeats"} an earlier pick
          </span>
          <Chips entries={skipped} label="Passed over" />
        </div>
      )}
      {pool.length > 0 && (
        <div className="table-scroll pool-wrap" tabIndex={0} role="region" aria-label={`${searchTitle(search)} pool`}>
          <table className="grid pool">
            <thead>
              <tr>
                <th scope="col" className="num">#</th>
                <th scope="col">Entry</th>
                <th scope="col">Type</th>
                <th scope="col" className="num" title="Cosine similarity to the query">Similarity</th>
                <th scope="col">MMR</th>
                <th scope="col" className="num" title="The MMR score each pick won with">Score</th>
                <th scope="col" className="num" title="Similarity to the closest earlier pick">Overlap</th>
              </tr>
            </thead>
            <tbody>
              {pool.map((e, i) => (
                <tr key={e.id} data-picked={e.picked || undefined}>
                  <td className="num">{e.rank}</td>
                  <th scope="row" className="entry">
                    <span className="entry-name" title={e.id}>{e.label || e.id}</span>
                    {withText && e.text && <span className="entry-text" title={e.text}>{e.text}</span>}
                  </th>
                  <td className="entry-type">{shortType(e.type)}</td>
                  <td className="num sim-col"><Similarity value={e.similarity} withheld={e.withheld} share={shares[i]} /></td>
                  <td className="pick">{e.picked ? `pick ${e.pick_order}` : "dropped"}</td>
                  <td className="num">{e.picked ? score(e.mmr_score) : ""}</td>
                  <td className="num">{e.picked && e.pick_order > 1 ? score(e.redundancy) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function FinalTables({ tables }) {
  if (!tables || !tables.length) return null;
  return (
    <p className="search-line">
      Sent to the planner: {tables.map((t, i) => (
        <React.Fragment key={t.table}>
          {i > 0 && ", "}
          <code>{t.table}</code>
          <span className="quiet"> ({t.columns.length} {t.columns.length === 1 ? "column" : "columns"})</span>
        </React.Fragment>
      ))}.
    </p>
  );
}

// A node's retrieval record from the run trace (datasource resolver, schema retriever).
export function RetrievalRecord({ retrieval }) {
  if (!retrieval) return null;
  const searches = retrieval.searches || [];
  return (
    <section className="retrieval-record" aria-label="Retrieval">
      <h5>Retrieval</h5>
      {retrieval.skipped ? (
        <p className="search-line">No vector search ran. {retrieval.reason}</p>
      ) : (
        <p className="search-line">
          Query embedded: <code className="query">{retrieval.query}</code>
        </p>
      )}
      {!retrieval.skipped && !searches.length && <p className="search-line">The search did not run to completion; see the errors above.</p>}
      {searches.map((s, i) => (
        <div className="search-block" key={i}>
          <h6>{searchTitle(s)}</h6>
          <SearchTable search={s} />
        </div>
      ))}
      <FinalTables tables={retrieval.tables} />
    </section>
  );
}
