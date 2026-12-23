// What the page does when a generate or build job ends. A reader who has a dashboard open is not moved: the new one is
// offered as a link. A build that skipped a question stays put so its report can be read.
export function afterJob(openId, { hash, dashboard, report }) {
  if (openId) return { ready: { id: dashboard.id, title: dashboard.title, hash } };
  return report && report.skipped && report.skipped.length ? null : { open: hash };
}

export const foldLabel = (workspace, count) =>
  (workspace ? `${workspace.name}, ${count} ${count === 1 ? "dashboard" : "dashboards"}` : "Workspaces");
