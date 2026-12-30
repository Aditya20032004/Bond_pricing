/**
 * Node tests for the 3D geometry maths (WEBAPP.md section 14, PHASE H3).
 * Run: node tests/web/charts/geom3d.test.js   (no dependencies, no DOM)
 *
 * Pins what section 14 promises for the 3D renderer: the default view is
 * yaw -35 / pitch 25 / fov 45; the cube centre projects to the canvas centre
 * and the whole unit cube fits the viewport at any sampled rotation; a full
 * turn returns the same coordinates within 1e-9; the depth key orders two
 * known points back-to-front; the projected hit test returns the expected
 * nearest item and null when the pointer is far away (and agrees with a
 * brute-force scan on seeded points); normalisation maps range ends onto the
 * unit-cube faces; the colormap endpoints are the pinned viridis-style stops.
 * Importing surface3d.js/scatter3d.js also proves they load headless (no DOM
 * at module level -- section 14: DOM access stays inside functions).
 */
import assert from "node:assert/strict";
import {
  DEFAULT_YAW_DEG, DEFAULT_PITCH_DEG, DEFAULT_FOV_DEG, CUBE_PAD, COLORMAP,
  colormapColor, degToRad, rotatePoint, average3, unitCubeCorners, CUBE_EDGES,
  defaultCameraDistance, createProjection, valueRange, normalizeValue,
  sortBackToFront, nearestProjectedPoint,
  fitView, placeLabels, dataTicks, colourbarStops, shadeColor,
} from "../../../src/yubi_web/static/js/charts/geom3d.js";
import { fmtFixed } from "../../../src/yubi_web/static/js/format.js";
import "../../../src/yubi_web/static/js/charts/surface3d.js"; // headless import proof
import "../../../src/yubi_web/static/js/charts/scatter3d.js"; // headless import proof

const near = (a, b, tol = 1e-9) =>
  assert.ok(Math.abs(a - b) <= tol, `${a} !~ ${b}`);

/** Deterministic PRNG (mulberry32), copied from math.test.js. */
function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/* ------------------------------------------------- defaults and the cube fit */

{
  // Phase H3 pins the default view: yaw -35, pitch 25, fov 45 degrees.
  assert.equal(DEFAULT_YAW_DEG, -35);
  assert.equal(DEFAULT_PITCH_DEG, 25);
  assert.equal(DEFAULT_FOV_DEG, 45);
  assert.ok(CUBE_PAD > 1, "camera padding must leave room for tick labels");
}

{
  // The cube centre projects to the canvas centre, at any canvas size.
  for (const [width, height] of [[640, 320], [320, 240], [900, 500]]) {
    const projection = createProjection({ width, height });
    const centre = projection.project([0, 0, 0]);
    near(centre.x, width / 2);
    near(centre.y, height / 2);
    assert.ok(centre.depth > 0, "centre must be in front of the camera");
  }
}

{
  // The whole unit cube fits the viewport -- at the default view AND across
  // sampled rotations (the bounding-sphere camera distance is rotation-safe).
  const sizes = [[640, 320], [400, 400], [320, 240]];
  const corners = unitCubeCorners();
  for (const [width, height] of sizes) {
    const views = [{ yawDeg: DEFAULT_YAW_DEG, pitchDeg: DEFAULT_PITCH_DEG }];
    for (let yaw = -180; yaw <= 180; yaw += 45) {
      for (const pitch of [-80, -40, 0, 40, 80]) views.push({ yawDeg: yaw, pitchDeg: pitch });
    }
    for (const view of views) {
      const projection = createProjection({ width, height, ...view });
      for (const corner of corners) {
        const p = projection.project(corner);
        assert.ok(p.depth > 0, `corner behind camera at ${JSON.stringify(view)}`);
        assert.ok(p.x >= -1 && p.x <= width + 1, `corner x ${p.x} outside ${width}`);
        assert.ok(p.y >= -1 && p.y <= height + 1, `corner y ${p.y} outside ${height}`);
      }
    }
  }
}

{
  // Camera geometry fields: focal length from fov and height; distance
  // default = the fitting distance; explicit overrides are honoured.
  const projection = createProjection({ width: 640, height: 320 });
  near(projection.focal, (320 / 2) / Math.tan(degToRad(DEFAULT_FOV_DEG) / 2));
  near(projection.distance, defaultCameraDistance(DEFAULT_FOV_DEG));
  const explicit = createProjection({ width: 640, height: 320, distance: 5, originX: 100, originY: 50 });
  assert.equal(explicit.distance, 5);
  const atOrigin = explicit.project([0, 0, 0]);
  near(atOrigin.x, 100);
  near(atOrigin.y, 50);
}

