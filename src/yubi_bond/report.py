"""Static HTML report generator (PHASE 5b-2).

Produces a self-contained ``out/report.html``: inline CSS, an inline SVG
price-yield curve, no CDN, no JavaScript libraries.  Works in light and dark
mode via ``prefers-color-scheme``.

DETERMINISM (the contract ``tests/test_report.py`` enforces)
    ``build_report(data)`` is a PURE function of its input dict: it reads no
    clock, generates no random values, and performs no file or network I/O, so
    identical input always yields byte-identical HTML.  All dict iteration is
    sorted and every float is rendered through a fixed format string.

    The report contains NO timing and NO timestamps.  The batch summary shows
    the bond count, the failure count, and the SHA-256 of the batch output —
    the hash is taken over a deterministic canonical serialization of the batch
    results (sorted keys, fixed-format floats, no timing), never over the CLI
    batch JSON (which embeds a wall-clock ``total_time_s``).

    Elapsed time is never placed in the HTML.  ``make run`` prints elapsed
    seconds to the terminal and writes ``out/timing.json``; neither is hashed or
    tested for equality.  ``make report`` (no ``--timed``) reads no clock at all,
    so ``out/report.html`` is byte-for-byte reproducible.

Standard library only (hashlib, html, json, argparse, time, pathlib, datetime).
"""
from __future__ import annotations

import hashlib
import html
import json
from datetime import date
from typing import Any, Optional, Sequence

# --------------------------------------------------------------------------- #
# Formatting helpers (presentation only; the float64 pricing path is untouched).
# --------------------------------------------------------------------------- #
def _esc(value: Any) -> str:
    """HTML-escape any value, including user-supplied strings (bond IDs, etc.)."""
    return html.escape(str(value), quote=True)


def _money(x: float) -> str:
    return f"{x:,.2f}"


def _pct(x: float) -> str:
    return f"{x * 100:.3f}%"


def _num(x: float, nd: int = 6) -> str:
    return f"{x:.{nd}f}"


# --------------------------------------------------------------------------- #
# Canonical, deterministic serialization — used ONLY to hash the batch output.
# --------------------------------------------------------------------------- #
def _canonical(obj: Any) -> str:
    """Deterministic string form: sorted dict keys, fixed-format floats.

    Never touches the float64 pricing path; exists so the batch-output SHA-256
    is reproducible across runs (and across dict insertion orders).
    """
    if obj is None:
        return "null"
    if isinstance(obj, bool):                    # bool before int (bool subclasses int)
        return "true" if obj else "false"
    if isinstance(obj, int):
        return str(obj)
    if isinstance(obj, float):
        return f"{obj:.6f}"
    if isinstance(obj, str):
        return json.dumps(obj)
    if isinstance(obj, dict):
        items = ", ".join(f"{json.dumps(k)}: {_canonical(obj[k])}" for k in sorted(obj))
        return "{" + items + "}"
    if isinstance(obj, (list, tuple)):
        return "[" + ", ".join(_canonical(v) for v in obj) + "]"
    return json.dumps(str(obj))


