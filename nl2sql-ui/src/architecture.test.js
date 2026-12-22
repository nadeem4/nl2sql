import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, join, posix, relative } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const RULES = "docs/how-it-works/invariants.md";
const SHELL = ["App.jsx", "main.jsx"];
const ASSET = /\.(css|json|svg|png|jpe?g|webp|woff2?)(\?.*)?$/;

// Which feature the code outside features/ and shared/ belongs to; a file entry wins over its folder.
const LEGACY_FOLDERS = {
  "chat": "chat",
  "api/chat.js": "chat",
  "components/Ledger.jsx": "chat",
  "components/NodeInspector.jsx": "chat",
  "components/run.js": "chat",
  "pages/Chat.jsx": "chat",
  "pages/faults.js": "chat",
  "dashboards": "dashboards",
  "answers": "dashboards",
  "api/answers.js": "dashboards",
  "api/dashboards.js": "dashboards",
  "pages/Dashboards.jsx": "dashboards",
  "pages/Approvals.jsx": "approvals",
  "connect": "connect",
  "api/connect.js": "connect",
  "pages/Connect.jsx": "connect",
  "evals": "evals",
  "api/evals.js": "evals",
  "pages/Evals.jsx": "evals",
  "knowledge": "knowledge",
  "api/knowledge.js": "knowledge",
  "pages/Knowledge.jsx": "knowledge",
  "api/settings.js": "settings",
  "pages/Settings.jsx": "settings",
  "pages/Clip.jsx": "home",
  "pages/Home.jsx": "home",
  "pages/StartScreen.jsx": "home",
  "pages/home.js": "home",
  "pages/questions.js": "home",
  "pages/startScreen.js": "home",
  "pages/Pipeline.jsx": "pipeline",
  "pages/pipeline.js": "pipeline",
  "pages/pipelinePhases.js": "pipeline",
  "pages/Retrieval.jsx": "retrieval",
  "pages/retrieval.js": "retrieval",
  "lib": "shared",
  "outputs": "shared",
  "router.js": "shared",
  "api/http.js": "shared",
  "api/sse.js": "shared",
  "api/jobs.js": "shared",
  "api/meta.js": "shared",
  "api/outputs.js": "shared",
  "components/JobProgress.jsx": "shared",
  "components/jobProgress.js": "shared",
  "components/SqlCard.jsx": "shared",
  "components/PageStub.jsx": "shared",
  "pages/firstRun.js": "shared",
  "pages/status.js": "app",
  "pages/Trace.jsx": "app",
};

const LEGACY_UI_IMPORTS = [
  "answers/MyAnswers.jsx -> chat/answers.js",
  "chat/Feedback.jsx -> api/answers.js",
  "components/NodeInspector.jsx -> pages/Retrieval.jsx",
  "components/SqlCard.jsx -> components/run.js",
  "dashboards/Builder.jsx -> api/chat.js",
  "dashboards/Builder.jsx -> chat/answers.js",
  "dashboards/Generate.jsx -> api/chat.js",
  "lib/runState.js -> components/run.js",
  "lib/runState.js -> chat/spine.js",
  "pages/Approvals.jsx -> api/chat.js",
  "pages/Approvals.jsx -> chat/approval.js",
  "pages/Knowledge.jsx -> api/connect.js",
  "pages/Pipeline.jsx -> pages/home.js",
  "pages/startScreen.js -> dashboards/generate.js",
];

const COMPONENTS_CALLING_A_CLIENT = [
  "answers/MyAnswers.jsx",
  "chat/Approval.jsx",
  "chat/Clarify.jsx",
  "chat/Feedback.jsx",
  "chat/TracePanel.jsx",
  "dashboards/Builder.jsx",
  "dashboards/Filters.jsx",
  "dashboards/Generate.jsx",
  "dashboards/Workspaces.jsx",
  "knowledge/Drift.jsx",
  "knowledge/Proposals.jsx",
  "outputs/Chart.jsx",
  "outputs/Report.jsx",
  "outputs/RowsTable.jsx",
  "pages/StartScreen.jsx",
];

