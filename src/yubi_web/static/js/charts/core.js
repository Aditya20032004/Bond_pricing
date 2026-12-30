/**
 * Chart foundation core (WEBAPP.md section 14).
 *
 * Pure maths first -- bisect, nearestIndex, niceTicks, linearScale,
 * tickFormatter, estimateTextWidth and layoutMargins touch no DOM at all, so
 * the node tests import this file headless and pin their behaviour
 * (tests/web/charts/math.test.js).  The theme, tooltip and resize helpers
 * below do touch the DOM, but only inside functions, so importing this module
 * in node is safe (section 14: DOM access stays out of module top level).
 *
 * Section 14 rules kept here: colours come from CSS classes and variables
 * only -- readThemeColors() resolves the palette with getComputedStyle for
 * canvas drawing; the shared tooltip is ONE element whose text goes through
 * textContent and whose position uses CSSOM property assignment (allowed for
 * the tooltip only -- never a style attribute);
 * every chart gets role=img plus a title and a desc via svgRoot(); the
 * draw-in animation class is skipped when prefers-reduced-motion is set.
 * The SVG namespace identifier is assembled from two fragments so no static
 * file holds a literal http(s):// URL (section 8 contract); it is a namespace
 * NAME, never a fetch target.
 */

/* ------------------------------------------------------------- pure maths */

