#!/usr/bin/env python3
"""Documentation-set checker for yubi-challenge (standard library only).

Usage: python tools/check_docs.py [--strict]   (--strict adds image checks)
Reports ``path:line: message`` per problem and exits 1 if any are found.
The check_* functions are importable so tests/test_docs.py can run them
against broken fixtures. Check numbers follow docs/DOCS_SPEC.md section 7.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Section 2 required files and prose word limits (code fences / tables excluded).
LIMITS = {
    "README.md": 1200, "docs/README.md": 400, "docs/ARCHITECTURE.md": 2500,
    "docs/FEATURES.md": 2500, "docs/CLI.md": 2500, "docs/API.md": 2500,
    "docs/DATA_FORMATS.md": 2000, "docs/WEB_UI.md": 2000, "docs/VALIDATION.md": 2000,
    "docs/BENCHMARKS.md": 1500, "docs/EXTENDING.md": 2000, "docs/OPERATIONS.md": 2000,
    "docs/DEVELOPMENT.md": 1500, "docs/LIMITS.md": 1200, "docs/SCREENSHOTS.md": 1500,
    "SUBMISSION.md": 800,
}
SECTION2 = [p for p in LIMITS if p != "SUBMISSION.md"]
NAV_EXEMPT = {"SCREENSHOTS.md", "CONVENTIONS.md", "FINDINGS.md", "WEBAPP.md", "DOCS_SPEC.md"}
STRING_EXEMPT = {"docs/DOCS_SPEC.md", "AI_AUDIT_LOG.md"}
ALLOWED_LANGS = {"bash", "python", "json", "csv", "text", "mermaid", "makefile",
                 "dockerfile", "yaml", "javascript", "html", "toml"}
FORBIDDEN = ["/home/", "projject", "TODO", "TBD", "FIXME", "coming soon", "lorem"]
STALE = ["13 invariants", "numpy fast path", "no benchmark", "quantlib-python"]
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
PNG_SIG = b"\x89PNG\r\n\x1a\n"
MAX_IMAGE_BYTES = 800 * 1024
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
LINK_RE = re.compile(r"(!?)\[([^\]]*)\]\(([^)]*)\)")
HEAD_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
EXTERNAL_RE = re.compile(r"^[a-zA-Z][\w+.-]*:")


def slugify(text):
    s = re.sub(r"[^\w\- ]", "", text.strip().lower())
    return s.replace(" ", "-")


def is_external(t):
    return bool(EXTERNAL_RE.match(t)) or t.startswith("//")


def is_image_target(t):
    return t.lower().endswith(IMAGE_EXT)


def parse_file(relpath, root=ROOT):
    abs_path = os.path.join(root, relpath)
    with open(abs_path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    headings, links, images, fences = [], [], [], []
    slug_counts, in_fence, open_fence, prose_words = {}, False, None, 0
    for i, line in enumerate(lines, 1):
        fm = FENCE_RE.match(line)
        if fm:
            if not in_fence:
                in_fence = True
                open_fence = {"lang": fm.group(2).strip(), "start": i, "closed": False}
                fences.append(open_fence)
            else:
                in_fence = False
                if open_fence:
                    open_fence["closed"] = True
                    open_fence = None
            continue
        if in_fence:
            continue
        stripped = line.strip()
        if stripped and not stripped.startswith("|"):
            prose_words += len(line.split())
        hm = HEAD_RE.match(line)
        if hm:
            slug = slugify(hm.group(2).strip())
            n = slug_counts.get(slug, 0)
            slug_counts[slug] = n + 1
            headings.append({"line": i, "text": hm.group(2).strip(),
                             "slug": f"{slug}-{n}" if n else slug})
            continue
        for lm in LINK_RE.finditer(line):
            target = re.sub(r'\s+"[^"]*"$', "", lm.group(3).strip()).strip()
            entry = {"line": i, "target": target, "alt": lm.group(2)}
            (images if lm.group(1) == "!" else links).append(entry)
    return {"relpath": relpath, "abs": abs_path, "dir": os.path.dirname(abs_path),
            "lines": lines, "headings": headings, "links": links, "images": images,
            "fences": fences, "prose_words": prose_words}


def collect(root=ROOT, relpaths=None):
    if relpaths is None:
        relpaths = ["README.md", "SUBMISSION.md"]
        d = os.path.join(root, "docs")
        if os.path.isdir(d):
            relpaths += [f"docs/{n}" for n in sorted(os.listdir(d)) if n.endswith(".md")]
    return {rp: parse_file(rp, root) for rp in relpaths
            if os.path.isfile(os.path.join(root, rp))}


def resolve(entry, target, root):
    pathpart = target.partition("#")[0]
    if not pathpart or is_external(target):
        return None
    return os.path.relpath(os.path.normpath(os.path.join(entry["dir"], pathpart)), root)


def check_links(files, root=ROOT):
    problems = []
    slugs = {rp: {h["slug"] for h in f["headings"]} for rp, f in files.items()}
    for rp, f in files.items():
        for lk in f["links"]:
            target = lk["target"]
            if not target or is_external(target):
                continue
            pathpart, _, anchor = target.partition("#")
            if is_image_target(pathpart):
                continue  # image existence is check 8 (strict only)
            if pathpart:
                resolved = resolve(f, target, root)
                if resolved is None or not os.path.isfile(os.path.join(root, resolved)):
                    problems.append((rp, lk["line"], f"link target does not exist: {target}"))
                elif anchor and resolved in slugs and anchor not in slugs[resolved]:
                    problems.append((rp, lk["line"], f"anchor #{anchor} not found in {resolved}"))
            elif anchor and anchor not in slugs.get(rp, set()):
                problems.append((rp, lk["line"], f"anchor #{anchor} not found in {rp}"))
    return problems


def check_required(files, root=ROOT):
    problems = []
    for rp, limit in LIMITS.items():
        if rp not in files:
            problems.append((rp, 0, "required file is missing"))
        elif files[rp]["prose_words"] > limit:
            problems.append((rp, 0, f"word limit exceeded: {files[rp]['prose_words']} > {limit}"))
    return problems


def check_nav(files, root=ROOT):
    problems = []
    for rp, f in files.items():
        if rp.startswith("docs/") and os.path.basename(rp) not in NAV_EXEMPT:
            if not any("[Back to README](../README.md)" in ln for ln in f["lines"][:12]):
                problems.append((rp, 0, "missing navigation line"))
    index = files.get("docs/README.md")
    linked = {resolve(index, lk["target"], root) for lk in index["links"]} if index else set()
    for rp in SECTION2:
        if rp not in linked:
            problems.append(("docs/README.md", 0, f"documentation index does not link {rp}"))
    graph = {rp: {resolve(f, lk["target"], root) for lk in f["links"]}
             & set(files) for rp, f in files.items()}
    dist, queue = {"README.md": 0}, ["README.md"]
    while queue:
        cur = queue.pop(0)
        for nxt in graph.get(cur, ()):
            if nxt not in dist:
                dist[nxt] = dist[cur] + 1
                queue.append(nxt)
    for rp in files:
        if dist.get(rp, 99) > 2:
            problems.append(("README.md", 0, f"{rp} is not reachable from README.md within two clicks"))
    return problems


def check_fences(files, root=ROOT):
    problems = []
    for rp, f in files.items():
        for fc in f["fences"]:
            if not fc["closed"]:
                problems.append((rp, fc["start"], "unclosed code fence"))
            lang = (fc["lang"].split() or [""])[0].lower()
            if lang not in ALLOWED_LANGS:
                problems.append((rp, fc["start"], f"code fence language not allowed: {fc['lang'] or '(none)'}"))
    return problems


def check_strings(files, root=ROOT):
    problems = []
    for rp, f in files.items():
        if rp in STRING_EXEMPT:
            continue
        for i, line in enumerate(f["lines"], 1):
            low = line.lower()
            for phrase in FORBIDDEN:
                if (phrase in line) if phrase == "/home/" else (phrase.lower() in low):
                    problems.append((rp, i, f"forbidden string: {phrase}"))
            for phrase in STALE:
                if phrase.lower() in low:
                    problems.append((rp, i, f"stale phrase: {phrase}"))
    return problems


def check_external(files, root=ROOT):
    offenders = [(rp, lk["line"], lk["target"]) for rp, f in files.items()
                 for lk in f["links"] + f["images"] if is_external(lk["target"])]
    problems = []
    if len(offenders) > 5:
        problems.append(("(set)", 0, f"external link count {len(offenders)} exceeds 5"))
        for rp, line, target in offenders[5:]:
            problems.append((rp, line, f"excess external link: {target}"))
    return problems


def check_images(files, root=ROOT):
    problems, warnings, referenced = [], [], set()
    for rp, f in files.items():
        for im in f["images"]:
            src = im["target"]
            if not src or is_external(src):
                continue
            ap = os.path.normpath(os.path.join(f["dir"], src))
            referenced.add(os.path.relpath(ap, root))
            if not os.path.isfile(ap):
                problems.append((rp, im["line"], f"image missing: {src}"))
                continue
            if not im["alt"].strip():
                problems.append((rp, im["line"], f"image has no alt text: {src}"))
            with open(ap, "rb") as fh:
                head = fh.read(24)
            if head[:8] != PNG_SIG:
                problems.append((rp, im["line"], f"not a PNG file: {src}"))
                continue
            width = int.from_bytes(head[16:20], "big")
            if not 1000 <= width <= 2000:
                problems.append((rp, im["line"], f"image width {width} outside 1000-2000 px: {src}"))
            size = os.path.getsize(ap)
            if size > MAX_IMAGE_BYTES:
                problems.append((rp, im["line"], f"image over 800 KB ({size} bytes): {src}"))
    d = os.path.join(root, "docs", "images")
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            rel = os.path.normpath(os.path.join("docs", "images", name))
            if name.lower().endswith(".png") and rel not in referenced:
                warnings.append((rel, 0, "unreferenced image in docs/images/"))
    return problems, warnings


def run_checks(files, root=ROOT, strict=False):
    problems = (check_links(files, root) + check_required(files, root) + check_nav(files, root)
                + check_fences(files, root) + check_strings(files, root) + check_external(files, root))
    warnings = []
    if strict:
        p, w = check_images(files, root)
        problems += p
        warnings += w
    return problems, warnings


def main(argv):
    strict = "--strict" in argv
    files = collect(ROOT)
    problems, warnings = run_checks(files, ROOT, strict=strict)
    for rp, line, msg in warnings:
        print(f"{rp}:{line}: WARNING {msg}")
    for rp, line, msg in sorted(problems):
        print(f"{rp}:{line}: {msg}")
    print(f"\n{len(problems)} problem(s)" + (" [strict]" if strict else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
