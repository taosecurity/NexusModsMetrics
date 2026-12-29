"""SiteKit: build a public site from a project's site file (DESIGN.md in SiteKit\\, sections 1 to 7 and 14).

    python -I tools\\sitekit\\sitekit.py build <project> [--draft] [--date YYYY-MM-DD] [--no-deny] [--verbose]
    python -I tools\\sitekit\\sitekit.py fingerprint <project> [--files] [--verbose]
    python -I tools\\sitekit\\sitekit.py check <project> [--no-browser] [--all-pages]      (check.py)
    python -I tools\\sitekit\\sitekit.py vendor <project>       (check.py; a "." site's vendor\\sitekit\\ copy)
    python -I tools\\sitekit\\sitekit.py gate <project> [--no-browser] [--receipt-dir DIR]  (gate.py)
    python -I tools\\sitekit\\sitekit.py approve <project> --head <commit> [--dir DIR]       (gate.py)
    python -I tools\\sitekit\\sitekit.py examples run <set file> [--dry-run]                 (examples.py)
    python -I tools\\sitekit\\sitekit.py css            (prints the generated assets\\kit.css)

A project holds site.py (SITE settings and optional hooks), its Markdown or data, and pages.json and news.json. The
build writes the pages, the hashed assets in <out>\\assets\\ and the manifest <out>\\sitekit.json. Every page carries a
Content Security Policy that allows only same-site scripts and styles. All Markdown text is HTML-escaped.

Exit codes: 0 built, 1 the build failed (the errors are listed; nothing is written), 2 bad input (no project folder or
no site.py). Python standard library only.
"""
import argparse
import datetime
import fnmatch
import hashlib
import html
import importlib.util
import json
import logging
import os
import posixpath
import re
import sys

KIT = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(KIT)
PROJECTS = os.path.dirname(TOOLS)   # the folder that holds the projects: a SITE site_repo is a folder here, or "."
sys.path.insert(0, KIT)
sys.dont_write_bytecode = True
import markdown  # noqa: E402  (the kit's own markdown.py, next to this file)

KIT_VERSION = "1"
log = logging.getLogger("sitekit")

esc = html.escape
Page = markdown.Page
slug = markdown.slug
rel = markdown.rel

HUES = [215, 160, 265, 190, 320, 100, 240, 295]                 # ## panels (hue 25 is What's new, 350 the mods panel)
GROUP_HUES = [215, 160, 265, 190, 320, 100, 240, 295, 175]      # one edge color per menu group of pages
NEWS_ID = markdown.NEWS_ID
NEWS_SHOWN = 3
DATE_MARK = "\x00DATE\x00"
DATE_RX = re.compile(r"^\d{4}-\d\d-\d\d$")
PATH_RX = re.compile(r"^[\w-]+(/[\w-]+)*\.html$")

SHARED = {  # group "shared" of the fingerprint: read at build time, never copied into the kit
    "house.css": os.path.join(TOOLS, "sitestyle", "house.css"),
    "spy.js": os.path.join(TOOLS, "sitestyle", "spy.js"),
    "menu-toggle.js": os.path.join(TOOLS, "sitestyle", "menu-toggle.js"),
    "mods-panel.html": os.path.join(TOOLS, "sitestyle", "mods-panel.html"),
}
HUB_JSON = os.path.join(KIT, "hub.json")   # the hub link's {"url", "title", "menu"}: data, vendored, not fingerprinted
NOT_FINGERPRINTED = ("reviewed.json", "hub.json")
VENDOR_DIR = os.path.join("vendor", "sitekit")   # a "." site's copy of the kit (DESIGN 16), relative to the project
DENY_PY = os.path.join(TOOLS, "pagekit", "deny.py")
KIT_TEMPLATE = os.path.join(KIT, "template.html")
KIT_CSS = os.path.join(KIT, "assets", "kit.css")
KIT_JS = os.path.join(KIT, "assets", "kit.js")
MODS_STYLE = 'class="cat mods" style="--h: 350"'

CSP_BASE = [("default-src", ["'none'"]), ("script-src", ["'self'"]), ("style-src", ["'self'"]),
            ("img-src", ["'self'"]), ("font-src", []), ("connect-src", []), ("base-uri", ["'none'"]),
            ("form-action", ["'none'"]), ("object-src", ["'none'"])]
CSP_EXTRA_KEYS = ("connect-src", "img-src", "font-src")
CSP_SOURCE = re.compile(r"^(?:'self'|https://[A-Za-z0-9.-]+(?::\d{1,5})?)$")

SLOTS = ("CSP", "TITLE", "DESC", "CANON", "PREVIEW", "CSS", "NAME", "NAV", "EYEBROW", "H1", "HEADER_EXTRA", "LEDE", "HUB",
         "BANNER", "MODS", "NEWS", "BODY", "AFTER", "REPO", "ISSUES", "JS")
SLOT_RX = re.compile(r"\{\{([A-Z_0-9]+)\}\}")

# SITE keys: name -> default (None for required keys with no default).
SITE_KEYS = {
    "name": None, "title": None, "url": None, "repo": None, "site_repo": None, "out": "site",
    "content": "content", "pages": "pages.json", "news": "news.json", "assets": [], "code": [], "template": None,
    "csp": {}, "front_matter": {"required": ["title", "group", "summary"], "optional": []},
    "code_labels": {"cmd": "Command Prompt", "ps": "PowerShell"}, "callouts": {"note": "Note", "warning": "Warning"},
    "deny": {"extra": [], "words": [], "page_deny": {}, "page_allow": {}}, "draft_marks": ["UNVERIFIED:"],
    "data_files": [], "callout_more": {}, "preview": None,
}
REQUIRED_KEYS = ("name", "title", "url", "repo", "site_repo")
DENY_KEYS = ("extra", "words", "page_deny", "page_allow", "skip_data")
DATA_EXT = (".json", ".csv", ".tsv")   # the only types a SITE data_files pattern can make content (or skip_data skip)
BLOCK_ID = re.compile(r"^[A-Za-z][\w-]*$")   # a kit.data_block id; a data_files pattern always has a . / or *
HOOKS = ("pages", "diagrams", "header_extra", "after", "tokens", "checks", "check_page", "facts")
MORE_TARGET = re.compile(r"^[\w-]+(/[\w-]+)*\.html(#[\w-]+)?$")
PREVIEW_KEYS = ("image", "alt", "site_name", "icon")
PREVIEW_SITE_NAME = "Richard Presents Starfield Essentials"
PREVIEW_MAX = 5 * 1024 * 1024      # Facebook and X refuse a larger preview image
PREVIEW_IMAGE_RX = re.compile(r"^[\w-]+\.(png|jpe?g)$", re.I)
PREVIEW_ICON_RX = re.compile(r"^[\w-]+\.png$", re.I)


class SiteError(Exception):
    """A site file or project problem that stops the build."""


# ---------------------------------------------------------------- helpers for site files (kit.*)

def table(columns, rows, id=None, cls=None):  # noqa: A002 - the API name in DESIGN.md
    """A scrolling table; every header and cell is escaped (str() of the value)."""
    attrs = (f' id="{esc(id)}"' if id else "") + (f' class="{esc(cls)}"' if cls else "")
    head = "".join(f'<th scope="col">{esc(str(c))}</th>' for c in columns)
    body = "".join("<tr>" + "".join(f"<td>{esc(str(v))}</td>" for v in r) + "</tr>" for r in rows)
    return f'<div class="scroll"><table{attrs}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def section(sid, title, inner_html, hue):
    """A panel with its hue as a class (never a style= attribute)."""
    if not isinstance(hue, int) or not 0 <= hue <= 359:
        raise ValueError(f"hue must be a whole number from 0 to 359, not {hue!r}")
    if not re.match(r"^[A-Za-z][\w-]*$", sid or ""):
        raise ValueError(f"bad section id {sid!r}")
    return f'<section class="cat h{hue}" id="{sid}"><h2>{esc(title)}</h2>{inner_html}</section>'


