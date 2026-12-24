# Indexing API

`engine.index`: build the vector index that retrieval and grounding read,
report its health, clear it, prune other embedding models' indexes,
inspect one search of it, and measure schema drift.

## Responsibilities
- Build the index for some or every datasource, beside the live entries.
- Report each datasource's progress as it goes, for a console or a job.
- Report the index's health, clear it, and run one inspected search (and say
  what that search uses by default).
- Compare each live database with the schema its build was made from, and
  read the stored versions and the diffs between them, as the caller may see
  them.

## Key Modules
- `packages/nl2sql/src/nl2sql/indexing/facade.py` (`IndexAPI`, internal)
- `packages/nl2sql/src/nl2sql/indexing/models.py` (`IndexProgress`)
- `packages/nl2sql/src/nl2sql/indexing/store.py` (the build lock)
- `packages/nl2sql/src/nl2sql/indexing/rebuild.py`
- `packages/nl2sql/src/nl2sql/indexing/orchestrator.py`
- `packages/nl2sql/src/nl2sql/indexing/retrieval.py`
- `packages/nl2sql/src/nl2sql/indexing/health.py`
- `packages/nl2sql/src/nl2sql/storage/chroma.py`
- `packages/nl2sql/src/nl2sql/indexing/chunk_builder.py`
- `packages/nl2sql/src/nl2sql/storage/sqlite.py`
- `packages/nl2sql/src/nl2sql/schema/drift.py`, `diff.py`, `impact.py` (schema drift)
- `packages/nl2sql/src/nl2sql/schema/store.py` (`SnapshotStore`: the stored snapshots, versions and diffs)

## Public Surface

### index.build

Signature:
`build(datasource_ids=None, *, on_progress=None, on_datasource=None, cancellation_token=None) -> RebuildResult`

| name | meaning |
| --- | --- |
| `datasource_ids` | Only these datasources; every configured one when `None`. |
| `on_progress` | Called with a sentence before each step. |
| `on_datasource` | Called with an `IndexProgress` as each datasource starts, is done or fails. |
| `cancellation_token` | A `CancellationToken`. Cancel it to stop between datasources: the one in flight finishes, the rest are not touched. |

Returns a `RebuildResult`: `ok` (every requested datasource's new entries are
live), `stats` (one dict per indexed datasource: `datasource_id`,
`schema_version` and the entry counts), `empty`, `errors` (`datasource_id`,
`error`) and `cancelled` (the token stopped the build; `ok` is then false and
the datasources before the stop are live).

`IndexProgress` is a frozen dataclass, exported from `nl2sql`, that serves a
console line and a job's status record alike:

| field | meaning |
| --- | --- |
| `datasource_id` | The datasource. |
| `state` | `started`, then `done` or `failed`. A datasource that is unavailable or not configured is `failed` without `started`. |
| `counts` | With `done`: the entries written, by kind. |
| `reason` | With `failed`: why. |

```python
from nl2sql import IndexProgress

def show(progress: IndexProgress) -> None:
    print(progress.datasource_id, progress.state, progress.counts or progress.reason or "")

result = engine.index.build(["shop"], on_datasource=show)
```

A failure of one datasource never raises: it is in `errors`, and that
datasource keeps its previous build and schema version. A build calls no model.

### index.refresh

Signature:
`refresh(datasource_ids=None, *, on_progress=None, on_datasource=None) -> RebuildResult`

Writes the entries of `datasource_ids` (every datasource when `None`) again
after a glossary or `curated.yaml` change. It reads no schema and calls no
model: each entry's text is rendered from the live build's stored snapshot,
the current verified queries and the current knowledge, an entry whose text and
metadata did not change keeps its stored vector, and only the others are
embedded. The pointer keeps its schema version and records the new
`knowledge_hash` and `curated_hash`, so `health()` stops reporting the index
`stale`. A datasource that was never indexed (or whose stored snapshot is gone)
fails with the command to run. The result is a `RebuildResult` as for `build`.
`nl2sql index --refresh` calls it.

The build goes into the namespace of the configured embedding model. Each
datasource's new entries are written under a new build id, and its build
pointer (the build id and the schema version it was made from) is switched to
them when all are written: that switch is the commit. The build it replaces is
kept for runs in flight, which pinned the pointers when they started; older
builds are deleted. Other datasources' entries are never touched. A changed
embedding model needs no special build: its namespace starts empty.

### index.health

Signature:
`health(*, user_context=None) -> dict`

