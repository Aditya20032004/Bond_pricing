"""PHASE 3b: zero curves, curve pricing and spreads.

Fixture values were derived with probe scripts BEFORE this file was written
(no hand arithmetic, CONVENTIONS rule 4):
- flat-curve equivalence: |engine dirty - curve dirty| = 0 (bit-identical) on
  the bullet fixture (freq 1, mid-period settlement);
- z-spread round-trip errors <= 5.7e-16 (flat curve) and <= 9.5e-17 (sample
  curve), Newton converged for every probed target;
- sample curve nodes: (1.0, 0.03) decimal, (2.0, 0.0325) percent->decimal,
  (3.0, 0.035) decimal, (5.0, 0.045) percent->decimal -- rising curve;
- DF mode difference at t=1.5 on the sample curve: 5.77e-4 (non-vacuous);
- flat extrapolation exact in both modes: DF(0.5) == (1+z_first)**(-0.5),
  DF(6.0) == (1+z_last)**(-6.0);
- amortizing flows (55.0, 52.5); amortizing dirty differs from bullet's by
  -0.864 on the sample curve (principal genuinely feeds the price);
- ex-coupon (settle 2026-01-10, window 7): in_ex=True, flows=[(2027-01-15,
  105.0)], accrued = -coupon*w = -0.068493 (w = 5/365), excluded coupon's PV
  ~4.9967 >> any tolerance (non-vacuity);
- G-spread on the sample curve: t_m = 1.504110 y, z_m = 0.031260 ->
  g(0.10) = +0.068740, g(0.01) = -0.021260;
- failure paths: negative target exhausts the bracket (P(s) -> 0+ but never
  below a negative target); huge target 1e30 has p_lo ~ 3.4e15 < 1e30 at the
  -1+1e-9 bound -> no bracket, immediate failure result.
"""
import json
import math
from datetime import date
from pathlib import Path

import pytest

from yubi_bond.cli import main
from yubi_bond.curves import ZeroCurve, curve_price, g_spread, solve_z_spread
from yubi_bond.daycount import get as get_daycount
from yubi_bond.errors import PricingError
from yubi_bond.marketdata import CurveNode, load_curve
from yubi_bond.model import Instrument
from yubi_bond.pricing import price, settle_flows

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE = REPO_ROOT / "data" / "sample"
CURVE_CSV = SAMPLE / "curve.csv"

R = 0.05                      # flat-curve rate (probe fixture)
SETTLE = date(2025, 7, 15)    # mid-period settlement (probe fixture)
ISSUE = date(2025, 1, 15)
MATURITY = date(2027, 1, 15)
DC = get_daycount("ACT/365F")


def _bullet():
    return Instrument(face=100.0, coupon_rate=0.05, issue_date=ISSUE,
                      maturity_date=MATURITY, frequency=1, day_count="ACT/365F")


def _amortizing():
    return Instrument(face=100.0, coupon_rate=0.05, issue_date=ISSUE,
                      maturity_date=MATURITY, frequency=1, day_count="ACT/365F",
                      amortization="equal")


def _flat(rate=R):
    # Two equal-rate nodes: node hits, interpolation and flat extrapolation
    # all return exactly `rate`, so DF(t) == (1 + rate) ** (-t) everywhere.
    return ZeroCurve([CurveNode(tenor_years=1.0, zero_rate=rate),
                      CurveNode(tenor_years=5.0, zero_rate=rate)])


def _flat_nodes(rate=R):
    return [CurveNode(tenor_years=1.0, zero_rate=rate),
            CurveNode(tenor_years=5.0, zero_rate=rate)]


def _sample_curve():
    return ZeroCurve(load_curve(CURVE_CSV))


