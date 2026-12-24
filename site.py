"""The Tracking Starfield on Nexus Mods site file for SiteKit (DESIGN.md sections 2, 15 and 16 of the kit).

One data page, index.html, built by the pages hook: the numbers come from nmm_page.page_data() (data/ only, no
network), the static Parts 1 to 5 and the About panels from parts.html, the What's new list from news.json, and the
charts are drawn in the browser by style/nmm.js from the page's data block. The page's own style is style/nmm.css.
This repo is its own site repo ("."): the page goes to docs/, which GitHub Pages serves.
Build with python -I build.py (the thin wrapper) or python -I <kit>\\sitekit.py build <this folder>.
"""
import os
import re

import model
import nmm_page

HERE = os.path.dirname(os.path.abspath(__file__))
TOP_ENV = "NEXUS_METRICS_TOP"   # a top_mods.json (or its folder) to preview Part 4 with; build.py --top sets it

SITE = {
    "name": "nexus-mods-metrics",
    "title": "Tracking Starfield on Nexus Mods",
    "url": "https://taosecurity.github.io/NexusModsMetrics/",
    "repo": "https://github.com/taosecurity/NexusModsMetrics",
    "site_repo": ".",
    "out": "docs",
    "content": None,
    "pages": "pages.json",
    "news": "news.json",
    "assets": ["style/nmm.css", "style/nmm.js"],
    # headlines.py imports modtypes (its Star Wars pattern), which imports nexus and collect: nothing runs on import
    "code": ["build.py", "nmm_page.py", "model.py", "headlines.py", "modtypes.py", "nexus.py", "collect.py",
             "parts.html"],
    "data_files": ["data/*.csv", "data/*.json", "news.json"],
    "preview": {"image": "assets/preview.png",
                "alt": "Tracking Starfield on Nexus Mods: Part 1 Mod downloads, Part 2 Mod count, Part 3 Mod types, "
                       "Part 4 Top mods, Part 5 Hot topics",
                "icon": "assets/icon.png"},
    # The Nexus Mods API's own text (other authors' mod and author names) is not checked for private words; our own
    # text is. Astrid Reloaded is one of Richard's released mods, named in What's new.
    "deny": {"page_allow": {"index.html": ["Astrid"], "news.json": ["Astrid"], "site.py": ["Astrid"]},
             "skip_data": ["data/*.csv", "data/*.json", "data"]},
}

SUMMARY = ("Daily download and mod-count growth for the top 15 games on Nexus Mods, with Starfield's projected pass "
           "dates.")
LEDE = ("Parts 1 and 2 track and forecast mod downloads and mod counts for the top 15 games on Nexus Mods, with a "
        "focus on Starfield. Part 3 dives into the types of mods published for Starfield on Nexus Mods. Part 4 lists "
        "Starfield's most downloaded, most endorsed and trending mods. Part 5 tests critics' claims about translations, "
        "Star Wars, character presets and AI content. Updated daily.")

# The menu: (li class, hue, anchor, label). A Part's first line is its group label; the script hides a Part's lines
# (by their li class) when that Part has no data.
PARTS = [
    ("dl", 228, "part-dl", "Part 1 · Mod downloads",
     [("dl-headlines", "Headlines"), ("dl-leaderboard", "Leaderboard"), ("dl-race", "Starfield race"),
      ("dl-all", "All 15 games")]),
    ("mod", 173, "part-mod", "Part 2 · Mod count",
     [("mod-headlines", "Headlines"), ("mod-leaderboard", "Leaderboard"), ("mod-race", "Starfield race"),
      ("mod-all", "All 15 games"), ("mod-new", "New mods per month")]),
    ("type", 262, "part-type", "Part 3 · Mod types",
     [("type-headlines", "Headlines"), ("type-table", "Starfield by type"), ("type-mix", "Mix of new mods"),
      ("type-growth", "Types over time"), ("type-dl", "Downloads by type"), ("type-games", "Across the 15 games")]),
    ("top", 38, "part-top", "Part 4 · Top mods",
     [("top-headlines", "Headlines"), ("top-overall", "Top 10 overall"), ("top-cats", "Top 5 by type"),
      ("top-trending", "Trending this week"), ("top-rising", "Rising new mods"), ("top-authors", "Top authors"),
      ("top-collections", "Collections and modlists"), ("top-conc", "Concentration"),
      ("top-method", "How these are counted")]),
    ("crit", 345, "part-crit", "Part 5 · Hot topics",
     [("crit-headlines", "Headlines"), ("crit-split", "What Starfield's mods are"),
      ("crit-compare", "Compared with other games"), ("crit-trend", "Are they growing?"),
      ("crit-method", "How these are counted")]),
]
ABOUT = [("check", "Forecast check"), ("method", "About this page"), ("adult", "No adult content")]