{
  // Projection consistency at yaw = pitch = 0: screen offset = focal * coord / depth.
  const projection = createProjection({ width: 640, height: 320, yawDeg: 0, pitchDeg: 0, distance: 4 });
  const right = projection.project([0.5, 0, 0]);
  near(right.x, 320 + projection.focal * 0.5 / (4 - 0));
  near(right.y, 160);
  const up = projection.project([0, 0.5, 0]); // Y is up: screen y goes the other way
  near(up.x, 320);
  assert.ok(up.y < 160, "positive world Y must project above the centre");
}

/* --------------------------------------------------------- rotation maths */

{
  // A full turn (and a double half-turn) returns the same coordinates in
  // 1e-9 -- the pinned tolerance for the phase.
  const p = [0.3, -0.2, 0.7];
  const full = rotatePoint(p[0], p[1], p[2], degToRad(360), degToRad(-360));
  near(full[0], p[0]);
  near(full[1], p[1]);
  near(full[2], p[2]);
  const two = rotatePoint(...rotatePoint(p[0], p[1], p[2], Math.PI, 0), Math.PI, 0);
  near(two[0], p[0]);
  near(two[1], p[1]);
  near(two[2], p[2]);
}

{
  // Axis conventions, pinned: yaw is around Y (up), then pitch around X;
  // the camera looks along +Z.  [1,0,0] under yaw 90 goes to -Z; [0,0,1]
  // under pitch 90 goes to -Y.
  const yawed = rotatePoint(1, 0, 0, degToRad(90), 0);
  near(yawed[0], 0, 1e-12);
  near(yawed[1], 0, 1e-12);
  near(yawed[2], -1, 1e-12);
  const pitched = rotatePoint(0, 0, 1, 0, degToRad(90));
  near(pitched[0], 0, 1e-12);
  near(pitched[1], -1, 1e-12);
  near(pitched[2], 0, 1e-12);
}

{
  const mean = average3([[0, 0, 0], [2, 4, 6]]);
  near(mean[0], 1);
  near(mean[1], 2);
  near(mean[2], 3);
  const empty = average3([]);
  near(empty[0], 0);
  near(empty[1], 0);
  near(empty[2], 0);
}

/* ------------------------------------------------------------ depth order */

{
  // Two known points on the view axis at yaw = pitch = 0: the one at -Z is
  // farther (larger depth key) and must sort first in back-to-front order.
  const projection = createProjection({ width: 640, height: 320, yawDeg: 0, pitchDeg: 0, distance: 4 });
  const far = projection.project([0, 0, -0.4]);
  const close = projection.project([0, 0, 0.4]);
  near(far.depth, 4.4);
  near(close.depth, 3.6);
  assert.ok(far.depth > close.depth, "depth key must grow away from the camera");
  const sorted = sortBackToFront([close, far]);
  assert.equal(sorted[0].depth, far.depth);
  assert.equal(sorted[1].depth, close.depth);
  // sortBackToFront returns a new array and never mutates the input.
  assert.equal(sorted.length, 2);
}

/* ------------------------------------------------------------- hit testing */

{
  assert.equal(nearestProjectedPoint([], 0, 0), null);
  const items = [
    { x: 10, y: 10, index: 0 },
    { x: 40, y: 40, index: 1 },
    { x: 25, y: 12, index: 2 },
  ];
  assert.equal(nearestProjectedPoint(items, 12, 11).index, 0);
  assert.equal(nearestProjectedPoint(items, 24, 13).index, 2);
  // Far pointer: null once maxDist caps the search, and null on empty input.
  assert.equal(nearestProjectedPoint(items, 500, 500, 50), null);
  assert.equal(nearestProjectedPoint([], 500, 500, 50), null);
  // Ties keep the first item (strict < while scanning).
  const tie = [{ x: 0, y: 0, index: 0 }, { x: 2, y: 0, index: 1 }];
  assert.equal(nearestProjectedPoint(tie, 1, 0).index, 0);
}

{
  // Seeded cross-check against a brute-force scan (the H2 pattern).
  const rand = mulberry32(7);
  const points = [];
  for (let i = 0; i < 300; i += 1) {
    points.push({ x: rand() * 600, y: rand() * 600, index: i });
  }
  for (let q = 0; q < 60; q += 1) {
    const qx = rand() * 600;
    const qy = rand() * 600;
    const hit = nearestProjectedPoint(points, qx, qy);
    assert.ok(hit, `query ${q} found nothing`);
    let bruteDist = Infinity;
    for (const point of points) {
      const d = (point.x - qx) ** 2 + (point.y - qy) ** 2;
      if (d < bruteDist) bruteDist = d;
    }
    const hitDist = (hit.x - qx) ** 2 + (hit.y - qy) ** 2;
    near(hitDist, bruteDist, 1e-9 * (bruteDist + 1)); // same nearest distance
  }
  // Far outside the cloud with a capped radius: still null.
  assert.equal(nearestProjectedPoint(points, 5000, 5000, 100), null);
}

