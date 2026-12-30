/**
 * Batch view (WEBAPP.md sections 6.4 and 11): paste a JSON array of CLI batch
 * item specs -> POST /api/batch, or generate a corpus with n and seed ->
 * POST /api/corpus-run, whose bond table pages through POST /api/corpus-bonds
 * (section 11: stateless, only the requested page is priced).
 *
 * Renders the summary (count, failures, SHA-256), the self-check results, a
 * table paged at 50 rows per page -- columns id, type, face, coupon,
 * frequency, day count, issue, maturity, settlement, yield, dirty, clean,
 * accrued, status -- with a "Use" button per row that sets the shared selected
 * bond in state.js, and the failed rows listed separately with their reasons.
 * Page controls show "rows a-b of total".  The corpus source {n, seed,
 * amortizing_share} is stored in state.js so the bond pickers browse the same
 * corpus.  The table scrolls horizontally inside .table-wrap (a container
 * class -- no inline styles).
 *
 * JSON.parse of the pasted text is format conversion only -- every number
 * displayed passes through format.fmt exactly as the API returned it; no
 * financial math happens here (section 0 rule 6).
 */
import { postJSON } from "./api.js";
import { buildTable, clearChildren, el, fmt, formatPercent, kvRows } from "./format.js";
import { getCorpusSource, setBond, setCorpusSource } from "./state.js";

const PAGE_SIZE = 50; // section 6.4: 50 rows per page

// F2 column order for the bond table (last column holds the Use button).
const ROW_HEADERS = ["Id", "Type", "Face", "Coupon", "Frequency", "Day count",
  "Issue", "Maturity", "Settlement", "Yield", "Dirty", "Clean", "Accrued",
  "Status", ""];
const NUMERIC_COLUMNS = new Set([2, 3, 4, 9, 10, 11, 12]);
// H4 display rule (§14): rate columns render as percent with 4 decimals --
// display only; row.spec keeps full precision for the picker/forms.
const RATE_COLUMNS = new Set([3, 9]); // Coupon, Yield

let lastPayload = null;
let batchRows = [];      // /api/batch response rows (client-side paging)
let batchItems = null;   // pasted input items, merged in for display fields
let settleOverride = ""; // settlement override the rows were priced with
let yieldOverride = null;
let page = 0;            // batch-mode page index
let corpusHolder = null; // bond-table holder for corpus mode
let corpusOffset = 0;    // server-side paging state (/api/corpus-bonds)
let corpusTotal = 0;
let corpusLoading = false;

export function init() {
  document.getElementById("bt-form").addEventListener("submit", onBatch);
  document.getElementById("bt-corpus").addEventListener("click", onCorpus);
  document.getElementById("bt-copy").addEventListener("click", onCopy);
}

function showError(message) {
  // Server error message verbatim, next to the form (section 6).
  document.getElementById("bt-error").textContent = message;
}

async function onBatch(event) {
  event.preventDefault();
  showError("");
  const button = document.getElementById("bt-run");
  button.disabled = true; // section 6: buttons disabled while pending
  try {
    const text = document.getElementById("bt-json").value.trim();
    if (!text) throw new Error("paste a JSON array of bond specs first");
    const bonds = JSON.parse(text); // format conversion only
    if (!Array.isArray(bonds)) throw new Error("the pasted JSON must be an array of bond specs");
    const body = { bonds };
    const settle = document.getElementById("bt-settle").value;
    if (settle) body.settlement = settle;
    const y = document.getElementById("bt-yield").value;
    if (y !== "") body.yield = Number(y);
    batchItems = bonds;
    settleOverride = settle || "";
    yieldOverride = y === "" ? null : Number(y);
    lastPayload = await postJSON("/api/batch", body);
    renderBatch(lastPayload);
  } catch (error) {
    showError(error.message ?? "request failed");
  } finally {
    button.disabled = false;
  }
}

async function onCorpus() {
  showError("");
  const button = document.getElementById("bt-corpus");
  button.disabled = true;
  try {
    const n = parseInt(document.getElementById("bt-n").value, 10);
    const seed = parseInt(document.getElementById("bt-seed").value, 10);
    const data = await postJSON("/api/corpus-run", { n, seed });
    lastPayload = data;
    // Section 11: store the corpus source so every picker uses the same corpus.
    // amortizing_share is 0.0 because /api/corpus-run generates with
    // corpus.generate(n, seed), whose amortizing_share default is 0.0 -- and
    // share 0.0 skips the RNG draw entirely (corpus.py), so the pickers'
    // /api/corpus-bonds requests with this source regenerate exactly the
    // corpus that was run.
    setCorpusSource({ n, seed, amortizing_share: 0.0 });
    renderCorpus(data);
    await fetchCorpusPage(0);
  } catch (error) {
    showError(error.message ?? "request failed");
  } finally {
    button.disabled = false;
  }
}

