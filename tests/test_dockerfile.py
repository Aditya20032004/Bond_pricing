"""Dockerfile contract test (STEP C1).

Docker is NOT installed in this environment, so this test does not build or
run the image. It SIMULATES the image CONTENTS only: it parses the
Dockerfile, materialises exactly the paths named in the COPY lines into a
temporary directory, applies the PYTHONPATH the Dockerfile sets (mapped to
that directory), and runs the CMD's command there with the project venv
interpreter. The base image (python:3.10.22-slim) and the `pip install` layer
are NOT exercised -- what is verified is that the copied file set is complete
enough for the CMD's pipeline to exit 0 within 120 seconds.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "Dockerfile"
VENV_PY = ROOT / ".venv" / "bin" / "python"
TIMEOUT_S = 120


def _dockerfile_text() -> str:
    assert DOCKERFILE.exists(), "Dockerfile missing from the repo root"
    return DOCKERFILE.read_text(encoding="utf-8")


def test_from_pinned_to_exact_patch_tag():
    text = _dockerfile_text()
    m = re.search(r"^FROM\s+(\S+)", text, re.M)
    assert m is not None, "no FROM instruction in the Dockerfile"
    image = m.group(1)
    assert re.fullmatch(r"python:(\d+\.\d+\.\d+)-slim", image), (
        f"base image must pin an exact patch tag (python:X.Y.Z-slim); got {image!r}"
    )


def _copy_sources(text: str) -> list[str]:
    sources: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.upper().startswith("COPY "):
            continue
        tokens = line.split()
        assert len(tokens) >= 3, f"malformed COPY line: {raw!r}"
        sources.extend(tokens[1:-1])  # last token is the destination
    assert sources, "no COPY instructions in the Dockerfile"
    return sources


def test_cmd_pipeline_exits_zero_in_copied_contents(tmp_path):
    text = _dockerfile_text()

    # materialise ONLY the paths named in the COPY lines
    for src in _copy_sources(text):
        rel = src.rstrip("/")
        src_path = ROOT / rel
        assert src_path.exists(), f"COPY source missing in repo: {src!r}"
        dest = tmp_path / rel
        if src_path.is_dir():
            shutil.copytree(src_path, dest)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dest)

    # apply the PYTHONPATH the Dockerfile sets, mapped to the temp dir
    m = re.search(r"PYTHONPATH=(\S+)", text)
    assert m is not None, "the Dockerfile sets no PYTHONPATH"
    pythonpath = m.group(1)
    if pythonpath.startswith("/app"):
        pythonpath = str(tmp_path) + pythonpath[len("/app"):]

    # run the CMD's command with the venv interpreter
    assert VENV_PY.exists(), "project venv interpreter missing (.venv/bin/python)"
    cm = re.search(r"^CMD\s+(\[.*\])\s*$", text, re.M)
    assert cm is not None, "no exec-form CMD in the Dockerfile"
    cmd = json.loads(cm.group(1))
    assert isinstance(cmd, list) and cmd and cmd[0] == "python", (
        f"CMD must be exec-form starting with python; got {cmd!r}"
    )

    env = dict(os.environ)
    env["PYTHONPATH"] = pythonpath
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [str(VENV_PY), *cmd[1:]],
            cwd=tmp_path,
            env=env,
            timeout=TIMEOUT_S,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"CMD did not exit within {TIMEOUT_S}s")
    elapsed = time.perf_counter() - t0
    assert proc.returncode == 0, (
        f"CMD exited {proc.returncode} after {elapsed:.1f}s\n"
        f"stdout tail: {(proc.stdout or '')[-400:]}\n"
        f"stderr tail: {(proc.stderr or '')[-400:]}"
    )
    # the pipeline really ran end-to-end: it writes out/report.html + out/timing.json
    assert (tmp_path / "out" / "report.html").exists(), "out/report.html not written"
    assert (tmp_path / "out" / "timing.json").exists(), "out/timing.json not written"