/* ------------------------------------------------- normalisation to the cube */

{
  const range = valueRange([2, -3, 8, null, NaN, undefined]);
  near(range.min, -3);
  near(range.max, 8);
  // Range ends map onto the unit-cube faces: min -> 0, max -> 1.
  assert.equal(normalizeValue(-3, range.min, range.max), 0);
  assert.equal(normalizeValue(8, range.min, range.max), 1);
  near(normalizeValue(2.5, range.min, range.max), 0.5);
  // Degenerate spans land on the cube centre; empty ranges are 0..0.
  assert.equal(normalizeValue(4, 4, 4), 0.5);
  const empty = valueRange([]);
  near(empty.min, 0);
  near(empty.max, 0);
  // Every axis independently: min at one face, max at the other.
  for (const [min, max] of [[-10, 10], [0, 1], [3.5, 3.6]]) {
    assert.equal(normalizeValue(min, min, max), 0);
    assert.equal(normalizeValue(max, min, max), 1);
  }
}

/* --------------------------------------------------------------- colormap */

{
  // The 9 pinned stops (approximate viridis) and their endpoints.
  assert.equal(COLORMAP.length, 9);
  assert.equal(COLORMAP[0], "#440154");
  assert.equal(COLORMAP[8], "#fde725");
  assert.equal(colormapColor(0), "#440154");
  assert.equal(colormapColor(1), "#fde725");
  assert.equal(colormapColor(-5), "#440154"); // clamped
  assert.equal(colormapColor(3), "#fde725");  // clamped
  assert.equal(colormapColor(0.5), "#26828e"); // exact stop at an integer position
  const mid = colormapColor(1 / 16); // halfway inside the first segment
  assert.match(mid, /^rgb\(\d+, \d+, \d+\)$/);
}

/* ------------------------------------------------------ cube structure */

{
  const corners = unitCubeCorners();
  assert.equal(corners.length, 8);
  const keys = new Set();
  for (const c of corners) {
    for (const v of c) assert.ok(Math.abs(v) === 0.5, `corner component ${v}`);
    keys.add(c.join(","));
  }
  assert.equal(keys.size, 8, "corners must be the 8 distinct sign combinations");
  assert.equal(CUBE_EDGES.length, 12);
  const degree = new Map(corners.map((c) => [c.join(","), 0]));
  for (const [a, b] of CUBE_EDGES) {
    const ca = corners[a];
    const cb = corners[b];
    let differs = 0;
    for (let k = 0; k < 3; k += 1) if (ca[k] !== cb[k]) differs += 1;
    assert.equal(differs, 1, `edge ${a}-${b} must differ in exactly one axis`);
    degree.set(ca.join(","), degree.get(ca.join(",")) + 1);
    degree.set(cb.join(","), degree.get(cb.join(",")) + 1);
  }
  for (const count of degree.values()) assert.equal(count, 3, "each corner has degree 3");
}

/* ------------------------------------------- H5b: fit, labels, ticks, bar */

{
  // fitView centres the projected cube inside the margins and never clips it:
  // 12 yaw/pitch combinations x 3 canvas sizes, every corner inside.  The caller
  // applies the returned transform as `value * scale + offset` (as view3d does).
  const margins = { left: 40, right: 56, top: 16, bottom: 28 };
  const sizes = [[640, 320], [400, 400], [900, 500]];
  const yaws = [-180, -90, 0, 90];
  const pitches = [-60, 0, 60];
  const corners = unitCubeCorners();
  let combos = 0;
  for (const [width, height] of sizes) {
    for (const yawDeg of yaws) {
      for (const pitchDeg of pitches) {
        combos += 1;
        const ref = createProjection({
          width, height, originX: width / 2, originY: height / 2,
          distance: defaultCameraDistance(DEFAULT_FOV_DEG), yawDeg, pitchDeg,
        });
        const projected = corners.map((c) => ref.project(c));
        const fit = fitView(projected, width, height, margins);
        for (const p of projected) {
          const tx = p.x * fit.scale + fit.offsetX;
          const ty = p.y * fit.scale + fit.offsetY;
          assert.ok(tx >= margins.left - 0.5 && tx <= width - margins.right + 0.5,
            `corner x ${tx} outside [${margins.left}, ${width - margins.right}] `
            + `at yaw=${yawDeg} pitch=${pitchDeg} ${width}x${height}`);
          assert.ok(ty >= margins.top - 0.5 && ty <= height - margins.bottom + 0.5,
            `corner y ${ty} outside [${margins.top}, ${height - margins.bottom}] `
            + `at yaw=${yawDeg} pitch=${pitchDeg} ${width}x${height}`);
        }
        // Centred: the scaled bounding-box centre matches the margin-box centre.
        const txs = projected.map((p) => p.x * fit.scale + fit.offsetX);
        const tys = projected.map((p) => p.y * fit.scale + fit.offsetY);
        near((Math.min(...txs) + Math.max(...txs)) / 2,
             (margins.left + width - margins.right) / 2, 0.5);
        near((Math.min(...tys) + Math.max(...tys)) / 2,
             (margins.top + height - margins.bottom) / 2, 0.5);
      }
    }
  }
  assert.equal(combos, 12 * 3, "must cover 12 yaw/pitch combinations x 3 canvas sizes");
}

