"""Provider, model and LLM-node knowledge lives in ``nl2sql.llm``, not the CLI.

The SDK, the REST API and evaluation need the same facts the CLI does: which
env var a provider reads, which models are verified, which agent each LLM node
runs on. They are defined once, next to ``PROVIDER_PRESETS``.
"""
from nl2sql.llm.providers import LLM_AGENTS


def test_feedback_names_each_node_by_its_agent():
    from nl2sql.feedback.record import models_by_node

    calls = [{"node": node, "model": "m"} for node in LLM_AGENTS]
    configs = {agent: {"provider": f"p-{agent}"} for agent in LLM_AGENTS.values()}
    out = models_by_node({"usage": {"calls": calls}}, configs)
    assert {node: v["provider"] for node, v in out.items()} == {n: f"p-{a}" for n, a in LLM_AGENTS.items()}