function renderBatch(data) {
  batchRows = data.rows;
  page = 0;
  corpusHolder = null; // batch mode: no corpus table
  const out = document.getElementById("bt-out");
  clearChildren(out);
  out.appendChild(el("h3", {}, "Summary"));
  out.appendChild(kvRows([
    ["Count", data.summary.count],
    ["Failures", data.summary.failures],
    ["Output SHA-256", data.summary.sha256], // run.py canonical serialization
  ]));
  const failures = batchRows.filter((row) => row.status !== "ok");
  if (failures.length > 0) {
    out.appendChild(el("h3", {}, "Failures"));
    out.appendChild(batchFailureList(failures));
  }
  out.appendChild(el("h3", {}, "Rows"));
  const holder = el("div"); // pager re-renders this holder; no ids needed
  out.appendChild(holder);
  renderBatchPage(holder);
}

function batchFailureList(failures) {
  const list = el("ul", { class: "fail-list" });
  for (const row of failures) {
    const label = row.id === null || row.id === undefined ? "" : ` (${fmt(row.id)})`;
    list.appendChild(el("li", {}, `Row ${fmt(row.index)}${label}: ${fmt(row.error)}`));
  }
  return list;
}

// One table row: display cells + the full spec the Use button selects.
// Display fields the response row lacks (type, frequency, day count, issue)
// come from the pasted item; "type" shows the item's instrument type or, for
// rows without one, its amortization scheme -- never computed here.
function batchDisplayRow(item, responseRow) {
  const base = item !== null && typeof item === "object" && !Array.isArray(item) ? item : {};
  const merged = { ...base, ...responseRow };
  // The spec the row was actually priced with: item + the form's overrides
  // (routes_batch applies them via args; setting the spec keys reproduces it).
  const spec = { ...base };
  if (settleOverride) spec.settlement_date = settleOverride;
  if (yieldOverride !== null) spec.yield = yieldOverride;
  return {
    cells: [merged.id, merged.type ?? merged.amortization, merged.face,
      merged.coupon_rate, merged.frequency, merged.day_count, merged.issue_date,
      merged.maturity_date, merged.settlement ?? merged.settlement_date,
      merged.yield, merged.dirty, merged.clean, merged.accrued, responseRow.status],
    status: responseRow.status,
    spec,
  };
}

function renderBatchPage(holder) {
  const pages = Math.max(Math.ceil(batchRows.length / PAGE_SIZE), 1);
  const start = page * PAGE_SIZE;
  const slice = batchRows.slice(start, start + PAGE_SIZE);
  const display = slice.map((row, i) =>
    batchDisplayRow(batchItems ? batchItems[start + i] : null, row));
  holder.replaceChildren(bondTable(display), rangePager({
    shown: slice.length,
    start,
    total: batchRows.length,
    pages,
    page,
    prevDisabled: page === 0,
    nextDisabled: page >= pages - 1,
    onPrev: () => { page -= 1; renderBatchPage(holder); },
    onNext: () => { page += 1; renderBatchPage(holder); },
  }));
}

function renderCorpus(data) {
  const out = document.getElementById("bt-out");
  clearChildren(out);
  out.appendChild(el("h3", {}, "Corpus run"));
  out.appendChild(kvRows([
    ["n", data.n],
    ["Seed", data.seed],
    ["Output SHA-256", data.sha256],
    ["All checks passed", data.all_passed],
  ]));
  out.appendChild(buildTable(
    "run.py self-check results",
    ["Check", "Passed", "Failure count"],
    data.self_checks.map((entry) => [entry.name, entry.passed, entry.failure_count]),
    new Set([2]),
  ));
  const failing = data.self_checks.filter((entry) => entry.failures.length > 0);
  if (failing.length > 0) {
    out.appendChild(el("h3", {}, "Check failures"));
    const list = el("ul", { class: "fail-list" });
    for (const entry of failing) {
      for (const failure of entry.failures) {
        const [bondId, check, detail] = failure;
        list.appendChild(el("li", {}, `${fmt(entry.name)} — ${fmt(bondId)}: ${fmt(check)} (${fmt(detail)})`));
      }
    }
    out.appendChild(list);
  }
  out.appendChild(el("h3", {}, "Bonds"));
  corpusHolder = el("div"); // fetchCorpusPage renders table + pager into it
  out.appendChild(corpusHolder);
}

async function fetchCorpusPage(offset) {
  if (corpusLoading || !corpusHolder) return;
  corpusLoading = true;
  const source = getCorpusSource(); // section 11: the stored corpus source
  try {
    const data = await postJSON("/api/corpus-bonds", {
      n: source.n,
      seed: source.seed,
      amortizing_share: source.amortizing_share,
      offset,
      limit: PAGE_SIZE,
    });
    corpusOffset = data.offset;
    corpusTotal = data.total;
    renderCorpusPage(data.rows || []);
  } catch (error) {
    showError(error.message ?? "request failed");
  } finally {
    corpusLoading = false;
  }
}

