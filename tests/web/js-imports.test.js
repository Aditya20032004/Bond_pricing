/**
 * H4 import contract (node, no test framework): no file under static/js may
 * import a named binding that its module does not export.  Regex-scans every
 * `import { a, b as c } from "./x.js"` statement, resolves the target
 * relative to the importer, and checks it against the target's export list
 * (export function/const/let/var/class NAME and export { A, B }).
 *
 * Runs under plain node (exit 0 clean, exit 1 with a printed violation list);
 * tests/web/test_static.py wraps it and skips when node is absent.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname, resolve, relative } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = fileURLToPath(new URL(".", import.meta.url)); // tests/web/
const STATIC_JS = resolve(HERE, "../../src/yubi_web/static/js");

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else if (entry.endsWith(".js")) out.push(full);
  }
  return out;
}

const EXPORT_DECL_RE = /export\s+(?:async\s+function|function|const|let|var|class)\s+([A-Za-z_$][\w$]*)/g;
const EXPORT_LIST_RE = /export\s*\{([^}]*)\}/g;
const IMPORT_RE = /import\s*\{([^}]*)\}\s*from\s*"(\.[^"]+)"/g;

function exportsOf(file) {
  const src = readFileSync(file, "utf8");
  const names = new Set();
  for (const m of src.matchAll(EXPORT_DECL_RE)) names.add(m[1]);
  for (const m of src.matchAll(EXPORT_LIST_RE)) {
    for (const part of m[1].split(",")) {
      // "B as C" exports the local name B; strip any alias after "as".
      const name = part.trim().split(/\s+as\s+/)[0].trim();
      if (name) names.add(name);
    }
  }
  return names;
}

let violations = 0;
let checked = 0;
for (const file of walk(STATIC_JS)) {
  const src = readFileSync(file, "utf8");
  for (const m of src.matchAll(IMPORT_RE)) {
    const spec = m[2];
    const target = resolve(dirname(file), spec);
    let exports;
    try {
      exports = exportsOf(target);
    } catch {
      console.error(`${relative(HERE, file)}: cannot read import target ${spec}`);
      violations += 1;
      continue;
    }
    for (const part of m[1].split(",")) {
      const name = part.trim().split(/\s+as\s+/)[0].trim();
      if (!name) continue;
      checked += 1;
      if (!exports.has(name)) {
        console.error(`${relative(HERE, file)}: imports { ${name} } from ${spec}, but that module does not export it`);
        violations += 1;
      }
    }
  }
}

if (violations > 0) {
  console.error(`js-imports: ${violations} violation(s) across ${checked} checked imports`);
  process.exit(1);
}
console.log(`js-imports-ok (${checked} named imports checked)`);