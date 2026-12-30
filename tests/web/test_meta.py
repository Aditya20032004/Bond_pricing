"""GET /api/meta (WEBAPP.md sections 3 and 8).

The registries reported here must be the engine's live registries -- the test
imports the same listing functions and asserts exact equality, so a hardcoded
or stale list inside the route fails.
"""
import sys

import fastapi
import uvicorn

from yubi_bond.calendars import list_calendars
from yubi_bond.daycount import list_day_counts
from yubi_bond.instruments import list_instrument_types
from yubi_bond.model import _CONVENTIONS, _FREQS
from yubi_bond.yields import list_yield_conventions


def test_meta_registries_mirror_engine(client):
    body = client.get("/api/meta").json()
    assert body["day_counts"] == list_day_counts()
    assert body["calendars"] == list_calendars()
    assert body["yield_conventions"] == list_yield_conventions()
    assert body["instrument_types"] == list_instrument_types()
    assert body["business_day_conventions"] == list(_CONVENTIONS)
    assert body["frequencies"] == list(_FREQS)


def test_meta_limits_match_webapp_section5(client):
    body = client.get("/api/meta").json()
    assert body["limits"] == {
        "max_body_bytes": 5 * 1024 * 1024,
        "max_batch_bonds": 10000,
        "max_corpus_n": 20000,
    }


def test_meta_library_versions(client):
    body = client.get("/api/meta").json()
    versions = body["versions"]
    assert versions["python"] == sys.version.split()[0]
    assert versions["fastapi"] == fastapi.__version__
    assert versions["uvicorn"] == uvicorn.__version__
    # numpy / quantlib are optional (CONVENTIONS): null when not installed.
    for name in ("numpy", "quantlib"):
        assert name in versions
        assert versions[name] is None or isinstance(versions[name], str)


def test_meta_deterministic_bytes(client):
    b1 = client.get("/api/meta").content
    b2 = client.get("/api/meta").content
    assert b1 == b2