const files = readdirSync(SRC, { recursive: true, withFileTypes: true })
  .filter((entry) => entry.isFile() && /\.jsx?$/.test(entry.name) && !entry.name.endsWith(".test.js"))
  .map((entry) => relative(SRC, join(entry.parentPath, entry.name)).replaceAll("\\", "/"));

const source = new Map(files.map((file) => [file, readFileSync(join(SRC, file), "utf-8")]));

function targets(file, pattern) {
  return [...source.get(file).matchAll(pattern)].map((match) => posix.join(posix.dirname(file), match[1]));
}

const imports = (file) => targets(file, /(?:\bfrom\s*|\bimport\s*\(?\s*)["'](\.[^"']+)["']/g);
const reExports = (file) => targets(file, /\bexport\s*(?:\*(?:\s*as\s+\w+)?|\{[^}]*\})\s*from\s*["'](\.[^"']+)["']/g);

function homeOf(file) {
  const [top, name] = file.split("/");
  if (top === "features") return name;
  if (top === "shared") return "shared";
  if (SHELL.includes(file)) return "app";
  return LEGACY_FOLDERS[file] ?? LEGACY_FOLDERS[top];
}

const isClient = (file) => /^(api\/|shared\/api\/|features\/[^/]+\/api\.js$)/.test(file);
const routed = imports("App.jsx");
const featureIndexes = routed.filter((file) => /^features\/[^/]+\/index\.js$/.test(file) && source.has(file));
const pages = new Set([...routed, ...featureIndexes.flatMap(reExports)]);

function onlyShrinks(rule, found, allowed) {
  const broke = found.filter((item) => !allowed.includes(item));
  assert.deepEqual(broke, [], `${rule}\nThe rule is written down in ${RULES}.\nBroken by:\n  ${broke.join("\n  ")}`);
  const fixed = allowed.filter((item) => !found.includes(item));
  assert.deepEqual(fixed, [], `${rule}\nNo longer broken, so remove from the list:\n  ${fixed.join("\n  ")}`);
}

test("a feature's code lives in features/<name>/ or shared/", () => {
  const rule = "UI rule 1: a feature's page, components, API client, state and CSS live in features/<name>/.";
  const homeless = files.filter((file) => !homeOf(file));
  assert.deepEqual(homeless, [], `${rule}\nPut new code in features/<name>/ or shared/:\n  ${homeless.join("\n  ")}`);
  const gone = Object.keys(LEGACY_FOLDERS).filter((entry) => !existsSync(join(SRC, entry)));
  assert.deepEqual(gone, [], `${rule}\nGone, so remove from LEGACY_FOLDERS:\n  ${gone.join("\n  ")}`);
});

test("shared/ imports no feature and a feature imports no other feature", () => {
  const unresolved = files.flatMap((file) => imports(file)
    .filter((target) => !source.has(target) && !ASSET.test(target))
    .map((target) => `${file} -> ${target}`));
  assert.deepEqual(unresolved, [], "UI rule 2 is checked on resolved files: import a module by its file name, "
    + `with its extension.\n  ${unresolved.join("\n  ")}`);
  const found = files.flatMap((file) => {
    const from = homeOf(file);
    return imports(file)
      .filter((target) => from !== "app" && ![from, "shared", "app", undefined].includes(homeOf(target)))
      .map((target) => `${file} -> ${target}`);
  });
  onlyShrinks("UI rule 2: shared never imports a feature, and a feature never imports another feature.",
    [...new Set(found)], LEGACY_UI_IMPORTS);
});

test("only an API client calls the network", () => {
  const found = files.filter((file) => !isClient(file) && (
    /\bfetch\s*\(/.test(source.get(file))
    || (file.endsWith(".jsx") && !SHELL.includes(file) && !pages.has(file) && imports(file).some(isClient))
  ));
  onlyShrinks("UI rule 3: only an API client calls the network; components take data and callbacks.",
    found, COMPONENTS_CALLING_A_CLIENT);
});
