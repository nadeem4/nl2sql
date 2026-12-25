import React, { useCallback, useEffect, useRef, useState } from "react";
import { saveFile } from "../../lib/saveFile.js";
import { chartModel, truncatedNote } from "./chart.js";
import { compactTakeaway, hasCompactActions, mergeFetched, needsRows } from "./output.js";
import { SampleRows } from "./RowsTable.jsx";

// A ChartSpec as an SVG card: the engine chose the kind and the encodings, chart.js places them, this draws them in
// the page's own tokens (outputs.css). It is sized to its container, so it redraws at a new width instead of
// scaling its text. A table spec, or the "Table" switch, shows the rows the chart was drawn from.

// A callback ref on the card, which stays mounted when the Table switch swaps the body, so the width is always tracked.
function useWidth() {
  const watch = useRef(null);
  const [width, setWidth] = useState(640);
  const ref = useCallback((el) => {
    if (watch.current) watch.current.disconnect();
    watch.current = null;
    if (!el || typeof ResizeObserver === "undefined") return;
    watch.current = new ResizeObserver(([entry]) => setWidth(Math.max(280, Math.round(entry.contentRect.width))));
    watch.current.observe(el);
  }, []);
  return [ref, width];
}

function Legend({ items }) {
  if (!items.length) return null;
  return (
    <ul className="chart-legend" aria-label="Series">
      {items.map((item) => <li key={item.name} className={`s${item.slot}`}><i aria-hidden="true" /><span>{item.name}</span></li>)}
    </ul>
  );
}

function Lines({ model }) {
  const { plot } = model;
  return (
    <svg className="chart-svg" viewBox={`0 0 ${model.width} ${model.height}`} aria-hidden="true">
      {model.yTicks.map((t) => (
        <g key={t.y}>
          <line className="chart-grid" x1={plot.x0} x2={plot.x1} y1={t.y} y2={t.y} />
          <text x={plot.x0 - 8} y={t.y} textAnchor="end" dominantBaseline="middle">{t.label}</text>
        </g>
      ))}
      <line className="chart-axis" x1={plot.x0} x2={plot.x1} y1={plot.y1} y2={plot.y1} />
      {model.xTicks.map((t) => (
        <text key={t.x} x={t.x} y={plot.y1 + 18} textAnchor="middle">{t.label}</text>
      ))}
      {model.lines.map((line) => (
        <g key={line.name} className={`s${line.slot}`}>
          <path className="chart-line" d={line.d} />
          {line.points.map((p, n) => (
            <circle key={n} className="chart-dot" cx={p.x} cy={p.y} r={4}>
              <title>{`${line.name}, ${p.label}: ${p.full}`}</title>
            </circle>
          ))}
        </g>
      ))}
    </svg>
  );
}

function Bars({ model }) {
  const { plot } = model;
  return (
    <svg className="chart-svg" viewBox={`0 0 ${model.width} ${model.height}`} aria-hidden="true">
      {model.ticks.map((t) => (
        <g key={t.x}>
          <line className="chart-grid" x1={t.x} x2={t.x} y1={plot.y0} y2={plot.y1} />
          <text x={t.x} y={plot.y1 + 18} textAnchor="middle">{t.label}</text>
        </g>
      ))}
      <line className="chart-axis" x1={model.zeroX} x2={model.zeroX} y1={plot.y0} y2={plot.y1} />
      {model.groups.map((group, row) => (
        <g key={row}>
          <text className="cat" x={plot.x0 - 8} y={group.bars[0].y + (group.bars.at(-1).y + group.bars.at(-1).h - group.bars[0].y) / 2}
            textAnchor="end" dominantBaseline="middle">
            {group.label}<title>{group.full}</title>
          </text>
          {group.bars.map((bar, k) => (
            <g key={k} className={`s${bar.slot}`}>
              <rect className="chart-bar" rx={4} x={bar.x} y={bar.y} width={bar.w} height={bar.h}>
                <title>{`${group.full}, ${bar.name}: ${bar.full}`}</title>
              </rect>
              <text className="val" x={bar.value < 0 ? bar.x - 6 : bar.x + bar.w + 6} y={bar.y + bar.h / 2}
                textAnchor={bar.value < 0 ? "end" : "start"} dominantBaseline="middle">{bar.text}</text>
            </g>
          ))}
        </g>
      ))}
    </svg>
  );
}

