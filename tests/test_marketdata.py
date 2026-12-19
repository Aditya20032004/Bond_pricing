"""Tests for the PHASE 5d market-data ingestion (src/yubi_bond/marketdata.py).

Fixture files are written to tmp_path inside the tests; the hand-written
sample files live in data/sample/.  Every loader test uses a FIXED as-of date
(AS_OF) — the loaders never read the clock (verified by monkeypatching).

Stated error-class choices, per the Phase 5d brief:
  - numeric text that does not parse            -> SchemaError
  - NaN / Infinity / float-overflow values      -> NonFiniteError
  - duplicate bond_id, duplicate curve tenor,
    two quotes for one bond on the same date    -> DuplicateKeyError
  - quote older than max_age_days vs as_of      -> StaleDataError
  - quote dated after as_of                     -> SchemaError
  - unknown bond_id on a quote (join)           -> SchemaError
    (referential integrity, not a duplicate key)
Coordinate system: CSV rows are numbered with the header as row 1 (first data
row is row 2); JSON rows are addressed as rows[i] (0-based).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

from yubi_bond.errors import (
    DuplicateKeyError,
    MarketDataError,
    NonFiniteError,
    SchemaError,
    StaleDataError,
    YubiError,
)
from yubi_bond.marketdata import (
    CurveNode,
    Quote,
    join_quotes,
    load_bonds,
    load_curve,
    load_quotes,
)
from yubi_bond.model import Instrument

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE = REPO_ROOT / "data" / "sample"
SRC_PATH = str(REPO_ROOT / "src")

AS_OF = date(2026, 12, 15)   # fixed; loaders must never read the clock
MAX_AGE = 30


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return str(p)


# --------------------------------------------------------------------------- #
# Fixture content (hand-written plain data; CSV and JSON twins of each kind)
# --------------------------------------------------------------------------- #
BOND_HEADER = ("bond_id,type,face,coupon_rate,rate_unit,frequency,day_count,"
               "issue_date,maturity_date,calendar,business_day_convention,eom,"
               "amortization")
BONDS_CSV = (
    f"{BOND_HEADER}\n"
    "B1,fixed_rate,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US,Following,"
    "false,bullet\n"
    "B2,fixed_rate,100,0.025,decimal,4,ACT/360,2023-06-01,2026-06-01,"
    "weekends-only,Unadjusted,false,bullet\n"
)
BONDS_JSON = json.dumps([
    {"bond_id": "B1", "type": "fixed_rate", "face": 1000, "coupon_rate": 5,
     "rate_unit": "percent", "frequency": 2, "day_count": "30/360",
     "issue_date": "2024-01-15", "maturity_date": "2027-01-15", "calendar": "US",
     "business_day_convention": "Following", "eom": False,
     "amortization": "bullet"},
    {"bond_id": "B2", "type": "fixed_rate", "face": 100, "coupon_rate": 0.025,
     "rate_unit": "decimal", "frequency": 4, "day_count": "ACT/360",
     "issue_date": "2023-06-01", "maturity_date": "2026-06-01",
     "calendar": "weekends-only", "business_day_convention": "Unadjusted",
     "eom": False, "amortization": "bullet"},
])

QUOTES_HEADER = "bond_id,quote_date,price,yield,yield_unit"
QUOTES_CSV = (
    f"{QUOTES_HEADER}\n"
    "B1,2026-12-01,99.5,,\n"
    "B2,2026-12-10,,4.75,percent\n"
)
QUOTES_JSON = json.dumps([
    {"bond_id": "B1", "quote_date": "2026-12-01", "price": 99.5,
     "yield": None, "yield_unit": None},
    {"bond_id": "B2", "quote_date": "2026-12-10", "price": None,
     "yield": 4.75, "yield_unit": "percent"},
])

CURVE_CSV = (
    "tenor_years,zero_rate,rate_unit\n"
    "1,0.03,decimal\n"
    "2,3.25,percent\n"
    "3,0.04,decimal\n"
)
CURVE_JSON = json.dumps([
    {"tenor_years": 1, "zero_rate": 0.03, "rate_unit": "decimal"},
    {"tenor_years": 2, "zero_rate": 3.25, "rate_unit": "percent"},
    {"tenor_years": 3, "zero_rate": 0.04, "rate_unit": "decimal"},
])


# --------------------------------------------------------------------------- #
# Valid loads + CSV/JSON identity
# --------------------------------------------------------------------------- #
def test_load_bonds_csv_valid(tmp_path):
    bonds = load_bonds(_write(tmp_path, "b.csv", BONDS_CSV))
    assert len(bonds) == 2
    bid, inst = bonds[0]
    assert bid == "B1"
    assert isinstance(inst, Instrument)
    assert inst.face == 1000.0
    assert inst.coupon_rate == 0.05        # 5 percent -> decimal, exact
    assert inst.frequency == 2
    assert inst.issue_date == date(2024, 1, 15)
    assert inst.maturity_date == date(2027, 1, 15)
    assert inst.eom is False
    assert inst.amortization == "bullet"


def test_load_bonds_json_valid(tmp_path):
    bonds = load_bonds(_write(tmp_path, "b.json", BONDS_JSON))
    assert len(bonds) == 2
    assert bonds[0][0] == "B1"
    assert isinstance(bonds[0][1], Instrument)


def test_load_quotes_valid(tmp_path):
    quotes = load_quotes(_write(tmp_path, "q.csv", QUOTES_CSV), AS_OF, MAX_AGE)
    assert len(quotes) == 2
    q1, q2 = quotes
    assert isinstance(q1, Quote)
    assert q1.bond_id == "B1" and q1.quote_date == date(2026, 12, 1)
    assert q1.price == 99.5 and q1.yield_ is None
    assert q2.bond_id == "B2" and q2.price is None
    assert q2.yield_ == 0.0475             # 4.75 percent -> decimal, exact


def test_load_curve_valid(tmp_path):
    curve = load_curve(_write(tmp_path, "c.csv", CURVE_CSV))
    assert len(curve) == 3
    assert all(isinstance(n, CurveNode) for n in curve)
    assert [n.tenor_years for n in curve] == [1.0, 2.0, 3.0]
    assert curve[1].zero_rate == 0.0325    # 3.25 percent -> decimal, exact


def test_csv_and_json_identical(tmp_path):
    cb = load_bonds(_write(tmp_path, "b.csv", BONDS_CSV))
    jb = load_bonds(_write(tmp_path, "b.json", BONDS_JSON))
    assert cb == jb
    cq = load_quotes(_write(tmp_path, "q.csv", QUOTES_CSV), AS_OF, MAX_AGE)
    jq = load_quotes(_write(tmp_path, "q.json", QUOTES_JSON), AS_OF, MAX_AGE)
    assert cq == jq
    cc = load_curve(_write(tmp_path, "c.csv", CURVE_CSV))
    jc = load_curve(_write(tmp_path, "c.json", CURVE_JSON))
    assert cc == jc


def test_sample_files_all_load():
    bonds = load_bonds(SAMPLE / "bonds.csv")
    assert len(bonds) == 4
    assert all(isinstance(inst, Instrument) for _, inst in bonds)
    quotes = load_quotes(SAMPLE / "quotes.csv", AS_OF, MAX_AGE)
    assert len(quotes) == 4
    curve = load_curve(SAMPLE / "curve.csv")
    assert len(curve) == 4
    pairs = join_quotes(bonds, quotes)
    assert len(pairs) == 4


# --------------------------------------------------------------------------- #
# Error hierarchy: every class is raised by at least one case below
# --------------------------------------------------------------------------- #
def test_error_hierarchy():
    for cls in (SchemaError, DuplicateKeyError, StaleDataError, NonFiniteError):
        assert issubclass(cls, MarketDataError)
    assert issubclass(MarketDataError, YubiError)


# ------------------------------- SchemaError -------------------------------- #
def test_unknown_csv_column(tmp_path):
    text = BOND_HEADER.replace("eom", "eom,extra") + \
        "\nB1,fixed_rate,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US," \
        "Following,false,bullet,x\n"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", text))
    assert "unknown field" in str(exc.value) and "row 1" in str(exc.value)


def test_missing_required_csv_column(tmp_path):
    header = BOND_HEADER.replace(",rate_unit", "")
    row = "B1,fixed_rate,1000,5,2,30/360,2024-01-15,2027-01-15,US,Following," \
          "false,bullet"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{header}\n{row}\n"))
    assert "missing required field" in str(exc.value) and "rate_unit" in str(exc.value)


def test_empty_file(tmp_path):
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", ""))
    assert "empty file" in str(exc.value)


def test_empty_value(tmp_path):
    header = BOND_HEADER
    row = "B1,fixed_rate,,5,percent,2,30/360,2024-01-15,2027-01-15,US," \
          "Following,false,bullet"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{header}\n{row}\n"))
    assert "empty value" in str(exc.value) and "row 2" in str(exc.value)


def test_unknown_or_missing_unit_tag(tmp_path):
    row_bad = "B1,fixed_rate,1000,5,pct,2,30/360,2024-01-15,2027-01-15,US," \
              "Following,false,bullet"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row_bad}\n"))
    assert "unknown rate unit" in str(exc.value)
    row_missing = "B1,fixed_rate,1000,5,,2,30/360,2024-01-15,2027-01-15,US," \
                  "Following,false,bullet"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row_missing}\n"))
    assert "missing rate unit tag" in str(exc.value)


def test_bad_dates(tmp_path):
    for bad in ("2024-1-15", "15-01-2024", "2024-02-30"):
        row = f"B1,fixed_rate,1000,5,percent,2,30/360,{bad},2027-01-15,US," \
              f"Following,false,bullet"
        with pytest.raises(SchemaError):
            load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row}\n"))


def test_unknown_instrument_type(tmp_path):
    row = "B1,nope,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US," \
          "Following,false,bullet"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row}\n"))
    msg = str(exc.value)
    assert "unknown instrument type" in msg and "fixed_rate" in msg


def test_registry_rejection_wrapped(tmp_path):
    # zero_coupon rejects a nonzero coupon; the registry ValueError must be
    # wrapped into SchemaError with file name + row label.
    row = "B1,zero_coupon,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US," \
          "Following,false,bullet"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row}\n"))
    assert "row 2" in str(exc.value) and "b.csv" in str(exc.value)


def test_amortization_conflicts_with_type(tmp_path):
    row = "B1,fixed_rate,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US," \
          "Following,false,equal"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row}\n"))
    assert "conflicts" in str(exc.value)


def test_json_root_not_array(tmp_path):
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.json", '{"bond_id": "B1"}'))
    assert "root must be a JSON array" in str(exc.value)


def test_invalid_json(tmp_path):
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.json", "[{bad"))
    assert "invalid JSON" in str(exc.value)


def test_unsupported_extension(tmp_path):
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.txt", BONDS_CSV))
    assert "unsupported file extension" in str(exc.value)


def test_missing_file(tmp_path):
    with pytest.raises(SchemaError) as exc:
        load_bonds(str(tmp_path / "nope.csv"))
    assert "cannot read file" in str(exc.value)


def test_quotes_require_exactly_one_of_price_yield(tmp_path):
    both = f"{QUOTES_HEADER}\nB1,2026-12-01,99.5,4.75,percent\n"
    with pytest.raises(SchemaError) as exc:
        load_quotes(_write(tmp_path, "q.csv", both), AS_OF, MAX_AGE)
    assert "both given" in str(exc.value)
    neither = f"{QUOTES_HEADER}\nB1,2026-12-01,,,\n"
    with pytest.raises(SchemaError) as exc:
        load_quotes(_write(tmp_path, "q.csv", neither), AS_OF, MAX_AGE)
    assert "neither given" in str(exc.value)


def test_quotes_yield_unit_rules(tmp_path):
    no_unit = f"{QUOTES_HEADER}\nB1,2026-12-01,,4.75,\n"
    with pytest.raises(SchemaError) as exc:
        load_quotes(_write(tmp_path, "q.csv", no_unit), AS_OF, MAX_AGE)
    assert "yield requires yield_unit" in str(exc.value)
    unit_without_yield = f"{QUOTES_HEADER}\nB1,2026-12-01,99.5,,percent\n"
    with pytest.raises(SchemaError) as exc:
        load_quotes(_write(tmp_path, "q.csv", unit_without_yield), AS_OF, MAX_AGE)
    assert "yield_unit given without yield" in str(exc.value)


def test_curve_requires_two_nodes(tmp_path):
    one = "tenor_years,zero_rate,rate_unit\n1,0.03,decimal\n"
    with pytest.raises(SchemaError) as exc:
        load_curve(_write(tmp_path, "c.csv", one))
    assert "at least 2 nodes" in str(exc.value)


def test_curve_decreasing_tenors(tmp_path):
    text = ("tenor_years,zero_rate,rate_unit\n"
            "3,0.03,decimal\n1,0.04,decimal\n")
    with pytest.raises(SchemaError) as exc:
        load_curve(_write(tmp_path, "c.csv", text))
    assert "strictly increasing" in str(exc.value)


def test_curve_tenor_must_be_positive(tmp_path):
    text = ("tenor_years,zero_rate,rate_unit\n"
            "0,0.03,decimal\n1,0.04,decimal\n")
    with pytest.raises(SchemaError) as exc:
        load_curve(_write(tmp_path, "c.csv", text))
    assert "> 0" in str(exc.value)


def test_json_row_field_checks(tmp_path):
    missing = json.dumps([{"bond_id": "B1"}])
    with pytest.raises(SchemaError) as exc:
        load_quotes(_write(tmp_path, "q.json", missing), AS_OF, MAX_AGE)
    assert "missing required field" in str(exc.value) and "rows[0]" in str(exc.value)
    unknown = json.dumps([{"bond_id": "B1", "quote_date": "2026-12-01",
                           "price": 99.5, "foo": 1}])
    with pytest.raises(SchemaError) as exc:
        load_quotes(_write(tmp_path, "q.json", unknown), AS_OF, MAX_AGE)
    assert "unknown field" in str(exc.value)


# ----------------------------- DuplicateKeyError ---------------------------- #
def test_duplicate_bond_id_csv(tmp_path):
    text = (f"{BOND_HEADER}\n"
            "B1,fixed_rate,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US,"
            "Following,false,bullet\n"
            "B1,fixed_rate,100,0.025,decimal,4,ACT/360,2023-06-01,2026-06-01,"
            "weekends-only,Unadjusted,false,bullet\n")
    with pytest.raises(DuplicateKeyError) as exc:
        load_bonds(_write(tmp_path, "b.csv", text))
    msg = str(exc.value)
    assert "duplicate bond_id" in msg and "row 2" in msg and "row 3" in msg


def test_duplicate_curve_tenor(tmp_path):
    adjacent = ("tenor_years,zero_rate,rate_unit\n"
                "1,0.03,decimal\n2,0.035,decimal\n2,0.04,decimal\n")
    with pytest.raises(DuplicateKeyError) as exc:
        load_curve(_write(tmp_path, "c.csv", adjacent))
    assert "duplicate tenor_years" in str(exc.value)
    non_adjacent = ("tenor_years,zero_rate,rate_unit\n"
                    "1,0.03,decimal\n3,0.035,decimal\n1,0.04,decimal\n")
    with pytest.raises(DuplicateKeyError):
        load_curve(_write(tmp_path, "c.csv", non_adjacent))


def test_join_rejects_two_quotes_same_date(tmp_path):
    bonds = load_bonds(_write(tmp_path, "b.csv", BONDS_CSV))
    quotes = [Quote("B1", date(2026, 12, 1), price=99.5),
              Quote("B1", date(2026, 12, 1), price=99.6)]
    with pytest.raises(DuplicateKeyError) as exc:
        join_quotes(bonds, quotes)
    assert "two quotes dated" in str(exc.value)


# ------------------------------ StaleDataError ------------------------------ #
def test_stale_quote(tmp_path):
    old = (AS_OF - timedelta(days=MAX_AGE + 1)).isoformat()
    text = f"{QUOTES_HEADER}\nB1,{old},99.5,,\n"
    with pytest.raises(StaleDataError) as exc:
        load_quotes(_write(tmp_path, "q.csv", text), AS_OF, MAX_AGE)
    msg = str(exc.value)
    assert "days old" in msg and "row 2" in msg


def test_stale_boundary_is_fresh(tmp_path):
    # age == max_age_days is NOT stale; one day older is.
    fresh_day = (AS_OF - timedelta(days=MAX_AGE)).isoformat()
    stale_day = (AS_OF - timedelta(days=MAX_AGE + 1)).isoformat()
    quotes = load_quotes(
        _write(tmp_path, "q.csv", f"{QUOTES_HEADER}\nB1,{fresh_day},99.5,,\n"),
        AS_OF, MAX_AGE)
    assert len(quotes) == 1
    with pytest.raises(StaleDataError):
        load_quotes(
            _write(tmp_path, "q.csv", f"{QUOTES_HEADER}\nB1,{stale_day},99.5,,\n"),
            AS_OF, MAX_AGE)


def test_future_quote_is_schema_error(tmp_path):
    future = (AS_OF + timedelta(days=1)).isoformat()
    text = f"{QUOTES_HEADER}\nB1,{future},99.5,,\n"
    with pytest.raises(SchemaError) as exc:
        load_quotes(_write(tmp_path, "q.csv", text), AS_OF, MAX_AGE)
    assert "after as-of" in str(exc.value)


def test_quote_on_as_of_is_fresh(tmp_path):
    text = f"{QUOTES_HEADER}\nB1,{AS_OF.isoformat()},99.5,,\n"
    quotes = load_quotes(_write(tmp_path, "q.csv", text), AS_OF, MAX_AGE)
    assert len(quotes) == 1 and quotes[0].quote_date == AS_OF


# ------------------------ NonFiniteError vs SchemaError --------------------- #
def test_nonfinite_values_raise_nonfinite_error(tmp_path):
    # NaN / Infinity text in a numeric field -> NonFiniteError (stated split).
    row_nan = "B1,fixed_rate,1000,NaN,percent,2,30/360,2024-01-15,2027-01-15," \
              "US,Following,false,bullet"
    with pytest.raises(NonFiniteError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row_nan}\n"))
    assert "non-finite" in str(exc.value)
    row_inf = "B1,fixed_rate,1000,Infinity,percent,2,30/360,2024-01-15," \
              "2027-01-15,US,Following,false,bullet"
    with pytest.raises(NonFiniteError):
        load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row_inf}\n"))


def test_float_overflow_raises_nonfinite_error(tmp_path):
    # 1e400 is a FINITE Decimal but overflows to inf as a float -> NonFiniteError.
    text = ("tenor_years,zero_rate,rate_unit\n"
            "1,1e400,decimal\n2,0.04,decimal\n")
    with pytest.raises(NonFiniteError) as exc:
        load_curve(_write(tmp_path, "c.csv", text))
    assert "overflows" in str(exc.value)


def test_json_nan_literal_raises_nonfinite_error(tmp_path):
    text = '[{"bond_id": "B1", "quote_date": "2026-12-01", "price": NaN}]'
    with pytest.raises(NonFiniteError):
        load_quotes(_write(tmp_path, "q.json", text), AS_OF, MAX_AGE)


def test_non_numeric_text_raises_schema_error(tmp_path):
    # Text that does not parse as a number -> SchemaError (stated split).
    row = "B1,fixed_rate,1000,abc,percent,2,30/360,2024-01-15,2027-01-15,US," \
          "Following,false,bullet"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row}\n"))
    assert "non-numeric text" in str(exc.value)


# ---------------------------- Unit conversions ------------------------------ #
def test_percent_and_bps_conversions(tmp_path):
    # Exact Decimal scaling: 250 bps -> 0.025, 12.5 percent -> 0.125,
    # 125 bps yield -> 0.0125, 325 bps zero -> 0.0325.
    row = "B1,fixed_rate,1000,250,bps,2,30/360,2024-01-15,2027-01-15,US," \
          "Following,false,bullet"
    bonds = load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row}\n"))
    assert bonds[0][1].coupon_rate == 0.025

    row2 = "B2,fixed_rate,1000,12.5,percent,2,30/360,2024-01-15,2027-01-15," \
           "US,Following,false,bullet"
    bonds2 = load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row2}\n"))
    assert bonds2[0][1].coupon_rate == 0.125

    qtext = f"{QUOTES_HEADER}\nB1,2026-12-01,,125,bps\n"
    quotes = load_quotes(_write(tmp_path, "q.csv", qtext), AS_OF, MAX_AGE)
    assert quotes[0].yield_ == 0.0125

    ctext = ("tenor_years,zero_rate,rate_unit\n"
             "1,325,bps\n2,0.04,decimal\n")
    curve = load_curve(_write(tmp_path, "c.csv", ctext))
    assert curve[0].zero_rate == 0.0325


# ------------------------- The clock is never read -------------------------- #
def test_loaders_never_read_the_clock(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("market-data loader read the clock")

    # datetime.date is an immutable C type, so date.today cannot be patched
    # directly; instead patch the modules' `date` name with a guarded
    # subclass whose today()/now() raise (fromisoformat still works).
    import yubi_bond.marketdata as md
    import yubi_bond.marketdata_io as md_io

    class GuardedDate(date):
        today = staticmethod(boom)
        now = staticmethod(boom)

    monkeypatch.setattr(md, "date", GuardedDate)
    monkeypatch.setattr(md_io, "date", GuardedDate)
    monkeypatch.setattr(time, "time", boom)
    try:
        bonds = load_bonds(_write(tmp_path, "b.csv", BONDS_CSV))
        quotes = load_quotes(_write(tmp_path, "q.csv", QUOTES_CSV), AS_OF, MAX_AGE)
        curve = load_curve(_write(tmp_path, "c.csv", CURVE_CSV))
        join_quotes(bonds, quotes)
    finally:
        monkeypatch.undo()
    assert len(bonds) == 2 and len(quotes) == 2 and len(curve) == 3


# --------------------- Error messages carry coordinates --------------------- #
def test_csv_error_message_has_row_number(tmp_path):
    row_bad = "B1,fixed_rate,1000,5,percent,2,30/360,2024-01-15,not-a-date,US," \
              "Following,false,bullet"
    with pytest.raises(SchemaError) as exc:
        load_bonds(_write(tmp_path, "b.csv", f"{BOND_HEADER}\n{row_bad}\n"))
    msg = str(exc.value)
    assert "b.csv" in msg and "row 2" in msg


def test_json_duplicate_keys_rejected_with_path(tmp_path):
    text = ('[{"bond_id": "B1", "quote_date": "2026-12-01", "price": 99.5},\n'
            ' {"bond_id": "B2", "quote_date": "2026-12-10", "price": 100.0,'
            ' "price": 101.0}]')
    with pytest.raises(SchemaError) as exc:
        load_quotes(_write(tmp_path, "q.json", text), AS_OF, MAX_AGE)
    msg = str(exc.value)
    assert "duplicate JSON key" in msg and "rows[1]" in msg and "price" in msg


# --------------------------------- join ------------------------------------- #
def test_join_unknown_bond_is_schema_error(tmp_path):
    bonds = load_bonds(_write(tmp_path, "b.csv", BONDS_CSV))
    quotes = [Quote("B9", date(2026, 12, 1), price=99.5)]
    with pytest.raises(SchemaError) as exc:
        join_quotes(bonds, quotes)
    assert "unknown bond_id" in str(exc.value)


def test_join_returns_instrument_quote_pairs(tmp_path):
    bonds = load_bonds(_write(tmp_path, "b.csv", BONDS_CSV))
    quotes = load_quotes(_write(tmp_path, "q.csv", QUOTES_CSV), AS_OF, MAX_AGE)
    pairs = join_quotes(bonds, quotes)
    assert len(pairs) == 2
    inst0, q0 = pairs[0]
    assert isinstance(inst0, Instrument) and inst0 is bonds[0][1]
    assert q0 is quotes[0]


# ------------------------------- ingest CLI --------------------------------- #
def _run_cli(*argv):
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC_PATH
    return subprocess.run(
        [sys.executable, "-m", "yubi_bond.cli", *argv],
        capture_output=True, text=True, cwd=REPO_ROOT, env=env, timeout=120,
    )


def test_ingest_cli_success(tmp_path):
    r = _run_cli("ingest",
                 "--bonds", str(SAMPLE / "bonds.csv"),
                 "--quotes", str(SAMPLE / "quotes.csv"),
                 "--curve", str(SAMPLE / "curve.csv"),
                 "--as-of", "2026-12-15", "--max-age-days", "30")
    assert r.returncode == 0
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    assert len(lines) == 3                      # one summary line per file
    assert all("-> 4 rows" in ln for ln in lines)
    assert "Traceback" not in r.stderr


def test_ingest_cli_bonds_only(tmp_path):
    r = _run_cli("ingest", "--bonds", str(SAMPLE / "bonds.csv"))
    assert r.returncode == 0
    assert "bonds:" in r.stdout and "-> 4 rows" in r.stdout


def test_ingest_cli_error_exit_2(tmp_path):
    row = "B1,fixed_rate,1000,NaN,percent,2,30/360,2024-01-15,2027-01-15,US," \
          "Following,false,bullet"
    bad = _write(tmp_path, "bad.csv", f"{BOND_HEADER}\n{row}\n")
    r = _run_cli("ingest", "--bonds", bad)
    assert r.returncode == 2
    err_lines = [ln for ln in r.stderr.splitlines() if ln.strip()]
    assert len(err_lines) == 1                  # a single line, no traceback
    assert err_lines[0].startswith("error: ")
    assert "bad.csv" in err_lines[0] and "row 2" in err_lines[0]
    assert "Traceback" not in r.stdout + r.stderr


def test_ingest_cli_requires_something_to_ingest():
    r = _run_cli("ingest")
    assert r.returncode == 2
    assert r.stderr.strip().startswith("error: ")


def test_ingest_cli_quotes_require_as_of():
    r = _run_cli("ingest", "--quotes", str(SAMPLE / "quotes.csv"))
    assert r.returncode == 2
    assert "--as-of" in r.stderr