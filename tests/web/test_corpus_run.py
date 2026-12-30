"""POST /api/corpus-run (WEBAPP.md sections 3 and 8).

The endpoint mirrors make run's pipeline for an arbitrary (n, seed):
generate -> batch pricing -> canonical batch-output SHA-256 -> the five
run.py self-checks.  Equality is against the same engine functions called
directly, and the default corpus must reproduce the recorded hash exactly
(the hash test_default_corpus_hash_unchanged pins make run; this pins the
API against the same constant).
"""
from yubi_bond import batch as _batch
from yubi_bond.corpus import DEFAULT_N, DEFAULT_SEED, generate
from yubi_bond.report import _batch_output_sha256
from yubi_bond.run import ROUNDTRIP_SAMPLE, _batch_results, _build

#: timing.json's batch_sha256 for the default corpus (recorded in
#: tests/test_amortizing.py::test_default_corpus_hash_unchanged).
RECORDED_DEFAULT_SHA = (
    "c681d1299ddba4c528a0aed20c5fe936c9132b152db317188df46d8b66e71a2b"
)

CHECK_NAMES = [
    "dirty == clean + accrued",
    "accrued within [0, coupon]",
    "price decreases at +1 bp",
    f"yield round trip ({ROUNDTRIP_SAMPLE} sample)",
    "identical runs, same hash",
]


def _engine_sha(n, seed):
    """Direct engine pipeline -- exactly what the route must reproduce."""
    corpus = generate(n, seed)
    insts, settles, ys = _build(corpus)
    results = _batch.batch_price(insts, settles, ys, 0)
    return _batch_output_sha256(_batch_results(corpus, results))


def test_corpus_run_matches_engine_exactly(client):
    r = client.post("/api/corpus-run", json={"n": 8, "seed": 99})
    assert r.status_code == 200
    body = r.json()
    assert body["n"] == 8 and body["seed"] == 99
    assert body["sha256"] == _engine_sha(8, 99)  # exact equality
    assert [c["name"] for c in body["self_checks"]] == CHECK_NAMES
    assert body["all_passed"] is True
    for c in body["self_checks"]:
        assert c["passed"] is True and c["failure_count"] == 0


def test_corpus_run_defaults(client):
    r = client.post("/api/corpus-run", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["n"] == 1000    # section 3: default n
    assert body["seed"] == 12345  # section 3: default seed
    assert body["sha256"] == _engine_sha(1000, 12345)


def test_corpus_run_default_corpus_recorded_hash(client):
    r = client.post("/api/corpus-run", json={"n": DEFAULT_N, "seed": DEFAULT_SEED})
    assert r.status_code == 200
    body = r.json()
    assert body["sha256"] == RECORDED_DEFAULT_SHA
    assert body["all_passed"] is True


def test_corpus_run_n_over_limit_422(client):
    r = client.post("/api/corpus-run", json={"n": 20001})  # over MAX_CORPUS_N
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_corpus_run_n_below_one_422(client):
    r = client.post("/api/corpus-run", json={"n": 0})
    assert r.status_code == 422


def test_corpus_run_bad_seed_type_422(client):
    r = client.post("/api/corpus-run", json={"n": 4, "seed": "abc"})
    assert r.status_code == 422


def test_corpus_run_deterministic(client):
    body = {"n": 6, "seed": 7}
    r1 = client.post("/api/corpus-run", json=body)
    r2 = client.post("/api/corpus-run", json=body)
    assert r1.status_code == r2.status_code == 200
    assert r1.content == r2.content  # byte-identical (section 8)


def test_corpus_run_seeds_change_output(client):
    r1 = client.post("/api/corpus-run", json={"n": 5, "seed": 1})
    r2 = client.post("/api/corpus-run", json={"n": 5, "seed": 2})
    assert r1.status_code == r2.status_code == 200
    assert r1.json()["sha256"] != r2.json()["sha256"]