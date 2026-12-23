import React, { useEffect, useState } from "react";
import { hashFor } from "../../shared/lib/router.js";
import { foldLabel } from "./page.js";

// The left column: workspaces, the saved dashboards of the chosen one, and the drafts waiting to be pinned. A
// workspace is deleted only when it is empty; the server says so otherwise and the page shows its sentence. On a
// narrow screen the lists fold into one line.
export default function Workspaces({ workspaces, selected, dashboards, drafts, currentId, onSelect, onCreate, onRename, onDelete, onChanged, onError }) {
  const [name, setName] = useState("");
  const [renaming, setRenaming] = useState(null);
  const [text, setText] = useState("");
  const current = workspaces.find((w) => w.id === selected);
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [currentId]);

  const act = async (fn) => {
    try {
      const id = await fn();
      await onChanged(id);
    } catch (e) {
      onError(e);
    }
  };
  const create = (e) => {
    e.preventDefault();
    if (!name.trim()) return;
    act(async () => { const w = await onCreate(name.trim()); setName(""); return w.id; });
  };
  const rename = (e) => {
    e.preventDefault();
    if (text.trim()) act(async () => { await onRename(renaming, text.trim()); return renaming; });
    setRenaming(null);
  };

  return (
    <nav className="dash-side" aria-label="Workspaces">
      <button type="button" className="dash-fold" aria-expanded={open} onClick={() => setOpen(!open)}>
        {foldLabel(current, dashboards.length)}
      </button>
      <a className="index-rebuild dash-new-link" href={hashFor("dashboards")}>New dashboard</a>
      <div className="dash-side-body" data-open={open || undefined}>
        <section>
          <h2 className="dash-h">Workspaces</h2>
          <ul className="dash-list">
            {workspaces.map((w) => (
              <li key={w.id}>
                {renaming === w.id ? (
                  <form onSubmit={rename} className="field">
                    <input className="dash-input" aria-label="Workspace name" autoFocus value={text} onChange={(e) => setText(e.target.value)} />
                    <button type="submit" className="inspect-close">Save</button>
                  </form>
                ) : (
                  <button type="button" className="dash-item" title={w.name} aria-current={w.id === selected || undefined} onClick={() => onSelect(w.id)}>
                    <span>{w.name}</span>
                  </button>
                )}
                {w.id === selected && renaming !== w.id && (
                  <div className="dash-row dash-manage-ws">
                    <button type="button" className="inspect-close" onClick={() => { setRenaming(w.id); setText(w.name); }}>Rename</button>
                    <button type="button" className="inspect-close dash-danger" disabled={dashboards.length > 0}
                      title={dashboards.length ? "Move or delete its dashboards first" : undefined}
                      onClick={() => act(() => onDelete(w.id))}>Delete</button>
                  </div>
                )}
              </li>
            ))}
          </ul>
          <form onSubmit={create} className="field dash-new">
            <input className="dash-input" aria-label="New workspace" placeholder="New workspace" value={name} onChange={(e) => setName(e.target.value)} />
            <button type="submit" className="index-rebuild" disabled={!name.trim()}>Add</button>
          </form>
        </section>

        <section>
          <h2 className="dash-h">{current ? `In ${current.name}` : "Dashboards"}</h2>
          {dashboards.length === 0 && <p className="page-note">No dashboards here yet.</p>}
          <ul className="dash-list">
            {dashboards.map((d) => (
              <li key={d.id}>
                <a className="dash-item" href={hashFor("dashboards", d.id)} title={d.title} aria-current={d.id === currentId ? "page" : undefined}>
                  <span>{d.title}</span><small>{d.tiles} {d.tiles === 1 ? "chart" : "charts"}</small>
                </a>
              </li>
            ))}
          </ul>
        </section>

        {drafts.length > 0 && (
          <section>
            <h2 className="dash-h">Drafts</h2>
            <ul className="dash-list">
              {drafts.map((d) => (
                <li key={d.id}>
                  <a className="dash-item" href={hashFor("dashboards", d.id)} title={d.title} aria-current={d.id === currentId ? "page" : undefined}>
                    <span>{d.title}</span><small>draft</small>
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </nav>
  );
}
