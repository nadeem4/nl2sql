import React from "react";
import Chart from "../../shared/ui/outputs/Chart.jsx";
import { cellStyle, minWidth } from "./layout.js";
import { ageLabel, tileState } from "./tile.js";
import TileEdit from "./Edit.jsx";

// One chart of a dashboard: its title, the result as its status allows, and how old that result is. A chart that
// cannot be shown says why in a sentence, never a blank card. `edit` is Edit.jsx's set of actions, present only
// while the dashboard is being edited.
function Note({ state, busy, onRefresh, onRemove }) {
  return (
    <div className="dash-note" data-kind={state.kind} role={state.kind === "error" ? "alert" : undefined}>
      <p>{state.message}</p>
      {state.kind === "approval" && (
        <p className="dash-note-sub">Someone with the right role grants it in <a href="#/approvals">Approvals</a>, then run it again.</p>
      )}
      {state.kind === "approval" && (
        <button type="button" className="index-rebuild" disabled={busy} onClick={onRefresh}>Run again</button>
      )}
      {state.removable && onRemove && (
        <button type="button" className="index-rebuild" disabled={busy} onClick={onRemove}>Remove this chart</button>
      )}
      {state.kind === "pending" && (
        <button type="button" className="index-rebuild" disabled={busy} onClick={onRefresh}>Run now</button>
      )}
    </div>
  );
}

export default function Tile({ tile, run, results, place, half, busy, now, filtered, edit, onRefresh, onRemove }) {
  const state = tileState(run, { filtered });
  const age = run ? ageLabel(run.at, now) : "";
  const stamp = age && <span className="dash-age" title={run.at}>{busy ? "Refreshing" : [age, state.note].filter(Boolean).join(". ")}</span>;
  return (
    <section className="dash-tile" style={cellStyle(place)} data-narrow={half ? "half" : undefined} aria-label={tile.title}
      aria-busy={busy || undefined}>
      <h3>{tile.title}</h3>
      {edit && <TileEdit tile={tile} busy={busy} minWidth={minWidth(state.spec?.kind)} {...edit} />}
      {state.kind === "chart" ? <Chart key={state.spec.kind} spec={state.spec} results={results} compact foot={stamp} /> : (
        <>
          <Note state={state} busy={busy} onRefresh={onRefresh} onRemove={onRemove} />
          {stamp && <p className="chart-foot">{stamp}</p>}
        </>
      )}
    </section>
  );
}
