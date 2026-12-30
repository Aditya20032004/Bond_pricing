/**
 * Bar charts (WEBAPP.md section 14): grouped bars (e.g. cash flow vs present
 * value per period) and a histogram, both with hover tooltips, category
 * labels, role=img + <title>/<desc>, and arrow-key navigation as the keyboard
 * alternative.  Pure maths lives in core.js (node-tested); DOM is built only
 * inside functions.  Colours come from CSS classes (chart-series-N sets
 * currentColor; .chart-bar/.chart-hist-bar fill with it) and theme variables
 * -- never inline style attributes (section 14).
 *
 * groupedBars spec = {title, desc, yLabel?, yFormat?: "percent"|"bps",
 *   groups: [{label, values: [{name, value}]}], height?}
 * histogramChart spec = {title, desc, xLabel?, yLabel?,
 *   edges: [n+1 numbers], counts: [n numbers], height?}  (server-provided
 *   bins); optional xFormat ("percent"|"bps") formats the axis labels and
 *   tooltip edges (§14), omitted keeps the exact decimal readout.
 */
import {
  niceTicks, linearScale, tickFormatter, layoutMargins, svgEl, svgRoot,
  showTooltip, hideTooltip, observeSize, tooltipValue, formatPercent, formatBps,
} from "./core.js";
import { el, clearChildren } from "../format.js";

const SERIES_CLASS = (index) => `chart-series-${(index % 8) + 1}`;
const DEFAULT_HEIGHT = 300;

export function chartFrame(container, title, desc) {
  const card = el("div", { class: "chart-card" });
  const heading = el("h3", { class: "chart-title" }, title);
  const descEl = el("p", { class: "chart-desc" }, desc);
  const plot = el("div", { class: "chart-plot", tabindex: "0" });
  card.appendChild(heading);
  card.appendChild(descEl);
  card.appendChild(plot);
  container.replaceChildren(card);
  return { card, heading, descEl, plot };
}

function valueFormatter(format, step) {
  if (format === "percent") return formatPercent;
  if (format === "bps") return formatBps;
  return tickFormatter(step);
}

/** Shared y-axis furniture: grid lines, tick labels, axis line, titles. */
export function drawYAxis(svg, yTicks, yFmt, scaleY, margins, width, height, yLabel) {
  const plotWidth = width - margins.left - margins.right;
  for (const tick of yTicks) {
    svg.appendChild(svgEl("line", {
      class: "chart-grid-line", x1: margins.left, x2: margins.left + plotWidth,
      y1: scaleY(tick), y2: scaleY(tick) }));
    const label = svgEl("text", {
      class: "chart-axis-tick", x: margins.left - 6, y: scaleY(tick) + 4,
      "text-anchor": "end" });
    label.textContent = yFmt(tick);
    svg.appendChild(label);
  }
  svg.appendChild(svgEl("line", {
    class: "chart-axis-line", x1: margins.left, x2: margins.left + plotWidth,
    y1: height - margins.bottom, y2: height - margins.bottom }));
  if (yLabel) {
    const title = svgEl("text", {
      class: "chart-axis-title",
      transform: `translate(12 ${(margins.top + height - margins.bottom) / 2}) rotate(-90)`,
      "text-anchor": "middle" });
    title.textContent = yLabel;
    svg.appendChild(title);
  }
}

/** Keyboard navigation over a flat list of rects (the keyboard alternative). */
export function enableBarKeyboard(plot, getRects, getText, onClear) {
  let active = -1;
  plot.addEventListener("keydown", (event) => {
    const rects = getRects();
    if (rects.length === 0) return;
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const dir = event.key === "ArrowRight" ? 1 : -1;
      active = active < 0
        ? (dir > 0 ? 0 : rects.length - 1)
        : Math.min(rects.length - 1, Math.max(0, active + dir));
      rects.forEach((rect, i) => rect.classList.toggle("chart-bar-active", i === active));
      const box = rects[active].getBoundingClientRect();
      showTooltip(getText(active), box.left + box.width / 2, box.top);
    } else if (event.key === "Escape") {
      active = -1;
      onClear();
      rects.forEach((rect) => rect.classList.remove("chart-bar-active"));
    }
  });
}

