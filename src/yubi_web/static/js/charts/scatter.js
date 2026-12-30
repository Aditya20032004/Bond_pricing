/**
 * Canvas 2D scatter (WEBAPP.md section 14), up to 5,000 points:
 * devicePixelRatio scaling, hover nearest-point via the core.js grid index
 * (pure maths, node-tested vs a brute-force scan), click callback, colour by
 * category from the Okabe-Ito palette variables with legend toggles, and an
 * optional overlay line drawn BEHIND the points.  Colours are resolved from
 * CSS variables via readThemeColors() and re-read on theme change.  Keyboard:
 * role=img + hidden desc + arrow keys walk points, Enter activates one.
 * spec = {title, desc, points: [{x, y, category}], xLabel?, yLabel?,
 *         yFormat?, line?: [{x, y}], onPointClick?}
 */
import {
  buildGridIndex, nearestInGrid, niceTicks, linearScale, tickFormatter,
  layoutMargins, readThemeColors, onThemeChange, showTooltip, hideTooltip,
  observeSize, tooltipValue, formatPercent, formatBps,
} from "./core.js";
import { el, clearChildren } from "../format.js";

function valueFormatter(format, step) {
  if (format === "percent") return formatPercent;
  if (format === "bps") return formatBps;
  return tickFormatter(step);
}

