import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_PAGE, PAGES, createRouter, hashFor, indicatorTransform, navItems, pageFromHash, routeFromHash,
  swapView,
} from "./router.js";

// A window with just the two things the router touches: the hash and the
// hashchange event. `go` is what the browser does for a link, Back and
// Forward alike -- set the hash, then tell the page.
function fakeWindow(hash = "") {
  const handlers = [];
  return {
    location: { hash },
    addEventListener(type, fn) {
      if (type === "hashchange") handlers.push(fn);
    },
    removeEventListener(type, fn) {
      const at = handlers.indexOf(fn);
      if (at >= 0) handlers.splice(at, 1);
    },
    go(next) {
      this.location.hash = next;
      handlers.slice().forEach((fn) => fn());
    },
    listening: () => handlers.length,
  };
}

test("the empty forms open home, a deep link opens the page it names, an unknown route falls back to home", () => {
  for (const hash of ["", "#", "#/", "#/ "]) {
    assert.equal(pageFromHash(hash), "home", `${JSON.stringify(hash)} is not the default`);
  }
  assert.equal(pageFromHash(undefined), "home");
  assert.equal(pageFromHash("#/chat"), "chat");
  assert.equal(pageFromHash("#/chat/"), "chat");
  assert.equal(pageFromHash("#/settings"), "settings");
  assert.equal(pageFromHash("#/retrieval"), "retrieval");
  assert.equal(pageFromHash("#/pipeline"), "pipeline");
  // A trailing slash or a shouted hash is the same link.
  assert.equal(pageFromHash("#/settings/"), "settings");
  assert.equal(pageFromHash("#/Retrieval"), "retrieval");
  for (const hash of ["#/nope", "#/settings/extra", "#/index", "#//"]) {
    assert.equal(pageFromHash(hash), "home", `${hash} should fall back`);
  }
});

test("an old link to a place on the Ask page opens Chat", () => {
  // Before the home page, Ask was the default, and a bookmark carrying one of
  // its bare fragments (#run, #question, a station) landed on it. It still does.
  for (const hash of ["#run", "#question", "#pane-sql", "#index-rebuild"]) {
    assert.equal(pageFromHash(hash), "chat", `${hash} should open Chat`);
  }
});

test("back and forward move between pages", () => {
  const win = fakeWindow("#/");
  const router = createRouter(win);
  const seen = [];
  router.subscribe(({ page }) => seen.push(page));

  assert.equal(router.page(), "home");
  win.go("#/chat");
  win.go("#/settings");
  win.go("#/retrieval");
  // Back, then back again: the browser restores the earlier hash.
  win.go("#/settings");
  win.go("#/chat");
  // Forward.
  win.go("#/settings");

  assert.deepEqual(seen, ["chat", "settings", "retrieval", "settings", "chat", "settings"]);
  assert.equal(router.page(), "settings");
});

test("a deep link is the page the router starts on", () => {
  assert.equal(createRouter(fakeWindow("#/retrieval")).page(), "retrieval");
  assert.equal(createRouter(fakeWindow("#/nope")).page(), DEFAULT_PAGE);
  assert.equal(createRouter(fakeWindow("")).page(), DEFAULT_PAGE);
});

test("leaving stops listening, so a stale page hears nothing", () => {
  const win = fakeWindow("#/");
  const router = createRouter(win);
  const seen = [];
  const drop = router.subscribe(({ page }) => seen.push(page));

  drop();
  win.go("#/settings");
  assert.deepEqual(seen, []);

  router.stop();
  assert.equal(win.listening(), 0);
});

test("the nav names every page, marks the current one and says which are off", () => {
  const items = navItems("settings", { retrieval: true });

  assert.deepEqual(items.map((i) => i.id), PAGES.filter((p) => !p.stub).map((p) => p.id));
  assert.deepEqual(items.map((i) => i.href), ["#/", "#/chat", "#/pipeline", "#/settings", "#/retrieval", "#/dashboards", "#/connect", "#/knowledge", "#/approvals", "#/evals"]);
  assert.equal(items.filter((i) => i.current).length, 1);
  assert.equal(items.find((i) => i.id === "settings").current, true);
  // An off page keeps its place in the nav: it opens and says why.
  assert.equal(items.find((i) => i.id === "retrieval").off, true);
  assert.equal(items.find((i) => i.id === "settings").off, false);
  assert.equal(items.find((i) => i.id === "chat").off, false);
});

