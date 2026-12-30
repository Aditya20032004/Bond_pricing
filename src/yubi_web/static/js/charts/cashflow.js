/**
 * Cash-flow stacked bars (WEBAPP.md sections 6.1 + 15, H5a): one bar per
 * payment date, series "Coupon" (bottom) stacked under "Principal" (top).
 * The legend toggles each series; the "Hide principal" button hides the top
 * series so the coupon bars stay readable (toggle state lives in a WeakMap
 * keyed by the container, so it survives re-renders -- no DOM-held state).
 * Category labels are locale-free "YYYY-MM" (formatYearMonth), thinned with
 * core.thinTicks; when thinning would hide more than half of them the labels
 * rotate -45deg via a CSS class (§14: rotation is styling, never geometry).
 * The tooltip shows the full ISO date, the amount and the exponent -- exact
 * API values (§6).  Colours come from CSS classes only (§5); DOM only inside
 * functions (§14); shared frame/axis/keyboard helpers come from bars.js.
 *
 * spec = {title, desc, yLabel?, height?, flows: [{date, amount, coupon,
 *   principal, exponent}]}  -- H5a §15 split; coupon + principal == amount.
 */
import {
  niceTicks, linearScale, tickFormatter, layoutMargins, thinTicks,
  estimateTextWidth, svgEl, svgRoot, showTooltip, hideTooltip, observeSize,
  tooltipValue,
} from "./core.js";
import { chartFrame, drawYAxis, enableBarKeyboard } from "./bars.js";
import { el, formatYearMonth } from "../format.js";

const SERIES = [
  { key: "coupon", label: "Coupon" },
  { key: "principal", label: "Principal" },
];
const SERIES_CLASS = (index) => `chart-series-${(index % 8) + 1}`;
const DEFAULT_HEIGHT = 320;
const FONT_SIZE = 12;
const LABEL_GAP = 8; // px minimum free gap between two drawn category labels

/** Hidden-series sets per container (WeakMap: no DOM state, §14). */
const hiddenByContainer = new WeakMap();

function hiddenSeries(container) {
  if (!hiddenByContainer.has(container)) hiddenByContainer.set(container, new Set());
  return hiddenByContainer.get(container);
}