ABOUT_TITLE = "About this page"     # the last panel of every home page (user, 2026-12-24)


def about(inner_html, hue, sid="about", covers="The page code is",
          rest="Starfield and its names, text and data belong to their owners."):
    """The closing panel of a home page: how the page was made, its credits, and the license line. covers names
    what the license covers ("The page code and cellwalk.py are"); rest says what it doesn't."""
    panel = section(sid, ABOUT_TITLE, f"{inner_html}<p>{covers} under the MIT license. {rest}</p>", hue)
    return panel.replace('class="cat ', 'class="cat about ', 1)     # .about is the site's own style for this panel


def data_block(bid, obj, type="application/json"):  # noqa: A002
    """Inert data in a page: <script type="application/json|text/csv" id=...>. JSON escapes < > & U+2028 U+2029;
    CSV text must not hold </script or <!--."""
    if not BLOCK_ID.match(bid or ""):
        raise ValueError(f"bad data block id {bid!r}")
    if type == "application/json":
        body = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for ch, rep in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"),
                        (" ", "\\u2029")):
            body = body.replace(ch, rep)
    elif type == "text/csv":
        body = str(obj).replace("\r\n", "\n")
        low = body.lower()
        if "</script" in low or "<!--" in low:
            raise ValueError(f"data block {bid}: CSV text holds </script or <!--")
    else:
        raise ValueError(f"data block {bid}: type must be application/json or text/csv")
    return f'<script type="{type}" id="{bid}">{body}</script>'


# ---------------------------------------------------------------- small utilities

def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_sha(path):
    """SHA-256 of a file with CRLF turned into LF (so the hash doesn't depend on line endings)."""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()


def write_if_changed(path, data):
    """Write bytes only when they differ, so an unchanged file keeps its bytes and its time."""
    if os.path.isfile(path):
        with open(path, "rb") as f:
            if f.read() == data:
                return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".sitekit-tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return True


def inside(base, path):
    base, path = os.path.realpath(base), os.path.realpath(path)
    try:
        return os.path.commonpath([base, path]) == base
    except ValueError:   # another drive
        return False


def kit_css():
    """The generated assets\\kit.css: hue classes .h0 to .h359 and the classes that replace inline style= attributes."""
    lines = ["/* SiteKit: generated by sitekit.py css; do not edit by hand. Hues are classes (.h215 { --h: 215 }) so",
             "   pages need no style= attribute and the Content Security Policy can say style-src 'self'. */",
             ".news-older > summary { cursor: pointer; color: var(--muted); }"]
    lines += [f".h{h} {{ --h: {h}; }}" for h in range(360)]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- the site file

class Site:
    """A loaded site file: SITE (validated, defaults filled), the hooks, and the resolved paths."""

    def __init__(self, project):
        self.project = os.path.abspath(project)
        self.site_py = os.path.join(self.project, "site.py")
        self.module = None
        self.loaded = {}
        self.cfg = {}
        self.hooks = {}

    def path(self, relpath, what):
        """A project file named in SITE: relative, inside the project folder."""
        if not isinstance(relpath, str) or not relpath or os.path.isabs(relpath) or re.match(r"^[A-Za-z]:", relpath):
            raise SiteError(f"SITE {what}: {relpath!r} must be a path relative to the project")
        p = os.path.normpath(os.path.join(self.project, relpath))
        if not inside(self.project, p):
            raise SiteError(f"SITE {what}: {relpath!r} is outside the project folder")
        return p

    @property
    def in_place(self):
        """True for a source-plus-site repo: SITE site_repo "." (the project folder is the site repo; DESIGN 16)."""
        return self.cfg["site_repo"] == "."

    @property
    def site_repo_dir(self):
        return self.project if self.in_place else os.path.join(PROJECTS, self.cfg["site_repo"])

    @property
    def out_dir(self):
        return self.path(self.cfg["out"], "out")

    @property
    def out_rel(self):
        """SITE out as a project-relative path with /, such as docs."""
        return os.path.relpath(self.out_dir, self.project).replace(os.sep, "/")


def load_site(project):
    """Load and check <project>\\site.py. Raises FileNotFoundError (bad input) or SiteError."""
    site = Site(project)
    if not os.path.isdir(site.project):
        raise FileNotFoundError(f"project folder not found: {site.project}")
    if not os.path.isfile(site.site_py):
        raise FileNotFoundError(f"no site file: {site.site_py}")
    name = "sitekit_site_" + hashlib.sha1(site.site_py.lower().encode()).hexdigest()[:12]
    spec = importlib.util.spec_from_file_location(name, site.site_py)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, site.project)
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(site.project)
        site.loaded = project_modules(site.project)   # what site.py imported (build checks each is in SITE code)
        forget_modules(site.project)
    site.module = mod
    raw = getattr(mod, "SITE", None)
    if not isinstance(raw, dict):
        raise SiteError(f"{site.site_py}: SITE must be a dict")
    unknown = sorted(set(raw) - set(SITE_KEYS))
    if unknown:
        raise SiteError(f"{site.site_py}: unknown SITE key(s) {unknown} (known: {sorted(SITE_KEYS)})")
    missing = [k for k in REQUIRED_KEYS if not raw.get(k)]
    if missing:
        raise SiteError(f"{site.site_py}: SITE is missing {missing}")
    cfg = {k: (raw[k] if k in raw else json.loads(json.dumps(v))) for k, v in SITE_KEYS.items()}
    for k in ("url", "repo"):
        if not re.match(r"^https://[^\s\"'<>\\]+$", cfg[k]):
            raise SiteError(f"SITE {k} must be an https:// URL: {cfg[k]!r}")
    if not cfg["url"].endswith("/"):
        raise SiteError(f"SITE url must end with /: {cfg['url']!r}")
    if not re.match(r"^[\w.-]+$", cfg["site_repo"]) or cfg["site_repo"] == "..":
        raise SiteError(f"SITE site_repo must be a folder name beside the project folders, or \".\" for the project "
                        f"itself: {cfg['site_repo']!r}")
    unknown = sorted(set(cfg["deny"]) - set(DENY_KEYS))
    if unknown:
        raise SiteError(f"SITE deny: unknown key(s) {unknown} (known: {list(DENY_KEYS)})")
    for k in DENY_KEYS:
        cfg["deny"].setdefault(k, {} if k.startswith("page_") else [])
    skip = cfg["deny"]["skip_data"]
    if not isinstance(skip, list) or not all(isinstance(x, str) for x in skip):
        raise SiteError("SITE deny skip_data must be a list of data_files patterns and kit.data_block ids")
    for x in skip:
        if not BLOCK_ID.match(x) and x not in cfg["data_files"]:
            raise SiteError(f"SITE deny skip_data: {x!r} is not one of SITE data_files {cfg['data_files']} and not a "
                            f"data block id; list the data_files pattern exactly, or the id given to kit.data_block")
    fm = cfg["front_matter"]
    if set(fm) - {"required", "optional"}:
        raise SiteError("SITE front_matter takes only 'required' and 'optional'")
    fm.setdefault("required", []), fm.setdefault("optional", [])
    for k in ("required", "optional"):
        if any(not re.match(r"^[a-z]+$", x) for x in fm[k]):
            raise SiteError(f"SITE front_matter {k}: keys are lower-case letters")
    for k in ("code_labels", "callouts"):
        for key in cfg[k]:
            if not re.match(r"^[a-z][a-z0-9-]*$", key) or key in ("text", "flow", "details"):
                raise SiteError(f"SITE {k}: bad or reserved name {key!r}")
    if not isinstance(cfg["callout_more"], dict):
        raise SiteError("SITE callout_more must be a dict")
    for key, v in cfg["callout_more"].items():
        if key not in cfg["callouts"]:
            raise SiteError(f"SITE callout_more: {key!r} is not one of SITE callouts")
        if not (isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[0], str) and v[0]
                and isinstance(v[1], str) and MORE_TARGET.match(v[1])):
            raise SiteError(f"SITE callout_more {key}: give [label, \"page.html#anchor\"] (a site-root path), "
                            f"not {v!r}")
    site.cfg = cfg
    for k in ("out", "content", "pages", "news"):
        if cfg[k] is not None:
            site.path(cfg[k], k)
    if site.in_place and (site.out_rel == "." or site.out_rel.split("/")[0].lower() == "vendor"):
        raise SiteError(f"SITE out: with site_repo \".\" the built pages go in a subfolder of the project (such as "
                        f"\"docs\"), not {cfg['out']!r}")
    for k in ("assets", "code"):
        for p in cfg[k]:
            site.path(p, k)
    if cfg["template"]:
        site.path(cfg["template"], "template")
    site.hooks = {h: getattr(mod, h) for h in HOOKS if callable(getattr(mod, h, None))}
    return site