// ---------- route change motion ----------

test("a route change runs inside a view transition when the browser has one", () => {
  const calls = [];
  const doc = { startViewTransition: (update) => { calls.push("transition"); update(); return {}; } };

  swapView(doc, () => calls.push("update"), { reduce: false });

  assert.deepEqual(calls, ["transition", "update"]);
});

test("without view transitions, or with reduced motion, the swap is instant", () => {
  const calls = [];
  swapView({}, () => calls.push("plain"), { reduce: false });
  const doc = { startViewTransition: () => calls.push("transition") };
  swapView(doc, () => calls.push("reduced"), { reduce: true });

  assert.deepEqual(calls, ["plain", "reduced"]);
});

test("a transition that throws still swaps the page", () => {
  const calls = [];
  const doc = { startViewTransition: () => { throw new Error("InvalidStateError"); } };

  swapView(doc, () => calls.push("update"), { reduce: false });

  assert.deepEqual(calls, ["update"]);
});

test("the nav indicator sits under the current tab: moved and scaled, never resized", () => {
  const nav = { left: 100 };
  assert.equal(indicatorTransform({ left: 140, width: 72 }, nav), "translateX(40px) scaleX(72)");
  assert.equal(indicatorTransform(null, nav), null);
});

// Pages that start as stubs until they are built.
const STUB_PAGES = ["chat", "dashboards", "approvals", "evals", "trace"];
// Pages filled: real routes in the nav.
const FILLED = ["connect", "knowledge"];

// The pages that have shipped (chat, approvals, dashboards, evals); the rest stay stubs the nav does not list.
const SHIPPED = ["chat", "dashboards", "approvals", "evals"];

test("a badge shows beside a page only when its count is above zero", () => {
  const items = navItems("home", {}, { approvals: 3, chat: 0 });
  assert.equal(items.find((i) => i.id === "approvals").badge, 3);
  assert.equal(items.find((i) => i.id === "chat").badge, null);
  assert.equal(items.find((i) => i.id === "home").badge, null);
});

test("a route can carry one id: chat and dashboards optionally, a trace always", () => {
  assert.deepEqual(routeFromHash("#/chat"), { page: "chat", param: null });
  assert.deepEqual(routeFromHash("#/chat/"), { page: "chat", param: null });
  assert.deepEqual(routeFromHash("#/chat/c-12"), { page: "chat", param: "c-12" });
  assert.deepEqual(routeFromHash("#/Dashboards/Dash%201"), { page: "dashboards", param: "Dash 1" });
  assert.deepEqual(routeFromHash("#/trace/abc123"), { page: "trace", param: "abc123" });
  // An id is case-sensitive; only the page name is not.
  assert.equal(routeFromHash("#/trace/AbC").param, "AbC");
  // A trace without an id, an id on a page that takes none, or a second segment is no route.
  for (const hash of ["#/trace", "#/trace/", "#/settings/x", "#/chat/a/b", "#/chat/%E0%A4%A"]) {
    assert.deepEqual(routeFromHash(hash), { page: DEFAULT_PAGE, param: null }, hash);
  }
  assert.equal(pageFromHash("#/chat/c-12"), "chat");
  assert.equal(hashFor("chat"), "#/chat");
  assert.equal(hashFor("chat", "c 1"), "#/chat/c%201");
  assert.equal(hashFor("settings", "ignored"), "#/settings");
});

test("moving between two ids of one page is a change the router reports", () => {
  const win = fakeWindow("#/chat/a");
  const router = createRouter(win);
  const seen = [];
  router.subscribe((route) => seen.push(route));
  assert.deepEqual(router.route(), { page: "chat", param: "a" });
  win.go("#/chat/b");
  win.go("#/chat/b");
  win.go("#/chat");
  assert.deepEqual(seen, [{ page: "chat", param: "b" }, { page: "chat", param: null }]);
});
