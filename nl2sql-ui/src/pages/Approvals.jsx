import React, { useCallback, useEffect, useState } from "react";
import { denyApproval, grantApproval, listApprovals } from "../shared/api/approvals.js";
import SqlCard from "../shared/ui/SqlCard.jsx";
import { planSections } from "../shared/lib/plan.js";
import { ownRequest } from "../shared/lib/approval.js";

// One request waiting for a decision: who asked, what the plan reads, the SQL it would run and why it stopped.
function Request({ record, busy, own, onGrant, onDeny }) {
  const r = record.request;
  const sections = planSections(r.plan);
  return (
    <li className="approval">
      <h3 className="approval-q">{r.question}</h3>
      <p className="page-note">Asked by {r.asker_user_id || "an anonymous caller"}{r.datasource_id ? ` on ${r.datasource_id}` : ""}. {r.reason}</p>
      {sections.length > 0 && (
        <dl className="plan">
          {sections.map((s) => (
            <div key={s.label} className="clause"><dt>{s.label}</dt><dd>{s.items.join("; ")}</dd></div>
          ))}
        </dl>
      )}
      {r.sql && <SqlCard sql={r.sql} plan={r.plan} />}
      {own
        ? <p className="page-note">You asked this. Someone with an approver role has to decide it.</p>
        : (
          <div className="clarify-actions">
            <button type="button" className="ask" disabled={busy} onClick={() => onGrant(record.id)}>Grant</button>
            <button type="button" className="rate-btn" disabled={busy} onClick={() => onDeny(record.id)}>Deny</button>
          </div>
        )}
    </li>
  );
}

// The pending approvals the caller may decide. A decision removes the request from the list.
// The server marks the caller's own requests (`own`); it still refuses a decision from anyone who may not make it.
export default function Approvals() {
  const [records, setRecords] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const load = useCallback(
    () => listApprovals("pending").then(setRecords).catch((e) => { setRecords([]); setError(e.message); }), []);
  useEffect(() => { load(); }, [load]);

  const decide = async (call, id) => {
    setBusy(true);
    setError(null);
    try {
      await call(id);
      await load();
    } catch (e) {
      setError(e.fix ? `${e.message} ${e.fix}` : e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="sheet approvals">
      {error && <p className="fault" role="alert">{error}</p>}
      {records && records.length === 0 && <p className="page-note">Nothing is waiting for approval.</p>}
      <ul className="approval-list">
        {(records || []).map((record) => (
          <Request key={record.id} record={record} busy={busy} own={ownRequest(record)}
            onGrant={(id) => decide(grantApproval, id)} onDeny={(id) => decide((i) => denyApproval(i), id)} />
        ))}
      </ul>
    </div>
  );
}
