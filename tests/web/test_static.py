"""Static-frontend contract tests (WEBAPP.md sections 5, 6 and 8).

These check the frontend against its contract WITHOUT a browser: the files
exist and are served with security headers, no http(s) URL literal appears in
any static file, no inline scripts/style attributes/event handlers (CSP),
every /api path the JS references is a real route in app.openapi(), every
element id the JS touches exists in index.html, and each JS file parses
(node --check when node is available -- section 8: skip otherwise).

The XSS rule (section 5: never innerHTML with API or user text) is checked at
the source level, which is what a browserless contract test can verify:
innerHTML is never assigned in any static JS file, the only module that puts
text into the DOM (format.js) assigns textContent, and pricer.js renders
payload.bond_id through that path -- so a bond id like
"<script>alert('xss')</script>" is inserted as text and never parsed as markup.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

import yubi_web
from yubi_web.app import create_app

STATIC_DIR = Path(yubi_web.__file__).resolve().parent / "static"

#: The attack the section-5 rule guards against, echoed verbatim into the DOM.
XSS_BOND_ID = "<script>alert('xss')</script>"

URL_PATTERN = re.compile(r"https?://")
GET_ELEMENT_BY_ID = re.compile(r"""getElementById\(\s*['"]([^'"]+)['"]\s*\)""")
HTML_ID = re.compile(r'id="([^"]+)"')
JS_API_PATH = re.compile(r"""["'](/api/[^"']*)["']""")
# Actual innerHTML usage = an assignment (that is what parses markup);
# prose mentions in comments are documentation, not usage.
INNERHTML_ASSIGN = re.compile(r"innerHTML\s*=[^=]")


def _static_files() -> list:
    return sorted(p for p in STATIC_DIR.rglob("*") if p.is_file())


def _js_files() -> list:
    js_dir = STATIC_DIR / "js"
    return sorted(js_dir.rglob("*.js")) if js_dir.is_dir() else []


def test_static_files_exist():
    assert STATIC_DIR.is_dir(), "W3 must create src/yubi_web/static/"
    assert (STATIC_DIR / "index.html").is_file()
    assert (STATIC_DIR / "app.css").is_file()
    assert (STATIC_DIR / "css" / "3d.css").is_file(), "missing css/3d.css (3D chart controls)"
    for name in ("api.js", "format.js", "main.js",
                 "pricer.js", "yield.js", "schedule.js",
                 "batch.js", "curves.js", "curve-corpus.js", "curve-results.js",
                 "ingest.js", "bench.js", "about.js",
                 "state.js", "bond-picker.js"):
        assert (STATIC_DIR / "js" / name).is_file(), f"missing js/{name}"
    # H4 removed the legacy monolithic chart module entirely; every chart now
    # lives under js/charts/ (line/bars/scatter/histogram + the 3D modules).
    assert not (STATIC_DIR / "js" / "charts.js").exists(), "charts.js must be gone (H4)"


def test_index_served_and_api_routes_keep_precedence(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "<!DOCTYPE html>" in r.text
    # The static mount sits at "/" but the API routers were mounted first.
    assert client.get("/api/health").json() == {"status": "ok"}


def test_security_headers_on_static_responses(client):
    for path in ("/", "/app.css", "/js/api.js"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers["content-security-policy"] == "default-src 'self'"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "no-referrer"


def test_no_http_urls_in_any_static_file():
    files = _static_files()
    assert files, "no static files found"
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        assert not URL_PATTERN.search(text), f"{path.name} contains an http(s) URL"


def test_no_setAttribute_style_in_static_files() -> None:
    """Section 14: no inline style attributes; CSSOM assignment is allowed."""
    pattern = re.compile(r"""setAttribute\(\s*['"]style['"]""")
    bad = [js.name for js in _js_files()
           if pattern.search(js.read_text(encoding="utf-8"))]
    assert not bad, f"setAttribute('style') used in: {bad}"


def test_index_has_no_inline_scripts_styles_or_handlers() -> None:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    # CSP (section 5): script tags must carry src=, no style= attributes,
    # no inline event handlers anywhere.
    assert not re.search(r"<script(?![^>]*\bsrc=)", html, re.IGNORECASE)
    assert not re.search(r"\sstyle\s*=", html, re.IGNORECASE)
    assert not re.search(r"\son[a-z]+\s*=", html, re.IGNORECASE)


def test_js_api_paths_exist_in_openapi(client):
    paths = set(client.get("/openapi.json").json()["paths"])
    used = set()
    for js in _js_files():
        used.update(JS_API_PATH.findall(js.read_text(encoding="utf-8")))
    assert used, "no /api paths referenced from JS"
    missing = used - paths
    assert not missing, f"JS references unknown API paths: {sorted(missing)}"


def test_js_element_ids_exist_in_index_html():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    defined = set(HTML_ID.findall(html))
    used = set()
    for js in _js_files():
        used.update(GET_ELEMENT_BY_ID.findall(js.read_text(encoding="utf-8")))
    assert used, "no element ids referenced from JS"
    missing = used - defined
    assert not missing, f"JS references ids missing from index.html: {sorted(missing)}"


def test_node_check_each_js_file():
    js_files = _js_files()
    assert js_files, "no JS files found"
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available (section 8: skip otherwise)")
    for js in js_files:
        result = subprocess.run([node, "--check", str(js)],
                                capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, \
            f"node --check {js.name} failed: {result.stderr.strip()}"


def test_state_module_emits_bond_selected_and_returns_spec():
    """F2 contract (WEBAPP.md section 11): state.js is a plain in-memory
    module -- node imports it, setBond() emits "bond-selected" carrying the
    stored spec, and getBond() returns that same object back.  Skipped when
    node is absent (section 8)."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available (section 8: skip otherwise)")
    state_uri = (STATIC_DIR / "js" / "state.js").as_uri()
    script = f"""
      (async () => {{
        const state = await import("{state_uri}");
        const seen = [];
        state.on("bond-selected", (bond) => seen.push(bond));
        const spec = {{ id: "probe", face: 100, settlement_date: "2024-01-02", yield: 0.05 }};
        state.setBond(spec);
        if (seen.length !== 1 || seen[0] !== spec) {{
          console.error("bond-selected was not emitted with the stored spec");
          process.exit(1);
        }}
        if (state.getBond() !== spec) {{
          console.error("getBond() did not return the stored spec");
          process.exit(1);
        }}
        const initial = state.getCorpusSource();
        if (initial.n !== 1000 || initial.seed !== 12345 || initial.amortizing_share !== 0.0) {{
          console.error("corpus source defaults are not the section-11 values");
          process.exit(1);
        }}
        state.setCorpusSource({{ n: 7, seed: 3, amortizing_share: 0.5 }});
        const after = state.getCorpusSource();
        if (after.n !== 7 || after.seed !== 3 || after.amortizing_share !== 0.5) {{
          console.error("corpus source round-trip failed");
          process.exit(1);
        }}
        console.log("state-ok");
      }})().catch((err) => {{ console.error(err); process.exit(1); }});
    """
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f"state.js contract failed: {result.stderr.strip()}"
    assert "state-ok" in result.stdout


def test_curves_module_formats_curve_text_in_node():
    """H4 contract: curves.js imports cleanly under node (no top-level DOM
    access) and curveFormat -- exported for this test -- classifies the raw
    textarea text exactly the way the Curves view sends it: "json" iff the
    first non-space character is [ or {, otherwise "csv".  Parsing itself is
    the server's job (marketdata.parse_curve_text), so the client only
    classifies; parseCurveText must be gone (H4 removed client-side parsing).

    Skipped when node is absent (section 8)."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available (section 8: skip otherwise)")
    curves_uri = (STATIC_DIR / "js" / "curves.js").as_uri()
    script = f"""
      (async () => {{
        const curves = await import("{curves_uri}");
        const cases = [
          ["tenor_years,zero_rate", "csv"],
          ["   tenor_years,zero_rate", "csv"],
          ['[{{"tenor_years": 0.5, "zero_rate": 0.03}}]', "json"],
          ['  {{ "nodes": [] }}', "json"],
          ["   [1, 2]", "json"],
          ["   ", "csv"],
          ["", "csv"],
        ];
        for (const [text, expected] of cases) {{
          const got = curves.curveFormat(text);
          if (got !== expected) {{
            console.error("curveFormat mismatch for " + JSON.stringify(text)
              + ": got " + got + ", expected " + expected);
            process.exit(1);
          }}
        }}
        if (curves.parseCurveText !== undefined) {{
          console.error("parseCurveText must be gone (H4 removed client parsing)");
          process.exit(1);
        }}
        console.log("curves-format-ok");
      }})().catch((err) => {{ console.error(err); process.exit(1); }});
    """
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f"curves.js format contract failed: {result.stderr.strip()}"
    assert "curves-format-ok" in result.stdout


def test_curves_view_wires_f3_controls():
    """F3 decision pins at the source level: the Curves view carries the
    three new buttons as type="button" (never submitting the form);
    curves.js calls GET /api/sample-curve; curve-corpus.js owns the corpus
    request (POST /api/curve-price-batch with the state.js corpus source)
    and its 50-row table with the F3 columns.  (Element-id coverage for
    cv-sample / cv-plot / cv-corpus is test_js_element_ids_exist_in_index_html.)"""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    for button_id, label in (("cv-sample", "Load sample curve"),
                             ("cv-plot", "Plot curve"),
                             ("cv-corpus", "Price corpus on this curve")):
        assert re.search(rf'<button id="{button_id}" type="button">{label}</button>', html), \
            f"missing button #{button_id} ({label}) in index.html"
    curves = (STATIC_DIR / "js" / "curves.js").read_text(encoding="utf-8")
    assert '"/api/sample-curve"' in curves, "curves.js must call GET /api/sample-curve"
    corpus = (STATIC_DIR / "js" / "curve-corpus.js").read_text(encoding="utf-8")
    assert '"/api/curve-price-batch"' in corpus, \
        "curve-corpus.js must call POST /api/curve-price-batch"
    assert re.search(r'import \{[^}]*getCorpusSource[^}]*\} from "\./state\.js"', corpus), \
        "curve-corpus.js must take the corpus source from state.js"
    assert re.search(r"PAGE_SIZE = 50\b", corpus), "corpus table must page at 50 rows"
    for column in ("curve dirty", "yield-priced dirty", "difference"):
        assert column in corpus, f"corpus table must show the {column!r} column"


def test_pricer_h5a_controls_and_headings():
    """H5a decision pins at the source level: Clean/Dirty is a segmented
    control (.sf-segmented wrapper around aria-pressed buttons -- pricer.js
    keeps the toggle logic), the curve-range yield inputs are labelled
    "(decimal)", the static duplicate chart headings are gone (chart cards
    own their titles), and the Pricer view renders the H5a stacked cash-flow
    chart (section 15) instead of the old grouped bars.  (pr-sf-clean /
    pr-sf-dirty id coverage is test_js_element_ids_exist_in_index_html.)"""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert 'class="sf-segmented"' in html, \
        "Clean/Dirty must be a .sf-segmented control in index.html"
    block = html.split('class="sf-segmented"', 1)[1].split("</div>", 1)[0]
    for button_id in ("pr-sf-clean", "pr-sf-dirty"):
        assert f'id="{button_id}"' in block, \
            f"missing #{button_id} inside the segmented control"
    assert 'aria-pressed="true"' in block and 'aria-pressed="false"' in block, \
        "segmented buttons must carry aria-pressed (pricer.js toggles it)"
    for label in ("Lo yield (decimal)", "Hi yield (decimal)"):
        assert label in html, f"missing {label!r} label in index.html"
    for stale in ("<h3>Cash flows</h3>", "<h3>Price-yield curve</h3>",
                  "<h3>Zero curve</h3>", "<h3>Discount factors</h3>",
                  "<h3>Bond on curve: cash flows</h3>"):
        assert stale not in html, f"duplicate heading {stale} is back in index.html"
    pricer = (STATIC_DIR / "js" / "pricer.js").read_text(encoding="utf-8")
    assert "renderCashFlows" in pricer and "groupedBars" not in pricer, \
        "pricer.js must render the H5a stacked cash-flow chart (section 15)"


def test_bond_id_with_script_tag_renders_as_text():
    """Section 5: innerHTML is never used with API or user text.

    Source-level chain argument (no browser in this suite):
    (1) innerHTML is never ASSIGNED in any static JS file -- nothing can
        parse markup from a string anywhere (comments discussing the rule
        are prose, not usage);
    (2) format.js -- the module every view renders through (el/buildTable) --
        assigns .textContent, the only text-insertion path;
    (3) pricer.js renders payload.bond_id through that path, so an id like
        XSS_BOND_ID is inserted as inert text, never as markup.
    """
    offenders = [js.name for js in _js_files()
                 if INNERHTML_ASSIGN.search(js.read_text(encoding="utf-8"))]
    assert not offenders, f"innerHTML assigned in: {offenders}"
    formatter = (STATIC_DIR / "js" / "format.js").read_text(encoding="utf-8")
    assert re.search(r"\.textContent\s*=", formatter), \
        "format.js must assign textContent (the only DOM text path)"
    pricer = (STATIC_DIR / "js" / "pricer.js").read_text(encoding="utf-8")
    assert "bond_id" in pricer, "pricer.js must render the echoed bond id"


def test_charts_3d_modules_contract() -> None:
    """PHASE H3/H5b: the 3D renderer files exist, stay under 300 lines, and
    geom3d.js is pure maths -- no DOM access anywhere in it (section 14:
    its behaviour is pinned by tests/web/charts/geom3d.test.js).  view3d.js is
    the shared camera/interaction engine, view3d-chrome.js the shared axis-label
    and colourbar chrome; surface3d.js and scatter3d.js both build on them."""
    charts = STATIC_DIR / "js" / "charts"
    for name in ("view3d.js", "view3d-chrome.js", "geom3d.js", "surface3d.js", "scatter3d.js"):
        path = charts / name
        assert path.is_file(), f"missing js/charts/{name}"
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines <= 300, f"{name} is {lines} lines (section 14: under 300)"
    geom = (charts / "geom3d.js").read_text(encoding="utf-8")
    for token in ("document", "window", "matchMedia", "getComputedStyle",
                  "requestAnimationFrame"):
        assert token not in geom, f"geom3d.js must stay DOM-free, found {token!r}"
    # H5b: the pure fit / label-placement / tick / colourbar helpers live in geom3d.
    for sym in ("fitView", "placeLabels", "dataTicks", "colourbarStops"):
        assert f"export function {sym}" in geom, f"geom3d.js must export {sym}"
    # view3d fits the box to the canvas and exposes aria-pressed toggle controls.
    view = (charts / "view3d.js").read_text(encoding="utf-8")
    assert "fitView(" in view, "view3d.js must fit the projection via fitView"
    for label in ("Reset view", "Auto-rotate"):
        assert label in view, f"view3d.js missing control {label!r}"
    assert "aria-pressed" in view, "view3d.js toggles must carry aria-pressed"
    assert "fmtFixed(" in view, "view3d.js hover must format bare axes to 2 decimals"
    # Both charts place labels through the shared chrome and reserve margins.
    for name in ("surface3d.js", "scatter3d.js"):
        src = (charts / name).read_text(encoding="utf-8")
        assert "drawAxisLabels(" in src, f"{name} must place labels via drawAxisLabels"
        assert "margins" in src, f"{name} must reserve canvas margins for the fit"
    # surface3d adds the Wireframe toggle and the continuous colourbar.
    surface = (charts / "surface3d.js").read_text(encoding="utf-8")
    assert "Wireframe" in surface, "surface3d.js must expose the Wireframe toggle"
    assert "drawColourbar(" in surface, "surface3d.js must draw the colourbar"
    # Colourbar chrome: theme axis colour for the text (never the colormap),
    # five evenly spaced stops through fmtFixed at 2 decimals.
    chrome = (charts / "view3d-chrome.js").read_text(encoding="utf-8")
    assert "--chart-axis" in chrome, "colourbar/label text must use the theme axis colour"
    assert "colourbarStops(" in chrome, "colourbar must place its stops via colourbarStops"
    assert re.search(r"fmtFixed\([^)]*,\s*2\)", chrome), "colourbar labels format at 2 decimals"
    # css/3d.css: segmented chart-control with a visible aria-pressed active state.
    css = (STATIC_DIR / "css" / "3d.css").read_text(encoding="utf-8")
    assert ".chart-control" in css, "css/3d.css must define the segmented control"
    assert 'aria-pressed="true"' in css, "css/3d.css must style the active toggle state"


def test_no_js_file_imports_unexported_bindings():
    """H4 import contract (node): no file under static/js imports a named
    binding that its module does not export -- tests/web/js-imports.test.js
    regex-scans every `import { ... } from "./x.js"` and checks the target's
    export list.  Skipped when node is absent (section 8)."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available (section 8: skip otherwise)")
    script = Path(__file__).with_name("js-imports.test.js")
    result = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f"import contract failed:\n{result.stderr.strip()}"
    assert "js-imports-ok" in result.stdout