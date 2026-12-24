# Hosted demo

`nl2sql-api serve --demo --hosted` serves the web app as a **public demo of the sample
databases**, where the server holds no API key and every visitor brings their
own.

It is a third state, not a loosened local server. Locally, `nl2sql demo`
(the launcher for `nl2sql-api serve --demo`) saves your key to the demo project's `.env` and spends it on your
questions; that is right on your own machine and wrong on a shared address.
Hosted mode removes the key from the server entirely instead of relaxing the
gate that protects it.

| | local (`nl2sql demo`) | hosted (`nl2sql-api serve --demo --hosted`) |
| --- | --- | --- |
| the API keys | saved to the project's `.env`, used by the process | one per provider, held by the browser tab, sent per request, used in memory, dropped |
| a model per step | written to the project's `llm.yaml` | chosen in the browser tab, sent per request, saved nowhere |
| Settings | writes `.env` and `llm.yaml` | writes nothing; the page keeps the keys and the choices |
| Answer ratings | on | off |
| Retrieval inspector | on | on, read only, at the hosted rate |
| Pipeline page | on | on, read only: it names the steps and their models, never a key |
| recording answers | `scripts/record_demo_answers.py` (a maintainer's script) | not offered |
| a visitor with no key | replay mode, if no key is configured | the guided questions replay recorded runs; anything else asks for a key |
| the sample databases | read-only | read-only |
| limits | none | a rate limit per visitor and a cap per session |

```bash
nl2sql-api serve --demo --hosted --host 0.0.0.0 --port 7860 --questions-per-minute 6 --questions-per-session 30
```

There is no environment variable for it: hosted mode and its limits are flags
on the command, and the container's `CMD` passes them.

## Recorded answers without a key

A visitor does not need a key to see the demo work. The guided questions are
answered from **recordings of real runs**: every model step's actual reply to
each guided question, captured once from a Claude model and shipped in the wheel
at `nl2sql/datasets/recordings/chinook.json`. The hosted server configures the
[`replay` provider](../configuration/llm.md#replay-recorded-answers-no-key),
which answers in process from these recordings, for a question that carries no
key:

- **a guided question with a recording**, asked as the first message of a
  conversation or through `POST /query`, runs the whole pipeline -- retrieval,
  the checks, SQL generation and the query against the sample database are all
  real and run now -- with each model step answered from the recording. The
  response carries `"recorded": true`, and the page puts a **Recorded run**
  badge beside the question, so nobody mistakes it for a live run. It is paced
  by the per-minute limit but not counted against the session cap, since it
  spends nothing.
- **anything else** never runs. `POST /query` answers `200` with
  `"status": "error"` and a `REPLAY_MISS` error, "No recorded answer for this
  question. Add an API key to ask it live."
  In **Chat** the turn reads "No recorded answer for this question. The demo answers its starter questions from
  recorded runs. Your own question needs a key." with an **Add your API key in Settings** link. A turn the model
  provider failed (a refused key, a rate limit, a timeout) says what happened and links to Settings.

With a key, every question -- guided or not -- runs live on that key, exactly as
before. `/api/v1/meta` lists the questions that replay as `recorded`, and the page
marks those chips with a dot.

**The model a replayed run names is the one that recorded it.** The recordings
file says which provider and model answered (`{"provider": "anthropic", "model":
"claude-opus-5", "recordings": [...]}`; a bare list, the older format, still
loads and names none). The hosted server's own config falls back to an OpenAI
default, so without this a keyless visitor would be told a model produced the
answer that did not. Instead, the replay provider reports the recorded model, so every call in the run's usage ledger -- and
the Debug pane and the trace with it -- names `claude-opus-5`. `GET /meta` and
`GET /about` report the same `recorded_with`, and the Pipeline page shows
that model on each model step, tagged **recorded**, until the visitor adds a
key; then it shows the models their run will use, as before. Local replay mode
(`nl2sql demo` with no key) does the same.

**Verified answers replay too.** The image's demo project has the thirteen
verified queries of its `curated.yaml` indexed (see
[Curated answers](../configuration/curated.md#in-the-demo)), so a question
close to one of theirs first asks the curated matcher's model call,
`VerifiedQueryChoice`. The shipped recordings hold that call for every guided
question that reaches it, so a guided question a verified query answers replays
with the **Verified** badge, and the rest replay their generated answer. If a recording ever
lacks the call, the matcher falls back (`model_failed`) and the run goes on to
the recorded generated answer.

**If no recordings ship** (the file is missing or covers no guided question),
the keyless path still works: the chips and the question box stay open and
every question answers with the key prompt. The console line at start-up says
which: "N guided questions answer from recordings without a key", or "No
recordings ship with this install".

### Making the recordings

The recordings are made with a real Claude model, which costs money, so it is a
deliberate act, never part of CI. Either:

- **Locally**, from the repository root:

  ```bash
  python scripts/record_demo_answers.py
  ```

  It reads `ANTHROPIC_API_KEY` from the environment or, failing that, from the
  repository root's `.env` (read with python-dotenv, never loaded into the
  environment; nothing prints the key), builds a fresh demo project, and runs
  the recorder with that key passed explicitly, so
  an exported OpenAI or OpenRouter key never wins. The script writes nothing to
  the environment. The recorder wraps Anthropic's client with the Anthropic
  preset's default model, and writes
  `packages/nl2sql/src/nl2sql/datasets/recordings/chinook.json`, stamped with
  the provider and the model that answered.

  Each guided question is asked as a **Chat** turn, so the conversation
  agent's own steps are recorded along with the pipeline's; a question the turn
  does not ask word for word is also run on its own, for `POST /query`. A
  recording is keyed by the question, not by the role, so each question is
  recorded once: as `viewer` (the hosted visitor's role) when that role is
  offered it, and those first, else as `admin`. The recordings then replay for
  the hosted visitor and for the local demo's admin.

  The plan cache is off while recording, so every plan is a model call. A
  question counts as recorded only when its Chat turn was answered with rows
  from the data, the turn replays from the recordings with no model and
  returns the same status and rows, both with its datasource picked and with
  none, and `POST /query` has a recording to start
  from. A turn or run that fails leaves the recordings as they were, because
  every model call is recorded as it passes and a run that failed in the
  aggregator would otherwise still count. Each conversation is replayed right
  after it is recorded, and all of them again from the written file at the
  end. The file is written with what passed, and every message that did not,
  follow-ups included, is listed as not recorded, with the status or error
  code that kept it out.

  A run spends at most `--max-usd` (5 dollars by default) and prints what it
  spent. No question starts with less than 0.50 dollars left and no model call
  starts within 0.25 dollars of the cap, so the total passes the cap only if
  the calls already in flight cost more than 0.25 dollars; a failed call whose
  provider reports no token usage is not counted.

  The file is saved after every conversation, with the old recordings of the
  questions not yet reached, so a crash, Ctrl+C or the cap loses at most the
  conversation in flight. A run that finishes leaves only its own recordings.
  `--resume` keeps each conversation the file already replays, every message of
  it answered with rows, and records the rest, the failed ones included;
  `--max-usd` applies to that run alone. It exits `0` when every message was
  recorded, `1` when some were not, when the cap stopped the run,
  or when it failed, for example because the demo's indexing failed (the
  recorder refuses to record answers given against no index),
  `2` with no key or without `langchain-anthropic`
  (`pip install "nl2sql-engine[anthropic]"`). Its output is safe to redirect
  to a file on Windows: it makes stdout and stderr UTF-8 before the demo prints
  anything. Review the diff and commit it.
- **In CI**, Actions → **Record demo answers** → *Run workflow*
  (`.github/workflows/record_demo.yml`). It runs the same script with the
  repository secret **`ANTHROPIC_API_KEY`** and opens a pull request with the new
  recordings. It only ever runs by hand. The same workflow with `record: clips`
  re-records the web app home page's clips, which needs no key: Ask's clip is
  made from these recordings, so record the answers first.

The recordings ship inside the `nl2sql-engine` wheel, and the public Space runs
released versions only, so merged recordings reach the Space with the next
release (see [Deployed by the release](#deployed-by-the-release)), not when
their pull request merges.

`tests/e2e/test_record_demo_answers_fake_llm.py` runs the whole chain -- the
script, then `viewer` and `admin` Chat turns replaying the result -- against
a stand-in provider, so it is tested with no key and nothing
spent.

## What the visitor's key does, and does not do

A visitor without a key is told what they can do before they ask. The **Ask**
page opens with the pitch and, when recordings ship, the guided questions
straight under it, the recorded ones marked; the key form (a provider choice,
the key and **Use this key**, under three facts -- **Stored** in this browser
tab only, **Sent** with each question in a request header, **Never** written to
disk, logs or traces) is folded under **Use your own key**, and open from the
start when nothing is recorded. Nothing is disabled: a question nobody recorded
comes back with the way to add a key. The moment a key is saved the block
clears, with no reload. The status pill in the top bar reads **Hosted demo ·
Recorded runs** (or **Hosted demo · No key yet** with nothing recorded), and
once there is a key it names whose key answers (**Hosted demo · OpenAI key in
this tab**), with the limits in its tooltip. None of this appears in local
mode.

The visitor pastes a key on the **Settings** page, one per provider. From there:

1. **The browser keeps it**, in that tab's `sessionStorage`, under that
   provider's own name. Closing the tab clears it. Nothing else in the page
   reads it.
2. **It travels as a request header of its own**, `X-NL2SQL-Api-Key-<provider>`
   (`X-NL2SQL-Api-Key-anthropic`), on the question routes (`POST /query`, `POST /query/stream` and a conversation's `POST /conversations/{id}/turns`
   and `.../turns/stream`, which apply the same rules) and nowhere else. A
   header rather than the body, because a body is what request logs and
   validation errors quote back; one header per provider, so a key never shares
   a header with anything else and nothing that parses or quotes a header can
   expose two at once. With exactly one key the older `X-NL2SQL-Api-Key` is
   sent as well, and on its own it still means what it always did. The
   web app is served over plain HTTP locally and over the host's TLS when it
   is published, so deploy it behind HTTPS.
3. **The server uses it for that one request.** It is bound to the request with
   [`nl2sql.llm.request_key`][key-module] and the LLM registry builds each
   step's client from it while the pipeline graph is constructed. The client is
   cached nowhere, so no later request and no other visitor can be handed it.
4. **Then it is gone.** It is never written to a file, never put in an
   environment variable, never held in a module-level cache, and never included
   in a response.

A key sent without naming a provider has its provider read from its shape,
by the engine's own rule: `sk-ant-` is Anthropic, `sk-or-` is OpenRouter,
anything else is OpenAI. Such a key also moves the model to that provider's
default when it differs from the server's configured one, since a `gpt-` model
means nothing to Anthropic.

## A model for each step

Choosing a model asks the server to remember nothing, so hosted mode keeps it.
Under **Model for each step** on the Settings page (open beside the key card on a wide window, collapsed on a narrow one), the
visitor can put each of the seven model-using steps on a provider and model of
their own. The choice lives in the same tab's `sessionStorage` and travels with
each question in one more header:

```
X-NL2SQL-Models: {"astplanner":"anthropic:claude-opus-5"}
```

A compact JSON object, agent name to `provider:model`, and nothing else; it
carries no secret, which is why it is the one header the server parses and the
one thing a refusal repeats. A step with no entry runs on the configured
default, so the simple path stays one key, the defaults, and a question.

The server checks every name against what the engine knows -- the pipeline's
own steps, and the verified model lists in `nl2sql/llm/providers.py` -- before
anything reaches a client. Each step is then built from the key for the
provider it names: the planner can be on Claude while the answer writer stays
on OpenAI, each calling its own endpoint with its own key.

**A step whose chosen provider has no key is refused before the question
runs**, with `400` and a sentence naming both, for example *"The Query planner
step is set to run on Anthropic, but no Anthropic key was supplied. Add one
under Settings, or put that step back on a provider you have a key for."*
Nothing is spent on the keys that were supplied. A step nobody chose a provider
for is never refused this way: it takes the key for the provider it is
configured on, or, failing that, the first key the request brought, exactly as
a single key has always worked.

What it does **not** do:

- It is not stored, so it cannot be reused for anyone else's question, and there
  is nothing to leak if the container is compromised later.
- It does not reach a trace. Run traces are written as usual (that is what the
  web app's **Debug** drill-down reads), and the trace redactor is told about
  the request's key along with every other credential, so it is masked if it ever
  reaches a prompt or an error. The demo project's `settings.yaml` sets
  `traces: { mode: always }`, so every question leaves a file on the
  container's own disk; `mode: on_failure` keeps only the runs that went wrong.
- It does not reach the log. Nothing logs the header, and errors about a key
  report its type, never its value.
- It does not reach your data. The hosted demo answers only from the three
  sample databases shipped with the engine.

A question with no key at all is never a `401`: it replays, or it is a replay
miss that asks for a key (see [above](#recorded-answers-without-a-key)). A
malformed key answers `400` without quoting what was sent, and no refusal
ever repeats something shaped like a key, not even when one was pasted into the
model header by hand.

## Serving it with `nl2sql-api`

The same demo is served by the API server, which also serves the web app:

```bash
nl2sql-api serve --demo --hosted --host 0.0.0.0 --port 7860 --questions-per-minute 6 --questions-per-session 30
```

`--demo` prepares the demo project in `--dir` (default `nl2sql-demo`) and serves it; with `--hosted` the project is
prepared on the `replay` provider, and the server refuses to start while a model key is in its environment (the
message names the provider, never the key) or when the visitor role (`policies.default_role`, else `viewer`) is an
admin role. `NL2SQL_MODE` (`demo`, `your_data` or `hosted`) sets the mode when no flag does, and beats the `mode:`
key of `nl2sql.yaml`; `GET /api/v1/meta` reports it.

In hosted mode every browser is an anonymous session: a random `nl2sql_demo_session` cookie (`HttpOnly`,
`SameSite=Lax`) finds it. The cookie is a secret and is never sent back: the server turns it into a one-way visitor id
(`visitor-` and 32 hex characters of its SHA-256), and that id is the `user_id` of everything the visitor owns
(conversations, dashboards, jobs, approvals), the key of the limits below, and what `GET /meta` shows as `caller.user_id`.
The visitor holds the one visitor role and is never an admin, so the admin routes answer
`403`. Only a token this server signed is accepted as the cookie (64 hex characters: a random nonce and its HMAC-SHA256;
nothing is stored per visitor, so no number of requests can push a visitor out). A cookie it did not sign, such as one
a visitor chose or changed, gets a new session, so no one can fix the token another browser will use, and the cookie is `Secure` when the request came over HTTPS (directly, or as `X-Forwarded-Proto`). Each
session may have one job (a start reserves the slot at once, so parallel starts cannot pass it) and two open streams
at a time, besides the limits below; going over any of them
is `429 LIMIT_REACHED` with a `Retry-After` header. `GET /api/v1/meta` tells a visitor the limits and how many
questions the session has asked (`limits`). `nl2sql demo` (the same as `nl2sql serve --demo`) is only a launcher for `nl2sql-api serve --demo` and takes `--dir`, `--host`, `--port` and `--no-browser`;
the public variant, with its limits, is `nl2sql-api serve --demo --hosted`.

`nl2sql-api serve` loads the `.env` beside the config (before it looks at the environment for a model key), except
for a hosted server, which never loads one: it holds no model key, and a `.env` with one beside a hosted config is
left alone. `uvicorn nl2sql_api.main:app` loads no `.env` at all, so export what it needs first, and it refuses to
start over a config that says `mode: hosted`: the sessions and limits belong to `nl2sql-api serve`.

## Limits

Both live in this one process's memory. There are no accounts, no analytics and
no storage.

| Limit | Default | Set by | Keyed by |
| --- | --- | --- | --- |
| Questions per minute | 6 | `--questions-per-minute` | client address (a token bucket) |
| Questions per session | 30 | `--questions-per-session` | the visitor id (from the session cookie) |
| Query timeout | 300s | `settings.pipeline.timeout_s` in the demo's `settings.yaml` | the run |
| Rows returned | 10,000 | the demo datasources' `limits.row_limit`, bounded by `settings.results.row_limit` | the query |

Hitting one is a `429` with a sentence, never a stack trace: the rate limit says
to wait a moment, the session cap says to run the demo locally for no limit at
all. The retrieval inspector spends from the same rate bucket (it costs no
tokens, but it does embed text) and does not count against the session's
questions.

These limits hold an honest browser to its share; they do not stop a script. The session cap counts a cookie the
client keeps or drops, and the rate bucket is keyed by the first hop of `X-Forwarded-For`, which the client writes
(the proxy appends to the right of it), so a script that sends no cookie and a made-up address is not limited by
either. They never spend a model key (the server holds none), but they do not protect the shared job worker or the
sample databases from one.

Builder proposals (`POST /dashboard-builder/proposals`) spend a question like a query, because they may ask the model;
so does the start of the dashboard build job. A refused or invalid request still spends a question (the charge comes before the route runs, so a `403` or a `422`
costs one). Writes that start no model work spend none and are uncapped: workspaces, conversations, knowledge
choices, corrections, example proposals, a dashboard refresh and the retrieval inspector (it spends from the rate
bucket only); the disk is ephemeral.

A question is charged when it arrives, before it runs, so one the visitor
stops still counts toward both limits. Stopping does end the work: the page
aborts its request, the server sees the connection close and cancels the run
before its next step or model call (the call already in flight finishes).

The session cookie is a random token this server signed. It carries no key and names no one; it is the visitor's
only credential, so it appears in no response body, stored record or log line (only the id derived from it does). A
visitor who clears their cookies starts a new session; the rate limit, keyed by the
address the client reports, is what holds an honest browser's pace down in the meantime.

**Restarts and workers.** The signing key is made once, as `hosted_session.key` (32 random bytes, mode 0600 where the
OS supports it), in the storage directory (`storage.path`), beside the state store whose conversations, dashboards and
approvals also survive a restart. So a restart or a redeploy on the same volume keeps every visitor's cookie, and with it
their work. Jobs and the limits' counters are in memory and start again. Several workers sharing that directory share the
key, so a cookie one signed is valid at all of them (the limits and job slots are still counted per worker). On a
volume that is wiped, the key is made again and every visitor starts a new session. A key file that is not exactly 32 bytes stops the start with a message; delete it to make a new one. The key is never read from the
environment and is not part of any response or log.

## What is off, and what is on

**Off:** Settings *persistence* (choosing a model is on; it is only the saving
that is off), and answer ratings. A server-side key is refused: it is the
one thing hosted mode is built to avoid, and any provider key exported into the
process is cleared at start-up so nothing can fall back to it.

The index was built before the demo started and nothing rebuilds it: the
sample data never changes.

**On:** the guided questions without a key, from recorded runs; asking them or
any other question live with a key; a key per
provider and a model per step (both kept by the browser), which database answered a run, the per-node
**Trace and cost** drill-down, and the Retrieval page read-only.

## Read-only sample data

The SQLite adapter opens every database file through SQLite's own URI form
with `mode=ro`, so the demo's three databases are read-only with no setting. The driver refuses a write before any SQL is parsed, under the RBAC
policy and the validator rather than instead of them. This is not specific to
hosted mode: nothing in the engine writes to a demo database, so they are opened
read-only everywhere.

## The container

`deploy/huggingface/Dockerfile` builds the web app as a hosted demo. It is a
Space root rather than a repository build: it needs no build context, so the
whole deploy is that one folder, copied to the Space's root.

It installs whatever the build arguments `NL2SQL_SPEC` (the command line app and,
through its `web` extra, the web app), `NL2SQL_ENGINE_SPEC` and `NL2SQL_API_SPEC`
name. On the Space that is always **a released version from PyPI**,
`nl2sql-cli[web]==X.Y.Z` beside `nl2sql-engine==X.Y.Z` and `nl2sql-api==X.Y.Z`, written into the copy of the `Dockerfile` the
release pushes. The checked-in default is a GitHub archive of the tip of
`main`, which is only what a local `docker build` gets; pass
`--build-arg NL2SQL_SPEC="nl2sql-cli[web]==X.Y.Z" --build-arg NL2SQL_ENGINE_SPEC="nl2sql-engine==X.Y.Z" --build-arg NL2SQL_API_SPEC="nl2sql-api==X.Y.Z"` to build a release
locally. Then it runs `nl2sql init --demo /home/demo/demo` and `nl2sql index`
**at build time**, with `NL2SQL_CONFIG=/home/demo/demo/nl2sql.yaml` set in the
image so every command and the server read that config. That bakes three
things into the image so the container reaches nothing but the model at run
time and the first question is answered at once:

- the three sample databases and their config,
- their vector index, built with the local embedder,
- the local embedding model itself, roughly 79 MB of ONNX `all-MiniLM-L6-v2`
  that chromadb would otherwise download on the first question. The 83 MB
  archive it was extracted from is deleted; chroma reaches for it only when the
  extracted files are missing.

The container runs as uid 1000 (not root), listens on `$PORT` (7860 by
default, which is what a Space routes to), and carries a healthcheck that polls
`/api/v1/health`. That route reads nothing but process state and answers
`{"status": "ok", "version": {"engine": "X.Y.Z", "api": "X.Y.Z"}}`, the installed
`nl2sql-engine` and `nl2sql-api` versions, in every mode; the release pipeline polls it on the live Space to
know the new version is the one being served. Its `CMD` runs
`nl2sql-api serve --demo --hosted --questions-per-minute 6 --questions-per-session 30`;
a public demo must never be started without `--hosted`.

```bash
cd deploy/huggingface
docker build -t nl2sql-demo .
docker run --rm -p 7860:7860 nl2sql-demo
```

`docker compose up --build` in the same folder does it through
`docker-compose.yml`, which builds the same image with the same settings.

Measured on a build of this Dockerfile: **1175 MB** on the container's own
filesystem (`docker image ls` reports 1.65 GB, which includes the build
attestations). Most of it is chromadb's transitive dependencies (polars,
pyarrow, kubernetes, onnxruntime), which the vector store needs. Boot is
**about 5 seconds** from `docker run` to the first answered request, and a
guided question through a stand-in provider answered in **1.2 seconds**.

## Deploying it as a Hugging Face Space

The Space is `nadeem4nk/nl2sql-demo`: public, Docker SDK, CPU basic. The full
steps, and what each Space setting does, are in
[`deploy/huggingface/README.md`][space-readme] -- that file is also the Space's
own front page, since a Docker Space reads its configuration from the
front-matter of the `README.md` at its root.

The Space's public address is <https://nl2sql.codewithnk.com>, its custom
domain; <https://nadeem4nk-nl2sql-demo.hf.space> serves the same app too. Both
hosts serve every path, so deep links and API calls work on either:

```bash
curl https://nl2sql.codewithnk.com/api/health
```

The custom domain is set up in two places, and redoing it is the same two
steps:

1. **On the Space:** *Settings* -> *Custom domain*, enter `nl2sql.codewithnk.com`.
2. **At the DNS host for `codewithnk.com`:** a `CNAME` record from `nl2sql` to
   `hf.space`.

Hugging Face checks the record and issues the TLS certificate itself; there is
nothing to upload. Until it has, the domain fails with a certificate error and
the `hf.space` address keeps working.

**Never give the Space an API key**, as a secret or otherwise. Hosted mode
refuses to start when a provider key variable (`OPENAI_API_KEY`,
`OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`) is set, because a key there would be
spent by every visitor.

### Deployed by the release

The public Space runs **released versions only**, and a release deploys it
with nothing to do by hand. Merging the release pull request tags `vX.Y.Z`, and
[`publish_pypi.yaml`][publish] then runs, in order:

```mermaid
flowchart LR
    PY[pypi: the four packages<br/>reach PyPI] --> PS[pypi-smoke: install X.Y.Z<br/>from PyPI, boot the demo]
    PS --> SP[space: publish_space.yml<br/>pins and pushes the Space]
    SP --> SS[space-smoke: the live URL<br/>reports X.Y.Z]
```

1. **`pypi-smoke`** installs `nl2sql-cli[web]==X.Y.Z` from PyPI into an
   empty virtualenv on a fresh runner, boots this same `nl2sql-api serve --demo --hosted`
   with no key, asks every recorded guided question and its scripted follow-up, and checks it serves. The Space is never built on a version
   that does not install from PyPI.
2. **`space`** calls [`publish_space.yml`][workflow] with the tag. It mirrors
   `deploy/huggingface/` onto the Space's root, pins the image to the release,
   pushes, and waits for the Hub to build it. Before pushing it waits until
   PyPI's simple index lists `X.Y.Z`, and the Dockerfile retries its install
   (10 attempts, 30 seconds apart): the index the Hub's builder sees can lag
   a fresh upload, which is what failed `v0.2.0`'s first Space build.
3. **`space-smoke`** polls `https://nadeem4nk-nl2sql-demo.hf.space/api/health`
   until it reports `X.Y.Z`, then checks the page and `/api/v1/meta`. A Space goes
   on serving its previous image while the new one builds, so a build that
   finished is not yet proof that visitors see it. It then runs the same check
   against the custom domain, `SPACE_CUSTOM_DOMAIN` at the top of
   `publish_pypi.yaml`, which proves the DNS record and certificate still
   reach the release; a fork sets its own domain there, or empties it to skip
   the check.

The whole release flow is in [Releasing](../contribute/releasing.md).

**A push to `main` does not deploy the Space.** A merge reaches the Space with
the next release, so the public demo never runs code no release contains and a
broken merge cannot reach visitors before anyone has decided to ship it. Nothing is lost by waiting: the `fresh-install`
job, on every pull request that changes packaging and on every push to `main`, builds the wheels, installs them as a user would and
boots this exact command, so a change that would break the Space fails its PR.
To see a change running on a Space before it is released, deploy it to a
scratch Space of your own (below), never to the public one.

**What a deploy puts at the Space root.** The four files of
`deploy/huggingface/` -- `Dockerfile`, `README.md` (the Space's configuration
and front page), `docker-compose.yml`, and `SOURCE_SHA` -- with two of them
rewritten:

| At the Space root | What the deploy writes |
| --- | --- |
| `Dockerfile` | its `ARG NL2SQL_SPEC=` line (and `NL2SQL_ENGINE_SPEC`, `NL2SQL_API_SPEC`): `nl2sql-cli[web]==X.Y.Z` for a release, or a GitHub archive of the commit for a tagless run by hand |
| `SOURCE_SHA` | the full sha of the repository commit the deploy came from -- the tagged commit, on a release |

The `Dockerfile` rewrite is what makes the Space **run the release**: the same
bytes a user gets from `pip install`, not whatever `main` was at build time.
Because the text of the `ARG` line changes with every release, the Hub always
has a new commit to rebuild on and the layer cache below it is busted, so the
engine is genuinely reinstalled. The workflow rewrites the default rather than
passing `--build-arg`, because a Space build takes no build arguments from us;
a `grep` right after the rewrite fails the deploy if that line is ever
renamed, instead of quietly shipping a Space that builds something else.

**The one secret.** A Hugging Face access token with **write** permission
(<https://huggingface.co/settings/tokens>), added as the repository secret
**`HF_TOKEN`** at
<https://github.com/nadeem4/nl2sql/settings/secrets/actions>. That is the only
credential the workflow uses. `release_please.yml` and `publish_pypi.yaml` hand
it down with `secrets: inherit`, since a called workflow sees no secret it is
not given. Without it -- on a fork, or before it is added -- the deploy logs a
line saying so and finishes green, `space-smoke` is skipped, and the rest of
the release is unaffected; it never fails for a missing secret.

The token is read into the job's environment and used in exactly two places: by
`huggingface_hub`, which picks `HF_TOKEN` up from the environment on its own,
and as the password in the `git push` URL. It is never echoed, never traced (no
`set -x`), and never written to a file: the Space remote is passed to each git
command rather than saved into `.git/config`.

**What it reports.** The job never calls a build that did not happen a success.
If the push produced a commit, the workflow checks the Space's head is that
commit, then waits for a build to actually start and finish; a Space that never
starts one within five minutes fails the job rather than reporting the previous
build's `RUNNING`. If there was nothing to push -- the same release deployed
twice -- the Hub starts no build on its own, so the workflow asks it for a
factory rebuild (`restart_space(..., factory_reboot=True)`) whenever the Space
is not running, and on every run by hand unless `factory_rebuild` is unticked,
then waits for that build the same way; the summary reads **"Factory
rebuild"**. Only a release re-run against a Space already running that deploy
skips the rebuild, and its summary reads **"No rebuild"**. The job succeeds
only when the Space ends `RUNNING`: a redeploy of `v0.2.0` once found the Space
in `BUILD_ERROR`, pushed nothing and still went green, which is what this
closes. One deploy runs at a time; a run overtaken by a newer one is cancelled.

**By hand.** Actions → **Publish Space** → *Run workflow*, or:

```console
$ gh workflow run publish_space.yml -f tag=v0.2.0
```

Four optional inputs: `tag`, the release to deploy; `space_id`, which defaults
to `nadeem4nk/nl2sql-demo`; `token_secret`, the name of the secret holding
the token, which defaults to `HF_TOKEN`; and `factory_rebuild`, on by default,
which rebuilds the Space from scratch when there is nothing new to push. With a tag it does exactly what a
release does. With **no** tag it deploys the commit of the branch it was run
from, installed from a GitHub archive of that commit -- which is how to try an
unreleased change on a Space: point `space_id` at a scratch Space of your own.
Do not run it tagless against the public demo; that is the "unreleased code in
public" this design exists to prevent.

**What the first run does.** The Space does not have to exist. The workflow
calls `create_repo(repo_type="space", space_sdk="docker", private=False,
exist_ok=True)`, which makes a public Docker Space on CPU basic, then pushes the
folder into it. On every later run `exist_ok` makes that call a no-op: the Hub
ignores visibility, SDK and hardware for a Space that already exists, so a
hardware upgrade or a visibility change made in the Space's own settings
survives a deploy.

**Rolling back.** Run it by hand with the earlier tag,
`gh workflow run publish_space.yml -f tag=v0.1.9`. It checks that tag out,
pins the image to that version on PyPI and rebuilds, so the engine and the
web app both go back. PyPI keeps every version, so any earlier release can
be redeployed this way.

The workflow adds a commit on top of whatever the Space's `main` already is, so
the Space's history is never rewritten and never lost -- including commits made
in the Hub's own web editor. If a concurrent push lands between the workflow's
fetch and its push, the push is refused and the job fails; re-running it picks
up the new head and reapplies the folder. Nothing in the workflow force-pushes.

### By hand, as a fallback

If the workflow is unavailable, the owner can do the same thing from a clone:

1. Create the Space at <https://huggingface.co/new-space> under `nadeem4nk`,
   named `nl2sql-demo`, SDK **Docker** (blank), CPU basic, public.
2. Add it as a git remote:
   `git remote add space https://huggingface.co/spaces/nadeem4nk/nl2sql-demo`
   (pushing needs a write token from
   <https://huggingface.co/settings/tokens>).
3. Push the folder as the Space root:
   `git subtree push --prefix deploy/huggingface space main`.

If step 3 is refused because the Space has commits of its own,
`git push space $(git subtree split --prefix deploy/huggingface main):main --force`
replaces the Space's history with this folder's. The workflow above never needs
that, which is why it exists.

## The link preview

Two different links go around, and each unfurls from a different place:

| Pasted link | The card comes from |
| --- | --- |
| <https://nl2sql.codewithnk.com> or <https://nadeem4nk-nl2sql-demo.hf.space> | the Open Graph and Twitter tags in the page the app serves |
| <https://huggingface.co/spaces/nadeem4nk/nl2sql-demo> | `short_description` and `thumbnail` in `deploy/huggingface/README.md`'s front-matter |

Both show the same 1200x630 card:

![The link preview card: the nl2sql web app wordmark, the line "Ask a database in plain English, the model plans, the code writes the SQL", and a fragment of a plan turning into SQL](../assets/social-card.png)

**The app's tags** are added to the built page's `<head>` by
[`preview.py`][preview] as each request goes out, not baked into the bundle. A
crawler runs no JavaScript, so a tag React adds on mount is a tag nobody sees;
and `og:image` and `og:url` have to be absolute, while the same page is the
Space, a container and `http://127.0.0.1:8000`. So the host comes off the
request: `X-Forwarded-Proto` and `X-Forwarded-Host` when a proxy set them
(which is what the Space does), the `Host` header otherwise, and the URL the
app itself saw if neither is a host. On the public Space, reached on either
host, `og:url`, `og:image` and `twitter:image` all name
`https://nl2sql.codewithnk.com` instead, so a shared link carries the short
address. The card is
served by the app at `/social-card.png` and ships in the wheel, so a
`pip install` serves it too.

**The Space's card** reads `thumbnail` over raw GitHub rather than from the
Space, so it works before the Space has built and while it is asleep.

### Regenerating the card

The card is rendered from `scripts/social_card.html`, which uses the
web app's own colours and both of its typefaces. Edit that file, then:

```bash
cd nl2sql-ui && npm ci && cd ..   # the fonts the card borrows
python scripts/render_social_card.py
```

Headless Chrome shoots it at 1200x630 and the script writes the same bytes to
both places that need them: `docs/assets/social-card.png`, which the Space's
`thumbnail` reads, and
`packages/api/src/nl2sql_api/web/assets/social-card.png`, which
the app serves. A test holds the two byte-identical, so regenerating into only
one of them fails rather than going out half-changed.

A card validator needs a public URL, so the check that the card really unfurls
can only be run against the deployed Space, with X's card validator or
<https://opengraph.dev>. What the tests check is everything up to that: the
tags are in the served HTML, their URLs are absolute, and the image is served
as `image/png`.

### The mark

The wordmark's icon on the card is the web app's favicon, the plan spine: a
root bar and stem with two indented steps, the typed plan the model writes, in
outline. Its one copy is `docs/assets/favicon.svg`; the web app inlines it,
this site uses it as its favicon, and the card redraws it in the light colours.
See [the web app README][web-readme] for where each copy lives.

[web-readme]: https://github.com/nadeem4/nl2sql/blob/main/nl2sql-ui/README.md#the-mark

## Running it locally instead

Hosted mode exists to show the engine on our sample data. To ask questions of
your own data, with no limits and a key that never leaves your machine:

```bash
pip install "nl2sql-cli[web]"
nl2sql demo
```

See [Demo](../get-started/demo.md).

[key-module]: https://github.com/nadeem4/nl2sql/blob/main/packages/nl2sql/src/nl2sql/llm/request_key.py
[preview]: https://github.com/nadeem4/nl2sql/blob/main/packages/api/src/nl2sql_api/preview.py
[space-readme]: https://github.com/nadeem4/nl2sql/blob/main/deploy/huggingface/README.md
[workflow]: https://github.com/nadeem4/nl2sql/blob/main/.github/workflows/publish_space.yml
[publish]: https://github.com/nadeem4/nl2sql/blob/main/.github/workflows/publish_pypi.yaml

The hosted server always answers on the `replay` provider, whatever its project file names: `nl2sql-api serve --demo --hosted` replaces the `llm` section at start, and the Space image is built with `nl2sql init --demo --provider replay`. A keyed provider with no key ends a turn with a `MISSING_LLM` error, never a 500.
