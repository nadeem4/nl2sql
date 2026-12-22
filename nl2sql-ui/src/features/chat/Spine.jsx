import React from "react";
import { liveStations, STATION_NODES } from "./spine.js";
import { secs } from "../../shared/lib/time.js";

const TITLES = { plan: "Plan", checks: "Checks", sql: "SQL", rows: "Rows", cost: "Cost & time" };

// The steps of the question that is running, lit as each one finishes.
export default function Spine({ spine, ended = false }) {
  const states = liveStations(spine, ended);
  const time = (id) => {
    if (states[id] === "busy") return "working";
    if (states[id] === "stopped") return "stopped";
    return states[id] === "done" ? secs(spine.timings[STATION_NODES[id]]) : "";
  };
  return (
    <ol className="chat-spine" aria-label="Progress of this turn">
      {Object.keys(TITLES).map((id) => (
        <li key={id} data-state={states[id]}>
          <span className="chat-dot" aria-hidden="true" />
          <span>{TITLES[id]}</span>
          <span className="chat-time">{time(id)}</span>
        </li>
      ))}
    </ol>
  );
}
