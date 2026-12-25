# nl2sql-ui

The source of the NL2SQL web app: React and Vite, plain JSX and plain CSS, with no router library, state library, component kit or TypeScript. This README is for people changing that code. To use the app, read [Web app](../docs/apps/web.md).

## How it is built and served

`npm run build` writes `index.html` and hashed chunks into `packages/api/src/nl2sql_api/web/static/` (see `vite.config.js`). That folder is not committed. `nl2sql-api` serves the build and the API wheel and image carry it, so users need no Node toolchain.

The page calls the REST API under `/api/v1` and nothing else, through `src/shared/api/http.js` (JSON and Server-Sent Events). Pages are hash routes (`#/chat`, `#/dashboards`, ...) defined in `src/shared/lib/router.js`.

## Commands

Run these in `nl2sql-ui/`:

```bash
npm ci          # install
npm run dev     # Vite dev server; it has no API proxy
npm run build   # build into the API package
npm test        # node --test "src/**/*.test.js"
```

The dev server serves the page only. To exercise the real API, run `npm run build` and start `nl2sql-api`, or run `nl2sql demo` from `nl2sql-cli[web]`, which starts it for you.

## Source layout

Each feature is one folder. `App.jsx` loads it through its `index.js`, and no feature imports another. `src/architecture.test.js` checks this; the rules and their limits are in [Invariants](../docs/how-it-works/invariants.md#features-are-layered-and-self-contained).

| Folder | What is in it |
| --- | --- |
| `src/features/chat/` | Chat: its page, API client, turns, run spine, clarification, approval, feedback, the why and trace panels, CSS and sample responses. |
| `src/features/dashboards/` | Dashboards: its page, API client, workspaces, the builder, generate, schedule, filters, tiles, My answers, CSS and sample responses. |
| `src/features/approvals/` | Approvals: the queue page. Its client is `src/shared/api/approvals.js`, which Chat uses too, and its list styles are in `src/features/chat/chat.css`. |
| `src/features/connect/` | Connect: its page, API client, steps, schema form and CSS. |
| `src/features/knowledge/` | Knowledge: its page, API client, glossary, proposals, drift, CSS and sample responses. |
| `src/features/evals/` | Evals: its page, API client, report reading, CSS and sample responses. |
| `src/features/settings/` | Settings: its page, API client, the model choices it offers and sends, and CSS. |
| `src/features/home/` | Home: its page, the start screen, the page clips and CSS. |
| `src/features/pipeline/` | Pipeline: its page, the step rows and phases, and CSS. |
| `src/features/retrieval/` | Retrieval: its page, the search it sends and CSS. |
| `src/app/` | The app shell's own pieces: the header status line, the Trace route and its placeholder. No feature or shared file imports them. |
| `src/shared/` | What two or more places use: `api/` (`http.js`, Server-Sent Events, approvals, datasources, results, jobs, `/meta`, sample responses), `lib/` (pure helpers: hosted keys and models, the caller, provider names, guided questions, links, saving a file) and `ui/` (the SQL card, the retrieval record, job progress, `outputs/` for tables, charts, reports and diagrams, and the CSS for forms, cards, notes and skeletons). |
| `src/styles/` | `index.css`, which lists every sheet in cascade order; `base.css` (tokens, buttons, page frame); `ask-run.css` (plan, checks and row tables); `responsive.css` (hover, narrow windows and touch for the shared pieces). |

Logic lives in plain `.js` files next to the `.jsx` that uses it, and most have a `*.test.js` beside them, so tests run under Node without a browser.

## Add a feature

1. Create `src/features/<name>/` with the page in `<Name>Page.jsx` and an `index.js` that holds `export { default } from "./<Name>Page.jsx";`.
2. Add the page to `PAGES` in `src/shared/lib/router.js` and load it in `src/App.jsx` through its `index.js`. A page listed in `LAZY_PAGES` gets a chunk of its own and receives `param` and `caller`.
3. Put its API calls in `api.js`, built on `request`, `stream` and `download` from `src/shared/api/http.js`. A client that two features use goes in `src/shared/api/`. `src/shared/api/routes.test.js` checks each call against `packages/api/openapi.json`; a `stream(` call names its method in a `// GET` or `// POST` comment on its line.
4. The page calls the client and hands its components data and callbacks. State and logic go in plain `.js` files, each with a `*.test.js` beside it.
5. Put its CSS in `<name>.css` and add an `@import` at the end of `src/styles/index.css`; a sheet that is not listed there is neither loaded nor tested. Between rules of equal specificity the later sheet wins, so keep the order of the lines already there, and put a shared sheet above every sheet that overrides it. The feature's `@media` rules go in its own sheet, because `responsive.css` comes before most features and cannot override them.

Sample responses are what the real API returns. They are in `src/features/<name>/fixtures/` or `src/shared/api/fixtures/`, and are never edited by hand. To add one, extend `build()` and `FOLDERS` in `packages/api/tests/test_web_fixtures.py`. To rewrite them all, run `python packages/api/tests/test_web_fixtures.py` from the repository root.

## Related

- [Web app](../docs/apps/web.md): what each page does, for users.
- [REST API](../docs/api/index.md): the routes the page calls.
- [Contributing](../CONTRIBUTING.md): how CI runs the web tests.