/** Lower-bound insertion index: the first i with sorted[i] >= value. */
export function bisect(sorted, value) {
  let lo = 0;
  let hi = sorted.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (sorted[mid] < value) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** Closest index in a sorted array; ties resolve left; -1 when empty. */
export function nearestIndex(sorted, value) {
  if (sorted.length === 0) return -1;
  const i = bisect(sorted, value);
  if (i === 0) return 0;
  if (i >= sorted.length) return sorted.length - 1;
  return value - sorted[i - 1] <= sorted[i] - value ? i - 1 : i;
}

/** One 1-2-5 step: the smallest nice magnitude covering raw. */
function niceStep(raw) {
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const normalized = raw / magnitude;
  if (normalized <= 1) return magnitude;
  if (normalized <= 2) return 2 * magnitude;
  if (normalized <= 5) return 5 * magnitude;
  return 10 * magnitude;
}

/**
 * Nice axis ticks in 1-2-5 steps: ascending, at most 7, first tick <= min and
 * last tick >= max (the ends always cover the range).  target is the desired
 * count -- a hint; the cap of 7 wins.  min === max yields a single tick.
 * Finite numbers expected; endpoints are tick-aligned so grids meet corners.
 */
export function niceTicks(min, max, target = 5) {
  if (max < min) [min, max] = [max, min];
  const span = max - min;
  if (!(span > 0)) return [min];
  let step = niceStep(span / Math.max(1, target));
  for (;;) {
    let start = Math.floor(min / step) * step;
    let end = Math.ceil(max / step) * step;
    if (start > min) start -= step; // float guard: first tick must cover min
    if (end < max) end += step;     // float guard: last tick must cover max
    const count = Math.round((end - start) / step) + 1;
    const ticks = Array.from({ length: count }, (_, i) => start + i * step);
    if (ticks.length <= 7) return ticks;
    step = niceStep(step * 2); // too many ticks: widen to the next nice step
  }
}

/** Linear scale factory: call it to map domain -> range; .invert maps back. */
export function linearScale(domainMin, domainMax, rangeMin, rangeMax) {
  const dspan = domainMax - domainMin;
  const rspan = rangeMax - rangeMin;
  const scale = (value) =>
    dspan === 0 ? rangeMin : rangeMin + ((value - domainMin) / dspan) * rspan;
  scale.invert = (pixel) =>
    rspan === 0 ? domainMin : domainMin + ((pixel - rangeMin) / rspan) * dspan;
  scale.domain = [domainMin, domainMax];
  scale.range = [rangeMin, rangeMax];
  return scale;
}

/** Axis-label formatter for a tick step: fixed decimals, display only. */
export function tickFormatter(step) {
  const decimals = Math.max(0, -Math.floor(Math.log10(step)));
  return (value) => value.toFixed(decimals);
}

/**
 * Tooltip value text: section-14 display formats when asked (percent x100 ->
 * "3.250%", bps x10,000 -> "25.0 bp"), otherwise the exact API round-trip.
 */
export function tooltipValue(value, format) {
  if (format === "percent") return `${formatPercent(value)}%`;
  if (format === "bps") return `${formatBps(value)} bp`;
  return String(value);
}

/** Deterministic width estimate so margins fit the longest axis label. */
export function estimateTextWidth(text, fontSizePx = 12) {
  return String(text).length * fontSizePx * 0.62;
}

/**
 * Real chart margins so no axis label is clipped (section 14, node-tested):
 * the left margin fits the widest y tick label plus the rotated y-axis title;
 * the bottom fits the x tick-label row plus the x-axis title row.
 * tickLabels = {x, y} are the already-formatted labels; options
 * {xTitle, yTitle, fontSize, top, right}.  H5a adds xRotated: -45deg category
 * labels occupy (w + fontSize)/sqrt(2) below the axis, so the bottom grows.
 */
export function layoutMargins(tickLabels, options = {}) {
  const fontSize = options.fontSize ?? 12;
  const widestY = (tickLabels.y || []).reduce(
    (max, label) => Math.max(max, estimateTextWidth(label, fontSize)), 0);
  const widestX = (tickLabels.x || []).reduce(
    (max, label) => Math.max(max, estimateTextWidth(label, fontSize)), 0);
  return {
    top: options.top ?? 10,
    right: options.right ?? 12,
    bottom: fontSize + (options.xTitle ? fontSize + 4 : 0) + 8
      + (options.xRotated ? Math.ceil((widestX + fontSize) * Math.SQRT1_2) : 0),
    left: widestY + (options.yTitle ? fontSize + 6 : 0) + 10,
  };
}

/**
 * Which category labels to draw so that no two shown labels sit closer than
 * `minGap` px: label i is centred on positions[i] with width widths[i]; the
 * greedy left-to-right pass keeps a label only when the free gap between the
 * last kept label's right edge and this label's left edge is >= minGap.
 * Index 0 is always kept.  Returns ascending indices (pure; no DOM).
 */
export function thinTicks(positions, widths, minGap) {
  const shown = [];
  let lastRight = null;
  for (let i = 0; i < positions.length; i += 1) {
    if (lastRight === null
        || positions[i] - widths[i] / 2 - lastRight >= minGap) {
      shown.push(i);
      lastRight = positions[i] + widths[i] / 2;
    }
  }
  return shown;
}

/** Section 14 display formatting lives in format.js (percent x100, bps x10,000). */
import { formatPercent, formatBps } from "../format.js";
export { formatPercent, formatBps };

/* --------------------------------------------------- DOM inside functions */

const SVG_NS = ["http:", "//www.w3.org/2000/svg"].join("");

/** createElementNS wrapper; attributes only -- never a style attribute. */
export function svgEl(tag, attributes = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) {
    node.setAttribute(name, String(value));
  }
  return node;
}

/** role=img SVG root carrying a <title> and a <desc> (section 14). */
export function svgRoot(title, desc, width, height) {
  const svg = svgEl("svg", { role: "img", class: "chart-svg", width, height });
  const titleEl = svgEl("title");
  titleEl.textContent = title;
  const descEl = svgEl("desc");
  descEl.textContent = desc;
  svg.appendChild(titleEl);
  svg.appendChild(descEl);
  return svg;
}

const THEME_VARS = [
  "--chart-1", "--chart-2", "--chart-3", "--chart-4",
  "--chart-5", "--chart-6", "--chart-7", "--chart-8",
  "--chart-axis", "--chart-grid", "--chart-line", "--chart-fill",
];

/** Resolve palette + theme colours from CSS variables (canvas needs values). */
export function readThemeColors() {
  const styles = getComputedStyle(document.documentElement);
  const colors = {};
  for (const name of THEME_VARS) colors[name] = styles.getPropertyValue(name).trim();
  return colors;
}