def _z_linear(nodes, t):
    """Linear-zero interpolation reimplemented test-side (independent check;
    never calls curves.py internals)."""
    if t <= nodes[0].tenor_years:
        return nodes[0].zero_rate
    if t >= nodes[-1].tenor_years:
        return nodes[-1].zero_rate
    for a, b in zip(nodes, nodes[1:]):
        if a.tenor_years <= t <= b.tenor_years:
            f = (t - a.tenor_years) / (b.tenor_years - a.tenor_years)
            return a.zero_rate + f * (b.zero_rate - a.zero_rate)
    raise AssertionError("unreachable")


def _independent_dirty(inst, settle, nodes, spread=0.0, ex_coupon_days=0):
    """Dirty price recomputed test-side: ACT/365F times from settlement,
    linear-zero DFs, annual-effective spread compounding."""
    fl = settle_flows(inst, settle, ex_coupon_days)
    total = 0.0
    for d, amount, _n in fl.flows:
        t = DC.year_fraction(settle, d)
        z = _z_linear(nodes, t)
        total += amount * (1.0 + z) ** (-t) * (1.0 + spread) ** (-t)
    return total, fl


def _write_spec(tmp_path, **overrides):
    data = {"id": "curve-test", "face": 100.0, "coupon_rate": 0.05,
            "issue_date": "2025-01-15", "maturity_date": "2027-01-15",
            "frequency": 1, "day_count": "ACT/365F"}
    data.update(overrides)
    p = tmp_path / "bond.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return str(p)


def _invoke(capsys, argv):
    code = main(argv)
    out, err = capsys.readouterr()
    return code, out, err


# --- flat-curve equivalence (decision: state tolerance from a measurement) ---
def test_flat_curve_spread0_equals_effective_annual_price():
    inst = _bullet()
    res = curve_price(inst, SETTLE, _flat())
    eng = price(inst, SETTLE, R, yield_convention="effective_annual")
    # Tolerance: the probe MEASURED |engine dirty - curve dirty| = 0 (bit
    # identical) on this fixture: with frequency 1 and mid-period settlement
    # the engine's exponents (w + i - 1) equal the curve's ACT/365F times
    # (both 184/365 and 549/365 rounded once), and effective_annual at f=1
    # discounts on the annual-effective base 1 + y -- the same base the flat
    # curve uses.  Bit identity is fixture-specific, not a contract (a
    # frequency-1 street round-trip can shift the base by ~4e-17 relative),
    # so use rel_tol=1e-12: the repo's value tolerance (the one test_yields'
    # round trips use) -- orders of magnitude above measured noise, far below
    # any economically meaningful difference.
    assert math.isclose(res.dirty, eng.dirty, rel_tol=1e-12)
    assert math.isclose(res.clean, eng.clean, rel_tol=1e-12)


# --- DF at nodes exact; DF(0) == 1; node pass-through in both modes ----------
@pytest.mark.parametrize("interp", ["linear_zero", "loglinear_df"])
def test_df_at_nodes_exact_and_df_zero(interp):
    curve = _sample_curve()
    for n in load_curve(CURVE_CSV):
        assert curve.df(n.tenor_years, interp) == (1.0 + n.zero_rate) ** (-n.tenor_years)
    assert curve.df(0.0, interp) == 1.0


@pytest.mark.parametrize("interp", ["linear_zero", "loglinear_df"])
def test_interpolation_passes_through_nodes(interp):
    curve = _sample_curve()
    for n in load_curve(CURVE_CSV):
        # zero_rate returns the node rate exactly at nodes in both modes;
        # df at a node is the exact power of the node rate.
        assert curve.zero_rate(n.tenor_years, interp) == n.zero_rate
        assert curve.df(n.tenor_years, interp) == (1.0 + n.zero_rate) ** (-n.tenor_years)


def test_modes_agree_at_nodes_and_differ_between():
    curve = _sample_curve()
    for n in load_curve(CURVE_CSV):
        t = n.tenor_years
        assert curve.df(t, "linear_zero") == curve.df(t, "loglinear_df")
    # Between nodes the modes differ: probe measured 5.77e-4 at t=1.5 --
    # far above any tolerance, so this assertion is non-vacuous.
    assert abs(curve.df(1.5, "linear_zero") - curve.df(1.5, "loglinear_df")) > 1e-6


