"""SiteKit check: build a site and run every check on its output (DESIGN.md 10).

    python -I tools\\sitekit\\sitekit.py check <project> [--no-browser] [--all-pages]

The checks: build (0 errors, 0 warnings), deny (DENY, the site's deny lists and check_style.PRIVATE in every output
file and every example output), inert (htmlscan's inert scan of every page), links (relative links and #anchors
resolve), external (http and https links have a host and no spaces, backslashes or user info; nothing is fetched),
wellformed (doctype, <html lang>, tags close in order, no repeated ids or attributes, one <h1>), style
(check_style.py on the pages that differ from the site repo's origin/HEAD copy, or every page with --all-pages) and
site (the site file's checks hook), and for a "." site (SITE site_repo ".") vendor (vendor\\sitekit\\ matches the
kit byte for byte, CRLF and LF counted equal). It prints one PASS or FAIL line per check, then RESULT. Exit codes: 0 all pass,
1 a check failed, 2 bad input (no project folder or no site.py).

`sitekit gate` runs the same checks on the site repo's HEAD tree instead of the output folder (tree=...).
"""
import html
import json
import logging
import os
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit

KIT = os.path.dirname(os.path.abspath(__file__))
if KIT not in sys.path:
    sys.path.insert(0, KIT)
sys.dont_write_bytecode = True
import sitekit  # noqa: E402  (the kit's own modules, next to this file)
import htmlscan  # noqa: E402
import examples  # noqa: E402

log = logging.getLogger("sitekit")

CHECK_STYLE = os.path.join(sitekit.TOOLS, "sitestyle", "check_style.py")
TEXT_EXT = (".html", ".htm", ".json", ".css", ".js", ".mjs", ".md", ".txt", ".csv", ".tsv", ".svg", ".xml")
NAMES = ("build", "deny", "inert", "links", "external", "wellformed", "style", "site")
SHOWN = 10


class Result:
    def __init__(self, name, ok, summary, details=(), browser=False):
        self.name, self.ok, self.summary, self.details, self.browser = name, ok, summary, list(details), browser

    def lines(self):
        out = [f"{'PASS' if self.ok else 'FAIL'} {self.name}: {self.summary}"]
        out += ["  " + d for d in self.details[:SHOWN]]
        if len(self.details) > SHOWN:
            out.append(f"  ... and {len(self.details) - SHOWN} more")
        return out


def git(repo, *args):
    """(return code, stdout bytes) of git in repo; (None, b"") when git can't run."""
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None, b""
    return r.returncode, r.stdout


def is_git_top(folder):
    rc, out = git(folder, "rev-parse", "--show-toplevel")
    if rc != 0:
        return False
    top = out.decode("utf-8", "replace").strip()
    return os.path.normcase(os.path.realpath(top)) == os.path.normcase(os.path.realpath(folder))


def tree_files(root, tracked=False):
    """Sorted site-root paths (with /) of the files under root: git's tracked files when tracked, else a walk that
    skips .git."""
    if tracked:
        rc, out = git(root, "ls-files", "-z")
        if rc != 0:
            raise FileNotFoundError(f"not a git repo: {root}")
        return sorted(p for p in out.decode("utf-8", "replace").split("\0") if p)
    files = []
    for dp, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for n in names:
            files.append(os.path.relpath(os.path.join(dp, n), root).replace(os.sep, "/"))
    return sorted(files)


