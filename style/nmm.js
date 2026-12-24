(function () {
"use strict";
const DATA = JSON.parse(document.getElementById("data").textContent);
const FOCUS = DATA.focus;
const NS = "http://www.w3.org/2000/svg";
const DAY = 864e5;
const LAUNCH = Date.parse("2023-09-01T00:00:00Z");   // September 2023: the month Starfield became public
const RELEASE = Date.parse("2023-09-06T00:00:00Z");  // Starfield's release day (marked on time charts)
// Starfield releases marked on Starfield-only monthly charts (label, tooltip text)
const EVENTS = [
  { ms: RELEASE, label: "Starfield release", tip: "Starfield released (6 Sep 2023)" },
  { ms: Date.parse("2024-09-30T00:00:00Z"), label: "Shattered Space", tip: "Shattered Space add-on released (30 Sep 2024)" },
  { ms: Date.parse("2026-04-07T00:00:00Z"), label: "Terran Armada", tip: "Terran Armada add-on, PS5 launch and Free Lanes update (7 Apr 2026)" },
];
const RANGE_OPTS = {
  race: [["all", "All data"], ["launch", "Since Sep 2023"]],
  dl: [["all", "All data"], ["launch", "Since Sep 2023"]],
  mods: [["launch", "Since Sep 2023"], ["5", "5 years"], ["2", "2 years"], ["all", "All"]],
  newmods: [["36", "36 months"], ["launch", "Since Sep 2023"], ["all", "All"]],
  mix: [["launch", "Since Sep 2023"], ["8", "Last 8 quarters"]],
  typeline: [["launch", "Since Sep 2023"], ["1", "Last year"]],
  crit: [["launch", "Since Sep 2023"], ["8", "Last 8 quarters"]],
};
const RANGE = { race: "all", dl: "all", mods: "5", newmods: "36", mix: "launch", typeline: "launch", crit: "launch" };
const REDRAW = {};   // chart name -> draw function (filled in below)
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const el = (tag, attrs, parent) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; };
const h = (tag, attrs, html) => { const e = document.createElement(tag); if (attrs) for (const k in attrs) e.setAttribute(k, attrs[k]); if (html != null) e.innerHTML = html; return e; };
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
// The page's CSP forbids inline style attributes, so HTML strings carry data-bg (background), data-bc (border colour)
// and data-w (width in %), and paint(box) applies them through CSSOM after each innerHTML write.
const paint = box => { box.querySelectorAll("[data-bg],[data-bc],[data-w]").forEach(e => { const d = e.dataset; if (d.bg) e.style.background = d.bg; if (d.bc) e.style.borderColor = d.bc; if (d.w) e.style.width = d.w + "%"; }); return box; };
const t = s => Date.parse(s + "T00:00:00Z");
const iso = ms => new Date(ms).toISOString().slice(0, 10);
const M = v => v / 1e6;
const fmtM = v => v == null ? "–" : (M(v) >= 1000 ? (M(v) / 1000).toFixed(2) + "B" : M(v).toFixed(1) + "M");
const fmtInt = v => v == null ? "–" : Math.round(v).toLocaleString("en-US");
const fmtSigned = (v, f) => v == null ? '<span class="na">–</span>' : (v >= 0 ? "+" : "−") + f(Math.abs(v));
const monthName = ms => new Date(ms).toLocaleDateString("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
const games = DATA.games;                       // [{domain, name, dl:[[date,v]], mods:[[date,v]]}]
const byDom = Object.fromEntries(games.map(g => [g.domain, g]));
const tip = document.getElementById("tip");

function showTip(container, x, y, html) {
  tip.innerHTML = html; paint(tip); tip.style.display = "block";
  tip.style.left = "0";   // measured at its full width, not squeezed at the window's right edge
  const r = container.getBoundingClientRect(), tw = tip.offsetWidth, th = tip.offsetHeight;
  let left = r.left + window.scrollX + x + 14, top = r.top + window.scrollY + y - th / 2;
  if (left + tw > window.scrollX + document.documentElement.clientWidth - 8) left = r.left + window.scrollX + x - tw - 14;
  left = Math.max(window.scrollX + 8, left); top = Math.max(window.scrollY + 8, top);
  tip.style.left = left + "px"; tip.style.top = top + "px";
}
const hideTip = () => { tip.style.display = "none"; };

function niceTicks(lo, hi, n) {
  const span = hi - lo || 1, step0 = span / n, mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => span / s <= n) || 10 * mag;
  const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(v); return out;
}
function logTicks(lo, hi) {
  const out = []; for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++) for (const m of [1, 2, 5]) { const v = m * Math.pow(10, e); if (v >= lo * 0.999 && v <= hi * 1.001) out.push(v); } return out;
}
function timeTicks(x0, x1) {
  const years = (x1 - x0) / (365.25 * DAY), out = [];
  const d = new Date(x0); d.setUTCDate(1); d.setUTCHours(0, 0, 0, 0);
  const stepM = years > 12 ? 24 : years > 6 ? 12 : years > 2.5 ? 6 : years > 1.2 ? 3 : 1;
  if (stepM >= 12) { d.setUTCMonth(0); } else { d.setUTCMonth(Math.floor(d.getUTCMonth() / stepM) * stepM); }
  while (d.getTime() <= x1) { if (d.getTime() >= x0) out.push(d.getTime()); d.setUTCMonth(d.getUTCMonth() + stepM); }
  return { ticks: out, fmt: stepM >= 12 ? (ms => String(new Date(ms).getUTCFullYear())) : monthName };
}

/* Line chart. series: {name, color, width, pts:[[ms, v]], dash, fc:[[ms,v]] (forecast), band:[[ms,lo,hi]], dots, label} */
function lineChart(box, opt) {
  box.innerHTML = "";
  const W = Math.max(320, box.clientWidth || 640), H = opt.height || Math.round(Math.min(380, Math.max(240, W * 0.5)));
  const pad = { l: 56, r: opt.rightPad != null ? opt.rightPad : (W < 520 ? 12 : 110), t: 10, b: 26 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opt.aria || "chart" }, box);
  const log = opt.log;
  let x0 = opt.x0, x1 = opt.x1, lo = Infinity, hi = -Infinity;
  // a log scale can't show 0 or negative values: leave those points out of the range and the plot
  const inX = p => p[0] >= x0 && p[0] <= x1 && (!log || p[1] > 0);
  for (const s of opt.series) for (const arr of [s.pts, s.fc || []]) for (const p of arr) { if (!inX(p)) continue; lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); }
  for (const s of opt.series) for (const p of (s.band || [])) { if (!inX(p)) continue; lo = Math.min(lo, p[1]); hi = Math.max(hi, p[2]); }
  if (!isFinite(lo)) { lo = 1; hi = 10; }
  if (log) { lo = Math.max(lo, opt.minY || 1); if (!(hi > lo)) hi = lo * 10; lo = Math.pow(10, Math.floor(Math.log10(lo) * 4) / 4); hi = Math.pow(10, Math.ceil(Math.log10(hi) * 4) / 4); }
  else { const pr = (hi - lo) * 0.06 || hi * 0.05; lo = Math.max(0, lo - pr); hi = hi + pr; if (opt.zero) lo = 0; }
  const X = ms => pad.l + (ms - x0) / (x1 - x0) * (W - pad.l - pad.r);
  const Y = v => log ? pad.t + (Math.log10(hi) - Math.log10(Math.max(v, lo))) / (Math.log10(hi) - Math.log10(lo)) * (H - pad.t - pad.b)
                     : pad.t + (hi - v) / (hi - lo) * (H - pad.t - pad.b);
  const yt = log ? logTicks(lo, hi) : niceTicks(lo, hi, 5);
  for (const v of yt) { el("line", { x1: pad.l, x2: W - pad.r, y1: Y(v), y2: Y(v), class: "grid" }, svg); el("text", { x: pad.l - 6, y: Y(v) + 3.5, "text-anchor": "end", class: "ax" }, svg).textContent = opt.yfmt(v); }
  el("line", { x1: pad.l, x2: W - pad.r, y1: H - pad.b, y2: H - pad.b, class: "base" }, svg);
  const tt = timeTicks(x0, x1);
  let lastX = -1e9;
  for (const ms of tt.ticks) { const x = X(ms); if (x - lastX < 54) continue; lastX = x; el("text", { x, y: H - pad.b + 15, "text-anchor": "middle", class: "ax" }, svg).textContent = tt.fmt(ms); }
  if (opt.today) { const x = X(opt.today); el("line", { x1: x, x2: x, y1: pad.t, y2: H - pad.b, class: "grid", "stroke-dasharray": "3 3" }, svg); }
  if (RELEASE >= x0 && RELEASE <= x1) { const x = X(RELEASE); el("line", { x1: x, x2: x, y1: pad.t, y2: H - pad.b, class: "base", "stroke-dasharray": "2 3" }, svg); el("text", { x: x + 4, y: pad.t + 10, class: "ax" }, svg).textContent = "Starfield release"; }
  const clip = arr => arr.filter(inX);
  const path = arr => arr.map((p, i) => (i ? "L" : "M") + X(p[0]).toFixed(1) + "," + Y(p[1]).toFixed(1)).join("");
  const order = opt.series.slice().sort((a, b) => (a.z || 0) - (b.z || 0));
  for (const s of order) {
    const band = clip(s.band || []);
    if (band.length > 1) el("path", { d: band.map((p, i) => (i ? "L" : "M") + X(p[0]) + "," + Y(p[2])).join("") + band.slice().reverse().map(p => "L" + X(p[0]) + "," + Y(p[1])).join("") + "Z", fill: "var(--band)", stroke: "none" }, svg);
  }
  const labels = [];
  for (const s of order) {
    const pts = clip(s.pts), fc = clip(s.fc || []);
    if (pts.length > 1) el("path", { d: path(pts), fill: "none", stroke: s.color, "stroke-width": s.width || 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, svg);
    if (fc.length > 1) el("path", { d: path(fc), fill: "none", stroke: s.color, "stroke-width": s.width || 2, "stroke-dasharray": "5 4", "stroke-linecap": "round" }, svg);
    if (pts.length && (pts.length < 3 || s.dots)) for (const p of pts) el("circle", { cx: X(p[0]), cy: Y(p[1]), r: s.width > 2 ? 4 : 3, fill: s.color, stroke: "var(--panel)", "stroke-width": 1.5 }, svg);
    if (s.label && pad.r > 60) { const last = (fc.length ? fc : pts).slice(-1)[0]; if (last) labels.push({ y: Y(last[1]), x: X(last[0]), text: s.label }); }
  }
  labels.sort((a, b) => a.y - b.y);
  for (let i = 1; i < labels.length; i++) if (labels[i].y - labels[i - 1].y < 13) labels[i].y = labels[i - 1].y + 13;
  for (const L of labels) el("text", { x: L.x + 6, y: L.y + 4, class: "lbl" }, svg).textContent = L.text;

  // hover: crosshair + nearest value per named series
  const hit = el("rect", { x: pad.l, y: pad.t, width: W - pad.l - pad.r, height: H - pad.t - pad.b, fill: "transparent" }, svg);
  const xh = el("line", { y1: pad.t, y2: H - pad.b, class: "xh", visibility: "hidden" }, svg);
  const marks = el("g", {}, svg);
  function move(ev) {
    const r = svg.getBoundingClientRect(), sx = (ev.clientX - r.left) * W / r.width;
    const ms = x0 + (sx - pad.l) / (W - pad.l - pad.r) * (x1 - x0);
    xh.setAttribute("x1", sx); xh.setAttribute("x2", sx); xh.setAttribute("visibility", "visible");
    marks.innerHTML = "";
    const rows = [];
    for (const s of opt.series) {
      if (s.hover === false) continue;
      const all = clip(s.pts).map(p => [p[0], p[1], false]).concat(clip(s.fc || []).slice(1).map(p => [p[0], p[1], true]));
      if (!all.length) continue;
      let best = null; for (const p of all) if (!best || Math.abs(p[0] - ms) < Math.abs(best[0] - ms)) best = p;
      if (Math.abs(best[0] - ms) > (x1 - x0) * 0.04 && !s.always) continue;
      rows.push({ s, p: best });
      el("circle", { cx: X(best[0]), cy: Y(best[1]), r: 4, fill: s.color, stroke: "var(--panel)", "stroke-width": 2 }, marks);
    }
    if (!rows.length) { hideTip(); return; }
    rows.sort((a, b) => b.p[1] - a.p[1]);
    const shown = rows.slice(0, 8);
    const when = opt.head || iso, head = when(rows.reduce((a, b) => Math.abs(b.p[0] - ms) < Math.abs(a.p[0] - ms) ? b : a).p[0]);
    // under a row: that it is a forecast, and its own day when that isn't the heading's
    const about = p => [p[2] ? "forecast" : "", when(p[0]) !== head ? when(p[0]) : ""].filter(Boolean).join(", ");
    showTip(box, (X(ms)) * r.width / W, (ev.clientY - r.top), `<b>${head}</b>` +
      shown.map(({ s, p }) => `<div class="r"><span><i data-bg="${s.color}"></i>${esc(s.name)}</span><span>${opt.tipfmt(p[1])}</span></div>${about(p) ? `<div class="when">${about(p)}</div>` : ""}`).join("") +
      (rows.length > shown.length ? `<div class="r"><span>+${rows.length - shown.length} more</span><span></span></div>` : ""));
  }
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerleave", () => { xh.setAttribute("visibility", "hidden"); marks.innerHTML = ""; hideTip(); });
}

