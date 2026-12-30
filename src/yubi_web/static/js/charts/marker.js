/**
 * Current-yield/price marker for the price-yield chart (WEBAPP.md section 6,
 * H5a): a circle at the bond's point on the curve, dashed guide lines down
 * to the x axis and across to the y axis, and a "yield x%, price y" label.
 * Percent/decimals come from format.js (§3 display formatters); colours are
 * CSS classes only (§5); all DOM work happens inside functions (§14).
 */
import { svgEl } from "./core.js";
import { formatPercent, fmtFixed } from "../format.js";

/**
 * Draw the marker into `svg`.  scaleX/scaleY map data coordinates to plot
 * pixels; margins/plotWidth/height describe the plot in px (bounds derived
 * here).  The label flips to the left of the point near the right edge so it
 * stays inside the svg.  Marker values are echoed API numbers -- formatting
 * is display-only and never recomputes anything (§0 rule 6).
 */
export function drawCurrentMarker(svg, marker, scaleX, scaleY, margins, plotWidth, height) {
  const bounds = {
    left: margins.left, right: margins.left + plotWidth,
    top: margins.top, bottom: height - margins.bottom,
  };
  const cx = scaleX(marker.x);
  const cy = scaleY(marker.y);
  svg.appendChild(svgEl("line", {
    class: "chart-guide-dashed", x1: cx, y1: cy, x2: cx, y2: bounds.bottom,
  }));
  svg.appendChild(svgEl("line", {
    class: "chart-guide-dashed", x1: bounds.left, y1: cy, x2: cx, y2: cy,
  }));
  svg.appendChild(svgEl("circle", {
    class: "chart-marker chart-series-1", cx, cy, r: 4,
  }));
  const onLeftHalf = cx < (bounds.left + bounds.right) / 2;
  const label = svgEl("text", {
    class: "chart-axis-tick chart-marker-label",
    x: onLeftHalf ? cx + 8 : cx - 8,
    y: Math.max(cy - 8, bounds.top + 12),
    "text-anchor": onLeftHalf ? "start" : "end",
  });
  label.textContent = `yield ${formatPercent(marker.x, 2)}%, price ${fmtFixed(marker.y, 6)}`;
  svg.appendChild(label);
}