def csp_string(extra):
    """The CSP for every page: the base policy plus SITE csp sources in connect-src, img-src and font-src only."""
    if not isinstance(extra, dict):
        raise SiteError("SITE csp must be a dict")
    bad = sorted(set(extra) - set(CSP_EXTRA_KEYS))
    if bad:
        raise SiteError(f"SITE csp: only {list(CSP_EXTRA_KEYS)} may be extended, not {bad}")
    parts = []
    for key, base in CSP_BASE:
        srcs = list(base)
        for s in extra.get(key, []):
            if not isinstance(s, str) or not CSP_SOURCE.match(s):
                raise SiteError(f"SITE csp {key}: {s!r} is not allowed ('self' or an https:// origin only; "
                                f"no *, data:, blob:, 'unsafe-...' or 'nonce-...')")
            if s not in srcs:
                srcs.append(s)
        if srcs:
            parts.append(f"{key} {' '.join(srcs)}")
    return "; ".join(parts)


# ---------------------------------------------------------------- link preview (DESIGN 15)

def image_size(data):
    """(width, height) from a PNG IHDR chunk or a JPEG SOFn marker, or None when they can't be read."""
    import struct
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker == 0xFF:                      # fill byte
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD9:   # markers with no length
            i += 2
            continue
        (length,) = struct.unpack(">H", data[i + 2:i + 4])
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if i + 9 > len(data):
                return None
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return (w, h)
        i += 2 + length
    return None


def load_preview(site):
    """SITE preview checked and read: None, or {"image": (basename, bytes), "icon": (basename, bytes) or None, "alt",
    "site_name", "size": (w, h) or None}. Raises SiteError on a bad setting or file."""
    pv = site.cfg["preview"]
    if pv is None:
        return None
    if not isinstance(pv, dict):
        raise SiteError("SITE preview must be a dict with image and alt (and optional site_name and icon)")
    unknown = sorted(set(pv) - set(PREVIEW_KEYS))
    if unknown:
        raise SiteError(f"SITE preview: unknown key(s) {unknown} (known: {list(PREVIEW_KEYS)})")
    for k in ("image", "alt"):
        if not isinstance(pv.get(k), str) or not pv[k].strip():
            raise SiteError(f"SITE preview: {k} is required (non-empty text)")
    if "site_name" in pv and (not isinstance(pv["site_name"], str) or not pv["site_name"].strip()):
        raise SiteError("SITE preview: site_name must be non-empty text")
    files = {}
    for k, rx, kinds in (("image", PREVIEW_IMAGE_RX, ".png, .jpg or .jpeg"), ("icon", PREVIEW_ICON_RX, ".png")):
        if k not in pv:
            continue
        full = site.path(pv[k], f"preview {k}")
        base = os.path.basename(full)
        if not rx.match(base):
            raise SiteError(f"SITE preview {k}: {pv[k]!r} must be a {kinds} file named with letters, digits, _ and -")
        if not os.path.isfile(full):
            raise SiteError(f"SITE preview {k}: file not found: {full}")
        if k == "image" and os.path.getsize(full) > PREVIEW_MAX:
            raise SiteError(f"SITE preview image: {full} is over 5 MB (Facebook and X refuse it); make it smaller")
        with open(full, "rb") as f:
            files[k] = (base, f.read())
    if "icon" in files and files["icon"][0].lower() == files["image"][0].lower():
        raise SiteError("SITE preview: image and icon have the same file name; rename one")
    size = image_size(files["image"][1])
    if size and not all(0 < v <= 99999 for v in size):
        size = None     # left out, as when it can't be read (the gate takes 1 to 5 digits)
    return {"image": files["image"], "icon": files.get("icon"), "alt": pv["alt"],
            "site_name": pv.get("site_name", PREVIEW_SITE_NAME), "size": size}


def page_url(site, path):
    """A page's public address: the site's own address for its home page, which every link to it uses."""
    return site.cfg["url"] + ("" if path == "index.html" else path)


def preview_tags(site, path, preview, title_text, desc_text):
    """The {{PREVIEW}} slot for one page: "" without a preview, else a newline and the Open Graph, Twitter card and
    icon lines (DESIGN 15), every value escaped."""
    if not preview:
        return ""
    url = site.cfg["url"]

    def og(prop, value):
        return f'<meta property="og:{prop}" content="{esc(str(value), quote=True)}">'
    lines = [og("type", "website"), og("site_name", preview["site_name"]), og("title", title_text),
             og("description", desc_text), og("url", page_url(site, path)), og("image", url + preview["image"][0])]
    if preview["size"]:
        lines += [og("image:width", preview["size"][0]), og("image:height", preview["size"][1])]
    lines += [og("image:alt", preview["alt"]), '<meta name="twitter:card" content="summary_large_image">']
    if preview["icon"]:
        lines.append(f'<link rel="icon" href="{esc(rel(path, preview["icon"][0]), quote=True)}">')
    return "\n" + "\n".join(lines)


# ---------------------------------------------------------------- fingerprint

def kit_files():
    """[(path label, full path)] of the kit's own files, in the fingerprint or not: a "." site vendors them all."""
    out = []
    for dp, dirs, files in os.walk(KIT):
        dirs[:] = sorted(d for d in dirs if not (dp == KIT and d == "tests") and d != "__pycache__")
        for f in sorted(files):
            full = os.path.join(dp, f)
            label = os.path.relpath(full, KIT).replace(os.sep, "/")
            if f.endswith(".md") or label in NOT_FINGERPRINTED or f.endswith((".pyc", ".sitekit-tmp")):
                continue
            out.append((label, full))
    return out


