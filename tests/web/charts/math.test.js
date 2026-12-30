/**
 * Node tests for the chart foundation maths (WEBAPP.md section 14).
 * Run: node tests/web/charts/math.test.js   (no dependencies, no DOM)
 *
 * Pins what section 14 promises: niceTicks returns at most 7 ticks in 1-2-5
 * steps whose ends cover the range; linear scales round-trip; bisect and
 * nearestIndex match reference scans; the percent/bps formatters produce
 * exactly "3.250" for 0.0325 and "25.0" for 0.0025; margins fit the longest
 * axis label; and the scatter grid index finds the same nearest distance as
 * a brute-force scan on 5,000 seeded points.  Importing line.js/bars.js/
 * scatter.js here also proves they load headless (no DOM at module level).
 */
import assert from "node:assert/strict";
import {
  bisect, nearestIndex, niceTicks, linearScale, tickFormatter, thinTicks,
  buildGridIndex, nearestInGrid, estimateTextWidth, layoutMargins,
  tooltipValue, formatPercent, formatBps,
} from "../../../src/yubi_web/static/js/charts/core.js";
import { formatYearMonth } from "../../../src/yubi_web/static/js/format.js";
import "../../../src/yubi_web/static/js/charts/scatter.js"; // headless import proof
import "../../../src/yubi_web/static/js/charts/line.js"; // headless import proof
import "../../../src/yubi_web/static/js/charts/bars.js"; // headless import proof
import "../../../src/yubi_web/static/js/charts/cashflow.js"; // H5a headless proof
import "../../../src/yubi_web/static/js/charts/marker.js"; // H5a headless proof

const near = (a, b, tol = 1e-9) =>
  assert.ok(Math.abs(a - b) <= tol, `${a} !~ ${b}`);

/** Deterministic PRNG (mulberry32) so every property run is reproducible. */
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

/* ------------------------------------------------------------- niceTicks */

{
  const ticks = niceTicks(0, 1, 5);
  assert.ok(ticks.length <= 7, `too many ticks: ${ticks.length}`);
  near(ticks[0], 0);
  near(ticks[ticks.length - 1], 1);
  for (let i = 1; i < ticks.length; i += 1) {
    assert.ok(ticks[i] > ticks[i - 1], "ticks not ascending");
  }
}

{
  // Ends cover the range, equal steps, <= 7 ticks -- seeded ranges.
  for (let seed = 1; seed <= 200; seed += 1) {
    const rand = mulberry32(seed);
    const scale = 10 ** (rand() * 8 - 4); // 1e-4 .. 1e4 magnitudes
    const min = (rand() * 2 - 1) * 100 * scale;
    const span = rand() * 50 * scale + 1e-6;
    const max = min + span;
    const ticks = niceTicks(min, max, 3 + Math.floor(rand() * 4));
    assert.ok(ticks.length >= 1 && ticks.length <= 7, `seed ${seed}: ${ticks.length} ticks`);
    const tol = 1e-9 * Math.max(1, Math.abs(min), Math.abs(max));
    assert.ok(ticks[0] <= min + tol, `seed ${seed}: first tick above min`);
    assert.ok(ticks[ticks.length - 1] >= max - tol, `seed ${seed}: last tick below max`);
    for (let i = 1; i < ticks.length; i += 1) {
      const d = ticks[i] - ticks[i - 1];
      assert.ok(d > 0, `seed ${seed}: not ascending`);
      if (i >= 2) near(d, ticks[i - 1] - ticks[i - 2], 1e-6 * Math.max(1, Math.abs(d)));
      // The step must be ~n x 10^k for n in {1,2,5}.  The relative tolerance
      // absorbs float drift in tick arithmetic (a difference can land an ulp
      // below a boundary like 0.01) while staying far under the ~9% gap
      // between any non-nice value and its nearest nice candidate.
      const isNice = [1, 2, 5].some((n) => {
        for (let k = -30; k <= 30; k += 1) {
          const cand = n * 10 ** k;
          if (Math.abs(d - cand) <= 0.01 * Math.abs(cand)) return true;
        }
        return false;
      });
      assert.ok(isNice, `seed ${seed}: step ${d} not 1-2-5`);
    }
  }
}

