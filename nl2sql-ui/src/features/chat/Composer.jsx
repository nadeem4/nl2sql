import React from "react";
import { keyAction } from "./composer.js";

// The question box. Once a conversation exists its datasource is fixed, so the choice shows only before that.
export default function Composer({
  boxRef, busy, loading, canStop, waiting, fresh, datasources, chosen, onDatasource, text, onText, onSend, onStop,
}) {
  const submit = () => {
    const q = text.trim();
    if (q && !busy && !loading) onSend(q);
  };

  let button = <button type="button" className="chat-send" disabled={loading || !text.trim()} onClick={submit}>Ask</button>;
  if (canStop) button = <button type="button" className="chat-send" onClick={onStop}>{waiting ? "Cancel" : "Stop"}</button>;
  else if (busy) button = <button type="button" className="chat-send" disabled>Working</button>;

  return (
    <section className="chat-composer" aria-label="Ask">
      <label className="visually-hidden" htmlFor="chat-question">Your question</label>
      <textarea id="chat-question" ref={boxRef} rows={2} value={text}
        placeholder={(chosen && (chosen.sample_questions || [])[0]) || "Ask about your data"}
        onChange={(e) => onText(e.target.value)}
        onKeyDown={(e) => {
          if (keyAction(e.nativeEvent) !== "send") return;
          e.preventDefault();
          submit();
        }} />
      <div className="chat-composer-bar">
        {fresh && !loading && datasources.length > 1 && (
          <div className="chat-datasource">
            <label htmlFor="chat-datasource">Datasource</label>
            <select id="chat-datasource" value={chosen ? chosen.id : ""} onChange={(e) => onDatasource(e.target.value)}>
              {datasources.map((d) => <option key={d.id} value={d.id}>{d.id}</option>)}
            </select>
          </div>
        )}
        <div className="chat-composer-end">
          {waiting
            ? <span className="chat-hint">Your question stays in the box until it is answered.</span>
            : <span className="chat-hint chat-keys"><kbd>Enter</kbd> sends, <kbd>Shift</kbd> + <kbd>Enter</kbd> adds a line</span>}
          {button}
        </div>
      </div>
    </section>
  );
}
