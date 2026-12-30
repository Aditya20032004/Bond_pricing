"""Environment and filesystem configuration for the API adapter layer."""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
ENGINE_PKG_DIR = SRC_DIR / "yubi_bond"
TESTS_DIR = REPO_ROOT / "tests"

SAMPLE_BOND_PATH = REPO_ROOT / "sample_bond.json"
SAMPLE_BATCH_PATH = REPO_ROOT / "sample_batch.json"
TIMING_BASELINE_PATH = REPO_ROOT / "out" / "timing.json"
LEGACY_REPORT_PATH = REPO_ROOT / "out" / "report.html"
LEGACY_DOCS_DIR = REPO_ROOT / "docs" / "site"
WEB_DIST_DIR = SRC_DIR / "web" / "dist"
SUBMISSION_MD_PATH = REPO_ROOT / "SUBMISSION.md"
AI_AUDIT_LOG_PATH = REPO_ROOT / "AI_AUDIT_LOG.md"
DOCS_DIR = REPO_ROOT / "docs"

MAX_SURFACE_DIM = 48
MAX_VERIFY_BATCH = 50000
MAX_BENCH_BATCH = 50000
STRESS_MAX_BODY_BYTES = 64 * 1024
STRESS_CALL_TIMEOUT_S = 5.0
VERIFY_TIMEOUT_S = 60.0
RUN_BUFFER_SIZE = 10
RUN_BUFFER_TTL_S = 30 * 60.0
SURFACE_CACHE_SIZE = 64
SAMPLE_BATCH_PREVIEW_ROWS = 20
SUBMISSION_MAX_WORDS = 800

GIT_COMMIT_SHA_ENV = "GIT_COMMIT_SHA"
CORS_ALLOW_ORIGINS_ENV = "CORS_ALLOW_ORIGINS"
DEFAULT_CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"


def cors_origins() -> list[str]:
    raw = os.environ.get(CORS_ALLOW_ORIGINS_ENV, DEFAULT_CORS_ORIGINS)
    return [origin.strip() for origin in raw.split(",") if origin.strip()]