/* Horizontal bar chart: items [{name, v, focus, pick, note}] */
function barChart(box, items, fmt, unit) {
  box.innerHTML = "";
  const W = Math.max(320, box.clientWidth || 640), rowH = 22, padL = Math.min(200, W * 0.38), padR = 70;
  const H = items.length * rowH + 8;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": unit }, box);
  const max = Math.max(...items.map(i => i.v || 0), 1e-9);
  items.forEach((it, i) => {
    const y = 4 + i * rowH;
    el("text", { x: padL - 8, y: y + 14, "text-anchor": "end", class: "lbl" }, svg).textContent = it.name.length > 30 ? it.name.slice(0, 29) + "…" : it.name;
    if (it.v == null) { el("text", { x: padL, y: y + 14, class: "ax" }, svg).textContent = it.note || "collecting"; return; }
    const w = Math.max(2, (it.v / max) * (W - padL - padR));
    const r = el("rect", { x: padL, y: y + 4, width: w, height: rowH - 8, rx: 3, fill: it.color || "var(--other)" }, svg);
    el("text", { x: padL + w + 6, y: y + 14, class: "ax" }, svg).textContent = fmt(it.v);
    r.addEventListener("pointermove", ev => { const b = box.getBoundingClientRect(); showTip(box, ev.clientX - b.left, ev.clientY - b.top, `<b>${esc(it.name)}</b><div class="r"><span>${esc(unit)}</span><span>${fmt(it.v)}</span></div>${it.tipExtra || ""}`); });
    r.addEventListener("pointerleave", hideTip);
  });
}
/* Vertical bar chart over time: items [{ms, v, partial}] (one per month); events [{ms, label, tip}] are marked */
function columnChart(box, items, fmt, label, events) {
  box.innerHTML = "";
  events = events || [];
  const W = Math.max(320, box.clientWidth || 640), H = 220 + (events.length ? 14 : 0), pad = { l: 48, r: 10, t: 10 + (events.length ? 14 : 0), b: 26 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label }, box);
  const max = Math.max(...items.map(i => i.v), 1);
  const yt = niceTicks(0, max, 4);
  if (yt[yt.length - 1] < max) yt.push(yt[yt.length - 1] + yt[1]);   // the scale ends above the tallest bar
  const top = yt[yt.length - 1] || max;
  const Y = v => pad.t + (top - v) / top * (H - pad.t - pad.b);
  for (const v of yt) { el("line", { x1: pad.l, x2: W - pad.r, y1: Y(v), y2: Y(v), class: "grid" }, svg); el("text", { x: pad.l - 6, y: Y(v) + 3.5, "text-anchor": "end", class: "ax" }, svg).textContent = fmtInt(v); }
  const bw = (W - pad.l - pad.r) / items.length;
  // month labels: every month when there are few bars, otherwise every 3rd / 6th / 12th month so labels never overlap
  const step = items.length <= 14 ? 1 : [3, 6, 12, 24, 60].find(s => s * bw >= (s < 12 ? 58 : 36)) || 120;
  const mon = ms => new Date(ms).toLocaleDateString("en-US", { month: "short", timeZone: "UTC" });
  const monthEvents = it => { const d = new Date(it.ms), y = d.getUTCFullYear(), m = d.getUTCMonth(); return events.filter(e => { const x = new Date(e.ms); return x.getUTCFullYear() === y && x.getUTCMonth() === m; }); };
  items.forEach((it, i) => {
    const x = pad.l + i * bw, hgt = Math.max(1, Y(0) - Y(it.v));
    const d = new Date(it.ms), m = d.getUTCMonth();
    if (m === 0 && i > 0) el("line", { x1: x, x2: x, y1: pad.t, y2: Y(0), class: "grid" }, svg);   // year boundary
    const r = el("rect", { x: x + Math.min(1, bw * 0.1), y: Y(0) - hgt, width: Math.max(1, bw - Math.max(2, bw * 0.2)), height: hgt, rx: Math.min(3, bw / 4), fill: it.partial ? "var(--band)" : "var(--s1)", stroke: it.partial ? "var(--s1)" : "none", "stroke-dasharray": it.partial ? "2 2" : "" }, svg);
    const ev_ = monthEvents(it);
    r.addEventListener("pointermove", ev => { const b = box.getBoundingClientRect(); showTip(box, ev.clientX - b.left, ev.clientY - b.top, `<b>${monthName(it.ms)}${it.partial ? " (so far)" : ""}</b><div class="r"><span>New mods</span><span>${fmtInt(it.v)}</span></div>` + ev_.map(e => `<div class="r"><span>${esc(e.tip)}</span><span></span></div>`).join("")); });
    r.addEventListener("pointerleave", hideTip);
    let text = null;
    if (step === 1) text = monthName(it.ms);
    else if ((d.getUTCFullYear() * 12 + m) % step === 0) text = step >= 12 ? String(d.getUTCFullYear()) : m === 0 || i < step ? `${mon(it.ms)} ${d.getUTCFullYear()}` : mon(it.ms);
    if (text) el("text", { x: x + bw / 2, y: H - pad.b + 15, "text-anchor": "middle", class: "ax" }, svg).textContent = text;
  });
  el("line", { x1: pad.l, x2: W - pad.r, y1: Y(0), y2: Y(0), class: "base" }, svg);
  // release markers: a dashed line at the exact day inside its month's bar, label above the plot (stacked if close)
  if (items.length) {
    let lastEnd = -1e9, row = 0;
    for (const e of events) {
      const d = new Date(e.ms), y = d.getUTCFullYear(), m = d.getUTCMonth();
      const i = items.findIndex(it => { const x = new Date(it.ms); return x.getUTCFullYear() === y && x.getUTCMonth() === m; });
      if (i < 0) continue;
      const days = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
      const x = pad.l + i * bw + bw * (d.getUTCDate() - 0.5) / days;
      el("line", { x1: x, x2: x, y1: pad.t - 2, y2: Y(0), class: "base", "stroke-dasharray": "2 3" }, svg);
      const wTxt = e.label.length * 6.4;
      const right = x + 4 + wTxt > W - pad.r;
      const start = right ? x - 4 - wTxt : x + 4;
      row = start < lastEnd + 6 ? 1 - row : 0;
      lastEnd = start + wTxt;
      const ty = row ? pad.t - 16 : pad.t - 3;
      const tx = el("text", { x: right ? x - 4 : x + 4, y: ty, "text-anchor": right ? "end" : "start", class: "ax" }, svg);
      tx.textContent = e.label;
      el("title", {}, tx).textContent = e.tip;
    }
  }
}
function spark(pts) {
  if (!pts || pts.length < 2) return '<span class="na">–</span>';
  const w = 90, hh = 22, xs = pts.map(p => t(p[0])), ys = pts.map(p => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const d = pts.map((p, i) => (i ? "L" : "M") + (2 + (t(p[0]) - x0) / (x1 - x0 || 1) * (w - 4)).toFixed(1) + "," + (hh - 2 - (p[1] - y0) / (y1 - y0 || 1) * (hh - 4)).toFixed(1)).join("");
  return `<svg class="spark" width="${w}" height="${hh}" viewBox="0 0 ${w} ${hh}" aria-hidden="true"><path d="${d}" fill="none" stroke="var(--s1)" stroke-width="1.5"/></svg>`;
}
const fmtDate = d => d || '<span class="na">not on current trend</span>';
function passCell(p) {
  if (!p.known) return '<span class="na">collecting data</span>';
  if (!p.dates || !p.dates[1]) return '<span class="na">not on current trend</span>';
  return p.dates[1];
}
function rangeCell(p) {
  if (!p.known || !p.dates || !p.dates.some(Boolean)) return '<span class="na">–</span>';
  const [a, , c] = p.dates; return `${a || "?"} – ${c || '<span class="na">not in sight</span>'}`;
}

/* ------------------------------------------------------------------ build page */
const A = DATA.dl, MA = DATA.mods;
const dlRow = Object.fromEntries(A.rows.map(r => [r.domain, r]));
const modRow = Object.fromEntries(MA.rows.map(r => [r.domain, r]));
const f = dlRow[FOCUS], fm = modRow[FOCUS];

// tiles: Parts 1 and 2 use the same five tiles in the same order
function partTiles(boxId, an, row, o) {
  const up = an.passes.filter(p => p.dir === "up").sort((a, b) => a.gap - b.gap)[0];
  const down = an.passes.filter(p => p.dir === "down").sort((a, b) => a.gap - b.gap)[0];
  const est = m => row.speed ? row.value + row.speed[1] * m * 30.44 : null;
  const tiles = [
    [`Starfield rank (${o.measure})`, "#" + row.rank, `of ${an.rows.length} tracked games`],
    [`Starfield ${o.noun}`, o.fmt(row.value), row.speed ? `${o.rate(row.speed[1])}` + (row.pct_month != null ? ` · ${row.pct_month.toFixed(2)}% a month` : "") : "collecting"],
    ["Next to pass", up ? esc(up.name) : "–", up ? `${o.fmt(up.gap)} ahead · ` + (!up.known ? "collecting data" : up.dates && up.dates[1] ? `likely ${up.dates[1]}` : "not catching up on current trends") : "Starfield leads this list"],
    ["Closest behind", down ? esc(down.name) : "–", down ? `${o.fmt(down.gap)} behind · ${down.dates && down.dates[1] ? "could pass " + down.dates[1] : "not catching up"}` : "nothing behind"],
    ["Starfield in 12 months", "#" + row.proj_rank[12], row.speed ? `about ${o.fmt(est(12))} ${o.noun} · #${row.proj_rank[24]} in 24 months` : `projected rank · #${row.proj_rank[24]} in 24 months`],
  ];
  document.getElementById(boxId).innerHTML = tiles.map(([k, v, s]) => `<div class="tile"><span class="k">${k}</span><span class="v">${v}</span><span class="s">${s}</span></div>`).join("");
}
partTiles("tiles", A, f, { measure: "downloads", noun: "downloads", fmt: fmtM, rate: v => `+${M(v).toFixed(2)}M a day` });

// leaderboard
const speedTxt = r => r.speed ? (M(r.speed[1]) >= 0.1 ? M(r.speed[1]).toFixed(2) : M(r.speed[1]).toFixed(3)) : `<span class="na">collecting (${r.history_days} d)</span>`;
document.getElementById("lbTable").innerHTML = `<thead><tr><th class="num">#</th><th>Game</th><th class="num">Downloads</th><th class="num">30-day gain</th><th class="num">90-day gain</th><th class="num">M / day</th><th class="num">% / month</th><th class="num">Rank in 12 mo</th><th>Trend</th></tr></thead><tbody>` +
  A.rows.map(r => `<tr class="${r.domain === FOCUS ? "focus" : ""}"><td class="num">${r.rank}</td><td class="game">${esc(r.name)}</td><td class="num">${fmtM(r.value)}</td><td class="num">${fmtSigned(r.gain30, fmtM)}</td><td class="num">${fmtSigned(r.gain90, fmtM)}</td><td class="num">${speedTxt(r)}</td><td class="num">${r.pct_month != null ? r.pct_month.toFixed(2) + "%" : '<span class="na">–</span>'}</td><td class="num">${r.speed ? rankMove(r.rank, r.proj_rank[12]) : '<span class="na">–</span>'}</td><td>${spark(byDom[r.domain].dl)}</td></tr>`).join("") + "</tbody>";
function rankMove(now, later) { return later < now ? `<span class="up">#${later} ▲</span>` : later > now ? `<span class="down">#${later} ▼</span>` : "#" + later; }

// ---------------------------------------------------------------- shared game selection (the "Games" picker)
const today = t(DATA.latest_snapshot);
const fcEnd = today + 730 * DAY;
const SLOTS = ["var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)", "var(--s7)", "var(--s8)"];
const STORE = "nexus-metrics-games";
const allDoms = A.rows.map(r => r.domain);
let sel = DATA.race.slice();           // ordered: colour slots follow the order games were picked
try { const saved = JSON.parse(localStorage.getItem(STORE) || "null"); if (Array.isArray(saved)) sel = saved.filter(d => allDoms.includes(d)); } catch (e) { /* storage unavailable */ }
let showOthers = true;
function colorOf(dom) {
  if (dom === FOCUS) return "var(--s1)";
  const i = sel.filter(d => d !== FOCUS).indexOf(dom);
  return i < 0 ? null : (SLOTS[i] || "var(--muted)");   // past 8 coloured games: grey, still labelled
}
const shortName = n => n.replace(/^The Witcher 3: Wild Hunt$/, "Witcher 3").replace(/^Mount & Blade II: Bannerlord$/, "Bannerlord");
function setSel(next) {
  sel = next.filter((d, i) => allDoms.includes(d) && next.indexOf(d) === i);
  try { localStorage.setItem(STORE, JSON.stringify(sel)); } catch (e) { /* storage unavailable */ }
  renderPickers(); drawRace(); drawDl(); drawMods(); drawPassTable();
}
function renderPickers() {
  document.querySelectorAll("details.picker:not(.tpick)").forEach(dp => {
    dp.querySelector("summary").textContent = `Games (${sel.length} of ${allDoms.length})`;
    const menu = dp.querySelector(".menu");
    menu.innerHTML = `<div class="quick"><button type="button" data-q="near">Neighbours</button><button type="button" data-q="all">All</button><button type="button" data-q="none">None</button></div>` +
      A.rows.map(r => { const c = colorOf(r.domain); return `<label><input type="checkbox" value="${esc(r.domain)}" ${sel.includes(r.domain) ? "checked" : ""}><i data-bg="${c || "transparent"}"></i>${esc(r.name)}<span class="rk">#${r.rank}</span></label>`; }).join("");
    paint(menu);
    menu.querySelectorAll("input").forEach(cb => cb.addEventListener("change", () => setSel(cb.checked ? sel.concat(cb.value) : sel.filter(d => d !== cb.value))));
    menu.querySelectorAll(".quick button").forEach(b => b.addEventListener("click", () => {
      const q = b.dataset.q; setSel(q === "near" ? DATA.race.slice() : q === "all" ? [FOCUS].concat(allDoms.filter(d => d !== FOCUS)) : []);
      document.querySelectorAll("details.picker").forEach(x => { if (x !== dp) x.open = false; });
      dp.open = true;
    }));
  });
}
document.addEventListener("click", ev => document.querySelectorAll("details.picker[open]").forEach(dp => { if (!dp.contains(ev.target)) dp.open = false; }));
document.addEventListener("keydown", ev => { if (ev.key === "Escape") document.querySelectorAll("details.picker[open]").forEach(dp => { dp.open = false; }); });
function legendFor(box, others) {
  const picked = A.rows.filter(r => sel.includes(r.domain)).sort((a, b) => sel.indexOf(a.domain) - sel.indexOf(b.domain));
  picked.sort((a, b) => (a.domain === FOCUS ? -1 : b.domain === FOCUS ? 1 : 0));
  box.innerHTML = picked.map(r => `<span><i data-bc="${colorOf(r.domain)}"></i>${esc(r.name)}</span>`).join("") +
    (others ? `<span><i data-bc="var(--other)"></i>Other top-15 games</span>` : "") + (picked.length || others ? "" : `<span>No games selected: use the Games button.</span>`);
  paint(box);
}
function seriesFor(key, others) {
  return A.rows.filter(r => sel.includes(r.domain) || others).map(r => {
    const g = byDom[r.domain], c = colorOf(r.domain), on = !!c;
    return { name: g.name, color: on ? c : "var(--other)", width: on ? 2.5 : 1.5, z: r.domain === FOCUS ? 3 : on ? 2 : 1,
             label: on ? shortName(g.name) : null, pts: g[key].map(p => [t(p[0]), p[1]]) };
  });
}

// race chart: selected games only, each with its likely path; Starfield also gets its range band
// about one point a month, so the tooltip has a value all along the line
function fcLine(r, rate) { const n = 24, a = t(r.as_of); return Array.from({ length: n + 1 }, (_, i) => { const ms = a + (fcEnd - a) * i / n; return [ms, r.value + rate * (ms - a) / DAY]; }); }
function bandOf(r) { const n = 25, out = []; for (let i = 0; i <= n; i++) { const ms = t(r.as_of) + (fcEnd - t(r.as_of)) * i / n, d = (ms - t(r.as_of)) / DAY; out.push([ms, r.value + r.speed[0] * d, r.value + r.speed[2] * d]); } return out; }
function drawRace() {
  const box = document.getElementById("raceChart");
  const series = A.rows.filter(r => sel.includes(r.domain)).map(r => {
    const g = byDom[r.domain];
    return { name: r.name, label: shortName(r.name), color: colorOf(r.domain), width: r.domain === FOCUS ? 2.5 : 2, z: r.domain === FOCUS ? 2 : 1,
             pts: g.dl.map(p => [t(p[0]), p[1]]), fc: r.speed ? fcLine(r, r.speed[1]) : [], band: r.domain === FOCUS && r.speed ? bandOf(r) : [] };
  });
  if (!series.length) { box.innerHTML = '<p class="note">No games selected: use the Games button.</p>'; document.getElementById("raceLegend").innerHTML = ""; return; }
  const x0 = RANGE.race === "launch" ? LAUNCH : Math.min(...series.flatMap(s => s.pts.map(p => p[0])), today - 120 * DAY);
  lineChart(box, { series, x0, x1: fcEnd, today, log: series.some(s => s.pts.length && s.pts[s.pts.length - 1][1] > 2e9), yfmt: v => fmtM(v), tipfmt: v => fmtM(v), aria: "Selected games: downloads with forecasts" });
  const rl = document.getElementById("raceLegend");
  rl.innerHTML = series.map(s => `<span><i data-bc="${s.color}"></i>${esc(s.name)}</span>`).join("") +
    `<span><i class="dash" data-bc="var(--muted)"></i>Likely path</span>` + (sel.includes(FOCUS) ? `<span><i class="band"></i>Starfield range</span>` : "");
  paint(rl);
}
const passRows = (passes, fmtGap) => passes.slice().sort((a, b) => (a.dir === b.dir ? a.gap - b.gap : a.dir === "up" ? -1 : 1)).map(p =>
  `<tr><td class="game">${p.dir === "up" ? "Starfield passes " : ""}${esc(p.name)}${p.dir === "down" ? " passes Starfield" : ""}</td><td class="num">${fmtGap(p.gap)} ${p.dir === "up" ? "ahead" : "behind"}</td><td class="num">${passCell(p)}</td><td class="num">${rangeCell(p)}</td></tr>`).join("");
function drawPassTable() {
  const near = A.passes.filter(p => sel.includes(p.domain) || p.dates && p.dates[1]);
  document.getElementById("passTable").innerHTML = near.length ? `<thead><tr><th>Event</th><th class="num">Gap now</th><th class="num">Likely</th><th class="num">Range</th></tr></thead><tbody>${passRows(near, fmtM)}</tbody>`
    : "<tbody><tr><td class='na'>Select games with the Games button to see their pass dates.</td></tr></tbody>";
}

// all-games downloads chart
let dlLog = true;
const othersBox = document.querySelectorAll("input.others");
othersBox.forEach(cb => cb.addEventListener("change", () => { showOthers = cb.checked; othersBox.forEach(x => { x.checked = showOthers; }); drawDl(); drawMods(); }));
function drawDl() {
  const series = seriesFor("dl", showOthers);
  const box = document.getElementById("dlChart");
  if (!series.length) { box.innerHTML = '<p class="note">No games selected: use the Games button or tick "Show other games".</p>'; }
  else {
    const x0 = Math.min(...series.flatMap(s => s.pts.map(p => p[0])));
    lineChart(box, { series, x0: RANGE.dl === "launch" ? LAUNCH : x0 - 10 * DAY, x1: today + 10 * DAY, log: dlLog, yfmt: v => fmtM(v), tipfmt: v => fmtM(v), aria: "Total downloads, top 15 games" });
  }
  legendFor(document.getElementById("dlLegend"), showOthers);
  barChart(document.getElementById("dlSpeed"), A.rows.slice().sort((a, b) => (b.speed ? b.speed[1] : -1) - (a.speed ? a.speed[1] : -1)).map(r => ({
    name: r.name, v: r.speed ? M(r.speed[1]) : null, color: colorOf(r.domain),
    note: `collecting data (${r.history_days} days so far)`, tipExtra: r.speed ? `<div class="r"><span>Range</span><span>${M(r.speed[0]).toFixed(3)}–${M(r.speed[2]).toFixed(3)}</span></div>` : "" })), v => v.toFixed(3), "Million downloads per day (likely)");
}
document.querySelectorAll("#dlScale button").forEach(b => b.addEventListener("click", () => { dlLog = b.dataset.v === "log"; document.querySelectorAll("#dlScale button").forEach(x => x.setAttribute("aria-pressed", x === b)); drawDl(); }));

// mods
partTiles("modTiles", MA, fm, { measure: "mod count", noun: "mods", fmt: fmtInt, rate: v => `+${fmtInt(v * 30.44)} a month` });
const newModsPick = document.getElementById("newModsPick");
newModsPick.innerHTML = A.rows.map(r => `<option value="${esc(r.domain)}">${esc(r.name)}</option>`).join("");
newModsPick.value = FOCUS;
newModsPick.addEventListener("change", drawNewMods);
function drawMods() {
  const series = seriesFor("mods", showOthers);
  const box = document.getElementById("modChart");
  legendFor(document.getElementById("modLegend"), showOthers);
  if (!series.length) { box.innerHTML = '<p class="note">No games selected: use the Games button or tick "Show other games".</p>'; return; }
  const x1 = today + 10 * DAY, all = Math.min(...series.flatMap(s => s.pts.map(p => p[0])));
  const r = RANGE.mods, x0 = r === "all" ? all : r === "launch" ? LAUNCH : Math.max(all, today - (+r) * 365.25 * DAY);
  series.forEach(s => { s.pts = s.pts.filter(p => p[1] >= 100); });
  lineChart(box, { series, x0, x1, log: true, minY: 100, yfmt: v => v >= 1000 ? (v / 1000) + "k" : String(v), tipfmt: fmtInt, aria: "Mod count per game" });
}
function drawNewMods() {
  const dom = newModsPick.value || FOCUS, g = byDom[dom];
  // the count on the 1st of each month; the daily run can miss a day, so a missing 1st is read off the line between
  // the snapshots on either side
  const monthly = [];
  for (let i = 0; i < g.mods.length; i++) {
    const [d1, v1] = g.mods[i], [d0, v0] = g.mods[i - 1] || [d1, v1];
    for (let y = +d0.slice(0, 4), m = +d0.slice(5, 7) - 1; ; m++) {
      const ms = Date.UTC(y, m, 1);
      if (ms > t(d1)) break;
      if (ms > t(d0) || (!i && ms === t(d1))) monthly.push([iso(ms), Math.round(v0 + (v1 - v0) * (ms - t(d0)) / (t(d1) - t(d0) || 1))]);
    }
  }
  const items = [];
  for (let i = 1; i < monthly.length; i++) items.push({ ms: t(monthly[i - 1][0]), v: monthly[i][1] - monthly[i - 1][1] });
  const lastM = monthly[monthly.length - 1], live = g.mods[g.mods.length - 1];
  if (lastM && live && live[0] > lastM[0]) items.push({ ms: t(lastM[0]), v: live[1] - lastM[1], partial: true });
  const r = RANGE.newmods, shown = r === "launch" ? items.filter(it => it.ms >= LAUNCH) : r === "all" ? items : items.slice(-36);
  const span = r === "launch" ? "since September 2023" : r === "all" ? `since ${shown.length ? monthName(shown[0].ms) : "–"}` : `last ${shown.length} months`;
  document.getElementById("newModsTitle").textContent = `New mods per month: ${g.name} (${span})`;
  columnChart(document.getElementById("newMods"), shown, fmtInt, "New mods per month", dom === FOCUS ? EVENTS : []);
}
document.getElementById("modTable").innerHTML = `<thead><tr><th class="num">#</th><th>Game</th><th class="num">Mods</th><th class="num">30-day gain</th><th class="num">Mods / month</th><th class="num">% / month</th><th class="num">Rank in 12 mo</th><th>Trend</th></tr></thead><tbody>` +
  MA.rows.map(r => `<tr class="${r.domain === FOCUS ? "focus" : ""}"><td class="num">${r.rank}</td><td class="game">${esc(r.name)}</td><td class="num">${fmtInt(r.value)}</td><td class="num">${fmtSigned(r.gain30, fmtInt)}</td><td class="num">${r.speed ? fmtInt(r.speed[1] * 30.44) : '<span class="na">–</span>'}</td><td class="num">${r.pct_month != null ? r.pct_month.toFixed(2) + "%" : '<span class="na">–</span>'}</td><td class="num">${r.speed ? rankMove(r.rank, r.proj_rank[12]) : '<span class="na">–</span>'}</td><td>${spark(byDom[r.domain].mods.slice(-37))}</td></tr>`).join("") + "</tbody>";
const modNear = MA.passes.filter(p => p.dates && p.dates[1]).concat(MA.passes.filter(p => p.dir === "up").sort((a, b) => a.gap - b.gap).slice(0, 1)).filter((p, i, a) => a.indexOf(p) === i);
document.getElementById("modPassTable").innerHTML = modNear.length ? `<thead><tr><th>Event</th><th class="num">Gap now</th><th class="num">Likely</th><th class="num">Range</th></tr></thead><tbody>${passRows(modNear, fmtInt)}</tbody>` : "<tbody><tr><td class='na'>No passes in sight.</td></tr></tbody>";

// forecast check
const bt = DATA.backtest;
document.getElementById("backtest").innerHTML = bt ? `<p class="note"><b>Back-test:</b> using only the figures known on ${bt.as_of}, this method put Starfield passing ${esc(bt.name)} on <b>${bt.likely || "—"}</b> (range ${bt.earliest || "?"} – ${bt.latest || "?"}). ${bt.actual}</p>` : "";
const ch = DATA.check;
document.getElementById("checkTable").innerHTML = ch.length ? `<thead><tr><th>Event</th><th class="num">First forecast</th><th class="num">It said</th><th class="num">Latest forecast</th><th class="num">It says</th><th class="num">Drift</th></tr></thead><tbody>` +
  ch.map(c => `<tr><td class="game">${esc(c.event)}</td><td class="num">${c.first_on}</td><td class="num">${c.first || "–"}</td><td class="num">${c.last_on}</td><td class="num">${c.last || "–"}</td><td class="num">${c.drift == null ? "–" : (c.drift > 0 ? "+" : "") + c.drift + " d"}</td></tr>`).join("") + "</tbody>"
  : "<tbody><tr><td class='na'>The first forecasts are recorded today; comparisons appear from tomorrow.</td></tr></tbody>";

// sources
document.getElementById("srcTable").innerHTML = `<thead><tr><th>Game</th><th class="num">Download history from</th><th class="num">Points</th><th class="num">Mod history from</th></tr></thead><tbody>` +
  A.rows.map(r => { const g = byDom[r.domain]; return `<tr><td class="game">${esc(g.name)}</td><td class="num">${g.dl.length ? g.dl[0][0] : "–"}</td><td class="num">${g.dl.length}</td><td class="num">${g.mods.length ? g.mods[0][0] : "–"}</td></tr>`; }).join("") + "</tbody>";

// ---------------------------------------------------------------- Part 3: mod types
const TY = DATA.types;
const TYPE_SLOTS = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)", "var(--s7)"];
const typeColor = k => { const i = TY ? TY.top.indexOf(k) : -1; return i >= 0 ? TYPE_SLOTS[i] : "var(--other)"; };
const pct = v => v == null ? '<span class="na">–</span>' : v.toFixed(1) + "%";
const quarterName = s => { const d = new Date(t(s)); return "Q" + (Math.floor(d.getUTCMonth() / 3) + 1) + " " + d.getUTCFullYear(); };

