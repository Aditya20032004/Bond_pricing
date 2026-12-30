/**
 * Pure 3D geometry for the canvas renderers (WEBAPP.md section 14, PHASE H3).
 * No DOM access lives here -- node runs this module directly and
 * tests/web/charts/geom3d.test.js pins every exported behaviour.
 *
 * Convention: right-handed coordinates with Y as up; the camera sits on the
 * +Z axis at `distance` and looks at the origin.  rotatePoint applies yaw
 * around Y first, then pitch around X.  Screen x grows right and screen y
 * grows down (viewport convention), so positive world Y projects upward.
 *
 * defaultCameraDistance picks the distance so the padded bounding sphere of
 * the unit cube fits the vertical field of view at ANY rotation: the projected
 * radius is bounded by focal * r / (distance - r) = (viewport height / 2) /
 * CUBE_PAD, hence createProjection assumes a landscape viewport (the focal
 * length derives from height).  CUBE_PAD also leaves room for tick labels.
 */

/** Default orientation and field of view in degrees (phase H3 pins these). */
export const DEFAULT_YAW_DEG = -35;
export const DEFAULT_PITCH_DEG = 25;
export const DEFAULT_FOV_DEG = 45;

/** Unit-cube geometry: half-diagonal, plus padding for axes and labels. */
export const CUBE_RADIUS = Math.sqrt(3) / 2;
export const CUBE_PAD = 1.08;

/** Sequential colormap, approximate viridis -- data colours, not theme (9 stops). */
export const COLORMAP = [
  "#440154", "#482878", "#3e4a89", "#31688e", "#26828e",
  "#1f9e89", "#35b779", "#6ece58", "#fde725",
];

export function degToRad(degrees) {
  return degrees * Math.PI / 180;
}

/** Colormap position t: exact stops stay hex, in-between blends are rgb(). */
export function colormapColor(t) {
  const clamped = Math.min(1, Math.max(0, Number.isFinite(t) ? t : 0));
  const pos = clamped * (COLORMAP.length - 1);
  const i = Math.min(COLORMAP.length - 2, Math.floor(pos));
  const f = pos - i;
  if (f === 0) return COLORMAP[i];
  if (f === 1) return COLORMAP[i + 1];
  const from = COLORMAP[i];
  const to = COLORMAP[i + 1];
  const mix = (start) => {
    const a = parseInt(from.slice(start, start + 2), 16);
    const b = parseInt(to.slice(start, start + 2), 16);
    return Math.round(a + (b - a) * f);
  };
  return `rgb(${mix(1)}, ${mix(3)}, ${mix(5)})`;
}

/** Yaw around Y (up), then pitch around X.  Reference rotation, node-tested. */
export function rotatePoint(x, y, z, yawRad, pitchRad) {
  const cosYaw = Math.cos(yawRad);
  const sinYaw = Math.sin(yawRad);
  const x1 = x * cosYaw + z * sinYaw;
  const z1 = -x * sinYaw + z * cosYaw;
  const cosPitch = Math.cos(pitchRad);
  const sinPitch = Math.sin(pitchRad);
  return [x1, y * cosPitch - z1 * sinPitch, y * sinPitch + z1 * cosPitch];
}

/** Mean of [x, y, z] triples; empty input gives the origin. */
export function average3(triples) {
  if (triples.length === 0) return [0, 0, 0];
  let x = 0;
  let y = 0;
  let z = 0;
  for (const t of triples) { x += t[0]; y += t[1]; z += t[2]; }
  return [x / triples.length, y / triples.length, z / triples.length];
}

/** The 8 unit-cube corners; index bits: 4 = +X, 2 = +Y, 1 = +Z. */
export function unitCubeCorners() {
  const corners = [];
  for (let i = 0; i < 8; i += 1) {
    corners.push([(i & 4) ? 0.5 : -0.5, (i & 2) ? 0.5 : -0.5, (i & 1) ? 0.5 : -0.5]);
  }
  return corners;
}

/** The 12 cube edges as corner-index pairs; each corner has degree 3. */
export const CUBE_EDGES = [
  [0, 4], [1, 5], [2, 6], [3, 7], // along X
  [0, 2], [1, 3], [4, 6], [5, 7], // along Y
  [0, 1], [2, 3], [4, 5], [6, 7], // along Z
];

