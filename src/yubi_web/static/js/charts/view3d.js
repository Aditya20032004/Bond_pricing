/**
 * Shared 3D view engine for the canvas renderers (WEBAPP.md section 14, PHASE H3).
 * Owns everything common to surface3d.js and scatter3d.js: card/canvas DOM,
 * camera state (yaw/pitch/zoom), pointer-drag rotation with pointer capture,
 * wheel zoom, double-click reset, arrow/+/-/0 keyboard control, the hover
 * tooltip and click-pinned readout, Reset view / Auto-rotate buttons (auto-
 * rotate off by default, disabled under reduced motion), dirty-flag rAF
 * redraws (no permanent loop) and HiDPI scaling.  Colours come from CSS
 * variables via readThemeColors(); the tooltip positions through CSSOM only.
 *
 * create3dView(container, spec, options) -> handle
 *   spec = { title, desc, xLabel?, yLabel?, zLabel?, xFormat?, yFormat?,
 *            zFormat?, onPointClick?, hoverText? }  formats: "percent" | "bps" |
 *            omitted.  hoverText(data) returns the tooltip line for a hovered
 *            vertex; when absent the default x/y/z readout is used (H5b).
 *   options.draw(frame) -- frame = { ctx, colors, width, height, dpr, zoom,
 *     projection }; the chart sets frame.hitItems = [{x, y, id, data}, ...]
 *     (id stable across draws) for hover/pin lookups and ring markers.
 *   options.margins -- {left, right, top, bottom} px reserved around the box; the
 *     right margin holds the colourbar (H5b fit).  options.reserveRightPx is the
 *     fallback right margin when margins is omitted.
 *   handle = { canvas, controls, legend, readout, requestRender, setAutoRotate,
 *              update(next), destroy() }.
 */
import { readThemeColors, onThemeChange, showTooltip, hideTooltip, observeSize, prefersReducedMotion, tooltipValue } from "./core.js";
import { el, fmtFixed } from "../format.js";
import { DEFAULT_YAW_DEG, DEFAULT_PITCH_DEG, DEFAULT_FOV_DEG, defaultCameraDistance, createProjection, nearestProjectedPoint, fitView, unitCubeCorners } from "./geom3d.js";

const HOVER_RADIUS_PX = 20;
const ZOOM_MIN = 0.3;
const ZOOM_MAX = 2.5;
const PITCH_LIMIT_DEG = 89;

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

