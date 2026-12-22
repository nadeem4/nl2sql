"""`nl2sql serve` and `nl2sql demo` are launchers: they start `nl2sql_api serve` and get out of the way."""
import os
import signal
import socket
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from nl2sql_cli.main import app

runner = CliRunner()


class _Child:
    """Stands in for the server process."""

    def __init__(self, argv, flags, interrupts=0, code=0):
        self.argv, self.flags, self.code = argv, flags, code
        self.interrupts = interrupts
        self.signals, self.finished, self.terminated, self.kwargs = [], False, False, {}

    def poll(self):
        return 0 if self.finished else None

    def wait(self):
        if self.interrupts:
            self.interrupts -= 1
            raise KeyboardInterrupt
        self.finished = True
        return self.code

    def terminate(self):
        self.terminated = True
        self.finished = True

    def send_signal(self, number):
        self.signals.append(number)


class _Started(list):
    interrupts = 0
    code = 0


@pytest.fixture
def started(monkeypatch):
    """Every child the launcher starts; the port counts as free and the page as up at once."""
    children = _Started()

    def popen(argv, creationflags=0, **kwargs):
        child = _Child(argv, creationflags, interrupts=children.interrupts, code=children.code)
        child.kwargs = kwargs
        children.append(child)
        return child

    monkeypatch.setattr("nl2sql_cli.commands.serve.subprocess.Popen", popen)
    monkeypatch.setattr("nl2sql_cli.commands.serve._wait_until_up", lambda url, child: True)
    monkeypatch.setattr("nl2sql_cli.commands.serve._listening", lambda host, port: False)
    monkeypatch.setattr("nl2sql_cli.commands.serve.importlib.util.find_spec", lambda name: object())
    return children


def _launched(*tail):
    return [sys.executable, "-m", "nl2sql_api", "serve", *tail]


def test_demo_is_a_launcher(started, monkeypatch, tmp_path):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)

    result = runner.invoke(app, ["demo", "--dir", str(tmp_path / "d"), "--host", "127.0.0.1", "--port", "9001"])

    assert result.exit_code == 0, result.output
    assert [c.argv for c in started] == [_launched(
        "--demo", "--dir", str(tmp_path / "d"), "--host", "127.0.0.1", "--port", "9001")]
    assert opened == ["http://127.0.0.1:9001/"]


@pytest.mark.parametrize("command", [["demo"], ["serve", "--demo"]])
def test_demo_is_serve_demo_on_the_servers_default_port(started, command):
    result = runner.invoke(app, [*command, "--no-browser"])

    assert result.exit_code == 0, result.output
    assert started[0].argv == _launched(
        "--demo", "--dir", "nl2sql-demo", "--host", "127.0.0.1", "--port", "8000")


@pytest.mark.parametrize("command, config", [
    (["serve", "--config", "x.yaml"], ["--config", "x.yaml"]),
    (["--config", "x.yaml", "serve"], ["--config", "x.yaml"]),
    (["serve"], []),  # the server resolves NL2SQL_CONFIG, then ./nl2sql.yaml
])
def test_serve_passes_the_config_it_was_given(started, command, config):
    result = runner.invoke(app, [*command, "--no-browser"])

    assert result.exit_code == 0, result.output
    assert started[0].argv == _launched(*config, "--host", "127.0.0.1", "--port", "8000")


@pytest.mark.parametrize("command", [["serve", "--config", "elsewhere/nl2sql.yaml"], ["demo"]])
def test_the_env_file_is_left_to_the_server(started, monkeypatch, tmp_path, command):
    """A `.env` loaded here would win over the served project's own: the server never overrides a variable."""
    (tmp_path / "nl2sql.yaml").write_text("version: 2\n", encoding="utf-8")
    (tmp_path / ".env").write_text("NL2SQL_OTHER_PROJECT=1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NL2SQL_CONFIG", raising=False)

    assert runner.invoke(app, [*command, "--no-browser"]).exit_code == 0

    assert "NL2SQL_OTHER_PROJECT" not in os.environ


@pytest.mark.parametrize("command", [["serve", "--config", "x.yaml", "--demo"], ["--config", "x.yaml", "demo"]])
def test_a_config_together_with_the_demo_is_refused(started, command):
    result = runner.invoke(app, command)

    assert result.exit_code == 1
    assert "[ERROR] --config and --demo cannot be used together" in result.output.splitlines()
    assert started == []


def test_the_launcher_does_not_open_a_browser_when_told_not_to(started, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)

    assert runner.invoke(app, ["demo", "--no-browser"]).exit_code == 0

    assert opened == []


def test_the_launcher_exits_with_the_childs_code(started):
    started.code = 3

    assert runner.invoke(app, ["demo", "--no-browser"]).exit_code == 3


def test_launcher_forwards_ctrl_c(started):
    started.interrupts = 1

    result = runner.invoke(app, ["demo", "--no-browser"])

    assert result.exit_code == 0, result.output
    expected = signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT
    assert started[0].signals == [expected]
    if sys.platform == "win32":
        assert started[0].flags == subprocess.CREATE_NEW_PROCESS_GROUP


def test_a_busy_port_stops_the_launcher_before_it_starts_a_server(monkeypatch):
    started = []
    monkeypatch.setattr("nl2sql_cli.commands.serve.subprocess.Popen", lambda *a, **k: started.append(a))
    monkeypatch.setattr("nl2sql_cli.commands.serve.importlib.util.find_spec", lambda name: object())
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]

        result = runner.invoke(app, ["serve", "--port", str(port), "--no-browser"])

    assert result.exit_code == 1
    assert f"[ERROR] Port {port} is already in use; choose another with --port." in result.output.splitlines()
    assert started == []


@pytest.mark.parametrize("command", ["demo", "serve"])
def test_without_nl2sql_api_it_prints_the_install_line(monkeypatch, command):
    monkeypatch.setattr("nl2sql_cli.commands.serve.importlib.util.find_spec", lambda name: None)
    started = []
    monkeypatch.setattr("nl2sql_cli.commands.serve.subprocess.Popen", lambda *a, **k: started.append(a))

    result = runner.invoke(app, [command])

    assert result.exit_code == 1
    assert 'pip install "nl2sql-cli[web]"' in " ".join(result.output.split())
    assert started == []


def test_on_posix_the_child_gets_its_own_session_and_one_sigint(started, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr("nl2sql_cli.commands.serve.os", SimpleNamespace(name="posix"))
    started.interrupts = 1

    assert runner.invoke(app, ["demo", "--no-browser"]).exit_code == 0

    assert started[0].kwargs == {"start_new_session": True}
    assert started[0].signals == [signal.SIGINT]


def test_the_child_is_terminated_when_the_launcher_is_left_early(started, monkeypatch):
    monkeypatch.setattr("webbrowser.open", lambda url: (_ for _ in ()).throw(RuntimeError("no browser")))

    runner.invoke(app, ["demo"])

    assert started[0].terminated
