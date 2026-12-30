/**
 * Shared bond picker (WEBAPP.md section 11, PHASE F2): a reusable component
 * mounted at the top of the Pricer, Yield solver, Schedule and Curves views.
 *
 * It shows the selected bond's id and a one-line summary, pages through
 * POST /api/corpus-bonds (5 bonds per page -- owner request after F2, which
 * had 100: previous/next plus a "go to index" number input -- 0-based bond
 * index, same semantics as the endpoint's offset), and a per-row "Use"
 * action sets the selected bond in
 * state.js.  Every mounted view fills its form from that spec on the
 * "bond-selected" event and leaves every field editable.
 *
 * Constraints honoured here: textContent/el() only (section 5, no innerHTML),
 * no ids are created (the container/form arrive as elements from main.js),
 * theme variables only so light and dark both work, and the corpus source is
 * read from state.js so the pickers browse the same corpus the Batch view
 * generated.  Reloads on "corpus-source-changed" keep that true.
 */
import { postJSON } from "./api.js";
import { getBond, getCorpusSource, on, setBond } from "./state.js";
import { clearChildren, el, fmt, formatPercent } from "./format.js";

const PAGE_SIZE = 5; // owner request (after F2's 100): 5 bonds per page in the picker

/** One-line summary of a bond row: face · coupon · frequency · day count ·
 *  issue -> maturity.  H4 display rule (§14): the coupon shows as percent
 *  with 4 decimals -- display only, the spec the picker sends stays exact. */
function summarize(bond) {
  const coupon = Number.isFinite(Number(bond.coupon_rate))
    ? `${formatPercent(bond.coupon_rate, 4)}%`
    : fmt(bond.coupon_rate);
  return `${fmt(bond.face)} face · ${coupon} coupon · ` +
         `${fmt(bond.frequency)}/yr · ${fmt(bond.day_count)} · ` +
         `${fmt(bond.issue_date)} → ${fmt(bond.maturity_date)}`;
}

/** Mount a picker into `container` and wire it to the form in `form`. */
export function mountBondPicker(container, form) {
  let page = 0;          // 0-based page index
  let total = null;      // corpus total, known after the first load
  let loading = false;

  const current = el("p", { class: "picker-current" });
  const status = el("p", { class: "error", role: "alert" });
  const pager = el("div", { class: "pager" });
  const prevBtn = el("button", { type: "button" }, "Previous");
  const nextBtn = el("button", { type: "button" }, "Next");
  const pageInfo = el("span");
  const jumpInput = el("input", {
    type: "number", min: "0", step: "1", class: "picker-jump",
    "aria-label": "Go to index (0-based bond index)",
  });
  const jumpBtn = el("button", { type: "button" }, "Go to index");
  const rowsBox = el("div", { class: "picker-rows" });

  pager.appendChild(prevBtn);
  pager.appendChild(pageInfo);
  pager.appendChild(nextBtn);
  pager.appendChild(jumpInput);
  pager.appendChild(jumpBtn);
  container.appendChild(current);
  container.appendChild(pager);
  container.appendChild(status);
  container.appendChild(rowsBox);

  function renderCurrent() {
    const bond = getBond();
    current.textContent = bond
      ? `Selected: ${fmt(bond.id)} — ${summarize(bond)}`
      : "No bond selected — pick one below.";
  }

  /** Fill the view's form from a spec; fields without a spec value keep
   *  their current content, and every field stays editable (F2 decision). */
  function fillForm(spec) {
    if (!form || !spec) return;
    for (const control of form.elements) {
      const name = control.name;
      if (!name || !Object.hasOwn(spec, name)) continue;
      const value = spec[name];
      if (value === null || value === undefined) continue;
      if (control.type === "checkbox") {
        control.checked = Boolean(value);
        continue;
      }
      if (control.tagName === "SELECT") {
        // Registry-driven options: only set values the select offers.
        for (const option of control.options) {
          if (option.value === String(value)) {
            control.value = option.value;
            break;
          }
        }
        continue;
      }
      control.value = String(value);
    }
  }

  function renderRows(rows) {
    for (const row of rows) {
      const summary = el("span", { class: "picker-summary" },
        `${fmt(row.id)} — ${summarize(row)}`);
      const use = el("button", { type: "button" }, "Use");
      use.disabled = row.status !== "ok"; // only priced rows can be selected
      use.addEventListener("click", () => setBond(row));
      const rowDiv = el("div", { class: "picker-row" });
      rowDiv.appendChild(summary);
      rowDiv.appendChild(use);
      rowsBox.appendChild(rowDiv);
    }
  }

  function renderPager() {
    const known = total ?? 0;
    const pages = Math.max(Math.ceil(known / PAGE_SIZE), 1);
    prevBtn.disabled = page === 0 || loading;
    nextBtn.disabled = (page + 1) * PAGE_SIZE >= known || loading;
    pageInfo.textContent = total === null
      ? "—"
      : `Page ${page + 1} of ${pages} · ${fmt(total)} bonds`;
  }

  async function loadPage() {
    if (loading) return;
    loading = true;
    status.textContent = "";
    try {
      const source = getCorpusSource(); // section 11: the stored corpus source
      const data = await postJSON("/api/corpus-bonds", {
        n: source.n,
        seed: source.seed,
        amortizing_share: source.amortizing_share,
        offset: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      });
      total = data.total;
      clearChildren(rowsBox);
      renderRows(data.rows || []);
    } catch (error) {
      status.textContent = error.message ?? "request failed"; // verbatim (section 6)
    } finally {
      loading = false;
      renderPager();
    }
  }

  prevBtn.addEventListener("click", () => {
    if (!loading && page > 0) {
      page -= 1;
      loadPage();
    }
  });
  nextBtn.addEventListener("click", () => {
    if (!loading && (page + 1) * PAGE_SIZE < (total ?? 0)) {
      page += 1;
      loadPage();
    }
  });
  jumpBtn.addEventListener("click", () => {
    if (loading) return;
    const raw = jumpInput.value.trim();
    const index = Number(raw);
    if (raw === "" || !Number.isInteger(index) || index < 0) {
      status.textContent = "enter a bond index (0-based whole number)";
      return;
    }
    const lastIndex = Math.max((total ?? 1) - 1, 0);
    page = Math.floor(Math.min(index, lastIndex) / PAGE_SIZE);
    loadPage();
  });

  on("bond-selected", (bond) => {
    renderCurrent();
    fillForm(bond);
  });
  on("corpus-source-changed", () => {
    page = 0;
    loadPage();
  });

  renderCurrent();
  renderPager();
  loadPage();
}