export function renderCashFlows(container, spec) {
  let current = spec;
  const hidden = hiddenSeries(container);
  let rects = []; // one rect per date (bottom-most visible segment), for keys
  const frame = chartFrame(container, spec.title,
    `${spec.desc} Arrow keys move between dates, Escape clears.`);

  function tooltipText(flow) {
    return `${flow.date} · amount ${tooltipValue(flow.amount)} · exponent ${flow.exponent}`;
  }

  function toggle(key) {
    if (hidden.has(key)) hidden.delete(key);
    else hidden.add(key);
    render();
  }

  function buildLegend() {
    const legend = el("div", { class: "chart-legend" });
    SERIES.forEach((s, si) => {
      const button = el("button", { class: "chart-legend-toggle", type: "button" });
      button.setAttribute("aria-pressed", String(!hidden.has(s.key)));
      button.appendChild(el("span", { class: `chart-legend-swatch ${SERIES_CLASS(si)}` }));
      button.appendChild(el("span", {}, s.label));
      button.addEventListener("click", () => toggle(s.key));
      legend.appendChild(button);
    });
    const hideButton = el("button", {
      class: "chart-legend-toggle chart-hide-principal", type: "button" });
    hideButton.textContent = hidden.has("principal") ? "Show principal" : "Hide principal";
    hideButton.addEventListener("click", () => toggle("principal"));
    legend.appendChild(hideButton);
    return legend;
  }

  function render() {
    const width = Math.max(frame.plot.clientWidth || 640, 320);
    const h = current.height ?? DEFAULT_HEIGHT;
    const flows = current.flows;
    if (flows.length === 0) { frame.plot.replaceChildren(); return; }
    // stack totals over the visible series (== amount when nothing hidden)
    const totals = flows.map((flow) => SERIES.reduce(
      (sum, s) => sum + (hidden.has(s.key) ? 0 : Number(flow[s.key])), 0));
    const yTicks = niceTicks(Math.min(0, ...totals), Math.max(...totals), 5);
    const step = yTicks.length > 1 ? yTicks[1] - yTicks[0] : 1;
    const yFmt = tickFormatter(step);
    const labels = flows.map((flow) => formatYearMonth(flow.date));
    // Fit check first: positions only need margins.left, which rotation does
    // not change.  If thinning would hide more than half the labels, rotate
    // -45deg (CSS class) and re-thin with the rotated footprint instead.
    const plain = layoutMargins({ x: labels, y: yTicks.map(yFmt) },
      { yTitle: current.yLabel, fontSize: FONT_SIZE });
    const groupWidth0 = (width - plain.left - plain.right) / flows.length;
    const positions = flows.map((_, i) => plain.left + (i + 0.5) * groupWidth0);
    const widths = labels.map((label) => estimateTextWidth(label, FONT_SIZE));
    const shownPlain = thinTicks(positions, widths, LABEL_GAP);
    const rotated = shownPlain.length * 2 < labels.length;
    const shown = rotated
      ? thinTicks(positions,
          widths.map((w) => (w + FONT_SIZE) * Math.SQRT1_2), LABEL_GAP)
      : shownPlain;
    const margins = layoutMargins({ x: labels, y: yTicks.map(yFmt) },
      { yTitle: current.yLabel, fontSize: FONT_SIZE, xRotated: rotated });
    const plotWidth = width - margins.left - margins.right;
    const groupWidth = plotWidth / flows.length;
    const barWidth = Math.max(groupWidth * 0.72 - 2, 1);
    const scaleY = linearScale(yTicks[0], yTicks[yTicks.length - 1],
      h - margins.bottom, margins.top);
    const svg = svgRoot(current.title, frame.descEl.textContent, width, h);
    drawYAxis(svg, yTicks, yFmt, scaleY, margins, width, h, current.yLabel);

    const visible = SERIES.filter((s) => !hidden.has(s.key));
    rects = [];
    flows.forEach((flow, i) => {
      const x = margins.left + i * groupWidth + (groupWidth - barWidth) / 2;
      let cum = 0;
      let bottomRect = null;
      visible.forEach((s) => {
        const si = SERIES.indexOf(s);
        const value = Number(flow[s.key]);
        const y0 = scaleY(cum);
        const y1 = scaleY(cum + value);
        const rect = svgEl("rect", {
          class: `chart-bar ${SERIES_CLASS(si)}`,
          x, y: Math.min(y0, y1), width: barWidth,
          height: Math.max(Math.abs(y0 - y1), 0) });
        rect.addEventListener("pointermove", (event) =>
          showTooltip(tooltipText(flow), event.clientX, event.clientY));
        rect.addEventListener("pointerleave", hideTooltip);
        svg.appendChild(rect);
        if (bottomRect === null) bottomRect = rect;
        cum += value;
      });
      if (bottomRect !== null) rects.push(bottomRect);
    });

    // category labels: "YYYY-MM", thinned, optionally rotated -45deg (§14)
    shown.forEach((i) => {
      const label = svgEl("text", {
        class: rotated ? "chart-axis-tick chart-axis-tick-rotated" : "chart-axis-tick",
        x: positions[i], y: h - margins.bottom + 16, "text-anchor": "middle" });
      label.textContent = labels[i];
      svg.appendChild(label);
    });

    frame.plot.replaceChildren(svg, buildLegend());
  }

  enableBarKeyboard(frame.plot, () => rects,
    (i) => tooltipText(current.flows[i]), hideTooltip);
  render();
  const unobserve = observeSize(frame.plot, () => render());
  return {
    update(next) {
      current = next;
      frame.heading.textContent = next.title;
      rects = [];
      render();
    },
    destroy() { unobserve(); hideTooltip(); frame.card.remove(); },
  };
}