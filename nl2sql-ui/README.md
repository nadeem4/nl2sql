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

| Folder | What is in it |
| --- | --- |
| `src/features/chat/` | Chat: its page, API client, turns, run spine, clarification, approval, feedback, the why and trace panels, CSS and sample responses. Other code imports only `index.js`. |
| `src/features/dashboards/` | Dashboards: its page, API client, workspaces, the builder, generate, schedule, filters, tiles, My answers, CSS and sample responses. Other code imports only `index.js`. |
| `src/features/approvals/` | Approvals: the queue page. Other code imports only `index.js`. |
| `src/features/connect/` | Connect: its page, API client, steps, schema form and CSS. Other code imports only `index.js`. |
| `src/features/knowledge/` | Knowledge: its page, API client, glossary, proposals, drift, CSS and sample responses. Other code imports only `index.js`. |
| `src/features/evals/` | Evals: its page, API client, report reading, CSS and sample responses. Other code imports only `index.js`. |
| `src/features/settings/` | Settings: its page, API client, the model choices it offers and sends, and CSS. Other code imports only `index.js`. |
| `src/features/home/` | Home: its page, the start screen, the page clips and CSS. Other code imports only `index.js`. |
| `src/features/pipeline/` | Pipeline: its page, the step rows and phases, and CSS. Other code imports only `index.js`. |
| `src/features/retrieval/` | Retrieval: its page, the search it sends and CSS. Other code imports only `index.js`. |
| `src/app/` | The app shell's own pieces: the header status line, the Trace route and its placeholder. No feature or shared file imports them. |
| `src/shared/` | What two or more places use: `api/` (`http.js`, Server-Sent Events, approvals, datasources, results, jobs, `/meta`, sample responses), `lib/` (pure helpers: hosted keys and models, the caller, provider names, guided questions, links, saving a file) and `ui/` (the SQL card, the retrieval record, job progress, `outputs/` for tables, charts, reports and diagrams, and the CSS for forms, cards, notes and skeletons). |
| `src/styles/` | The stylesheets of everything not in `features/` or `shared/`, and `index.css`, which lists every sheet in cascade order. |

Logic lives in plain `.js` files next to the `.jsx` that uses it, and most have a `*.test.js` beside them, so tests run under Node without a browser.

## Related

- [Web app](../docs/apps/web.md): what each page does, for users.
- [REST API](../docs/api/index.md): the routes the page calls.
- [Contributing](../CONTRIBUTING.md): how CI runs the web tests.