/* 100% stacked columns: items [{label, partial, parts: [{key, v, color}], total}].
   keyBox: on wide screens each part is labelled to the right of the chart, beside its own segment; on narrow
   screens (no room on the right) the labels go into keyBox, under the chart, as a one-column colour key. */
function stackedChart(box, items, label, keyBox) {
  box.innerHTML = "";
  const W0 = Math.max(320, box.clientWidth || 640), side = W0 >= 520;
  const W = W0, H = 260, pad = { l: 40, r: side ? 160 : 10, t: 10, b: 30 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label }, box);
  const Y = f => pad.t + (1 - f) * (H - pad.t - pad.b);
  for (const f of [0, .25, .5, .75, 1]) { el("line", { x1: pad.l, x2: W - pad.r, y1: Y(f), y2: Y(f), class: "grid" }, svg); el("text", { x: pad.l - 6, y: Y(f) + 3.5, "text-anchor": "end", class: "ax" }, svg).textContent = Math.round(f * 100) + "%"; }
  const bw = (W - pad.l - pad.r) / Math.max(1, items.length);
  items.forEach((it, i) => {
    const x = pad.l + i * bw + Math.max(2, bw * 0.12), w = Math.max(3, bw - 2 * Math.max(2, bw * 0.12));
    let acc = 0;
    for (const p of it.parts) {
      if (!p.v || !it.total) continue;
      const f = p.v / it.total, y1 = Y(acc + f), y0 = Y(acc);
      const r = el("rect", { x, y: y1 + 1, width: w, height: Math.max(0.5, y0 - y1 - 2), fill: p.color, opacity: it.partial ? 0.55 : 1 }, svg);
      r.addEventListener("pointermove", ev => { const b = box.getBoundingClientRect(); showTip(box, ev.clientX - b.left, ev.clientY - b.top,
        `<b>${it.label}${it.partial ? " (so far)" : ""}</b>` + it.parts.slice().reverse().map(q => `<div class="r"><span><i data-bg="${q.color}"></i>${esc(q.key)}</span><span>${fmtInt(q.v)} · ${(q.v / it.total * 100).toFixed(0)}%</span></div>`).join("") +
        `<div class="r"><span>All new mods</span><span>${fmtInt(it.total)}</span></div>`); });
      r.addEventListener("pointerleave", hideTip);
      acc += f;
    }
    if (it.partial) el("rect", { x: x - 1, y: Y(1), width: w + 2, height: Y(0) - Y(1), fill: "none", stroke: "var(--muted)", "stroke-dasharray": "3 3" }, svg);
    if (items.length <= 12 || i % 2 === 0) el("text", { x: x + w / 2, y: H - pad.b + 15, "text-anchor": "middle", class: "ax" }, svg).textContent = it.label;
  });
  // labels: top-to-bottom in stack order, centred on the segments of the last complete quarter's bar
  const parts0 = items.length ? items[0].parts : [];
  if (keyBox) {
    keyBox.hidden = side;
    keyBox.innerHTML = side ? "" : parts0.slice().reverse().map(p => `<span><i class="sq" data-bg="${p.color}"></i>${esc(p.key)}</span>`).join("");
    paint(keyBox);
  }
  if (!side || !items.length) return;
  let ri = items.length - 1;
  while (ri > 0 && items[ri].partial) ri--;
  const ref = items[ri], refIsLast = ri === items.length - 1;
  const rx = pad.l + ri * bw + Math.max(2, bw * 0.12) + Math.max(3, bw - 2 * Math.max(2, bw * 0.12));
  let acc = 0;
  const labs = ref.parts.map(p => { const f = ref.total ? p.v / ref.total : 0; const mid = Y(acc + f / 2); acc += f; return { p, mid, y: mid }; }).reverse();
  for (let i = 1; i < labs.length; i++) if (labs[i].y - labs[i - 1].y < 14) labs[i].y = labs[i - 1].y + 14;
  const over = labs.length ? labs[labs.length - 1].y - (H - pad.b - 2) : 0;
  if (over > 0) for (const L of labs) L.y -= over;
  for (let i = labs.length - 2; i >= 0; i--) if (labs[i + 1].y - labs[i].y < 14) labs[i].y = labs[i + 1].y - 14;
  const lx = W - pad.r + 14;
  for (const L of labs) {
    if (refIsLast) el("path", { d: `M${rx + 1},${L.mid} L${lx - 8},${L.mid} L${lx - 3},${L.y}`, fill: "none", stroke: L.p.color, "stroke-width": 1, opacity: 0.7 }, svg);
    el("rect", { x: lx, y: L.y - 5, width: 10, height: 10, rx: 2, fill: L.p.color }, svg);
    const tx = el("text", { x: lx + 15, y: L.y + 4, class: "lbl" }, svg);
    tx.textContent = L.p.key.length > 20 ? L.p.key.slice(0, 19) + "…" : L.p.key;
  }
}

