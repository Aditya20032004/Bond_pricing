/**
 * About view (WEBAPP.md section 6.8): the day-count conventions and working
 * rules from docs/CONVENTIONS.md in short form, plus the documented request
 * limits -- the limit values come from /api/meta's limits block exactly as
 * the server reports them (no hand-typed numbers that could drift).
 *
 * Static text only: nothing is computed here and no external reference of
 * any kind is embedded (sections 1 and 5).
 */
import { clearChildren, el, fmt, kvRows } from "./format.js";

const DAY_COUNTS = [
  ["ACT/360", "days / 360, days = actual calendar days between the dates."],
  ["ACT/365F", "days / 365."],
  ["30/360 Bond Basis (US)", "30/360 formula after: D1 = 31 -> 30; if D2 = 31 and adjusted D1 >= 30 then D2 = 30."],
  ["30E/360 (Eurobond)", "30/360 formula after: D1 = 31 -> 30; if D2 = 31 then D2 = 30 (unconditional)."],
  ["30E/360 ISDA", "30/360 formula with the February adjustments; requires the termination date as input."],
  ["ACT/ACT ISDA", "same year: days / D(Y); across years: whole years plus the Jan-1 chunk split, boundary day in the earlier year."],
  ["ACT/ACT ICMA", "days / (f * R), R = actual days in the reference coupon period; a full period gives 1/f."],
];

const RULES = [
  "30/360 formula: (360*(Y2-Y1) + 30*(M2-M1) + (D2-D1)) / 360, after the variant's adjustments.",
  "Street-convention pricing: b = 1 + y/f, n_i = w + i - 1, PV_i = CF_i / b^n_i; dirty = sum of PVs, clean = dirty - accrued.",
  "Risk: Macaulay = sum(n_i * PV_i) / (f * P); modified = Macaulay / b; dP/dy = -modified * P; DV01 = modified * P * 0.0001.",
  "Yield solving: Newton with a bracketed Brent fallback, tolerance 1e-12; a failed solve is an explicit result, never a silent wrong value.",
  "Precision boundary: accrued and settlement amounts use Decimal ROUND_HALF_EVEN quantised to 0.01; the throughput path is float64 vectorised.",
  "Tolerances: fast path vs scalar reference bit-identical; QuantLib parity within 1e-12 absolute error.",
  "QuantLib is a test-only oracle and is never imported by the engine package.",
];

export function init(meta) {
  const out = document.getElementById("ab-out");
  clearChildren(out);
  out.appendChild(el("h3", {}, "Day counts (CONVENTIONS.md, short form)"));
  for (const [name, definition] of DAY_COUNTS) {
    const row = el("p", { class: "about-row" });
    row.appendChild(el("strong", {}, name));
    row.appendChild(el("span", {}, ` — ${definition}`));
    out.appendChild(row);
  }
  out.appendChild(el("h3", {}, "Rules"));
  const list = el("ul", { class: "about-list" });
  for (const rule of RULES) list.appendChild(el("li", {}, rule));
  out.appendChild(list);
  out.appendChild(el("h3", {}, "Documented limits"));
  const limits = meta.limits ?? {};
  out.appendChild(kvRows([
    ["Max request body (bytes)", limits.max_body_bytes],
    ["Max bonds per batch", limits.max_batch_bonds],
    ["Max corpus n", limits.max_corpus_n],
    ["Price-yield-curve points", "at most 200 (WEBAPP.md section 3)"],
  ]));
  out.appendChild(el("p", { class: "notice" },
    "Local tool: bound to 127.0.0.1, no authentication, no endpoint writes files or accepts paths."));
}