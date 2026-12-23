// What the page does when a generate or build job ends. A reader who has a dashboard open is not moved: the new one is
// offered as a link. A build that skipped a question stays put so its report can be read.
export function afterJob(openId, { hash, dashboard, report }) {
  const skipped = report && report.skipped ? report.skipped.length : 0;
  if (openId) return { ready: { id: dashboard.id, title: dashboard.title, hash, skipped } };
  return skipped ? null : { open: hash };
}

// The Generate and Build panels are hidden while a dashboard is open, so a failure is shown above it instead.
export const afterFailure = (openId, message) => (openId ? { failed: message } : null);

export const skippedNote = (n) =>
  (n ? `${n} ${n === 1 ? "question" : "questions"} could not be answered; the reasons are in Build a dashboard, under New dashboard.` : "");

export const foldLabel = (workspace, count) =>
  (workspace ? `${workspace.name}, ${count} ${count === 1 ? "dashboard" : "dashboards"}` : "Workspaces");