def fingerprint_files(site):
    """[(group, path label, full path)] for the kit fingerprint: what can change a built page or its security headers.
    A new kit file is in it until it is named here as one that only judges a push or makes example text."""
    judges = ("check.py", "examples.py", "gate.py", "htmlscan.py")     # a test proves that no build loads them
    out = [("kit", label, full) for label, full in kit_files() if label not in judges]
    for label, full in sorted(SHARED.items()):
        out.append(("shared", os.path.relpath(full, TOOLS).replace(os.sep, "/"), full))
    cfg = site.cfg
    names = ["site.py"] + ([cfg["template"]] if cfg["template"] else []) + list(cfg["assets"]) + list(cfg["code"])
    for p in dict.fromkeys(names):
        full = site.path(p, "fingerprint") if p != "site.py" else site.site_py
        out.append(("site", os.path.relpath(full, site.project).replace(os.sep, "/"), full))
    return sorted(out)


def fingerprint_sha(group, label, data):
    """The SHA-256 of one file's bytes for the fingerprint, with CRLF turned into LF. This file, sitekit.py, builds the
    pages, but the functions named here only work out the fingerprint: they are cut (each with the blank lines after
    it) before hashing, so a change to them alone is no builder change. Everything else in the file counts."""
    import ast      # here, not at the top: the top of the file is in the hash
    data = data.replace(b"\r\n", b"\n")
    if (group, label) == ("kit", "sitekit.py"):
        own = ("kit_files", "fingerprint_files", "fingerprint_sha", "fingerprint_of", "fingerprint", "vendor_files")
        lines = data.decode("utf-8").split("\n")
        for node in reversed(ast.parse(data).body):
            if isinstance(node, ast.FunctionDef) and node.name in own:
                end = node.end_lineno
                while end < len(lines) and not lines[end].strip():
                    end += 1
                del lines[node.lineno - 1:end]
        data = "\n".join(lines).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def fingerprint_of(parts):
    """The fingerprint of [(group, path label, sha)]."""
    return "sha256:" + sha256_text("".join(sorted(f"{g}:{label}\x00{sha}\n" for g, label, sha in parts)))


def fingerprint(site):
    files = fingerprint_files(site)
    missing = [full for _, _, full in files if not os.path.isfile(full)]
    if missing:
        raise SiteError(f"fingerprint: missing file(s) {missing}")
    parts = []
    for g, label, full in files:
        with open(full, "rb") as f:
            parts.append((g, label, fingerprint_sha(g, label, f.read())))
    return fingerprint_of(parts)


def vendor_files(site):
    """[(tools-relative path with /, full path)]: the files a "." site carries in vendor\\sitekit\\ (DESIGN 16): every
    kit file, the shared files and the hub link's hub.json."""
    out = [("sitekit/" + label, full) for label, full in kit_files()]
    out += [(label, full) for g, label, full in fingerprint_files(site) if g == "shared"]
    out.append(("sitekit/hub.json", HUB_JSON))
    return sorted(out)


# ---------------------------------------------------------------- deny and hub

def load_deny():
    """DENY from tools\\pagekit\\deny.py, loaded by path so our own modules can't clash with it."""
    if not os.path.isfile(DENY_PY):
        raise SiteError(f"the private word list {DENY_PY} is missing; only a CI build of a \".\" site may skip it, "
                        f"with build --no-deny")
    spec = importlib.util.spec_from_file_location("sitekit_pagekit_deny", DENY_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return list(mod.DENY)


def deny_terms(site, path, deny):
    """(terms, words) checked on one page: the site-wide lists minus page_allow, plus page_deny (an allow never
    cancels a page's own deny)."""
    d = site.cfg["deny"]
    allow = set(d["page_allow"].get(path, ()))
    terms = [t for t in deny + list(d["extra"]) if t not in allow] + list(d["page_deny"].get(path, []))
    words = [w for w in d["words"] if w not in allow]
    return terms, words


def deny_hits(text, terms, words):
    hits = [w for w in terms if w in text]
    hits += [w for w in words if re.search(rf"\b{re.escape(w)}\b", text)]
    return sorted(set(hits))


def data_file(path, patterns):
    """True when path matches a SITE data_files pattern (one * stays inside one folder level)."""
    parts = path.split("/")
    for pat in patterns:
        pp = pat.replace("\\", "/").split("/")
        if len(pp) == len(parts) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts, pp)):
            return True
    return False


def skip_lists(site):
    """(data_files patterns, data block ids) that SITE deny skip_data takes out of the private-word scan: their text
    comes from an outside API (DESIGN 16, skip_data)."""
    skip = site.cfg["deny"]["skip_data"]
    return [x for x in skip if not BLOCK_ID.match(x)], [x for x in skip if BLOCK_ID.match(x)]


def skipped_file(site, path):
    """True when skip_data takes this file (a site-repo path; a "." repo's repo-root path) out of the scan. Only a
    .json, .csv or .tsv file is ever skipped, whatever the pattern matches."""
    return path.lower().endswith(DATA_EXT) and data_file(path, skip_lists(site)[0])


def block_rx(ids):
    """The data blocks kit.data_block writes with one of these ids; group 2 is the body."""
    alt = "|".join(re.escape(i) for i in ids)
    return re.compile(rf'(<script type="(?:application/json|text/csv)" id="(?:{alt})">)(.*?)(</script>)', re.S)


def without_skipped_blocks(site, text):
    """The page text with the body of every skip_data block emptied, so the rest of the page is still scanned."""
    ids = skip_lists(site)[1]
    return block_rx(ids).sub(r"\1\3", text) if ids else text


def hub_text(hub):
    """The hub sentence (inner HTML of the <p>), word for word the one every public site carries. hub holds the url
    and title, already escaped."""
    return (f'More Starfield tools and references are on the '
            f'<a href="{hub["url"]}" target="_blank" rel="noopener">{hub["title"]}</a>.')


def load_hub():
    """{"url", "title", "menu"} from the kit's hub.json, checked and escaped. menu is the short name the left menu shows."""
    try:
        with open(HUB_JSON, encoding="utf-8") as f:
            hub = json.load(f)
    except (OSError, ValueError) as e:
        raise SiteError(f"{HUB_JSON}: can't read the hub link ({e})")
    if not isinstance(hub, dict):
        raise SiteError(f"{HUB_JSON}: must be {{\"url\": ..., \"title\": ..., \"menu\": ...}}")
    url, title, menu = hub.get("url", ""), hub.get("title", ""), hub.get("menu", "")
    if not isinstance(url, str) or not re.match(r"^https://[^\s\"'<>\\]+$", url):
        raise SiteError(f"{HUB_JSON}: hub url must be an https:// URL")
    if not isinstance(title, str) or not title.strip():
        raise SiteError(f"{HUB_JSON}: hub title must be non-empty text")
    if not isinstance(menu, str) or not menu.strip():
        raise SiteError(f"{HUB_JSON}: hub menu (the short name in the left menu) must be non-empty text")
    return {"url": esc(url), "title": esc(title), "menu": esc(menu)}


def hub_parts(site):
    """(menu item, header line) that lead back to the hub, on every page of every site but the hub itself, where both
    are empty. The menu item goes above the page's own menu, so it stays first when a page fills the NAV slot."""
    hub = load_hub()
    if esc(site.cfg["url"]) == hub["url"]:
        return "", ""
    return (f'<li class="hub"><a href="{hub["url"]}">{hub["menu"]}</a></li>\n',
            f'<p class="byline">{hub_text(hub)}</p>')


def mods_panel():
    """mods-panel.html with its style= attribute turned into the hue class (house.css also sets section.mods)."""
    text = read_text(SHARED["mods-panel.html"]).rstrip("\n")
    if text.count(MODS_STYLE) != 1:
        raise SiteError(f"{SHARED['mods-panel.html']}: expected {MODS_STYLE!r} exactly once; the panel changed, so "
                        f"update sitekit.py")
    return text.replace(MODS_STYLE, 'class="cat mods h350"')


