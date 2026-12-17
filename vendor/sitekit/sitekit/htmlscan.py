"""SiteKit htmlscan: one html.parser walk over a page, shared by `sitekit check` and `sitekit gate` (DESIGN.md 8.4, 10).

scan(text, path, assets=..., csp=..., images=...) returns a Scan with:
  .inert      reasons the page is not inert output (a tag, script, link, meta or attribute the kit doesn't allow);
              an empty list means the page can't run anything but the kit's own listed assets
  .wellformed problems with the page's structure (doctype, <html lang>, tags closing in order, repeated ids or
              attributes, exactly one <h1>)
  .ids        every id on the page
  .urls       [(line, tag, attribute, url, raw)] for every href and src: url as the browser reads it (unescaped,
              whitespace and control characters removed), raw as written (unescaped)

When in doubt the scan reports a problem: the gate turns any inert reason into CODE. Python standard library only.
"""
import html.parser
import posixpath
import re

TEXT_TAGS = set("html head meta title link body div nav main header footer section article aside h1 h2 h3 h4 h5 h6 "
                "p ul ol li a strong em b i code pre kbd mark small sub sup br hr span blockquote table thead tbody "
                "tfoot tr th td caption details summary figure figcaption button input label select option img "
                "script".split())
SVG_TAGS = set("svg g path rect circle ellipse line polyline polygon text tspan title desc defs marker lineargradient "
               "radialgradient stop clippath".split())
ALLOWED_TAGS = TEXT_TAGS | SVG_TAGS
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
BAD_ATTRS = {"style", "srcdoc", "formaction", "action", "xlink:href", "srcset", "ping", "background", "poster"}
DATA_TYPES = ("application/json", "text/csv")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")
SCHEME_RX = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
STRIP_RX = re.compile(r"[\x00-\x20\x7f]")
# link-preview tags (DESIGN.md 15): each at most once, directly inside <head>
OG_PROPS = ("og:type", "og:site_name", "og:title", "og:description", "og:url", "og:image", "og:image:width",
            "og:image:height", "og:image:alt")
TWITTER_CARDS = ("summary_large_image", "summary")
SIZE_RX = re.compile(r"^\d{1,5}$")


def clean_url(value):
    """The URL as a browser reads it: whitespace and control characters removed (attribute values are already
    unescaped by html.parser)."""
    return STRIP_RX.sub("", value or "")


def url_kind(url):
    """'fragment', 'relative', 'external' (http, https), 'mailto', or 'bad:<why>'."""
    if url.startswith("#"):
        return "fragment"
    m = SCHEME_RX.match(url)
    if m:
        scheme = m.group(1).lower()
        if scheme in ("http", "https"):
            return "external"
        if scheme == "mailto":
            return "mailto"
        return f"bad:{scheme}: URL"
    if url.replace("\\", "/").startswith("//"):
        return "bad:protocol-relative URL"
    if "\\" in url:
        return "bad:backslash in a relative URL"
    if not url:
        return "bad:empty URL"
    return "relative"


def resolve(page_path, url):
    """The site-root path a relative URL names from page_path (query and fragment dropped), or None when it climbs
    out of the site."""
    from urllib.parse import unquote
    part = re.split(r"[?#]", url, maxsplit=1)[0]
    if not part:
        return page_path
    target = posixpath.normpath(posixpath.join(posixpath.dirname(page_path), unquote(part)))
    if target.startswith("../") or target == ".." or target.startswith("/"):
        return None
    return target


