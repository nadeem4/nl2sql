// What the home page says. The words live here, apart from the markup, so a
// test can hold each claim against what the playground really does: the plan
// is the model's, the checks and the SQL are code, a guided question replays
// without a key only when the server has a recording for it.

import { recordedQuestions } from "../../shared/lib/firstRun.js";
import { guidedGroups } from "../../shared/lib/questions.js";
import { DOCS } from "../../shared/lib/links.js";

// Clips are served by the playground itself (`/clips/<name>`, routes/web.py), not
// inlined into the page, so the bundle stays the size it was.
export const CLIP_ROOT = "/clips/";
export const REPO = "https://github.com/nadeem4/nl2sql";

export const HERO = {
  eyebrow: "Questions in, rows out",
  title: "Ask your database a question. See the plan before it becomes SQL.",
  lede:
    "NL2SQL turns a plain question into a typed query plan, checks it against your schema, and only then "
    + "writes SQL for your database. Every step is visible.",
  ctas: [
    { id: "try", label: "Try a sample question", kind: "primary" },
    { id: "key", label: "Use your own key", kind: "secondary", href: "#/settings" },
    { id: "how", label: "See how it works", kind: "link", target: "how" },
  ],
};

// A question's path, as the run page draws it: round marks for a step a model
// decides, square for code. Check is the gate the run page draws as a bar.
export const STEPS = [
  { name: "Question", what: "Picks the database and splits it up", kind: "model" },
  { name: "Plan", what: "Tables, joins, filters. Never SQL", kind: "model" },
  { name: "Check", what: "Against the schema and your role", kind: "code", gate: true },
  { name: "SQL", what: "Written from the plan, by code", kind: "code" },
  { name: "Rows", what: "Run read-only, then answered", kind: "code" },
];

export const FEATURES = [
  {
    id: "ask",
    page: "Chat",
    href: "#/chat",
    heading: "Ask, and get rows back",
    what: "Pick a guided question or type your own. The answer comes first, with why the engine chose it, "
      + "the plan, the SQL and the rows under it.",
    points: [
      "A question that needs a decision waits for an approval, or asks which meaning you want.",
      "Every run says what it cost, and the rows download as CSV.",
    ],
    caption: "Ask a guided question and read the answer",
  },
  {
    id: "pipeline",
    page: "Pipeline",
    href: "#/pipeline",
    heading: "Watch the plan become SQL",
    what: "Every step a question passes through, in order. Five are decided by a model and the rest by code, "
      + "and after a run each one shows its model, tokens and time.",
    points: [
      "The SQL is rendered from the checked plan by code, never written by the model.",
      "The Trace panel on a Chat answer opens any step's exact prompt and raw reply.",
    ],
    caption: "Every step of a run, and which ones call a model",
  },
  {
    id: "retrieval",
    page: "Retrieval",
    href: "#/retrieval",
    heading: "See what it looked up",
    what: "Search the index the engine searches, with the same local embedding model, and see which tables and "
      + "columns it would hand the planner.",
    points: [
      "No model is called, so no key is needed.",
      "Change k or lambda and the search runs again.",
    ],
    caption: "Search the index and see what MMR picks",
  },
];

export const MORE = [
  {
    label: "Run it on your machine",
    what: "Your own databases, no limits, and a key that never leaves your computer.",
    code: ['pip install "nl2sql-cli[web]"', "nl2sql demo"],
  },
  { label: "Read the docs", href: DOCS, what: "How the plan, the checks and the adapters fit together." },
  { label: "Source on GitHub", href: REPO, what: "The engine, the REST API and this playground." },
];

export function clipFor(id) {
  return {
    src: `${CLIP_ROOT}${id}.webm`,
    srcDark: `${CLIP_ROOT}${id}-dark.webm`,
    poster: `${CLIP_ROOT}${id}.jpg`,
    posterDark: `${CLIP_ROOT}${id}-dark.jpg`,
  };
}

// The question "Try a sample question" asks: the first guided question with a
// recorded answer, so it works with no key, else the first guided question.
export function sampleQuestion(meta) {
  const all = guidedGroups(meta).flatMap((group) => group.questions);
  if (!all.length) return null;
  const recorded = new Set(recordedQuestions(meta));
  return all.find((q) => recorded.has(q)) || all[0];
}

// `replaying`: every model step runs on recordings (pipeline.js `onReplay`).
function replays(meta, replaying) {
  if (!meta) return false;
  if (meta.mode === "hosted") return recordedQuestions(meta).length > 0;
  return Boolean(replaying) && recordedQuestions(meta).length > 0;
}

// The strip under the hero. The third fact is the one that depends on the
// server: it only says a key is optional where something answers without one.
export function facts(meta, { replaying = false } = {}) {
  const base = ["No sign-in", "Sample databases included"];
  if (!meta || replays(meta, replaying)) return [...base, "A key is only needed for your own questions"];
  if (meta.mode === "hosted") return [...base, "Bring your own API key; it stays in this tab"];
  if (replaying) return [...base, "Add an API key to ask a question"];
  return [...base, "Runs on your machine, with your key"];
}
