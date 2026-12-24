# Releases

What each release is for, in plain words. The full list of commits is in
[`CHANGELOG.md`](https://github.com/nadeem4/nl2sql/blob/main/CHANGELOG.md).
How a release is cut is in [Releasing](../contribute/releasing.md).

- [0.11.0](0.11.0.md): the demo answers every guided question with no key, a clearer chat page, dashboards that fill and fit, `nl2sql serve`, and a fresh install that works again.
- [0.10.0](0.10.0.md): the apps: a React web app in `nl2sql-api`, the full v1 REST API, saved answers and a guided dashboard builder, `nl2sql chat`, and the CLI in its own `nl2sql-cli` package.
- [0.9.1](0.9.1.md): better answers on large schemas: model-picked tables, joins across partitioned tables, date differences, split questions in the shape asked, and a fairer eval scorer.
- [0.9.0](0.9.0.md): Wave C: model-led conversations with chat tools, automatic charts and diagrams, dashboards in workspaces with token-free refresh, `nl2sql launch`, and MCP over HTTP with API keys.
- [0.8.0](0.8.0.md): Wave B: business knowledge in the index and prompts, a review queue, a schema profiler, clarifying questions, "why this answer" and a cost guard.
- [0.7.0](0.7.0.md): Wave A: events and observers, hooks and approval, `nl2sql eval` with a regression gate, five-signal routing, answer sanity checks, cost caps, schema drift and an MCP server.
- [0.6.0](0.6.0.md): a real-database test bed, adapter SDK v2 and its conformance kit, four storage slots, OpenAI-compatible providers and allow/deny policy globs.
- [0.5.0](0.5.0.md): Configuration v2, one `nl2sql.yaml`, an extension registry, a namespaced Python API and per-engine config; a clean break from 0.4.
- [0.4.1](0.4.1.md): admin-only REST routes, opt-in enrichment, schema-aware policies and a datasource that fails no longer stops startup.
- [0.4.0](0.4.0.md): curated answers, where a question that matches a verified query runs its reviewed SQL and is labelled verified.
- [0.3.0](0.3.0.md): results at any size, paged and downloadable, with a 20-row preview for the answer and a streamed run.
- [0.2.4](0.2.4.md): a cached plan is reused only on the day it was made, so relative dates stay current.
- [0.2.3](0.2.3.md): the model knows today's date and its data, and wrong or empty queries are retried or explained.
- [0.2.2](0.2.2.md): correct answers or clear refusals for multi-sub-query questions, and the demo at nl2sql.codewithnk.com.
- [0.2.1](0.2.1.md): the release image on Python 3.12, and a reliable Space deploy.
- [0.2.0](0.2.0.md): the hosted demo, with or without a key, and `pip install "nl2sql-engine[demo]"`.
- [0.1.2](0.1.2.md): a merged release PR publishes to PyPI on its own.
- [0.1.1](0.1.1.md): fixes for `nl2sql doctor`, the Docker demo, pipeline errors and the API image.
- [0.1.0](0.1.0.md): the first release, as three packages on PyPI.
