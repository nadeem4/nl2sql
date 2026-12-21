"""Every config the CLI writes defaults OpenAI to gpt-5.4.

gpt-4o's 30,000 tokens-per-minute limit on the owner's account was below a
single question with one retry (about 33.5k tokens). gpt-5.4 has 500,000 and
accepts ``temperature=0``, so ``nl2sql init`` and the demo can keep sending it.
"""
import yaml

from nl2sql.config import init_project


def test_the_demo_writes_gpt_5_4_with_temperature_zero(tmp_path):
    init_project(tmp_path, demo=True)
    llm = yaml.safe_load((tmp_path / "llm.yaml").read_text(encoding="utf-8"))
    assert llm["model"] == "gpt-5.4"
    assert llm["temperature"] == 0.0
