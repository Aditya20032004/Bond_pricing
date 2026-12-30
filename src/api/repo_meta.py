"""Reads real repo artifacts: SUBMISSION.md, AI_AUDIT_LOG.md, docs/, module graph."""
from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

from . import config

COMMIT_CONTEXT_PATTERN = re.compile(r"(commit|sha|hash)[^\n]{0,80}?\b[0-9a-f]{7,40}\b", re.IGNORECASE)
HEADING_PATTERN = re.compile(r"^#{1,6}\s+(.+)$", re.MULTILINE)

REQUIRED_FILES = [
    "README.md",
    "SUBMISSION.md",
    "AI_AUDIT_LOG.md",
    "Dockerfile",
    "Makefile",
    "pyproject.toml",
    "requirements.txt",
    "src/",
    "tests/",
]

DOC_FILES = ["CONVENTIONS.md", "FINDINGS.md", "FEATURES.html"]


def _file_info(path: Path) -> dict[str, Any]:
    return {
        "name": path.name,
        "exists": path.exists(),
        "bytes": path.stat().st_size if path.exists() else None,
    }


def submission_meta() -> dict[str, Any]:
    submission_path = config.SUBMISSION_MD_PATH
    submission_text = submission_path.read_text() if submission_path.exists() else ""
    submission_words = len(submission_text.split())

    audit_path = config.AI_AUDIT_LOG_PATH
    audit_text = audit_path.read_text() if audit_path.exists() else ""

    docs_entries = [_file_info(config.DOCS_DIR / name) for name in DOC_FILES]
    site_dir = config.LEGACY_DOCS_DIR
    docs_entries.append({
        "name": "site/",
        "exists": site_dir.is_dir(),
        "bytes": None,
        "html_pages": sorted(p.name for p in site_dir.glob("*.html")) if site_dir.is_dir() else [],
    })

    return {
        "submission": {
            "exists": submission_path.exists(),
            "path": str(submission_path.relative_to(config.REPO_ROOT)),
            "word_count": submission_words,
            "max_words": config.SUBMISSION_MAX_WORDS,
            "within_limit": submission_words <= config.SUBMISSION_MAX_WORDS,
            "sections_detected": HEADING_PATTERN.findall(submission_text),
            "has_target_commit_hash": bool(COMMIT_CONTEXT_PATTERN.search(submission_text)),
            "content_markdown": submission_text if submission_path.exists() else None,
        },
        "ai_audit_log": {
            "exists": audit_path.exists(),
            "path": str(audit_path.relative_to(config.REPO_ROOT)),
            "word_count": len(audit_text.split()),
            "content_markdown": audit_text if audit_path.exists() else None,
        },
        "docs": docs_entries,
        "required_files": [
            {"name": name, "exists": (config.REPO_ROOT / name).exists()}
            for name in REQUIRED_FILES
        ],
    }


def _analyze_file(path: Path, package: str) -> dict[str, Any]:
    text = path.read_text()
    tree = ast.parse(text)
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level > 0 and node.module:
                imports.append(f"{package}.{node.module}")
            elif node.module and node.module.startswith("yubi_bond"):
                imports.append(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("yubi_bond"):
                    imports.append(alias.name)
    classes = [node.name for node in tree.body if isinstance(node, ast.ClassDef)]
    functions = [
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_")
    ]
    return {
        "path": str(path.relative_to(config.REPO_ROOT)),
        "module": path.stem,
        "loc": len(text.splitlines()),
        "classes": classes,
        "public_functions": functions,
        "internal_imports": sorted(set(imports)),
    }


def architecture() -> dict[str, Any]:
    engine_paths = sorted(
        p for p in config.ENGINE_PKG_DIR.glob("*.py") if "__pycache__" not in p.parts
    )
    test_paths = sorted(p for p in config.TESTS_DIR.glob("test_*.py"))

    engine_entries = [_analyze_file(p, "yubi_bond") for p in engine_paths]
    test_entries = [_analyze_file(p, "tests") for p in test_paths]
    test_texts = {p: p.read_text() for p in test_paths}

    coverage: dict[str, list[str]] = {}
    for entry in engine_entries:
        stem = entry["module"]
        if stem == "__init__":
            continue
        pattern = re.compile(rf"\b{re.escape(stem)}\b")
        coverage[stem] = [
            str(p.relative_to(config.REPO_ROOT))
            for p, text in test_texts.items()
            if pattern.search(text)
        ]

    return {
        "engine_modules": engine_entries,
        "tests": test_entries,
        "test_coverage": coverage,
        "counts": {
            "engine_files": len(engine_entries),
            "engine_loc": sum(entry["loc"] for entry in engine_entries),
            "test_files": len(test_entries),
            "test_loc": sum(entry["loc"] for entry in test_entries),
        },
    }