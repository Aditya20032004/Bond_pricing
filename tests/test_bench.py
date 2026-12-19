"""PHASE 6 benchmark smoke tests — tiny sizes, 2 repetitions.

Structure-only assertions: output files exist, every required field is
present, medians are positive, the markdown contains the required sections
and tables. One fidelity check: the split pricing used by section B is
bit-identical to ``batch.batch_price`` (PHASE 4 decision). No assertions on
speed (PHASE 6 decision).
"""
import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

STATS_KEYS = ("median", "p95", "p99", "min", "max", "ci95_low", "ci95_hi")
ENV_KEYS = ("cpu_model", "logical_cores", "ram_total_kb", "ram_total_gb",
            "python_version", "numpy_version", "numba_version",
            "llvmlite_version", "git_commit", "corpus_seed", "machine_note")

TINY_KERNEL_SIZES = (64, 512)
TINY_E2E_SIZES = (8, 32)
TINY_SCALAR_CALLS = 64


def _load_run_bench():
    path = REPO_ROOT / "bench" / "run_bench.py"
    spec = importlib.util.spec_from_file_location("run_bench_phase6", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def bench_mod_and_results(tmp_path_factory):
    """Run the benchmark once per module at tiny sizes with 2 repetitions."""
    mod = _load_run_bench()
    out_dir = tmp_path_factory.mktemp("bench_out")
    results = mod.run(out_dir=out_dir, reps=2, kernel_sizes=TINY_KERNEL_SIZES,
                      e2e_sizes=TINY_E2E_SIZES, scalar_calls=TINY_SCALAR_CALLS)
    return mod, out_dir, results


def _check_stats_positive(d, where):
    for k in STATS_KEYS:
        assert k in d, f"{where}: missing stat {k!r}"
        v = d[k]
        assert isinstance(v, float), f"{where}: {k}={v!r} not a float"
        assert v > 0.0, f"{where}: {k}={v} not positive"


def test_output_files_exist(bench_mod_and_results):
    _, out_dir, _ = bench_mod_and_results
    assert (out_dir / "bench.json").is_file(), "out/bench.json was not written"
    assert (out_dir / "bench.md").is_file(), "out/bench.md was not written"


def test_json_has_every_required_field(bench_mod_and_results):
    _, out_dir, _ = bench_mod_and_results
    data = json.loads((out_dir / "bench.json").read_text())

    env = data["environment"]
    for k in ENV_KEYS:
        assert k in env, f"environment missing {k!r}"
    assert isinstance(env["logical_cores"], int) and env["logical_cores"] > 0
    assert env["cpu_model"], "cpu_model is empty"
    assert env["python_version"] and env["numpy_version"]

    a_rows = data["A_kernel_throughput"]
    assert [r["batch_size"] for r in a_rows] == list(TINY_KERNEL_SIZES)
    for r in a_rows:
        assert r["reps"] == 2
        _check_stats_positive(r["seconds"], f"A n={r['batch_size']}")
        assert r["bonds_per_second"] > 0.0

    b_rows = data["B_end_to_end"]
    assert [r["n"] for r in b_rows] == list(TINY_E2E_SIZES)
    for r in b_rows:
        assert r["reps"] == 2
        for phase in ("generate_s", "construct_s", "price_s", "total_s"):
            _check_stats_positive(r[phase], f"B n={r['n']} {phase}")
        assert r["bonds_per_second_e2e"] > 0.0

    c = data["C_scalar_latency_us"]
    assert c["calls"] == TINY_SCALAR_CALLS
    for metric in ("price_from_yield_us", "yield_from_price_us"):
        _check_stats_positive(c[metric], f"C {metric}")
        assert c[metric]["aggregate_wall_us_per_call"] > 0.0

    d_rows = data["D_scaling_per_bond"]
    assert [r["batch_size"] for r in d_rows] == list(TINY_E2E_SIZES)
    for r in d_rows:
        for k in ("us_per_bond_total", "us_per_bond_construct",
                  "us_per_bond_price", "bonds_per_second_e2e"):
            assert r[k] > 0.0, f"D n={r['batch_size']}: {k}={r[k]} not positive"


def test_markdown_contains_required_content(bench_mod_and_results):
    _, out_dir, _ = bench_mod_and_results
    md = (out_dir / "bench.md").read_text()
    for needle in ("# Benchmarks", "## Environment", "## Protocol",
                   "## A.", "## B.", "## C.", "## D.",
                   "What each number includes", "this one machine"):
        assert needle in md, f"bench.md missing {needle!r}"
    # tables present
    assert "|---" in md, "bench.md has no markdown tables"
    for col in ("batch_size", "median_s", "bonds_per_second",
                "us_per_bond_total", "aggregate_wall_us_per_call"):
        assert col in md, f"bench.md missing column {col!r}"


def test_split_pricing_matches_batch_price_bit_identical(bench_mod_and_results):
    """Section B's mirrored pricing must be bit-identical to batch_price."""
    mod, _, _ = bench_mod_and_results
    if mod.bullet_dirty is None:
        pytest.skip("numba unavailable — kernel path not exercised")
    from yubi_bond import corpus
    from yubi_bond.batch import batch_price
    from yubi_bond.run import _build

    term = corpus.generate(16)
    insts, settles, ys = _build(term)
    expected = batch_price(insts, settles, ys, 0)
    got, _, _ = mod.price_split(insts, settles, ys, 0)

    assert len(got) == len(expected)
    for g, e in zip(got, expected):
        assert g.dirty == e.dirty
        assert g.clean == e.clean
        assert g.accrued == e.accrued
        assert g.w == e.w
        assert g.prev == e.prev
        assert g.next == e.next
        assert g.flows == e.flows
        assert g.accrued_amount == e.accrued_amount
        assert g.settlement_amount == e.settlement_amount