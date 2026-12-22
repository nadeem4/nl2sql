// The chat page's calls: conversations and their turns, a turn's rating, correction and saved answer. Paths are
// relative to /api/v1.
import { request, stream } from "../../shared/api/http.js";

const enc = encodeURIComponent;

export const listConversations = (limit = 50) => request("GET", `/conversations?limit=${limit}`);
export const startConversation = (body = {}) => request("POST", "/conversations", body);
export const getConversation = (id) => request("GET", `/conversations/${enc(id)}`);
export const deleteConversation = (id) => request("DELETE", `/conversations/${enc(id)}`);
export const chatTools = () => request("GET", "/chat-tools");

// One turn, stored whole when it ends, as a stream. `body` is `{text, execute}` or `{choice, execute}`;
// `onEvent({event, data})` per frame, ending with `conversation.turn` or `run.failed`.
export const streamTurn = (id, body, onEvent, signal, onOpen) =>
  stream(`/conversations/${enc(id)}/turns/stream`, body, onEvent, signal, onOpen); // POST

// Re-run the turn that waited, now the approvals in `approval_ids` (request ids) are granted.
export const retryTurn = (id, approvalIds) => request("POST", `/conversations/${enc(id)}/retry`, { approval_ids: approvalIds });
export const runTool = (id, name, args) => request("POST", `/conversations/${enc(id)}/tools/${enc(name)}`, { args });

export const rate = (body) => request("POST", "/feedback", body);
export const correct = (body) => request("POST", "/feedback/correct", body);
export const getTrace = (traceId) => request("GET", `/traces/${enc(traceId)}`);

export const saveChoice = (body) => request("POST", "/knowledge/choices", body);

// `{trace_id, conversation_id, step: {turn?, step}, note?}` (answers.js `saveBody`). Answers a SaveReport.
export const saveAnswer = (body) => request("POST", "/answers", body);
