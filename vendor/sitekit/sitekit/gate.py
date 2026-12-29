"""SiteKit gate and approve (DESIGN.md 7 to 9).

    python -I tools\\sitekit\\sitekit.py gate <project> [--no-browser] [--receipt-dir DIR]
    python -I tools\\sitekit\\sitekit.py approve <project> --head <commit> [--dir DIR]

gate classifies the commits a push of the site repo would send (origin/HEAD..HEAD) as CONTENT-ONLY (exit 0: page
text, docs, images and the site's data files changed, the kit fingerprint is unchanged and approved, every changed
page is inert and every check passes) or CODE (exit 1, with every reason). The checks run on every push; a failed
check, a missing .nojekyll or uncommitted changes print as FIX lines, which reviews can't clear (ghsites stops on
them). When it is CONTENT-ONLY and the browser
checks ran, it writes a content-gate receipt that review_receipt.py check accepts in place of the two reviews.
When in doubt it says CODE. Exit 2 on bad input (no site file, no git repo, no origin/HEAD).

approve records a reviewed fingerprint in tools\\sitekit\\reviewed.json, after a CODE push passed both reviews: the
manifest at that commit must carry the fingerprint the project has now, and both reviews of that commit must pass
review_receipt.py's own check (rule C12), with a round 1 that starts at origin/HEAD or earlier.

    python -I tools\\sitekit\\gate.py refingerprint <project> --from-commit <tools commit> [--dry-run]

refingerprint is for one use, when what the fingerprint covers changed on 2026-12-26 (delete it after that): it
carries a site's approval over to the new form of the fingerprint. The kit at --from-commit with the site's files as
they are now must give a fingerprint in the old form that reviewed.json approves, and every kit and shared file that
can change a page must be the same now as at that commit. Otherwise it refuses and the site needs its reviews.
"""
import argparse
import datetime
import importlib.util
import json
import logging
import os
import sys
import tempfile

KIT = os.path.dirname(os.path.abspath(__file__))
if KIT not in sys.path:
    sys.path.insert(0, KIT)
sys.dont_write_bytecode = True
import sitekit  # noqa: E402  (the kit's own modules, next to this file)
import htmlscan  # noqa: E402
import check  # noqa: E402

log = logging.getLogger("sitekit")

REVIEWED = os.path.join(KIT, "reviewed.json")
RECEIPT_PY = os.path.join(sitekit.TOOLS, "relay", "review_receipt.py")
SITE_REVIEWS = os.path.join(sitekit.TOOLS, "sitestyle", "reviews")
DOC_EXT = (".md", ".txt")
IMAGE_EXT = htmlscan.IMAGE_EXT
PAGE_EXT = (".html",)
FIX_FIRST = ("the work tree's tracked files differ", ".nojekyll is missing", "sitekit check failed")
DATA_EXT = sitekit.DATA_EXT   # the only types a SITE data_files pattern can make content
CORE_KEYS = ("fingerprint", "kit", "csp", "assets")


class BadInput(Exception):
    """Exit 2: the message names the fix."""