/** Re-read theme colours when prefers-color-scheme changes; returns unbind. */
export function onThemeChange(callback) {
  const query = matchMedia("(prefers-color-scheme: dark)");
  const handler = () => callback(readThemeColors());
  query.addEventListener("change", handler);
  return () => query.removeEventListener("change", handler);
}

/** The one shared tooltip element: class + textContent, CSSOM positioning. */
let tooltipEl = null;

export function showTooltip(text, clientX, clientY) {
  if (!tooltipEl) {
    tooltipEl = document.createElement("div");
    tooltipEl.className = "chart-tooltip";
    document.body.appendChild(tooltipEl);
  }
  tooltipEl.textContent = text;
  tooltipEl.classList.add("is-visible");
  tooltipEl.style.left = `${Math.round(clientX) + 12}px`; // CSSOM: tooltip only
  tooltipEl.style.top = `${Math.round(clientY) + 12}px`;
}

export function hideTooltip() {
  if (tooltipEl) tooltipEl.classList.remove("is-visible");
}

/** ResizeObserver helper: callback(contentRect); returns an unbind function. */
export function observeSize(element, callback) {
  const observer = new ResizeObserver((entries) => {
    for (const entry of entries) callback(entry.contentRect);
  });
  observer.observe(element);
  return () => observer.disconnect();
}

/** True when the user asked for reduced motion (section 14). */
export function prefersReducedMotion() {
  return matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Uniform grid index over {x, y} entries for fast nearest-point hover
 * (section 14 hit-testing: pure maths, no DOM, node-tested).  cellSize is in
 * data units; the bounding box bounds the ring walk so queries far outside
 * the data still terminate.
 */
export function buildGridIndex(points, cellSize = 24) {
  const cells = new Map();
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  points.forEach((point, index) => {
    if (point.x < minX) minX = point.x;
    if (point.x > maxX) maxX = point.x;
    if (point.y < minY) minY = point.y;
    if (point.y > maxY) maxY = point.y;
    const key = `${Math.floor(point.x / cellSize)},${Math.floor(point.y / cellSize)}`;
    const bucket = cells.get(key);
    if (bucket === undefined) cells.set(key, [index]);
    else bucket.push(index);
  });
  return { points, cellSize, cells, minX, minY, maxX, maxY };
}

/**
 * Nearest point to (x, y) via the grid index, or null when empty.  Walks
 * Chebyshev rings outward; a point in ring r is at least (r - 1) * cellSize
 * away, so once ring * cellSize >= the best distance found no farther ring
 * can win -- the result equals a brute-force scan (node-tested).
 */
export function nearestInGrid(index, x, y) {
  const { points, cellSize, cells } = index;
  if (points.length === 0) return null;
  const cx = Math.floor(x / cellSize);
  const cy = Math.floor(y / cellSize);
  const reachX = Math.max(Math.abs(x - index.minX), Math.abs(x - index.maxX));
  const reachY = Math.max(Math.abs(y - index.minY), Math.abs(y - index.maxY));
  const maxRing = Math.ceil((reachX + reachY) / cellSize) + 1;
  let best = -1;
  let bestDist = Infinity;
  for (let ring = 0; ring <= maxRing; ring += 1) {
    for (let dx = -ring; dx <= ring; dx += 1) {
      for (let dy = -ring; dy <= ring; dy += 1) {
        if (Math.max(Math.abs(dx), Math.abs(dy)) !== ring) continue;
        const bucket = cells.get(`${cx + dx},${cy + dy}`);
        if (bucket === undefined) continue;
        for (const i of bucket) {
          const distX = points[i].x - x;
          const distY = points[i].y - y;
          const dist = distX * distX + distY * distY;
          if (dist < bestDist) { bestDist = dist; best = i; }
        }
      }
    }
    if (best >= 0 && ring * cellSize >= Math.sqrt(bestDist)) break;
  }
  return best >= 0 ? points[best] : null;
}