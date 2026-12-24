"""The SiteKit Markdown subset (DESIGN.md section 4), lifted from PMTGuide\\build.py.

Front matter, ## and ### headings, paragraphs, lists with one nesting level, pipe tables, fenced code blocks, callouts
(the site's callouts plus :::flow and :::details <label>), @diagram <name>, @include <name>, @example <set>/<id>,
inline code, bold, italic and links (http, https and relative only; no images). All text is HTML-escaped, so content
can never inject markup. Anything else is an error with the file and line.

Python standard library only. sitekit.py builds a Context from the site file and calls parse_page().
"""
import html
import os
import posixpath
import re

NAME_RX = re.compile(r"^[\w-]+(/[\w-]+)*$")          # an @include name: no "..", no drive, no backslash
EXAMPLE_RX = re.compile(r"^([\w-]+)/([\w-]+)$")       # an @example <set>/<id>
INCLUDE_DEPTH = 3


class Context:
    """What the parser needs from the site: allowed front matter keys, code labels, callouts, diagrams, the include
    and example folders, the draft marks and the {ver:...} tokens."""

    def __init__(self, required=("title", "group", "summary"), optional=(), code_labels=None, callouts=None,
                 diagrams=None, includes_dir=None, examples_dir=None, draft_marks=("UNVERIFIED:",), tokens=None,
                 example_hint="sitekit examples run", callout_more=None):
        self.callout_more = dict(callout_more or {})   # {callout: (label, "page.html#anchor" from the site root)}
        self.required = tuple(required)
        self.optional = tuple(optional)
        self.code_labels = dict(code_labels if code_labels is not None else
                                {"cmd": "Command Prompt", "ps": "PowerShell"})
        self.callouts = dict(callouts if callouts is not None else {"note": "Note", "warning": "Warning"})
        self.diagrams = dict(diagrams or {})
        self.includes_dir = includes_dir
        self.examples_dir = examples_dir
        self.draft_marks = tuple(draft_marks)
        self.tokens = dict(tokens or {})
        self.example_hint = example_hint

    def fill_tokens(self, text, where):
        """Replace each {ver:<tool>} with its value. Returns (text, errors). Line count is unchanged."""
        errs = []

        def sub(m):
            key = "ver:" + m.group(1)
            if key not in self.tokens:
                ln = text.count("\n", 0, m.start()) + 1
                errs.append(f"{where}: line {ln}: unknown token {m.group(0)} (the site's tokens hook has no {key})")
                return m.group(0)
            return str(self.tokens[key])
        return VER_TOKEN.sub(sub, text), errs

    def mark_text(self, s):
        """Show draft marks in a visible style (s is already escaped)."""
        for mk in self.draft_marks:
            esc = html.escape(mk)
            s = s.replace(esc, f'<mark class="unv">{esc}</mark>')
        return s


VER_TOKEN = re.compile(r"\{ver:([\w.-]+)\}")
ID_ATTR = re.compile(r"(?<![\w-])id=\"([^\"]+)\"")
NEWS_ID = "whats-new"
# every page has <header id="top">, the What's new panel and the Richard is modding panel
RESERVED_IDS = ("top", NEWS_ID, "richards-mods")
PAGE_SLOTS = ("NAV", "LEDE", "BANNER")   # the slots a data page may fill itself (Page.set_slot)


