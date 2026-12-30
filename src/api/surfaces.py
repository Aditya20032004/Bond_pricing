"""Bounded 2D matrix sweeps for Three.js surfaces, with a canonical LRU cache."""
from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from datetime import date
from typing import Any, Callable, Optional

from yubi_bond.errors import YubiError
from yubi_bond.model import Instrument
from yubi_bond.pricing import price
from yubi_bond.risk import risk

from . import config
from .adapter import FeatureNotImplemented, build_instrument
from .schemas import BondFields, SurfaceRequest


class SurfaceCache:
    def __init__(self, maxsize: int) -> None:
        self._entries: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
        self._lock = threading.Lock()
        self.maxsize = maxsize
        self.hits = 0
        self.misses = 0

    def get_or_compute(self, key: str, compute: Callable[[], dict[str, Any]]) -> tuple[dict[str, Any], bool]:
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
                self.hits += 1
                return self._entries[key], True
        value = compute()
        with self._lock:
            self._entries[key] = value
            self.misses += 1
            while len(self._entries) > self.maxsize:
                self._entries.popitem(last=False)
        return value, False

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"size": len(self._entries), "hits": self.hits, "misses": self.misses, "maxsize": self.maxsize}


_cache = SurfaceCache(config.SURFACE_CACHE_SIZE)


def _axis_values(low: float, high: float, steps: int) -> list[float]:
    if steps == 1:
        return [low]
    return [low + (high - low) * i / (steps - 1) for i in range(steps)]


def _shift_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return date(day.year + years, 2, 28)


def _instantiate(base: BondFields, **overrides: Any) -> Instrument:
    return build_instrument(base.model_copy(update=overrides))


def _price_z(instrument: Instrument, settle: date, yield_: float, ex_days: int, mode: str) -> Optional[float]:
    try:
        result = price(instrument, settle, yield_, ex_days)
    except YubiError:
        return None
    return result.clean if mode == "clean" else result.dirty


def _duration_z(instrument: Instrument, settle: date, yield_: float, ex_days: int) -> Optional[float]:
    try:
        return risk(instrument, settle, yield_, ex_days).modified
    except YubiError:
        return None


