# Testing Architecture

Tests are organized by scope and live under `packages/**/tests`. The core engine has unit, integration, and end-to-end tests.

## Test layout

```text
packages/nl2sql/tests/
  unit/             # Node-level tests, registries, stores
  integration/      # Pipeline components with real data
  e2e/              # End-to-end flows
  cli/              # CLI command tests
  adapters/         # Cross-dialect adapter contract tests
  sqlalchemy_base/  # tests of the SDK's SQLAlchemy base (nl2sql_sdk.sqlalchemy)
  realdb/           # Against real PostgreSQL, MySQL and SQL Server (the test bed)
packages/api/tests/ # FastAPI route and service tests (stubbed engine)
```

`pytest.ini` is the single source of truth for pytest configuration - test
paths, markers, and `addopts`. Do not add a `[tool.pytest.ini_options]` table
to `pyproject.toml`: pytest reads only one config file, and `pytest.ini` wins,
so such a table is silently ignored. Dev/test tooling lives in the root
`pyproject.toml` under `[dependency-groups] dev` (`pip install --group dev`).

## Markers and what CI runs

Three independent things can make a test unrunnable in the fast job, so they
are three markers. A test may carry more than one.

| Marker | Means | Provided by |
| --- | --- | --- |
| `integration` | Needs external resources: the demo's SQLite databases - vendored Chinook and the generated `support` and `webanalytics`, read from the installed package (read from the demo project `nl2sql init --demo` writes) - or the downloaded ONNX embedding model. | The package; `tests/e2e` writes its own project with `nl2sql init --demo` |
| `llm` | Needs a real `OPENAI_API_KEY`. Costs money per run. | Nothing in CI - never selected. |
| `realdb` | Needs a real PostgreSQL, MySQL or SQL Server: the [test bed](test-bed.md). | `testbed/docker-compose.yml`, in the `realdb` workflow |

Everything under `packages/nl2sql/tests/integration/` is marked `integration`
automatically by `packages/nl2sql/tests/conftest.py`, and everything under
`packages/nl2sql/tests/realdb/` is marked `realdb` the same way. The `llm` marker is
declared per module, next to a comment saying which call needs the key. Only
four modules carry it - `test_ast_planner_real_data.py`,
`test_decomposer_real_data.py`, `test_logical_validator_real_data.py` and
`test_answer_synthesizer_real_data.py` - all of them nodes that call a chat
model directly. Nothing else in the directory needs a key: indexing calls
no model, so tests that index real data run key-free.

`.github/workflows/test.yml` has three test jobs over the source tree:

- **`test`** runs `pytest -n auto -m "not integration and not realdb"`, in parallel
  across the runner's cores (`pytest-xdist`), on Python 3.12 for a pull request and
  on 3.12 and 3.13 for a push to `main`. This is the fast job and must stay fast.
- **`integration`** runs `pytest -m "integration and not llm"` on one Python
  version, serially (the embedder already uses every core), after writing a demo project and checking its connections (`nl2sql init --demo
  demo-ci` and `nl2sql --config demo-ci/nl2sql.yaml config check --connect`), key-free with the
  local embedder. The ONNX model is cached across runs. That
  subset covers schema indexing, datasource resolution, schema retrieval,
  aggregation and the local embedder against the real Chinook database; run
  it with `--collect-only -q` for the current list.