def _batch_output_sha256(results: Sequence[dict]) -> str:
    """SHA-256 of the canonical batch output (deterministic; carries no timing)."""
    return hashlib.sha256(_canonical(list(results)).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Inline CSS (light + dark via prefers-color-scheme).  No external resources.
# --------------------------------------------------------------------------- #
_CSS = """
:root{color-scheme:light dark;--bg:#ffffff;--fg:#111827;--muted:#6b7280;
--accent:#2563eb;--card:#f8fafc;--border:#e5e7eb;--grid:#e5e7eb;}
@media (prefers-color-scheme:dark){:root{--bg:#0b1220;--fg:#e5e7eb;--muted:#9ca3af;
--accent:#60a5fa;--card:#111827;--border:#1f2937;--grid:#1f2937;}}
*{box-sizing:border-box;}
body{margin:0;background:var(--bg);color:var(--fg);
font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;line-height:1.5;}
.wrap{max-width:920px;margin:0 auto;padding:32px 20px;}
h1{font-size:1.6rem;margin:0 0 4px;}
h2{font-size:1.15rem;margin:28px 0 10px;border-bottom:1px solid var(--border);
padding-bottom:6px;}
.muted{color:var(--muted);margin:0 0 8px;}
table{border-collapse:collapse;width:100%;font-size:0.92rem;}
.kv th{text-align:left;color:var(--muted);font-weight:600;padding:5px 12px 5px 0;
width:42%;vertical-align:top;}
.kv td{padding:5px 0;}
.sched th,.sched td{border-bottom:1px solid var(--border);padding:6px 10px;
text-align:left;}
.sched th{color:var(--muted);font-weight:600;}
.sched td.num,.sched th.num{text-align:right;font-variant-numeric:tabular-nums;}
.curve{margin:12px 0;background:var(--card);border:1px solid var(--border);
border-radius:10px;padding:12px;}
.curve svg{width:100%;height:auto;display:block;color:var(--fg);}
.curve .grid{stroke:var(--grid);stroke-width:1;}
.curve .axis{stroke:var(--muted);stroke-width:1.5;}
.curve .tick{fill:var(--muted);font-size:11px;}
.curve .axis-label{fill:var(--muted);font-size:12px;font-weight:600;}
.curve .dot{fill:var(--accent);}
.hash{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:0.78rem;
word-break:break-all;color:var(--fg);}
figcaption{color:var(--muted);font-size:0.85rem;margin-top:8px;text-align:center;}
footer{color:var(--muted);font-size:0.8rem;margin-top:28px;border-top:1px solid
var(--border);padding-top:12px;}
"""


# --------------------------------------------------------------------------- #
# Inline SVG price-yield curve (deterministic; currentColor follows the theme).
# --------------------------------------------------------------------------- #
def _svg_curve(points: Sequence[Sequence[float]],
               width: int = 760, height: int = 340) -> str:
    """Inline SVG of dirty price vs. annual yield.  ``points`` = [[yield, price]].

    Coordinates are computed from the points only — no randomness, no clock.
    The polyline uses ``currentColor`` and grid/axes use CSS variables, so the
    chart adapts to light and dark mode.
    """
    if len(points) < 2:
        return '<p class="muted">Not enough points to draw the curve.</p>'
    ml, mr, mt, mb = 64, 24, 20, 46
    pw = width - ml - mr
    ph = height - mt - mb
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    sx = (xmax - xmin) or 1.0
    sy = (ymax - ymin) or 1.0

    def X(x: float) -> float:
        return ml + (x - xmin) / sx * pw

    def Y(y: float) -> float:
        return mt + (ymax - y) / sy * ph

    pts = " ".join(f"{X(x):.2f},{Y(y):.2f}" for x, y in points)

    def ticks(lo: float, hi: float, n: int) -> list[float]:
        step = (hi - lo) / (n - 1)
        return [lo + i * step for i in range(n)]

    parts: list[str] = []
    for xv in ticks(xmin, xmax, 5):
        gx = X(xv)
        parts.append(f'<line x1="{gx:.2f}" y1="{mt}" x2="{gx:.2f}" '
                     f'y2="{mt + ph}" class="grid"/>')
        parts.append(f'<text x="{gx:.2f}" y="{mt + ph + 18}" class="tick" '
                     f'text-anchor="middle">{xv * 100:.1f}%</text>')
    for yv in ticks(ymin, ymax, 5):
        gy = Y(yv)
        parts.append(f'<line x1="{ml}" y1="{gy:.2f}" x2="{ml + pw}" '
                     f'y2="{gy:.2f}" class="grid"/>')
        parts.append(f'<text x="{ml - 8}" y="{gy + 4:.2f}" class="tick" '
                     f'text-anchor="end">{yv:.1f}</text>')

    return (
        f'<svg viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Price versus yield curve" '
        f'preserveAspectRatio="xMidYMid meet">'
        + "".join(parts)
        + f'<polyline points="{pts}" fill="none" stroke="currentColor" '
        f'stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<line x1="{ml}" y1="{mt}" x2="{ml}" y2="{mt + ph}" class="axis"/>'
        f'<line x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" '
        f'class="axis"/>'
        f'<text x="{ml + pw / 2:.2f}" y="{height - 6}" class="axis-label" '
        f'text-anchor="middle">Yield</text>'
        f'<text x="16" y="{mt + ph / 2:.2f}" class="axis-label" '
        f'text-anchor="middle" transform="rotate(-90 16 {mt + ph / 2:.2f})">'
        f'Price</text>'
        f'</svg>'
    )


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]],
           cls: str = "sched") -> str:
    out = [f'<table class="{cls}">', "<thead><tr>"]
    for j, h in enumerate(headers):
        align = " class=\"num\"" if j > 0 and cls == "sched" else ""
        out.append(f"<th{align}>{_esc(h)}</th>")
    out.append("</tr></thead><tbody>")
    for r in rows:
        out.append("<tr>")
        for j, cell in enumerate(r):
            align = " class=\"num\"" if j > 0 and cls == "sched" else ""
            out.append(f"<td{align}>{cell}</td>")
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def _kv_table(rows: Sequence[tuple[str, str]]) -> str:
    out = ['<table class="kv">']
    for k, v in rows:
        out.append(f"<tr><th>{_esc(k)}</th><td>{v}</td></tr>")
    out.append("</table>")
    return "".join(out)


