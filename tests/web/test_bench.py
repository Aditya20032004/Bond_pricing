"""GET /api/bench (WEBAPP.md sections 3 and 8).

Read-only: serves out/bench.json when it exists, 404 not_run otherwise --
the endpoint never runs a benchmark and never writes files.  BENCH_PATH is
a module-level constant so tests can point it at temporary files; the real
out/bench.json is exercised when present.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from yubi_web import routes_data
from yubi_web.app import create_app

REPO_BENCH = Path(__file__).resolve().parents[2] / "out" / "bench.json"


def test_bench_missing_404_not_run(client, monkeypatch, tmp_path):
    monkeypatch.setattr(routes_data, "BENCH_PATH", tmp_path / "absent.json")
    r = client.get("/api/bench")
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["type"] == "not_run"  # section 3: the 404 identifier
    assert "not found" in err["message"]


def test_bench_returns_file_contents(client, monkeypatch, tmp_path):
    payload = {"generated_by": "test", "count": 1,
               "metrics": [{"name": "bullet_dirty", "n": 100}]}
    bench = tmp_path / "bench.json"
    bench.write_text(json.dumps(payload))
    monkeypatch.setattr(routes_data, "BENCH_PATH", bench)
    r = client.get("/api/bench")
    assert r.status_code == 200
    assert r.json() == json.loads(bench.read_text())
    r2 = client.get("/api/bench")
    assert r2.content == r.content  # deterministic bytes (section 8)


def test_bench_invalid_json_500(client, monkeypatch, tmp_path):
    bench = tmp_path / "bench.json"
    bench.write_text("{not json")
    monkeypatch.setattr(routes_data, "BENCH_PATH", bench)
    # raise_server_exceptions=False: the app's own handler answers with 500
    # (same pattern as tests/web/test_errors.py's unexpected-exception test).
    c = TestClient(create_app(), raise_server_exceptions=False)
    r = c.get("/api/bench")
    assert r.status_code == 500  # corrupted server-side state, not caller fault
    assert r.json()["error"]["type"] == "InternalError"


def test_bench_real_file_when_present(client):
    if not REPO_BENCH.is_file():
        pytest.skip("out/bench.json absent (run `make bench` to create it)")
    r = client.get("/api/bench")
    assert r.status_code == 200
    assert r.json() == json.loads(REPO_BENCH.read_text())