# --- flat extrapolation both sides (documented behaviour) --------------------
@pytest.mark.parametrize("interp", ["linear_zero", "loglinear_df"])
def test_flat_extrapolation_both_sides(interp):
    curve = _sample_curve()
    nodes = load_curve(CURVE_CSV)
    z_first, z_last = nodes[0].zero_rate, nodes[-1].zero_rate
    # probe: exact powers of the edge rates in both modes.
    assert curve.df(0.5, interp) == (1.0 + z_first) ** (-0.5)
    assert curve.df(6.0, interp) == (1.0 + z_last) ** (-6.0)
    # the zero rate itself is flat outside the node range in both modes.
    assert curve.zero_rate(0.5, interp) == z_first
    assert curve.zero_rate(6.0, interp) == z_last


# --- monotone DF for a rising curve -------------------------------------------
@pytest.mark.parametrize("interp", ["linear_zero", "loglinear_df"])
def test_monotone_df_rising_curve(interp):
    # sample curve is rising (0.03 < 0.0325 < 0.035 < 0.045); probe verified
    # strictly decreasing DF on exactly this grid for both modes.
    curve = _sample_curve()
    grid = [0.25 * k for k in range(1, 33)]  # 0.25 .. 8.0
    dfs = [curve.df(t, interp) for t in grid]
    assert all(a > b for a, b in zip(dfs, dfs[1:]))


# --- dirty == sum of discounted flows (independent recomputation) ------------
def test_dirty_equals_sum_of_discounted_flows():
    nodes = load_curve(CURVE_CSV)
    inst = _bullet()
    spread = 0.0025
    res = curve_price(inst, SETTLE, ZeroCurve(nodes), interp="linear_zero",
                      spread=spread)
    indep, fl = _independent_dirty(inst, SETTLE, nodes, spread=spread)
    assert math.isclose(res.dirty, indep, rel_tol=1e-12)
    # flows carried through unchanged from the existing builder.
    assert res.flows == fl.flows


# --- Z-spread round trip (several s including negative; recover at 1e-10) ----
@pytest.mark.parametrize("s", [0.0025, -0.003, 0.01])
def test_z_spread_round_trip_flat(s):
    inst = _bullet()
    curve = _flat()
    target = curve_price(inst, SETTLE, curve, spread=s).dirty
    yr = solve_z_spread(inst, SETTLE, curve, target)
    assert yr.converged is True
    assert yr.value is not None
    # probe: recovery errors <= 5.7e-16.
    assert abs(yr.value - s) <= 1e-10


@pytest.mark.parametrize("s", [0.002, -0.004])
def test_z_spread_round_trip_sample_curve(s):
    inst = _bullet()
    curve = _sample_curve()
    target = curve_price(inst, SETTLE, curve, spread=s).dirty
    yr = solve_z_spread(inst, SETTLE, curve, target)
    assert yr.converged is True
    # probe: recovery errors <= 9.5e-17 on the non-flat sample curve.
    assert abs(yr.value - s) <= 1e-10


def test_zero_spread_solve_returns_zero():
    inst = _bullet()
    curve = _flat()
    target = curve_price(inst, SETTLE, curve).dirty  # spread = 0
    yr = solve_z_spread(inst, SETTLE, curve, target)
    assert yr.converged is True
    # probe: Newton's first check at s=0 returns exactly 0.0.
    assert abs(yr.value) <= 1e-10


# --- failure results for impossible targets (never a silent wrong value) -----
def test_z_spread_negative_target_failure_result():
    inst = _bullet()
    yr = solve_z_spread(inst, SETTLE, _flat(), -5.0)
    assert yr.converged is False
    assert yr.value is None
    assert math.isnan(yr.residual)
    assert isinstance(yr.reason, str) and yr.reason
    # probe: bracket exhausted -- P(s) tends to 0+ but never reaches a
    # negative target, so _bracket returns None and we fail explicitly.