# --------------------------------------------------------------------------- #
# The pure report builder.
# --------------------------------------------------------------------------- #
def build_report(data: dict) -> str:
    """Render the full self-contained HTML report from ``data``.  Pure.

    ``data`` is a dict with keys ``bond_id``, ``inputs``, ``schedule``, ``price``,
    ``risk``, ``curve``, ``batch``.  This function reads no clock, generates no
    random values, and performs no I/O; all dict iteration is sorted and floats
    go through a fixed format string, so identical ``data`` always yields
    byte-identical HTML.

    The batch summary shows the bond count, the failure count, and the SHA-256
    of the batch output — no timing, no timestamps anywhere in the HTML.
    """
    bond_id = data.get("bond_id")
    inputs = data["inputs"]
    schedule = data["schedule"]
    price = data["price"]
    risk = data["risk"]
    curve = data["curve"]
    batch = data["batch"]

    bid_display = _esc(bond_id) if bond_id else "(unnamed)"

    # Bond inputs — fixed display order; floats through fixed format strings.
    inputs_rows = [
        ("Bond ID", bid_display),
        ("Face", _money(inputs["face"])),
        ("Coupon rate", _pct(inputs["coupon_rate"])),
        ("Frequency", str(inputs["frequency"])),
        ("Issue date", _esc(inputs["issue_date"])),
        ("Maturity date", _esc(inputs["maturity_date"])),
        ("Day count", _esc(inputs["day_count"])),
        ("Calendar", _esc(inputs["calendar"])),
        ("Business-day convention", _esc(inputs["bd_convention"])),
        ("Stub front", _esc(inputs["stub_front"])),
        ("Stub back", _esc(inputs["stub_back"])),
        ("EOM", "yes" if inputs["eom"] else "no"),
        ("Settlement", _esc(inputs["settlement"])),
        ("Yield", _pct(inputs["yield"])),
    ]

    # Clean / dirty / accrued.
    price_rows = [
        ("Dirty price", _money(price["dirty"])),
        ("Clean price", _money(price["clean"])),
        ("Accrued interest", _money(price["accrued"])),
        ("Accrued (rounded 0.01)", _esc(price["accrued_amount"])),
        ("Settlement amount", _esc(price["settlement_amount"])),
    ]

    # Risk metrics.
    risk_rows = [
        ("Macaulay duration (years)", _num(risk["macaulay"])),
        ("Modified duration", _num(risk["modified"])),
        ("Convexity", _num(risk["convexity"])),
        ("DV01", _num(risk["dv01"])),
        ("Effective duration", _num(risk["effective_duration"])),
        ("Elasticity", _num(risk["elasticity"])),
        ("dP/dy", _num(risk["dp_dy"])),
    ]

    # Cash-flow table — list order preserved (payment order), floats fixed.
    sched_rows: list[list[str]] = []
    for i, p in enumerate(schedule, 1):
        sched_rows.append([
            str(i),
            _esc(p["payment_date"]),
            _num(p["coupon"]),
            _num(p["principal"]),
            _num(p["total"]),
            _num(p["year_fraction"]),
            _num(p["remaining_notional"]),
        ])

    # Batch summary: count, failures, SHA-256 of the batch output.  No timing.
    batch_sha = _batch_output_sha256(batch["results"])
    batch_rows = [
        ("Bonds", str(batch["count"])),
        ("Failures", str(batch["failures"])),
        ("Batch output SHA-256", f'<code class="hash">{_esc(batch_sha)}</code>'),
    ]

    head = (
        "<!DOCTYPE html>"
        '<html lang="en">'
        "<head>"
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Bond Report</title>"
        f"<style>{_CSS}</style>"
        "</head>"
        "<body>"
        '<main class="wrap">'
    )

    sections: list[str] = []
    sections.append("<h1>Bond Report</h1>")
    sections.append(
        f'<p class="muted">Bond {bid_display} &middot; settled '
        f'{_esc(inputs["settlement"])} &middot; generated by yubi_bond</p>'
    )

    sections.append("<h2>Bond Inputs</h2>")
    sections.append(_kv_table(inputs_rows))

    sections.append("<h2>Cash-Flow Schedule</h2>")
    sections.append(_table(
        ["#", "Payment Date", "Coupon", "Principal", "Total",
         "Year Frac", "Notional"],
        sched_rows,
    ))

    sections.append("<h2>Price Summary</h2>")
    sections.append(_kv_table(price_rows))

    sections.append("<h2>Risk Metrics</h2>")
    sections.append(_kv_table(risk_rows))

    sections.append("<h2>Price-Yield Curve</h2>")
    sections.append(
        '<figure class="curve">'
        + _svg_curve(curve)
        + "<figcaption>Dirty price vs. annual yield.</figcaption>"
        + "</figure>"
    )

    sections.append("<h2>Batch Summary</h2>")
    sections.append(_kv_table(batch_rows))

    sections.append(
        "<footer>Deterministic output: no timestamps, no random values. "
        "Self-contained (inline CSS + inline SVG, no CDN, no JavaScript).</footer>"
    )
    sections.append("</main></body></html>")

    return head + "".join(sections)