function drawTypes() {
  const part = document.getElementById("part-type");
  if (!TY) { part.style.display = "none"; document.querySelectorAll(".toc li.type, .pk.type").forEach(e => { e.style.display = "none"; }); return; }
  const R = TY.rows;
  const big = R[0];
  const fast = R.slice().sort((a, b) => b.new90 - a.new90)[0];
  const rising = R.filter(r => r.new90 >= 20).sort((a, b) => b.trend - a.trend)[0];
  const falling = R.filter(r => r.mods >= 100).sort((a, b) => a.trend - b.trend)[0];
  const hasDl = R.some(r => r.downloads != null);
  const topDl = hasDl ? R.slice().sort((a, b) => (b.downloads || 0) - (a.downloads || 0))[0] : null;
  const perMod = hasDl ? R.filter(r => r.mods >= 50).sort((a, b) => (b.avg_dl || 0) - (a.avg_dl || 0))[0] : null;
  const tiles = [
    ["Starfield mod types", String(R.length), `${fmtInt(TY.total)} mods in all`],
    ["Biggest type", esc(big.name), `${fmtInt(big.mods)} mods · ${big.share.toFixed(1)}% of all`],
    ["Most new mods (90 days)", esc(fast.name), `+${fmtInt(fast.new90)} · ${fast.share_new90.toFixed(1)}% of new mods`],
    rising ? ["Gaining the most ground", esc(rising.name), `${rising.share_new90.toFixed(1)}% of new mods vs ${rising.share.toFixed(1)}% of all`] : null,
    falling ? ["Losing the most ground", esc(falling.name), `${falling.share_new90.toFixed(1)}% of new mods vs ${falling.share.toFixed(1)}% of all`] : null,
    topDl ? ["Most-downloaded type", esc(topDl.name), `${fmtM(topDl.downloads)} · ${topDl.dl_share.toFixed(1)}% of downloads`] : null,
    perMod ? ["Most downloads per mod", esc(perMod.name), `${fmtInt(perMod.avg_dl)} per mod on average`] : null,
  ].filter(Boolean);
  document.getElementById("typeTiles").innerHTML = tiles.map(([k, v, s]) => `<div class="tile"><span class="k">${k}</span><span class="v">${v}</span><span class="s">${s}</span></div>`).join("");

  const gain = R.some(r => r.dl_gain != null);
  const trendCell = r => { const d = r.trend; if (Math.abs(d) < 0.3) return `<span class="na">steady</span>`; return d > 0 ? `<span class="up">▲ +${d.toFixed(1)} pts</span>` : `<span class="down">▼ ${d.toFixed(1)} pts</span>`; };
  document.getElementById("typeTable").innerHTML = `<thead><tr><th>Type</th><th class="num">Mods</th><th class="num">Share</th><th class="num">New 30 d</th><th class="num">New 90 d</th><th class="num">Growth / month</th><th class="num">Share of new</th><th class="num">Trend</th>` +
    (hasDl ? `<th class="num">Downloads</th><th class="num">Download share</th><th class="num">Per mod</th>` : "") + (gain ? `<th class="num">Downloads gained</th>` : "") + `</tr></thead><tbody>` +
    R.map(r => `<tr><td class="game"><i class="tsw" data-bg="${typeColor(r.name)}"></i>${esc(r.name)}</td><td class="num">${fmtInt(r.mods)}</td><td class="num">${pct(r.share)}</td><td class="num">${fmtSigned(r.new30, fmtInt)}</td><td class="num">${fmtSigned(r.new90, fmtInt)}</td><td class="num">${pct(r.pct_month)}</td><td class="num">${pct(r.share_new90)}</td><td class="num">${trendCell(r)}</td>` +
      (hasDl ? `<td class="num">${fmtM(r.downloads)}</td><td class="num">${pct(r.dl_share)}</td><td class="num">${fmtInt(r.avg_dl)}</td>` : "") + (gain ? `<td class="num">${fmtSigned(r.dl_gain, fmtM)}</td>` : "") + `</tr>`).join("") + "</tbody>";
  paint(document.getElementById("typeTable"));
  document.getElementById("typeDlNote").textContent = hasDl
    ? `Downloads counted ${TY.dl_date}${TY.dl_prev ? `; "Downloads gained" is the change since ${TY.dl_prev}` : "; a weekly recount starts the downloads-gained column after the second count"}. These per-mod totals are counted separately from the game's headline total in Part 1, so the two don't match exactly.`
    : "Downloads by type are counted once a week; the first count hasn't run yet.";

  // "How to read this table": plain-words definitions with examples taken from today's rows
  const how = [];
  const mover = R.filter(r => r.mods >= 100).sort((a, b) => Math.abs(b.trend) - Math.abs(a.trend))[0];
  if (mover) {
    const up = mover.trend > 0;
    how.push(`<b>Trend (pts)</b> compares a type's share of the last 90 days' new mods with its share of all mods. The difference is in percentage points ("pts"), a plain subtraction. Example: ${esc(mover.name)} is ${mover.share.toFixed(1)}% of all Starfield mods but ${mover.share_new90.toFixed(1)}% of mods released in the last 90 days, so its trend is <b>${up ? "▲ +" : "▼ "}${mover.trend.toFixed(1)} pts</b>: it is ${up ? "growing faster than the rest" : "falling behind the rest"}. (Going from ${mover.share.toFixed(1)}% to ${mover.share_new90.toFixed(1)}% is ${Math.abs(mover.trend).toFixed(1)} points, not ${Math.abs(mover.trend).toFixed(1)}%.) ▲ means gaining ground, ▼ losing ground; moves under 0.3 pts show as "steady".`);
  }
  if (hasDl) {
    const ex = R.find(r => r.downloads != null) || R[0];
    const dlTot = R.reduce((s, r) => s + (r.downloads || 0), 0);
    how.push(`<b>Download share</b> is a type's downloads as a share of all Starfield mod downloads counted. Example: ${esc(ex.name)} mods have ${fmtM(ex.downloads)} of the ${fmtM(dlTot)} downloads counted, a <b>${ex.dl_share.toFixed(1)}%</b> download share (against ${ex.share.toFixed(1)}% of mods).`);
    how.push(`<b>Per mod</b> is a type's downloads divided by its number of mods: the average downloads per mod. Example: ${fmtM(ex.downloads)} downloads ÷ ${fmtInt(ex.mods)} ${esc(ex.name)} mods = about <b>${fmtInt(ex.avg_dl)}</b> per mod.` +
      (perMod && perMod !== ex ? ` The highest is ${esc(perMod.name)}, with ${fmtInt(perMod.avg_dl)} per mod.` : "") + " A few very popular mods can pull an average up a long way, so a high figure doesn't mean every mod of that type does well.");
  }
  document.getElementById("typeHow").innerHTML = how.length ? `<p><b>How to read this table</b></p>` + how.map(s => `<p>${s}</p>`).join("") : "";
  drawTypeMix(); drawTypeLines();

  if (hasDl) {
    const bars = (key) => R.filter(r => r[key] != null).sort((a, b) => b[key] - a[key]).slice(0, 15).map(r => ({ name: r.name, v: M(r[key]), color: typeColor(r.name),
      tipExtra: `<div class="r"><span>Share</span><span>${pct(key === "downloads" ? r.dl_share : r.new90_dl_share)}</span></div><div class="r"><span>Mods</span><span>${fmtInt(key === "downloads" ? r.mods : r.new90)}</span></div>` }));
    (REDRAW.typedl = () => {
      barChart(document.getElementById("typeDl"), bars("downloads"), v => v.toFixed(2) + "M", "Downloads (millions)");
      barChart(document.getElementById("typeDlNew"), bars("new90_downloads"), v => v >= 1 ? v.toFixed(2) + "M" : Math.round(v * 1000) + "k", "Downloads of new mods");
    })();
  } else {
    document.getElementById("typeDl").innerHTML = document.getElementById("typeDlNew").innerHTML = '<p class="note">The first weekly count hasn\'t run yet.</p>';
  }

  document.getElementById("typeGames").innerHTML = `<thead><tr><th>Game</th><th class="num">Types</th><th>Biggest type</th><th>Most new mods (90 d)</th><th>Gaining the most ground</th><th class="num">New mods (90 d)</th></tr></thead><tbody>` +
    TY.games.map(g => `<tr class="${g.domain === FOCUS ? "focus" : ""}"><td class="game">${esc(g.name)}</td><td class="num">${g.categories}</td><td>${esc(g.biggest || "–")} <span class="na">${g.biggest_share != null ? g.biggest_share.toFixed(0) + "%" : ""}</span></td><td>${esc(g.fastest || "–")} <span class="na">+${fmtInt(g.fastest_new)} · ${g.fastest_share.toFixed(0)}%</span></td><td>${g.rising ? esc(g.rising) + ` <span class="up">+${g.rising_gap.toFixed(1)} pts</span>` : '<span class="na">–</span>'}</td><td class="num">${fmtInt(g.new90)}</td></tr>`).join("") + "</tbody>";
}
function drawTypeMix() {
  if (!TY) return;
  let qs = TY.quarters.map(q => ({ label: quarterName(q.start), start: t(q.start), partial: q.partial, total: q.total,
    parts: TY.top.concat("Other").map(k => ({ key: k, v: Math.max(0, q.counts[k] || 0), color: typeColor(k) })) }));
  qs = RANGE.mix === "launch" ? qs.filter(q => q.start >= LAUNCH - 31 * DAY) : qs.slice(-8);
  stackedChart(document.getElementById("typeMix"), qs, "Share of new Starfield mods by type, per quarter", document.getElementById("typeMixKey"));
  // the same figures as a table: one row per type, one column per quarter shown
  const keys = TY.top.concat("Other");
  document.getElementById("typeMixTable").innerHTML = qs.length ? `<thead><tr><th>Type</th>${qs.map(q => `<th class="num">${q.label}${q.partial ? " (so far)" : ""}</th>`).join("")}</tr></thead><tbody>` +
    keys.map(k => `<tr><td class="game"><i class="tsw" data-bg="${typeColor(k)}"></i>${esc(k)}</td>` +
      qs.map(q => { const p = q.parts.find(x => x.key === k), v = p ? p.v : 0; return `<td class="num">${q.total ? (v / q.total * 100).toFixed(0) : 0}% <span class="cnt">· ${fmtInt(v)}</span></td>`; }).join("") + "</tr>").join("") +
    `<tr><td class="game"><b>All new mods</b></td>${qs.map(q => `<td class="num"><b>${fmtInt(q.total)}</b></td>`).join("")}</tr></tbody>`
    : '<tbody><tr><td class="na">No quarters in range.</td></tr></tbody>';
  paint(document.getElementById("typeMixTable"));
}
/* Type picker for "Mods per type over time". The seven biggest types keep their colours from the mix chart;
   other picked types borrow the free colours in the order picked; past eight coloured lines, extras are grey. */