def load_receipts():
    spec = importlib.util.spec_from_file_location("sitekit_review_receipt", RECEIPT_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git_text(repo, *args):
    rc, out = check.git(repo, *args)
    return out.decode("utf-8", "replace").strip() if rc == 0 else None


def rev(repo, ref):
    return git_text(repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")


def show(repo, commit, path):
    """The bytes of path at commit, or None."""
    rc, out = check.git(repo, "show", f"{commit}:{path}")
    return out if rc == 0 else None


def out_prefix(site):
    """"<out>/" for a "." site (its manifest, .nojekyll and pages sit in <out>; DESIGN 16), else ""."""
    return site.out_rel + "/" if site.in_place else ""


def manifest_at(repo, commit, prefix=""):
    data = show(repo, commit, prefix + "sitekit.json")
    if data is None:
        return None
    try:
        m = json.loads(data.decode("utf-8"))
    except ValueError:
        return {}
    return m if isinstance(m, dict) else {}


def site_repo(site):
    repo = site.site_repo_dir
    if not os.path.isdir(repo) or not check.is_git_top(repo):
        raise BadInput(f"the site repo {repo} is not the top of a git repo")
    return os.path.normpath(repo)


def load_reviewed(path=None):
    path = path or REVIEWED
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {"schema": 1, "approved": []}
    if not isinstance(data, dict) or not isinstance(data.get("approved"), list):
        raise BadInput(f"{path} is not a reviewed.json ({{\"schema\": 1, \"approved\": [...]}})")
    return data


def save_reviewed(data):
    text = json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    # the .sitekit-tmp suffix keeps a leftover temporary file out of the kit fingerprint (A7 round 8)
    fd, tmp = tempfile.mkstemp(prefix=".reviewed-", suffix=".sitekit-tmp", dir=os.path.dirname(REVIEWED))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, REVIEWED)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def approval(name, fp):
    """The newest reviewed.json entry that approves fingerprint fp for site name, or None."""
    hits = [e for e in load_reviewed()["approved"] if isinstance(e, dict) and e.get("site") == name
            and e.get("fingerprint") == fp]
    return hits[-1] if hits else None


def carried_over(name, old, new):
    """True when refingerprint carried the approval of fingerprint old over to new: the same reviewed code."""
    return any(isinstance(e, dict) and (e.get("site"), e.get("carried_from"), e.get("fingerprint")) == (name, old, new)
               for e in load_reviewed()["approved"] if old)


data_file = sitekit.data_file   # one matcher for data_files patterns, shared with skip_data (DESIGN 16)


def changes(repo, base, head):
    """[(status, path, old mode, new mode)] of base..head, renames split into a delete and an add."""
    rc, out = check.git(repo, "diff", "--raw", "--no-renames", "--no-abbrev", "-z", base, head)
    if rc != 0:
        raise BadInput(f"git diff {base[:10]} {head[:10]} failed in {repo}")
    tokens = out.decode("utf-8", "replace").split("\0")
    res = []
    i = 0
    while i + 1 < len(tokens) and tokens[i].startswith(":"):
        meta = tokens[i][1:].split()
        res.append((meta[4][0], tokens[i + 1], meta[0], meta[1]))
        i += 2
    return res


def classify(status, path, old_mode, new_mode, data_files, prefix=""):
    """None when the file is content, else the reason it is CODE. prefix: "<out>/" for a "." site, whose files
    outside <out> are source (CODE unless a data_files pattern names a data file) and whose <out> files are judged
    by their <out>-relative path. data_files patterns always match the repo path."""
    for mode in (old_mode, new_mode):
        if mode in ("120000", "160000"):
            return f"{path}: a symlink or submodule"
    if status not in "AD" and old_mode != new_mode:
        return f"{path}: mode change {old_mode} to {new_mode}"
    if prefix and not path.startswith(prefix):
        if path.lower().endswith(DATA_EXT) and data_file(path, data_files):
            return None
        return f"{path}: source outside {prefix} (CODE unless SITE data_files names it as a data file)"
    rel = path[len(prefix):]
    low = rel.lower()
    if low.startswith(".github/"):
        return f"{path}: a .github file"
    if low.startswith("assets/"):
        return f"{path}: an asset file"
    if rel == "sitekit.json":
        return None      # the manifest: compared on its own
    if low.endswith(PAGE_EXT) or low.endswith(DOC_EXT) or low.endswith(IMAGE_EXT):
        return None
    if low.endswith((".css", ".js", ".mjs")):
        return f"{path}: a style or script file"
    if low.endswith(".svg"):
        return f"{path}: an SVG file (it can run script when opened on its own)"
    if low.endswith(DATA_EXT) and data_file(path, data_files):
        return None      # data_files only ever make a data type content, never a script, style or markup file
    return f"{path}: not a content file type"


def receipt_dir(given):
    if given:
        return given
    baton = os.environ.get("CLAUDE_RELAY_BATON")
    if baton:
        return load_receipts().relay_receipt_dir(baton)
    return SITE_REVIEWS


def gate(project, browser=True, receipt_dir_given=None, date=None):
    """(status, reasons, info) with status "nothing", "CONTENT-ONLY" or "CODE". info holds base, head, pages, the
    check result lines and the receipt path (CONTENT-ONLY with the browser checks only). Raises FileNotFoundError or
    BadInput for bad input."""
    site = sitekit.load_site(project)
    repo = site_repo(site)
    base = rev(repo, "origin/HEAD")
    if not base:
        raise BadInput(f"{repo} has no origin/HEAD: run git -C \"{repo}\" fetch origin, then "
                       f"git -C \"{repo}\" remote set-head origin -a")
    head = rev(repo, "HEAD")
    if not head:
        raise BadInput(f"{repo} has no HEAD commit")
    info = {"repo": repo, "base": base, "head": head, "pages": [], "check": [], "receipt": None, "fix": []}
    if base == head:
        return "nothing", [], info
    reasons = []
    prefix = out_prefix(site)
    # 1. clean range
    if check.git(repo, "merge-base", "--is-ancestor", base, head)[0] != 0:
        reasons.append("origin/HEAD is not an ancestor of HEAD (rewritten history)")
    dirty = git_text(repo, "status", "--porcelain", "--untracked-files=no")
    if dirty is None or dirty:
        reasons.append("the work tree's tracked files differ from HEAD (commit or discard the changes)")
    # 2. same core
    m_base, m_head = manifest_at(repo, base, prefix), manifest_at(repo, head, prefix)
    fp_now = None
    try:
        fp_now = sitekit.fingerprint(site)
    except sitekit.SiteError as e:
        reasons.append(f"the fingerprint can't be computed: {e}")
    if m_base is None:
        reasons.append("no sitekit.json at origin/HEAD (a first move onto the kit)")
    if m_head is None:
        reasons.append("no sitekit.json at HEAD")
    if m_base is not None and m_head is not None:
        for k in CORE_KEYS:
            if m_base.get(k) != m_head.get(k) and not (
                    k == "fingerprint" and carried_over(site.cfg["name"], m_base.get(k), m_head.get(k))):
                reasons.append(f"sitekit.json {k} changed")
        other = sorted((set(m_base) | set(m_head)) - set(CORE_KEYS) - {"pages", "files", "facts"})
        for k in other:
            if m_base.get(k) != m_head.get(k):
                reasons.append(f"sitekit.json {k} changed")
    approved = None
    if m_head is not None and fp_now:
        if m_head.get("fingerprint") != fp_now:
            reasons.append("the kit fingerprint on disk is not the one in HEAD's sitekit.json (kit, template, "
                           "assets or builder code changed)")
        else:
            approved = approval(site.cfg["name"], fp_now)
            if not approved:
                reasons.append(f"the fingerprint {fp_now[:19]}... is not approved for {site.cfg['name']} in "
                               f"tools\\sitekit\\reviewed.json (it needs both reviews and sitekit approve)")
    # 3. only content files
    files = changes(repo, base, head)
    for status, path, old_mode, new_mode in files:
        why = classify(status, path, old_mode, new_mode, site.cfg["data_files"], prefix)
        if why:
            reasons.append(why)
    # 4. inert pages, on their whole text at HEAD (a "." site: the pages under <out>, by their <out>-relative path)
    tree = {f[len(prefix):] for f in git_text(repo, "ls-tree", "-r", "--name-only", "-z", head).split("\0")
            if f and f.startswith(prefix)}
    if ".nojekyll" not in tree:
        reasons.append(f".nojekyll is missing at HEAD ({prefix}.nojekyll; without it GitHub Pages runs Jekyll on "
                       f"the .md and .html files)")
    images = {f for f in tree if f.lower().endswith(IMAGE_EXT)}
    assets = set((m_head or {}).get("assets", {}).values()) if isinstance((m_head or {}).get("assets"), dict) else set()
    for status, path, _, _ in files:
        if status != "D" and path.startswith(prefix) and path.lower().endswith(PAGE_EXT):
            info["pages"].append(path)
            text = (show(repo, head, path) or b"").decode("utf-8", "replace")
            s = htmlscan.scan(text, path[len(prefix):], assets=assets, csp=(m_head or {}).get("csp"), images=images,
                              site_url=site.cfg["url"])
            reasons += [f"not inert: {r}" for r in s.inert]
    # 5. checks pass on the committed tree, for every push: a CODE push must pass them too (A7 round 7)
    # a "." site builds into the folder being gated, so no rebuild there: the checks read the committed pages
    results = check.run(project, browser=browser, tree=repo, date=date, skip_build=site.in_place)
    info["check"], rc = check.report(results)
    if rc:
        reasons.append("sitekit check failed: " + ", ".join(r.name for r in results if not r.ok))
    browser_ran = any(r.name == "style" and r.browser for r in results)
    # reasons that reviews can't clear: the push must not go until they are fixed (ghsites stops on them)
    info["fix"] = [r for r in reasons if r.startswith(FIX_FIRST)]
    if reasons:
        return "CODE", reasons, info
    info["approved_head"] = approved.get("site_repo_head")
    if browser and browser_ran:
        info["receipt"] = write_receipt(repo, base, head, fp_now, approved, info["pages"],
                                        receipt_dir(receipt_dir_given))
    return "CONTENT-ONLY", [], info


def write_receipt(repo, base, head, fp, approved, pages, outdir):
    rr = load_receipts()
    top = os.path.normpath(git_text(repo, "rev-parse", "--show-toplevel"))
    n = git_text(repo, "rev-list", "--count", f"{base}..{head}")
    receipt = {
        "schema": 1, "kind": "content-gate", "command": "sitekit gate", "level": None, "model": None,
        "repo": top, "origin": git_text(repo, "remote", "get-url", "origin"),
        "base": base, "head": head, "base_ref": "origin/HEAD", "head_ref": "HEAD",
        "commits": int(n) if n and n.isdigit() else None,
        "date": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "counts": {}, "ok": True, "fingerprint": fp, "approved_head": approved.get("site_repo_head"),
        "pages": sorted(pages), "checks": {"static": "pass", "browser": "pass"}, "runner": "sitekit gate",
    }
    return rr.write(receipt, outdir, f"{os.path.basename(top)}-content-gate-{head[:10]}")


def approve(project, head_ref, dirs=None, date=None):
    """(ok, message). Adds a reviewed.json entry for the project's current fingerprint at that site repo commit, once
    the code and the security review of that commit pass (review_receipt.py's passes) and cover the whole unpushed range
    (round 1's base at or before origin/HEAD). dirs default to the relay receipts folder in a relay step and SITE_REVIEWS."""
    site = sitekit.load_site(project)
    repo = site_repo(site)
    head = rev(repo, head_ref)
    if not head:
        raise BadInput(f"{head_ref!r} is not a commit in {repo}")
    m = manifest_at(repo, head, out_prefix(site))
    if not m:
        return False, f"no {out_prefix(site)}sitekit.json at {head[:10]} in {repo}"
    fp = sitekit.fingerprint(site)
    if m.get("fingerprint") != fp:
        return False, (f"the manifest at {head[:10]} carries {str(m.get('fingerprint'))[:19]}..., but the project's "
                       f"fingerprint is now {fp[:19]}... (rebuild, commit, review that commit)")
    rr = load_receipts()
    pushed = rev(repo, "origin/HEAD")
    dirs = dirs or list(dict.fromkeys([receipt_dir(None), SITE_REVIEWS]))

    def covers(base):       # the rounds must cover every commit not yet pushed (A7 round 5)
        return not pushed or check.git(repo, "merge-base", "--is-ancestor", base, pushed)[0] == 0
    have, why = {}, []
    for kind in ("code", "security"):
        answers = [rr.passes(repo, head, d, kind, covers) for d in dirs]
        rounds = next((r for r, _ in answers if r), None)
        if rounds:
            have[kind] = rounds[-1][0]
        why += [] if rounds else [f"{kind}: {w}" for _, w in answers if w]
    missing = [k for k in ("code", "security") if k not in have]
    if missing:
        return False, (f"no ok {' or '.join(missing)} review receipt for {head[:10]} whose range starts at "
                       f"origin/HEAD or earlier in {dirs}" + "".join("; " + w for w in why))
    data = load_reviewed()
    for e in data["approved"]:
        if isinstance(e, dict) and (e.get("site"), e.get("fingerprint"), e.get("site_repo_head")) == \
                (site.cfg["name"], fp, head):
            return True, f"already approved: {site.cfg['name']} {fp[:19]}... at {head[:10]}"
    day = date or sitekit.local_today()
    data["approved"].append({"site": site.cfg["name"], "fingerprint": fp, "site_repo_head": head, "date": day,
                             "receipts": [have["code"], have["security"]]})
    save_reviewed(data)
    return True, f"approved: {site.cfg['name']} {fp[:19]}... at {head[:10]} ({REVIEWED})"


def kit_at(commit):
    """{(group, path label): bytes} of the kit and shared files at a commit of the tools repo: the files the old form
    of the fingerprint covered."""
    names = git_text(sitekit.TOOLS, "ls-tree", "-r", "--name-only", "-z", commit, "--", "sitekit/") or ""
    labels = [n[len("sitekit/"):] for n in names.split("\0") if n]
    paths = {("kit", x): "sitekit/" + x for x in labels
             if not x.startswith("tests/") and not x.endswith(".md") and x not in sitekit.NOT_FINGERPRINTED}
    for full in sitekit.SHARED.values():
        label = os.path.relpath(full, sitekit.TOOLS).replace(os.sep, "/")
        paths[("shared", label)] = label
    data = {k: show(sitekit.TOOLS, commit, p) for k, p in paths.items()}
    return {k: v for k, v in data.items() if v is not None}


def refingerprint(project, from_commit, dry_run=False, date=None):
    """(ok, message): record the new-form fingerprint of a site whose reviewed code is unchanged (see the top)."""
    site = sitekit.load_site(project)
    name = site.cfg["name"]
    commit = rev(sitekit.TOOLS, from_commit)
    if not commit:
        raise BadInput(f"{from_commit!r} is not a commit in {sitekit.TOOLS}")
    then, now, site_parts = kit_at(commit), {}, []
    new = sitekit.fingerprint(site)     # first: it names a missing file
    for g, label, full in sitekit.fingerprint_files(site):
        with open(full, "rb") as f:
            data = f.read()
        if g == "site":
            site_parts.append((g, label, sitekit.fingerprint_sha(g, label, data)))
        else:
            now[(g, label)] = sitekit.fingerprint_sha(g, label, data)
    # the old form hashed every file whole, sitekit.py too: no group "whole" has a part that is cut
    old = sitekit.fingerprint_of(site_parts + [(g, label, sitekit.fingerprint_sha("whole", label, d))
                                               for (g, label), d in then.items()])
    entry = approval(name, old)
    if not entry:
        return False, (f"{name}: the kit at {commit[:10]} with the site's files as they are now ({old[:19]}...) was "
                       f"never approved: the site's own code changed since its review, or --from-commit is not the kit "
                       f"it was reviewed with")
    judges = {("kit", label) for label, _ in sitekit.kit_files()} - set(now)
    was = {k: sitekit.fingerprint_sha(*k, d) for k, d in then.items() if k not in judges}
    differ = sorted(f"{g}:{label}" for g, label in set(was) | set(now) if was.get((g, label)) != now.get((g, label)))
    if differ:
        return False, f"{name}: changed since the reviewed kit at {commit[:10]}, so it needs reviews: {', '.join(differ)}"
    if approval(name, new):
        return True, f"already approved: {name} {new[:19]}..."
    what = (f"{name} {new[:19]}..., carried over from {old[:19]}... approved {entry['date']} at "
            f"{entry['site_repo_head'][:10]}")
    if dry_run:
        return True, f"dry run, nothing written: would approve {what}"
    data = load_reviewed()
    data["approved"].append({"site": name, "fingerprint": new, "site_repo_head": entry["site_repo_head"],
                             "date": date or sitekit.local_today(), "receipts": entry["receipts"],
                             "carried_from": old, "carried_kit": commit})
    save_reviewed(data)
    return True, f"approved: {what} ({REVIEWED})"


def cmd_gate(a):
    try:
        status, reasons, info = gate(a.project, browser=not a.no_browser, receipt_dir_given=a.receipt_dir)
    except (FileNotFoundError, BadInput) as e:
        print(f"ERROR: {e}")
        return 2
    except sitekit.SiteError as e:
        print(f"ERROR: {e}")
        print("RESULT: CODE (the site file failed to load)")
        return 1
    if status == "nothing":
        print(f"RESULT: nothing to push (HEAD is origin/HEAD, {info['head'][:10]})")
        return 0
    print(f"gate: {info['repo']} origin/HEAD {info['base'][:10]}..HEAD {info['head'][:10]}")
    for ln in info["check"]:
        print("check: " + ln)
    if status == "CODE":
        for r in reasons:
            print(("FIX: " if r in info["fix"] else "CODE: ") + r)
        if info["fix"]:
            print(f"RESULT: CODE ({len(reasons)} reason(s)): fix the FIX lines first (reviews can't clear them), "
                  f"then commit and run the gate again")
        else:
            print(f"RESULT: CODE ({len(reasons)} reason(s)): reviews needed")
        return 1
    if info["receipt"]:
        print(f"RESULT: CONTENT-ONLY: {len(info['pages'])} page(s) changed; content-gate receipt {info['receipt']}")
    else:
        print(f"RESULT: CONTENT-ONLY: {len(info['pages'])} page(s) changed; no receipt (--no-browser)")
    return 0


def cmd_approve(a):
    try:
        ok, msg = approve(a.project, a.head, a.dir or None)
    except (FileNotFoundError, BadInput) as e:
        print(f"ERROR: {e}")
        return 2
    except sitekit.SiteError as e:
        print(f"ERROR: {e}")
        return 1
    print(("RESULT: " if ok else "REFUSED: ") + msg)
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gate.py", description="Carry a site's approval over to the new fingerprint.")
    r = ap.add_subparsers(dest="cmd", required=True).add_parser("refingerprint")
    r.add_argument("project", help="the project folder that holds site.py")
    r.add_argument("--from-commit", required=True, help="the tools commit whose kit the site was reviewed with")
    r.add_argument("--dry-run", action="store_true", help="say what would be recorded and write nothing")
    a = ap.parse_args(argv)
    try:
        ok, msg = refingerprint(a.project, a.from_commit, a.dry_run)
    except (FileNotFoundError, BadInput) as e:
        print(f"ERROR: {e}")
        return 2
    except sitekit.SiteError as e:
        print(f"ERROR: {e}")
        return 1
    print(("RESULT: " if ok else "REFUSED: ") + msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
