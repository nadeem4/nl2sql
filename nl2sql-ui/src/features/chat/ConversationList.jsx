import React, { useState } from "react";
import { hashFor } from "../../shared/lib/router.js";

// The caller's conversations. Delete asks in place before it deletes.
export default function ConversationList({ list, currentId, failed, onDelete }) {
  const [asked, setAsked] = useState(null);
  const [kept, setKept] = useState(null);
  return (
    <aside className="chat-list" aria-label="Conversations">
      <a className="chat-btn chat-new" href={hashFor("chat")}>New conversation</a>
      <ul>
        {list.map((c) => (
          <li key={c.id} className="chat-list-item">
            <a href={hashFor("chat", c.id)} aria-current={currentId === c.id ? "page" : undefined}><span>{c.title || "Untitled"}</span></a>
            {asked === c.id ? (
              <span className="chat-confirm" role="group" aria-label="Delete this conversation?">
                <span>Delete this conversation?</span>
                <button type="button" className="chat-btn chat-danger" onClick={() => onDelete(c.id)}>Delete</button>
                <button type="button" className="chat-btn" autoFocus onClick={() => { setAsked(null); setKept(c.id); }}>Keep</button>
              </span>
            ) : (
              <button type="button" className="chat-btn chat-quiet chat-delete" autoFocus={kept === c.id}
                aria-label={`Delete ${c.title || "this conversation"}`} onClick={() => setAsked(c.id)}>Delete</button>
            )}
          </li>
        ))}
      </ul>
      {list.length === 0 && !failed && <p className="page-note">Your conversations will be listed here.</p>}
    </aside>
  );
}