class Page:
    """One page: parsed from Markdown, or built by a site's pages() hook with section() and add()."""

    def __init__(self, path, fm=None):
        self.path = path
        self.fm = dict(fm or {})
        self.errors = []
        self.warnings = []
        self.items = []        # ("h2"|"h3", inner_html, id, plain_label) or ("html", html)
        self.ids = set(RESERVED_IDS)   # so a heading or section can't take an id the template already uses
        self.links = []        # (href, where)
        self.marks = []        # (where, mark)
        self.includes = []     # the include stack while parsing
        self.slots = {}        # a data page's own header parts and menu (set_slot)
        self.facts = None      # the top line's facts (set_facts)

    def err(self, line, msg):
        if isinstance(line, str):
            self.errors.append(f"{self.path}: {line}: {msg}")
        elif line:
            self.errors.append(f"{self.path}: line {line}: {msg}")
        else:
            self.errors.append(f"{self.path}: {msg}")

    # Helpers for data pages (the pages() hook). The inner HTML comes from site code, which the fingerprint covers.
    def section(self, sid, title, inner_html):
        """Add a ## panel with an id, a plain-text title (escaped here) and its inner HTML."""
        if not re.match(r"^[A-Za-z][\w-]*$", sid or ""):
            raise ValueError(f"{self.path}: bad section id {sid!r}")
        if sid in self.ids:
            raise ValueError(f"{self.path}: section id {sid!r} is used twice or is a kit id {RESERVED_IDS}")
        self.ids.add(sid)
        self.items.append(("h2", html.escape(title), sid, title))
        self.add(inner_html)

    def add(self, inner_html):
        """Add HTML: before the first section it goes in the lead, after it into the current section. Its id
        attributes (kit.table(id=...), kit.data_block, kit.section) become link targets."""
        self.ids.update(ID_ATTR.findall(inner_html))
        self.items.append(("html", inner_html))

    def set_slot(self, name, inner_html):
        """A data page's own HTML for one template slot, in place of the kit's: NAV (the menu's <li> lines, for a
        menu with counts or the page's own hues), LEDE (the inside of that <p> tag; kit.DATE_MARK where the page
        date goes), or BANNER (whole lines under the bylines). The HTML comes from site code, which the fingerprint
        covers; check and gate scan the page as usual. The top line is set_facts."""
        if name not in PAGE_SLOTS:
            raise ValueError(f"{self.path}: set_slot takes one of {PAGE_SLOTS}, not {name!r}")
        if not isinstance(inner_html, str):
            raise ValueError(f"{self.path}: set_slot {name} needs a string")
        if name != "NAV":
            self.ids.update(ID_ATTR.findall(inner_html))
        self.slots[name] = inner_html

    def set_facts(self, game="", counts=(), notes=(), dates=(), counts_id=""):
        """The page's top line, in the one order every site uses: game version, counts, notes, dates, page built.
        All plain text. counts ("1,526 commands") also go in the home page's sitekit.json entry, where the hub's card
        reads them, so a number that changes with every daily or weekly build belongs in dates. counts_id puts an id
        on the counts, for a page whose script recounts them."""
        ver = re.sub(r"^(\d+\.\d+\.\d+)\.0$", r"\1", game)
        if game and not re.match(r"^\d+(\.\d+){2,3}$", ver):
            raise ValueError(f"{self.path}: set_facts game must be a version such as 1.16.244, not {game!r}")
        for name, items in (("counts", counts), ("notes", notes), ("dates", dates)):
            if isinstance(items, str) or not all(isinstance(x, str) and x.strip() for x in items):
                raise ValueError(f"{self.path}: set_facts {name} needs a list of non-empty texts")
        if counts_id:
            self.ids.add(counts_id)
        self.facts = {"game": ver, "counts": list(counts), "notes": list(notes), "dates": list(dates),
                      "counts_id": counts_id}


def unique_id(page, base):
    """base, or base-2, base-3, ... when the page already uses it; recorded in page.ids as a link target."""
    hid, k = base, 2
    while hid in page.ids:
        hid, k = f"{base}-{k}", k + 1
    page.ids.add(hid)
    return hid


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower().replace("'", "").replace("’", "")).strip("-")
    return s or "section"


def rel(from_page, to_page):
    """Relative URL from one site page to another (both site-root paths)."""
    return posixpath.relpath(to_page, posixpath.dirname(from_page) or ".")


# ---------------------------------------------------------------- inline

LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
ITAL = re.compile(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")


def inline(text, page, ln, ctx):
    """Escape text and convert inline code, bold, italic and links."""
    codes = []

    def stash(m):
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    t = re.sub(r"`([^`]+)`", stash, text)
    if "![" in t:
        page.err(ln, "images are not allowed")
    t = html.escape(t, quote=True)
    t = BOLD.sub(r"<strong>\1</strong>", t)
    t = ITAL.sub(r"<em>\1</em>", t)

    def link(m):
        label, raw = m.group(1), html.unescape(m.group(2))
        if "\\" in raw or raw.startswith("//") or (SCHEME.match(raw) and not re.match(r"https?://", raw, re.I)):
            page.err(ln, f"link not allowed (only http, https and relative links): {raw}")
            return label
        if re.match(r"https?://", raw, re.I):
            return f'<a href="{html.escape(raw)}" target="_blank" rel="noopener">{label}</a>'
        page.links.append((raw, ln))
        return f'<a href="{html.escape(raw)}">{label}</a>'

    t = LINK.sub(link, t)
    t = ctx.mark_text(t)
    return re.sub(r"\x00(\d+)\x00",
                  lambda m: "<code>" + ctx.mark_text(html.escape(codes[int(m.group(1))])) + "</code>", t)


# ---------------------------------------------------------------- blocks

ITEM = re.compile(r"^(\s*)([-*]|\d+\.)\s+(.*)$")
HEAD = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")   # a closing run of # needs a space before it ("C#" stays)
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
DIAGRAM = re.compile(r"^@diagram\s+([\w-]+)$")
INCLUDE = re.compile(r"^@include\s+(\S+)$")
EXAMPLE = re.compile(r"^@example\s+(\S+)$")
DIRECTIVE = re.compile(r"^@(diagram|include|example)\b")


def split_row(s):
    s = s.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def starts_block(s, nxt):
    return (s.startswith("```") or s.startswith(":::") or HEAD.match(s) or ITEM.match(s) or DIRECTIVE.match(s)
            or (s.startswith("|") and nxt is not None and TABLE_SEP.match(nxt)))


def render_list(rows, page, ctx):
    """rows: list of (line, indent, marker, text). One nesting level at most."""
    top = []
    for ln, ind, mk, txt in rows:
        if ind >= 2 and top:
            top[-1]["kids"].append((ln, mk, txt))
        else:
            top.append({"ln": ln, "mk": mk, "txt": txt, "kids": []})

    def tag(mk):
        return "ol" if mk[0].isdigit() else "ul"

    out = [f"<{tag(top[0]['mk'])}>"]
    for it in top:
        s = f"<li>{inline(it['txt'], page, it['ln'], ctx)}"
        if it["kids"]:
            s += f"<{tag(it['kids'][0][1])}>" + "".join(
                f"<li>{inline(t, page, ln, ctx)}</li>" for ln, _, t in it["kids"]) + f"</{tag(it['kids'][0][1])}>"
        out.append(s + "</li>")
    out.append(f"</{tag(top[0]['mk'])}>")
    return "".join(out)


def diagram_html(name, page, ln, ctx):
    """An inline SVG figure from the site's diagrams hook (site code, covered by the fingerprint)."""
    if name not in ctx.diagrams:
        page.err(ln, f"unknown diagram '{name}' (known: {', '.join(sorted(ctx.diagrams)) or 'none'})")
        return ""
    svg, cap = ctx.diagrams[name]()
    fid = unique_id(page, f"fig-{name}")   # a link target; the same diagram twice gets fig-<name>-2
    return (f'<figure class="diagram" id="{fid}"><div class="dg-scroll">{svg}</div>'
            f'<figcaption>{html.escape(cap)}</figcaption></figure>')


def example_html(ref, page, ln, ctx):
    """@example <set>/<id>: the file examples\\<set>\\<id>.txt as an escaped text block."""
    m = EXAMPLE_RX.match(ref)
    if not m:
        page.err(ln, f"bad @example '{ref}' (use @example <set>/<id>, letters, digits, _ and - only)")
        return ""
    path = os.path.join(ctx.examples_dir or "", m.group(1), m.group(2) + ".txt")
    if not ctx.examples_dir or not os.path.isfile(path):
        page.err(ln, f"@example {ref}: {path} not found (make it with {ctx.example_hint} "
                     f"examples{os.sep}{m.group(1)}.json)")
        return ""
    with open(path, encoding="utf-8") as f:
        text = f.read().replace("\r\n", "\n").rstrip("\n")
    for mk in ctx.draft_marks:      # an example's text is shown on the page, so its draft marks count (A7 round 9)
        if mk in text:
            page.marks.append((f"line {ln} (@example {ref})", mk))
    return f'<pre class="out"><code>{ctx.mark_text(html.escape(text))}</code></pre>'


def include_lines(name, page, ln, ctx):
    """The lines of _includes\\<name>.md as (where, text) pairs, or None after an error."""
    if not NAME_RX.match(name):
        page.err(ln, f"bad @include name '{name}' (letters, digits, _ and - with / between parts)")
        return None
    if name in page.includes:
        page.err(ln, f"@include {name}: include loop ({' -> '.join(page.includes + [name])})")
        return None
    if len(page.includes) >= INCLUDE_DEPTH:
        page.err(ln, f"@include {name}: includes nest deeper than {INCLUDE_DEPTH}")
        return None
    base = os.path.realpath(ctx.includes_dir or "")
    path = os.path.realpath(os.path.join(base, *name.split("/")) + ".md")
    try:
        outside = not ctx.includes_dir or os.path.commonpath([base, path]) != base
    except ValueError:   # another drive
        outside = True
    if outside:
        page.err(ln, f"@include {name}: outside the _includes folder")
        return None
    if not os.path.isfile(path):
        page.err(ln, f"@include {name}: {path} not found")
        return None
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    src = f"_includes/{name}.md"
    text, terrs = ctx.fill_tokens(raw, f"{page.path} via {src}")
    page.errors += terrs
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[0].strip() == "---":
        page.err(ln, f"@include {name}: an included file has no front matter")
        return None
    out = []
    for i, t in enumerate(lines, 1):
        where = f"{src} line {i}"
        for mk in ctx.draft_marks:
            if mk in t:
                page.marks.append((where, mk))
        out.append((where, t))
    return out


def parse_blocks(lines, page, top, ctx):
    """lines: list of (where, text). Returns a list of items; headings only when top is True."""
    items = []
    i, n = 0, len(lines)
    while i < n:
        ln, raw = lines[i]
        s = raw.strip()
        nxt = lines[i + 1][1] if i + 1 < n else None
        if not s:
            i += 1
        elif s.startswith("```"):
            info = s[3:].strip()
            j, body = i + 1, []
            while j < n and lines[j][1].strip() != "```":
                body.append(lines[j][1])
                j += 1
            if j >= n:
                page.err(ln, "code block is never closed")
                break
            if info != "text" and info not in ctx.code_labels:
                page.err(ln, f"unknown code block type '{info}' (use {', '.join(sorted(ctx.code_labels) + ['text'])})")
            code = ctx.mark_text(html.escape("\n".join(body)))
            if info not in ctx.code_labels:
                items.append(("html", f'<pre class="out"><code>{code}</code></pre>'))
            else:
                lab = html.escape(ctx.code_labels[info])
                items.append(("html",
                              f'<div class="cmd cmd-{info}"><div class="cmdh"><span class="lab">{lab}</span>'
                              f'<button class="copy" type="button" aria-label="Copy this {lab} block">Copy</button>'
                              f'</div><pre><code>{code}</code></pre></div>'))
            i = j + 1
        elif s.startswith(":::"):
            typ = s[3:].strip()
            j = i + 1
            while j < n and lines[j][1].strip() != ":::":
                j += 1
            if j >= n:
                page.err(ln, "callout is never closed")
                break
            inner = lines[i + 1:j]
            if typ == "details" or typ.startswith("details "):
                label = typ[len("details"):].strip()
                if not label:
                    page.err(ln, "a details block needs a label: :::details <what the reader opens>")
                body = "".join(h for k, h, *_ in parse_blocks(inner, page, False, ctx) if k == "html")
                items.append(("html", f'<details class="fold"><summary>{inline(label, page, ln, ctx)}</summary>'
                                      f'<div class="fold-body">{body}</div></details>'))
            elif typ == "flow":
                sub = parse_blocks(inner, page, False, ctx)
                items.append(("html", flow_html(sub, page, ln)))
            elif typ not in ctx.callouts:
                page.err(ln, f"unknown callout type '{typ}'")
            else:
                body = "".join(h for k, h, *_ in parse_blocks(inner, page, False, ctx) if k == "html")
                items.append(("html", f'<div class="callout c-{typ}" role="note"><div class="ct">'
                                      f'{html.escape(ctx.callouts[typ])}</div>{body}{more_html(typ, page, ln, ctx)}'
                                      f'</div>'))
            i = j + 1
        elif DIRECTIVE.match(s):
            m_d, m_i, m_e = DIAGRAM.match(s), INCLUDE.match(s), EXAMPLE.match(s)
            if m_d:
                items.append(("html", diagram_html(m_d.group(1), page, ln, ctx)))
            elif m_i:
                sub = include_lines(m_i.group(1), page, ln, ctx)
                if sub is not None:
                    page.includes.append(m_i.group(1))
                    items += parse_blocks(sub, page, top, ctx)
                    page.includes.pop()
            elif m_e:
                items.append(("html", example_html(m_e.group(1), page, ln, ctx)))
            else:
                page.err(ln, f"bad directive line '{s}'")
            i += 1
        elif HEAD.match(s):
            m = HEAD.match(s)
            lvl, text = len(m.group(1)), m.group(2)
            if lvl not in (2, 3):
                page.err(ln, "only ## and ### headings are allowed")
            elif not top:
                page.err(ln, "headings are not allowed inside a callout")
            else:
                hid = unique_id(page, slug(text))
                items.append((f"h{lvl}", inline(text, page, ln, ctx), hid, re.sub(r"[`*]", "", text)))
            i += 1
        elif s.startswith("|") and nxt is not None and TABLE_SEP.match(nxt):
            head = split_row(s)
            j, rows = i + 2, []
            while j < n and lines[j][1].strip().startswith("|"):
                rows.append((lines[j][0], split_row(lines[j][1])))
                j += 1
            h = "".join(f'<th scope="col">{inline(c, page, ln, ctx)}</th>' for c in head)
            b = []
            for rl, cells in rows:
                if len(cells) != len(head):
                    page.err(rl, f"table row has {len(cells)} cells, header has {len(head)}")
                b.append("<tr>" + "".join(f"<td>{inline(c, page, rl, ctx)}</td>" for c in cells) + "</tr>")
            items.append(("html", f'<div class="scroll"><table><thead><tr>{h}</tr></thead>'
                                  f'<tbody>{"".join(b)}</tbody></table></div>'))
            i = j
        elif ITEM.match(raw):
            rows, j = [], i
            while j < n:
                lj, rj = lines[j]
                m = ITEM.match(rj)
                if (m and not m.group(1) and rows and rows[0][1] == 0
                        and m.group(2)[0].isdigit() != rows[0][2][0].isdigit()):
                    break
                if m:
                    rows.append((lj, len(m.group(1)), m.group(2), m.group(3)))
                elif rj.strip() and rj.startswith("  ") and rows:   # continuation line
                    a = rows[-1]
                    rows[-1] = (a[0], a[1], a[2], a[3] + " " + rj.strip())
                elif not rj.strip() and j + 1 < n and (ITEM.match(lines[j + 1][1])):
                    pass
                else:
                    break
                j += 1
            items.append(("html", render_list(rows, page, ctx)))
            i = j
        else:
            buf, j = [s], i + 1
            while j < n and lines[j][1].strip() and not starts_block(lines[j][1].strip(),
                                                                     lines[j + 1][1] if j + 1 < n else None):
                buf.append(lines[j][1].strip())
                j += 1
            items.append(("html", f"<p>{inline(' '.join(buf), page, ln, ctx)}</p>"))
            i = j
    return items


def more_html(typ, page, ln, ctx):
    """The SITE callout_more link a callout type ends with (the PMT guide's gap callouts link to its Coming next
    list). The target is written from the site root and rebased for this page; it is a checked link like any other."""
    if typ not in ctx.callout_more:
        return ""
    label, target = ctx.callout_more[typ]
    path, _, frag = target.partition("#")
    href = rel(page.path, path) + ("#" + frag if frag else "")
    page.links.append((href, ln))
    return f'<p class="more"><a href="{html.escape(href)}">{html.escape(label)}</a></p>'


def flow_html(sub, page, ln):
    """A :::flow block holds one numbered list: three to six short steps."""
    steps = []
    for k, h, *_ in sub:
        if k == "html" and h.startswith("<ol>"):
            steps = re.findall(r"<li>(.*?)</li>", h)
    if not 3 <= len(steps) <= 6:
        page.err(ln, "a flow block needs a numbered list of three to six steps")
    lis = "".join(f'<li><span class="n">{i}</span>{s}</li>' for i, s in enumerate(steps, 1))
    return f'<ol class="flow">{lis}</ol>'


def parse_page(path, text, ctx):
    """Parse one content file (site path such as manual/p1.html; text with tokens already filled) into a Page."""
    page = Page(path)
    lines = text.replace("\r\n", "\n").split("\n")
    for i, raw in enumerate(lines, 1):
        for mk in ctx.draft_marks:
            if mk in raw:
                page.marks.append((f"line {i}", mk))
    if not lines or lines[0].strip() != "---":
        page.err(1, "the file must start with a front matter block (---)")
        return page
    end = next((k for k in range(1, len(lines)) if lines[k].strip() == "---"), None)
    if end is None:
        page.err(1, "front matter is never closed")
        return page
    known = ctx.required + ctx.optional
    for k in range(1, end):
        if not lines[k].strip():
            continue
        m = re.match(r"^([a-z]+):\s*(.*)$", lines[k])
        if not m:
            page.err(k + 1, "bad front matter line")
        elif m.group(1) not in known:
            page.err(k + 1, f"unknown front matter key '{m.group(1)}'")
        else:
            page.fm[m.group(1)] = m.group(2).strip()
    for key in ctx.required:
        if not page.fm.get(key):
            page.err(0, f"front matter is missing '{key}'")
    page.items = parse_blocks([(k + 1, lines[k]) for k in range(end + 1, len(lines))], page, True, ctx)
    return page