# ---------------------------------------------------------------- site map and news

def load_pages_map(site):
    path = site.path(site.cfg["pages"], "pages")
    if not os.path.isfile(path):
        raise SiteError(f"site map not found: {path}")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list) or not data:
        raise SiteError(f"{path}: must be a non-empty list of pages")
    seen = set()
    for i, p in enumerate(data):
        if not isinstance(p, dict) or any(not isinstance(p.get(k), str) or not p.get(k)
                                          for k in ("path", "title", "group", "label")):
            raise SiteError(f"{path}: entry {i} needs path, title, group and label")
        if not PATH_RX.match(p["path"]) or p["path"] in seen:
            raise SiteError(f"{path}: entry {i}: bad or repeated path {p['path']!r}")
        seen.add(p["path"])
    return data


def load_news(site):
    path = site.path(site.cfg["news"], "news")
    if not os.path.isfile(path):
        raise SiteError(f"news file not found: {path} (every page has a What's new panel)")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    bad = sorted(set(data) - {"site", "pages", "added", "news_from_page"})
    if bad:
        raise SiteError(f"{path}: unknown key(s) {bad}")
    items = list(data.get("site", [])) + [it for v in data.get("pages", {}).values() for it in v]
    for it in items:
        if not (isinstance(it, list) and len(it) == 2 and DATE_RX.match(str(it[0])) and isinstance(it[1], str)):
            raise SiteError(f"{path}: each item is [\"YYYY-MM-DD\", \"text\"], not {it!r}")
    return data


# ---------------------------------------------------------------- render

def menu_html(cur, built, sections, pages_map):
    """Top, What's new, this page's sections (each with its panel's hue class), then the grouped page list."""
    out = ['<li><a class="sec" href="#top">Top</a></li>',
           f'<li class="gap"><a class="sec edge h25" href="#{NEWS_ID}">What&#x27;s new</a></li>']
    if sections:
        out.append('<li class="grp">On this page</li>')
        for hid, label, hue in sections:
            out.append(f'<li><a class="sec edge h{hue}" href="#{hid}">{esc(label)}</a></li>')
    groups = list(dict.fromkeys(p["group"] for p in pages_map))
    for gi, g in enumerate(groups):
        hue = GROUP_HUES[gi % len(GROUP_HUES)]
        out.append(f'<li class="grp">{esc(g)}</li>')
        for p in pages_map:
            if p["group"] != g:
                continue
            path, label = p["path"], esc(p["label"])
            if path == cur:
                out.append(f'<li><a class="edge cur h{hue}" aria-current="page" href="{rel(cur, path)}">{label}</a></li>')
            elif path in built:
                out.append(f'<li><a class="edge h{hue}" href="{rel(cur, path)}">{label}</a></li>')
            else:
                out.append(f'<li class="soon"><span class="edge h{hue}">{label}</span></li>')
    return "\n".join(out)


def first_sentence(s):
    return re.split(r"(?<=[.!?])\s", s.strip(), maxsplit=1)[0]


def lede_text(s):
    parts = re.split(r"(?<=[.!?])\s", s.strip())
    two = " ".join(parts[:2])
    return two if len(two) <= 330 else parts[0]


def split_sections(page):
    parts, cur = [], []
    for it in page.items:
        if it[0] == "h2":
            if cur:
                parts.append(cur)
            cur = [it]
        else:
            cur.append(it)
    if cur:
        parts.append(cur)
    return parts


def from_root(page_path, text):
    """A site-wide What's new item's relative links are written from the site root; rebase them for this page."""
    def fix(m):
        raw = m.group(2)
        if raw.startswith(("#", "/")) or "\\" in raw or markdown.SCHEME.match(raw):
            return m.group(0)               # left to markdown.inline, which refuses what it must
        target, frag = (raw.split("#", 1) + [None])[:2]
        new = markdown.rel(page_path, posixpath.normpath(target)) + ("#" + frag if frag is not None else "")
        return f"[{m.group(1)}]({new})"
    return markdown.LINK.sub(fix, text)


def news_for(page, news, parts, ctx):
    """(items, parts): What's new items as (date, html) newest first, and the page's sections without the home page's
    own What's new list when news_from_page names this page. Links in the items go into page.links."""
    if news.get("news_from_page") == page.path:
        keep, own = [], None
        for sec in parts:
            # the heading's id is whats-new-2, since the panel owns whats-new; match the first by its text
            if own is None and sec[0][0] == "h2" and markdown.slug(sec[0][3]) == NEWS_ID:
                lis = "".join(x[1] for x in sec[1:] if x[0] == "html")
                own = [(m.group(1), m.group(2)) for m in
                       re.finditer(r"<li>(\d{4}-\d\d-\d\d):\s*(.*?)</li>", lis, re.S)]
            else:
                keep.append(sec)
        if not own:
            page.err(0, "the What's new section needs a list of items that each start with a date and a colon")
        return own or [], keep
    added = news.get("added", {}).get(page.path, "")
    items = list(news.get("pages", {}).get(page.path, [])) + [(d, from_root(page.path, t))
                                                              for d, t in news.get("site", []) if d >= added]
    items.sort(key=lambda it: it[0], reverse=True)
    for d, t in items:      # news.json text is shown on the page too, so its draft marks count (A7 round 9)
        for mk in ctx.draft_marks:
            if mk in str(t):
                page.marks.append((f"What's new item {d}", mk))
    return [(d, markdown.inline(t, page, "What's new", ctx)) for d, t in items], parts


def top_line(page, nsec):
    """The inside of the eyebrow <p>: the page's facts in their fixed order, or the group and section count."""
    f = page.facts
    if f:
        counts = " &middot; ".join(esc(x) for x in f["counts"])
        if f["counts_id"] and counts:
            counts = f'<span id="{esc(f["counts_id"])}">{counts}</span>'
        parts = [f"Starfield {f['game']}" if f["game"] else "", counts] + [esc(x) for x in f["notes"] + f["dates"]]
    else:
        parts = [esc(page.fm["group"]), f"{nsec} section{'' if nsec == 1 else 's'}" if nsec else ""]
    return " &middot; ".join([x for x in parts if x] + [f"page built {DATE_MARK}"])


PANEL_RX = re.compile(r'<section\b[^>]*\bclass="(?:[^"]* )?cat(?: [^"]*)?"[^>]*>(.*?)(?=<section\b|</section>)', re.S)
PANEL_HEAD = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1>", re.S)


def panel_errors(path, doc):
    """The panel rules every site shares: a panel's first heading is an h2, and the home page's last panel is About
    this page with the license."""
    errs, last = [], ("", "")
    for m in PANEL_RX.finditer(doc):
        h = PANEL_HEAD.search(m.group(1))
        name = html.unescape(re.sub(r"<[^>]+>", "", h.group(2))).strip() if h else ""
        if not h or h.group(1) != "2":
            errs.append(f"{path}: the panel {name or m.group(0)[:60]!r} must start with an <h2> heading, "
                        f"not {'<h' + h.group(1) + '>' if h else 'none'}")
        last = (name, m.group(1))
    if path == "index.html":
        if last[0] != ABOUT_TITLE:
            errs.append(f"{path}: the last panel must be {ABOUT_TITLE!r} (kit.about), not {last[0]!r}")
        elif "MIT license" not in last[1]:
            errs.append(f"{path}: the {ABOUT_TITLE!r} panel must name the MIT license")
    return errs


