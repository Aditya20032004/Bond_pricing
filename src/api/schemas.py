"""Strict Pydantic v2 request schemas mirroring src/yubi_bond/model.py."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from yubi_bond.calendars import list_calendars
from yubi_bond.daycount import list_day_counts

from . import config

Frequency = Literal[1, 2, 4, 12]
StubMode = Literal["short", "long"]
AmortizationMode = Literal["bullet", "equal", "custom"]
BdConvention = Literal["Unadjusted", "Following", "Preceding", "Modified Following"]

SurfaceType = Literal[
    "price_yield_maturity",
    "duration_yield_maturity",
    "price_coupon_yield",
    "elasticity_price_spread",
]
PriceMode = Literal["clean", "dirty"]
VerifyMode = Literal["out_of_sample", "adversarial"]
EdgeCase = Literal[
    "amortizing",
    "ex_coupon",
    "negative_coupon",
    "negative_yield",
    "leap_day",
    "short_stub",
    "long_stub",
    "zero_coupon",
    "ultra_long",
]
BatchSize = Literal[100, 1000, 5000, 10000, 50000]


class BondFields(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    face: float = Field(gt=0.0)
    coupon_rate: float
    issue_date: date
    maturity_date: date
    frequency: Frequency = 4
    stub_front: StubMode = "short"
    stub_back: StubMode = "short"
    eom: bool = False
    first_coupon_date: Optional[date] = None
    day_count: str = "30/360"
    calendar: str = "weekends-only"
    bd_convention: BdConvention = "Following"
    amortization: AmortizationMode = "bullet"
    principal_fractions: Optional[list[float]] = None

    @field_validator("day_count")
    @classmethod
    def _known_day_count(cls, value: str) -> str:
        known = list_day_counts()
        if value not in known:
            raise ValueError(f"unknown day count {value!r}; registered: {known}")
        return value

    @field_validator("calendar")
    @classmethod
    def _known_calendar(cls, value: str) -> str:
        known = list_calendars()
        if value not in known:
            raise ValueError(f"unknown calendar {value!r}; registered: {known}")
        return value


BOND_KEYS = {
    "face", "coupon_rate", "issue_date", "maturity_date", "frequency",
    "stub_front", "stub_back", "eom", "first_coupon_date", "day_count",
    "calendar", "bd_convention", "amortization", "principal_fractions",
}


def _lift_flat_bond(data: Any) -> Any:
    if not isinstance(data, dict) or "bond" in data:
        return data
    if not any(key in data for key in ("face", "coupon_rate", "maturity_date")):
        return data
    lifted = dict(data)
    bond = {key: lifted.pop(key) for key in list(lifted) if key in BOND_KEYS}
    return {**lifted, "bond": bond}


class PriceRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    bond: BondFields
    settlement_date: date
    yield_: Optional[float] = Field(default=None, alias="yield")
    target_price: Optional[float] = Field(default=None, gt=0.0)
    y0: float = 0.0
    ex_coupon_days: int = Field(default=0, ge=0)

    @model_validator(mode="before")
    @classmethod
    def _lift_flat_payload(cls, data: Any) -> Any:
        return _lift_flat_bond(data)

    @model_validator(mode="after")
    def _exactly_one_direction(self) -> "PriceRequest":
        has_yield = self.yield_ is not None
        has_target = self.target_price is not None
        if has_yield == has_target:
            raise ValueError("provide exactly one of 'yield' or 'target_price'")
        return self


class ScheduleRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    bond: BondFields
    settlement_date: date
    yield_: float = Field(alias="yield")
    ex_coupon_days: int = Field(default=0, ge=0)

    @model_validator(mode="before")
    @classmethod
    def _lift_flat_payload(cls, data: Any) -> Any:
        return _lift_flat_bond(data)


class SurfaceRequest(BaseModel):
    surface_type: SurfaceType
    bond: BondFields
    settlement_date: date
    x_min: float
    x_max: float
    x_steps: int = Field(default=24, ge=5, le=config.MAX_SURFACE_DIM)
    y_min: float
    y_max: float
    y_steps: int = Field(default=24, ge=5, le=config.MAX_SURFACE_DIM)
    price_mode: PriceMode = "dirty"
    ex_coupon_days: int = Field(default=0, ge=0)

    @model_validator(mode="before")
    @classmethod
    def _lift_flat_payload(cls, data: Any) -> Any:
        return _lift_flat_bond(data)

    @model_validator(mode="after")
    def _axis_ranges(self) -> "SurfaceRequest":
        if self.x_max < self.x_min:
            raise ValueError("x_max must be >= x_min")
        if self.y_max < self.y_min:
            raise ValueError("y_max must be >= y_min")
        return self


class GenerateVerifyRequest(BaseModel):
    seed: int = 42
    count: int = Field(default=100, ge=10, le=config.MAX_VERIFY_BATCH)
    mode: VerifyMode = "out_of_sample"
    edge_cases: list[EdgeCase] = Field(default_factory=list)
    run_determinism_check: bool = True
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=100, ge=1, le=5000)


class BenchmarkRequest(BaseModel):
    batch_size: BatchSize
    seed: int = 42
    warmup_count: int = Field(default=50, ge=0, le=1000)


class VerifyRequest(BaseModel):
    include_quantlib_scale: bool = False