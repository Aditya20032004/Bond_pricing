/**
 * Shared selection state (WEBAPP.md section 11, PHASE F2): in-memory only --
 * no localStorage, no cookies, nothing persisted across reloads (section 5).
 *
 * Holds two things every view reads from:
 *   - the selected bond: the full spec object exactly as it came from the API
 *     (including settlement_date and yield), plus the row's priced fields;
 *   - the corpus source {n, seed, amortizing_share}: set by the Batch view's
 *     "Generate corpus" so every bond picker browses the same corpus.
 *
 * setBond() emits the "bond-selected" event; setCorpusSource() emits
 * "corpus-source-changed" so pickers reload against the new corpus.  The
 * module never touches the DOM at load or in the setters, so node can import
 * it for the static-contract test (tests/web/test_static.py).
 */

/** event name -> Set of handlers; a plain Map keeps the module node-safe. */
const listeners = new Map();

/** Subscribe to an event; returns an unsubscribe function. */
export function on(eventName, handler) {
  if (!listeners.has(eventName)) listeners.set(eventName, new Set());
  listeners.get(eventName).add(handler);
  return () => listeners.get(eventName).delete(handler);
}

/** Call every handler of an event with the detail (copy: safe to mutate). */
export function emit(eventName, detail) {
  const handlers = listeners.get(eventName);
  if (!handlers) return;
  for (const handler of [...handlers]) handler(detail);
}

let selectedBond = null;
let corpusSource = { n: 1000, seed: 12345, amortizing_share: 0.0 };

/** The selected bond (full spec object), or null when nothing is selected. */
export function getBond() {
  return selectedBond;
}

/** Store the selected bond and emit "bond-selected" with it. */
export function setBond(bond) {
  selectedBond = bond;
  emit("bond-selected", bond);
}

/** The corpus source {n, seed, amortizing_share} (section 11 defaults). */
export function getCorpusSource() {
  return corpusSource;
}

/** Store the corpus source (missing or non-finite fields fall back to the
 *  section 11 defaults) and emit "corpus-source-changed" so pickers reload. */
export function setCorpusSource(source) {
  const src = source || {}; // null/undefined -> every field falls back
  const n = Number(src.n);
  const seed = Number(src.seed);
  const share = Number(src.amortizing_share);
  corpusSource = {
    n: Number.isFinite(n) ? n : 1000,
    seed: Number.isFinite(seed) ? seed : 12345,
    amortizing_share: Number.isFinite(share) ? share : 0.0,
  };
  emit("corpus-source-changed", corpusSource);
}