- **`eval-gates`** runs in parallel with `integration`: the same demo project and model cache, then the three key-free eval gates (plans, retrieval, routing; see [Evals](../evals/index.md#in-ci)) and the upload of their reports.

The `code-changes` job decides which jobs a pull request runs, from the files it changes. A skipped job counts as passing, and a push to `main` runs every job.

| The pull request changes | Jobs that run |
|---|---|
| only documentation (`docs/**` or Markdown files) | `docs` |
| only the web app (`nl2sql-ui/**`) | `web`, `build`, `api-image`, `fresh-install`, `docs` |
| anything else | `test`, `integration`, `docs`, plus the rows below |
| engine, SDK or CLI source, `benchmarks/**` or a `pyproject.toml` | `eval-gates` |
| a `pyproject.toml`, the `Dockerfile`, `deploy/**`, the web app, the API's source or `scripts/fresh_install_check.py` | `build`, `api-image`, `fresh-install` |
| `nl2sql-ui/**` | `web` |

Both test jobs print their 25 slowest tests (`--durations=25`).

A separate workflow, `.github/workflows/realdb.yml`, runs `pytest -m realdb`
against the [test bed](test-bed.md) on GitHub's runners: on pull requests that
change database-facing code, nightly on `main`, and on demand before a
release. Its `realdb-gate` job always runs and is the required check.

Three more jobs test the package rather than the source tree:

- **`api-image`** builds the root `Dockerfile` (the web app's Node stage, then
  the API), the image the release pushes to GHCR, without pushing it. It
  imports `nl2sql_api.main` inside it, checks that `pyodbc.drivers()` lists the
  SQL Server driver, records the image size in the job summary and checks that
  `GET /` answers the built page. `tests/unit/test_docker_images.py` separately
  checks that every Dockerfile's `FROM python:X.Y` satisfies every package's
  `requires-python`.

- **`build`** builds the web app first, then the three wheels and sdists (the
  `nl2sql-api` wheel must carry `static/index.html`), installs them into a clean
  virtualenv and runs `import nl2sql` and `nl2sql --help`.
- **`fresh-install`** takes those wheels and installs them the way a user
  does, `pip install "nl2sql-cli[web]"`, into an empty virtualenv outside
  the checkout. It then boots `nl2sql-api serve --demo --hosted` (the command the Hugging
  Face Space runs) with no API key, and passes only when the web app page,
  `/api/v1/meta`, each datasource's schema, `/api/v1/index`, the recorded guided questions
  and their scripted follow-up all answer from that install. It
  is what catches a wheel that imports but ships without the built web app,
  the sample databases or a dependency the demo extra forgot.
  `scripts/fresh_install_check.py` is the whole check, so it runs the same on a
  laptop:

    ```bash
    pip install build
    python scripts/fresh_install_check.py --build   # builds into dist/ first
    ```

  Any `*_API_KEY` in your environment is dropped for the run, so a key you
  exported cannot make it pass where CI would fail. The decisions it makes are
  unit-tested in `tests/unit/test_fresh_install_check.py`. After a release
  the same script runs twice more, from `publish_pypi.yaml`: with
  `--pypi X.Y.Z` to install the published version from PyPI itself, and with
  `--url https://nadeem4nk-nl2sql-demo.hf.space --expect-version X.Y.Z` to
  wait for the live Space to serve it, then once more with its custom domain
  as `--url` (see
  [Releasing](releasing.md)).

Nothing selects `llm`. Those tests are run by hand with a key:

```bash
OPENAI_API_KEY=sk-... pytest -m integration
```

Collection is not enough to keep these honest. Every test in the directory
imports cleanly even when it calls a method that no longer exists, so rot shows
up only at call time - which is the point of running the key-free subset in CI
rather than gating on `--collect-only`. The subset is worth keeping wide: every
test that can run without a key should, because the ones that cannot are never
run by CI at all.

`demo_project` (in `tests/conftest.py`, so `tests/integration` and `tests/e2e`
both get it) builds one demo project per session, indexes it,
then moves its `.nl2sql` aside and leaves a file of that name, so no test can
open the shared index or state store. Each test runs on its own copy:
`private_storage(demo_project, tmp_path / "store")` as `project_config`'s
`storage`, or `copy_demo(demo_project, tmp_path / "demo")` for a whole
project; `tests/integration` modules that need an index copy it the same way
instead of indexing again. When tests shared the one `state.db`, engines left open by one test,
copies taken while it was open and CLI runs writing it all met in the same
file, and CI failed with `disk I/O error` in whichever test pytest-randomly
ran next.

## Randomised test order

`pytest-randomly` shuffles the order of tests on every run, which turns
order-dependent tests - shared class-level caches, leaked globals, fixtures that
do not unwind - into loud local failures rather than intermittent CI ones. Each
run prints the seed it used; reproduce a failure with
`pytest -p randomly --randomly-seed=<seed>`.

## Settings in tests

The engine reads its settings from its runtime, not from a process global,
so a test sets them on the runtime it builds:

- **One node or service:** `nl2sql.testing.runtime.fake_runtime(settings=...,
  policies=..., traces_dir=..., **attrs)` builds a stand-in runtime with a real
  config, a `local` results store and a `files` trace store on `traces_dir`
  (pass `traces=` for another trace store). Settings are written as in YAML: `settings={"traces": {"mode":
  "always"}}`.
- **A whole engine:** `Runtime.from_config(make_config(tmp_path, ...))`. An
  `Embeddings(instance=FakeEmbeddings(size=8))` keeps it free of any model.
- **One run with different settings:** `ctx.derive({"settings.pipeline.plan_cache":
  True})` returns a run-scoped runtime with a derived config, its own curated
  answers and its own `LLMSet`, sharing the stores and the engine's LLM
  client cache. Evaluation and trace replay
  use it the same way; the runtime it came from never changes.
  `tests/unit/test_run_scoped_runtime.py` pins that down.

There is no process-global settings object to monkeypatch, and no module
writes `os.environ`: a test sets what it needs in the config it builds. The
architecture tests keep it that way
([An Engine Owns Its Config](../how-it-works/invariants.md#an-engine-owns-its-config-no-process-globals)).

```mermaid
flowchart TD
    Unit[Unit Tests] --> Core[Core Components]
    Integration[Integration Tests] --> Pipeline[Pipeline Nodes]
    E2E[End-to-end Tests] --> Orchestration[Full Orchestration]
```

## Runtime coverage targets

- Pipeline nodes (`test_node_*.py`)
- Subgraph orchestration (`test_sql_agent_subgraph.py`)
- DAG layering (`test_graph_layers.py`)
- Registry and store behavior (`test_*_registry.py`, `test_state_store.py`)
- REST contract (`packages/api/tests/`) via FastAPI `TestClient` with the
  `get_engine` dependency overridden, so no datasource, LLM or network is needed

## Deterministic validation

Tests enforce deterministic behavior by:

- using structured output schemas for planner/decomposer
- validating stable IDs and DAG layering
- running logical validator checks for expected schema alignment

## Adapter compliance testing

The SDK includes testing utilities to validate schema introspection and result contracts for new adapters.

## Source references

- Test configuration: `pytest.ini`
- Core tests: `packages/nl2sql/tests/`
- API tests: `packages/api/tests/`