const TSTORE = "nexus-metrics-types";
const ALL_SLOTS = ["var(--s8)", "var(--s7)", "var(--s5)", "var(--s3)", "var(--s2)", "var(--s4)", "var(--s6)", "var(--s1)"];  // most distinct first
const typeNames = TY ? TY.rows.map(r => r.name) : [];
const TYPE_PRESETS = TY ? {
  top: TY.rows.slice(0, 5).map(r => r.name),
  gaining: TY.rows.filter(r => r.new90 >= 10 && r.trend > 0.3).sort((a, b) => b.trend - a.trend).slice(0, 5).map(r => r.name),
  losing: TY.rows.filter(r => r.mods >= 100 && r.trend < -0.3).sort((a, b) => a.trend - b.trend).slice(0, 5).map(r => r.name),
} : {};
let tsel = TYPE_PRESETS.top || [], showRest = false, typeShare = false;
try { const saved = JSON.parse(localStorage.getItem(TSTORE) || "null"); if (Array.isArray(saved)) tsel = saved.filter(k => typeNames.includes(k)); } catch (e) { /* storage unavailable */ }
function tlineColor(k) {
  const fixed = TY.top.indexOf(k);
  if (fixed >= 0) return TYPE_SLOTS[fixed];
  const used = new Set(tsel.filter(x => TY.top.includes(x)).map(x => TYPE_SLOTS[TY.top.indexOf(x)]));
  const free = ALL_SLOTS.filter(c => !used.has(c));
  const i = tsel.filter(x => !TY.top.includes(x)).indexOf(k);
  return i >= 0 && i < free.length ? free[i] : "var(--muted)";
}
function setTsel(next) {
  tsel = next.filter((k, i) => typeNames.includes(k) && next.indexOf(k) === i);
  try { localStorage.setItem(TSTORE, JSON.stringify(tsel)); } catch (e) { /* storage unavailable */ }
  renderTypePicker(); drawTypeLines();
}
function renderTypePicker() {
  const dp = document.getElementById("typePicker");
  if (!dp || !TY) return;
  dp.querySelector("summary").textContent = `Types (${tsel.length} of ${typeNames.length})`;
  const menu = dp.querySelector(".menu");
  menu.innerHTML = `<div class="quick"><button type="button" data-q="top">Biggest 5</button><button type="button" data-q="gaining">Gaining ground</button><button type="button" data-q="losing">Losing ground</button><button type="button" data-q="none">None</button></div>` +
    TY.rows.map(r => `<label><input type="checkbox" value="${esc(r.name)}" ${tsel.includes(r.name) ? "checked" : ""}><i data-bg="${tsel.includes(r.name) ? tlineColor(r.name) : "transparent"}"></i>${esc(r.name)}<span class="rk">${fmtInt(r.mods)}</span></label>`).join("");
  paint(menu);
  menu.querySelectorAll("input").forEach(cb => cb.addEventListener("change", () => setTsel(cb.checked ? tsel.concat(cb.value) : tsel.filter(k => k !== cb.value))));
  menu.querySelectorAll(".quick button").forEach(b => b.addEventListener("click", () => { setTsel(b.dataset.q === "none" ? [] : TYPE_PRESETS[b.dataset.q].slice()); document.getElementById("typePicker").open = true; }));
}
function drawTypeLines() {
  if (!TY) return;
  const L = TY.all_lines;
  const val = (v, i) => typeShare ? (L._total[i][1] ? v / L._total[i][1] * 100 : 0) : v;
  const series = tsel.map(k => ({ name: k, label: k, color: tlineColor(k), width: 2, pts: L[k].map((p, i) => [t(p[0]), val(p[1], i)]) }));
  if (showRest) series.push({ name: "All other types", label: "All other types", color: "var(--other)", width: 2, z: -1,
    pts: L._total.map((p, i) => [t(p[0]), val(p[1] - tsel.reduce((s, k) => s + L[k][i][1], 0), i)]) });
  const box = document.getElementById("typeLines");
  document.getElementById("typeLegend2").innerHTML = series.map(s => `<span><i data-bc="${s.color}"></i>${esc(s.name)}</span>`).join("");
  paint(document.getElementById("typeLegend2"));
  document.getElementById("typeLinesTitle").textContent = typeShare ? "Each type's share of all Starfield mods" : "Total Starfield mods in each type";
  if (!series.length) { box.innerHTML = '<p class="note">No types selected: use the Types button.</p>'; return; }
  const x0 = RANGE.typeline === "launch" ? LAUNCH : today - 365 * DAY;
  // in share view, skip the first months after launch (tiny totals make shares jump around)
  const sx0 = typeShare ? Math.max(x0, LAUNCH + 92 * DAY) : x0;
  lineChart(box, { series, x0: sx0, x1: today + 10 * DAY, zero: true,
    yfmt: typeShare ? (v => v.toFixed(v < 10 && v % 1 ? 1 : 0) + "%") : (v => v >= 1000 ? (v / 1000) + "k" : String(v)),
    tipfmt: typeShare ? (v => v.toFixed(1) + "%") : fmtInt, aria: "Starfield mods per type over time" });
}
renderTypePicker();
const restBox = document.getElementById("typeRest");
if (restBox) restBox.addEventListener("change", () => { showRest = restBox.checked; drawTypeLines(); });
document.querySelectorAll("#typeView button").forEach(b => b.addEventListener("click", () => {
  typeShare = b.dataset.v === "share"; document.querySelectorAll("#typeView button").forEach(x => x.setAttribute("aria-pressed", x === b)); drawTypeLines();
}));

