// What the Ask page owes a visitor who has just arrived.
//
// The hosted demo answers live on the visitor's own key (`hostedKey.js`). A
// visitor without one is not locked out: the guided questions the server has
// recordings for (each datasource's `recorded` in `GET /meta`) replay a real earlier run, labelled as one,
// and any other question comes back as a replay miss that asks for a key. So
// the page says what is on offer above the question box and keeps every
// control open.
//
// Local mode is left alone. There a key is already configured, or replay mode
// answers from recordings, and an onboarding block in front of either would be
// in the way of someone who has nothing to do.

// The sentence the status pill carries while there is no key.
export const NO_KEY_REASON = "Add your API key under Settings to ask a question of your own.";

function held(apiKey) {
  return (apiKey && typeof apiKey === "object" ? Object.values(apiKey) : [apiKey])
    .filter((key) => (key || "").trim());
}

// True when the Ask page should show the first-run block: on the hosted demo,
// until a key is in this tab. Any one key ends it, since any one can answer.
export function needsKey(meta, apiKey) {
  return Boolean(meta && meta.mode === "hosted") && !held(apiKey).length;
}

// Every guided question the server has a recording for, across the datasources the caller may reach.
export function recordedQuestions(meta) {
  const sources = meta && Array.isArray(meta.datasources) ? meta.datasources : [];
  return sources.flatMap((d) => d.recorded || []);
}

// What a replay miss says (an error with the code `REPLAY_MISS`). Hosted, it points at Settings, where the key goes;
// elsewhere there is no tab-held key, so it only says where one can go.
export function missPrompt(error, meta) {
  if (!error || error.code !== "REPLAY_MISS") return null;
  const headline = "No recorded answer for this question.";
  if (meta && meta.mode === "hosted") {
    return {
      headline,
      body: "The demo answers its starter questions from recorded runs. Your own question needs a key.",
      action: { route: "#/settings", label: "Add your API key in Settings" },
    };
  }
  return { headline, body: "To ask it live, add an API key in Settings or in the project's .env.", action: null };
}

// The label a replayed answer carries, so nobody mistakes it for a live run. The replay provider reports no token
// usage and names every call with the model the recordings were made with (`recorded_with` in GET /meta), so a run
// whose every call is that and nothing else is a recorded one. The server adds no flag.
export function recordedBadge(result, recordedWith) {
  const calls = (result && result.usage && result.usage.calls) || [];
  const model = recordedWith && recordedWith.model;
  if (!model || !calls.length) return null;
  if (!calls.every((c) => c.model === model && c.usage_reported === false)) return null;
  return {
    label: "Recorded run",
    title: "Replayed from a recording of an earlier live run; not run just now. Token counts are placeholders.",
  };
}

// What the top bar's mode line says on the hosted demo: whose key answers and
// what the limits are.
//
// Empty until there is a key. The first-run block above the question box is
// already making that case in full, and the Settings form makes it again on
// its own page; a third copy in the top bar is noise. Once a key is in this
// tab the line has something of its own to say, so it comes back.
export function hostedNote(meta, apiKey) {
  const keys = held(apiKey);
  if (!meta || !keys.length) return "";
  const limits = meta.limits || {};
  const capped = limits.questions_per_minute
    ? ` Up to ${limits.questions_per_minute} questions a minute and ${limits.questions_per_session} a session.`
    : "";
  const kept = keys.length === 1 ? "the key" : `the ${keys.length} keys`;
  return `Questions run on ${kept} in this browser tab; ${keys.length === 1 ? "it is" : "each is"} sent with each question and stored nowhere.${capped} Replace or clear ${keys.length === 1 ? "it" : "them"}, or change the model each step uses, under`;
}