# --------------------------------------------------------------------------- #
# Caller: assemble the data dict from the repo fixtures (file I/O lives here,
# NOT in build_report).  No clock is read — the report carries no timing.
# --------------------------------------------------------------------------- #
def _sample_data() -> dict:
    """Assemble the ``data`` dict from ``sample_bond.json`` + ``sample_batch.json``.

    Deterministic: reads the fixtures, prices them, and builds the data dict.
    No clock, no randomness.  Batch results carry no timing (the CLI batch JSON
    embeds ``total_time_s``; we deliberately do not reuse it for the hash).
    """
    from pathlib import Path

    from .model import Instrument
    from .pricing import price
    from .risk import risk
    from .schedule import build_schedule

    root = Path(__file__).resolve().parents[2]
    spec = json.loads((root / "sample_bond.json").read_text(encoding="utf-8"))
    batch = json.loads((root / "sample_batch.json").read_text(encoding="utf-8"))

    inst = Instrument(
        face=float(spec["face"]),
        coupon_rate=float(spec["coupon_rate"]),
        issue_date=date.fromisoformat(spec["issue_date"]),
        maturity_date=date.fromisoformat(spec["maturity_date"]),
        frequency=int(spec.get("frequency", 4)),
        stub_front=spec.get("stub_front", "short"),
        stub_back=spec.get("stub_back", "short"),
        eom=bool(spec.get("eom", False)),
        first_coupon_date=(
            date.fromisoformat(spec["first_coupon_date"])
            if spec.get("first_coupon_date") else None
        ),
        day_count=spec.get("day_count", "30/360"),
        calendar=spec.get("calendar", "weekends-only"),
        bd_convention=spec.get("bd_convention", "Following"),
    )
    settle = date.fromisoformat(spec["settlement_date"])
    y = float(spec["yield"])
    ex = int(spec.get("ex_coupon_days", 0))

    pr = price(inst, settle, y, ex)
    rr = risk(inst, settle, y, ex)
    schedule = build_schedule(inst)

    # Price-yield curve: sweep yield around the bond's own yield.
    curve: list[list[float]] = []
    for k in range(-10, 11):
        yy = y + k * 0.005
        if 1.0 + yy / inst.frequency <= 0.0:
            continue
        curve.append([yy, price(inst, settle, yy, ex).dirty])

    # Batch results — deterministic, no timing.
    results: list[dict] = []
    count = 0
    failures = 0
    for b in batch:
        count += 1
        bid = b.get("id")
        try:
            bi = Instrument(
                face=float(b["face"]),
                coupon_rate=float(b["coupon_rate"]),
                issue_date=date.fromisoformat(b["issue_date"]),
                maturity_date=date.fromisoformat(b["maturity_date"]),
                frequency=int(b.get("frequency", 4)),
                stub_front=b.get("stub_front", "short"),
                stub_back=b.get("stub_back", "short"),
                eom=bool(b.get("eom", False)),
                day_count=b.get("day_count", "30/360"),
                calendar=b.get("calendar", "weekends-only"),
                bd_convention=b.get("bd_convention", "Following"),
            )
            bs = date.fromisoformat(b.get("settlement_date", spec["settlement_date"]))
            by = float(b.get("yield", spec["yield"]))
            bpr = price(bi, bs, by, 0)
            results.append({
                "id": bid,
                "status": "priced",
                "clean": bpr.clean,
                "dirty": bpr.dirty,
                "accrued": bpr.accrued,
            })
        except Exception:
            failures += 1
            results.append({
                "id": bid,
                "status": "failed",
                "clean": None,
                "dirty": None,
                "accrued": None,
            })

    return {
        "bond_id": spec.get("id"),
        "inputs": {
            "face": float(spec["face"]),
            "coupon_rate": float(spec["coupon_rate"]),
            "issue_date": spec["issue_date"],
            "maturity_date": spec["maturity_date"],
            "frequency": int(spec.get("frequency", 4)),
            "day_count": spec.get("day_count", "30/360"),
            "calendar": spec.get("calendar", "weekends-only"),
            "bd_convention": spec.get("bd_convention", "Following"),
            "stub_front": spec.get("stub_front", "short"),
            "stub_back": spec.get("stub_back", "short"),
            "eom": bool(spec.get("eom", False)),
            "settlement": spec["settlement_date"],
            "yield": y,
        },
        "schedule": [
            {
                "payment_date": p.payment_date.isoformat(),
                "coupon": p.coupon_amount,
                "principal": p.principal,
                "total": p.coupon_amount + p.principal,
                "year_fraction": p.year_fraction,
                "remaining_notional": p.remaining_notional,
            }
            for p in schedule
        ],
        "price": {
            "clean": pr.clean,
            "dirty": pr.dirty,
            "accrued": pr.accrued,
            "accrued_amount": pr.accrued_amount,
            "settlement_amount": pr.settlement_amount,
        },
        "risk": {
            "macaulay": rr.macaulay,
            "modified": rr.modified,
            "convexity": rr.convexity,
            "dv01": rr.dv01,
            "effective_duration": rr.effective_duration,
            "elasticity": rr.elasticity,
            "dp_dy": rr.dp_dy,
        },
        "curve": curve,
        "batch": {"count": count, "failures": failures, "results": results},
    }


