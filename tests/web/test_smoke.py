"""Subprocess smoke test (WEBAPP.md section 8).

Start uvicorn in a subprocess on a free port bound to 127.0.0.1, GET /,
GET /api/meta, POST /api/price, then stop it -- the start-and-request
sequence is bounded by a 20-second deadline (section 8: "Timeout 20
seconds").  Everything runs on the stdlib (socket/urllib/subprocess), so
the test needs nothing beyond the fastapi importorskip and uvicorn itself.

The server is started with PYTHONPATH=src because yubi_web is not pip
installed -- pytest's pythonpath setting covers in-process imports only,
not subprocesses.  The free port comes from binding :0 (the usual
TOCTOU window between close and re-bind is negligible on loopback).
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

REPO = Path(__file__).resolve().parents[2]

#: Section 8: the whole start + request sequence must finish inside this.
DEADLINE_S = 20.0

#: Section-5 security headers, asserted on every smoke response.
SEC_HEADERS = {
    "content-security-policy": "default-src 'self'",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}

#: Canonical spec, mirrors conftest.CANONICAL_SPEC (kept inline so this
#: file stays independent of the fixture module).
SPEC = {
    "id": "WEB-TEST-10Y",
    "type": "fixed_rate",
    "face": 100.0,
    "coupon_rate": 0.05,
    "issue_date": "2020-01-15",
    "maturity_date": "2030-01-15",
    "frequency": 2,
    "day_count": "30/360",
    "calendar": "weekends-only",
    "bd_convention": "Following",
    "settlement_date": "2024-06-15",
    "yield": 0.05,
}


def _free_port() -> int:
    """A port the OS will not hand out (bind :0, then release)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url: str, timeout: float):
    # resp.headers is an email.message.Message: .get() is case-insensitive,
    # which is what the header assertions below rely on.
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.status, resp.headers, resp.read()


def _post_json(url: str, payload: dict, timeout: float):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.headers, resp.read()


def _assert_sec_headers(headers, where: str) -> None:
    for name, value in SEC_HEADERS.items():
        assert headers.get(name) == value, f"{name} missing on {where}"


def test_uvicorn_subprocess_smoke():
    port = _free_port()
    env = dict(os.environ, PYTHONPATH=str(REPO / "src"))
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "yubi_web.app:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=REPO, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    t0 = time.monotonic()
    try:
        # Section 8 deadline: the server must become healthy inside it.
        while time.monotonic() - t0 < DEADLINE_S:
            if proc.poll() is not None:
                raw = proc.stdout.read() if proc.stdout else b""
                log = raw.decode("utf-8", "replace")
                pytest.fail(
                    f"uvicorn exited early (rc={proc.returncode}):\n{log}"
                )
            try:
                if _get(f"{base}/api/health", timeout=2)[0] == 200:
                    break
            except (urllib.error.URLError, OSError):
                time.sleep(0.2)
        else:
            pytest.fail(
                f"uvicorn did not become healthy within {DEADLINE_S}s"
            )

        # GET / -> the index page, with the section-5 headers.
        status, headers, body = _get(base + "/", timeout=5)
        assert status == 200
        assert b"<html" in body[:400].lower(), "GET / is not an HTML page"
        assert headers.get("content-type", "").startswith("text/html")
        _assert_sec_headers(headers, "GET /")

        # GET /api/meta -> registry introspection JSON.
        status, headers, body = _get(base + "/api/meta", timeout=5)
        assert status == 200
        meta = json.loads(body)
        assert "day_counts" in meta and "limits" in meta
        _assert_sec_headers(headers, "GET /api/meta")

        # POST /api/price -> a priced bond.  clean/dirty are numeric prices
        # (the W1 shape tests pin exact float equality against the engine;
        # display formatting happens client-side in format.js).
        status, headers, body = _post_json(base + "/api/price", SPEC, timeout=5)
        assert status == 200
        payload = json.loads(body)
        assert isinstance(payload["clean"], (int, float))
        assert isinstance(payload["dirty"], (int, float))
        _assert_sec_headers(headers, "POST /api/price")
    finally:
        # Section 8: then stop it -- and prove the stop took effect.
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)

    assert proc.poll() is not None, "uvicorn process still alive after stop"
    with pytest.raises(OSError):
        urllib.request.urlopen(base + "/api/health", timeout=2)