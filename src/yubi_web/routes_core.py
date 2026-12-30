"""Core endpoints: GET /api/health and GET /api/meta (WEBAPP.md sections 1, 3).

Both are read-only introspection: health is the W5 smoke run's first request,
meta reports the engine's live registries, the section-5 request limits and
the library versions (optional libraries report null when not installed).
"""
from __future__ import annotations

import importlib
import sys

from fastapi import APIRouter, Response

from yubi_bond.calendars import list_calendars
from yubi_bond.daycount import list_day_counts
from yubi_bond.instruments import list_instrument_types
from yubi_bond.model import _CONVENTIONS, _FREQS
from yubi_bond.yields import list_yield_conventions

from .schemas import REQUEST_LIMITS, json_response

router = APIRouter(prefix="/api")


def _library_versions() -> dict:
    """Library versions for /api/meta (section 3).

    numpy and quantlib are optional dependencies (CONVENTIONS), so a missing
    one reports JSON null rather than failing the request.
    """
    import fastapi
    import uvicorn

    versions = {
        "python": sys.version.split()[0],
        "fastapi": fastapi.__version__,
        "uvicorn": uvicorn.__version__,
    }
    for name in ("numpy", "quantlib"):
        try:
            mod = importlib.import_module(name)
            versions[name] = getattr(mod, "__version__", None)
        except ImportError:
            versions[name] = None
    return versions


@router.get("/health")
def get_health() -> Response:
    """Liveness probe -- exact body {"status": "ok"}, nothing else."""
    return json_response({"status": "ok"})


@router.get("/meta")
def get_meta() -> Response:
    """Registry introspection: every registered name, limits, versions."""
    return json_response(
        {
            "day_counts": list_day_counts(),
            "calendars": list_calendars(),
            "yield_conventions": list_yield_conventions(),
            "instrument_types": list_instrument_types(),
            "business_day_conventions": list(_CONVENTIONS),
            "frequencies": list(_FREQS),
            "limits": REQUEST_LIMITS,
            "versions": _library_versions(),
        }
    )