{
  // placeLabels: greedy placement in priority order drops any label whose
  // rectangle overlaps one already placed.  Axis titles (priority 0) beat a tick
  // at the same anchor; a dense band of ticks is mostly dropped.  No two kept
  // rectangles overlap.
  const measure = () => ({ width: 40, height: 12 });
  const labels = [
    { text: "YTM", x: 50, y: 50, priority: 0 },
    { text: "Price", x: 250, y: 50, priority: 0 },
    { text: "Z-spread", x: 450, y: 50, priority: 0 },
    { text: "clash", x: 50, y: 50, priority: 1 },   // tick on the YTM title anchor
  ];
  for (let i = 0; i < 30; i += 1) {
    labels.push({ text: `t${i}`, x: 100 + i * 2, y: 200, priority: 1 });
  }
  const kept = placeLabels(labels, measure);
  for (let i = 0; i < kept.length; i += 1) {
    for (let j = i + 1; j < kept.length; j += 1) {
      const a = kept[i].rect;
      const b = kept[j].rect;
      const overlap = a.x < b.x + b.width && b.x < a.x + a.width
        && a.y < b.y + b.height && b.y < a.y + a.height;
      assert.ok(!overlap, `kept labels ${kept[i].text} and ${kept[j].text} overlap`);
    }
  }
  assert.ok(kept.some((l) => l.text === "YTM"), "axis title is kept");
  assert.ok(!kept.some((l) => l.text === "clash"),
    "a tick on the title anchor is dropped (titles are placed first)");
  assert.equal(kept.filter((l) => l.priority === 0).length, 3,
    "all three spread axis titles survive");
  assert.ok(kept.length < labels.length, "crowded ticks are dropped");
}

{
  // dataTicks: every tick stays inside [min, max] and the count is 3..5; no tick
  // falls beyond the data.  Degenerate and inverted ranges stay sane.
  for (const [min, max] of [[0, 10], [-3.5, 8.2], [0.5, 9.99], [100, 250], [-1, 1]]) {
    const ticks = dataTicks(min, max);
    assert.ok(ticks.length >= 3 && ticks.length <= 5,
      `tick count ${ticks.length} for [${min}, ${max}]`);
    for (const t of ticks) {
      assert.ok(t >= min - 1e-9 && t <= max + 1e-9,
        `tick ${t} outside [${min}, ${max}]`);
    }
  }
  const flat = dataTicks(5, 5);
  assert.ok(flat.length >= 1 && flat.every((t) => t >= 5 - 1e-9 && t <= 5 + 1e-9));
  const inv = dataTicks(8, 2);
  assert.ok(inv.every((t) => t >= 2 - 1e-9 && t <= 8 + 1e-9));
}

{
  // Colourbar: 5 evenly spaced stops across the range (endpoints included), and
  // the formatter gives exactly 2 decimals for every stop -- drawColourbar uses
  // fmtFixed(stop, 2) for its tick labels.
  const stops = colourbarStops(0.5, 4.5);
  assert.equal(stops.length, 5);
  near(stops[0], 0.5);
  near(stops[2], 2.5);
  near(stops[4], 4.5);
  const twoDecimals = /^\d+\.\d{2}$/;
  for (const stop of stops) {
    assert.match(fmtFixed(stop, 2), twoDecimals,
      `colourbar label ${fmtFixed(stop, 2)} is not 2 decimals`);
  }
  assert.equal(fmtFixed(3, 2), "3.00");
  assert.equal(fmtFixed(1.23456, 2), "1.23");
  assert.equal(fmtFixed(2.5, 2), "2.50");
}

{
  // shadeColor multiplies a colormap colour's RGB by the Lambert brightness
  // factor and clamps to 0..255 (surface quads stay in gamut at 0.8..1.15).
  assert.equal(shadeColor("#440154", 1), "rgb(68, 1, 84)");   // 0x44,0x01,0x54
  assert.equal(shadeColor("rgb(100, 100, 100)", 0.8), "rgb(80, 80, 80)");
  assert.equal(shadeColor("#440154", 10), "rgb(255, 10, 255)"); // channels clamp
}

console.log("charts-geom3d-ok");