/**
 * Canvas 2D scatter plot in 3D for up to 5,000 points (WEBAPP.md section 14,
 * PHASE H3).  Shares the view3d.js engine with surface3d.js -- camera state,
 * drag/wheel/double-click/keyboard interaction, hover tooltip, click-pinned
 * readout, Reset view / Auto-rotate buttons (off by default, disabled under
 * reduced motion), dirty-flag rAF redraws and HiDPI scaling all come from the
 * engine; this module is the chart: points projected onto the unit cube with
 * size and alpha scaled by depth, category colours from the palette variables
 * with legend toggles, optional drop-lines to the floor, a translucent base
 * plane (data z = 0 by default, a numeric override, or off) and an optional
 * polyline in that plane (the zero curve).  Hiding a category filters its
 * points out of both the draw and the hit items; ids stay stable.
 * H5b: axis labels use the shared view3d-chrome rules (same fit, outward-offset
 * ticks/titles, no-overlap placement) as surface3d.js; there is no colourbar because
 * colours are categorical (day/type/frequency), not a continuous value.
 * spec = { title, desc, points: [{x, y, z, category}], xLabel?, yLabel?,
 *          zLabel?, xFormat?, yFormat?, zFormat?, dropLines?, plane?,
 *          baseLine?: [{x, y}], onPointClick? }  formats: "percent" | "bps" |
 *          omitted -> exact round-trip.  Non-finite coordinates are skipped.
 */
import { hideTooltip } from "./core.js";
import { el, clearChildren } from "../format.js";
import { create3dView } from "./view3d.js";
import { drawAxisLabels } from "./view3d-chrome.js";
import { valueRange, normalizeValue, unitCubeCorners, CUBE_EDGES, sortBackToFront } from "./geom3d.js";

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

