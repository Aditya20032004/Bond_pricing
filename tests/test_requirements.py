"""Pin-drift guard for the dependency files (STEP C1).

Every ``name==version`` pin in requirements.txt (runtime), requirements-dev.txt
(dev/test) and requirements-web.txt (web-only) must equal the version of that
distribution installed in the running interpreter (importlib.metadata). The
web file is skipped when fastapi is not installed -- the core suite passes
without web dependencies (WEBAPP.md section 1). Versions were set from
`uv pip freeze --python .venv/bin/python` (the venv carries no pip); this test
catches future drift between a pin and the environment.
"""
from __future__ import annotations

import importlib.metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = ("requirements.txt", "requirements-dev.txt", "requirements-web.txt")


def _pins(path: Path) -> list[tuple[str, str]]:
    """Parse ``name==version`` pins; skip comments, blank and -r include lines."""
    pins: list[tuple[str, str]] = []
    text = path.read_text(encoding="utf-8")
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        parts = line.split("==")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            pytest.fail(f"{path.name}:{lineno}: not a name==version pin: {raw!r}")
        pins.append((parts[0].strip(), parts[1].strip()))
    if not pins:
        pytest.fail(f"{path.name}: no pins found -- parser or file problem")
    return pins


def _installed(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


@pytest.mark.parametrize("fname", FILES)
def test_every_pin_equals_installed_version(fname):
    if fname == "requirements-web.txt" and _installed("fastapi") is None:
        pytest.skip("fastapi not installed -- web deps are optional")
    for name, pinned in _pins(ROOT / fname):
        installed = _installed(name)
        if installed is None:
            pytest.fail(
                f"{fname}: {name}=={pinned} is pinned but {name} is not installed"
            )
        assert installed == pinned, (
            f"{fname}: pin {name}=={pinned} but {name} {installed} is installed"
        )