// Corpus rows are self-contained (section 11 row format incl. settlement_date
// and yield); the Use button selects the row object as the full spec.
function corpusDisplayRow(row, position) {
  return {
    cells: [row.id, row.type ?? row.amortization, row.face, row.coupon_rate,
      row.frequency, row.day_count, row.issue_date, row.maturity_date,
      row.settlement_date, row.yield, row.dirty, row.clean, row.accrued,
      row.status],
    status: row.status,
    spec: row,
    position,
  };
}

function renderCorpusPage(rows) {
  const start = corpusOffset;
  const shown = rows.length;
  const end = Math.min(start + shown, corpusTotal);
  const pages = Math.max(Math.ceil(corpusTotal / PAGE_SIZE), 1);
  const display = rows.map((row, i) => corpusDisplayRow(row, start + i));
  clearChildren(corpusHolder);
  corpusHolder.appendChild(bondTable(display));
  const failed = display.filter((row) => row.status !== "ok");
  if (failed.length > 0) {
    // Failed rows are listed separately with their reasons (section 11:
    // status "failed" + reason).  Only the fetched page is known here.
    corpusHolder.appendChild(el("h3", {}, "Failed rows on this page"));
    const list = el("ul", { class: "fail-list" });
    for (const row of failed) {
      const label = row.spec.id === null || row.spec.id === undefined
        ? "" : ` (${fmt(row.spec.id)})`;
      list.appendChild(el("li", {}, `Row ${fmt(row.position + 1)}${label}: ${fmt(row.spec.reason)}`));
    }
    corpusHolder.appendChild(list);
  }
  corpusHolder.appendChild(rangePager({
    shown,
    start,
    total: corpusTotal,
    pages,
    page: Math.floor(start / PAGE_SIZE),
    prevDisabled: start === 0,
    nextDisabled: end >= corpusTotal,
    onPrev: () => fetchCorpusPage(Math.max(start - PAGE_SIZE, 0)),
    onNext: () => fetchCorpusPage(start + PAGE_SIZE),
  }));
}

// The 14-column bond table + a Use button per row.  Built with el()/textContent
// only; wrapped in .table-wrap so it scrolls horizontally on narrow screens
// (container class -- no inline styles, section 5).
function bondTable(displayRows) {
  const table = el("table", { class: "data" });
  table.appendChild(el("caption", {}, `Bond rows, ${PAGE_SIZE} per page`));
  const headRow = el("tr");
  ROW_HEADERS.forEach((header, index) => {
    headRow.appendChild(el("th", { class: NUMERIC_COLUMNS.has(index) ? "num" : "" }, header));
  });
  table.appendChild(el("thead", {}, headRow));
  const body = el("tbody");
  for (const row of displayRows) {
    const tr = el("tr");
    row.cells.forEach((cell, index) => {
      const rate = RATE_COLUMNS.has(index) && Number.isFinite(Number(cell));
      tr.appendChild(el("td", { class: NUMERIC_COLUMNS.has(index) ? "num" : "" },
        rate ? `${formatPercent(cell, 4)}%` : fmt(cell))); // display only (§14)
    });
    const action = el("td");
    const use = el("button", { type: "button", class: "use" }, "Use");
    use.disabled = row.status !== "ok"; // only priced rows can be selected
    use.addEventListener("click", () => setBond(row.spec));
    action.appendChild(use);
    tr.appendChild(action);
    body.appendChild(tr);
  }
  table.appendChild(body);
  const wrap = el("div", { class: "table-wrap" });
  wrap.appendChild(table);
  return wrap;
}

// Page controls shared by both modes: "rows a-b of total" + Previous/Next.
function rangePager({ shown, start, total, pages, page, prevDisabled, nextDisabled, onPrev, onNext }) {
  const pager = el("div", { class: "pager" });
  const prev = el("button", { type: "button" }, "Previous");
  prev.disabled = prevDisabled;
  prev.addEventListener("click", onPrev);
  const next = el("button", { type: "button" }, "Next");
  next.disabled = nextDisabled;
  next.addEventListener("click", onNext);
  const first = total === 0 ? 0 : start + 1;
  const last = total === 0 ? 0 : start + shown;
  pager.appendChild(prev);
  pager.appendChild(el("span", {}, `rows ${fmt(first)}-${fmt(last)} of ${fmt(total)}`));
  pager.appendChild(el("span", {}, `Page ${page + 1} of ${pages}`));
  pager.appendChild(next);
  return pager;
}

function onCopy() {
  if (!lastPayload) return;
  const text = JSON.stringify(lastPayload, null, 2);
  if (navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {});
}