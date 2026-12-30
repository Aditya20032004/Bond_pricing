/**
 * App shell (WEBAPP.md section 6): loads /api/meta once, initialises the
 * eight views (Pricer, Yield solver, Schedule, Batch, Curves, Data ingest,
 * Benchmarks, About), and wires the tab navigation.  Views own their forms
 * and API calls; the shell only switches visibility -- keyboard-operable
 * buttons with aria-selected state.
 */
import { getJSON } from "./api.js";
import { mountBondPicker } from "./bond-picker.js";
import * as pricer from "./pricer.js";
import * as yieldView from "./yield.js";
import * as scheduleView from "./schedule.js";
import * as batchView from "./batch.js";
import * as curvesView from "./curves.js";
import * as ingestView from "./ingest.js";
import * as benchView from "./bench.js";
import * as aboutView from "./about.js";

const VIEW_IDS = {
  pricer: "view-pricer",
  yield: "view-yield",
  schedule: "view-schedule",
  batch: "view-batch",
  curves: "view-curves",
  ingest: "view-ingest",
  bench: "view-bench",
  about: "view-about",
};

function activate(name) {
  for (const [key, id] of Object.entries(VIEW_IDS)) {
    document.getElementById(id).hidden = key !== name;
  }
  for (const button of document.querySelectorAll("nav[role='tablist'] button")) {
    button.setAttribute("aria-selected", String(button.dataset.view === name));
  }
}

async function boot() {
  const meta = await getJSON("/api/meta");
  pricer.init(meta);
  yieldView.init(meta);
  scheduleView.init(meta);
  batchView.init();
  curvesView.init(meta);
  ingestView.init();
  benchView.init();
  aboutView.init(meta);
  // F2 (WEBAPP.md section 11): shared bond selection -- a picker atop each
  // bond view; selecting a bond fills that view's form via state.js.
  mountBondPicker(document.getElementById("picker-pricer"), document.getElementById("pr-form"));
  mountBondPicker(document.getElementById("picker-yield"), document.getElementById("yd-form"));
  mountBondPicker(document.getElementById("picker-schedule"), document.getElementById("sc-form"));
  mountBondPicker(document.getElementById("picker-curves"), document.getElementById("cv-form"));
  for (const button of document.querySelectorAll("nav[role='tablist'] button")) {
    button.addEventListener("click", () => activate(button.dataset.view));
  }
  activate("pricer");
}

boot();