# --------------------------------------------------------------------------- #
# CLI wrapper: write out/report.html.  --timed adds elapsed (terminal + file),
# never in the HTML.
# --------------------------------------------------------------------------- #
def main(argv: Optional[list[str]] = None) -> int:
    """Write ``out/report.html`` (deterministic).  With ``--timed``, also print
    elapsed seconds to the terminal and write ``out/timing.json`` — neither is
    placed in the HTML, and neither is hashed or tested for equality."""
    import argparse
    import time
    from pathlib import Path

    parser = argparse.ArgumentParser(
        prog="yubi_bond.report",
        description="Generate the static HTML report (out/report.html).",
    )
    parser.add_argument(
        "--timed",
        action="store_true",
        help="print elapsed seconds and write out/timing.json (never in the HTML)",
    )
    args = parser.parse_args(argv)

    timed = args.timed
    t0 = time.perf_counter() if timed else 0.0
    data = _sample_data()
    html_text = build_report(data)

    root = Path(__file__).resolve().parents[2]
    out_dir = root / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "report.html"
    out_path.write_text(html_text, encoding="utf-8")
    print(f"wrote {out_path} ({len(html_text)} bytes)")

    if timed:
        elapsed = time.perf_counter() - t0
        print(f"elapsed: {elapsed:.3f}s")
        timing_path = out_dir / "timing.json"
        timing_path.write_text(
            json.dumps({"elapsed_s": elapsed}, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"wrote {timing_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())