/** Distance so the padded bounding sphere fits the vertical fov at any yaw/pitch. */
export function defaultCameraDistance(fovDeg = DEFAULT_FOV_DEG, pad = CUBE_PAD) {
  return CUBE_RADIUS * (1 + 1 / Math.tan(degToRad(fovDeg) / 2)) * pad;
}

/**
 * Projection factory.  project([x, y, z]) -> {x, y, depth} in screen pixels;
 * depth grows away from the camera (the painter's-algorithm key).  Options:
 * width, height, yawDeg, pitchDeg, fovDeg, distance, originX, originY.
 */
export function createProjection(options = {}) {
  const width = options.width;
  const height = options.height;
  const fovDeg = options.fovDeg === undefined ? DEFAULT_FOV_DEG : options.fovDeg;
  const yawRad = degToRad(options.yawDeg === undefined ? DEFAULT_YAW_DEG : options.yawDeg);
  const pitchRad = degToRad(options.pitchDeg === undefined ? DEFAULT_PITCH_DEG : options.pitchDeg);
  const distance = options.distance === undefined ? defaultCameraDistance(fovDeg) : options.distance;
  const focal = (height / 2) / Math.tan(degToRad(fovDeg) / 2);
  const originX = options.originX === undefined ? width / 2 : options.originX;
  const originY = options.originY === undefined ? height / 2 : options.originY;
  return {
    width, height, distance, focal, originX, originY,
    project(point) {
      const [rx, ry, rz] = rotatePoint(point[0], point[1], point[2], yawRad, pitchRad);
      const depth = distance - rz;
      const scale = focal / depth;
      return { x: originX + rx * scale, y: originY - ry * scale, depth };
    },
  };
}

/** Min/max over finite numbers only; empty input gives the 0..0 range. */
export function valueRange(values) {
  let min = Infinity;
  let max = -Infinity;
  for (const v of values) {
    if (!Number.isFinite(v)) continue;
    if (v < min) min = v;
    if (v > max) max = v;
  }
  return min === Infinity ? { min: 0, max: 0 } : { min, max };
}

/** Normalise onto the unit-cube faces: min -> 0, max -> 1.  Degenerate or
 *  inverted spans land on the centre (0.5); out-of-range values clamp. */
export function normalizeValue(value, min, max) {
  const span = max - min;
  if (!(span > 0)) return 0.5;
  return Math.min(1, Math.max(0, (value - min) / span));
}

/** Painter's order: a NEW array sorted far-to-near by the depth key. */
export function sortBackToFront(items) {
  return items.slice().sort((a, b) => b.depth - a.depth);
}

/** Nearest projected item to (px, py) within maxDist pixels, else null.
 *  Ties keep the first item (strict <); equals a brute-force scan. */
export function nearestProjectedPoint(items, px, py, maxDist = Infinity) {
  let best = null;
  let bestDist = maxDist * maxDist;
  for (const item of items) {
    const dx = item.x - px;
    const dy = item.y - py;
    const dist = dx * dx + dy * dy;
    if (dist < bestDist) { bestDist = dist; best = item; }
  }
  return best;
}

/* --------------------------------------------- H5b: fit, labels, ticks ---- */

/**
 * Fit projected 2D points into the canvas region left after subtracting
 * `margins` ({left, right, top, bottom}); the right margin is reserved for the
 * colourbar and its labels.  Pure: the caller supplies the 8 cube corners
 * projected at the current rotation and zoom 1.  Returns `{scale, offsetX,
 * offsetY}` to apply as `x' = p.x * scale + offsetX`.  The scaled bounding box
 * is centred inside the margins and never larger than them, so every corner
 * lands inside `[left, width - right] x [top, height - bottom]` at any
 * rotation -- the box is never clipped.
 */