export function create3dView(container, spec, options = {}) {
  let current = spec;
  let yawDeg = DEFAULT_YAW_DEG;
  let pitchDeg = DEFAULT_PITCH_DEG;
  let zoom = 1;
  let autoRotate = false;
  let hoverId = -1;
  let pinId = -1;
  let drag = null;
  let dirty = false;
  let rafId = 0;
  let autoId = 0;
  let hitItems = []; // items of the most recent draw -- hover/pin lookups

  const card = el("div", { class: "chart-card" });
  const heading = el("h3", { class: "chart-title" }, spec.title);
  const descEl = el("p", { class: "chart-desc" }, "");
  const controls = el("div", { class: "chart-controls" });
  const resetBtn = el("button", { class: "chart-control", type: "button" }, "Reset view");
  const autoBtn = el("button", { class: "chart-control", type: "button" }, "Auto-rotate");
  // H5b: toggle buttons carry aria-pressed; the active state is drawn via CSS on
  // [aria-pressed="true"].  Reset view is a momentary action, so it stays false.
  resetBtn.setAttribute("aria-pressed", "false");
  autoBtn.setAttribute("aria-pressed", "false");
  controls.append(resetBtn, autoBtn);
  const plot = el("div", { class: "chart-plot" });
  const canvas = el("canvas", { class: "chart-canvas", tabindex: "0", role: "img" });
  const legend = el("div", { class: "chart-legend" });
  const readout = el("div", { class: "chart-readout", "aria-live": "polite" });
  plot.append(canvas);
  card.append(heading, descEl, controls, plot, legend, readout);
  container.replaceChildren(card);
  const ctx = canvas.getContext("2d");

  /** Coalesce redraws: at most one rAF per change -- never a permanent loop. */
  function requestRender() {
    if (dirty) return;
    dirty = true;
    rafId = requestAnimationFrame(frame);
  }

  /** Hover text: a chart-supplied hoverText(spec.data) wins, else the x/y/z readout. */
  function tooltipText(item) {
    const data = item.data;
    if (typeof current.hoverText === "function") return current.hoverText(data);
    // H5b hover: named formats render through tooltipValue (percent / bps); a bare
    // numeric axis (years to maturity, price) shows two decimals.
    const fmt = (value, format) =>
      (format === "percent" || format === "bps") ? tooltipValue(value, format) : fmtFixed(value, 2);
    return `${current.xLabel || "x"}: ${fmt(data.x, current.xFormat)} · `
         + `${current.yLabel || "y"}: ${fmt(data.y, current.yFormat)} · `
         + `${current.zLabel || "z"}: ${fmt(data.z, current.zFormat)}`;
  }

  function setPin(id, event) {
    pinId = id;
    const item = id >= 0 ? hitItems.find((it) => it.id === id) : null;
    readout.textContent = item ? `Pinned: ${tooltipText(item)}` : "";
    if (item && event && typeof current.onPointClick === "function") current.onPointClick(item.data, event);
    requestRender();
  }

  function resetView() {
    yawDeg = DEFAULT_YAW_DEG;
    pitchDeg = DEFAULT_PITCH_DEG;
    zoom = 1;
    hoverId = -1;
    hideTooltip();
    setPin(-1); // also re-renders
  }

  function autoTick() {
    if (!autoRotate) return;
    yawDeg += 0.25; // degrees per frame -- a gentle orbit
    requestRender();
    autoId = requestAnimationFrame(autoTick);
  }

  function setAutoRotate(on) {
    autoRotate = Boolean(on) && !prefersReducedMotion();
    autoBtn.setAttribute("aria-pressed", String(autoRotate));
    if (autoId) { cancelAnimationFrame(autoId); autoId = 0; }
    if (autoRotate) autoTick();
  }

  /** One redraw: HiDPI canvas, chart draw, then hover/pin rings by stable id. */
  function frame() {
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(Math.round(rect.width), 320);
    const height = Math.max(Math.round(rect.height), 240);
    const dpr = window.devicePixelRatio || 1;
    const bw = Math.round(width * dpr);
    const bh = Math.round(height * dpr);
    if (canvas.width !== bw || canvas.height !== bh) { canvas.width = bw; canvas.height = bh; }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    // H5b fit: project the 8 cube corners at the current rotation and zoom 1, fit
    // them inside the margins (the right margin holds the colourbar + labels), then
    // apply the scale/offset to the rendered projection.  The fitted centre is pure
    // margin maths, so the perspective zoom magnifies around it; at zoom 1 the box
    // fills the margins exactly and is never clipped at any rotation.  Recomputed
    // every frame, which covers resize and the end of a rotation (and every frame
    // while Auto-rotate spins).
    const margins = options.margins
      || { left: 14, right: options.reserveRightPx || 14, top: 14, bottom: 20 };
    const centreX = margins.left + (width - margins.left - margins.right) / 2;
    const centreY = margins.top + (height - margins.top - margins.bottom) / 2;
    const ref = createProjection({
      width, height, yawDeg, pitchDeg,
      distance: defaultCameraDistance(DEFAULT_FOV_DEG),
      originX: centreX,
      originY: centreY,
    });
    const fit = fitView(unitCubeCorners().map((c) => ref.project(c)), width, height, margins);
    const projection = createProjection({
      width, height, yawDeg, pitchDeg,
      distance: defaultCameraDistance(DEFAULT_FOV_DEG) / zoom,
      originX: centreX,
      originY: centreY,
    });
    const rawProject = projection.project;
    projection.project = (point) => {
      const p = rawProject(point);
      return { x: p.x * fit.scale + fit.offsetX, y: p.y * fit.scale + fit.offsetY, depth: p.depth };
    };
    const f = { ctx, colors: readThemeColors(), width, height, dpr, zoom, projection };
    options.draw(f);
    hitItems = Array.isArray(f.hitItems) ? f.hitItems : [];
    // Rings resolve fresh each frame, so they stick to their points while the
    // camera moves (ids are stable across draws; hidden items simply vanish).
    const ring = (id, radius, color) => {
      const item = id >= 0 ? hitItems.find((it) => it.id === id) : null;
      if (!item) return;
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(item.x, item.y, radius, 0, 2 * Math.PI);
      ctx.stroke();
    };
    ring(pinId, 6, f.colors["--chart-1"]);
    if (hoverId !== pinId) ring(hoverId, 5, f.colors["--chart-axis"]);
  }

  canvas.addEventListener("pointerdown", (event) => {
    canvas.setPointerCapture(event.pointerId);
    setAutoRotate(false); // dragging pauses the orbit
    hideTooltip();
    drag = { x: event.clientX, y: event.clientY, yaw: yawDeg, pitch: pitchDeg, moved: 0 };
  });

  canvas.addEventListener("pointermove", (event) => {
    if (drag) {
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      drag.moved = Math.max(drag.moved, Math.hypot(dx, dy));
      yawDeg = drag.yaw - dx * 0.4;
      pitchDeg = clamp(drag.pitch + dy * 0.3, -PITCH_LIMIT_DEG, PITCH_LIMIT_DEG);
      requestRender();
      return;
    }
    const rect = canvas.getBoundingClientRect();
    const hit = nearestProjectedPoint(hitItems, event.clientX - rect.left, event.clientY - rect.top, HOVER_RADIUS_PX);
    hoverId = hit ? hit.id : -1;
    if (hit) showTooltip(tooltipText(hit), event.clientX, event.clientY);
    else hideTooltip();
    requestRender();
  });

  canvas.addEventListener("pointerup", (event) => {
    if (!drag) return;
    const moved = drag.moved;
    drag = null;
    if (moved > 4) return; // a drag, not a click
    if (hoverId < 0) { setPin(-1); return; }
    setPin(pinId === hoverId ? -1 : hoverId, event); // click pins / unpins
  });

  canvas.addEventListener("pointerleave", () => {
    if (drag) return;
    hoverId = -1;
    hideTooltip();
    requestRender();
  });

  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    zoom = clamp(zoom * Math.exp(-event.deltaY * 0.0012), ZOOM_MIN, ZOOM_MAX);
    requestRender();
  }, { passive: false });

  canvas.addEventListener("dblclick", () => resetView());

  canvas.addEventListener("keydown", (event) => {
    const step = 6;
    if (event.key === "ArrowLeft") yawDeg -= step;
    else if (event.key === "ArrowRight") yawDeg += step;
    else if (event.key === "ArrowUp") pitchDeg = clamp(pitchDeg + step, -PITCH_LIMIT_DEG, PITCH_LIMIT_DEG);
    else if (event.key === "ArrowDown") pitchDeg = clamp(pitchDeg - step, -PITCH_LIMIT_DEG, PITCH_LIMIT_DEG);
    else if (event.key === "+" || event.key === "=") zoom = clamp(zoom * 1.15, ZOOM_MIN, ZOOM_MAX);
    else if (event.key === "-" || event.key === "_") zoom = clamp(zoom / 1.15, ZOOM_MIN, ZOOM_MAX);
    else if (event.key === "0") resetView();
    else if (event.key === "Escape") { hoverId = -1; hideTooltip(); setPin(-1); return; }
    else return;
    event.preventDefault();
    requestRender();
  });

  autoBtn.addEventListener("click", () => setAutoRotate(!autoRotate));
  resetBtn.addEventListener("click", () => { setAutoRotate(false); resetView(); });

  function renderAll() {
    heading.textContent = current.title;
    descEl.textContent = `${current.desc} Drag rotates, the wheel zooms, double-click resets. `
      + "Arrow keys rotate, plus and minus zoom, 0 resets, Escape clears the pin.";
    canvas.setAttribute("aria-label", current.title);
    autoBtn.disabled = prefersReducedMotion(); // section 14: reduced motion
    requestRender();
  }
  renderAll();

  const unobserve = observeSize(plot, () => requestRender());
  const unbindTheme = onThemeChange(() => requestRender());

  return {
    canvas, controls, legend, readout, requestRender, setAutoRotate,
    update(next) {
      current = next;
      hoverId = -1;
      hideTooltip();
      setPin(-1); // the camera angles are kept across data updates
      renderAll();
    },
    destroy() {
      cancelAnimationFrame(rafId);
      cancelAnimationFrame(autoId);
      unobserve();
      unbindTheme();
      hideTooltip();
      card.remove();
    },
  };
}