def read(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read()


def run_style(paths, browser):
    """Result of check_style.py --page <file> ... on the given page files."""
    cmd = [sys.executable, "-I", CHECK_STYLE]
    for p in paths:
        cmd += ["--page", p]
    if not browser:
        cmd.append("--no-browser")
    log.info("running %s", " ".join(cmd))
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return Result("style", False, f"check_style.py could not run: {e}")
    return style_result(r.stdout, r.stderr, r.returncode, len(paths), browser)


def style_result(stdout, stderr, returncode, npages, browser):
    """Read check_style.py's report. check_style marks the browser columns NA (and still exits 0) when node or Chrome
    can't run, so a browser check counts only when every page has a PASS for o375 and o860."""
    out = stdout.splitlines()
    detail, page = [], None
    bar = "=" * 72
    for i, ln in enumerate(out):
        if 0 < i < len(out) - 1 and out[i - 1].startswith(bar) and out[i + 1].startswith(bar):
            page = ln.split()[0] if ln.split() else None   # the header between two bars: "<name>   <source>"
        elif ln.startswith("FAIL ") and returncode != 0:
            detail.append(f"{page}: {' '.join(ln.split())}")
    if returncode != 0 and not detail:
        detail = out[-5:] or stderr.strip().splitlines()[-5:]
    ok = returncode == 0
    if browser and ok and sum(bool(re.match(r"PASS\s+o(375|860)\s", ln)) for ln in out) != 2 * npages:
        ok = False
        detail = ["the browser checks did not run on every page (is node on PATH, and can it start Chrome?); "
                  "use --no-browser to run the static checks only"]
        detail += [ln for ln in out if ln.startswith("Browser notes:")]
    mode = "static and browser" if browser else "static only (--no-browser)"
    return Result("style", ok, f"{npages} page(s), {mode}", detail, browser=browser and ok)


def changed_pages(site, root, pages, all_pages):
    """The pages whose bytes differ from the site repo's origin/HEAD copy (every page when all_pages, or when the
    site repo has no origin/HEAD)."""
    if all_pages:
        return list(pages)
    repo = site.site_repo_dir
    rc, _ = git(repo, "rev-parse", "--verify", "--quiet", "origin/HEAD^{commit}")
    if rc != 0 or not is_git_top(repo):
        return list(pages)
    prefix = site.out_rel + "/" if site.in_place else ""
    out = []
    for p in pages:
        rc, old = git(repo, "show", f"origin/HEAD:{prefix}{p}")
        if rc != 0 or old != read(root, p):
            out.append(p)
    return out


def binary(full):
    """True when the file has a NUL byte in its first 8 KB (git's own test for a binary file)."""
    with open(full, "rb") as f:
        return b"\0" in f.read(8192)


def deny_check(site, root, files, repo=None):
    """targets are (page_allow and page_deny key, full path, label). repo: a "." site's whole repo, every tracked text
    file of which is public and scanned (DESIGN 16); there a page's key is its <out>-relative path and any other
    file's key is its repo-root path (data/top_mods.json)."""
    deny = sitekit.load_deny()
    private = examples.private_patterns()
    if repo is None:
        # a "." site's build output: label and key its other files by their repo-root path, as the whole-repo scan
        # below does, so skip_data and page_allow match the same paths in check and gate
        pre = site.out_rel + "/" if site.in_place else ""
        targets = [(f if f.endswith(".html") else pre + f if pre else "", os.path.join(root, *f.split("/")),
                    pre + f) for f in files if f.lower().endswith(TEXT_EXT)]
    else:
        pre = site.out_rel + "/"
        targets = [(f[len(pre):] if f.startswith(pre) and f.endswith(".html") else f,
                    os.path.join(repo, *f.split("/")), f) for f in tree_files(repo, tracked=True)]
        targets = [t for t in targets if os.path.isfile(t[1]) and not binary(t[1])]
    ex_dir = os.path.join(site.project, "examples")
    # only the set output folders (examples\<set>\ beside examples\<set>.json), not other files under examples\
    # (a tutorial's git-ignored build folders name our paths and never reach the site)
    set_dirs = []
    if os.path.isdir(ex_dir):
        set_dirs = [os.path.join(ex_dir, n[:-5]) for n in sorted(os.listdir(ex_dir))
                    if n.endswith(".json") and os.path.isdir(os.path.join(ex_dir, n[:-5]))]
    walks = [w for set_dir in set_dirs for w in os.walk(set_dir)]
    for dp, dirs, names in walks:
        dirs.sort()
        for n in sorted(names):
            if n.endswith(".txt"):
                full = os.path.join(dp, n)
                targets.append(("", full, "examples/" + os.path.relpath(full, ex_dir).replace(os.sep, "/")))
    # SITE deny skip_data: data files and data blocks whose text comes from an outside API are not scanned; every
    # other byte, the rest of each page included, still is
    skipped = [t for t in targets if sitekit.skipped_file(site, t[2])]
    targets = [t for t in targets if t not in skipped]
    details = []
    for key, full, label in targets:
        with open(full, "rb") as f:
            text = f.read().decode("utf-8", "replace")
        if full.lower().endswith((".html", ".htm")):
            text = sitekit.without_skipped_blocks(site, text)
            texts = [text, html.unescape(text)]
        else:
            texts = [text]
        terms, words = sitekit.deny_terms(site, key, deny)
        hits = sorted({h for t in texts for h in sitekit.deny_hits(t, terms, words)})
        priv = sorted({lab for lab, rx in private for t in texts if rx.search(t)})
        if hits:
            details.append(f"{label}: private terms (DENY check): {hits}")
        if priv:
            details.append(f"{label}: private names (check_style PRIVATE): {priv}")
    skip_note = f" ({len(skipped)} skipped by skip_data)" if skipped else ""
    return Result("deny", not details, f"{len(targets)} file(s) scanned{skip_note}, {len(details)} with hits", details)


def link_checks(root, pages, scans, available, kept_root):
    """(links Result, external Result)."""
    ids_cache = {p: s.ids for p, s in scans.items()}

    def ids_of(target):
        if target not in ids_cache:
            for base in (root, kept_root):
                full = os.path.join(base, *target.split("/")) if base else None
                if full and os.path.isfile(full):
                    with open(full, "rb") as f:
                        ids_cache[target] = htmlscan.scan(f.read().decode("utf-8", "replace"), target).ids
                    break
            else:
                ids_cache[target] = set()
        return ids_cache[target]

    bad, ext_bad, n_int, n_ext = [], [], 0, 0
    for p in pages:
        for line, tag, attr, url, raw in scans[p].urls:
            where = f"{p}: line {line}: <{tag} {attr}> {raw[:80]!r}"
            kind = htmlscan.url_kind(url)
            if kind in ("relative", "fragment"):
                n_int += 1
                target = htmlscan.resolve(p, url)
                if target is None:
                    bad.append(f"{where} climbs out of the site")
                    continue
                if target not in available and target + "/index.html" in available:
                    target += "/index.html"
                if target not in available:
                    bad.append(f"{where}: no file {target}")
                    continue
                frag = unquote(url.split("#", 1)[1]) if "#" in url else ""
                if frag and target.lower().endswith((".html", ".htm")) and frag not in ids_of(target):
                    bad.append(f"{where}: no id {frag!r} in {target}")
            elif kind == "external":
                n_ext += 1
                why = None
                try:
                    u = urlsplit(url)
                    u.port   # noqa: B018 - raises on a bad port
                except ValueError as e:
                    why = f"not a valid URL ({e})"
                else:
                    if re.search(r"\s", raw.strip()) or "\\" in raw:
                        why = "has a space or a backslash"
                    elif "@" in u.netloc:
                        why = "has user info"
                    elif not u.hostname:
                        why = "has no host"
                if why:
                    ext_bad.append(f"{where} {why}")
    return (Result("links", not bad, f"{n_int} internal link(s), {len(bad)} broken", bad),
            Result("external", not ext_bad, f"{n_ext} external link(s), {len(ext_bad)} malformed", ext_bad))


def site_hook(site, root):
    if "checks" not in site.hooks:
        return Result("site", True, "no checks hook")
    sys.path.insert(0, site.project)
    try:
        errs = list(site.hooks["checks"](sys.modules.get("sitekit", sitekit), root) or [])
    except Exception as e:  # noqa: BLE001 - a broken hook is a failed check, with its message
        errs = [f"the checks hook raised {type(e).__name__}: {e}"]
    finally:
        sys.path.remove(site.project)
        sitekit.forget_modules(site.project)
    return Result("site", not errs, f"checks hook: {len(errs)} error(s)", [str(e) for e in errs])


def run(project, browser=True, all_pages=False, tree=None, skip_build=False, date=None):
    """The check Results, in NAMES order, then "vendor" for a "." site. tree: check the tracked files of this git work
    tree (the gate's site repo; for a "." site its <out> folder, with the deny scan over the whole repo) instead of
    the build output. Raises FileNotFoundError for bad input."""
    site = sitekit.load_site(project)
    results = []
    if not skip_build:
        try:
            errs, warns, _, written = sitekit.build(project, date=date)
        except (sitekit.SiteError, ValueError, OSError) as e:
            errs, warns, written = [str(e)], [], []
        results.append(Result("build", not errs and not warns,
                              f"{len(written)} page(s), {len(errs)} error(s), {len(warns)} warning(s)", errs + warns))
        if errs:
            return results      # the other checks need the output
    root = tree or site.out_dir
    if tree is not None and site.in_place:
        root = os.path.join(tree, *site.out_rel.split("/"))   # only <out> is served (DESIGN 16)
    files = tree_files(root, tracked=tree is not None)
    # a "." site has no kept files: the project's other files are not served
    kept_root = (site.site_repo_dir if tree is None and not site.in_place and os.path.isdir(site.site_repo_dir)
                 else None)
    kept = []
    if kept_root:
        kept = tree_files(kept_root, tracked=True) if is_git_top(kept_root) else tree_files(kept_root)
    available = set(files) | set(kept)
    manifest = {}
    if "sitekit.json" in files:
        try:
            manifest = json.loads(read(root, "sitekit.json").decode("utf-8"))
        except ValueError:
            manifest = {}
    assets = set(manifest.get("assets", {}).values()) if isinstance(manifest.get("assets"), dict) else set()
    images = {f for f in available if f.lower().endswith(htmlscan.IMAGE_EXT)}
    pages = [f for f in files if f.lower().endswith((".html", ".htm"))]
    if tree is not None:
        # the site repo's own pages (ghsites keep entries such as examples/*.testplan.html) are link targets only:
        # the page checks run on the pages the kit built, the ones its manifest lists (A7 round 9)
        built = manifest.get("files") if isinstance(manifest.get("files"), list) else []
        pages = [p for p in pages if p in set(built)]
    if skip_build:
        # no rebuild (a "." site's gate reads its committed pages), so the build check reads them: a draft build's
        # banner means draft marks or missing pages went in (K5 round 3)
        drafts = [p for p in pages if 'class="draftbar"' in read(root, p).decode("utf-8", "replace")]
        results.append(Result("build", not drafts, f"no rebuild; {len(pages)} page(s), {len(drafts)} draft page(s)",
                              [f"{p}: a draft build; rebuild without --draft" for p in drafts]))
    scans ={p: htmlscan.scan(read(root, p).decode("utf-8", "replace"), p, assets=assets,
                              csp=manifest.get("csp"), images=images, site_url=site.cfg["url"]) for p in pages}
    results.append(deny_check(site, root, files, repo=tree if tree is not None and site.in_place else None))
    inert = [r for p in pages for r in scans[p].inert]
    if not manifest:
        inert.insert(0, "no readable sitekit.json manifest")
    elif "index.html" in pages:
        inert += facts_errors(manifest, read(root, "index.html").decode("utf-8", "replace"))
    results.append(Result("inert", not inert, f"{len(pages)} page(s), {len(inert)} problem(s)", inert))
    results += link_checks(root, pages, scans, available, kept_root)
    wf = [r for p in pages for r in scans[p].wellformed]
    results.append(Result("wellformed", not wf, f"{len(pages)} page(s), {len(wf)} problem(s)", wf))
    todo = changed_pages(site, root, pages, all_pages)
    if todo:
        results.append(run_style([os.path.join(root, *p.split("/")) for p in todo], browser))
    else:
        results.append(Result("style", True, "no changed pages", browser=browser))
    results.append(site_hook(site, root))
    if site.in_place:
        results.append(vendor_check(site))
    return results


def facts_errors(manifest, home):
    """The hub's card reads "facts" from sitekit.json, and the gate skips it, so it must say what the home page's top
    line says."""
    facts = manifest.get("facts")
    if not (isinstance(facts, dict) and set(facts) == {"game", "counts"} and isinstance(facts["game"], str)
            and isinstance(facts["counts"], list) and facts["counts"]
            and all(isinstance(c, str) for c in facts["counts"])):
        return ['sitekit.json: "facts" must hold only "game" (text) and "counts" (a list of texts); rebuild the site']
    m = re.search(r'<p class="eyebrow">(.*?)</p>', home, re.S)
    line = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
    want = " \u00b7 ".join(([f"Starfield {facts['game']}"] if facts["game"] else []) + facts["counts"]) + " \u00b7 "
    return [] if line.startswith(want) else [f'sitekit.json: "facts" ({want[:-3]}) is not how the home page\'s top line '
                                             f"starts ({line}); rebuild the site"]


# ---------------------------------------------------------------- the vendored kit of a "." site (DESIGN 16)

def lf(data):
    return data.replace(b"\r\n", b"\n")


def vendor_check(site):
    """The ninth check, for a "." site: vendor\\sitekit\\ holds exactly the kit's vendor files, each with the same bytes
    as the kit's own copy (CRLF and LF counted equal)."""
    vdir = os.path.join(site.project, sitekit.VENDOR_DIR)
    want = sitekit.vendor_files(site)
    bad = []
    for rel, full in want:
        copy = os.path.join(vdir, *rel.split("/"))
        if not os.path.isfile(copy):
            bad.append(f"{rel}: no vendored copy")
        else:
            with open(copy, "rb") as a, open(full, "rb") as b:
                if lf(a.read()) != lf(b.read()):
                    bad.append(f"{rel}: the vendored copy differs from the kit's")
    names = {rel for rel, _ in want}
    extra = [f for f in (tree_files(vdir) if os.path.isdir(vdir) else [])
             if "__pycache__" not in f.split("/") and f not in names]
    bad += [f"{f}: not a kit file" for f in extra]
    summary = f"{len(want)} kit file(s), {len(bad)} problem(s)"
    if bad:
        bad.insert(0, f"run python -I tools\\sitekit\\sitekit.py vendor {site.project}")
    return Result("vendor", not bad, summary, bad)


def vendor(project):
    """(exit code, lines): copy the kit's vendor files into <project>\\vendor\\sitekit\\ with LF line ends, after a scan
    for private words and names; remove any other file there."""
    site = sitekit.load_site(project)
    if not site.in_place:
        return 2, [f"ERROR: {site.site_py}: vendor is only for a site whose SITE site_repo is \".\" (it builds in "
                   f"CI from its own repo)"]
    files = sitekit.vendor_files(site)
    deny, private = sitekit.load_deny(), examples.private_patterns()
    terms, words = sitekit.deny_terms(site, "", deny)
    hits = []
    for rel, full in files:
        with open(full, "rb") as f:
            text = f.read().decode("utf-8", "replace")
        for n, line in enumerate(text.splitlines(), 1):
            for h in sitekit.deny_hits(line, terms, words):
                hits.append(f"FAIL: {full}: line {n}: private term {h!r} (DENY check)")
            for label, rx in private:
                if rx.search(line):
                    hits.append(f"FAIL: {full}: line {n}: private name ({label})")
    if hits:
        return 1, hits + [f"RESULT: nothing vendored: {len(hits)} private hit(s) in the kit files; reword them first"]
    vdir = os.path.join(site.project, sitekit.VENDOR_DIR)
    changed = 0
    for rel, full in files:
        with open(full, "rb") as f:
            changed += sitekit.write_if_changed(os.path.join(vdir, *rel.split("/")), lf(f.read()))
    names = {rel for rel, _ in files}
    removed = 0
    for rel in tree_files(vdir):
        if rel not in names:
            os.remove(os.path.join(vdir, *rel.split("/")))
            removed += 1
    for dp, _, _ in os.walk(vdir, topdown=False):     # bottom-up: a folder emptied above goes too
        if dp != vdir and not os.listdir(dp):
            os.rmdir(dp)
    return 0, [f"RESULT: vendored {len(files)} file(s) to {vdir} ({changed} changed, {removed} removed)"]


def cmd_vendor(a):
    try:
        rc, lines = vendor(a.project)
    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        return 2
    except sitekit.SiteError as e:
        print(f"ERROR: {e}")
        return 1
    print("\n".join(lines))
    return rc


def report(results):
    lines = [ln for r in results for ln in r.lines()]
    failed = [r.name for r in results if not r.ok]
    if failed:
        lines.append(f"RESULT: check FAILED: {', '.join(failed)} ({len(failed)} of {len(results)} checks)")
    else:
        lines.append(f"RESULT: check passed ({len(results)} checks)")
    return lines, (1 if failed else 0)


def cmd_check(a):
    try:
        results = run(a.project, browser=not a.no_browser, all_pages=a.all_pages)
    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        return 2
    except sitekit.SiteError as e:
        print(f"FAIL build: {e}")
        print("RESULT: check FAILED: build")
        return 1
    lines, rc = report(results)
    print("\n".join(lines))
    return rc