def test_z_spread_huge_target_failure_result():
    yr = solve_z_spread(_bullet(), SETTLE, _flat(), 1e30)
    assert yr.converged is False
    assert yr.value is None
    assert math.isnan(yr.residual)
    assert isinstance(yr.reason, str) and yr.reason
    # probe: p_lo at the -1+1e-9 bound is ~3.4e15 < 1e30 -> no bracket.


# --- amortizing bond works (flow builder feeds curve pricing) -----------------
def test_amortizing_bond_priced_off_curve():
    nodes = load_curve(CURVE_CSV)
    inst = _amortizing()
    res = curve_price(inst, SETTLE, ZeroCurve(nodes))
    indep, fl = _independent_dirty(inst, SETTLE, nodes)
    assert math.isclose(res.dirty, indep, rel_tol=1e-12)
    # probe: equal amortization -> flows (55.0, 52.5): principal repayment
    # included; the amortizing dirty differs from the bullet's by -0.864, so
    # the principal flows genuinely feed the price (non-vacuous).
    amounts = [a for _d, a, _n in res.flows]
    assert len(amounts) == 2
    assert math.isclose(amounts[0], 55.0, rel_tol=1e-12)
    assert math.isclose(amounts[1], 52.5, rel_tol=1e-12)


# --- ex-coupon rule is the existing one ---------------------------------------
def test_ex_coupon_works():
    inst = _bullet()
    settle_x = date(2026, 1, 10)  # inside the 7-day ex window (probe)
    fl = settle_flows(inst, settle_x, 7)
    assert fl.in_ex is True
    res = curve_price(inst, settle_x, _flat(), ex_coupon_days=7)
    # probe: the 2026-01-15 coupon is excluded; only the redemption remains.
    assert [d for d, _a, _n in res.flows] == [MATURITY]
    # accrued uses the existing ex-coupon rule: -coupon * w (probe: -0.068493,
    # w = 5/365 since the first period starts at the issue date).
    assert math.isclose(res.accrued, -fl.coupon * fl.w, rel_tol=1e-12)
    assert res.accrued < 0.0
    # non-vacuity: the excluded coupon's PV is ~5.0, orders of magnitude above
    # any tolerance (probe: 4.9967), so "the coupon is excluded" is a real check.
    t_ex = DC.year_fraction(settle_x, date(2026, 1, 15))
    assert fl.coupon * (1.0 + R) ** (-t_ex) > 1.0
    # dirty matches the independent recomputation on the ex-coupon flow set.
    indep, _ = _independent_dirty(inst, settle_x, _flat_nodes(), ex_coupon_days=7)
    assert math.isclose(res.dirty, indep, rel_tol=1e-12)


# --- G-spread sign test on a rising curve -------------------------------------
def test_g_spread_sign_on_rising_curve():
    inst = _bullet()
    curve = _sample_curve()  # rising: 0.03 -> 0.045 (probe)
    pos = g_spread(0.10, inst, SETTLE, curve)
    neg = g_spread(0.01, inst, SETTLE, curve)
    # probe: t_m = 1.504110 y, z_m = 0.031260 -> g(0.10) = +0.068740 and
    # g(0.01) = -0.021260; magnitudes well above the 0.01 floor below, so the
    # sign assertions are non-vacuous.
    assert pos > 0.0 and abs(pos) > 0.01
    assert neg < 0.0 and abs(neg) > 0.01


# --- load_curve nodes feed ZeroCurve (data/sample/curve.csv) ------------------
def test_sample_curve_loads_into_zero_curve():
    nodes = load_curve(CURVE_CSV)
    assert len(nodes) == 4
    curve = ZeroCurve(nodes)
    # probe: csv mixes units -- (1.0, 0.03) decimal, (2.0, 0.0325)
    # percent->decimal, (3.0, 0.035) decimal, (5.0, 0.045) percent->decimal.
    expected = [(1.0, 0.03), (2.0, 0.0325), (3.0, 0.035), (5.0, 0.045)]
    for n, (t_exp, z_exp) in zip(nodes, expected):
        assert math.isclose(n.tenor_years, t_exp, rel_tol=1e-12)
        assert math.isclose(n.zero_rate, z_exp, rel_tol=1e-12)
    for n in nodes:
        assert curve.df(n.tenor_years) == (1.0 + n.zero_rate) ** (-n.tenor_years)
        assert curve.zero_rate(n.tenor_years) == n.zero_rate