def render_page(site, page, built, pages_map, template, ctx, assets, csp, hub, mods, draft, preview=None):
    path = page.path
    nitems, parts = page.news
    older = nitems[NEWS_SHOWN:]
    fold = ('<details class="news-older"><summary>'
            f"Earlier changes ({len(older)})</summary><ul>"
            + "".join(f"<li><strong>{d}.</strong> {t}</li>" for d, t in older) + "</ul></details>") if older else ""
    news_html = (f'<section id="{NEWS_ID}" class="cat news h25"><h2>What&#x27;s new</h2><ul>'
                 + "".join(f"<li><strong>{d}.</strong> {t}</li>" for d, t in nitems[:NEWS_SHOWN]) + "</ul>"
                 + fold + "</section>")
    body, sections, hue = [], [], 0
    for sec in parts:
        if sec[0][0] == "h2":
            hid, h = sec[0][2], HUES[hue % len(HUES)]
            inner = "".join(f'<h3 id="{x[2]}">{x[1]}</h3>' if x[0] == "h3" else x[1] for x in sec[1:])
            body.append(f'<section class="cat h{h}" id="{hid}"><h2>{sec[0][1]}</h2>{inner}</section>')
            sections.append((hid, sec[0][3], h))
            hue += 1
        else:
            body.append('<div class="lead">' + "".join(
                f'<h3 id="{x[2]}">{x[1]}</h3>' if x[0] == "h3" else x[1] for x in sec) + "</div>")
    fm = page.fm
    banner = ""
    if draft and page.marks:
        banner = (f'<p class="draftbar">Draft build: {len(page.marks)} unverified or placeholder '
                  f'marker(s) on this page.</p>')
    css = "\n".join(f'<link rel="stylesheet" href="{rel(path, a)}">' for a in assets["css"])
    js = "\n".join(f'<script src="{rel(path, a)}"></script>' for a in assets["js"])
    hx = site.hooks["header_extra"](sys.modules[__name__], page) if "header_extra" in site.hooks else ""
    after = site.hooks["after"](sys.modules[__name__], page) if "after" in site.hooks else ""
    nsec = len(sections)
    repo_text = re.sub(r"^https://", "", site.cfg["repo"])
    title_text = fm["title"] + ("" if path == "index.html" else " | " + site.cfg["title"])
    desc_text = first_sentence(fm.get("summary", fm["title"]))
    ctx_slots = {
        "CSP": f'<meta http-equiv="Content-Security-Policy" content="{esc(csp, quote=False)}">',  # no " in a csp
        "TITLE": esc(title_text),
        "DESC": esc(desc_text, quote=True),
        "CANON": esc(page_url(site, path)),
        "PREVIEW": preview_tags(site, path, preview, title_text, desc_text),
        "CSS": css,
        "NAME": esc(site.cfg["name"]),
        "NAV": menu_html(path, built, sections, pages_map),
        "EYEBROW": top_line(page, nsec),
        "H1": esc(fm["title"]),
        "HEADER_EXTRA": hx or "",
        "LEDE": ctx.mark_text(esc(lede_text(fm.get("summary", "")))),
        "HUB": hub[1],
        "BANNER": banner,
        "MODS": mods,
        "NEWS": news_html,
        "BODY": "\n".join(body),
        "AFTER": after or "",
        "REPO": f'<a href="{esc(site.cfg["repo"])}" target="_blank" rel="noopener">{esc(repo_text)}</a>',
        "ISSUES": esc(site.cfg["repo"].rstrip("/") + "/issues"),
        "JS": js,
    }
    for name, inner in page.slots.items():   # a data page's own menu and header parts (Page.set_slot)
        ctx_slots[name] = (banner + inner) if name == "BANNER" else inner
    ctx_slots["NAV"] = hub[0] + ctx_slots["NAV"]
    return SLOT_RX.sub(lambda m: ctx_slots[m.group(1)], template)


def check_template(template, where, preview=False):
    unknown = sorted({m.group(1) for m in SLOT_RX.finditer(template)} - set(SLOTS))
    if unknown:
        raise SiteError(f"{where}: unknown template slot(s) {unknown} (known: {list(SLOTS)})")
    for need in ("CSP", "CSS", "JS") + (("PREVIEW",) if preview else ()):
        if "{{" + need + "}}" not in template:
            raise SiteError(f"{where}: the template has no {{{{{need}}}}} slot")


def check_links(built, pages_map, draft):
    errs, warns = [], []
    known = {p["path"] for p in pages_map}
    for path, p in built.items():
        for href, ln in p.links:
            u = re.match(r"^([^#?]*)(?:\?[^#]*)?(?:#(.*))?$", href)
            target = posixpath.normpath(posixpath.join(posixpath.dirname(path), u.group(1))) if u.group(1) else path
            frag = u.group(2)
            where = f"{path}: {ln if isinstance(ln, str) else f'line {ln}'}: link {href}"
            if target not in known:
                errs.append(f"{where} points to a page that is not in the site map")
            elif target not in built:
                (warns if draft else errs).append(f"{where} points to {target}, which is not built")
            elif frag and frag not in built[target].ids:   # ids hold top and whats-new too
                errs.append(f"{where}: no heading with that anchor in {target}")
    return errs, warns


def read_manifest(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) and isinstance(data.get("pages"), dict) else None
    except (OSError, ValueError):
        return None