class Scan(html.parser.HTMLParser):
    def __init__(self, path, assets=None, csp=None, images=None, site_url=None):
        super().__init__(convert_charrefs=True)
        self.path = path
        self.assets = set(assets or ())     # site-root paths of the manifest's assets
        self.csp = csp
        self.images = images                # site-root paths of the image files in the repo (None: not checked)
        self.site_url = site_url            # SITE url (ends with /); None: every og:url and og:image is CODE
        self.preview_seen = set()           # og:* properties, twitter:card and the icon link seen so far
        self.inert, self.wellformed = [], []
        self.ids, self.urls = set(), []
        self.stack = []
        self.doctype = False
        self.lang = False
        self.h1 = 0
        self.csp_metas = 0
        self.charsets = 0
        self.linked = False                 # a <link> or <script> was seen (the CSP meta must come before)
        self.script = None                  # (line, kind) of the open <script>
        self.script_body = []
        self.title = None                   # line of an open <title> outside <head> (an SVG title), else None
        self.title_body = []

    def where(self):
        return f"{self.path}: line {self.getpos()[0]}"

    def bad(self, why):
        self.inert.append(f"{self.where()}: {why}")

    def malformed(self, why):
        self.wellformed.append(f"{self.where()}: {why}")

    # ---------------------------------------------------------------- tags
    def handle_decl(self, decl):
        if decl.lower().strip() == "doctype html":
            self.doctype = True
        else:
            self.malformed(f"unexpected declaration <!{decl}>")

    def unknown_decl(self, data):
        self.bad(f"markup declaration <![{data[:20]}")

    def handle_pi(self, data):
        self.bad(f"processing instruction <?{data[:20]}")

    def handle_startendtag(self, tag, attrs):
        self.start(tag, attrs, closed=True)

    def handle_starttag(self, tag, attrs):
        self.start(tag, attrs, closed=False)

    def start(self, tag, attrs, closed):
        names = [n for n, _ in attrs]
        dup = sorted({n for n in names if names.count(n) > 1})
        if dup:
            self.malformed(f"<{tag}> repeats attribute(s) {dup}")
        a = {n: (v if v is not None else "") for n, v in attrs}
        if tag not in ALLOWED_TAGS:
            self.bad(f"tag <{tag}> is not allowed")
        self.check_attrs(tag, a)
        if "id" in a:
            if a["id"] in self.ids:
                self.malformed(f"id {a['id']!r} repeats")
            self.ids.add(a["id"])
        if tag == "html" and a.get("lang", "").strip():
            self.lang = True
        if "svg" in self.stack and tag == "script":
            # html.parser reads a script body as text; inside <svg> a browser parses it as markup
            self.bad("a <script> inside <svg>")
        if tag == "title" and self.stack != ["html", "head"] and not closed:
            # html.parser reads a title as text; inside <svg> a browser parses it as markup
            self.title, self.title_body = self.getpos()[0], []
        if tag == "h1":
            self.h1 += 1
        if tag == "meta":
            self.check_meta(a)
        elif tag == "link":
            self.check_link(a)
        elif tag == "script":
            self.check_script(a)
        elif tag == "img":
            self.check_img(a)
        if tag in VOID or closed:
            if tag == "script":     # a browser ignores the / and reads what follows as the script body
                self.bad("a self-closing <script/>")
                self.end_script()
            return
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag == "script":
            self.end_script()
        if tag == "title":
            self.end_title()
        if tag in VOID:
            self.malformed(f"end tag </{tag}> for a void tag")
            return
        if not self.stack or self.stack[-1] != tag:
            self.malformed(f"</{tag}> closes {('<' + self.stack[-1] + '>') if self.stack else 'nothing'}")
            if tag in self.stack:     # recover: drop to the matching open tag
                while self.stack.pop() != tag:
                    pass
            return
        self.stack.pop()

    def handle_data(self, data):
        if self.script is not None:
            self.script_body.append(data)
        if self.title is not None:
            self.title_body.append(data)

    def handle_comment(self, data):
        if self.script is not None:
            self.script_body.append("<!--" + data)
        if self.title is not None:
            self.title_body.append("<!--" + data)

    # ---------------------------------------------------------------- rules
    def check_attrs(self, tag, a):
        for name, value in a.items():
            if name.startswith("on"):
                self.bad(f"<{tag}> has an event handler attribute {name}")
            elif name in BAD_ATTRS:
                self.bad(f"<{tag}> has a {name} attribute")
        for name in ("href", "src"):
            if name not in a:
                continue
            url = clean_url(a[name])
            self.urls.append((self.getpos()[0], tag, name, url, a[name]))
            kind = url_kind(url)
            if kind.startswith("bad:"):
                self.bad(f"<{tag} {name}> is a {kind[4:]} ({a[name][:60]!r})")

    def check_meta(self, a):
        keys = set(a)
        if keys == {"charset"}:
            self.charsets += 1             # the gate reads pages as UTF-8, so the browser must too
            if (a["charset"] or "").strip().lower() != "utf-8" or self.charsets > 1:
                self.bad(f"a charset meta other than one utf-8 ({a['charset']!r})")
            return
        if keys == {"name", "content"} and a["name"].lower() in ("viewport", "description"):
            return
        if keys == {"http-equiv", "content"} and a["http-equiv"].lower() == "content-security-policy":
            self.csp_metas += 1
            if self.csp_metas > 1:
                self.bad("a second Content-Security-Policy meta")
            if self.linked:
                self.bad("the Content-Security-Policy meta comes after a <link> or <script>")
            if self.stack != ["html", "head"]:     # a browser ignores a CSP meta outside <head>
                self.bad("the Content-Security-Policy meta is not directly inside <head>")
            if self.csp is None or a["content"] != self.csp:
                self.bad("the Content-Security-Policy is not the manifest's")
            return
        if keys == {"property", "content"} and a["property"] in OG_PROPS:
            self.check_og(a["property"], a["content"])
            return
        if keys == {"name", "content"} and a["name"] == "twitter:card":
            if self.preview_once("twitter:card") and a["content"] not in TWITTER_CARDS:
                self.bad(f"<meta name=twitter:card> content {a['content'][:40]!r} is not {' or '.join(TWITTER_CARDS)}")
            return
        self.bad(f"<meta {' '.join(sorted(keys))}> is not allowed")

    def preview_once(self, key):
        """False (and a reason) when a link-preview tag repeats or is not directly inside <head>."""
        if self.stack != ["html", "head"]:
            self.bad(f"the {key} tag is not directly inside <head>")
            return False
        if key in self.preview_seen:
            self.bad(f"a second {key} tag")
            return False
        self.preview_seen.add(key)
        return True

    def site_image(self, url):
        """True when url is https:// on the site's own URL and names an image file in the site."""
        if not self.site_url or not url.startswith("https://") or not url.startswith(self.site_url):
            return False
        rest = url[len(self.site_url):]
        target = resolve("index.html", rest) if rest and url_kind(rest) == "relative" else None
        return (target is not None and target.lower().endswith(IMAGE_EXT)
                and (self.images is None or target in self.images))

    def check_og(self, prop, content):
        if not self.preview_once(prop):
            return
        url = clean_url(content)
        if prop == "og:type" and content != "website":
            self.bad(f"<meta property=og:type> content {content[:40]!r} is not website")
        elif prop == "og:url" and not (self.site_url and url.startswith("https://") and url.startswith(self.site_url)):
            self.bad(f"<meta property=og:url> {url[:80]!r} is not an https:// URL on the site's own URL")
        elif prop == "og:image" and not self.site_image(url):
            self.bad(f"<meta property=og:image> {url[:80]!r} is not an image file in the site on its own https:// URL")
        elif prop in ("og:image:width", "og:image:height") and not SIZE_RX.match(content):
            self.bad(f"<meta property={prop}> content {content[:40]!r} is not 1 to 5 digits")

    def check_link(self, a):
        self.linked = True
        rel, href = a.get("rel", "").strip().lower(), clean_url(a.get("href", ""))
        if set(a) != {"rel", "href"}:
            self.bad(f"<link> may carry only rel and href, not {sorted(a)}")
        elif rel == "stylesheet":
            if url_kind(href) != "relative" or resolve(self.path, href) not in self.assets:
                self.bad(f"<link rel=stylesheet> to {href!r}, which is not a manifest asset")
        elif rel == "canonical":
            if not href.startswith("https://"):
                self.bad(f"<link rel=canonical> to {href!r} is not https://")
        elif rel == "icon":
            if self.preview_once("icon"):
                target = resolve(self.path, href) if url_kind(href) == "relative" else None
                if target is None or not target.lower().endswith(".png"):
                    self.bad(f"<link rel=icon> to {href[:80]!r} is not a relative path to a .png in the site")
                elif self.images is not None and target not in self.images:
                    self.bad(f"<link rel=icon> to {href[:80]!r} names no image in the site")
        else:
            self.bad(f"<link rel={rel!r}> is not allowed")

    def check_script(self, a):
        self.linked = True
        if set(a) == {"src"}:
            src = clean_url(a["src"])
            if url_kind(src) != "relative" or resolve(self.path, src) not in self.assets:
                self.bad(f"<script src> {src!r} is not a manifest asset")
            kind = "src"
        elif set(a) == {"type", "id"} and a["type"] in DATA_TYPES and a["id"]:
            kind = "data"
        else:
            self.bad(f"<script> must be <script src> or a data block (type application/json or text/csv, and an id), "
                     f"not {sorted(a.items())}")
            kind = "bad"
        self.script = (self.getpos()[0], kind)
        self.script_body = []

    def end_script(self):
        if self.script is None:
            return
        line, kind = self.script
        body = "".join(self.script_body)
        if kind == "src" and body.strip():
            self.inert.append(f"{self.path}: line {line}: <script src> has a body")
        if kind == "data" and ("<!--" in body or "</script" in body.lower()):
            self.inert.append(f"{self.path}: line {line}: a data block holds <!-- or </script")
        self.script = None
        self.script_body = []

    def end_title(self):
        if self.title is None:
            return
        if "<" in "".join(self.title_body):
            self.inert.append(f"{self.path}: line {self.title}: a <title> outside <head> holds <")
        self.title = None
        self.title_body = []

    def check_img(self, a):
        src = clean_url(a.get("src", ""))
        target = resolve(self.path, src) if url_kind(src) == "relative" else None
        if target is None or not target.lower().endswith(IMAGE_EXT):
            self.bad(f"<img src> {src!r} must be a relative path to an image file")
        elif self.images is not None and target not in self.images:
            self.bad(f"<img src> {src!r} names no image in the site")

    def finish(self):
        self.close()
        if self.script is not None:
            self.end_script()
            self.malformed("a <script> is not closed")
        if self.title is not None:
            self.end_title()
            self.malformed("a <title> is not closed")
        if self.csp_metas == 0:
            self.inert.append(f"{self.path}: no Content-Security-Policy meta")
        if not self.doctype:
            self.wellformed.append(f"{self.path}: no <!doctype html>")
        if not self.lang:
            self.wellformed.append(f"{self.path}: no <html lang>")
        if self.h1 != 1:
            self.wellformed.append(f"{self.path}: {self.h1} <h1> tags (one is needed)")
        if self.stack:
            self.wellformed.append(f"{self.path}: tag(s) not closed at the end: {self.stack}")
        return self


def scan(text, path, assets=None, csp=None, images=None, site_url=None):
    """Scan one page's whole text. path is its site-root path (for relative URLs and messages). site_url is SITE url,
    which og:url and og:image must start with."""
    s = Scan(path, assets=assets, csp=csp, images=images, site_url=site_url)
    s.feed(text)
    return s.finish()
