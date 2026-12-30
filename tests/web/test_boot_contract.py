"""Boot-path contract guards (H4 follow-up: the silent frontend deaths).

Two bugs during H4 wiring killed the entire frontend at boot, and neither was
visible to `node --check` or the id/route contracts in test_static.py:

1. Registry drift -- curves.js filled its selects from ``meta["bond_types"]``,
   but /api/meta serves ``instrument_types``.  fillSelect threw before a
   single listener was attached, boot() died, and every tab stayed inert.
2. Undefined handler -- init() wired the Plot button to ``onPlot``, which the
   rewrite never defined: a ReferenceError at init time, the same silent death.

Both classes are checkable statically (plus the live meta keys via the
conftest client), so these guards run in the plain pytest suite with no
browser -- section 8 style.
"""
import re
from pathlib import Path

import yubi_web

JS_DIR = Path(yubi_web.__file__).resolve().parent / "static" / "js"


def _js_files():
    return sorted(JS_DIR.rglob("*.js"))


def test_registry_field_keys_exist_in_meta(client):
    """Every REGISTRY_FIELDS pair's meta key must exist in live /api/meta.

    The selects are filled from meta[key]; a key the API no longer serves
    makes fillSelect throw inside init(), which kills boot() silently.
    """
    keys = set(client.get("/api/meta").json())
    checked = 0
    for path in _js_files():
        src = path.read_text()
        if "REGISTRY_FIELDS" not in src:
            continue
        block = src.split("REGISTRY_FIELDS", 1)[1].split("];", 1)[0]
        for _el_id, key in re.findall(r'\[\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\]', block):
            assert key in keys, (
                f'{path.name}: REGISTRY_FIELDS reads meta["{key}"], '
                "which /api/meta does not serve"
            )
            checked += 1
    assert checked > 0, "no REGISTRY_FIELDS pairs found -- guard went stale"


def test_meta_literal_accesses_exist_in_meta(client):
    """meta.foo / meta["foo"] literals in any JS file must be real keys."""
    keys = set(client.get("/api/meta").json())
    for path in _js_files():
        src = path.read_text()
        for key in re.findall(r"\bmeta\.([A-Za-z_]\w*)", src):
            assert key in keys, f"{path.name}: meta.{key} is not a /api/meta key"
        for key in re.findall(r'\bmeta\[\s*"([^"]+)"\s*\]', src):
            assert key in keys, f'{path.name}: meta["{key}"] is not a /api/meta key'


def test_listener_handlers_are_not_dangling():
    """A handler wired to addEventListener must occur more than once in its
    file.  An identifier occurring exactly once -- only at the wiring site --
    has no declaration or import anywhere, so it is a runtime ReferenceError
    that node --check cannot see (the H4 `onPlot` failure).  Names passed as
    object properties or destructured parameters (batch.js pager) occur many
    times and are unaffected.
    """
    checked = 0
    for path in _js_files():
        src = path.read_text()
        names = set(re.findall(
            r'addEventListener\(\s*"[a-z]+"\s*,\s*([A-Za-z_$][\w$]*)\s*\)', src))
        for name in names:
            occurrences = len(re.findall(r"\b" + re.escape(name) + r"\b", src))
            assert occurrences >= 2, (
                f"{path.name}: addEventListener wires `{name}`, which occurs "
                "only at that site -- no definition found"
            )
            checked += 1
    assert checked > 0, "no addEventListener identifier targets found"