// ---------------------------------------------------------------- Part 4: top mods
const TP = DATA.top;
const modUrl = m => `https://www.nexusmods.com/${FOCUS}/mods/${m.id}`;
const colUrl = c => `https://www.nexusmods.com/games/${FOCUS}/collections/${encodeURIComponent(c.slug)}`;
const nameCell = (m, url) => `<td class="mod"><a href="${url}" rel="noopener">${esc(m.name)}</a>${m.author ? `<span class="by">by ${esc(m.author)}</span>` : ""}</td>`;
/* table of mods. cols: list of [heading, cell(m), sortedFlag] */
function modTable(id, rows, cols, empty) {
  const box = document.getElementById(id);
  if (!rows || !rows.length) { box.innerHTML = `<tbody><tr><td class="na">${empty || "None yet."}</td></tr></tbody>`; return; }
  box.innerHTML = `<thead><tr><th class="num">#</th><th>Mod</th>${cols.map(c => `<th class="${c[2] ? "num sorted" : c[3] ? "" : "num"}">${c[0]}</th>`).join("")}</tr></thead><tbody>` +
    rows.map((m, i) => `<tr><td class="num">${i + 1}</td>${nameCell(m, modUrl(m))}${cols.map(c => `<td class="${c[2] ? "num sorted" : c[3] ? "" : "num"}">${c[1](m)}</td>`).join("")}</tr>`).join("") + "</tbody>";
}
const C_CAT = ["Category", m => esc(m.cat), false, true];
const C_REL = ["Released", m => m.created || "–"];
const C_DL = s => ["Downloads", m => fmtInt(m.dl), s];
const C_EN = s => ["Endorsements", m => fmtInt(m.en), s];
const C_RATE = s => ["Per 1,000 downloads", m => (m.rate != null ? m.rate : m.en / m.dl * 1000).toFixed(1), s];
let topCatBy = "downloads";
function drawTop() {
  if (!TP) {
    document.getElementById("part-top").style.display = "none";
    document.querySelectorAll(".toc li.top, .pk.top").forEach(e => { e.style.display = "none"; });
    return;
  }
  const W = TP.weekly || null;
  const adultPct = TP.total_mods ? TP.adult_mods / TP.total_mods * 100 : null;
  if (adultPct != null) document.getElementById("adultShare").textContent = `${adultPct.toFixed(1)}%`;
  document.getElementById("topAdult").textContent = `Adult-flagged mods and collections are left out (${fmtInt(TP.adult_mods)} of ${fmtInt(TP.total_mods)} Starfield mods today). Lists refreshed ${TP.date}${W ? `; weekly figures counted ${W.date}` : ""}.`;

  const od = TP.overall.downloads, oe = TP.overall.endorsements;
  const me = (TP.concentration || []).slice().sort((a, b) => b.top10 / b.total - a.top10 / a.total);
  const myRank = me.findIndex(c => c.domain === FOCUS) + 1, mine = me.find(c => c.domain === FOCUS);
  const tiles = [
    od[0] ? ["Most downloaded", esc(od[0].name), `${fmtInt(od[0].dl)} downloads`] : null,
    oe[0] ? ["Most endorsed", esc(oe[0].name), `${fmtInt(oe[0].en)} endorsements`] : null,
    TP.rising.downloads[0] ? ["Biggest new mod (90 days)", esc(TP.rising.downloads[0].name), `${fmtInt(TP.rising.downloads[0].dl)} downloads since ${TP.rising.downloads[0].created}`] : null,
    W && W.authors.downloads[0] ? ["Top author by downloads", esc(W.authors.downloads[0].name), `${fmtM(W.authors.downloads[0].dl)} downloads across ${fmtInt(W.authors.downloads[0].mods)} mods`] : null,
    mine ? ["Top 10 mods' share of downloads", (mine.top10 / mine.total * 100).toFixed(1) + "%", `#${myRank} of ${me.length} games (highest = most concentrated)`] : null,
    ["Starfield collections", fmtInt(TP.collections.total), TP.collections.downloads[0] ? `biggest: ${fmtInt(TP.collections.downloads[0].dl)} downloads` : ""],
  ].filter(Boolean);
  document.getElementById("topTiles").innerHTML = tiles.map(([k, v, s]) => `<div class="tile"><span class="k">${k}</span><span class="v${v.replace(/&[#\w]+;/g, "x").length > 22 ? " long" : ""}">${v}</span><span class="s">${s}</span></div>`).join("");

  modTable("topOverallDl", od, [C_CAT, C_REL, C_DL(true), C_EN(false)]);
  modTable("topOverallEn", oe, [C_CAT, C_REL, C_EN(true), C_DL(false)]);

  // categories
  const pick = document.getElementById("topCatPick");
  if (!pick.options.length) {
    pick.innerHTML = `<option value="">All categories (${TP.categories.length})</option>` + TP.categories.map(c => `<option value="${esc(c.name)}">${esc(c.name)} (${fmtInt(c.mods)})</option>`).join("");
    pick.addEventListener("change", drawTopCats);
    document.querySelectorAll("#topCatBy button").forEach(b => b.addEventListener("click", () => {
      topCatBy = b.dataset.v; document.querySelectorAll("#topCatBy button").forEach(x => x.setAttribute("aria-pressed", x === b)); drawTopCats();
    }));
  }
  drawTopCats();

  // trending
  const tr = W && W.trending;
  const trBox = document.getElementById("topTrend");
  if (tr) {
    document.getElementById("topTrendLead").textContent = `Mods ranked by what they gained between the weekly counts of ${tr.since} and ${W.date}, the same 7-day window Nexus uses for its own trending list.`;
    trBox.innerHTML = `<div class="panel"><h3>Downloads gained</h3><div class="tablewrap"><table id="topTrDl"></table></div></div><div class="panel"><h3>Endorsements gained</h3><div class="tablewrap"><table id="topTrEn"></table></div></div>`;
    modTable("topTrDl", tr.downloads, [["Gained", m => "+" + fmtInt(m.g_dl) + (m.new ? ' <span class="na">new</span>' : ""), true], C_DL(false)]);
    modTable("topTrEn", tr.endorsements, [["Gained", m => "+" + fmtInt(m.g_en) + (m.new ? ' <span class="na">new</span>' : ""), true], C_EN(false)]);
  } else {
    const first = W ? iso(t(W.date) + 7 * DAY) : "next week";
    trBox.innerHTML = `<div class="panel"><p class="note">Trending needs two weekly counts a week apart. The first count ran ${W ? W.date : "–"}; the first trending list appears on <b>${first}</b>.</p></div>`;
  }

  // rising
  document.getElementById("topRisingLead").textContent = `Mods released in the last ${TP.rising.days} days (since ${TP.rising.since}).`;
  modTable("topRisingDl", TP.rising.downloads, [C_CAT, C_REL, C_DL(true), C_EN(false)]);
  modTable("topRisingEn", TP.rising.endorsements, [C_CAT, C_REL, C_EN(true), C_DL(false)]);

  // best-loved
  if (W && W.best_loved) {
    const b = W.best_loved;
    document.getElementById("topMinDl").textContent = fmtInt(b.min_dl);
    modTable("topOverallRate", b.top, [C_CAT, C_REL, C_RATE(true), C_EN(false), C_DL(false)]);
    document.getElementById("topOverallRateNote").textContent = `Endorsements per 1,000 downloads, among the ${fmtInt(b.eligible)} mods with at least ${fmtInt(b.min_dl)} downloads (smaller mods can reach high rates from a handful of endorsements). The typical mod gets ${b.median_rate}. Counted weekly, last on ${W.date}.`;
  } else {
    modTable("topOverallRate", [], [], "Counted once a week; the first count hasn't run yet.");
  }

  // authors
  if (W && W.authors) {
    const A_ = W.authors;
    document.getElementById("topAuthorsLead").textContent = `${fmtInt(A_.count)} Nexus accounts have uploaded Starfield mods (adult-flagged mods not counted). Share = the author's part of all ${fmtM(W.downloads_counted)} downloads or ${fmtInt(W.endorsements_counted)} endorsements counted.`;
    const at = (id, rows, key) => {
      const tot = key === "dl" ? W.downloads_counted : W.endorsements_counted;
      document.getElementById(id).innerHTML = `<thead><tr><th class="num">#</th><th>Author</th><th class="num">Mods</th><th class="num ${key === "dl" ? "sorted" : ""}">Downloads</th><th class="num ${key === "en" ? "sorted" : ""}">Endorsements</th><th class="num">Share</th></tr></thead><tbody>` +
        rows.map((a, i) => `<tr><td class="num">${i + 1}</td><td class="game">${esc(a.name)}</td><td class="num">${fmtInt(a.mods)}</td><td class="num ${key === "dl" ? "sorted" : ""}">${fmtM(a.dl)}</td><td class="num ${key === "en" ? "sorted" : ""}">${fmtInt(a.en)}</td><td class="num">${tot ? (a[key] / tot * 100).toFixed(1) + "%" : "–"}</td></tr>`).join("") + "</tbody>";
    };
    at("topAuthorsDl", A_.downloads, "dl"); at("topAuthorsEn", A_.endorsements, "en");
  } else {
    document.getElementById("topAuthorsLead").textContent = "Counted once a week; the first count hasn't run yet.";
  }

  // collections
  const C = TP.collections;
  document.getElementById("topColLead").textContent = `${fmtInt(C.total)} Starfield collections on Nexus (adult-flagged ones left out). A collection is a curated pack of mods that installs in one go. Modlists, which do the same job but are uploaded as mods, are listed at the end.`;
  const ct = (id, rows, key) => {
    document.getElementById(id).innerHTML = rows.length ? `<thead><tr><th class="num">#</th><th>Collection</th><th>Category</th><th class="num ${key === "dl" ? "sorted" : ""}">Downloads</th><th class="num ${key === "en" ? "sorted" : ""}">Endorsements</th><th class="num">Rating</th></tr></thead><tbody>` +
      rows.map((c, i) => `<tr><td class="num">${i + 1}</td><td class="mod"><a href="${colUrl(c)}" rel="noopener">${esc(c.name)}</a><span class="by">by ${esc(c.curator)}</span></td><td>${esc(c.cat)}</td><td class="num ${key === "dl" ? "sorted" : ""}">${fmtInt(c.dl)}</td><td class="num ${key === "en" ? "sorted" : ""}">${fmtInt(c.en)}</td><td class="num">${c.rating != null ? c.rating.toFixed(0) + "%" : "–"} <span class="cnt">${fmtInt(c.ratings)}</span></td></tr>`).join("") + "</tbody>"
      : '<tbody><tr><td class="na">None.</td></tr></tbody>';
  };
  ct("topColDl", C.downloads, "dl"); ct("topColEn", C.endorsements, "en");
  modTable("topModlists", TP.modlists || [], [C_CAT, C_REL, C_DL(true), C_EN(false)], "None found.");
  document.getElementById("topModlistsNote").textContent = TP.modlists ? `${fmtInt(TP.modlists_count)} modlists found. They are left out of every other list in Part 4 (top mods, categories, trending, rising, endorsements per download and authors).` : "";

  drawTopConc();
}
function drawTopCats() {
  if (!TP) return;
  const want = document.getElementById("topCatPick").value;
  const cats = TP.categories.filter(c => !want || c.name === want);
  const key = topCatBy, val = m => key === "downloads" ? `${fmtInt(m.dl)} dl` : `${fmtInt(m.en)} end.`;
  document.getElementById("topCats").innerHTML = cats.map(c => {
    const rows = c[key] || [];
    return `<div class="card"><h3>${esc(c.name)} <span>${fmtInt(c.mods)} mods</span></h3>` +
      (rows.length ? `<ol>${rows.map(m => `<li><a href="${modUrl(m)}" rel="noopener">${esc(m.name)}</a> <span class="v">${val(m)}</span></li>`).join("")}</ol>` : '<p class="note">No mods.</p>') + "</div>";
  }).join("");
}
function drawTopConc() {
  if (!TP || !(TP.concentration || []).length) return;
  const bars = key => TP.concentration.slice().sort((a, b) => b[key] / b.total - a[key] / a.total).map(c => ({
    name: c.name, v: c[key] / c.total * 100, color: c.domain === FOCUS ? "var(--s1)" : null,
    tipExtra: `<div class="r"><span>Top ${key === "top10" ? 10 : 100} mods</span><span>${fmtM(c[key])}</span></div><div class="r"><span>All downloads</span><span>${fmtM(c.total)}</span></div>` }));
  // how Starfield rates: rank on both measures, its Bethesda neighbours, and the modlist effect
  const C = TP.concentration, me = C.find(c => c.domain === FOCUS);
  if (me) {
    const sh = (c, k) => c[k] / c.total * 100;
    const rank = k => C.slice().sort((a, b) => sh(b, k) - sh(a, k)).indexOf(me) + 1;
    const r10 = rank("top10"), r100 = rank("top100"), n = C.length;
    const med = k => { const v = C.map(c => sh(c, k)).sort((a, b) => a - b); return v[Math.floor(v.length / 2)]; };
    const beth = C.filter(c => c.domain !== FOCUS && /skyrim|fallout|oblivion|morrowind/i.test(c.name)).sort((a, b) => b.top10 / b.total - a.top10 / a.total);
    const place = r => r <= Math.ceil(n / 3) ? "among the more concentrated games" : r > n - Math.ceil(n / 3) ? "among the more spread-out games" : "in the middle";
    let s = `<p><b>How Starfield rates.</b> Starfield's top 10 mods take <b>${sh(me, "top10").toFixed(1)}%</b> of its downloads (#${r10} of ${n}, where #1 is the most concentrated; the middle game is ${med("top10").toFixed(1)}%), and its top 100 take <b>${sh(me, "top100").toFixed(1)}%</b> (#${r100} of ${n}). That puts it ${place(Math.round((r10 + r100) / 2))}: no single handful of mods dominates.</p>`;
    const byTop = C.slice().sort((a, b) => sh(b, "top10") - sh(a, "top10"));
    if (beth.length) s += `<p>Compare Bethesda's other games: ${beth.map(c => `${esc(c.name)} ${sh(c, "top10").toFixed(1)}%`).join(", ")}. The full range runs from ${esc(byTop[0].name)} (${sh(byTop[0], "top10").toFixed(1)}%) to ${esc(byTop[n - 1].name)} (${sh(byTop[n - 1], "top10").toFixed(1)}%).</p>`;
    if (me.top10_no_modlists != null && me.top10_no_modlists < me.top10) {
      const alt = me.top10_no_modlists / me.total * 100;
      const altRank = C.filter(c => c !== me && sh(c, "top10") > alt).length + 1;
      s += `<p>Part of Starfield's top-10 share comes from modlists, which bundle many mods into one download. Counting only ordinary mods, its top 10 take <b>${alt.toFixed(1)}%</b>, which would rank #${altRank} of ${n}. Other games' figures still include their own modlists, so this is a rough comparison.</p>`;
    }
    document.getElementById("topConcRate").innerHTML = s;
  }
  barChart(document.getElementById("topConc10"), bars("top10"), v => v.toFixed(1) + "%", "Share of downloads");
  barChart(document.getElementById("topConc100"), bars("top100"), v => v.toFixed(1) + "%", "Share of downloads");
  document.getElementById("topConcNote").textContent = `Counted ${TP.date}. Starfield is in blue. Totals are each game's whole download count from Part 1 (Nexus's own figure), which runs a little higher than the sum of the downloads of the mods listed today.`;
}