/** Grouped bar chart: one cluster per group label, one bar per series entry. */
export function groupedBars(container, spec) {
  let current = spec;
  let rects = [];
  const height = () => current.height ?? DEFAULT_HEIGHT;
  const frame = chartFrame(container, spec.title,
    `${spec.desc} Arrow keys move between bars, Escape clears.`);

  function flatten() {
    const bars = [];
    current.groups.forEach((group, g) => {
      group.values.forEach((entry, s) => {
        bars.push({ group: g, series: s, label: group.label, name: entry.name, value: Number(entry.value) });
      });
    });
    return bars;
  }

  function render() {
    const width = Math.max(frame.plot.clientWidth || 640, 320);
    const h = height();
    const bars = flatten();
    if (bars.length === 0) { frame.plot.replaceChildren(); return; }
    const values = bars.map((bar) => bar.value);
    const yTicks = niceTicks(Math.min(0, ...values), Math.max(...values), 5);
    const step = yTicks.length > 1 ? yTicks[1] - yTicks[0] : 1;
    const yFmt = valueFormatter(current.yFormat, step);
    const margins = layoutMargins(
      { x: current.groups.map((group) => String(group.label)), y: yTicks.map(yFmt) },
      { yTitle: current.yLabel, fontSize: 12 });
    const plotWidth = width - margins.left - margins.right;
    const scaleY = linearScale(yTicks[0], yTicks[yTicks.length - 1], h - margins.bottom, margins.top);
    const svg = svgRoot(current.title, frame.descEl.textContent, width, h);
    drawYAxis(svg, yTicks, yFmt, scaleY, margins, width, h, current.yLabel);

    const groupWidth = plotWidth / current.groups.length;
    const seriesCount = current.groups[0].values.length;
    const barWidth = Math.max((groupWidth * 0.72) / seriesCount - 2, 1);
    const zeroY = scaleY(0);
    rects = [];
    bars.forEach((bar) => {
      const valueY = scaleY(bar.value);
      const rect = svgEl("rect", {
        class: `chart-bar ${SERIES_CLASS(bar.series)}`,
        x: margins.left + bar.group * groupWidth + groupWidth * 0.14 + bar.series * (barWidth + 2),
        y: Math.min(valueY, zeroY),
        width: barWidth,
        height: Math.max(Math.abs(valueY - zeroY), 0) });
      rect.addEventListener("pointermove", (event) => {
        showTooltip(`${bar.label} · ${bar.name}: ${tooltipValue(bar.value, current.yFormat)}`,
          event.clientX, event.clientY);
      });
      rect.addEventListener("pointerleave", hideTooltip);
      svg.appendChild(rect);
      rects.push(rect);
    });
    current.groups.forEach((group, g) => {
      const label = svgEl("text", {
        class: "chart-axis-tick", x: margins.left + (g + 0.5) * groupWidth,
        y: h - margins.bottom + 16, "text-anchor": "middle" });
      label.textContent = String(group.label);
      svg.appendChild(label);
    });
    if (current.xLabel) {
      const title = svgEl("text", {
        class: "chart-axis-title", x: margins.left + plotWidth / 2, y: h - 4,
        "text-anchor": "middle" });
      title.textContent = current.xLabel;
      svg.appendChild(title);
    }
    if (seriesCount > 1) {
      const legend = el("div", { class: "chart-legend" });
      current.groups[0].values.forEach((entry, s) => {
        const item = el("span", { class: "chart-legend-item" });
        item.appendChild(el("span", { class: `chart-legend-swatch ${SERIES_CLASS(s)}` }));
        item.appendChild(el("span", {}, entry.name));
        legend.appendChild(item);
      });
      frame.plot.replaceChildren(svg, legend);
    } else {
      frame.plot.replaceChildren(svg);
    }
  }

  enableBarKeyboard(frame.plot, () => rects,
    (i) => {
      const bars = flatten();
      return `${bars[i].label} · ${bars[i].name}: ${tooltipValue(bars[i].value, current.yFormat)}`;
    },
    hideTooltip);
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

/** Histogram of server-provided bins: edges (n+1) and equal-width counts (n). */
export function histogramChart(container, spec) {
  let current = spec;
  let rects = [];
  const frame = chartFrame(container, spec.title,
    `${spec.desc} Arrow keys move between bins, Escape clears.`);

  function render() {
    const width = Math.max(frame.plot.clientWidth || 640, 320);
    const h = current.height ?? DEFAULT_HEIGHT;
    const edges = current.edges;
    const counts = current.counts;
    const bins = counts.length;
    if (bins === 0) { frame.plot.replaceChildren(); return; }
    const yTicks = niceTicks(0, Math.max(...counts), 5);
    const step = yTicks.length > 1 ? yTicks[1] - yTicks[0] : 1;
    const yFmt = tickFormatter(step);
    const edgeStep = bins > 1 ? (edges[bins] - edges[0]) / bins : 1;
    const xFmt = valueFormatter(current.xFormat, Math.abs(edgeStep));
    const margins = layoutMargins(
      { x: [xFmt(edges[0]), xFmt(edges[bins])], y: yTicks.map(yFmt) },
      { xTitle: current.xLabel, yTitle: current.yLabel, fontSize: 12 });
    const plotWidth = width - margins.left - margins.right;
    const scaleX = linearScale(edges[0], edges[bins], margins.left, margins.left + plotWidth);
    const scaleY = linearScale(yTicks[0], yTicks[yTicks.length - 1], h - margins.bottom, margins.top);
    const svg = svgRoot(current.title, frame.descEl.textContent, width, h);
    drawYAxis(svg, yTicks, yFmt, scaleY, margins, width, h, current.yLabel);

    const barWidth = Math.max(plotWidth / bins - 2, 1);
    const zeroY = scaleY(0);
    rects = [];
    counts.forEach((count, i) => {
      const valueY = scaleY(count);
      const rect = svgEl("rect", {
        class: "chart-hist-bar", x: scaleX(edges[i]) + 1, y: Math.min(valueY, zeroY),
        width: barWidth, height: Math.max(Math.abs(valueY - zeroY), 0) });
      rect.addEventListener("pointermove", (event) => {
        showTooltip(`[${tooltipValue(edges[i], current.xFormat)}, ${tooltipValue(edges[i + 1], current.xFormat)}): ${count}`, event.clientX, event.clientY);
      });
      rect.addEventListener("pointerleave", hideTooltip);
      svg.appendChild(rect);
      rects.push(rect);
    });
    // Category labels: bin edges, thinned so they never collide.
    const stride = Math.max(1, Math.ceil((bins + 1) / 10));
    edges.forEach((edge, i) => {
      if (i % stride !== 0 && i !== bins) return;
      const anchor = i === 0 ? "start" : i === bins ? "end" : "middle";
      const label = svgEl("text", {
        class: "chart-axis-tick", x: scaleX(edge), y: h - margins.bottom + 16,
        "text-anchor": anchor });
      label.textContent = xFmt(edge);
      svg.appendChild(label);
    });
    if (current.xLabel) {
      const title = svgEl("text", {
        class: "chart-axis-title", x: margins.left + plotWidth / 2, y: h - 4,
        "text-anchor": "middle" });
      title.textContent = current.xLabel;
      svg.appendChild(title);
    }
    frame.plot.replaceChildren(svg);
  }

  enableBarKeyboard(frame.plot, () => rects,
    (i) => `[${current.edges[i]}, ${current.edges[i + 1]}): ${current.counts[i]}`,
    hideTooltip);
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