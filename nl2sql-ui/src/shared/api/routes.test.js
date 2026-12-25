// Every server path a client file (src/api, shared/api, a feature's api.js) names must be a route of the API's
// committed OpenAPI contract, with the method it uses. A route renamed or removed in packages/api fails here, not in
// a browser.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";

const src = new URL("../../", import.meta.url);
const contract = JSON.parse(readFileSync(new URL("../../../../packages/api/openapi.json", import.meta.url), "utf8"));
const BASE = "/api/v1";

// [method, path] for each request("METHOD", "/path") and stream("/path", ...) in a source text. A stream is a GET with
// no body and a POST with one, so it names its method in a `// GET` or `// POST` comment on its line.
function callsIn(source) {
  const found = [];
  for (const m of source.matchAll(/\brequest\(\s*"([A-Z]+)"\s*,\s*([`"])([^`"]+)\2/g)) found.push([m[1], m[3]]);
  for (const m of source.matchAll(/\bstream\(\s*([`"])([^`"]+)\1[^\n]*\/\/\s*(GET|POST)\b/g)) found.push([m[3], m[2]]);
  for (const m of source.matchAll(/\bdownload\(\s*([`"])([^`"]+)/g)) found.push(["GET", m[2]]);
  return found.map(([method, path]) => [method, path.replace(/\$\{[^}]*\}/g, "{}").replace(/\?.*$/, "")]);
}

// An OpenAPI path with every {name} read as {}, to compare with a call's.
const contractPaths = new Map(
  Object.entries(contract.paths).map(([path, operations]) => [path.replace(/\{[^}]*\}/g, "{}"), operations]),
);

test("callsIn reads the calls a client file makes", () => {
  const source = [
    'request("GET", `/jobs/${id}`);',
    'request("POST", "/jobs/index", body);',
    "stream(`/jobs/${id}/events`, undefined, onEvent); // GET",
    'request("GET", `/dashboards?workspace=${w}`);',
    'download(`/results/${t}/${r}.csv`);',
  ].join("\n");
  assert.deepEqual(callsIn(source), [
    ["GET", "/jobs/{}"], ["POST", "/jobs/index"], ["GET", "/dashboards"], ["GET", "/jobs/{}/events"],
    ["GET", "/results/{}/{}.csv"],
  ]);
});

// Every request(, stream( or download( call in a source text, whether callsIn could read it or not.
const callCount = (source) => (source.match(/\b(request|stream|download)\(/g) || []).length;

test("callCount sees a call callsIn cannot read", () => {
  const source = 'request("GET", path);\nstream(`/a`, undefined, f);';
  assert.equal(callCount(source), 2);
  assert.equal(callsIn(source).length, 0);
});

const jsIn = (dir) => readdirSync(new URL(dir, src))
  .filter((f) => f.endsWith(".js") && !f.endsWith(".test.js") && f !== "http.js")
  .map((f) => `${dir}${f}`);
const featureClients = readdirSync(new URL("features/", src), { recursive: true })
  .map((f) => `features/${f.replaceAll("\\", "/")}`)
  .filter((f) => /^features\/[^/]+\/api\.js$/.test(f));
const clients = [...jsIn("api/"), ...jsIn("shared/api/"), ...featureClients];

for (const file of clients) {
  test(`${file}: every request( and stream( call is checked`, () => {
    const source = readFileSync(new URL(file, src), "utf8");
    assert.equal(
      callsIn(source).length, callCount(source),
      `${file} has a request( or stream( call with a non-literal path, or a stream( with no // GET or // POST comment`,
    );
  });
}

for (const file of clients) {
  for (const [method, path] of callsIn(readFileSync(new URL(file, src), "utf8"))) {
    test(`${file}: ${method} ${path} is a route of the API`, () => {
      const operations = contractPaths.get(`${BASE}${path}`);
      assert.ok(operations, `${BASE}${path} is not in packages/api/openapi.json`);
      assert.ok(operations[method.toLowerCase()], `${BASE}${path} has no ${method}`);
    });
  }
}
