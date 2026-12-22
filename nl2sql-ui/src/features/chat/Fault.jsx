import React from "react";

// A failure as a sentence and a way forward (errors.js).
export default function Fault({ fault, onRetry, role = "alert" }) {
  return (
    <p className="fault chat-fault" role={role}>
      <span>{fault.headline && <b>{fault.headline} </b>}<span className="chat-why">{fault.body}</span></span>
      {fault.action && <a href={fault.action.route}>{fault.action.label}</a>}
      {onRetry && <button type="button" className="rate-btn" onClick={onRetry}>Retry</button>}
    </p>
  );
}
