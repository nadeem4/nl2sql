// The approvals the caller can see and decide. Paths are relative to /api/v1.
import { request } from "./http.js";

const enc = encodeURIComponent;

export const listApprovals = (status) => request("GET", `/approvals?status=${enc(status)}`);
export const grantApproval = (id) => request("POST", `/approvals/${enc(id)}/grant`, {});
export const denyApproval = (id, reason) => request("POST", `/approvals/${enc(id)}/deny`, reason ? { reason } : {});
