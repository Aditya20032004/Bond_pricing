/**
 * Shared drawing chrome for the 3D charts (WEBAPP.md section 14, PHASE H5b).
 * surface3d.js and scatter3d.js both call these so the fit/label/colourbar rules
 * are identical.  Canvas-side only (the pure maths lives in geom3d.js); text
 * colours come from theme variables via readThemeColors, never the colormap.
 */
import { COLORMAP, colourbarStops, dataTicks, placeLabels } from "./geom3d.js";
import { tooltipValue } from "./core.js";
import { fmtFixed } from "../format.js";

const TICK_OFFSET_PX = 10;   // tick labels sit this far outward from the edge
const TITLE_OFFSET_PX = 20;  // axis titles sit further out, at the edge midpoint
const LABEL_HEIGHT_PX = 13;
const BAR_WIDTH_PX = 12;
const COLOURBAR_STOPS = 5;

/**
 * Draw axis tick labels and titles.  `axes` is a list of
 * `{range, format, at, mid, title, tickAlign, titleAlign}` where `at(t)` and
 * `mid` are unit-cube coordinates (three elements) on/around the edge for that
 * axis.  Tick values come from dataTicks (nice, inside the data range); every
 * label is offset outward from the box centre, then placeLabels drops any label
 * that would overlap one already placed -- so no two drawn labels overlap.
 */
export function drawAxisLabels(ctx, colors, projection, axes) {
  ctx.font = "11px system-ui, sans-serif";
  ctx.fillStyle = colors["--chart-axis"];
  ctx.textBaseline = "middle";
  const centre = projection.project([0, 0, 0]);
  const outward = (p) => {
    const dx = p.x - centre.x;
    const dy = p.y - centre.y;
    const len = Math.hypot(dx, dy) || 1;
    return { x: dx / len, y: dy / len };
  };
  const labels = [];
  for (const axis of axes) {
    for (const tick of dataTicks(axis.range.min, axis.range.max)) {
      const p = projection.project(axis.at(tick));
      const dir = outward(p);
      labels.push({
        text: tooltipValue(tick, axis.format),
        x: p.x + dir.x * TICK_OFFSET_PX,
        y: p.y + dir.y * TICK_OFFSET_PX,
        align: axis.tickAlign ?? "center",
        priority: 1,
      });
    }
    if (axis.title) {
      const p = projection.project(axis.mid);
      const dir = outward(p);
      labels.push({
        text: axis.title,
        x: p.x + dir.x * TITLE_OFFSET_PX,
        y: p.y + dir.y * TITLE_OFFSET_PX,
        align: axis.titleAlign ?? "center",
        priority: 0,
      });
    }
  }
  const measure = (label) => ({ width: ctx.measureText(label.text).width, height: LABEL_HEIGHT_PX });
  for (const label of placeLabels(labels, measure)) {
    ctx.textAlign = label.align;
    ctx.fillText(label.text, label.x, label.y);
  }
}

/**
 * Draw the continuous colourbar inside the right margin: a fixed-width viridis
 * gradient (max at the top, min at the bottom) with COLOURBAR_STOPS evenly spaced
 * tick labels formatted to 2 decimals.  Label text uses the theme axis colour,
 * never a colormap colour, and stays inside the canvas (right-aligned beside the
 * bar, within the reserved right margin).
 */
export function drawColourbar(ctx, colors, { min, max, width, height }) {
  const barX = width - 4 - BAR_WIDTH_PX;
  const barTop = Math.round(height * 0.14);
  const barBottom = height - Math.round(height * 0.18);
  const gradient = ctx.createLinearGradient(0, barTop, 0, barBottom);
  for (let i = COLORMAP.length - 1; i >= 0; i -= 1) {
    gradient.addColorStop((COLORMAP.length - 1 - i) / (COLORMAP.length - 1), COLORMAP[i]);
  }
  ctx.fillStyle = gradient;
  ctx.fillRect(barX, barTop, BAR_WIDTH_PX, barBottom - barTop);
  ctx.strokeStyle = colors["--chart-grid"];
  ctx.lineWidth = 1;
  ctx.strokeRect(barX + 0.5, barTop + 0.5, BAR_WIDTH_PX - 1, barBottom - barTop - 1);

  ctx.font = "10px system-ui, sans-serif";
  ctx.fillStyle = colors["--chart-axis"]; // theme variable, never the colormap
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  const span = max - min;
  for (const stop of colourbarStops(min, max, COLOURBAR_STOPS)) {
    const frac = span > 0 ? (max - stop) / span : 0; // max at top, min at bottom
    const y = barTop + frac * (barBottom - barTop);
    ctx.fillText(fmtFixed(stop, 2), barX - 5, y);
  }
}