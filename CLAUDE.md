# NL2SQL

A natural-language-to-SQL engine for developers: the model emits a typed plan and a
datasource adapter turns it into SQL. Ships as four PyPI packages (SDK, engine, REST
API, CLI), a web app inside the API package, and a hosted demo.

## Constraints

- Who uses it: no users yet; the owner, plus developers trying the PyPI packages and the hosted demo.
- Scale: one developer on a low-memory laptop; schemas tested up to Pagila size.
- Optimises for: answer accuracy first, then a working demo.
- Will not spend effort on: scale-only problems, the multi-project platform, demo-limit hardening.

## Check and release

Check command: pytest packages/nl2sql/tests/architecture -q && mkdocs build --strict
Check [docs/**, mkdocs.yml]: mkdocs build --strict
Check [nl2sql-ui/**]: npm --prefix nl2sql-ui test

Optional `Check [glob, glob]: command` lines run only that command when every changed file matches a glob. The check command is the fast local gate; the full unit suite runs in CI only (`test.yml`), never as a whole on the laptop. The suites CI runs are under [Checks](#checks).

Release targets:
- nl2sql-sdk: pypi, from packages/sdk, auto-release: no
- nl2sql-engine: pypi, from packages/nl2sql, auto-release: no
- nl2sql-api: pypi, from packages/api, auto-release: no
- nl2sql-cli: pypi, from nl2sql-cli, auto-release: no
- demo: hf-space (nadeem4nk/nl2sql-demo), from deploy/huggingface, auto-release: no

All five release together when the release-please PR merges; the steps are in `docs/contribute/releasing.md`, which wins over any generic release recipe.

## Commands

- Setup: `py -3.13 -m venv .venv`, then `.\.venv\Scripts\python.exe -m pip install -e packages/sdk -e "packages/nl2sql[postgres,duckdb]" -e packages/api -e "nl2sql-cli[web]"` and `.\.venv\Scripts\python.exe -m pip install --group dev` (`CONTRIBUTING.md`)
- Run: `nl2sql demo`

## Layout

- `packages/nl2sql/`: the engine, `import nl2sql`; start at `src/nl2sql/__init__.py` (facade); features are packages under `src/nl2sql/<feature>/` (`chat/` first), tests in `tests/`
- `packages/sdk/`: adapter SDK `nl2sql_sdk` (pydantic and stdlib only); start at `src/nl2sql_sdk/`
- `packages/api/`: FastAPI REST app `nl2sql_api`; start at `src/nl2sql_api/main.py`
- `nl2sql-cli/`: the `nl2sql` command; start at `src/nl2sql_cli/main.py`
- `nl2sql-ui/`: React/Vite web app, built into the API wheel; start at `src/main.jsx`, then `src/App.jsx`; features in `src/features/`, shared code in `src/shared/`
- `docs/`: MkDocs site, built with `--strict`; start at `docs/index.md` and the `mkdocs.yml` nav
- `benchmarks/`: recorded eval baselines (`plans/`, `retrieval/`, `tier2/`); start at `benchmarks/README.md`
- `packages/nl2sql/src/nl2sql/evaluation/suites/`: eval suite YAML; start at `suite.py`
- `testbed/`: real-database test bed; start at `docker-compose.yml`
- `scripts/`: dev and release tooling; start at `testbed.py`, `fresh_install_check.py`
- `examples/`: runnable SDK examples; start at `01_quickstart_sqlite.py`
- `deploy/`: Compose and Hugging Face Space configs; start at `compose/README.md`
- `.github/workflows/`: CI; start at `test.yml`

## Conventions

Hard rules, with the reason in one line each. The reasoning, the examples and the
enforcement points are in [`docs/how-it-works/invariants.md`](docs/how-it-works/invariants.md);
don't restate them here. Most of what follows is enforced by
`packages/nl2sql/tests/architecture/test_boundaries.py`, whose failure messages
name the rule.

## Package boundaries

- **The SDK core (`nl2sql_sdk`) imports only pydantic and the standard library.** Its optional extras may add more: `nl2sql_sdk.sqlalchemy` (the `sqlalchemy` extra) SQLAlchemy and sqlglot, `nl2sql_sdk.testing` (the `testing` extra) pytest and sqlglot; the core imports neither. The SDK is what a third-party adapter compiles against, so anything it imports, every adapter author inherits.
- **An adapter imports only the SDK, its driver, SQLAlchemy, sqlglot, pydantic and the standard library.** An adapter that imported the engine would close the circle and make the split meaningless.
- **Nothing outside `nl2sql/adapters/` (and the SDK's SQLAlchemy base) imports an adapter, SQLAlchemy or a database driver.** Adapters are reached through the `nl2sql.adapters` entry points and `DatasourceAdapter`, so a datasource this repo has never heard of works the same way.
- **The engine and the API never import the CLI (`nl2sql_cli`, the `nl2sql-cli` package at the repo root), and the engine has no `cli` package.** Knowledge an SDK or REST caller also needs belongs in the engine, not behind a command.
- **The CLI imports only the top-level `nl2sql` (and its own package), never `nl2sql_sdk` or `nl2sql_api`; it depends on `nl2sql-engine` and `textual`, and `nl2sql-api` only as its `web` extra.** No exception is left: what a command needs is a facade method or export.
- **The REST API, the CLI and the MCP server import only the top-level `nl2sql` facade, with no exceptions left, and none of them touches the runtime behind it (`engine._runtime`).** Whatever one of them needs is a facade method every caller can use.
- **The runtime never imports `nl2sql.evaluation` or `nl2sql.feedback` at module scope.** Both are opt-in tools; a lazy import inside a function is fine.
- **`import nl2sql` loads no vector store, database driver, `textual` or `opentelemetry`.** `__init__` exports through `__getattr__` and the facade imports the runtime in its constructor, so a caller that only needs a name pays nothing.
- **A provider's API-key environment variable is read in `nl2sql/llm/` only.** `PROVIDER_PRESETS` in `llm/registry.py` is the one table; everything else derives from it.
- **No process globals: nothing writes `os.environ`, and it is read only from the allow-list** (`READS_THE_ENVIRONMENT` in the boundary test). Config travels in the engine's `Config`, so two engines in one process share nothing; only the entry points load `.env`, through `load_env_file`.

## Architecture

How code is laid out. Each rule is enforced by `packages/nl2sql/tests/architecture/test_boundaries.py` (engine)
or `nl2sql-ui/src/architecture.test.js` (UI). Where the repo still breaks a rule, the test holds a named allow-list
that may only shrink; fix the entry when you touch the code, never add one.
[`docs/how-it-works/invariants.md`](docs/how-it-works/invariants.md) says which part of each rule is tested.

### Engine

1. **One package per feature: `nl2sql/<feature>/` owns its models, service, store and facade class.** A feature spread over folders cannot be changed or removed as one piece. (`FACADES_OUTSIDE_THEIR_FEATURE` lists the facades still in `nl2sql/api/`.)
2. **A feature that keeps state has a `store.py`; calls run facade, service, store; only a store calls the state layer (`.state.<method>`).** Rules in the service stay testable without storage, and a change of storage touches one file per feature. (`STATE_CALLS_OUTSIDE_STORES` lists the modules that still call it.)
3. **A feature imports another feature only through that feature's `__init__`.** An import of another feature's internals makes every internal rename a cross-feature change. (`DEEP_FEATURE_IMPORTS` lists the rest.)
4. **Shared code lives in a module named for what it is (`errors`, `events`, `ownership`), never `util`, `utils`, `helper`, `helpers` or `misc`, and only once a second feature uses it. No new files in `common/` or `services/`.** A grab-bag folder grows without an owner; the files there move out as they are touched. (`COMMON_AND_SERVICES_FILES` lists them.)
5. **Production code never imports `nl2sql.testing`.** Test doubles in the shipped engine blur what runs for users. (`TESTING_IMPORTS_IN_PRODUCTION` lists the three sites.)
6. **REST routes, CLI commands and MCP tools import only the top-level `nl2sql` and hold no logic: parse, one facade call, shape the answer.** Whatever a second caller would need is an engine method. Only the import half is machine-tested; the no-logic half is a review rule.

### UI

1. **`nl2sql-ui/src/features/<name>/` holds a feature's page, components, API client, state and CSS.** One folder is the whole feature, so it can be read, changed and tested alone. (`LEGACY_FOLDERS` names the feature of the code not yet moved.)
2. **`nl2sql-ui/src/shared/` holds what two or more features use. Shared never imports a feature, and a feature never imports another feature.** The dependency graph stays a tree, so no feature breaks another by changing. (`LEGACY_UI_IMPORTS` lists the pairs not yet fixed.)
3. **Only an API client calls the network (`shared/api` for http and sse); components take data and callbacks.** A component that fetches cannot be tested without a server. (`COMPONENTS_CALLING_A_CLIENT` lists the rest.)

Terms the tests use. A feature package, for engine rules 1 and 3, is one of `chat`, `clarify`, `approvals`, `dashboards`, `answers`, `charts`, `datasources`, `datasets`, `indexing`, `schema`, `knowledge`, `review`, `profiler`, `tracing`, `evaluation`, `policies`, `feedback`, `explain`; the test holds this list as `FEATURE_PACKAGES`, with `api` added so the facades not yet moved are checked too. A component, for UI rule 3, is a `.jsx` file that is not a page file (a page file is one `App.jsx`, the router, imports, or one that a `features/<name>/index.js` imported by `App.jsx` re-exports). A client is a module under `src/api/`, `src/shared/api/` or a feature's `api.js`.

## The plan, the adapter, and SQL

- **No dialect name and no dialect-specific SQL outside `nl2sql/adapters/`** — not in a prompt, not in an error message. The plan says *what*; the adapter says *how*.
- **`get_dialect()` returns a sqlglot dialect name** (`postgres`, `tsql`), not SQLAlchemy's. It is fed straight to `sqlglot.Dialect.get_or_raise`.
- **The model emits a typed plan, never SQL**, and never a function name outside `ALLOWED_FUNCTIONS` (`pipeline/nodes/ast_planner/functions.py`). `func_name` is model text that becomes the function's name in the query.
- **Validation before generation:** anything the generator can reject, the logical validator must reject first. The validator is the last node with a retry edge, so a check that lives only in the generator is a dead end rather than a retry.

## How to change things

- **TDD.** Write the failing test first; it is how a rule stops being a memo.
- **Update the docs in the same PR as the code.** A doc that lags is worse than no doc — see `CONTRIBUTING.md` and the seven rules in [`docs/contribute/docs-style.md`](docs/contribute/docs-style.md).
- **Design and planning documents never go in the repo.** Docs describe what is built, in the present tense. Code, tests and comments never cite doc sections, decision ids or plan rows; state the reason in a few words instead. `test_no_tracked_file_cites_a_design_doc_or_a_plan_id` (`packages/nl2sql/tests/architecture/test_boundaries.py`) fails on a design-doc name or a parenthesised id such as `(D15)` or `(K1)`.
- **Never read or edit `nl2sql-demo*/` or any `.env` file.** A folder made by `nl2sql demo` holds a real API key in the `.env` next to its `nl2sql.yaml`; `.gitignore` keeps it out of the repo and you keep it out of the transcript.
- **Never merge the release-please PR (#85).** Merging it releases all three packages; releasing is a deliberate act, described in `docs/contribute/releasing.md`.
- **Where we control the background, Mermaid diagrams are black and white** — an artifact, a Notion page, paper — and open with exactly this line, so the diagram reads the same in all three:

    ```
    %%{init: {'theme':'base','themeVariables':{'primaryColor':'#ffffff','primaryTextColor':'#000000','primaryBorderColor':'#000000','lineColor':'#000000'}}}%%
    ```

- **Where the reader picks the theme, force no colours at all** — the README and anything else GitHub renders, and the docs site, which has a dark palette. That line paints black lines and black label text onto a near-black canvas; the default theme follows the reader instead. Carry emphasis in shape and layout.

- **Never change gold data to make an eval run pass.** Add a reviewed `alt_sql` alternative instead: [`docs/evals/chinook-suite.md`](docs/evals/chinook-suite.md).

## Checks

```bash
pytest -m "not integration and not realdb" -q
nl2sql init --demo demo-ci   # the demo project: nl2sql.yaml, its section files and the sample databases
EMBEDDING_PROVIDER=local pytest -m "integration and not llm" -q
python testbed/passwords.py > testbed/.env   # once; the test bed has no default password
docker compose -f testbed/docker-compose.yml up -d --wait   # the real-database test bed
set -a; . testbed/.env; set +a; REALDB=compose pytest -m realdb -q
mkdocs build --strict
```

Integration tests skip loudly without the demo databases, and `realdb` tests
without the test bed, so a green run that skipped them proves nothing. CI's
`realdb` workflow sets `REALDB_REQUIRED=1`, which turns that skip into a failure.
