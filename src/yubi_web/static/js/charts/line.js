/**
 * Interactive SVG line/area chart (WEBAPP.md section 14).
 *
 * Real margins (core.layoutMargins) so the longest label never clips, nice
 * ticks with a faint grid, axis titles, gradient areas (linearGradient in
 * defs, stop colours from CSS classes via currentColor), halo markers at the
 * supplied nodes, crosshair + tooltip (nearest x via bisect), drag-zoom with
 * a Reset zoom button, arrow-key crosshair, draw-in via CSS class (skipped
 * for reduced motion), legend when more than one series.  DOM only inside
 * functions; colours from classes/variables -- never inline style attrs.
 * spec = {title, desc, xLabel?, yLabel?, yFormat?, series: [{name, points}],
 *         nodes?, area?, xDomain?, xTickFormat?, marker?} -- H5a: area false
 * drops the fill; "data" domain spans exactly the data range; series share x.
 */
import {
  nearestIndex, niceTicks, linearScale, tickFormatter, layoutMargins,
  svgEl, svgRoot, showTooltip, hideTooltip, observeSize, prefersReducedMotion,
  tooltipValue, formatPercent, formatBps,
} from "./core.js";
import { el, clearChildren } from "../format.js";
import { drawCurrentMarker } from "./marker.js";

const SERIES_CLASS = (index) => `chart-series-${(index % 8) + 1}`;
const HEIGHT = 320;
let gradientSeq = 0; // unique gradient ids across chart instances

