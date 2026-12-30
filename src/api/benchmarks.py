"""Live timing runner over corpus.py + batch.py, plus the saved baseline."""
from __future__ import annotations

import json
import math
import os
import platform
import time
from datetime import datetime, timezone
from typing import Any, Optional

from yubi_bond import batch as engine_batch
from yubi_bond import corpus as engine_corpus
from yubi_bond import run as engine_run
from yubi_bond.pricing import price

from . import config
from .adapter import ADAPTER_MODE
from .schemas import BenchmarkRequest

BATCH_SIZES = (100, 1000, 5000, 10000, 50000)
HISTOGRAM_BINS = 10


def total_ram_gb() -> Optional[float]:
    try:
        with open("/proc/meminfo") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    kib = int(line.split()[1])
                    return round(kib / 1024 / 1024, 2)
    except OSError:
        return None
    return None


def system_environment() -> dict[str, Any]:
    try:
        import numpy  # noqa: F401
        numpy_available = True
    except ImportError:
        numpy_available = False
    return {
        "os": platform.system(),
        "arch": platform.machine(),
        "cpu_count": os.cpu_count(),
        "python_version": platform.python_version(),
        "total_ram_gb": total_ram_gb(),
        "numpy_available": numpy_available,
        "adapter_mode": ADAPTER_MODE,
    }


def _nearest_rank_ms(sorted_ns: list[int], quantile: float) -> float:
    n = len(sorted_ns)
    index = min(n - 1, max(0, int(math.ceil(quantile * n)) - 1))
    return sorted_ns[index] / 1e6


def _histogram(sorted_ns: list[int]) -> dict[str, Any]:
    low, high = sorted_ns[0], sorted_ns[-1]
    if high == low:
        width = 1
        counts = [len(sorted_ns)] + [0] * (HISTOGRAM_BINS - 1)
    else:
        width = (high - low) / HISTOGRAM_BINS
        counts = [0] * HISTOGRAM_BINS
        for value in sorted_ns:
            counts[min(HISTOGRAM_BINS - 1, int((value - low) / width))] += 1
    edges_ms = [(low + i * width) / 1e6 for i in range(HISTOGRAM_BINS + 1)]
    return {"bin_edges_ms": edges_ms, "counts": counts, "unit": "ms"}


def run_benchmark(request: BenchmarkRequest) -> dict[str, Any]:
    if request.batch_size not in BATCH_SIZES:
        raise ValueError(f"batch_size must be one of {BATCH_SIZES}")

    corpus = engine_corpus.generate(request.batch_size, request.seed)
    insts, settles, ys = engine_run._build(corpus)

    warmup = min(request.warmup_count, len(corpus))
    for index in range(warmup):
        price(insts[index], settles[index], ys[index])

    latencies_ns: list[int] = []
    for inst, settle, yield_ in zip(insts, settles, ys):
        started = time.perf_counter_ns()
        price(inst, settle, yield_)
        latencies_ns.append(time.perf_counter_ns() - started)
    latencies_ns.sort()

    batch_started = time.perf_counter_ns()
    engine_batch.batch_price(insts, settles, ys, 0)
    batch_wall_ns = time.perf_counter_ns() - batch_started

    return {
        "batch_size": request.batch_size,
        "seed": request.seed,
        "wall_ms": batch_wall_ns / 1e6,
        "throughput_bonds_per_sec": len(corpus) / (batch_wall_ns / 1e9),
        "latency_ms": {
            "min": latencies_ns[0] / 1e6,
            "p50": _nearest_rank_ms(latencies_ns, 0.50),
            "p95": _nearest_rank_ms(latencies_ns, 0.95),
            "p99": _nearest_rank_ms(latencies_ns, 0.99),
            "p99_9": _nearest_rank_ms(latencies_ns, 0.999),
            "max": latencies_ns[-1] / 1e6,
            "mean": sum(latencies_ns) / len(latencies_ns) / 1e6,
        },
        "histogram_bins": _histogram(latencies_ns),
        "warmup_count": warmup,
        "latency_source": "per-bond scalar price() calls",
        "throughput_source": "engine batch_price() pass (NumPy fast path when available)",
        "environment": system_environment(),
        "adapter_mode": ADAPTER_MODE,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }


def read_baseline() -> Optional[dict[str, Any]]:
    if not config.TIMING_BASELINE_PATH.exists():
        return None
    payload = json.loads(config.TIMING_BASELINE_PATH.read_text())
    stat = config.TIMING_BASELINE_PATH.stat()
    return {
        "baseline": payload,
        "source": str(config.TIMING_BASELINE_PATH.relative_to(config.REPO_ROOT)),
        "file_modified_utc": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
    }