export function scatter3dChart(container, spec) {
  let current = spec;
  const hiddenCategories = new Set();

  function categoryNames() {
    const points = Array.isArray(current.points) ? current.points : [];
    return [...new Set(points.map((point) => point.category))].sort();
  }

  function categorySlots() {
    const slots = new Map();
    categoryNames().forEach((name, i) => slots.set(name, i % 8));
    return slots;
  }

  function draw(frame) {
    const { ctx, colors, projection } = frame;
    // Model: ranges over all points (stable across legend toggles), visible items.
    const points = Array.isArray(current.points) ? current.points : [];
    const rx = valueRange(points.map((point) => point.x));
    const ry = valueRange(points.map((point) => point.y));
    const rz = valueRange(points.map((point) => point.z));
    const slots = categorySlots();
    // Height rides the cube's Y axis so yaw orbits the vertical axis.
    const items = [];
    points.forEach((point, pointIndex) => {
      if (!Number.isFinite(point.x) || !Number.isFinite(point.y) || !Number.isFinite(point.z)) return;
      if (hiddenCategories.has(point.category)) return;
      const cube = [normalizeValue(point.x, rx.min, rx.max) - 0.5, normalizeValue(point.z, rz.min, rz.max) - 0.5, normalizeValue(point.y, ry.min, ry.max) - 0.5];
      const p = projection.project(cube);
      items.push({ x: p.x, y: p.y, depth: p.depth, id: pointIndex, data: point, cube, slot: slots.get(point.category) });
    });
    frame.hitItems = items;

    const corners = unitCubeCorners();
    const cp = corners.map((c) => projection.project(c));
    const seg = (pa, pb) => { ctx.beginPath(); ctx.moveTo(pa.x, pa.y); ctx.lineTo(pb.x, pb.y); ctx.stroke(); };

    // Bounding box edges and the floor grid (the y = -0.5 face).
    ctx.strokeStyle = colors["--chart-axis"];
    ctx.globalAlpha = 0.35;
    ctx.lineWidth = 1;
    for (const [a, b] of CUBE_EDGES) seg(cp[a], cp[b]);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = colors["--chart-grid"];
    for (let k = 0; k <= 4; k += 1) {
      const t = -0.5 + k / 4;
      seg(projection.project([t, -0.5, -0.5]), projection.project([t, -0.5, 0.5]));
      seg(projection.project([-0.5, -0.5, t]), projection.project([0.5, -0.5, t]));
    }

    // Translucent base plane: data z = 0 by default, or a numeric override.
    const planeY = normalizeValue(typeof current.plane === "number" ? current.plane : 0, rz.min, rz.max) - 0.5;
    if (current.plane !== false) {
      ctx.globalAlpha = 0.08;
      ctx.fillStyle = colors["--chart-fill"];
      const quad = [[-0.5, planeY, -0.5], [0.5, planeY, -0.5], [0.5, planeY, 0.5], [-0.5, planeY, 0.5]].map((c) => projection.project(c));
      ctx.beginPath();
      ctx.moveTo(quad[0].x, quad[0].y);
      for (let m = 1; m < 4; m += 1) ctx.lineTo(quad[m].x, quad[m].y);
      ctx.closePath();
      ctx.fill();
      ctx.globalAlpha = 1;
    }

    // Optional polyline in the base plane (the zero curve).
    if (Array.isArray(current.baseLine) && current.baseLine.length > 1) {
      ctx.strokeStyle = colors["--chart-line"];
      ctx.lineWidth = 2;
      ctx.beginPath();
      current.baseLine.forEach((pt, i) => {
        const p = projection.project([normalizeValue(pt.x, rx.min, rx.max) - 0.5, planeY, normalizeValue(pt.y, ry.min, ry.max) - 0.5]);
        if (i === 0) ctx.moveTo(p.x, p.y);
        else ctx.lineTo(p.x, p.y);
      });
      ctx.stroke();
    }

    // Optional drop-lines from each point straight down to the floor.
    if (current.dropLines) {
      ctx.strokeStyle = colors["--chart-axis"];
      ctx.globalAlpha = 0.15;
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (const item of items) {
        const bottom = projection.project([item.cube[0], -0.5, item.cube[2]]);
        ctx.moveTo(item.x, item.y);
        ctx.lineTo(bottom.x, bottom.y);
      }
      ctx.stroke();
      ctx.globalAlpha = 1;
    }

    // Points back to front; size and alpha scale with depth (closer = bigger).
    for (const item of sortBackToFront(items)) {
      const ratio = projection.distance / item.depth;
      ctx.globalAlpha = clamp(0.25 + 0.75 * ratio, 0.3, 1);
      ctx.fillStyle = colors[`--chart-${item.slot + 1}`];
      ctx.beginPath();
      ctx.arc(item.x, item.y, clamp(3 * Math.sqrt(ratio), 1.4, 6), 0, 2 * Math.PI);
      ctx.fill();
    }
    ctx.globalAlpha = 1;

    // Axis tick labels + titles: nice ticks inside the data range, offset outward
    // from each box edge, placed so no two overlap -- the shared view3d-chrome rules,
    // identical to surface3d.js (same cube mapping: z rides the cube's Y axis, so its
    // anchor is the 3-point front-left vertical edge, not a 2-point one).
    drawAxisLabels(ctx, colors, projection, [
      {
        range: rx, format: current.xFormat, title: current.xLabel,
        at: (t) => [normalizeValue(t, rx.min, rx.max) - 0.5, -0.5, -0.5], mid: [0, -0.5, -0.5],
        tickAlign: "center", titleAlign: "center",
      },
      {
        range: ry, format: current.yFormat, title: current.yLabel,
        at: (t) => [-0.5, -0.5, normalizeValue(t, ry.min, ry.max) - 0.5], mid: [-0.5, -0.5, 0],
        tickAlign: "right", titleAlign: "right",
      },
      {
        range: rz, format: current.zFormat, title: current.zLabel,
        at: (t) => [-0.5, normalizeValue(t, rz.min, rz.max) - 0.5, -0.5], mid: [-0.5, 0, -0.5],
        tickAlign: "right", titleAlign: "right",
      },
    ]);
  }

  // H5b: fit reserves label margins; no colourbar margin because scatter colours are
  // categorical (day/type/frequency), not a continuous value, so there is nothing to
  // map a colourbar onto.  The fit + label rules are the shared ones.
  const view = create3dView(container, spec, {
    margins: { left: 64, right: 24, top: 22, bottom: 30 },
    draw,
  });

  // Legend toggles live in the engine's legend row.
  function renderLegend() {
    clearChildren(view.legend);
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
        hideTooltip();
        view.requestRender();
      });
      view.legend.appendChild(button);
    }
  }
  renderLegend();

  return {
    update(next) {
      current = next;
      hiddenCategories.clear();
      renderLegend();
      view.update(next);
    },
    destroy() { view.destroy(); },
  };
}