def strip_css_comments(text):
    """Published CSS carries no comments: they are notes for us (tool and project names) and cost bytes."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"[ \t]+(?=\n)", "", re.sub(r"\n[ \t]*(?=\n)", "", text)).lstrip("\n")


def plan_assets(site, errs):
    """{basename: (source path, "assets/<stem>.<hash10>.<ext>", data)} for the kit and site assets, plus the css and js
    link orders."""
    kit_css_text = read_text(KIT_CSS)
    if kit_css_text != kit_css():
        errs.append(f"{KIT_CSS} is not the generated text; run python -I sitekit.py css > assets\\kit.css")
    site_files = [site.path(p, "assets") for p in site.cfg["assets"]]
    sources = [SHARED["house.css"], KIT_CSS, KIT_JS] + site_files + [SHARED["spy.js"], SHARED["menu-toggle.js"]]
    plan = {}
    for src in sources:
        base = os.path.basename(src)
        stem, ext = os.path.splitext(base)
        if ext not in (".css", ".js"):
            errs.append(f"SITE assets: {src} is not a .css or .js file")
            continue
        if base in plan:
            errs.append(f"SITE assets: two assets are named {base}")
            continue
        if not os.path.isfile(src):
            errs.append(f"asset not found: {src}")
            continue
        text = read_text(src)
        if ext == ".css":
            text = strip_css_comments(text)
        data = text.encode("utf-8")
        plan[base] = (src, f"assets/{stem}.{hashlib.sha256(data).hexdigest()[:10]}{ext}", data)
    order_css = ["house.css", "kit.css"] + [os.path.basename(p) for p in site_files if p.endswith(".css")]
    order_js = ["kit.js"] + [os.path.basename(p) for p in site_files if p.endswith(".js")] + ["spy.js", "menu-toggle.js"]
    links = {"css": [plan[b][1] for b in order_css if b in plan], "js": [plan[b][1] for b in order_js if b in plan]}
    return plan, links


def project_modules(project):
    """Names and files of loaded modules whose file is inside the project folder. The kit's own files are skipped: in
    a "." site's CI build they load from the project's vendor\\sitekit\\ (DESIGN 16)."""
    out = {}
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if f and inside(project, f) and not inside(TOOLS, f):
            out[name] = os.path.realpath(f)
    return out


def forget_modules(project):
    """Drop the project's modules from sys.modules, so the next load (or another project) imports them afresh.
    __main__ stays: it is the running script (a thin build.py wrapper, which SITE code lists like any builder)."""
    for name in project_modules(project):
        if name != "__main__":
            sys.modules.pop(name, None)


def local_today():
    """Today's date on this PC's clock, YYYY-MM-DD (not UTC, which runs a day ahead on US evenings; A7 round 10)."""
    return datetime.date.today().isoformat()


def build(project, draft=False, date=None, use_deny=True):
    """Build a site. Returns (errors, warnings, marks, written). Writes nothing when there are errors. use_deny=False
    (build --no-deny) skips tools\\pagekit\\deny.py's list, for the CI build of a "." site, which has no copy of it;
    the site's own deny lists (extra, words, page_deny) still apply (K5 round 3)."""
    site = load_site(project)
    cfg = site.cfg
    errs, warns, marks = [], [], []
    today = date or local_today()
    if not DATE_RX.match(today):
        raise SiteError(f"--date must be YYYY-MM-DD, not {today!r}")
    csp = csp_string(cfg["csp"])
    pages_map = load_pages_map(site)
    spec = {p["path"]: p for p in pages_map}
    news = load_news(site)
    template_path = site.path(cfg["template"], "template") if cfg["template"] else KIT_TEMPLATE
    template = read_text(template_path)
    preview = load_preview(site)
    check_template(template, template_path, preview=bool(preview))
    hub = hub_parts(site)
    mods = mods_panel()
    deny = load_deny() if use_deny else []
    if not use_deny:
        log.warning("--no-deny: the private word list (DENY) is skipped; the site's own deny lists still apply")
    kit = sys.modules[__name__]
    sys.path.insert(0, site.project)
    try:
        tokens = site.hooks["tokens"](kit) if "tokens" in site.hooks else {}
        diagrams = site.hooks["diagrams"](kit) if "diagrams" in site.hooks else {}
        content_dir = site.path(cfg["content"], "content") if cfg["content"] else None
        ctx = markdown.Context(
            required=cfg["front_matter"]["required"], optional=cfg["front_matter"]["optional"],
            code_labels=cfg["code_labels"], callouts=cfg["callouts"], diagrams=diagrams,
            includes_dir=os.path.join(content_dir, "_includes") if content_dir else None,
            examples_dir=os.path.join(site.project, "examples"), draft_marks=cfg["draft_marks"], tokens=tokens,
            example_hint="python -I tools\\sitekit\\sitekit.py examples run " + site.project + os.sep,
            callout_more=cfg["callout_more"])
        built = {}
        if content_dir and os.path.isdir(content_dir):
            for dp, dirs, files in os.walk(content_dir):
                dirs[:] = sorted(d for d in dirs if not (dp == content_dir and d == "_includes"))
                for f in sorted(files):
                    if not f.endswith(".md"):
                        continue
                    full = os.path.join(dp, f)
                    path = os.path.relpath(full, content_dir).replace(os.sep, "/")[:-3] + ".html"
                    if path not in spec:
                        errs.append(f"{full}: not in the site map ({cfg['pages']})")
                        continue
                    log.info("reading %s", full)
                    text, terrs = ctx.fill_tokens(read_text(full), path)
                    errs += terrs
                    p = markdown.parse_page(path, text, ctx)
                    for key in ("title", "group"):
                        if key in p.fm and p.fm[key] != spec[path][key]:
                            p.err(0, f"front matter {key} is '{p.fm[key]}' but the site map says '{spec[path][key]}'")
                        p.fm.setdefault(key, spec[path][key])   # SITE front_matter may make them optional
                    built[path] = p
        elif content_dir:
            errs.append(f"content folder not found: {content_dir}")
        if "pages" in site.hooks:
            for p in site.hooks["pages"](kit) or []:
                if not isinstance(p, Page):
                    errs.append(f"the pages hook returned {type(p).__name__}, not kit.Page")
                    continue
                if p.path not in spec:
                    errs.append(f"{p.path}: the pages hook made a page that is not in the site map")
                    continue
                if p.path in built:
                    errs.append(f"{p.path}: built twice (Markdown and the pages hook)")
                    continue
                p.fm.setdefault("title", spec[p.path]["title"])
                p.fm.setdefault("group", spec[p.path]["group"])
                if not p.fm.get("summary"):
                    p.err(0, "a data page needs fm['summary']")
                built[p.path] = p
        for path, p in sorted(built.items()):
            p.news = news_for(p, news, split_sections(p), ctx)   # before check_links: the items hold links too
            if "facts" in site.hooks:        # a Markdown page's facts: set_facts arguments, or None
                given = site.hooks["facts"](kit, p, spec)
                if given:
                    p.set_facts(**given)
            if path == "index.html" and not (p.facts and p.facts["counts"]):
                p.err(0, "the home page needs its counts (page.set_facts, or the site's facts hook)")
            if "check_page" in site.hooks:   # the site's own page rules; each returned string is an error
                for e in site.hooks["check_page"](kit, p, spec) or []:
                    p.err(0, str(e))
            errs += p.errors
            for where, mk in p.marks:
                marks.append(f"{path}: {where}: {mk}")
                if not draft:
                    errs.append(f"{path}: {where}: {mk} is still present (use --draft to allow it)")
        for path in sorted(set(spec) - set(built)):
            (warns if draft else errs).append(f"{path}: no content file and no data page")
        e, w = check_links(built, pages_map, draft)
        errs += e
        warns += w
        plan, links = plan_assets(site, errs)
        rendered = {}
        if not errs:
            for path, p in sorted(built.items()):
                rendered[path] = render_page(site, p, built, pages_map, template, ctx, links, csp, hub, mods, draft,
                                             preview)
                errs += panel_errors(path, rendered[path])
    finally:
        sys.path.remove(site.project)
        after = dict(site.loaded, **project_modules(site.project))
    allowed = {os.path.realpath(site.site_py)} | {os.path.realpath(site.path(p, "code")) for p in cfg["code"]}
    for name, f in sorted(after.items()):
        if f not in allowed and name == "__main__":
            errs.append(f"the build runs from {f}, which SITE code doesn't list; list the wrapper script in SITE "
                        f"code, so the fingerprint covers it")
        elif f not in allowed:
            errs.append(f"the build loaded {f} (module {name}), which SITE code doesn't list; list every project "
                        f"module the build runs, so the fingerprint covers it")
    forget_modules(site.project)
    try:
        fp = fingerprint(site)          # before anything is written: a missing SITE code file fails here
    except SiteError as e:
        errs.append(str(e))
    skip_ids = skip_lists(site)[1]
    if rendered and skip_ids:
        block_ids = {m.group(1) for doc in rendered.values() for m in re.finditer(
            r'<script type="(?:application/json|text/csv)" id="([^"]*)">', doc)}
        missing = [i for i in skip_ids if i not in block_ids]
        if missing:
            raise SiteError(f"SITE deny skip_data: no page writes a data block with id {missing}; list only ids "
                            f"given to kit.data_block")
    # deny scan of each rendered page (minus the skip_data blocks) and the site's own assets
    for path, doc in sorted(rendered.items()):
        hits = deny_hits(html.unescape(without_skipped_blocks(site, doc)), *deny_terms(site, path, deny))
        if hits:
            errs.append(f"{path}: private terms in the built page (DENY check): {hits}")
    for base, (src, _, data) in sorted(plan.items()):
        if src in [site.path(p, "assets") for p in cfg["assets"]]:
            hits = deny_hits(data.decode("utf-8"), *deny_terms(site, "", deny))
            if hits:
                errs.append(f"{src}: private terms (DENY check): {hits}")
    if errs:
        return errs, warns, marks, []

    out = site.out_dir
    prev = read_manifest(os.path.join(out, "sitekit.json")) or (None if site.in_place else read_manifest(
        os.path.join(site.site_repo_dir, "sitekit.json"))) or {"pages": {}, "files": []}
    manifest_pages, written = {}, []
    for path, doc in sorted(rendered.items()):
        h = sha256_text(doc)
        old = prev["pages"].get(path) if isinstance(prev["pages"].get(path), dict) else {}
        day = old["date"] if old.get("hash") == h and DATE_RX.match(str(old.get("date", ""))) else today
        manifest_pages[path] = {"hash": h, "date": day}
        dest = os.path.join(out, *path.split("/"))
        if write_if_changed(dest, doc.replace(DATE_MARK, day).encode("utf-8")):
            log.info("wrote %s", dest)
        written.append(path)
    asset_files = sorted(v[1] for v in plan.values())
    for _, name, data in plan.values():
        write_if_changed(os.path.join(out, *name.split("/")), data)
    preview_files = []      # the preview image and icon, byte for byte at the site root, unhashed (DESIGN 15)
    for item in ((preview["image"], preview["icon"]) if preview else ()):
        if item:
            write_if_changed(os.path.join(out, item[0]), item[1])
            preview_files.append(item[0])
    now = set(written) | set(asset_files) | set(preview_files) | {".nojekyll"}
    for old in prev.get("files", []) if isinstance(prev.get("files"), list) else []:
        # a page, asset or root preview image an earlier build made (its manifest lists it) and this build no
        # longer makes
        if isinstance(old, str) and old not in now and (old.startswith("assets/") or old.endswith(".html")
                                                        or PREVIEW_IMAGE_RX.match(old)):
            full = os.path.normpath(os.path.join(out, *old.split("/")))
            if inside(out, full) and os.path.isfile(full):
                os.remove(full)
                log.info("removed stale file %s", full)
    write_if_changed(os.path.join(out, ".nojekyll"), b"")
    manifest = {
        "schema": 1, "kit": KIT_VERSION, "fingerprint": fp, "csp": csp,
        "assets": {b: v[1] for b, v in sorted(plan.items())},
        "files": sorted([".nojekyll"] + written + asset_files + preview_files),
        "pages": manifest_pages,
    }
    if "index.html" in built:       # what the hub's card shows (the gate treats it as data, like the page hashes)
        manifest["facts"] = {k: built["index.html"].facts[k] for k in ("game", "counts")}
    text = json.dumps(manifest, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    write_if_changed(os.path.join(out, "sitekit.json"), text.encode("utf-8"))
    return errs, warns, marks, written


# ---------------------------------------------------------------- command line

def cmd_build(a):
    try:
        errs, warns, marks, written = build(a.project, draft=a.draft, date=a.date, use_deny=not a.no_deny)
    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        return 2
    except (SiteError, ValueError, OSError) as e:
        print(f"ERROR: {e}")
        print("BUILD FAILED: 1 error(s); nothing written.")
        return 1
    for w in warns:
        print("warning:", w)
    for m in marks:
        print("marker:", m)
    for e in errs:
        print("ERROR:", e)
    if errs:
        print(f"BUILD FAILED: {len(errs)} error(s); nothing written.")
        return 1
    site = load_site(a.project)
    print(f"RESULT: built {len(written)} page(s) into {site.out_dir}"
          + (f" (draft; {len(marks)} marker(s), {len(warns)} warning(s))" if a.draft else "")
          + (f" ({len(warns)} warning(s))" if warns and not a.draft else ""))
    return 0


def cmd_fingerprint(a):
    try:
        site = load_site(a.project)
        fp = fingerprint(site)
    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        return 2
    except SiteError as e:
        print(f"ERROR: {e}")
        return 1
    print(fp)
    if a.files:
        for g, label, full in fingerprint_files(site):
            print(f"  {g}:{label}  {file_sha(full)[:12]}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sitekit.py", description="Build a public site from a project's site file.")
    ap.add_argument("--verbose", action="store_true", help="log what was read and done on stderr")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the site into the project's out folder")
    b.add_argument("project", help="the project folder that holds site.py")
    b.add_argument("--draft", action="store_true", help="allow draft marks and missing pages")
    b.add_argument("--date", help="use this as today's date (YYYY-MM-DD), for tests")
    b.add_argument("--no-deny", action="store_true", help="skip the private word list, tools\\pagekit\\deny.py (only "
                   "for the CI build of a \".\" site, which has no copy of it); the site's own deny lists still apply")
    b.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    f = sub.add_parser("fingerprint", help="print the kit fingerprint of a project")
    f.add_argument("project")
    f.add_argument("--files", action="store_true", help="also list the files it covers")
    f.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    c = sub.add_parser("check", help="build, then run every check on the output")
    c.add_argument("project")
    c.add_argument("--no-browser", action="store_true", help="skip check_style.py's headless Chrome checks")
    c.add_argument("--all-pages", action="store_true", help="style-check every page, not only the changed ones")
    c.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    g = sub.add_parser("gate", help="classify a site repo push as CONTENT-ONLY or CODE")
    g.add_argument("project")
    g.add_argument("--no-browser", action="store_true", help="classify only; no browser checks and no receipt")
    g.add_argument("--receipt-dir", help="where the content-gate receipt goes (default: tools\\sitestyle\\reviews, "
                   "or the relay receipts folder in a relay step)")
    g.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    ap_ = sub.add_parser("approve", help="record a reviewed fingerprint in reviewed.json")
    ap_.add_argument("project")
    ap_.add_argument("--head", required=True, help="the reviewed site repo commit")
    ap_.add_argument("--dir", action="append", default=[], help="a folder holding the review receipts (repeat for "
                     "more; default the relay receipts folder in a relay step, and "
                     "tools\\sitestyle\\reviews)")
    ap_.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    v = sub.add_parser("vendor", help="copy the kit into a \".\" site's vendor\\sitekit\\ folder")
    v.add_argument("project")
    v.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    sub.add_parser("css", help="print the generated assets\\kit.css")
    e = sub.add_parser("examples", help="make the example outputs of a set file")
    esub = e.add_subparsers(dest="ecmd", required=True)
    er = esub.add_parser("run", help="run a set file's pinned tool, swap names, scan for leaks, write the outputs")
    er.add_argument("set_file", help="<project>\\examples\\<set>.json")
    er.add_argument("--dry-run", action="store_true", help="print what would change and write nothing")
    er.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, stream=sys.stderr,
                        format="sitekit: %(message)s")
    if a.cmd == "build":
        return cmd_build(a)
    if a.cmd == "fingerprint":
        return cmd_fingerprint(a)
    sys.modules.setdefault("sitekit", sys.modules[__name__])   # one copy of this module when run as a script
    if a.cmd == "examples":
        import examples   # the kit's own examples.py, next to this file
        return examples.cmd_run(a)
    if a.cmd == "check":
        import check
        return check.cmd_check(a)
    if a.cmd == "vendor":
        import check
        return check.cmd_vendor(a)
    if a.cmd in ("gate", "approve"):
        import gate
        return gate.cmd_gate(a) if a.cmd == "gate" else gate.cmd_approve(a)
    sys.stdout.buffer.write(kit_css().encode("utf-8"))   # LF line ends on Windows too
    return 0


if __name__ == "__main__":
    sys.exit(main())
