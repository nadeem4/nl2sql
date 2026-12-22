"""`nl2sql serve` and `nl2sql demo`: start `nl2sql-api serve` and open the browser on it.

The web app and the server live in ``nl2sql-api``. This module only checks that package is
installed, runs ``python -m nl2sql_api serve`` as a child process, opens the page once the server answers,
and forwards Ctrl+C to the child. It imports nothing of the API.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from typing import Optional

from nl2sql_cli.common.decorators import handle_cli_errors
from nl2sql_cli.console import print_error

INSTALL_HINT = 'The web app comes with nl2sql-api (the web extra): pip install "nl2sql-cli[web]"'

# The first start writes the demo project and builds its index, which can take a few minutes.
START_TIMEOUT = 300


def _wait_until_up(url: str, child) -> bool:
    """True once ``url`` answers; False if the child exits or ``START_TIMEOUT`` passes first."""
    deadline = time.monotonic() + START_TIMEOUT
    while child.poll() is None and time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.5)
    return False


def _listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


@handle_cli_errors
def serve_command(config: Optional[pathlib.Path], demo: bool, directory: pathlib.Path, host: str, port: int,
                  no_browser: bool) -> None:
    if demo and config is not None:
        print_error("--config and --demo cannot be used together")
        raise SystemExit(1)
    if importlib.util.find_spec("nl2sql_api") is None:
        print_error(INSTALL_HINT)
        raise SystemExit(1)
    address = "127.0.0.1" if host == "0.0.0.0" else host
    # Another server there would answer the readiness poll, and the browser would open on it.
    if _listening(address, port):
        print_error(f"Port {port} is already in use; choose another with --port.")
        raise SystemExit(1)

    argv = [sys.executable, "-m", "nl2sql_api", "serve"]
    if demo:
        argv += ["--demo", "--dir", str(directory)]
    elif config is not None:
        argv += ["--config", str(config)]
    argv += ["--host", host, "--port", str(port)]
    # The child gets its own process group (Windows) or session (POSIX), so Ctrl+C reaches only this launcher,
    # which forwards it once.
    own = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    child = subprocess.Popen(argv, **own)
    url = f"http://{address}:{port}/"
    try:
        if not no_browser and _wait_until_up(url, child):
            webbrowser.open(url)
        code = child.wait()
    except KeyboardInterrupt:
        child.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
        code = child.wait()
    finally:
        if child.poll() is None:  # the launcher is leaving by any other road: never leave the server behind
            child.terminate()
            child.wait()
    raise SystemExit(code)
