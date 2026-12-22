import pathlib
import sys

import pytest
from demo_support import build_demo_project

# The unit test files import helpers from each other across these two folders.
sys.path += [str(pathlib.Path(__file__).parent / part) for part in ("unit", "unit/chat")]

_INTEGRATION_DIRS = (
    "packages/nl2sql/tests/integration/",
    "packages/nl2sql/tests/e2e/",
)
_REALDB_DIR = "packages/nl2sql/tests/realdb/"


def pytest_collection_modifyitems(config, items):
    """Mark the engine integration and end-to-end tests as needing external resources.

    Everything under ``tests/integration/`` needs something a bare checkout
    does not have: the generated demo SQLite databases, or the downloaded ONNX
    embedding model. That is what ``integration`` means. ``tests/e2e/`` needs
    the same -- it generates a lite demo project and indexes it with the local
    embedder -- so it carries the marker too. Whether a test also needs a paid
    API key is a separate axis, carried by the ``llm`` marker that individual
    modules declare for themselves; the end-to-end tests deliberately avoid it
    by driving the graph through ``nl2sql.testing.fake_llm``.

    Deliberately matched on the exact engine paths -- the sqlite-backed
    integration tests under ``tests/adapters/`` and ``tests/sqlalchemy_base/``
    need none of that and stay selected.

    Everything under ``tests/realdb/`` needs the real-database test bed
    (``testbed/docker-compose.yml``) and is marked ``realdb``.
    """
    for item in items:
        path = str(item.fspath).replace("\\", "/")
        if any(directory in path for directory in _INTEGRATION_DIRS):
            item.add_marker(pytest.mark.integration)
        if _REALDB_DIR in path:
            item.add_marker(pytest.mark.realdb)


@pytest.fixture(scope="session")
def demo_project(tmp_path_factory):
    """A demo project written by ``nl2sql init --demo`` and indexed once; see ``build_demo_project``."""
    return build_demo_project(tmp_path_factory.mktemp("demo"))
