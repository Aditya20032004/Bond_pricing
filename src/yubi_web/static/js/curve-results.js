/**
 * Result blocks for the Curves view (WEBAPP.md section 6.5): the single-bond
 * "Price on curve" and "Z-spread" outputs -- moved out of curves.js so the
 * view module stays within the ~300-line convention (CONVENTIONS rule 8).
 * Pure rendering: createElement/textContent via format.js only, no element
 * ids created, and every value displayed exactly as the API returned it
 * (fmt) -- no financial math here (section 0 rule 6); a bond id lands as
 * inert text through el()/textContent (section 5).  The blocks are byte-for
 * the same keys the F3 decisions call "the same result blocks as before":
 * schemas.curve_price_payload and schemas.z_spread_payload.
 */
import { buildTable, clearChildren, el, kvRows } from "./format.js";

/** POST /api/curve-price response: scalars + the cash-flow table. */
export function renderPrice(container, data) {
  clearChildren(container);
  container.appendChild(el("h3", {}, "Price on curve"));
  container.appendChild(kvRows([
    ["Bond id", data.bond_id], // text via format.el -> inert, section 5
    ["Settlement", data.settlement],
    ["Interpolation", data.interp],
    ["Spread", data.spread],
    ["Face", data.face],
    ["Coupon rate", data.coupon_rate],
    ["Frequency", data.frequency],
    ["Day count", data.day_count],
    ["Clean", data.clean],
    ["Dirty", data.dirty],
    ["Accrued", data.accrued],
    ["Accrued amount", data.accrued_amount],
    ["Settlement amount", data.settlement_amount],
    ["In ex-coupon period", data.in_ex_coupon],
  ]));
  container.appendChild(buildTable(
    "Cash flows",
    ["Date", "Amount", "Exponent"],
    data.flows.map((flow) => [flow.date, flow.amount, flow.exponent]),
    new Set([1, 2]),
  ));
}

/** POST /api/z-spread response: the solver's convergence report. */
export function renderZSpread(container, data) {
  clearChildren(container);
  container.appendChild(el("h3", {}, "Z-spread"));
  container.appendChild(kvRows([
    ["Bond id", data.bond_id],
    ["Settlement", data.settlement],
    ["Target dirty", data.target_dirty],
    ["Interpolation", data.interp],
    ["Spread", data.spread],
    ["Converged", data.converged],
    ["Method", data.method],
    ["Iterations", data.iterations],
    ["Residual", data.residual],
  ]));
}