// A spec saved without its rows is fetched again by its result, then drawn; the card says so while it waits.
// `compact` is the form for a surface that titles the chart itself: the sentence goes above the drawing and the
// actions share one foot line with `foot`.
const cardClass = (compact) => (compact ? "art art-chart is-compact" : "art art-chart");

export default function Chart({ spec: given, results, compact = false, foot }) {
  const [fetched, setFetched] = useState(null);
  const [failure, setFailure] = useState(null);
  const refetch = needsRows(given);
  useEffect(() => {
    if (!refetch) return undefined;
    let cancelled = false;
    setFetched(null);
    setFailure(null);
    results.getChart(given.data.trace_id, given.data.result_id, given.kind)
      .then((fresh) => !cancelled && setFetched(mergeFetched(given, fresh)))
      .catch((e) => !cancelled && setFailure(e.message));
    return () => {
      cancelled = true;
    };
  }, [refetch, given.data && given.data.trace_id, given.data && given.data.result_id, given.kind]);
  if (refetch && !fetched) {
    return (
      <div className={cardClass(compact)}>
        {!compact && <div className="art-head"><span className="art-label">{given.title}</span></div>}
        {failure ? (
          <p className="output-error" role="alert">Could not load this chart. {failure}</p>
        ) : (
          <p className="mermaid-wait" aria-live="polite">Loading the chart</p>
        )}
        {compact && <div className="chart-foot">{foot}</div>}
      </div>
    );
  }
  return <ChartCard spec={refetch ? fetched : given} results={results} compact={compact} foot={foot} />;
}

function ChartCard({ spec, results, compact, foot }) {
  const [box, width] = useWidth();
  const [asTable, setAsTable] = useState(spec.kind === "table");
  const [error, setError] = useState(null);
  const model = asTable ? null : chartModel(spec, { width, compact });
  const note = truncatedNote(spec);
  const { trace_id: traceId, result_id: resultId } = spec.data;
  const label = [spec.title, spec.takeaway].filter(Boolean).join(". ");

  const exportVega = () => results.downloadVegaLite(traceId, resultId, spec.kind).then(saveFile).catch((e) => setError(e.message));

  const actions = (compact ? hasCompactActions(spec.kind) : spec.kind !== "table") && (
    <>
      <button type="button" className="inspect-close" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>
        {asTable ? "Chart" : "Table"}
      </button>
      <button type="button" className="inspect-close" onClick={exportVega}>{compact ? "Download" : "Download Vega-Lite"}</button>
    </>
  );
  const sentence = compact ? compactTakeaway(spec) : !asTable && spec.takeaway;
  const takeaway = sentence && <p className="chart-takeaway">{sentence}</p>;

  return (
    <div className={cardClass(compact)} ref={box}>
      {!compact && (
        <div className="art-head">
          <span className="art-label">{spec.title}</span>
          <span className="output-actions">{actions}</span>
        </div>
      )}
      {compact && takeaway}
      {model ? (
        <div className="chart-body" role="img" aria-label={label}>
          {model.kind === "big_number" && (
            <p className="chart-big"><strong title={compact ? model.full : undefined}>{model.text}</strong><span title={model.full}>{model.label}</span></p>
          )}
          {model.kind === "line" && <Lines model={model} />}
          {model.kind === "bar" && <Bars model={model} />}
          {model.legend && <Legend items={model.legend} />}
        </div>
      ) : (
        <SampleRows rows={{ columns: spec.data.columns, rows: spec.data.rows, total_rows: spec.data.rows.length }} />
      )}
      {!compact && takeaway}
      {note && <p className="rows-cut">{note}</p>}
      {error && <p className="rows-error" role="alert">Could not export the chart. {error}</p>}
      {compact ? (
        <div className="chart-foot">
          {foot}
          {actions && <span className="output-actions">{actions}</span>}
        </div>
      ) : (
        <div className="art-foot"><span className="chart-reason">{spec.reason}</span></div>
      )}
    </div>
  );
}