Health of the configured embedding model's index: `status` (`ok`,
`empty`, `stale`, `missing`), `total`, `counts` by entry type, `built_at`,
`embedding_model`, `namespace`, one entry per registered datasource
(`entries`, `index_version`, the schema version its live build was made
from, and `built_at`), `problems` and `warnings`. `missing` when the model has
no namespace yet (never indexed, or the model changed): run `nl2sql index`.
A datasource that failed to start is a warning: "Datasource 'x' is
unavailable: <reason>". `check()` reports its `status`.

Without `user_context` it is the whole report. With one that holds none of `policies.admin_roles` (and no
`allow_all`), only the datasources its roles reach are listed, a failed one is named without the driver's text, and a
warning about a preferred table (it names a table the scope may hide) is left out; `status` and `counts` stay the whole
index's.

### index.clear

Signature:
`clear() -> None`

Drops the configured embedding model's namespace, for every datasource.
Every question fails at the resolver until the index is built again; to
refresh an index, build it instead, which never leaves it empty.

### index.prune

Signature:
`prune() -> list[str]`

Drops the index namespace of every other embedding model, including a
leftover `nl2sql_store` collection, and returns their names. The current model's namespace is kept. `nl2sql index prune` calls it.

### index.inspect

Signature:
`inspect(query, k=8, lambda_mult=None, types=None, datasource_id=None, *, user_context) -> dict`

One MMR search of the live index, as the engine runs it: the candidate pool
with scores, the picks in order and what was dropped. `types` limits the
entry types (`schema.table`, ...). It reads index metadata only and needs no
LLM.

`user_context` is required (a missing one is a `TypeError`): the pool holds
only the entries the caller's scope reaches. A denied table's entries, a
glossary term `knowledge.show` would hide from the caller, an entry whose text
names a denied table, and every entry of a datasource the caller cannot reach
or that is not indexed are left out; verified-query entries are never shown.
The hiding happens after the search, from a pool four times larger than
usual, so a caller for whom most matches are hidden can get a short pool. See [the security model](../../security/model.md) for how the REST API
identifies a caller.

### index.check

Signature:
`check(datasource_ids=None, *, user_context) -> list[DriftReport]`

Compares each datasource's live database (reflected with its `index` scope,
catalog only, no profiling) with the snapshot its live build was made from.
Each `DriftReport` has `datasource_id`, `status` (`unchanged`, `drifted`,
`not_indexed`, `failed`), `live_version`, `checked_at`, and for `drifted` the
`diff` (a `SchemaDiff`, `to_version` `None`) and its `impact` (a
`DriftImpact`: verified queries, policy rules, preferred tables and
glossary items it breaks); `error` (redacted) for `failed`. Drift publishes `schema.drifted`,
once per drift and engine.
Nothing is stored and nothing is rebuilt. `user_context` is required: the
caller sees drift only in tables its scope may read, a datasource it cannot
reach is left out (or, named, is a `DatasourceNotFound` (a `ValueError`) like an unknown one). See
[Schema Drift](../../schema/drift.md).

### index.versions

Signature:
`versions(datasource_id, *, user_context) -> list[SchemaVersionInfo]`

The datasource's stored schema versions, newest first: `schema_version`,
`fingerprint` (of the schema without the tables the caller may not read), `live` (the live build pointer names it) and `has_diff` (a
build stored the diff that introduced it, with something the caller may
read).

### index.diff

Signature:
`diff(datasource_id, schema_version=None, *, user_context) -> SchemaDiff | None`

The stored diff that introduced `schema_version` (the live one by default),
as the caller may see it; `None` for a first build, a version whose
structure did not change, or drift only in tables the caller may not read.

### index.inspect_defaults

Signature:
`inspect_defaults() -> dict`

What `inspect` searches with when not told otherwise, which is what the
pipeline's own retrieval uses: `k` (8 picks), `lambda_mult` (1 is relevance
only, 0 is difference only), `fetch_multiplier` (the candidate pool is `k`
times it) and `types`, every entry type the index holds
(`schema.datasource`, `schema.datasource_example`, `schema.table`,
`schema.column`, `schema.relationship`, `schema.metric`, `knowledge.term`). The web app's Retrieval inspector starts from it.

## Execution Lifecycle
- Fetch schema via adapter.
- Store the schema snapshot and its version.
- Build the chunks (the schema's, the knowledge's and the verified queries'),
  embed them, write them as a new build, and switch the datasource's build
  pointer to it, recording the `knowledge_hash` and `curated_hash`.
