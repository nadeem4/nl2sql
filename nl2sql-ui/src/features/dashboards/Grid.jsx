import React, { useMemo } from "react";
import Tile from "./Tile.jsx";
import { narrowHalves, order, placeTiles } from "./layout.js";

// The tiles on the four-column grid. On a narrow screen they flow in reading order instead (dashboards.css).
export default function Grid({ dashboard, runs, results, refreshing, editing, now, filtered, actions }) {
  const places = useMemo(() => placeTiles(dashboard.tiles), [dashboard.tiles]);
  const ordered = useMemo(() => order(dashboard.tiles), [dashboard.tiles]);
  const sequence = ordered.map((i) => i.id);
  const halves = narrowHalves(ordered, (id) => runs.get(id)?.chart?.kind);
  if (!dashboard.tiles.length) return <p className="page-note">This dashboard has no charts.</p>;
  const tiles = [...dashboard.tiles].sort((a, b) => sequence.indexOf(a.id) - sequence.indexOf(b.id));
  return (
    <div className="dash-grid">
      {tiles.map((tile, i) => (
        <Tile key={tile.id} tile={tile} run={runs.get(tile.id)} results={results} place={places.get(tile.id)} half={halves.has(tile.id)} now={now} filtered={filtered}
          busy={refreshing.has(tile.id)} onRefresh={() => actions.refreshTile(tile.id)}
          onRemove={() => actions.remove(tile.id)}
          edit={editing ? {
            first: i === 0, last: i === tiles.length - 1,
            onTitle: (title) => actions.title(tile.id, title),
            onChart: (chart) => actions.chart(tile.id, chart),
            onShift: (by) => actions.shift(tile.id, by),
            onSize: (dw, dh) => actions.size(tile.id, dw, dh),
            onRemove: () => actions.remove(tile.id),
          } : null} />
      ))}
    </div>
  );
}
