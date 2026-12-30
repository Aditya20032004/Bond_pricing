/**
 * Canvas 2D surface plot from a grid of z values (WEBAPP.md section 14, PHASE H3/H5b).
 * Camera, interaction and chrome come from the shared view3d.js engine; this module
 * is the chart itself: grid -> unit-cube vertices -> quads painted back to front
 * through geom3d's sequential colormap with Lambert shading (brightness 0.8-1.15
 * from a fixed light direction).  Each quad is filled AND stroked in its own shaded
 * colour at 0.75 px, so the stroke covers antialiasing seams and no checkerboard
 * shows; the Wireframe toggle adds a second low-alpha mesh pass.  Axis labels and
 * the continuous colourbar are drawn by the shared view3d-chrome.js -- the same fit,
 * label and colourbar rules scatter3d.js uses -- inside the reserved right margin.
 * Redraws happen only on change (engine dirty flag + rAF); colours from CSS vars.
 * spec = { title, desc, grid: z[i][j] (non-finite cells skipped), xValues?,
 *          yValues?, xLabel?, yLabel?, zLabel?, xFormat?, yFormat?, zFormat?,
 *          onPointClick?, hoverText? }  formats: "percent" | "bps" | omitted -> round-trip
 */
import { el } from "../format.js";
import { create3dView } from "./view3d.js";
import { drawAxisLabels, drawColourbar } from "./view3d-chrome.js";
import {
  valueRange, normalizeValue, unitCubeCorners, CUBE_EDGES,
  colormapColor, shadeColor, average3, sortBackToFront,
} from "./geom3d.js";

/** The six cube faces as corner-index quads; the three farthest are back planes. */
const FACES = [[0, 1, 4, 5], [2, 3, 6, 7], [0, 1, 2, 3], [4, 5, 6, 7], [0, 2, 4, 6], [1, 3, 5, 7]];

// Fixed model-space light direction for Lambert shading (points up, front, right).
const LIGHT = (() => { const v = [0.3, 0.85, 0.43]; const m = Math.hypot(v[0], v[1], v[2]); return v.map((c) => c / m); })();

/** Lambert brightness in [0.8, 1.15] from a quad's model-space face normal. */
function quadBrightness(corners) {
  const a = corners[0].cube;
  const b = corners[1].cube;
  const c = corners[2].cube;
  const e1 = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
  const e2 = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
  const n = [
    e1[1] * e2[2] - e1[2] * e2[1],
    e1[2] * e2[0] - e1[0] * e2[2],
    e1[0] * e2[1] - e1[1] * e2[0],
  ];
  const m = Math.hypot(n[0], n[1], n[2]) || 1;
  const d = (n[0] / m) * LIGHT[0] + (n[1] / m) * LIGHT[1] + (n[2] / m) * LIGHT[2];
  return 0.975 + 0.175 * Math.max(-1, Math.min(1, d));
}