export function fitView(points2d, width, height, margins = {}) {
  const left = margins.left ?? 0;
  const right = margins.right ?? 0;
  const top = margins.top ?? 0;
  const bottom = margins.bottom ?? 0;
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const p of points2d) {
    if (!Number.isFinite(p.x) || !Number.isFinite(p.y)) continue;
    if (p.x < minX) minX = p.x;
    if (p.x > maxX) maxX = p.x;
    if (p.y < minY) minY = p.y;
    if (p.y > maxY) maxY = p.y;
  }
  const availW = Math.max(1, width - left - right);
  const availH = Math.max(1, height - top - bottom);
  const bboxW = maxX - minX;
  const bboxH = maxY - minY;
  let scale = 1;
  if (bboxW > 0 && bboxH > 0) scale = Math.min(availW / bboxW, availH / bboxH);
  const offsetX = left + (availW - bboxW * scale) / 2 - minX * scale;
  const offsetY = top + (availH - bboxH * scale) / 2 - minY * scale;
  return { scale, offsetX, offsetY };
}

/** True when two `{x, y, width, height}` rectangles properly overlap. */
function rectsOverlap(a, b) {
  return a.x < b.x + b.width && b.x < a.x + a.width
      && a.y < b.y + b.height && b.y < a.y + a.height;
}

/**
 * Greedy label placement (H5b).  `labels` are `{text, x, y, priority, align?}`
 * anchors; `measure(label)` returns `{width, height}` (the caller supplies it so
 * this stays DOM-free).  Labels are placed in priority order (axis titles first,
 * then ticks); any label whose rectangle would overlap one already placed is
 * dropped.  Returns the kept labels, each carrying its final `.rect`, so no two
 * drawn labels overlap.
 */
export function placeLabels(labels, measure) {
  const ordered = labels.slice().sort((a, b) => (a.priority ?? 0) - (b.priority ?? 0));
  const placed = [];
  const kept = [];
  for (const label of ordered) {
    const { width, height } = measure(label);
    const align = label.align ?? "center";
    const x = align === "center" ? label.x - width / 2 : align === "right" ? label.x - width : label.x;
    const rect = { x, y: label.y - height / 2, width, height };
    if (placed.some((rect2) => rectsOverlap(rect2, rect))) continue;
    placed.push(rect);
    kept.push({ ...label, rect });
  }
  return kept;
}

/**
 * Nice axis ticks for one box edge (H5b): multiples of a 1/2/5 x 10^k step,
 * clamped inside `[min, max]` so no tick falls beyond the data, and between 3
 * and 5 of them.  The finest step that lands in the 3-5 band is used; an even
 * split is the fallback for degenerate ranges.  Pure.
 */
export function dataTicks(min, max, target = 4) {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [min];
  if (max < min) [min, max] = [max, min];
  const span = max - min;
  if (!(span > 0)) return [min];
  for (let k = -6; k <= 8; k += 1) {
    for (const n of [1, 2, 5]) {
      const step = n * Math.pow(10, k);
      const first = Math.ceil(min / step) * step;
      const last = Math.floor(max / step) * step;
      const count = Math.round((last - first) / step) + 1;
      if (count >= 3 && count <= 5) {
        const ticks = [];
        for (let t = first, i = 0; i < count; i += 1, t += step) ticks.push(t);
        return ticks;
      }
    }
  }
  const ticks = [];
  for (let i = 0; i <= target; i += 1) ticks.push(min + (span * i) / target);
  return ticks;
}

/** `count` evenly spaced stops across `[min, max]`, endpoints included. Pure. */
export function colourbarStops(min, max, count = 5) {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [0];
  const n = Math.max(2, Math.round(count));
  if (max < min) [min, max] = [max, min];
  const span = max - min;
  const stops = [];
  for (let i = 0; i < n; i += 1) stops.push(min + (span * i) / (n - 1));
  return stops;
}

/**
 * Multiply a colormap colour's RGB channels by `factor` (Lambert brightness).
 * Accepts the hex or rgb() strings colormapColor returns; clamps to 0..255.
 */
export function shadeColor(color, factor) {
  let r;
  let g;
  let b;
  if (color.startsWith("#")) {
    r = parseInt(color.slice(1, 3), 16);
    g = parseInt(color.slice(3, 5), 16);
    b = parseInt(color.slice(5, 7), 16);
  } else {
    const parts = color.replace(/[^0-9,.]/g, "").split(",");
    r = Number(parts[0]);
    g = Number(parts[1]);
    b = Number(parts[2]);
  }
  const clamp = (v) => Math.max(0, Math.min(255, Math.round(v * factor)));
  return `rgb(${clamp(r)}, ${clamp(g)}, ${clamp(b)})`;
}