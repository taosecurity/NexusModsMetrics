"""The page's data for Tracking Starfield on Nexus Mods: the numbers, forecasts and headlines behind every chart.

site.py (the page build) calls page_data(), which only reads data/. record.py (the daily GitHub Actions run, after the
collect steps) calls record(), which writes today's forecasts to data/forecasts.csv and today's headlines to
data/headlines.json; the page compares with them for the Forecast check and the New marks. No network.
"""
import csv
import datetime
import json
import os

import headlines
import model

HERE = os.path.dirname(os.path.abspath(__file__))

FORECASTS = os.path.join(HERE, "data", "forecasts.csv")
TOP_JSON = os.path.join(HERE, "data", "top_mods.json")
FOCUS = "starfield"
FC_FIELDS = ["built", "metric", "domain", "name", "dir", "earliest", "likely", "latest"]


def log_forecasts(today, dl, mods, write=True):
    """Record today's pass-date forecasts once per day (for the Forecast check section).
    Local builds (write=False) only read the log, so they never clash with the daily GitHub commit."""
    rows = []
    if os.path.exists(FORECASTS):
        with open(FORECASTS, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    if not write:
        return rows
    rows = [r for r in rows if r["built"] != today]
    for metric, res in (("downloads", dl), ("mods", mods)):
        for p in res["passes"]:
            if not p["known"] or not p["dates"]:
                continue
            e, l, la = (model.fmt_date(d) for d in p["dates"])
            if not l:
                continue
            rows.append({"built": today, "metric": metric, "domain": p["domain"], "name": p["name"], "dir": p["dir"],
                         "earliest": e or "", "likely": l, "latest": la or ""})
    rows.sort(key=lambda r: (r["built"], r["metric"], r["domain"]))
    with open(FORECASTS, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FC_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return rows


def check_table(rows):
    """First vs latest forecast for each event that has been forecast on at least two different days."""
    by = {}
    for r in rows:
        by.setdefault((r["metric"], r["domain"], r["dir"]), []).append(r)
    out = []
    for (metric, dom, d), rs in sorted(by.items()):
        rs.sort(key=lambda r: r["built"])
        if len({r["built"] for r in rs}) < 2:
            continue
        a, b = rs[0], rs[-1]
        drift = (datetime.date.fromisoformat(b["likely"]) - datetime.date.fromisoformat(a["likely"])).days
        what = "downloads" if metric == "downloads" else "mod count"
        event = (f"Starfield passes {a['name']}" if d == "up" else f"{a['name']} passes Starfield") + f" ({what})"
        out.append({"event": event, "first_on": a["built"], "first": a["likely"], "last_on": b["built"],
                    "last": b["likely"], "drift": drift})
    return out


def backtest():
    """Check the method on the hand-recorded data: as of 2026-09-26, when did it say Starfield passes Fallout 3?"""
    as_of = datetime.date(2026, 9, 26)
    data = model.load(as_of)
    dl = data["downloads"]
    if "fallout3" not in dl or FOCUS not in dl:
        return None
    ranked = sorted((d for d in ("witcher3", FOCUS, "fallout3", "mountandblade2bannerlord", "morrowind") if d in dl),
                    key=lambda d: -dl[d][-1][1])
    res = model.analyse(dl, data["names"], ranked, FOCUS)
    p = next((p for p in res["passes"] if p["domain"] == "fallout3" and p["dir"] == "up"), None)
    if not p or not p["dates"]:
        return None
    # When did it really happen? First recorded date where Starfield was ahead.
    full = model.load()["downloads"]
    fo3 = dict(full["fallout3"])
    actual = None
    prev = None
    for d, v in full[FOCUS]:
        if d in fo3 and v > fo3[d]:
            actual = (prev, d)
            break
        if d in fo3:
            prev = d
    act = (f"In fact Starfield was behind on {actual[0]} and ahead by {actual[1]}." if actual and actual[0]
           else "The actual pass date isn't in the data yet.")
    e, l, la = (model.fmt_date(d) for d in p["dates"])
    return {"as_of": as_of.isoformat(), "name": "Fallout 3", "earliest": e, "likely": l, "latest": la, "actual": act}


TYPES_JSON = os.path.join(HERE, "data", "types.json")
CAT_DL = os.path.join(HERE, "data", "category_downloads.csv")
TOP_TYPES = 7  # categories drawn in colour; the rest fold into "Other"


def types_section():
    """Mod types (Nexus categories): Starfield's mix and trends, plus each tracked game's biggest and fastest-growing type."""
    if not os.path.exists(TYPES_JSON):
        return None
    with open(TYPES_JSON, encoding="utf-8") as f:
        tj = json.load(f)
    g = tj["games"].get(FOCUS)
    if not g:
        return None
    w = g["windows"]
    now = w["0"]
    total = sum(now.values())
    new = {k: {d: now.get(k, 0) - w[d].get(k, 0) for d in ("30", "90", "365")} for k in now}
    total_new90 = sum(v["90"] for v in new.values()) or 1

    # downloads per category: latest weekly snapshot, and the gain since the previous one
    dl_snaps = {}
    if os.path.exists(CAT_DL):
        with open(CAT_DL, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                dl_snaps.setdefault(r["date"], {})[r["category"]] = r
    snap_dates = sorted(dl_snaps)
    latest = dl_snaps[snap_dates[-1]] if snap_dates else {}
    prev_date = next((d for d in reversed(snap_dates[:-1])
                      if (datetime.date.fromisoformat(snap_dates[-1]) - datetime.date.fromisoformat(d)).days >= 6), None)
    prev = dl_snaps.get(prev_date, {})
    dl_total = sum(int(r["downloads"]) for r in latest.values()) or 1
    dl_new_total = sum(int(r["new90_downloads"]) for r in latest.values()) or 1

    rows = []
    for k in sorted(now, key=lambda c: -now[c]):
        n = now[k]
        d = latest.get(k)
        dls = int(d["downloads"]) if d else None
        rows.append({
            "name": k, "mods": n, "share": n / total * 100 if total else 0,
            "new30": new[k]["30"], "new90": new[k]["90"], "new365": new[k]["365"],
            "pct_month": (new[k]["90"] / 3.0) / (n - new[k]["90"]) * 100 if n - new[k]["90"] > 0 else None,
            "share_new90": new[k]["90"] / total_new90 * 100,
            "downloads": dls, "dl_share": dls / dl_total * 100 if d else None,
            "avg_dl": dls / n if d and n else None,
            "new90_downloads": int(d["new90_downloads"]) if d else None,
            "new90_dl_share": int(d["new90_downloads"]) / dl_new_total * 100 if d else None,
            "dl_gain": (dls - int(prev[k]["downloads"])) if d and k in prev else None,
        })
    for r in rows:
        r["trend"] = r["share_new90"] - r["share"]

    top = [r["name"] for r in rows[:TOP_TYPES]]
    monthly = tj.get("focus_monthly", [])
    # cumulative mods per top type (+ Other), month by month, then today's count
    lines = {k: [] for k in top + ["Other"]}
    points = monthly + [[tj["date"], now]]
    for date, counts in points:
        for k in top:
            lines[k].append([date, counts.get(k, 0)])
        lines["Other"].append([date, sum(v for c, v in counts.items() if c not in top)])
    # new mods per quarter by type (share of each quarter's new mods)
    qstarts = [(date, counts) for date, counts in monthly if date[5:7] in ("01", "04", "07", "10")]
    quarters = []
    for i in range(len(qstarts)):
        start, c0 = qstarts[i]
        end, c1, partial = (qstarts[i + 1][0], qstarts[i + 1][1], False) if i + 1 < len(qstarts) else (tj["date"], now, True)
        per = {k: c1.get(k, 0) - c0.get(k, 0) for k in top}
        per["Other"] = sum(v for c, v in c1.items() if c not in top) - sum(v for c, v in c0.items() if c not in top)
        quarters.append({"start": start, "partial": partial, "counts": per, "total": sum(per.values())})
    # first quarter (the launch months before the first quarter boundary)
    if monthly and qstarts and monthly[0][0] < qstarts[0][0]:
        c0, c1 = monthly[0][1], qstarts[0][1]
        per = {k: c1.get(k, 0) - c0.get(k, 0) for k in top}
        per["Other"] = sum(v for c, v in c1.items() if c not in top) - sum(v for c, v in c0.items() if c not in top)
        quarters.insert(0, {"start": monthly[0][0], "partial": False, "counts": per, "total": sum(per.values())})

    games = []
    for dom, gg in tj["games"].items():
        n0, n90 = gg["windows"]["0"], gg["windows"]["90"]
        tot = sum(n0.values()) or 1
        newc = {k: n0[k] - n90.get(k, 0) for k in n0}
        tn = sum(newc.values())
        big = max(n0, key=n0.get) if n0 else None
        fast = max(newc, key=newc.get) if newc else None
        rising = max((k for k in n0 if newc[k] >= 20), key=lambda k: newc[k] / (tn or 1) - n0[k] / tot, default=None)
        games.append({"domain": dom, "name": gg["name"], "categories": len(n0),
                      "biggest": big, "biggest_share": n0[big] / tot * 100 if big else None,
                      "fastest": fast, "fastest_new": newc.get(fast, 0), "fastest_share": newc.get(fast, 0) / (tn or 1) * 100,
                      "rising": rising, "rising_gap": (newc[rising] / (tn or 1) - n0[rising] / tot) * 100 if rising else None,
                      "new90": tn})
    # every type's monthly history (for the type picker); "_total" lets the page draw "all other types"
    all_lines = {k: [[date, counts.get(k, 0)] for date, counts in points] for k in now}
    all_lines["_total"] = [[date, sum(counts.values())] for date, counts in points]
    return {"date": tj["date"], "total": total, "rows": rows, "top": top, "lines": lines, "all_lines": all_lines, "quarters": quarters,
            "dl_date": snap_dates[-1] if snap_dates else None, "dl_prev": prev_date, "games": games}


CRITICS_DL = os.path.join(HERE, "data", "critics_downloads.csv")
TRANSLATION = "Translation"
FRANCHISE = "Related to Movies/TV/Books/Other Games"


def top_section(path=None):
    """Part 4: top mods. Read as collected by topmods.py (lists are already free of adult-flagged mods)."""
    path = path or TOP_JSON
    if os.path.isdir(path):
        path = os.path.join(path, "top_mods.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def critics_section():
    """Part 5: translations and Star Wars. Shares of Starfield's mods and downloads, the 15-game comparison, and the
    trend in new mods."""
    if not os.path.exists(TYPES_JSON):
        return None
    with open(TYPES_JSON, encoding="utf-8") as f:
        tj = json.load(f)
    g = tj["games"].get(FOCUS)
    if not g or "tags" not in g:
        return None
    t0, t90 = g["tags"]["0"], g["tags"]["90"]
    total = t0["_total"]
    sw = tj.get("starwars") or {}
    sw_n = sw.get("count", 0)
    sw_tr = sw.get("translations", 0)
    neither = total - t0[TRANSLATION] - sw_n + sw_tr

    def share(tags_now, tags_then, key):
        new = tags_now["_total"] - tags_then["_total"]
        return (tags_now[key] - tags_then[key]) / new * 100 if new > 0 else None

    games = []
    for dom, gg in tj["games"].items():
        if "tags" not in gg:
            continue
        a, b = gg["tags"]["0"], gg["tags"]["90"]
        row = {"domain": dom, "name": gg["name"], "mods": a["_total"]}
        for key, tag in (("translation", TRANSLATION), ("franchise", FRANCHISE), ("presets", "presets"), ("ai", "ai")):
            if tag in a:
                row[key] = a[tag] / a["_total"] * 100 if a["_total"] else 0
                row[key + "_new90"] = share(a, b, tag) if tag in b else None
        games.append(row)
    for key in ("translation", "franchise", "presets", "ai"):
        if not all(key in r for r in games):
            continue
        for i, row in enumerate(sorted(games, key=lambda r: -r[key])):
            row[key + "_rank"] = i + 1

    # quarterly shares of new Starfield mods
    mt = tj.get("focus_monthly_tags", [])
    swm = sw.get("monthly_new", {})
    quarters = []
    qs = [(d, c) for d, c in mt if d[5:7] in ("01", "04", "07", "10")]
    if qs and mt[0][0] < qs[0][0]:       # the launch month, before the first full quarter
        qs.insert(0, mt[0])
    for i in range(len(qs)):
        start, a = qs[i]
        end, b, partial = (qs[i + 1][0], qs[i + 1][1], False) if i + 1 < len(qs) else (tj["date"], t0, True)
        new = b["_total"] - a["_total"]
        if new <= 0:
            continue
        sw_q = sum(v for k, v in swm.items() if start[:7] <= k and (partial or k < end[:7]))
        q = {"start": start, "partial": partial, "new": new,
             "translation": (b[TRANSLATION] - a[TRANSLATION]) / new * 100,
             "franchise": (b[FRANCHISE] - a[FRANCHISE]) / new * 100,
             "starwars": sw_q / new * 100}
        for gk in ("presets", "ai"):
            if gk in a and gk in b:
                q[gk] = (b[gk] - a[gk]) / new * 100
        quarters.append(q)

    dl = {}
    if os.path.exists(CRITICS_DL):
        with open(CRITICS_DL, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if rows:
            last = max(r["date"] for r in rows)
            dl = {r["group"]: {k: int(r[k]) for k in ("mods", "downloads", "new90_mods", "new90_downloads")}
                  for r in rows if r["date"] == last}
            dl["_date"] = last
    return {"date": tj["date"], "total": total, "translation": t0[TRANSLATION], "franchise": t0[FRANCHISE],
            "starwars": sw_n, "starwars_translations": sw_tr, "starwars_franchise_tagged": sw.get("franchise_tagged", 0),
            "neither": neither, "translation_new90": share(t0, t90, TRANSLATION), "franchise_new90": share(t0, t90, FRANCHISE),
            "presets": t0.get("presets"), "ai": t0.get("ai"),
            "presets_new90": share(t0, t90, "presets") if "presets" in t0 and "presets" in t90 else None,
            "ai_new90": share(t0, t90, "ai") if "ai" in t0 and "ai" in t90 else None,
            "games": games, "quarters": quarters, "downloads": dl, "sw_terms": list((sw.get("per_term") or {}).keys())}


HL_PATH = os.path.join(HERE, "data", "headlines.json")
HL_KEEP = 30   # days of headline history kept


def mark_new(today_hl, history, snapshot):
    """Mark each headline new (its key wasn't in the previous report for that Part).
    history = {snapshot date: {part: [{"k", "t"}]}}; the previous report is the latest date before `snapshot`,
    so a second run on the same day still compares with the day before.
    Returns {part: {"prev": date or None, "items": [{"k", "t", "new"}]}}."""
    prev = max((d for d in history if d < snapshot), default=None)
    out = {}
    for part, items in today_hl.items():
        # older history saved plain strings: such a headline is its own key
        before = {h if isinstance(h, str) else h["k"] for h in history[prev].get(part, [])} if prev else set()
        out[part] = {"prev": prev, "items": [dict(h, new=bool(prev) and h["k"] not in before) for h in items]}
    return out


def save_headlines(today_hl, history, snapshot, path=HL_PATH):
    history = dict(history)
    history[snapshot] = today_hl
    keep = sorted(history)[-HL_KEEP:]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({d: history[d] for d in keep}, f, indent=1, ensure_ascii=False)
        f.write("\n")


def jsonable(res):
    out = {"rows": [], "passes": [], "unknown": res["unknown"]}
    for r in res["rows"]:
        r = dict(r)
        r["speed"] = list(r["speed"]) if r["speed"] else None
        r["proj_rank"] = {str(k): v for k, v in r["proj_rank"].items()}
        out["rows"].append(r)
    for p in res["passes"]:
        p = dict(p)
        p["dates"] = [model.fmt_date(d) for d in p["dates"]] if p["dates"] else None
        out["passes"].append(p)
    return out


ISSUES = os.path.join(HERE, "data", "issues.csv")


class DataError(Exception):
    """The data can't make the page (no snapshot yet, or Starfield missing from the top games)."""


def analyse(top=None):
    """Everything the page and the record step share: the ranking, both forecasts, Parts 3 to 5 and today's headlines.
    top: a top_mods.json (or its folder) to use instead of data/top_mods.json (previews)."""
    data = model.load()
    if not data["latest_snapshot"]:
        raise DataError("no API snapshot yet; run collect.py first")
    ranked = model.current_ranking(data)[:model.TOP_N]
    if FOCUS not in ranked:
        raise DataError(f"{FOCUS} is not in the top {model.TOP_N} games of snapshot {data['latest_snapshot']}; "
                        "the page is built around it, so nothing was written. Check data/ for a bad or partial snapshot.")
    names = data["names"]
    dl = model.analyse(data["downloads"], names, ranked, FOCUS)
    by_mods = sorted(ranked, key=lambda d: -(data["mods"].get(d, [(0, 0)])[-1][1]))
    mods = model.analyse(data["mods"], names, by_mods, FOCUS)

    # race chart: Starfield plus the two games above and two below it by downloads
    i = ranked.index(FOCUS)
    race = [FOCUS] + [d for d in (ranked[i - 1] if i >= 1 else None, ranked[i + 1] if i + 1 < len(ranked) else None,
                                  ranked[i - 2] if i >= 2 else None, ranked[i + 2] if i + 2 < len(ranked) else None) if d]
    order = {d: i for i, d in enumerate(ranked)}
    types = types_section()
    if types:
        types["games"].sort(key=lambda g: order.get(g["domain"], 99))
    critics = critics_section()
    top_mods = top_section(top)
    today_hl = {"dl": headlines.downloads(data, dl, FOCUS), "mods": headlines.mods(data, mods, FOCUS),
                "types": headlines.types(types),
                "critics": headlines.critics(critics),
                "top": headlines.top(top_mods)}
    if critics:   # after the headlines, as the page has always done
        critics["games"].sort(key=lambda g: order.get(g["domain"], 99))
    return {"data": data, "ranked": ranked, "dl": dl, "mods": mods, "race": race, "types": types,
            "critics": critics, "top": top_mods, "today": data["latest_snapshot"], "today_hl": today_hl}


def read_headlines():
    if not os.path.exists(HL_PATH):
        return {}
    with open(HL_PATH, encoding="utf-8") as f:
        return json.load(f)


def page_data(top=None):
    """(the page's data block, analyse()'s result). Reads data/ only; record() writes the logs it compares with."""
    a = analyse(top)
    data, dl, mods, today = a["data"], a["dl"], a["mods"], a["today"]
    names = data["names"]
    fc_rows = log_forecasts(today, dl, mods, write=False)
    out = {
        "focus": FOCUS,
        "latest_snapshot": today,
        "games": [{"domain": d, "name": names.get(d, d),
                   "dl": [[x.isoformat(), v] for x, v in data["downloads"].get(d, [])],
                   "mods": [[x.isoformat(), v] for x, v in data["mods"].get(d, [])]} for d in a["ranked"]],
        "dl": jsonable(dl), "mods": jsonable(mods), "race": a["race"],
        "check": check_table(fc_rows), "backtest": backtest(),
        "types": a["types"],
        "critics": a["critics"],
        "top": a["top"],
    }
    # data problems the collector caught in the last 7 days (shown as a notice under the snapshot date)
    out["issues"] = []
    if os.path.exists(ISSUES):
        cutoff = (datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(days=7)).isoformat()
        with open(ISSUES, newline="", encoding="utf-8") as f:
            out["issues"] = [r for r in csv.DictReader(f) if r["date"] >= cutoff]
    # compare with the previous report's headlines (data/headlines.json)
    out["headlines"] = mark_new(a["today_hl"], read_headlines(), today)
    return out, a


def record(top=None):
    """Write today's forecasts (data/forecasts.csv) and headlines (data/headlines.json). Returns the snapshot date."""
    a = analyse(top)
    log_forecasts(a["today"], a["dl"], a["mods"], write=True)
    save_headlines(a["today_hl"], read_headlines(), a["today"])
    return a["today"]