export function lineChart(container, spec) {
  let current = spec;
  let domainX = null;    // [x0, x1] after drag-zoom; null = full range
  let activeIndex = -1;  // keyboard crosshair position (index into series[0])
  let firstRender = true;
  let lastWidth = -1;

  const card = el("div", { class: "chart-card" });
  const heading = el("h3", { class: "chart-title" }, spec.title);
  const controls = el("div", { class: "chart-controls" });
  const resetButton = el("button", { class: "chart-reset", type: "button" }, "Reset zoom");
  resetButton.hidden = true;
  controls.appendChild(resetButton);
  const plot = el("div", { class: "chart-plot", tabindex: "0" });
  const legend = el("div", { class: "chart-legend" });
  card.appendChild(heading);
  card.appendChild(controls);
  card.appendChild(plot);
  if (spec.series.length > 1) card.appendChild(legend);
  container.replaceChildren(card);

  let svgRef = null;
  let crosshairEl = null;
  let scaleX = null;
  let scaleY = null;
  let xFmt = (value) => String(value);
  let primaryXs = [];

  function tooltipLinesFor(index) {
    const point = current.series[0].points[index];
    const lines = [`${current.xLabel || "x"}: ${xFmt(point.x)}`];
    for (const series of current.series) {
      lines.push(`${series.name}: ${tooltipValue(series.points[index].y, current.yFormat)}`);
    }
    return lines.join(" · ");
  }

  function showCrosshairAtIndex() {
    const point = current.series[0].points[activeIndex];
    if (!point || !svgRef || !crosshairEl) return;
    const px = scaleX(point.x);
    crosshairEl.setAttribute("x1", String(px));
    crosshairEl.setAttribute("x2", String(px));
    crosshairEl.classList.add("is-active");
    const rect = svgRef.getBoundingClientRect();
    showTooltip(tooltipLinesFor(activeIndex), rect.left + px, rect.top + scaleY(point.y));
  }

  function tickLabel(text, attributes) {
    const node = svgEl("text", { class: "chart-axis-tick", ...attributes });
    node.textContent = text;
    return node;
  }

  function render() {
    const width = Math.max(plot.clientWidth || 640, 320);
    lastWidth = width;
    const allPoints = current.series.flatMap((series) => series.points);
    const xs = allPoints.map((point) => point.x);
    const ys = allPoints.map((point) => point.y);
    const xLo = domainX ? domainX[0] : Math.min(...xs);
    const xHi = domainX ? domainX[1] : Math.max(...xs);
    const xTicks = niceTicks(xLo, xHi, 5).filter((t) =>
      current.xDomain !== "data" || (t >= xLo - 1e-12 && t <= xHi + 1e-12));
    const yTicks = niceTicks(Math.min(...ys), Math.max(...ys), 5);
    const xStep = xTicks.length > 1 ? xTicks[1] - xTicks[0] : 1;
    const yStep = yTicks.length > 1 ? yTicks[1] - yTicks[0] : 1;
    xFmt = tickFormatter(xStep);
    // H5a: axis ticks can read as percent; tooltip keeps the exact xFmt.
    const xTickFmt = current.xTickFormat === "percent" ? (value) => `${formatPercent(value, 2)}%` : xFmt;
    const yFmt = current.yFormat === "percent" ? formatPercent
      : current.yFormat === "bps" ? formatBps : tickFormatter(yStep);
    const margins = layoutMargins({ x: xTicks.map(xTickFmt), y: yTicks.map(yFmt) },
      { xTitle: current.xLabel, yTitle: current.yLabel });
    const plotWidth = width - margins.left - margins.right;
    const plotHeight = HEIGHT - margins.top - margins.bottom;
    // Tick-end domains meet the plot corners; H5a's "data" spans [xLo, xHi].
    const xDomain = current.xDomain === "data" ? [xLo, xHi] : [xTicks[0], xTicks[xTicks.length - 1]];
    scaleX = linearScale(xDomain[0], xDomain[1], margins.left, margins.left + plotWidth);
    scaleY = linearScale(yTicks[0], yTicks[yTicks.length - 1], HEIGHT - margins.bottom, margins.top);
    primaryXs = current.series[0].points.map((point) => point.x);

    const svg = svgRoot(current.title,
      `${current.desc} Arrow keys move the crosshair, Escape clears it.`
      + (domainX ? " The x axis is zoomed; Reset zoom restores it." : ""),
      width, HEIGHT);
    svgRef = svg;
    const gridG = svgEl("g");
    const areaG = svgEl("g");
    const lineG = svgEl("g");
    const markerG = svgEl("g");
    const axisG = svgEl("g");
    for (const group of [gridG, areaG, lineG, markerG, axisG]) svg.appendChild(group);

    for (const tick of yTicks) {
      gridG.appendChild(svgEl("line", { class: "chart-grid-line", x1: margins.left,
        x2: margins.left + plotWidth, y1: scaleY(tick), y2: scaleY(tick) }));
      axisG.appendChild(tickLabel(yFmt(tick),
        { x: margins.left - 6, y: scaleY(tick) + 4, "text-anchor": "end" }));
    }
    xTicks.forEach((tick, i) => {
      gridG.appendChild(svgEl("line", { class: "chart-grid-line", x1: scaleX(tick),
        x2: scaleX(tick), y1: margins.top, y2: HEIGHT - margins.bottom }));
      const anchor = i === 0 ? "start" : i === xTicks.length - 1 ? "end" : "middle";
      axisG.appendChild(tickLabel(xTickFmt(tick),
        { x: scaleX(tick), y: HEIGHT - margins.bottom + 16, "text-anchor": anchor }));
    });
    axisG.appendChild(svgEl("line", { class: "chart-axis-line", x1: margins.left,
      x2: margins.left + plotWidth, y1: HEIGHT - margins.bottom, y2: HEIGHT - margins.bottom }));
    if (current.xLabel) {
      const title = svgEl("text", { class: "chart-axis-title", "text-anchor": "middle",
        x: margins.left + plotWidth / 2, y: HEIGHT - 4 });
      title.textContent = current.xLabel;
      axisG.appendChild(title);
    }
    if (current.yLabel) {
      const title = svgEl("text", { class: "chart-axis-title", "text-anchor": "middle",
        transform: `translate(12 ${margins.top + plotHeight / 2}) rotate(-90)` });
      title.textContent = current.yLabel;
      axisG.appendChild(title);
    }

    // Gradient area (stops coloured from CSS classes) + line per series.
    const baseline = scaleY(yTicks[0]);
    current.series.forEach((series, seriesIndex) => {
      const points = series.points;
      if (points.length === 0) return;
      const lineD = points.map((point, i) =>
        `${i === 0 ? "M" : "L"}${scaleX(point.x).toFixed(2)},${scaleY(point.y).toFixed(2)}`).join(" ");
      if (current.area !== false && points.length > 1) {
        const gradientId = `chart-area-gradient-${(gradientSeq += 1)}`;
        const defs = svgEl("defs");
        const gradient = svgEl("linearGradient", { id: gradientId, x1: "0", y1: "0",
          x2: "0", y2: "1", class: SERIES_CLASS(seriesIndex) });
        gradient.appendChild(svgEl("stop", { offset: "0%", class: "chart-area-stop-a" }));
        gradient.appendChild(svgEl("stop", { offset: "100%", class: "chart-area-stop-b" }));
        defs.appendChild(gradient);
        svg.appendChild(defs);
        const areaD = `${lineD} L${scaleX(points[points.length - 1].x).toFixed(2)},${baseline.toFixed(2)}`
          + ` L${scaleX(points[0].x).toFixed(2)},${baseline.toFixed(2)} Z`;
        areaG.appendChild(svgEl("path", { class: "chart-area", d: areaD, fill: `url(#${gradientId})` }));
      }
      const path = svgEl("path", { class: `chart-line-path ${SERIES_CLASS(seriesIndex)}`,
        d: lineD, pathLength: "1" });
      if (firstRender && !prefersReducedMotion()) path.classList.add("chart-draw");
      lineG.appendChild(path);
    });

    // Circle markers with a halo at the supplied nodes (first series).
    if (Array.isArray(current.nodes)) {
      for (const nodeX of current.nodes) {
        const index = nearestIndex(primaryXs, nodeX);
        if (index < 0) continue;
        const point = current.series[0].points[index];
        const cx = scaleX(point.x);
        const cy = scaleY(point.y);
        markerG.appendChild(svgEl("circle", { class: `chart-halo ${SERIES_CLASS(0)}`, cx, cy, r: 7 }));
        markerG.appendChild(svgEl("circle", { class: `chart-marker ${SERIES_CLASS(0)}`, cx, cy, r: 3.5 }));
      }
    }

    if (current.marker && current.marker.x >= xLo && current.marker.x <= xHi) {
      drawCurrentMarker(svg, current.marker, scaleX, scaleY, margins, plotWidth, HEIGHT);
    }

    // Crosshair (hidden until active), drag-select rect, pointer overlay.
    crosshairEl = svgEl("line", { class: "chart-crosshair", x1: 0, x2: 0,
      y1: margins.top, y2: HEIGHT - margins.bottom });
    const selectEl = svgEl("rect", { class: "chart-select", x: 0, y: margins.top,
      width: 0, height: plotHeight });
    const overlay = svgEl("rect", { class: "chart-overlay", x: margins.left,
      y: margins.top, width: plotWidth, height: plotHeight });
    svg.appendChild(crosshairEl);
    svg.appendChild(selectEl);
    svg.appendChild(overlay);
    plot.replaceChildren(svg);

    let dragStartPx = null;
    const clampPx = (event) => {
      const rect = svg.getBoundingClientRect();
      return Math.min(Math.max(event.clientX - rect.left, margins.left), margins.left + plotWidth);
    };
    overlay.addEventListener("pointermove", (event) => {
      if (dragStartPx !== null) {
        const nowPx = clampPx(event);
        selectEl.setAttribute("x", String(Math.min(dragStartPx, nowPx)));
        selectEl.setAttribute("width", String(Math.abs(nowPx - dragStartPx)));
        return;
      }
      const rect = svg.getBoundingClientRect();
      const index = nearestIndex(primaryXs, scaleX.invert(event.clientX - rect.left));
      if (index < 0) return;
      activeIndex = index;
      showCrosshairAtIndex();
    });
    overlay.addEventListener("pointerdown", (event) => {
      dragStartPx = clampPx(event);
      overlay.setPointerCapture(event.pointerId);
    });
    overlay.addEventListener("pointerup", (event) => {
      if (dragStartPx === null) return;
      const startPx = dragStartPx;
      const endPx = clampPx(event);
      dragStartPx = null;
      if (Math.abs(endPx - startPx) < 6) return; // a click, not a selection
      domainX = [scaleX.invert(Math.min(startPx, endPx)), scaleX.invert(Math.max(startPx, endPx))];
      activeIndex = -1;
      hideTooltip();
      render();
      resetButton.hidden = false;
    });
    overlay.addEventListener("pointerleave", () => {
      if (dragStartPx !== null) return;
      activeIndex = -1;
      crosshairEl.classList.remove("is-active");
      hideTooltip();
    });
    firstRender = false;
  }

  function renderLegend() {
    if (current.series.length <= 1) return;
    clearChildren(legend);
    current.series.forEach((series, index) => {
      const item = el("span", { class: "chart-legend-item" });
      item.appendChild(el("span", { class: `chart-legend-swatch ${SERIES_CLASS(index)}` }));
      item.appendChild(el("span", {}, series.name));
      legend.appendChild(item);
    });
  }

  resetButton.addEventListener("click", () => {
    domainX = null;
    resetButton.hidden = true;
    render();
  });
  plot.addEventListener("keydown", (event) => {
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      if (primaryXs.length === 0) return;
      const dir = event.key === "ArrowRight" ? 1 : -1;
      activeIndex = activeIndex < 0 ? (dir > 0 ? 0 : primaryXs.length - 1)
        : Math.min(primaryXs.length - 1, Math.max(0, activeIndex + dir));
      showCrosshairAtIndex();
    } else if (event.key === "Escape") {
      activeIndex = -1;
      hideTooltip();
      if (crosshairEl) crosshairEl.classList.remove("is-active");
    }
  });

  render();
  renderLegend();
  const unobserve = observeSize(plot, () => {
    if (plot.clientWidth !== lastWidth) render();
  });
  return {
    update(next) {
      current = next;
      domainX = null;
      activeIndex = -1;
      firstRender = true;
      resetButton.hidden = true;
      heading.textContent = next.title;
      render();
      renderLegend();
    },
    destroy() {
      unobserve();
      hideTooltip();
      card.remove();
    },
  };
}