{
  const flat = niceTicks(2.5, 2.5);
  assert.equal(flat.length, 1);
  near(flat[0], 2.5);
  const reversed = niceTicks(4, 1, 5); // min > max is tolerated
  assert.ok(reversed[0] <= 1 && reversed[reversed.length - 1] >= 4);
}

/* ---------------------------------------------------------- linearScale */

{
  const scale = linearScale(0, 10, 0, 100);
  near(scale(0), 0);
  near(scale(10), 100);
  near(scale(5), 50);
  near(scale.invert(50), 5);
  near(scale.invert(0), 0);
  const inverted = linearScale(0, 1, 100, 0); // SVG y-down convention
  near(inverted(0), 100);
  near(inverted(1), 0);
  const flatDomain = linearScale(5, 5, 0, 100);
  near(flatDomain(5), 0);
  near(flatDomain(99), 0);
}

{
  for (let seed = 1; seed <= 100; seed += 1) {
    const rand = mulberry32(seed);
    const a = rand() * 100 - 50;
    const b = a + rand() * 10 + 1e-6;
    const c = rand() * 200;
    const d = c + rand() * 200 + 1e-6;
    const scale = linearScale(a, b, c, d);
    for (let k = 0; k < 5; k += 1) {
      const value = a + ((b - a) * k) / 4;
      near(scale.invert(scale(value)), value, 1e-6 * (Math.abs(value) + 1));
    }
  }
}

/* -------------------------------------------------- bisect/nearestIndex */

{
  assert.equal(bisect([], 3), 0);
  const arr = [1, 3, 5];
  assert.equal(bisect(arr, 0), 0);
  assert.equal(bisect(arr, 1), 0);
  assert.equal(bisect(arr, 2), 1);
  assert.equal(bisect(arr, 3), 1);
  assert.equal(bisect(arr, 4), 2);
  assert.equal(bisect(arr, 5), 2);
  assert.equal(bisect(arr, 6), 3);
}

{
  for (let seed = 1; seed <= 100; seed += 1) {
    const rand = mulberry32(seed);
    const sorted = [];
    let cursor = -50;
    for (let i = 0; i < 40; i += 1) {
      cursor += rand() * 3;
      sorted.push(cursor);
    }
    for (let k = 0; k < 20; k += 1) {
      const value = rand() * 80 - 30;
      let reference = sorted.length; // first index with sorted[i] >= value
      for (let i = 0; i < sorted.length; i += 1) {
        if (sorted[i] >= value) {
          reference = i;
          break;
        }
      }
      assert.equal(bisect(sorted, value), reference, `seed ${seed} value ${value}`);
    }
  }
}

{
  assert.equal(nearestIndex([], 1), -1);
  const arr = [10, 20, 30];
  assert.equal(nearestIndex(arr, 5), 0);
  assert.equal(nearestIndex(arr, 10), 0);
  assert.equal(nearestIndex(arr, 25), 1); // tie between 20 and 30 -> left
  assert.equal(nearestIndex(arr, 26), 2);
  assert.equal(nearestIndex(arr, 100), 2);
  for (let seed = 1; seed <= 100; seed += 1) {
    const rand = mulberry32(seed);
    const sorted = [];
    let cursor = -50;
    for (let i = 0; i < 40; i += 1) {
      cursor += rand() * 3;
      sorted.push(cursor);
    }
    for (let k = 0; k < 20; k += 1) {
      const value = rand() * 80 - 30;
      let best = 0;
      let bestDist = Math.abs(sorted[0] - value);
      for (let i = 1; i < sorted.length; i += 1) {
        const d = Math.abs(sorted[i] - value);
        if (d < bestDist) { // strict <: ties keep the left index
          bestDist = d;
          best = i;
        }
      }
      assert.equal(nearestIndex(sorted, value), best, `seed ${seed} value ${value}`);
    }
  }
}

/* ------------------------------------------------------------ formatters */