BANNER = """<div class="parts-key">
    <a class="pk dl" href="#part-dl"><span class="n">Part 1</span><b>Mod downloads</b><span>How often players download the game's mods</span></a>
    <a class="pk mod" href="#part-mod"><span class="n">Part 2</span><b>Mod count</b><span>How many mods modders have published</span></a>
    <a class="pk type" href="#part-type"><span class="n">Part 3</span><b>Mod types</b><span>What kinds of mods, and which kinds are growing</span></a>
    <a class="pk top" href="#part-top"><span class="n">Part 4</span><b>Top mods</b><span>Most downloaded, most endorsed, trending and rising</span></a>
    <a class="pk crit" href="#part-crit"><span class="n">Part 5</span><b>Hot topics</b><span>Translations, Star Wars, presets and AI: testing the critics</span></a>
  </div>
  <div class="issues" id="issues" hidden></div>"""


def menu(kit):
    esc = kit.esc
    out = ['<li><a class="sec" href="#top">Top</a></li>',
           f'<li class="gap"><a class="sec edge h25" href="#{kit.NEWS_ID}">What&#x27;s new</a></li>']
    for cls, hue, anchor, label, subs in PARTS:
        out.append(f'<li class="grp {cls}"><a class="sec edge h{hue}" href="#{anchor}">{esc(label)}</a></li>')
        out += [f'<li class="sub {cls}"><a class="sec sub edge h{hue}" href="#{a}">{esc(t)}</a></li>' for a, t in subs]
    out.append('<li class="grp plain">About</li>')
    out += [f'<li class="sub"><a class="sec sub edge h215" href="#{a}">{esc(t)}</a></li>' for a, t in ABOUT]
    out.append('<li class="key">Updated daily from the Nexus Mods API.</li>')
    return "\n".join(out)


def pages(kit):
    try:
        data, a = nmm_page.page_data(os.environ.get(TOP_ENV) or None)
    except nmm_page.DataError as e:
        raise kit.SiteError(f"nmm_page: {e}") from None
    with open(os.path.join(HERE, "parts.html"), encoding="utf-8") as f:
        parts = f.read()
    p = kit.Page("index.html", {"summary": SUMMARY})
    p.set_slot("NAV", menu(kit))
    p.set_facts(counts=[f"top {len(data['games'])} games"], notes=["Nexus Mods"],
                dates=[f"last snapshot {data['latest_snapshot']}"])
    p.set_slot("LEDE", kit.esc(LEDE))
    p.set_slot("BANNER", BANNER)
    pieces = re.split(r"<!-- about:.*?-->\n", parts)
    if len(pieces) != 3:
        raise kit.SiteError("parts.html needs one '<!-- about: ... -->' line before the About text and one after it")
    body, about, tail = pieces
    p.add(body)
    p.add(kit.about(about, 215, sid="method", rest="The Nexus Mods data and the games' names belong to their owners."))
    p.add(tail)
    p.add(kit.data_block("data", data))
    # the console summary, useful in the Actions log
    dl = a["dl"]
    sf = next(r for r in dl["rows"] if r["domain"] == nmm_page.FOCUS)
    print(f"build: snapshot {a['today']}, Starfield #{sf['rank']} {sf['value'] / 1e6:.1f}M")
    for ps in sorted(dl["passes"], key=lambda ps: ps["gap"])[:4]:
        d = [model.fmt_date(x) for x in ps["dates"]] if ps["dates"] else None
        print(f"   {ps['dir']:4} {ps['name']:32} gap {ps['gap'] / 1e6:6.1f}M  dates {d}")
    return [p]
