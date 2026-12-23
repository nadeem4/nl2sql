---
title: nl2sql Playground
emoji: 🗄️
colorFrom: indigo
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Ask a sample database in English, with your own API key
thumbnail: https://raw.githubusercontent.com/nadeem4/nl2sql/main/docs/assets/social-card.png
---

# nl2sql web app

Ask three small sample databases in plain English and watch the whole run: the
plan the model wrote, the checks it had to pass, the SQL, the rows, and what it
cost per step.

**Bring your own key.** This Space holds no API key. Open **Settings**, paste
your own OpenAI, Anthropic or OpenRouter key, and it stays in that browser tab:
it is sent with each question, used to answer that question, and stored nowhere
on the server. Closing the tab clears it. Without a key, the guided questions
still answer, from recorded runs labelled **Recorded run**; any other question
asks for a key. A chat keeps its history, and a follow-up works the same way.

**Your data never comes here.** The demo answers only from the three sample
databases baked into the image (a music store, its help desk and its website
analytics). They are opened read-only. To ask questions of your own data, run
it on your own machine:

```bash
pip install "nl2sql-cli[web]"
nl2sql demo   # starts nl2sql-api serve --demo and opens the browser
```

Questions are limited to 6 a minute and 30 a browser session. Settings are not
saved and the index cannot be rebuilt. Conversations, ratings and dashboards
live on the container's disk, which is wiped when the Space restarts.

Source and documentation: <https://github.com/nadeem4/nl2sql>.

---

## Deploying this Space (for the repository owner)

Everything the Space needs is in this one folder: the `Dockerfile` builds the
image with no build context from the repository, and the front-matter above is
the Space configuration. Nothing here holds a secret.

The front-matter's `short_description` and `thumbnail` are what this Space's
own link preview is made of; the thumbnail is read from raw GitHub, so the card
works before the Space has built. The image is generated -- regenerate it with
`python scripts/render_social_card.py`, described in
[the hosted demo docs](https://github.com/nadeem4/nl2sql/blob/main/docs/deployment/hosted-demo.md).

**Normally this is automatic, and only a release does it.** Every release
(merging the release pull request) publishes `nl2sql-engine` to PyPI, checks
that version installs and boots from PyPI, and then
`.github/workflows/publish_space.yml` creates the Space if it is missing,
mirrors this folder onto its root pinned to that version, and waits for the
build; a last job waits for the live URL to report the new version. A push to
`main` does not deploy. A hand run from the Actions tab with a `tag` redeploys
a release. It needs one repository secret, `HF_TOKEN`, holding a Hugging Face
write token. The steps below are the same thing by hand, for when that is not
available.

**1. Create the Space.** At <https://huggingface.co/new-space>, under the
`nadeem4nk` account:

| Field | Value |
| --- | --- |
| Owner | `nadeem4nk` |
| Space name | `nl2sql-demo` |
| License | MIT |
| SDK | **Docker** → *Blank* |
| Hardware | CPU basic (free) |
| Visibility | **Public** |

That gives <https://huggingface.co/spaces/nadeem4nk/nl2sql-demo>, empty.

**2. Add it as a remote**, from a clone of this repository:

```bash
git remote add space https://huggingface.co/spaces/nadeem4nk/nl2sql-demo
```

Pushing needs a Hugging Face access token with **write** permission
(<https://huggingface.co/settings/tokens>). Git asks for it as the password,
with `nadeem4nk` as the username; `huggingface-cli login` stores it for you.

**3. Push this folder as the Space root.** The Space expects its `Dockerfile`
and `README.md` at the top level, which is what this subtree push gives it:

```bash
git subtree push --prefix deploy/huggingface space main
```

The Space builds on push; watch the log on its **Logs** tab. A first build takes
a few minutes (installing the engine, generating the sample databases, indexing
them and baking in the embedding model). Once the build is green the
web app is live at <https://nl2sql.codewithnk.com> and at
<https://nadeem4nk-nl2sql-demo.hf.space>. The first is the Space's custom
domain: *Settings* -> *Custom domain* on the Space, plus a DNS `CNAME` from
`nl2sql` to `hf.space`; Hugging Face issues the certificate.

To deploy again after a change here, run the same `git subtree push`. Note that
a change to the *engine* or the *web app* does not touch this folder, so it
gives the push nothing to commit and the Space does not rebuild -- edit the
`ARG NL2SQL_SPEC=` line to the release you want, which is what the workflow
does for you. If the push is refused because the Space has commits of its own,
`git push space $(git subtree split --prefix deploy/huggingface main):main --force`
replaces its history with this folder's.

**4. Check it.** Open the Space, go to **Settings**, paste a key, and ask a
guided question. Without a key a guided question replays its recorded run (when
recordings ship) and any other question answers with **Add your API key in Settings**.

### Which engine version it builds

The `Dockerfile`'s `ARG NL2SQL_SPEC=`, `ARG NL2SQL_ENGINE_SPEC=` and
`ARG NL2SQL_API_SPEC=` lines name what the image installs: the command line app
(`nl2sql-cli`), the engine and the web app (`nl2sql-api`). A release deploy
rewrites all three to the version it published:

```dockerfile
ARG NL2SQL_SPEC="nl2sql-cli[web]==0.2.0"
ARG NL2SQL_ENGINE_SPEC="nl2sql-engine==0.2.0"
ARG NL2SQL_API_SPEC="nl2sql-api==0.2.0"
```

`SOURCE_SHA` at the Space root is the repository commit the deploy came from.
In the repository the spec is a GitHub archive of `main` and `SOURCE_SHA` says
`main`, which is what a local `docker build` and a hand-made
`git subtree push` get. `/api/v1/health` on the running Space reports the
installed engine and API versions.

### Settings on the Space

None are required. The image's command and the demo's config set them all:

| Setting | Where | Default | What it does |
| --- | --- | --- | --- |
| `--hosted` | the `CMD` (`nl2sql-api serve --demo --hosted`) | on | hosted mode; never run a public Space without it |
| `PORT` | a Space variable | `7860` | the port the Space routes to (`app_port` above must match) |
| `--questions-per-minute` | the `CMD` | `6` | rate limit per visitor |
| `--questions-per-session` | the `CMD` | `30` | cap per browser session |
| `NL2SQL_CONFIG` | the image | `/home/demo/demo/nl2sql.yaml` | the config `nl2sql init --demo` wrote |
| `settings.pipeline.timeout_s` | `settings.yaml` | `300` | how long one question may run |
| `settings.traces.mode` | `settings.yaml` | `always` | what the web app's **Trace and cost** drill-down reads. Every question writes a trace file to the container's own disk, which is wiped whenever the Space restarts; set it to `on_failure` to keep only the runs that went wrong |

**Never add an API key as a Space secret.** The whole point of hosted mode is
that the server has none; a key here would be spent by every visitor, and
`nl2sql-api serve --demo --hosted` refuses to start when a provider key variable is set
rather than use it.

## Testing the same image locally

```bash
cd deploy/huggingface
docker compose up --build
```

Then open <http://localhost:7860>. `docker compose` uses this same
`Dockerfile`, so what you see locally is what the Space runs.