// ---------------------------------------------------------------- Part 5: translations and Star Wars
const CR = DATA.critics;
const C_COL = { neither: "var(--s1)", translation: "var(--s2)", starwars: "var(--s3)", franchise: "var(--s7)", presets: "var(--s5)", ai: "var(--s4)" };
function drawCritics() {
  if (!CR) { document.getElementById("part-crit").style.display = "none"; document.querySelectorAll(".toc li.crit, .pk.crit").forEach(e => { e.style.display = "none"; }); return; }
  const tot = CR.total, P = v => v / tot * 100;
  const me = CR.games.find(g => g.domain === FOCUS) || {};
  const n = CR.games.length;
  const D = CR.downloads || {}, hasDl = !!(D.all && D.translation);
  const dshare = g => hasDl && D[g] ? D[g].downloads / D.all.downloads * 100 : null;
  // a rank exists only when every game has the tag (build.py)
  const rk = (key, tail) => me[key + "_rank"] != null ? `#${me[key + "_rank"]} of ${n} games${tail}` : "rank not available yet";
  const tiles = [
    ["Neither translation nor Star Wars", P(CR.neither).toFixed(0) + "%", `${fmtInt(CR.neither)} of ${fmtInt(tot)} Starfield mods`],
    ["Translations", P(CR.translation).toFixed(1) + "%", rk("translation", " by translation share")],
    ["Star Wars (by name)", P(CR.starwars).toFixed(1) + "%", `about ${fmtInt(CR.starwars)} mods`],
    ["Franchise-tagged", P(CR.franchise).toFixed(1) + "%", rk("franchise", "")],
    hasDl ? ["Translations' share of downloads", dshare("translation").toFixed(1) + "%", `against ${P(CR.translation).toFixed(1)}% of mods`] : null,
    hasDl && D.starwars ? ["Star Wars' share of downloads", dshare("starwars").toFixed(1) + "%", `against ${P(CR.starwars).toFixed(1)}% of mods`] : null,
    CR.presets != null ? ["Character presets & saves", P(CR.presets).toFixed(1) + "%", `${fmtInt(CR.presets)} mods` + (me.presets_rank != null ? " · " + rk("presets", "") : "") + (hasDl && D.presets ? ` · ${dshare("presets").toFixed(1)}% of downloads` : "")] : null,
    CR.ai != null ? ["AI-generated or assisted", P(CR.ai).toFixed(1) + "%", `${fmtInt(CR.ai)} mods` + (me.ai_rank != null ? " · " + rk("ai", "") : "") + (hasDl && D.ai ? ` · ${dshare("ai").toFixed(1)}% of downloads` : "")] : null,
    hasDl && D.none ? ["None of the four hot topics", (D.none.mods / D.all.mods * 100).toFixed(0) + "%", `of Starfield mods · ${dshare("none").toFixed(0)}% of downloads`] : null,
  ].filter(Boolean);
  document.getElementById("critTiles").innerHTML = tiles.map(([k, v, s]) => `<div class="tile"><span class="k">${k}</span><span class="v">${v}</span><span class="s">${s}</span></div>`).join("");

  // split bars: translations (including Star Wars translations), Star Wars that aren't translations, neither
  const bar = (label, parts) => {
    const sum = parts.reduce((s, p) => s + p.v, 0) || 1;
    return `<div class="splitbar"><span class="lab">${label}</span><div class="bar" role="img" aria-label="${label}: ${parts.map(p => `${p.name} ${(p.v / sum * 100).toFixed(1)}%`).join(", ")}">` +
      parts.map(p => { const f = p.v / sum * 100; return `<span class="seg2" data-w="${f}" data-bg="${p.color}" title="${p.name}: ${f.toFixed(1)}%">${f >= 7 ? f.toFixed(0) + "%" : ""}</span>`; }).join("") + `</div></div>`;
  };
  const modsParts = [
    { name: "Neither", v: CR.neither, color: C_COL.neither },
    { name: "Translations", v: CR.translation, color: C_COL.translation },
    { name: "Star Wars (not translations)", v: CR.starwars - CR.starwars_translations, color: C_COL.starwars },
  ];
  let html = bar("Mods", modsParts);
  if (hasDl && D.neither) {
    const swOnly = Math.max(0, D.all.downloads - D.translation.downloads - D.neither.downloads);
    html += bar("Downloads", [
      { name: "Neither", v: D.neither.downloads, color: C_COL.neither },
      { name: "Translations", v: D.translation.downloads, color: C_COL.translation },
      { name: "Star Wars (not translations)", v: swOnly, color: C_COL.starwars },
    ]);
  }
  document.getElementById("critBars").innerHTML = html;
  paint(document.getElementById("critBars"));
  document.getElementById("critLegend").innerHTML = modsParts.map(p => `<span><i class="thick" data-bc="${p.color}"></i>${p.name}</span>`).join("");
  paint(document.getElementById("critLegend"));
  document.getElementById("critBarsNote").textContent = hasDl
    ? `Downloads added up from every Starfield mod on ${D._date}. A mod that is both a translation and Star Wars counts once, as a translation.`
    : "Downloads by group appear after the first weekly count.";

  const cmp = (key, el) => barChart(document.getElementById(el), CR.games.slice().sort((a, b) => b[key] - a[key]).map(g => ({
    name: g.name, v: g[key], color: g.domain === FOCUS ? "var(--s1)" : null,
    tipExtra: g[key + "_new90"] != null ? `<div class="r"><span>Share of new mods (90 d)</span><span>${g[key + "_new90"].toFixed(1)}%</span></div><div class="r"><span>Mods</span><span>${fmtInt(g.mods)}</span></div>` : "" })),
    v => v.toFixed(1) + "%", "Share of mods");
  const cmpOr = (key, el) => { if (CR.games.every(g => g[key] != null)) cmp(key, el); else document.getElementById(el).innerHTML = "<p class=\"note\">Collecting.</p>"; };
  (REDRAW.critcmp = () => {
    cmpOr("translation", "critTr");
    cmpOr("franchise", "critFr");
    if (CR.games.every(g => g.presets != null)) cmp("presets", "critPr"); else document.getElementById("critPr").innerHTML = "<p class=\"note\">Collecting.</p>";
    if (CR.games.every(g => g.ai != null)) cmp("ai", "critAi"); else document.getElementById("critAi").innerHTML = "<p class=\"note\">Collecting.</p>";
  })();
  document.getElementById("critTerms").textContent = (CR.sw_terms || []).map(s => `"${s}"`).join(", ");
  drawCritTrend();
}
function drawCritTrend() {
  if (!CR) return;
  // a dot sits in the middle of its quarter, or of the part of it so far (up to the day these counts were made)
  const mid = q => { const d = new Date(t(q.start)); return (t(q.start) + (q.partial ? t(CR.date) : Date.UTC(d.getUTCFullYear(), Math.floor(d.getUTCMonth() / 3) * 3 + 3, 1))) / 2; };
  let qs = CR.quarters.map(q => ({ ms: mid(q), q }));
  qs = RANGE.crit === "launch" ? qs.filter(x => x.ms >= LAUNCH) : qs.slice(-8);
  document.getElementById("critLaunchNote").hidden = !qs.some(x => x.q.start === "2023-09-01");
  const partial = new Set(qs.filter(x => x.q.partial).map(x => x.ms));
  document.getElementById("critPartialNote").hidden = !partial.size;
  const series = [["translation", "Translations"], ["starwars", "Star Wars (by name)"], ["franchise", "Franchise-tagged"], ["presets", "Character presets & saves"], ["ai", "AI content"]].filter(([k]) => qs.some(x => x.q[k] != null)).map(([k, name]) => ({
    name, label: name, color: C_COL[k], width: 2, dots: true, always: true, pts: qs.filter(x => x.q[k] != null).map(x => [x.ms, x.q[k]]) }));
  document.getElementById("critTrendLegend").innerHTML = series.map(s => `<span><i data-bc="${s.color}"></i>${s.name}</span>`).join("");
  paint(document.getElementById("critTrendLegend"));
  if (!qs.length) { document.getElementById("critTrend").innerHTML = '<p class="note">No quarters in range.</p>'; return; }
  lineChart(document.getElementById("critTrend"), { series, x0: Math.min(...qs.map(x => x.ms)) - 30 * DAY, x1: Math.max(...qs.map(x => x.ms)) + 30 * DAY, zero: true,
    head: ms => quarterName(iso(ms)) + (partial.has(ms) ? " (so far)" : ""), yfmt: v => v.toFixed(0) + "%", tipfmt: v => v.toFixed(1) + "%", aria: "Share of new Starfield mods that are translations, Star Wars or franchise-tagged, by quarter" });
}