export function scatterChart(container, spec) {
  let current = spec;
  let hiddenCategories = new Set();
  let hoverIndex = -1;
  let activeIndex = -1;
  let layout = null;
  let gridIndex = buildGridIndex([], 24);

  const card = el("div", { class: "chart-card" });
  const heading = el("h3", { class: "chart-title" }, spec.title);
  const descEl = el("p", { class: "chart-desc" }, "");
  const plot = el("div", { class: "chart-plot" });
  const canvas = el("canvas", { class: "chart-canvas", tabindex: "0", role: "img" });
  const legend = el("div", { class: "chart-legend" });
  plot.appendChild(canvas);
  card.appendChild(heading);
  card.appendChild(descEl);
  card.appendChild(plot);
  card.appendChild(legend);
  container.replaceChildren(card);
  const ctx = canvas.getContext("2d");

  const categoryNames = () =>
    [...new Set(current.points.map((point) => point.category))].sort();

  function categorySlots() {
    const slots = new Map();
    categoryNames().forEach((name, i) => slots.set(name, i % 8));
    return slots;
  }

  function visibleEntries() {
    return current.points
      .map((point, index) => ({ x: point.x, y: point.y, index }))
      .filter((entry) => !hiddenCategories.has(current.points[entry.index].category));
  }

  function rebuildIndex() {
    const xs = current.points.map((point) => point.x);
    const ys = current.points.map((point) => point.y);
    const spanX = (Math.max(...xs) - Math.min(...xs)) || 1;
    const spanY = (Math.max(...ys) - Math.min(...ys)) || 1;
    const cellSize = Math.max(spanX, spanY) / 25 || 1;
    gridIndex = buildGridIndex(visibleEntries(), cellSize);
  }

  function tooltipText(point) {
    return `${current.xLabel || "x"}: ${String(point.x)} · `
      + `${current.yLabel || "y"}: ${tooltipValue(point.y, current.yFormat)}`;
  }

  function draw() {
    const colors = readThemeColors();
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(Math.round(rect.width), 320);
    const height = Math.max(Math.round(rect.height), 200);
    canvas.width = Math.round(width * dpr);   // bitmap in device pixels
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);   // draw in CSS pixels
    const xs = current.points.map((point) => point.x);
    const ys = current.points.map((point) => point.y);
    const xTicks = niceTicks(Math.min(...xs), Math.max(...xs), 5);
    const yTicks = niceTicks(Math.min(...ys), Math.max(...ys), 5);
    const yStep = yTicks.length > 1 ? yTicks[1] - yTicks[0] : 1;
    const xFmt = tickFormatter(xTicks.length > 1 ? xTicks[1] - xTicks[0] : 1);
    const yFmt = valueFormatter(current.yFormat, yStep);
    const margins = layoutMargins({ x: xTicks.map(xFmt), y: yTicks.map(yFmt) },
      { xTitle: current.xLabel, yTitle: current.yLabel });
    const scaleX = linearScale(xTicks[0], xTicks[xTicks.length - 1], margins.left, width - margins.right);
    const scaleY = linearScale(yTicks[0], yTicks[yTicks.length - 1], height - margins.bottom, margins.top);
    layout = { scaleX, scaleY, margins, width, height };
    ctx.clearRect(0, 0, width, height);
    ctx.lineWidth = 1;
    ctx.strokeStyle = colors["--chart-grid"];
    for (const tick of yTicks) {
      ctx.beginPath();
      ctx.moveTo(margins.left, scaleY(tick));
      ctx.lineTo(width - margins.right, scaleY(tick));
      ctx.stroke();
    }
    for (const tick of xTicks) {
      ctx.beginPath();
      ctx.moveTo(scaleX(tick), margins.top);
      ctx.lineTo(scaleX(tick), height - margins.bottom);
      ctx.stroke();
    }
    ctx.fillStyle = colors["--chart-axis"];
    ctx.font = "12px system-ui, sans-serif";
    ctx.textBaseline = "top";
    xTicks.forEach((tick, i) => {
      const anchor = i === 0 ? "left" : i === xTicks.length - 1 ? "right" : "center";
      ctx.textAlign = anchor;
      ctx.fillText(xFmt(tick), scaleX(tick), height - margins.bottom + 6);
    });
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const tick of yTicks) ctx.fillText(yFmt(tick), margins.left - 6, scaleY(tick));
    if (current.xLabel) {
      ctx.textAlign = "center";
      ctx.textBaseline = "alphabetic";
      ctx.fillText(current.xLabel, (margins.left + width - margins.right) / 2, height - 4);
    }
    if (current.yLabel) {
      ctx.save();
      ctx.translate(12, (margins.top + height - margins.bottom) / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.fillText(current.yLabel, 0, 0);
      ctx.restore();
    }
    // Optional overlay line drawn BEHIND the points (section 14).
    if (Array.isArray(current.line) && current.line.length > 1) {
      ctx.strokeStyle = colors["--chart-line"];
      ctx.lineWidth = 2;
      ctx.beginPath();
      current.line.forEach((point, i) => {
        const px = scaleX(point.x);
        const py = scaleY(point.y);
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.stroke();
    }
    // Points coloured by category from the palette variables.
    const slots = categorySlots();
    current.points.forEach((point, index) => {
      if (hiddenCategories.has(point.category)) return;
      ctx.fillStyle = colors[`--chart-${slots.get(point.category) + 1}`];
      ctx.beginPath();
      ctx.arc(scaleX(point.x), scaleY(point.y), 3, 0, 2 * Math.PI);
      ctx.fill();
    });
    const highlight = hoverIndex >= 0 ? hoverIndex : activeIndex;
    if (highlight >= 0 && !hiddenCategories.has(current.points[highlight].category)) {
      const point = current.points[highlight];
      ctx.strokeStyle = colors["--chart-axis"];
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(scaleX(point.x), scaleY(point.y), 6, 0, 2 * Math.PI);
      ctx.stroke();
    }
  }

  function renderLegend() {
    clearChildren(legend);
    const slots = categorySlots();
    for (const name of categoryNames()) {
      const button = el("button", { class: "chart-legend-toggle", type: "button" });
      button.setAttribute("aria-pressed", String(!hiddenCategories.has(name)));
      button.appendChild(el("span", { class: `chart-legend-swatch chart-series-${slots.get(name) + 1}` }));
      button.appendChild(el("span", {}, String(name)));
      button.addEventListener("click", () => {
        if (hiddenCategories.has(name)) hiddenCategories.delete(name);
        else hiddenCategories.add(name);
        button.setAttribute("aria-pressed", String(!hiddenCategories.has(name)));
        if (hoverIndex >= 0 && hiddenCategories.has(current.points[hoverIndex].category)) {
          hoverIndex = -1;
          hideTooltip();
        }
        rebuildIndex();
        draw();
      });
      legend.appendChild(button);
    }
  }

  function dataCoords(event) {
    const rect = canvas.getBoundingClientRect();
    return {
      dx: layout.scaleX.invert(event.clientX - rect.left),
      dy: layout.scaleY.invert(event.clientY - rect.top),
    };
  }

  canvas.addEventListener("pointermove", (event) => {
    if (!layout) return;
    const { dx, dy } = dataCoords(event);
    const hit = nearestInGrid(gridIndex, dx, dy);
    hoverIndex = hit ? hit.index : -1;
    if (hit) showTooltip(tooltipText(current.points[hit.index]), event.clientX, event.clientY);
    else hideTooltip();
    draw();
  });
  canvas.addEventListener("pointerleave", () => {
    hoverIndex = -1;
    hideTooltip();
    draw();
  });
  let downAt = null;
  canvas.addEventListener("pointerdown", (event) => {
    downAt = { x: event.clientX, y: event.clientY };
  });
  canvas.addEventListener("pointerup", (event) => {
    if (!downAt || !layout) return;
    const moved = Math.hypot(event.clientX - downAt.x, event.clientY - downAt.y);
    downAt = null;
    if (moved > 4) return; // a drag, not a click
    const { dx, dy } = dataCoords(event);
    const hit = nearestInGrid(gridIndex, dx, dy);
    if (hit && typeof current.onPointClick === "function") {
      current.onPointClick(current.points[hit.index], event);
    }
  });

  // Keyboard alternative: arrows walk points in x order, Enter activates.
  canvas.addEventListener("keydown", (event) => {
    if (!layout) return;
    const order = current.points
      .map((point, index) => index)
      .filter((index) => !hiddenCategories.has(current.points[index].category))
      .sort((a, b) => current.points[a].x - current.points[b].x || a - b);
    if (order.length === 0) return;
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const dir = event.key === "ArrowRight" ? 1 : -1;
      const pos = order.indexOf(activeIndex);
      activeIndex = pos === -1
        ? (dir > 0 ? order[0] : order[order.length - 1])
        : order[Math.min(order.length - 1, Math.max(0, pos + dir))];
      const point = current.points[activeIndex];
      const rect = canvas.getBoundingClientRect();
      showTooltip(tooltipText(point), rect.left + layout.scaleX(point.x), rect.top + layout.scaleY(point.y));
      draw();
    } else if (event.key === "Escape") {
      activeIndex = -1;
      hideTooltip();
      draw();
    } else if ((event.key === "Enter" || event.key === " ") && activeIndex >= 0) {
      event.preventDefault();
      if (typeof current.onPointClick === "function") {
        current.onPointClick(current.points[activeIndex], null);
      }
    }
  });

  function renderAll() {
    heading.textContent = current.title;
    descEl.textContent = `${current.desc} Arrow keys move between points, `
      + "Enter activates a point, Escape clears.";
    canvas.setAttribute("aria-label", current.title);
    rebuildIndex();
    draw();
    renderLegend();
  }

  renderAll();
  const unobserve = observeSize(plot, () => draw());
  const unbindTheme = onThemeChange(() => draw());
  return {
    update(next) {
      current = next;
      hiddenCategories = new Set();
      hoverIndex = -1;
      activeIndex = -1;
      hideTooltip();
      renderAll();
    },
    destroy() {
      unobserve();
      unbindTheme();
      hideTooltip();
      card.remove();
    },
  };
}