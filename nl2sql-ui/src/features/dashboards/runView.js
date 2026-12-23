// A saved answer whose plan the schema has outgrown comes back as an error result led by this code.
export const needsFixing = (result) =>
  Boolean(result && result.errors && result.errors[0] && result.errors[0].error_code === "TILE_NEEDS_FIXING");

// How a re-run is shown: its rows, or the reason there are none.
export function runView(result) {
  const first = (result.errors || [])[0];
  if (needsFixing(result)) {
    const base = "This answer needs fixing: the schema has changed since it was saved.";
    return { kind: "needs_fixing", message: first && first.message ? `${base} ${first.message}` : base };
  }
  if (result.status === "needs_approval") return { kind: "approval", approvalIds: (result.approvals_needed || []).map((a) => a.id) };
  if (["error", "failed", "stopped", "needs_clarification"].includes(result.status)) {
    return { kind: "error", message: (first && first.message) || result.final_answer || "The answer could not be run." };
  }
  return { kind: "rows" };
}

// The approvals a run again must carry: those the last run is waiting for, else none.
export function rerunApprovalIds(result) {
  const view = result ? runView(result) : null;
  return view && view.kind === "approval" ? view.approvalIds : undefined;
}
