"""
Regression guard for the 2026-12-06 signup 502s.

A single slow client (a phone downloading the landing video) blocked the only
sync gunicorn worker, and Render's proxy answered 502 to everyone else.
"""
import os
import runpy
import socket
import subprocess
import sys
import textwrap
import time
import threading
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONF = ROOT / "gunicorn.conf.py"


def test_gunicorn_config_uses_threads():
    cfg = runpy.run_path(str(CONF))
    assert cfg["worker_class"] == "gthread"
    assert cfg["threads"] >= 2
    assert cfg["timeout"] >= 30


def test_thread_count_is_configurable_but_never_below_two(monkeypatch):
    monkeypatch.setenv("GUNICORN_THREADS", "0")
    assert runpy.run_path(str(CONF))["threads"] == 2
    monkeypatch.setenv("GUNICORN_THREADS", "16")
    assert runpy.run_path(str(CONF))["threads"] == 16


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.mark.skipif(sys.platform == "win32", reason="gunicorn runs on Linux/macOS only")
def test_slow_download_does_not_block_other_requests(tmp_path):
    """One worker, one slow request: a second request must still be answered quickly."""
    app = tmp_path / "slowapp.py"
    app.write_text(textwrap.dedent("""
        import time
        def application(environ, start_response):
            start_response("200 OK", [("Content-Type", "text/plain")])
            if environ["PATH_INFO"] == "/slow":
                time.sleep(6)
            return [b"ok"]
    """))
    port = _free_port()
    env = {**os.environ, "WEB_CONCURRENCY": "1", "PYTHONPATH": str(tmp_path)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "gunicorn", "-c", str(CONF), "--bind", f"127.0.0.1:{port}", "slowapp:application"],
        cwd=str(tmp_path), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/", timeout=1).read()
                break
            except OSError:
                time.sleep(0.2)
        slow = threading.Thread(target=lambda: urllib.request.urlopen(base + "/slow", timeout=20).read())
        slow.start()
        time.sleep(0.5)
        started = time.monotonic()
        assert urllib.request.urlopen(base + "/", timeout=5).read() == b"ok"
        assert time.monotonic() - started < 2, "fast request waited behind the slow one"
        slow.join()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
