import React, { useState } from "react";
import { startersToShow } from "./composer.js";

// What an empty conversation says: what to type, with the datasource's sample questions to start from.
export default function Starters({ questions, disabled, onAsk }) {
  const [expanded, setExpanded] = useState(false);
  const { shown, hidden } = startersToShow(questions, expanded);
  return (
    <div className="chat-empty">
      <p>Ask a question about the connected data in plain words.{questions.length > 0 && " These are a place to start."}</p>
      {questions.length > 0 && (
        <ul className="chat-starters" aria-label="Sample questions">
          {shown.map((q, i) => (
            // The button that revealed these is gone, so the first new one takes its focus.
            <li key={q}><button type="button" autoFocus={expanded && i === startersToShow(questions, false).shown.length} disabled={disabled} onClick={() => onAsk(q)}>{q}</button></li>
          ))}
          {hidden > 0 && (
            <li><button type="button" onClick={() => setExpanded(true)}>Show {hidden} more {hidden === 1 ? "question" : "questions"}</button></li>
          )}
        </ul>
      )}
    </div>
  );
}