# --- construction validation (guards against silent wrong values) ------------
def test_zero_curve_validation():
    with pytest.raises(PricingError):
        ZeroCurve([CurveNode(tenor_years=1.0, zero_rate=0.03),
                   CurveNode(tenor_years=1.0, zero_rate=0.04)])  # duplicate tenor
    with pytest.raises(PricingError):
        ZeroCurve([CurveNode(tenor_years=2.0, zero_rate=-1.5)])  # (1+z)**(-t) complex trap
    with pytest.raises(PricingError):
        ZeroCurve([])


# --- CLI: table output, json payload, exit codes ------------------------------
def test_curve_price_cli_table(tmp_path, capsys):
    spec = _write_spec(tmp_path)
    code, out, err = _invoke(capsys, ["curve-price", spec,
                                      "--curve", str(CURVE_CSV),
                                      "--settlement", "2025-07-15"])
    assert code == 0
    assert err == ""
    assert "Bond: curve-test" in out
    assert "Cash flows:" in out
    assert "Clean price:" in out
    assert "Dirty price:" in out


def test_curve_price_cli_json_matches_library(tmp_path, capsys):
    spec = _write_spec(tmp_path)
    code, out, err = _invoke(capsys, ["curve-price", spec,
                                      "--curve", str(CURVE_CSV),
                                      "--settlement", "2025-07-15",
                                      "--format", "json"])
    assert code == 0
    payload = json.loads(out)
    res = curve_price(_bullet(), SETTLE, _sample_curve())
    assert math.isclose(payload["dirty"], res.dirty, rel_tol=1e-12)
    assert payload["interp"] == "linear_zero"
    assert payload["spread"] == 0.0


def test_z_spread_cli(tmp_path, capsys):
    spec = _write_spec(tmp_path)
    target = curve_price(_bullet(), SETTLE, _sample_curve(), spread=0.0025).dirty
    code, out, err = _invoke(capsys, ["z-spread", spec,
                                      "--curve", str(CURVE_CSV),
                                      "--settlement", "2025-07-15",
                                      "--target-dirty", repr(target),
                                      "--format", "json"])
    assert code == 0
    payload = json.loads(out)
    assert payload["converged"] is True
    # probe: recovery ~1e-16 through the same code path.
    assert abs(payload["spread"] - 0.0025) <= 1e-10


def test_curve_cli_exit_codes(tmp_path, capsys):
    spec = _write_spec(tmp_path)
    curve_args = ["--curve", str(CURVE_CSV), "--settlement", "2025-07-15"]
    # unknown interpolation -> argparse choice -> CLIInputError -> 2.
    code, out, err = _invoke(capsys, ["curve-price", spec, *curve_args,
                                      "--interp", "magic"])
    assert code == 2 and err.startswith("error:") and "Traceback" not in err
    # missing required --target-dirty -> 2.
    code, out, err = _invoke(capsys, ["z-spread", spec, *curve_args])
    assert code == 2 and err.startswith("error:")
    # missing curve file -> SchemaError (MarketDataError) -> 2.
    code, out, err = _invoke(capsys, ["curve-price", spec,
                                      "--curve", str(tmp_path / "nope.csv"),
                                      "--settlement", "2025-07-15"])
    assert code == 2 and err.startswith("error:")
    # impossible (negative) target -> explicit failure RESULT -> 1, like cmd_yield.
    code, out, err = _invoke(capsys, ["z-spread", spec, *curve_args,
                                      "--target-dirty", "-5"])
    assert code == 1 and "z-spread solve failed" in err