{
  assert.equal(formatPercent(0.0325), "3.250"); // section 14 exact label
  assert.equal(formatBps(0.0025), "25.0");      // section 14 exact label
  assert.equal(formatPercent(0), "0.000");
  assert.equal(formatBps(-0.001), "-10.0");
  assert.equal(formatPercent(0.0123, 2), "1.23");
  assert.equal(tickFormatter(0.2)(1.4), "1.4");
  assert.equal(tickFormatter(5)(3), "3");
  assert.equal(tickFormatter(0.05)(2.25), "2.25");
  assert.equal(tooltipValue(0.0325, "percent"), "3.250%");
  assert.equal(tooltipValue(0.0025, "bps"), "25.0 bp");
  assert.equal(tooltipValue(1.5), "1.5");
}

/* ------------------------------------------ margins fit the longest label */

{
  assert.equal(estimateTextWidth("", 12), 0);
  assert.ok(estimateTextWidth("-1234.567", 12) > estimateTextWidth("0", 12));
  const margins = layoutMargins(
    { x: ["0", "30"], y: ["-1234.567", "0.000"] },
    { xTitle: "Maturity (years)", yTitle: "Price", fontSize: 12 });
  assert.ok(margins.left >= estimateTextWidth("-1234.567", 12) + 12 + 6,
    `left margin ${margins.left} clips the longest y label`);
  assert.ok(margins.bottom >= 12 + 12 + 4 + 8,
    `bottom margin ${margins.bottom} cannot fit label row + x title`);
  assert.equal(margins.top, 10);
  assert.equal(margins.right, 12);
}

/* ------------------------------------ grid index vs brute-force scan */

{
  assert.equal(nearestInGrid(buildGridIndex([], 10), 1, 1), null);
  const single = [{ x: 3, y: 4, index: 0 }];
  assert.equal(nearestInGrid(buildGridIndex(single, 10), 0, 0), single[0]);
}

{
  const rand = mulberry32(20261227);
  const points = [];
  for (let i = 0; i < 5000; i += 1) {
    points.push({ x: rand() * 100, y: rand() * 100, index: i });
  }
  const index = buildGridIndex(points, 4); // 25x25 grid over [0,100)^2
  for (let q = 0; q < 300; q += 1) {
    const qx = rand() * 140 - 20; // some queries fall outside the bbox
    const qy = rand() * 140 - 20;
    const hit = nearestInGrid(index, qx, qy);
    assert.ok(hit, `query ${q} found nothing`);
    let bruteDist = Infinity;
    for (const point of points) {
      const d = (point.x - qx) ** 2 + (point.y - qy) ** 2;
      if (d < bruteDist) bruteDist = d;
    }
    const gridDist = (hit.x - qx) ** 2 + (hit.y - qy) ** 2;
    near(gridDist, bruteDist, 1e-9 * (bruteDist + 1)); // same nearest distance
  }
}

/* ------------------------------------------------------------- thinTicks */

{
  // H5a: category-label thinning -- the first label is always kept and no
  // two shown labels sit closer than minGap (edge to edge); the count can
  // never exceed the number of labels.
  const positions = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90];
  const widths = new Array(positions.length).fill(52);
  const shown = thinTicks(positions, widths, 8);
  assert.ok(shown.length > 0, "thinTicks must show at least the first label");
  assert.equal(shown[0], 0, "the first label is always kept");
  for (let a = 1; a < shown.length; a += 1) {
    const i = shown[a - 1];
    const j = shown[a];
    const gap = positions[j] - widths[j] / 2 - (positions[i] + widths[i] / 2);
    assert.ok(gap >= 8, `shown labels ${i},${j} are only ${gap}px apart`);
  }
  assert.ok(shown.length <= positions.length, "cannot show more labels than exist");
  // Roomy spacing keeps every label; an empty axis shows nothing.
  assert.deepEqual(thinTicks([0, 200, 400], [50, 50, 50], 8), [0, 1, 2]);
  assert.deepEqual(thinTicks([], [], 8), []);
}

/* ------------------------------------------------ formatYearMonth (H5a) */

{
  // Locale-free "YYYY-MM" category labels: a pure string slice, so no
  // Date/Intl parsing and no locale-dependent output can creep in.
  assert.equal(formatYearMonth("2026-12-28"), "2026-12");
  assert.equal(formatYearMonth("2027-01-15"), "2027-01");
  assert.equal(formatYearMonth("2030-12-31"), "2030-12");
}

console.log("charts-math-ok");