export function surface3dChart(container, spec) {
  let current = spec;
  let wireframe = false;

  function draw(frame) {
    const { ctx, colors, width, height, projection } = frame;
    // Model: data ranges, projected vertices, quad list.
    const grid = Array.isArray(current.grid) ? current.grid : [];
    const rows = grid.length;
    const cols = rows > 0 ? grid[0].length : 0;
    const xValues = Array.from({ length: rows }, (_, i) => current.xValues?.[i] ?? i);
    const yValues = Array.from({ length: cols }, (_, j) => current.yValues?.[j] ?? j);
    const zs = grid.flat().filter(Number.isFinite);
    const rx = valueRange(xValues);
    const ry = valueRange(yValues);
    const rz = valueRange(zs);
    // Height rides the cube's Y axis so yaw orbits the vertical axis.
    const cube = (xVal, zVal, yVal) => [normalizeValue(xVal, rx.min, rx.max) - 0.5, normalizeValue(zVal, rz.min, rz.max) - 0.5, normalizeValue(yVal, ry.min, ry.max) - 0.5];

    const verts = [];
    for (let i = 0; i < rows; i += 1) for (let j = 0; j < cols; j += 1) {
      const z = grid[i][j];
      if (!Number.isFinite(z)) { verts.push(null); continue; }
      const c = cube(xValues[i], z, yValues[j]);
      const p = projection.project(c);
      verts.push({ x: p.x, y: p.y, depth: p.depth, id: verts.length, data: { x: xValues[i], y: yValues[j], z }, cube: c });
    }
    frame.hitItems = verts.filter((v) => v !== null);

    const quads = [];
    for (let i = 0; i < rows - 1; i += 1) for (let j = 0; j < cols - 1; j += 1) {
      const q = [verts[i * cols + j], verts[i * cols + j + 1], verts[(i + 1) * cols + j], verts[(i + 1) * cols + j + 1]];
      if (q.some((v) => v === null)) continue;
      const zMean = average3(q.map((v) => [v.data.x, v.data.y, v.data.z]))[2];
      quads.push({
        corners: q,
        depth: (q[0].depth + q[1].depth + q[2].depth + q[3].depth) / 4,
        t: normalizeValue(zMean, rz.min, rz.max),
        brightness: quadBrightness(q),
      });
    }

    const corners = unitCubeCorners();
    const cp = corners.map((c) => projection.project(c));
    const seg = (pa, pb) => { ctx.beginPath(); ctx.moveTo(pa.x, pa.y); ctx.lineTo(pb.x, pb.y); ctx.stroke(); };
    const pathPoly = (pts) => {
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      for (let m = 1; m < pts.length; m += 1) ctx.lineTo(pts[m].x, pts[m].y);
      ctx.closePath();
    };

    // Bounding box: the three farthest faces as faint back planes, then edges.
    const far = FACES.map((f, k) => [f.reduce((s, i) => s + cp[i].depth, 0), k]).sort((a, b) => b[0] - a[0]).slice(0, 3);
    ctx.globalAlpha = 0.1;
    ctx.fillStyle = colors["--chart-axis"];
    for (const [, k] of far) { pathPoly(FACES[k].map((i) => cp[i])); ctx.fill(); }
    ctx.globalAlpha = 0.35;
    ctx.strokeStyle = colors["--chart-axis"];
    ctx.lineWidth = 1;
    for (const [a, b] of CUBE_EDGES) seg(cp[a], cp[b]);

    // Floor grid (the y = -0.5 face), four divisions per axis.
    ctx.globalAlpha = 1;
    ctx.strokeStyle = colors["--chart-grid"];
    for (let k = 0; k <= 4; k += 1) {
      const t = -0.5 + k / 4;
      seg(projection.project([t, -0.5, -0.5]), projection.project([t, -0.5, 0.5]));
      seg(projection.project([-0.5, -0.5, t]), projection.project([0.5, -0.5, t]));
    }

    // Surface quads, back to front: fill + stroke in the shaded colour at 0.75 px so
    // no seams or checkerboard show between adjacent quads.
    for (const quad of sortBackToFront(quads)) {
      const colour = shadeColor(colormapColor(quad.t), quad.brightness);
      pathPoly(quad.corners);
      ctx.fillStyle = colour;
      ctx.fill();
      ctx.strokeStyle = colour;
      ctx.lineWidth = 0.75;
      ctx.stroke();
    }
    // Wireframe: a second low-alpha mesh pass over the filled surface.
    if (wireframe) {
      ctx.globalAlpha = 0.3;
      ctx.strokeStyle = colors["--chart-axis"];
      ctx.lineWidth = 1;
      for (const quad of sortBackToFront(quads)) { pathPoly(quad.corners); ctx.stroke(); }
      ctx.globalAlpha = 1;
    }

    // Axis tick labels + titles: nice ticks inside the data range, offset outward
    // from each box edge, placed so no two labels overlap (shared chrome rules).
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

    // Continuous colourbar in the reserved right margin (max at top, min at bottom).
    drawColourbar(ctx, colors, { min: rz.min, max: rz.max, width, height });
  }

  const view = create3dView(container, spec, {
    // H5b fit margins: the right margin holds the colourbar + its labels; the others
    // hold the outward-offset axis tick labels and titles.
    margins: { left: 52, right: 62, top: 22, bottom: 30 },
    draw,
  });
  const wireBtn = el("button", { class: "chart-control", type: "button" }, "Wireframe");
  wireBtn.setAttribute("aria-pressed", "false");
  wireBtn.addEventListener("click", () => {
    wireframe = !wireframe;
    wireBtn.setAttribute("aria-pressed", String(wireframe));
    view.requestRender();
  });
  view.controls.append(wireBtn);

  return {
    update(next) { current = next; view.update(next); },
    destroy() { view.destroy(); },
  };
}