Object.assign(REDRAW, { race: drawRace, dl: drawDl, mods: drawMods, newmods: drawNewMods, mix: drawTypeMix, typeline: drawTypeLines, crit: drawCritTrend, topconc: drawTopConc });
drawTop();
drawCritics();
drawTypes();
document.querySelectorAll("span.range[data-chart]").forEach(seg => {
  const name = seg.dataset.chart;
  seg.innerHTML = RANGE_OPTS[name].map(([v, label]) => `<button type="button" data-v="${v}" aria-pressed="${RANGE[name] === v}">${label}</button>`).join("");
  seg.querySelectorAll("button").forEach(b => b.addEventListener("click", () => {
    RANGE[name] = b.dataset.v; seg.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", x === b)); REDRAW[name]();
  }));
});
function drawAll() { hideTip(); Object.values(REDRAW).forEach(fn => fn()); }
// Data notices: snapshots or games the collector refused in the last 7 days
if ((DATA.issues || []).length) {
  const box = document.getElementById("issues");
  box.hidden = false;
  box.innerHTML = `<b>⚠ Data notice:</b> some recent numbers from Nexus looked wrong and were left out, so charts and headlines skip them.<ul>` +
    DATA.issues.map(i => `<li>${esc(i.date)}: ${esc(i.what)}${i.detail ? " (" + esc(i.detail) + ")" : ""}</li>`).join("") + "</ul>";
}
// Headlines: generated server-side (headlines.py) from today's data; names are already HTML-escaped there.
// Each Part is {prev, items: [{k, t, new}]}: "new" = not among the previous report's headlines (older builds: plain strings).
document.querySelectorAll(".headlines[data-part]").forEach(box => {
  const part = (DATA.headlines || {})[box.dataset.part] || [];
  const items = (Array.isArray(part) ? part : part.items || []).map(h => typeof h === "string" ? {t: h} : h);
  if (!items.length) { box.style.display = "none"; return; }
  const prev = Array.isArray(part) ? null : part.prev;
  const n = items.filter(h => h.new).length;
  const note = !prev ? "new headlines will be marked from the next report"
    : n ? `<b>${n} new</b> since ${prev}` : `no new headlines since ${prev}`;
  const link = document.querySelector(`.toc a[href="#${box.id}"]`);  // bold menu link when this Part has new headlines
  if (link && n) { link.classList.add("has-new"); link.title = `${n} new since ${prev}`; }
  box.innerHTML = `<h3>Headlines <span>as of ${DATA.latest_snapshot}, written automatically from the data · ${note}</span></h3><ol>` +
    items.map(h => `<li>${h.new ? '<span class="new">New</span>' : ""}${h.t}</li>`).join("") + `</ol>`;
});
renderPickers(); drawPassTable();
drawAll();
// redraw when the page column changes width: a window resize, Hide menu or Show menu (also a menu already hidden
// when the page opens, which the menu script applies after these charts are drawn)
const column = document.querySelector("main");
let rt, mainWidth = column.clientWidth;
new ResizeObserver(() => {
  if (column.clientWidth === mainWidth) return;
  mainWidth = column.clientWidth;
  clearTimeout(rt); rt = setTimeout(drawAll, 150);
}).observe(column);
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawAll);
})();
