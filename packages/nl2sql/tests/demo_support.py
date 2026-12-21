from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

CLI = [sys.executable, "-m", "nl2sql_cli.main"]

# The variables a 0.4 run read; none of them means anything to 0.5, so a test
# environment drops them rather than let one leak in from the shell.
PROVIDER_KEYS = ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY")


def _base_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in PROVIDER_KEYS + ("NL2SQL_CONFIG",)}
    env.update({"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})
    return env


# What the session demo project holds at ``.nl2sql`` once it is indexed: a file,
# so anything that opens the shared store fails at once instead of racing.
SHARED_STORE_GUARD = """The session demo project's index and state store were moved out of this folder.
A test opening them shared one state.db with every other test, and CI failed
with "disk I/O error" in whichever test ran next. Give the test its own copy:
project_config(..., storage=private_storage(demo_project, tmp_path / "store")),
or copy_demo(demo_project, tmp_path / "demo") for a whole project.
"""

def _pristine(root: Path) -> Path:
    """Where the session demo project's indexed ``.nl2sql`` is kept; nothing opens it."""
    return root.parent / f"{root.name}-store"


def build_demo_project(root: Path) -> Path:
    """``nl2sql init --demo`` into ``root``, indexed locally (no key), its store moved aside.

    The index, verified queries included, is built into ``<root>/.nl2sql`` and
    then moved aside, leaving a file of that name (``SHARED_STORE_GUARD``): no
    test may open the shared store. Tests run against variants of its
    ``nl2sql.yaml`` written by ``project_config``, each on a private copy of
    the store (``private_storage``), or on a whole copy (``copy_demo``).
    """
    env = _base_env()
    subprocess.run(CLI + ["init", "--demo", str(root)], env=env, check=True, timeout=300)
    subprocess.run(CLI + ["--config", str(root / "nl2sql.yaml"), "index"], cwd=root, env=env,
                   check=True, timeout=900)
    shutil.move(str(root / ".nl2sql"), str(_pristine(root)))
    (root / ".nl2sql").write_text(SHARED_STORE_GUARD, encoding="utf-8")
    return root


def fake_llm_section(base_url: str, model: str = "gpt-4o", **fields: Any) -> dict:
    """The ``llm`` section pointing every agent at a ``FakeLLMServer``."""
    return {"provider": "openai", "model": model, "temperature": 0.0, "base_url": base_url,
            "api_key": "${env:OPENAI_API_KEY}", **fields}


def project_config(root: Path, name: str, *, llm: dict, curated: Any = False,
                   settings: Optional[Dict[str, Any]] = None, policies: Optional[dict] = None,
                   storage: Optional[Path] = None, api: Optional[dict] = None) -> Path:
    """Write ``<root>/<name>``: an ``nl2sql.yaml`` over the demo project's datasources and index.

    The demo's datasources, embeddings and policies are included by file. The
    plan cache is off unless ``settings`` turns it on: a store reused by a
    second run would otherwise skip the planner the recorded rules expect. Curated answers are off unless ``curated``:
    ``True`` includes the demo's ``curated.yaml``, a dict is the section inline.
    ``storage`` names a private store (see ``private_storage``); without it the
    config points at the demo's ``.nl2sql``, which no run can open.
    """
    merged: Dict[str, Any] = {"pipeline": {"plan_cache": False}}
    for group, values in (settings or {}).items():
        merged[group] = {**merged.get(group, {}), **values} if isinstance(values, dict) else values
    document: Dict[str, Any] = {
        "version": 2,
        "datasources": {"file": "datasources/"},
        "llm": llm,
        "embeddings": {"file": "embeddings.yaml"},
        "policies": policies if policies is not None else {"file": "policies.yaml"},
        "storage": {"path": str(storage)} if storage is not None else {"file": "storage.yaml"},
        "settings": merged,
    }
    if isinstance(curated, dict):
        document["curated"] = curated
    elif curated:
        document["curated"] = {"file": "curated.yaml"}
    if api is not None:
        document["api"] = api
    path = root / name
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return path


def private_storage(root: Path, target: Path) -> Path:
    """A copy of the demo's index and state store at ``target``: every run needs its own."""
    shutil.copytree(_pristine(root) / "index", target / "index")
    shutil.copy2(_pristine(root) / "state.db", target / "state.db")
    return target


def copy_demo(root: Path, target: Path) -> Path:
    """A copy of the whole demo project at ``target``, with its own index and state store."""
    shutil.copytree(root, target, ignore=lambda folder, names: [".nl2sql"] if Path(folder) == root else [])
    private_storage(root, target / ".nl2sql")
    return target