def _compute_surface(request: SurfaceRequest) -> dict[str, Any]:
    started = time.perf_counter()
    base = request.bond
    settle = request.settlement_date
    ex_days = request.ex_coupon_days

    if request.surface_type == "elasticity_price_spread":
        raise FeatureNotImplemented(
            "elasticity_price_spread",
            "src/yubi_bond/ computes elasticity with respect to yield only (risk.elasticity = -modified*yield); "
            "a price-vs-spread elasticity surface has no engine backing. Use POST /api/elasticity for the "
            "yield-elasticity metric, or POST /api/surface with surface_type 'price_yield_maturity'.",
        )

    if request.surface_type in ("price_yield_maturity", "duration_yield_maturity"):
        x_values = _axis_values(request.x_min, request.x_max, request.x_steps)
        y_values = [int(round(value)) for value in _axis_values(request.y_min, request.y_max, request.y_steps)]
        x_label, y_label = "yield", "maturity_offset_years"
        z_label = f"{request.price_mode}_price" if request.surface_type == "price_yield_maturity" else "modified_duration"

        def z_at(x: float, offset_years: int) -> Optional[float]:
            maturity = _shift_years(base.maturity_date, offset_years)
            if maturity <= settle:
                return None
            instrument = _instantiate(base, maturity_date=maturity)
            if request.surface_type == "price_yield_maturity":
                return _price_z(instrument, settle, x, ex_days, request.price_mode)
            return _duration_z(instrument, settle, x, ex_days)

        z_grid = [[z_at(x, offset) for offset in y_values] for x in x_values]
        active_x, active_y = x_values[len(x_values) // 2], y_values[len(y_values) // 2]
        par_level: Optional[float] = base.face if request.surface_type == "price_yield_maturity" else None

    elif request.surface_type == "price_coupon_yield":
        x_values = _axis_values(request.x_min, request.x_max, request.x_steps)
        y_values = _axis_values(request.y_min, request.y_max, request.y_steps)
        x_label, y_label = "coupon_rate", "yield"
        z_label = f"{request.price_mode}_price"

        def z_at(x: float, y: float) -> Optional[float]:
            instrument = _instantiate(base, coupon_rate=x)
            return _price_z(instrument, settle, y, ex_days, request.price_mode)

        z_grid = [[z_at(x, y) for y in y_values] for x in x_values]
        active_x, active_y = x_values[len(x_values) // 2], y_values[len(y_values) // 2]
        par_level = base.face

    else:
        raise FeatureNotImplemented(request.surface_type, "unknown surface type")

    hint = _tangent_hint(request, z_grid, x_values, [float(v) for v in y_values], active_x, active_y, z_label)

    return {
        "surface_type": request.surface_type,
        "x_label": x_label,
        "y_label": y_label,
        "z_label": z_label,
        "x_axis": x_values,
        "y_axis": y_values,
        "z_grid": z_grid,
        "grid_indexing": "z_grid[i][j] with i indexing x_axis and j indexing y_axis",
        "active_point": {"x": active_x, "y": active_y, "z": z_grid[len(x_values) // 2][len(y_values) // 2]},
        "par_level": par_level,
        "tangent_plane_hint": hint,
        "point_count": len(x_values) * len(y_values),
        "base_bond": base.model_dump(mode="json"),
        "settlement_date": settle.isoformat(),
        "price_mode": request.price_mode if request.surface_type != "duration_yield_maturity" else None,
        "compute_ms": (time.perf_counter() - started) * 1000.0,
    }


def _tangent_hint(
    request: SurfaceRequest,
    z_grid: list[list[Optional[float]]],
    x_values: list[float],
    y_values: list[float],
    x0: float,
    y0: float,
    z_label: str,
) -> Optional[dict[str, Any]]:
    ix = len(x_values) // 2
    iy = len(y_values) // 2
    z0 = z_grid[ix][iy]
    if z0 is None:
        return None

    x_step = (x_values[-1] - x_values[0]) / (len(x_values) - 1) if len(x_values) > 1 else 0.0
    y_step = (y_values[-1] - y_values[0]) / (len(y_values) - 1) if len(y_values) > 1 else 0.0

    dz_dx: Optional[float] = None
    price_surface = z_label.endswith("_price")
    if price_surface and request.surface_type == "price_yield_maturity":
        instrument = build_instrument(request.bond)
        try:
            dz_dx = risk(instrument, request.settlement_date, x0, request.ex_coupon_days).dp_dy
        except YubiError:
            dz_dx = None
    if dz_dx is None and x_step != 0.0:
        low = _grid_z(request, x_values[ix - 1], y0) if ix > 0 else None
        high = _grid_z(request, x_values[ix + 1], y0) if ix < len(x_values) - 1 else None
        if low is not None and high is not None:
            dz_dx = (high - low) / (x_values[ix + 1] - x_values[ix - 1])

    dz_dy: Optional[float] = None
    if y_step != 0.0:
        low = _grid_z(request, x0, y_values[iy - 1]) if iy > 0 else None
        high = _grid_z(request, x0, y_values[iy + 1]) if iy < len(y_values) - 1 else None
        if low is not None and high is not None:
            dz_dy = (high - low) / (y_values[iy + 1] - y_values[iy - 1])

    return {
        "x0": x0,
        "y0": y0,
        "z0": z0,
        "dz_dx": dz_dx,
        "dz_dy": dz_dy,
        "dz_dx_source": "analytic dp_dy from risk()" if (price_surface and request.surface_type == "price_yield_maturity" and dz_dx is not None) else "centered finite difference",
    }


def _grid_z(request: SurfaceRequest, x: float, y: float) -> Optional[float]:
    base = request.bond
    settle = request.settlement_date
    if request.surface_type in ("price_yield_maturity", "duration_yield_maturity"):
        maturity = _shift_years(base.maturity_date, int(round(y)))
        if maturity <= settle:
            return None
        instrument = _instantiate(base, maturity_date=maturity)
        if request.surface_type == "price_yield_maturity":
            return _price_z(instrument, settle, x, request.ex_coupon_days, request.price_mode)
        return _duration_z(instrument, settle, x, request.ex_coupon_days)
    instrument = _instantiate(base, coupon_rate=x)
    return _price_z(instrument, settle, y, request.ex_coupon_days, request.price_mode)


def sweep(request: SurfaceRequest) -> dict[str, Any]:
    key = json.dumps(request.model_dump(mode="json"), sort_keys=True, default=str)
    payload, hit = _cache.get_or_compute(key, lambda: _compute_surface(request))
    result = dict(payload)
    result["cache_hit"] = hit
    return result


def cache_stats() -> dict[str, int]:
    return _cache.stats()