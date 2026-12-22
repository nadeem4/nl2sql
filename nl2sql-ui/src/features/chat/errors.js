// What the chat says when something fails: `{headline, body, action}`, `action` being `{label, route}` or null.
import { SETTINGS_ROUTE, describeFault } from "../../shared/lib/faults.js";
import { missPrompt } from "../../shared/lib/firstRun.js";

export function describe(e) {
  if (!e || !e.message) return "Something went wrong.";
  const text = [e.message, e.fix].filter(Boolean).join(" ");
  return e.requestId ? `${text} (request ${e.requestId})` : text;
}

const plain = (body, headline = null) => ({ headline, body, action: null });

// An error carrying the engine's code: a stored turn's, a step's or a `run.failed`.
export function faultOf(error, meta) {
  const miss = missPrompt(error, meta);
  if (miss) return miss;
  const fault = describeFault({ ...error, error_code: error.code });
  const keyed = /^(PROVIDER_|MISSING_LLM$)/.test(error.code);
  if (!keyed || fault.action || !meta || meta.mode !== "hosted") return fault;
  return { ...fault, action: { label: "Add a key in Settings", route: SETTINGS_ROUTE } };
}

// A call that threw.
export function thrownFault(e, meta) {
  if (e && e.status === 409) return plain("Another turn is still running in this conversation. Wait for it to finish.");
  if (e && /^(REPLAY_MISS$|MISSING_LLM$|PROVIDER_)/.test(e.code)) return faultOf(e, meta);
  return plain(describe(e));
}

export function endedFault(sent, inBox) {
  let next = "Try again.";
  if (sent.text) next = inBox ? "Your question is still in the box. Ask again." : "Ask the question above again.";
  return plain(next, "The connection ended before the answer arrived.");
}

const LOADS = [
  ["list", "Could not load your conversations."],
  ["conversation", "Could not load this conversation."],
  ["datasources", "Could not load the datasources."],
  ["tools", "Could not load the tool buttons."],
];

// One notice for the loads that failed, the most useful first; `failed` maps a load to its error.
export function loadFault(failed) {
  const found = LOADS.find(([name]) => failed[name]);
  return found ? plain(describe(failed[found[0]]), found[1]) : null;
}
