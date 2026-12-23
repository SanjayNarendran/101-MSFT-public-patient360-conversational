/* Insights tab: what happened, where and why. Revenue to cash, receivables, denials, payers, mid-cycle, patient access,
   patient balances and benchmarks for the seven hospitals; intelligence.js adds the forecasts to the same tab and core.js
   groups both sets of chapters by topic on the rail. Every number in the text is computed from RCM_DATA, so a
   rebuild of the data keeps the words right; charts read the theme's CSS variables each time they are drawn. */
(function () {
  "use strict";

  const VIEW = "insights";
  const KPI_IDS = ["net_revenue", "cash", "ar_days", "ar_90", "denial_rate", "denial_wo", "clean_claim", "dnfb_days", "bad_debt", "pos", "cmi", "cost_to_collect"];
  const BUCKETS = ["0-30", "31-60", "61-90", "91-120", "121-180", "181-365", "365+"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
  const CAT_SHORT = {
    "Eligibility and registration": "Eligibility, registration",
    "Missing information and documentation": "Missing information",
    "Coding and bundling": "Coding, bundling",
    "Non-covered service": "Non-covered",
    "Duplicate claim": "Duplicate",
  };
  const NO_DATA = '<p class="fig-note">No data for this view.</p>';
  const FS = 12; // chart label size in px; axis ticks, line labels and annotations all use it

  // Interactive choices survive re-renders (theme, resize and role changes redraw the whole tab).
  const ST = {
    bridge: "fytd", facSort: { key: "net", dir: -1 }, paySort: { key: "net_revenue", dir: -1 }, cdiSort: { key: "reviewed", dir: 1 },
    payer: null, dnfb: "amt", carc: null, arStatus: null, dnfbFac: null, ptStatus: null, auth: null, collapsed: new Set(),
  };

  // --- small helpers ---------------------------------------------------------------------------------------------
  const R = () => window.RCM;
  const DATA = () => (window.RCM && window.RCM.DATA) || window.RCM_DATA || {};
  const arr = (v) => (Array.isArray(v) ? v : []);
  const css = (v) => R().css(v);
  const esc = (s) => R().esc(s);
  const usd = (v, d) => R().usd(v, d);
  const pct = (v, d) => R().pct(v, d == null ? 1 : d);
  const num = (v, d) => R().num(v, d || 0);
  const d1 = (v) => (v == null || !isFinite(v) ? "—" : Number(v).toFixed(1));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const mean = (a) => { const v = arr(a).filter((x) => x != null && isFinite(x)); return v.length ? d3.mean(v) : null; };
  const sum = (rows, f) => arr(rows).reduce((s, r) => s + (Number(typeof f === "function" ? f(r) : r[f]) || 0), 0);
  function group(rows, f) {
    const m = new Map();
    arr(rows).forEach((r) => { const k = typeof f === "function" ? f(r) : r[f]; if (!m.has(k)) m.set(k, []); m.get(k).push(r); });
    return m;
  }
  const kpi = (id) => arr(DATA().kpis).find((k) => k.id === id) || {};
  const parse = (s) => R().parseDate(s);
  const pad2 = (n) => String(n).padStart(2, "0");
  const isoOf = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
  const addYears = (s, n) => `${Number(String(s).slice(0, 4)) + n}${String(s).slice(4)}`;
  const monthLong = (s) => { const d = parse(s); return `${MONTHS[d.getMonth()]} ${d.getFullYear()}`; };
  const word = (n) => (n >= 0 && n < WORDS.length ? WORDS[n] : num(n));
  const cap = (s) => String(s).charAt(0).toUpperCase() + String(s).slice(1);
  const lower = (s) => String(s).charAt(0).toLowerCase() + String(s).slice(1);
  const facShort = (code) => String(R().facName(code)).replace(/^Contoso\s+/, "").replace(/\s+(Hospital|Medical Center)$/, "");
  const catShort = (c) => CAT_SHORT[c] || c;
  const joinAnd = (xs) => (xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
  const properName = (s) => String(s || "").toLowerCase().replace(/(^|[\s,'-])([a-z\u00e0-\u00ff])/g, (m, a, b) => a + b.toUpperCase());
  const benchName = (label) => String(label || "").replace(/\s*[\d.,]+\s*%?\s*$/, "").trim();
  const signed = (v, f) => `${v > 0 ? "+" : v < 0 ? "\u2212" : ""}${f(Math.abs(v))}`;
  const ptsTxt = (v, d) => `${v > 0 ? "+" : v < 0 ? "\u2212" : ""}${(Math.abs(v) * 100).toFixed(d == null ? 1 : d)} pts`;
  function payerShortByName(name) {
    const p = arr((DATA().meta || {}).payers).find((q) => q.name === name);
    return p ? p.short : name;
  }

  function periods() {
    const m = DATA().meta || {};
    const asOf = String(m.as_of || ""), fyStart = String(m.fy_start || "");
    const fyNum = Number(String(m.fy || "").replace(/\D/g, "")) || Number(fyStart.slice(0, 4)) + 1;
    const a = parse(asOf);
    const dim = new Date(a.getFullYear(), a.getMonth() + 1, 0).getDate();
    const partial = a.getDate() < dim;
    const curMonth = `${asOf.slice(0, 7)}-01`;
    const lastFull = partial ? isoOf(new Date(a.getFullYear(), a.getMonth() - 1, 1)) : curMonth;
    const elapsed = Math.max(1, Math.round((a - parse(fyStart)) / 86400000) + 1);
    return { asOf, fyStart, prevStart: addYears(fyStart, -1), fy: m.fy || `FY${fyNum}`, prevFy: `FY${fyNum - 1}`, fyNum, curMonth, lastFull, partial, partialDays: a.getDate(), elapsed };
  }
  const fyOfMonth = (iso, P) => Number(String(iso).slice(0, 4)) + (String(iso).slice(5, 7) >= P.fyStart.slice(5, 7) && P.fyStart.slice(5, 7) !== "01" ? 1 : 0);

  function fmtVal(fmt, v, digits) {
    if (v == null || !isFinite(v)) return "\u2014";
    switch (fmt) {
      case "usd": return usd(v);
      case "usdfull": return R().usdFull(v);
      case "pct": return pct(v, digits == null ? 1 : digits);
      case "days": return Number(v).toFixed(digits == null ? 1 : digits);
      case "num3": return Number(v).toFixed(digits == null ? 3 : digits);
      case "x": return `${Number(v).toFixed(digits == null ? 2 : digits)}\u00d7`;
      default: return num(v, digits || 0);
    }
  }
  function axisUsd(v, step) {
    const a = Math.abs(v), s = v < 0 ? "\u2212" : "";
    if (a < 1e-9) return "$0";
    if (a >= 1e9) return `${s}$${d3.format(step >= 1e9 ? ".0f" : step >= 1e8 ? ".1f" : ".2f")(a / 1e9)}B`;
    if (a >= 1e6) return `${s}$${d3.format(step >= 1e6 ? ".0f" : step >= 1e5 ? ".1f" : ".2f")(a / 1e6)}M`;
    if (a >= 1e3) return `${s}$${d3.format(step >= 1e3 ? ".0f" : ".1f")(a / 1e3)}K`;
    return `${s}$${d3.format(".0f")(a)}`;
  }
  function tickFmt(fmt, ticks) {
    const step = ticks.length > 1 ? Math.abs(ticks[1] - ticks[0]) : Math.abs(ticks[0]) || 1;
    if (fmt === "usd") return (v) => axisUsd(v, step);
    if (fmt === "pct") { const p = step * 100, dg = p >= 0.999 ? 0 : p >= 0.0999 ? 1 : 2; return (v) => `${(v * 100).toFixed(dg)}%`; }
    if (fmt === "days") return (v) => d3.format(step >= 1 ? ".0f" : ".1f")(v);
    if (fmt === "num3") return (v) => d3.format(".2f")(v);
    if (fmt === "x") return (v) => `${d3.format(".1f")(v)}\u00d7`;
    return (v) => d3.format("~s")(v);
  }

  // --- theme colours (resolved on every render so dark mode works) ------------------------------------------------
  const C = {};
  const mix = (a, b, t) => d3.interpolateRgb(a, b)(clamp(t, 0, 1));
  function refreshColors() {
    ["text", "text-2", "muted", "bg", "surface-2", "surface-3", "border", "border-strong", "grid", "accent", "good", "neutral", "olive", "kraft", "sky", "fig"]
      .forEach((k) => { C[k] = css(`--${k}`) || "#888888"; });
    C.soft = mix(C.bg, C.accent, 0.16);
  }
  function lum(c) {
    const r = d3.rgb(c), f = (u) => { u /= 255; return u <= 0.03928 ? u / 12.92 : Math.pow((u + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(r.r) + 0.7152 * f(r.g) + 0.0722 * f(r.b);
  }
  function inkOn(bg) {
    const L = lum(bg), ct = (c) => { const l = lum(c); return (Math.max(L, l) + 0.05) / (Math.min(L, l) + 0.05); };
    return ct(C.text) >= ct(C.bg) ? C.text : C.bg;
  }
  const halo = (sel) => sel.attr("paint-order", "stroke").attr("stroke", C.bg).attr("stroke-width", 3).attr("stroke-linejoin", "round");

  // --- text measurement for labels that must fit ------------------------------------------------------------------
  let FONT = "sans-serif", mctx = null;
  function textW(s, size, weight) {
    if (!mctx) mctx = document.createElement("canvas").getContext("2d");
    mctx.font = `${weight || 400} ${size || 12}px ${FONT}`;
    return mctx.measureText(String(s == null ? "" : s)).width;
  }
  function fitText(s, px, size, weight) {
    s = String(s == null ? "" : s);
    if (px <= 8) return "";
    if (textW(s, size, weight) <= px) return s;
    let lo = 0, hi = s.length;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (textW(`${s.slice(0, mid)}\u2026`, size, weight) <= px) lo = mid; else hi = mid - 1; }
    return lo ? `${s.slice(0, lo).trimEnd()}\u2026` : "";
  }
  function wrapLabel(g, x, y, text, maxW, size) {
    const fs = size || 11, words = String(text).split(" "), lines = [];
    let cur = "";
    words.forEach((wd) => { const t = cur ? `${cur} ${wd}` : wd; if (cur && textW(t, fs) > maxW) { lines.push(cur); cur = wd; } else cur = t; });
    if (cur) lines.push(cur);
    lines.slice(0, 3).forEach((ln, i) => g.append("text").attr("x", x).attr("y", y + i * (fs + 2)).attr("text-anchor", "middle").attr("fill", C["text-2"]).attr("font-size", fs).text(ln));
  }

  // --- tooltips, Ask Copilot, figure shells -------------------------------------------------------------------------
  const askOpen = () => { const pop = document.getElementById("qcPop"); return !!(pop && !pop.hidden); };
  const tip = (ev, html) => { if (askOpen()) { R().hideTip(); return; } R().showTip(ev, html); };
  const untip = () => R().hideTip();
  const tH = (s) => `<div class="tt-head">${esc(s)}</div>`;
  const tR = (label, value, color) => `<div class="tt-row">${color ? `<i style="background:${color}"></i>` : ""}${esc(label)}<b>${esc(value)}</b></div>`;
  const tS = (s) => `<div class="tt-sub">${esc(s)}</div>`;
  function ask(el, o) {
    if (!el || !o) return;
    const asOf = R().date((DATA().meta || {}).as_of);
    R().bindAsk(el, { kind: o.kind || "Figure", title: o.title || "", sub: o.sub || "", context: `${o.context || ""} Data as of ${asOf}.`.trim(), prompts: arr(o.prompts).filter(Boolean).slice(0, 4) });
  }
  let FIG = 0, INFO = 0;
  const FIGN = {};
  function fig(o) {
    FIG += 1;
    FIGN[o.chart] = FIG;
    return R().fig(Object.assign({}, o, { eyebrow: `Fig ${FIG} \u00b7 ${o.eyebrow}` }));
  }
  function figOf(root, chart) {
    const c = root.querySelector(`[data-chart="${chart}"]`);
    return { el: c, fig: c ? c.closest(".fig") : null };
  }
  function setFig(f, chart, o) {
    if (!f) return;
    if (o.eyebrow != null) f.querySelector(".eyebrow").textContent = `Fig ${FIGN[chart]} \u00b7 ${o.eyebrow}`;
    if (o.title != null) f.querySelector("h3").textContent = o.title;
    if (o.sub != null) {
      let s = f.querySelector(".sub");
      if (!s) { s = document.createElement("p"); s.className = "sub"; f.querySelector("h3").after(s); }
      s.innerHTML = o.sub;
    }
  }
  const info = (label, cols) => R().moreInfo(`insInfo${++INFO}`, label, cols);
  const legendBlock = (items) => `<div class="legend-inline ins-legend">${items.map((l) => `<span><i class="sw ${esc(l.cls || "")}"${l.color ? ` style="background:${l.color}"` : ""}></i>${esc(l.label)}</span>`).join("")}</div>`;
  // heading inside a chart panel: what the panel measures, then its latest value and the change when there is one
  const panelHead = (t, v, c) => `<div class="ins-ph"><span class="ins-ph-t">${esc(t)}</span>${v != null && v !== "" ? `<span class="ins-ph-v">${esc(v)}</span>` : ""}${c ? `<span class="ins-ph-c">${esc(c)}</span>` : ""}</div>`;
  function chips(name, options, current, label) {
    return `<div class="ins-chips" role="group" aria-label="${esc(label || name)}" data-chips="${esc(name)}">${options.map((o) =>
      `<button type="button" class="chip-btn${o.v === current ? " on" : ""}" data-v="${esc(o.v)}" aria-pressed="${o.v === current}">${esc(o.label)}</button>`).join("")}</div>`;
  }
  function bindChips(root, name, fn) {
    const box = root.querySelector(`[data-chips="${name}"]`);
    if (!box) return;
    box.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
      box.querySelectorAll("button").forEach((x) => { const on = x === b; x.classList.toggle("on", on); x.setAttribute("aria-pressed", String(on)); });
      fn(b.dataset.v);
    }));
  }
  function keepCollapse(inner) {
    const sec = inner.closest(".chapter");
    if (!sec) return;
    const btn = sec.querySelector(".chapter-act");
    if (ST.collapsed.has(sec.id)) {
      sec.classList.add("collapsed");
      btn.setAttribute("aria-expanded", "false");
      btn.querySelector(".chapter-act-lbl").textContent = "Show";
    }
    btn.addEventListener("click", () => { if (sec.classList.contains("collapsed")) ST.collapsed.add(sec.id); else ST.collapsed.delete(sec.id); });
  }

  // --- SVG scaffolding and axes ---------------------------------------------------------------------------------------
  function elW(el, fb) { const w = (el && (el.getBoundingClientRect().width || el.clientWidth)) || fb || 600; return Math.max(240, Math.floor(w)); }
  function mkSvg(el, W, H) {
    el.innerHTML = "";
    return d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H).attr("font-size", FS).attr("class", "ins-svg");
  }
  function yLabelWidth(y, fmt, n) { const t = y.ticks(n || 4), f = tickFmt(fmt, t); return Math.ceil((d3.max(t, (v) => textW(f(v), FS)) || 20) + 12); }
  function gridY(g, y, w, fmt, n) {
    const t = y.ticks(n || 4), f = tickFmt(fmt, t);
    t.forEach((v) => {
      g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(v)).attr("y2", y(v)).attr("stroke", C.grid);
      g.append("text").attr("x", -8).attr("y", y(v) + 3.5).attr("text-anchor", "end").attr("fill", C.muted).attr("font-size", FS).text(f(v));
    });
  }
  function timeAxis(g, x, h, w, minGap) {
    const [a, b] = x.domain();
    const n = Math.max(2, Math.floor(w / (minGap || 62)));
    const months = Math.max(1, d3.timeMonth.count(a, b));
    const step = [1, 2, 3, 4, 6, 12].find((s) => months / s <= n) || 12;
    const ticks = x.ticks(d3.timeMonth.every(step));
    const ax = g.append("g").attr("transform", `translate(0,${h})`);
    ax.append("line").attr("x2", w).attr("stroke", C["border-strong"]);
    ticks.forEach((t) => {
      const xp = x(t);
      ax.append("line").attr("x1", xp).attr("x2", xp).attr("y2", 4).attr("stroke", C["border-strong"]);
      ax.append("text").attr("x", xp).attr("y", 16).attr("text-anchor", "middle").attr("fill", C.muted).attr("font-size", FS)
        .text(t.getMonth() === 0 ? String(t.getFullYear()) : MONTHS[t.getMonth()]);
    });
  }
  function numAxis(g, x, h, w, ticks, fmt) {
    const tv = ticks || x.ticks(Math.max(3, Math.floor(w / 60)));
    const ax = g.append("g").attr("transform", `translate(0,${h})`);
    ax.append("line").attr("x2", w).attr("stroke", C["border-strong"]);
    tv.forEach((t) => {
      ax.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y2", 4).attr("stroke", C["border-strong"]);
      ax.append("text").attr("x", x(t)).attr("y", 16).attr("text-anchor", "middle").attr("fill", C.muted).attr("font-size", FS).text(fmt ? fmt(t) : t);
    });
  }
  function bandLabels(g, x, rows, y, w, key) {
    const every = Math.ceil(rows.length / Math.max(3, Math.floor(w / 54)));
    rows.forEach((r, i) => {
      if (i % every) return;
      g.append("text").attr("x", x(r[key || "x"]) + x.bandwidth() / 2).attr("y", y).attr("text-anchor", "middle").attr("fill", C.muted).attr("font-size", FS)
        .text(R().monthLabel(r[key || "x"]));
    });
  }
  function placeLabels(labs, gap, lo, hi) {
    labs.sort((a, b) => a.y - b.y);
    for (let i = 1; i < labs.length; i++) if (labs[i].y - labs[i - 1].y < gap) labs[i].y = labs[i - 1].y + gap;
    const over = labs.length ? labs[labs.length - 1].y - hi : 0;
    if (over > 0) labs.forEach((l) => { l.y -= over; });
    for (let i = labs.length - 2; i >= 0; i--) if (labs[i + 1].y - labs[i].y < gap) labs[i].y = labs[i + 1].y - gap;
    if (labs.length && labs[0].y < lo) { const d = lo - labs[0].y; labs.forEach((l) => { l.y += d; }); }
    return labs;
  }

  // --- line chart: time or numeric x, reference lines, markers, end labels, crosshair tooltip -------------------------
  function lineChart(el, o) {
    if (!el) return null;
    const numeric = o.xType === "linear";
    const px = numeric ? (v) => Number(v) : (v) => parse(v);
    const keyOf = (v) => (numeric ? Number(v) : String(v));
    const series = arr(o.series).map((s, i) => Object.assign({ i }, s, { points: arr(s.points).filter((p) => p && p.y != null && isFinite(p.y)) })).filter((s) => s.points.length);
    if (!series.length) { el.innerHTML = NO_DATA; return null; }
    const W = elW(el), H = o.height || 240;
    const all = series.flatMap((s) => s.points);
    const refs = arr(o.refs).filter((r) => r && r.y != null && isFinite(r.y));
    let lo = d3.min(all, (p) => p.y), hi = d3.max(all, (p) => p.y);
    refs.forEach((r) => { lo = Math.min(lo, r.y); hi = Math.max(hi, r.y); });
    const zero = o.zero !== false;
    if (zero) lo = Math.min(0, lo);
    const span = hi - lo || Math.abs(hi) || 1;
    const y = d3.scaleLinear().domain([o.yMin != null ? o.yMin : zero ? lo : lo - span * 0.1, o.yMax != null ? o.yMax : hi + span * 0.1]);
    if (o.nice !== false) y.nice(o.yTicks || 4);
    // Direct labels at the line ends: the name, then its value (the last value unless o.endCols asks for others).
    // Crowded labels are pushed apart and tied back to their line by a short leader.
    const ends = o.endLabels !== false && (series.length > 1 || o.endLabels === true);
    const lastOf = (s) => s.points[s.points.length - 1];
    const ecols = ends ? (o.endCols || [{ v: (s) => lastOf(s).y }]) : [];
    const ecTxt = (c, s) => { const v = c.v(s); return v == null || !isFinite(v) ? "\u2014" : c.fmt ? c.fmt(v) : fmtVal(o.fmt, v, o.digits); };
    const ecW = ecols.map((c) => Math.ceil(Math.max(c.head ? textW(c.head, FS) : 0, d3.max(series, (s) => textW(ecTxt(c, s), FS, 700)) || 0)) + 10);
    const LEAD = 14, heads = ends && ecols.some((c) => c.head);
    const nameW = ends ? Math.ceil(d3.max(series, (s) => textW(s.label || s.name, FS, s.emph ? 700 : 500))) : 0;
    const endW = ends ? Math.min(LEAD + nameW + d3.sum(ecW) + 4, o.endMax || Math.max(170, W * 0.46)) : 0;
    const nmW = ends ? Math.max(30, endW - LEAD - d3.sum(ecW) - 4) : 0;
    // a single line gets its latest value written at its end
    const lastLab = !ends && o.lastLabel !== false && series.length === 1;
    const lastTxt = lastLab ? (o.lastFmt ? o.lastFmt(lastOf(series[0]).y) : fmtVal(o.fmt, lastOf(series[0]).y, o.digits)) : "";
    const m = {
      t: (o.top != null ? o.top : 14) + (heads ? FS + 6 : 0), b: o.xAxis === false ? 6 : 24, l: o.left || yLabelWidth(y, o.fmt, o.yTicks),
      r: ends ? endW : lastLab ? Math.max(o.right || 12, Math.ceil(textW(lastTxt, FS, 700)) + 14) : o.right || 12,
    };
    const w = Math.max(60, W - m.l - m.r), h = Math.max(30, H - m.t - m.b);
    y.range([h, 0]);
    const x = (numeric ? d3.scaleLinear() : d3.scaleTime()).domain(o.xDomain ? o.xDomain.map(px) : d3.extent(all, (p) => px(p.x))).range([0, w]);
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    arr(o.bands).forEach((b) => {
      const x0 = clamp(x(px(b.x0)), 0, w), x1 = clamp(x(px(b.x1)), 0, w);
      if (!(x1 > x0)) return;
      g.append("rect").attr("x", x0).attr("y", 0).attr("width", x1 - x0).attr("height", h).attr("fill", C["surface-2"]);
      if (b.label) g.append("text").attr("x", x1 - 4).attr("y", 11).attr("text-anchor", "end").attr("fill", C.muted).attr("font-size", FS).text(b.label);
    });
    gridY(g, y, w, o.fmt, o.yTicks);
    if (o.xAxis !== false) { if (numeric) numAxis(g, x, h, w, o.xTicks, o.xTickFmt); else timeAxis(g, x, h, w); }
    refs.forEach((r) => {
      const yy = y(r.y), col = r.color || C.text;
      g.append("line").attr("x1", 0).attr("x2", w).attr("y1", yy).attr("y2", yy).attr("stroke", col).attr("stroke-width", 1.1).attr("stroke-dasharray", "5,4").attr("stroke-opacity", 0.75);
      if (r.label) halo(g.append("text").attr("x", r.align === "right" ? w - 4 : 4).attr("text-anchor", r.align === "right" ? "end" : "start")
        .attr("y", yy + (r.below ? FS + 3 : -5)).attr("fill", col).attr("font-size", FS).attr("font-weight", 500).text(r.label));
    });
    const pal = o.palette || [C.text, C.accent, C.good, C.olive, C.kraft, C.sky, C.fig, C.neutral];
    const curve = o.curve || d3.curveMonotoneX;
    const ln = d3.line().x((d) => x(px(d.x))).y((d) => y(d.y)).curve(curve);
    series.slice().sort((a, b) => (a.emph ? 1 : 0) - (b.emph ? 1 : 0)).forEach((s) => {
      s.col = s.color || pal[s.i % pal.length];
      const sw = s.width || (s.emph ? 2.4 : series.length > 4 ? 1.3 : 1.9);
      if (o.area && series.length === 1) {
        g.append("path").datum(s.points).attr("fill", s.col).attr("fill-opacity", 0.07)
          .attr("d", d3.area().x((d) => x(px(d.x))).y0(y(Math.max(y.domain()[0], 0))).y1((d) => y(d.y)).curve(curve));
      }
      const solid = o.partialFrom ? s.points.filter((p) => keyOf(p.x) < o.partialFrom) : s.points;
      g.append("path").datum(solid).attr("fill", "none").attr("stroke", s.col).attr("stroke-width", sw).attr("stroke-opacity", s.opacity || 1)
        .attr("stroke-dasharray", s.dash || null).attr("d", ln);
      if (o.partialFrom) {
        const part = s.points.filter((p) => keyOf(p.x) >= o.partialFrom);
        if (part.length && solid.length) g.append("path").datum([solid[solid.length - 1], ...part]).attr("fill", "none").attr("stroke", s.col).attr("stroke-width", sw).attr("stroke-dasharray", "2,3").attr("d", ln);
      }
      if (s.dots) g.selectAll(null).data(s.points).join("circle").attr("cx", (d) => x(px(d.x))).attr("cy", (d) => y(d.y)).attr("r", s.emph ? 2.6 : 2).attr("fill", s.col);
    });
    if (ends) {
      const labs = series.map((s) => { const p = lastOf(s); return { s, x0: x(px(p.x)), y0: y(p.y), y: y(p.y) }; });
      placeLabels(labs, FS + 3, 5, h + 2);
      const ex = w + LEAD;
      if (heads) {
        let cx = ex + nmW;
        ecols.forEach((c, j) => { cx += ecW[j]; if (c.head) g.append("text").attr("x", cx).attr("y", -8).attr("text-anchor", "end").attr("fill", C["text-2"]).attr("font-size", FS).text(c.head); });
      }
      const lg = g.append("g").attr("class", "ins-ends");
      labs.forEach((l) => {
        const col = l.s.labelColor || l.s.col, wt = l.s.emph ? 700 : 500;
        lg.append("path").attr("d", `M${l.x0 + 3},${l.y0}L${Math.max(l.x0 + 3, w + 3)},${l.y0}L${ex - 3},${l.y}`).attr("fill", "none").attr("stroke", l.s.col).attr("stroke-width", 1).attr("stroke-opacity", 0.7);
        lg.append("text").attr("x", ex).attr("y", l.y + 4).attr("fill", col).attr("font-size", FS).attr("font-weight", wt).text(fitText(l.s.label || l.s.name, nmW, FS, wt));
        let cx = ex + nmW;
        ecols.forEach((c, j) => {
          cx += ecW[j];
          lg.append("text").attr("class", "tn").attr("x", cx).attr("y", l.y + 4).attr("text-anchor", "end").attr("fill", col).attr("font-size", FS).attr("font-weight", l.s.emph ? 700 : 600).text(ecTxt(c, l.s));
        });
      });
    }
    if (lastLab) {
      const s = series[0], p = lastOf(s), lx = x(px(p.x)), ly = y(p.y);
      g.append("circle").attr("cx", lx).attr("cy", ly).attr("r", 3.4).attr("fill", s.col).attr("stroke", C.bg).attr("stroke-width", 1.4);
      halo(g.append("text").attr("class", "tn").attr("x", lx + 7).attr("y", ly + 4).attr("fill", s.col).attr("font-size", FS).attr("font-weight", 700).text(lastTxt));
    }
    arr(o.markers).forEach((mk) => {
      const xp = x(px(mk.x));
      if (!(xp >= 0 && xp <= w)) return;
      const col = mk.color || C.accent;
      g.append("line").attr("x1", xp).attr("x2", xp).attr("y1", 0).attr("y2", h).attr("stroke", col).attr("stroke-dasharray", "3,3");
      if (mk.label) halo(g.append("text").attr("x", mk.anchor === "end" ? xp - 4 : xp + 4).attr("text-anchor", mk.anchor === "end" ? "end" : "start").attr("y", mk.y != null ? mk.y : 10)
        .attr("fill", col).attr("font-size", FS).attr("font-weight", 600).text(mk.label));
    });
    if (o.hover !== false) {
      const keys = Array.from(new Set(all.map((p) => keyOf(p.x)))).sort((a, b) => px(a) - px(b));
      const xsK = keys.map((k) => x(px(k)));
      series.forEach((s) => { s.map = new Map(s.points.map((p) => [keyOf(p.x), p])); });
      const cross = g.append("line").attr("y1", 0).attr("y2", h).attr("stroke", C["text-2"]).attr("stroke-opacity", 0);
      const dots = g.append("g");
      g.append("rect").attr("width", w).attr("height", h).attr("fill", "transparent")
        .on("mousemove", (ev) => {
          const [mx] = d3.pointer(ev);
          let bi = d3.bisectLeft(xsK, mx);
          if (bi >= xsK.length) bi = xsK.length - 1;
          if (bi > 0 && Math.abs(xsK[bi - 1] - mx) < Math.abs(xsK[bi] - mx)) bi -= 1;
          const k = keys[bi], xp = xsK[bi];
          cross.attr("x1", xp).attr("x2", xp).attr("stroke-opacity", 0.45);
          const rows = series.map((s) => ({ s, p: s.map.get(k) })).filter((r) => r.p).sort((a, b) => b.p.y - a.p.y);
          dots.selectAll("circle").data(rows).join("circle").attr("cx", xp).attr("cy", (r) => y(r.p.y)).attr("r", 3).attr("fill", (r) => r.s.col).attr("stroke", C.bg).attr("stroke-width", 1.2);
          const head = o.tipTitle ? o.tipTitle(k) : numeric ? `Day ${k}` : o.period === "week" ? `Week ending ${R().date(k)}` : o.period === "day" ? R().date(k) : monthLong(k);
          tip(ev, tH(head) + rows.slice(0, 12).map((r) => tR(r.s.name, fmtVal(o.fmt, r.p.y, o.digits), r.s.col)).join("") + (o.tipExtra ? o.tipExtra(k, rows) : ""));
        })
        .on("mouseleave", () => { cross.attr("stroke-opacity", 0); dots.selectAll("*").remove(); untip(); });
    }
    return { svg, g, x, y, w, h, m, px };
  }

  // --- small multiple line (one panel of a grid) ----------------------------------------------------------------------
  function miniLine(el, pts, o) {
    const p = arr(pts).filter((q) => q.y != null && isFinite(q.y));
    if (p.length < 2) { el.innerHTML = ""; return; }
    const W = elW(el, 220), H = o.height || 66, m = { t: 6, r: 4, b: 17, l: 4 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const x = d3.scaleTime().domain(d3.extent(p, (q) => parse(q.x))).range([0, w]);
    const ymax = d3.max(p, (q) => q.y) || 1;
    const y = d3.scaleLinear().domain([0, ymax * 1.18]).range([h, 0]);
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    if (o.recentFrom) { const x0 = clamp(x(parse(o.recentFrom)), 0, w); g.append("rect").attr("x", x0).attr("width", Math.max(0, w - x0)).attr("height", h).attr("fill", C["surface-2"]); }
    g.append("line").attr("x2", w).attr("y1", h).attr("y2", h).attr("stroke", C["border-strong"]);
    if (o.base != null) g.append("line").attr("x2", w).attr("y1", y(o.base)).attr("y2", y(o.base)).attr("stroke", C["text-2"]).attr("stroke-dasharray", "3,3").attr("stroke-opacity", 0.75);
    g.append("path").datum(p).attr("fill", "none").attr("stroke", o.color || C.text).attr("stroke-width", 1.5)
      .attr("d", d3.line().x((q) => x(parse(q.x))).y((q) => y(q.y)).curve(d3.curveMonotoneX));
    g.append("text").attr("x", 0).attr("y", h + 13).attr("fill", C.muted).attr("font-size", FS).text(R().monthLabel(p[0].x));
    g.append("text").attr("x", w).attr("y", h + 13).attr("text-anchor", "end").attr("fill", C.muted).attr("font-size", FS).text(R().monthLabel(p[p.length - 1].x));
    const dot = g.append("circle").attr("r", 3).attr("fill", o.color || C.text).attr("opacity", 0);
    const xs = p.map((q) => x(parse(q.x)));
    g.append("rect").attr("width", w).attr("height", h).attr("fill", "transparent")
      .on("mousemove", (ev) => {
        const [mx] = d3.pointer(ev);
        let i = d3.bisectLeft(xs, mx);
        if (i >= xs.length) i = xs.length - 1;
        if (i > 0 && Math.abs(xs[i - 1] - mx) < Math.abs(xs[i] - mx)) i -= 1;
        const q = p[i];
        dot.attr("cx", xs[i]).attr("cy", y(q.y)).attr("opacity", 1);
        tip(ev, tH(`${o.name}, week ending ${R().date(q.x)}`) + tR("Denial rate", pct(q.y, 2)) + (q.n != null ? tR("Denied claims", num(q.n)) : "") + (q.amt != null ? tR("Denied dollars", usd(q.amt)) : ""));
      })
      .on("mouseleave", () => { dot.attr("opacity", 0); untip(); });
  }

  // --- horizontal bars: single, stacked or with an inner bar; right-hand text columns; click and Ask per row ---------
  function hbars(el, o) {
    const rows = arr(o.rows);
    if (!rows.filter((r) => !r.group).length) { el.innerHTML = NO_DATA; return; }
    const W = elW(el);
    const hasSub = rows.some((r) => r.sub);
    const rh = o.rowHeight || (hasSub ? 34 : 24);
    const cols = arr(o.cols);
    const cw = (c) => c.w || 62;
    const colsW = d3.sum(cols, cw);
    const valW = o.valueLabels === false ? 8 : o.valueW || 60;
    const lw = o.labelWidth || clamp(d3.max(rows, (r) => (r.group ? 0 : Math.max(textW(r.label, 12, r.highlight ? 600 : 400), r.sub ? textW(r.sub, FS) : 0))) + 16, 72, W * (o.labelMax || 0.4));
    const headH = cols.length || o.head || o.ref ? 18 : 2;
    const H = headH + d3.sum(rows, (r) => (r.group ? 24 : rh)) + 4;
    const w = Math.max(40, W - lw - colsW - valW);
    const tot = (r) => (r.segs ? d3.sum(r.segs, (s) => Math.max(0, s.v || 0)) : Math.max(0, r.value || 0));
    // a "rest" row (everything below the ranked rows) is a text line under a rule, kept off the bar scale
    const max = o.max || d3.max(rows.filter((r) => !r.group && !r.rest), (r) => Math.max(tot(r), r.mark || 0, o.ref ? o.ref.v : 0)) || 1;
    const x = d3.scaleLinear().domain([o.min || 0, max]).range([0, w]);
    const svg = mkSvg(el, W, H);
    if (o.head) svg.append("text").attr("x", lw).attr("y", 11).attr("fill", C.muted).attr("font-size", FS).text(o.head);
    let cx = W - colsW;
    cols.forEach((c) => { svg.append("text").attr("x", cx + cw(c) - 2).attr("y", 12).attr("text-anchor", "end").attr("fill", C["text-2"]).attr("font-size", FS).text(c.label); cx += cw(c); });
    let yy = headH;
    rows.forEach((r) => {
      if (r.group) {
        const gg = svg.append("g").attr("transform", `translate(0,${yy})`);
        gg.append("line").attr("x1", 0).attr("x2", W).attr("y1", 4.5).attr("y2", 4.5).attr("stroke", C.border);
        gg.append("text").attr("x", 0).attr("y", 18).attr("fill", C.muted).attr("font-size", FS).attr("font-weight", 600).text(r.group);
        yy += 24;
        return;
      }
      const gy = svg.append("g").attr("class", "ins-hrow").attr("transform", `translate(0,${yy})`);
      yy += rh;
      const sel = o.selected != null && r.key === o.selected;
      const bg = gy.append("rect").attr("width", W).attr("height", rh).attr("fill", sel ? C.soft : "transparent");
      if (r.rest) gy.append("line").attr("x1", 0).attr("x2", W).attr("y1", 0.5).attr("y2", 0.5).attr("stroke", C["border-strong"]);
      const ly = r.sub ? rh / 2 - 2 : rh / 2 + 4;
      const lwt = r.highlight || sel ? 600 : 400;
      gy.append("text").attr("x", lw - 10).attr("y", ly).attr("text-anchor", "end").attr("fill", r.rest ? C.muted : r.highlight || sel ? C.text : C["text-2"]).attr("font-size", 12).attr("font-weight", lwt)
        .text(fitText(r.label, lw - 14, 12, lwt));
      if (r.sub) gy.append("text").attr("x", lw - 10).attr("y", ly + 13).attr("text-anchor", "end").attr("fill", C.muted).attr("font-size", FS).text(fitText(r.sub, lw - 14, FS));
      const bh = Math.min(o.barH || 14, rh - 8), by = (rh - bh) / 2;
      const segs = r.rest ? [] : r.segs || [{ v: r.value, color: r.color || (r.highlight ? C.accent : C.text), opacity: r.highlight ? 1 : 0.8 }];
      let x0 = 0;
      segs.forEach((s) => {
        const sw = x(Math.max(0, s.v || 0)) - x(0);
        if (sw > 0) gy.append("rect").attr("x", lw + x0).attr("y", by).attr("width", Math.max(0.5, sw - (segs.length > 1 ? 0.6 : 0))).attr("height", bh)
          .attr("fill", s.color).attr("fill-opacity", s.opacity == null ? 0.9 : s.opacity);
        // a segment can name itself when it is wide enough (long label first, then the short one)
        const segTxt = [s.labelLong, s.label].filter(Boolean).find((t) => textW(t, FS, 600) + 10 <= sw);
        if (segTxt && bh >= 13) gy.append("text").attr("x", lw + x0 + sw / 2).attr("y", by + bh / 2 + 4).attr("text-anchor", "middle").attr("pointer-events", "none")
          .attr("fill", inkOn(s.color)).attr("font-size", FS).attr("font-weight", 600).text(segTxt);
        x0 += sw;
      });
      if (!r.rest && r.overlay != null && r.overlay > 0) gy.append("rect").attr("x", lw).attr("y", by + bh * 0.3).attr("width", Math.max(0.5, x(r.overlay) - x(0))).attr("height", bh * 0.4).attr("fill", o.overlayColor || C.accent);
      if (r.mark != null) gy.append("line").attr("x1", lw + x(r.mark)).attr("x2", lw + x(r.mark)).attr("y1", by - 3).attr("y2", by + bh + 3).attr("stroke", C.text).attr("stroke-width", 1.6);
      if (o.valueLabels !== false) gy.append("text").attr("class", "tn").attr("x", lw + Math.max(x0, r.mark != null ? x(r.mark) - x(0) + 2 : 0) + 6).attr("y", rh / 2 + 4).attr("fill", r.rest ? C["text-2"] : C.text).attr("font-size", FS)
        .text(o.valueText ? o.valueText(r) : fmtVal(o.fmt, tot(r), o.digits));
      let cx2 = W - colsW;
      cols.forEach((c) => {
        const t = c.text(r);
        gy.append("text").attr("class", "tn").attr("x", cx2 + cw(c) - 2).attr("y", rh / 2 + 4).attr("text-anchor", "end").attr("fill", c.color ? c.color(r) : C["text-2"]).attr("font-size", FS)
          .attr("font-weight", c.bold && c.bold(r) ? 600 : 400).text(t == null ? "" : t);
        cx2 += cw(c);
      });
      gy.append("rect").attr("width", W).attr("height", rh).attr("fill", "transparent").style("cursor", o.onClick && !r.noClick ? "pointer" : null)
        .on("mouseenter", () => { if (!sel) bg.attr("fill", C["surface-2"]); })
        .on("mousemove", (ev) => { if (o.tip) tip(ev, o.tip(r)); })
        .on("mouseleave", () => { if (!sel) bg.attr("fill", "transparent"); untip(); })
        .on("click", () => { if (o.onClick && !r.noClick) o.onClick(r); });
      if (o.ask) ask(gy.node(), o.ask(r));
    });
    if (o.ref) {
      const xr = lw + x(o.ref.v);
      svg.append("line").attr("x1", xr).attr("x2", xr).attr("y1", 14).attr("y2", H - 2).attr("stroke", o.ref.color || C["text-2"]).attr("stroke-dasharray", "4,3").attr("pointer-events", "none");
      halo(svg.append("text").attr("x", xr).attr("y", 11).attr("text-anchor", xr > W * 0.7 ? "end" : "middle").attr("fill", o.ref.color || C["text-2"]).attr("font-size", FS).text(o.ref.label));
    }
  }

  // --- heat table (HTML): shaded cells, extra columns, clickable rows and cells ---------------------------------------
  function heatTable(el, o) {
    const rows = arr(o.rows), cols = arr(o.cols), extra = arr(o.extra);
    if (!rows.length || !cols.length) { el.innerHTML = NO_DATA; return; }
    const hue = o.hue || (() => C.accent);
    const show = o.showEvery || 1;
    const cell = (v, i, j) => {
      if (v == null || !isFinite(v)) return `<td class="na">\u00b7</td>`;
      const t = o.t ? o.t(v, i, j) : 0;
      const sel = o.selCell && o.selCell(rows[i], cols[j]) ? " cell-sel" : "";
      if (t == null) return `<td class="plain${sel}" data-i="${i}" data-j="${j}">${o.dense ? "" : esc(o.fmt(v, i, j))}</td>`;
      const bg = mix(C.bg, hue(j, v, i), o.mixFn ? o.mixFn(clamp(t, 0, 1)) : 0.05 + 0.85 * clamp(t, 0, 1));
      return `<td class="${sel.trim()}" data-i="${i}" data-j="${j}" style="background:${bg};color:${inkOn(bg)}">${o.dense ? "" : esc(o.fmt(v, i, j))}</td>`;
    };
    el.innerHTML = `<div class="table-wrap"><table class="ins-heat${o.dense ? " dense" : ""}${o.onCell ? " pickable" : ""}">
      ${o.colgroup || ""}
      <thead><tr><th class="rl">${esc(o.rowHead || "")}</th>${cols.map((c, j) => `<th title="${esc(c.title || c.label)}">${j % show === 0 ? esc(c.label) : ""}</th>`).join("")}${extra.map((e) => `<th class="ex">${esc(e.label)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r, i) => `<tr data-i="${i}" class="${o.onRow ? "clickable" : ""}${o.selected != null && r.key === o.selected ? " sel" : ""}${r.cls ? ` ${r.cls}` : ""}">
        <td class="rl"><span class="ins-heat-name">${esc(r.label)}</span>${r.sub ? `<span class="ins-heat-sub">${esc(r.sub)}</span>` : ""}</td>
        ${arr(r.vals).map((v, j) => cell(v, i, j)).join("")}
        ${extra.map((e) => `<td class="ex${e.cls ? ` ${e.cls(r)}` : ""}">${esc(e.text(r))}</td>`).join("")}</tr>`).join("")}</tbody>
    </table></div>`;
    el.querySelectorAll("tbody tr").forEach((tr) => {
      const r = rows[+tr.dataset.i];
      if (o.onRow) tr.addEventListener("click", () => o.onRow(r));
      if (o.ask) ask(tr, o.ask(r));
    });
    el.querySelectorAll("tbody td[data-j]").forEach((td) => {
      const i = +td.dataset.i, j = +td.dataset.j, r = rows[i];
      td.addEventListener("mousemove", (ev) => tip(ev, o.cellTip ? o.cellTip(r, cols[j], r.vals[j], i, j) : tH(r.label) + tR(cols[j].title || cols[j].label, o.fmt(r.vals[j], i, j))));
      td.addEventListener("mouseleave", untip);
      if (o.onCell) td.addEventListener("click", (ev) => { ev.stopPropagation(); o.onCell(r, cols[j], i, j); });
    });
  }

  // --- sortable scorecard table with worst-value highlighting and sparkline cells -------------------------------------
  function miniSpark(host, points, o) {
    const p = arr(points).filter((q) => q && q.v != null && isFinite(q.v));
    if (!host || p.length < 2) return;
    const W = o.w || 84, H = o.h || 24;
    const x = d3.scaleLinear().domain([0, p.length - 1]).range([2, W - 4]);
    const ext = d3.extent(p, (q) => q.v), padv = (ext[1] - ext[0]) * 0.15 || Math.abs(ext[1]) * 0.05 || 1;
    const y = d3.scaleLinear().domain([ext[0] - padv, ext[1] + padv]).range([H - 3, 3]);
    const svg = d3.select(host).append("svg").attr("width", W).attr("height", H).attr("viewBox", `0 0 ${W} ${H}`).attr("class", "ins-spark-svg");
    svg.append("path").datum(p).attr("fill", "none").attr("stroke", o.color || C["text-2"]).attr("stroke-width", 1.3)
      .attr("d", d3.line().x((d, i) => x(i)).y((d) => y(d.v)).curve(d3.curveMonotoneX));
    svg.append("circle").attr("cx", x(p.length - 1)).attr("cy", y(p[p.length - 1].v)).attr("r", 2).attr("fill", o.color || C.text);
  }
  function scoreTable(el, o) {
    const cols = arr(o.cols), rows = arr(o.rows).slice(), s = o.sort || {};
    if (!rows.length) { el.innerHTML = NO_DATA; return; }
    if (s.key) {
      const col = cols.find((c) => c.key === s.key) || {};
      const v = (r) => (col.sortVal ? col.sortVal(r) : r[s.key]);
      rows.sort((a, b) => { const p = v(a), q = v(b); if (p == null) return 1; if (q == null) return -1; return (typeof p === "string" ? p.localeCompare(q) : p - q) * (s.dir || -1); });
    }
    const worst = {};
    cols.forEach((c) => {
      if (!c.worst) return;
      const vals = rows.map((r) => r[c.key]).filter((v) => v != null && isFinite(v));
      if (vals.length > 1 && d3.min(vals) !== d3.max(vals)) worst[c.key] = c.worst === "max" ? d3.max(vals) : d3.min(vals);
    });
    const cls = (c) => `${c.num ? "num" : ""}${c.opt ? " opt" : ""}${c.optL ? " opt-l" : ""}${c.optM ? " opt-m" : ""}${c.spark ? " spk" : ""}`;
    const sortable = (c) => o.onSort && c.sortable !== false && !c.spark;
    const cellHtml = (c, r) => (c.render ? c.render(r) : esc(fmtVal(c.fmt, r[c.key], c.digits)));
    el.innerHTML = `<div class="table-wrap"><table class="ins-score">
      <thead><tr>${cols.map((c) => `<th class="${cls(c)}"${sortable(c) ? ` aria-sort="${s.key === c.key ? (s.dir > 0 ? "ascending" : "descending") : "none"}"` : ""}${c.title ? ` title="${esc(c.title)}"` : ""}>${sortable(c) ? `<button type="button" data-k="${esc(c.key)}">${esc(c.label)}</button>` : esc(c.label)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r, i) => `<tr data-i="${i}" class="${o.onRow ? "clickable" : ""}${o.selected != null && r.key === o.selected ? " sel" : ""}"${o.onRow ? ' tabindex="0"' : ""}>${cols.map((c) =>
        `<td class="${cls(c)}${worst[c.key] != null && r[c.key] === worst[c.key] ? " worst" : ""}${c.cls ? ` ${c.cls(r)}` : ""}">${c.spark ? "" : cellHtml(c, r)}</td>`).join("")}</tr>`).join("")}</tbody>
      ${o.foot ? `<tfoot><tr>${cols.map((c) => `<td class="${cls(c)}">${c.spark ? "" : c.footRender ? c.footRender(o.foot) : o.foot[c.key] == null ? "" : esc(fmtVal(c.fmt, o.foot[c.key], c.digits))}</td>`).join("")}</tr></tfoot>` : ""}
    </table></div>`;
    el.querySelectorAll("thead button").forEach((b) => b.addEventListener("click", () => {
      const k = b.dataset.k, col = cols.find((c) => c.key === k) || {};
      o.onSort({ key: k, dir: s.key === k ? -(s.dir || -1) : col.num ? -1 : 1 });
    }));
    el.querySelectorAll("tbody tr").forEach((tr) => {
      const r = rows[+tr.dataset.i];
      cols.forEach((c, j) => { if (c.spark) miniSpark(tr.children[j], c.spark(r), c.sparkOpts ? c.sparkOpts(r) : {}); });
      if (o.onRow) {
        tr.addEventListener("click", () => o.onRow(r));
        tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); o.onRow(r); } });
      }
      if (o.ask) ask(tr, o.ask(r));
    });
  }

  // --- dot strip of peers (beeswarm) with our value marked --------------------------------------------------------------
  function beeswarm(el, o) {
    const vals = arr(o.values).filter((d) => d.v != null && isFinite(d.v));
    if (!vals.length) { el.innerHTML = NO_DATA; return; }
    const W = elW(el), r = 3.6, m = { t: 40, r: 18, b: 24, l: 18 };
    const ext = d3.extent([...vals.map((d) => d.v), ...(o.ours != null ? [o.ours] : [])]);
    const x = d3.scaleLinear().domain(ext).nice().range([m.l, W - m.r]);
    const placed = [], step = r * 1.15;
    vals.slice().sort((a, b) => a.v - b.v).forEach((d) => {
      const cx = x(d.v);
      let k = 0, off = 0;
      const free = (oy) => placed.every((p) => Math.abs(p.cx - cx) >= 2 * r + 0.6 || Math.abs(p.oy - oy) >= 2 * r + 0.6);
      while (!free(off) && k < 60) { k += 1; off = (k % 2 ? -1 : 1) * Math.ceil(k / 2) * step; }
      placed.push({ d, cx, oy: off });
    });
    const maxUp = -(d3.min(placed, (p) => p.oy) || 0), maxDn = d3.max(placed, (p) => p.oy) || 0;
    const cy0 = m.t + maxUp + r + 2, axY = cy0 + maxDn + r + 6, H = axY + m.b;
    const svg = mkSvg(el, W, H);
    svg.append("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", axY).attr("y2", axY).attr("stroke", C["border-strong"]);
    const ticks = x.ticks(Math.max(3, Math.floor(W / 90))), tf = tickFmt(o.fmt, ticks);
    ticks.forEach((t) => {
      svg.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", axY).attr("y2", axY + 4).attr("stroke", C["border-strong"]);
      svg.append("text").attr("x", x(t)).attr("y", axY + 16).attr("text-anchor", "middle").attr("fill", C.muted).attr("font-size", FS).text(tf(t));
    });
    const med = d3.median(vals, (d) => d.v);
    const xm = x(med), xo = o.ours != null ? x(o.ours) : null;
    svg.append("line").attr("x1", xm).attr("x2", xm).attr("y1", m.t - 10).attr("y2", axY).attr("stroke", C["text-2"]).attr("stroke-dasharray", "3,3");
    const oursRight = xo != null && xo >= xm;
    const medTxt = `Massachusetts median ${fmtVal(o.fmt, med, o.digits)}`, medW = textW(medTxt, FS);
    let medX = xo == null ? xm - medW / 2 : oursRight ? xm - 5 - medW : xm + 5;
    medX = clamp(medX, 2, W - medW - 2);
    // when the median label would run across our line, it takes the top row and our label the second
    const crosses = xo != null && medX < xo + 3 && medX + medW > xo - 3;
    const medY = crosses ? m.t - 30 : m.t - 14, oY = crosses ? m.t - 14 : m.t - 30;
    if (xo != null) svg.append("line").attr("x1", xo).attr("x2", xo).attr("y1", crosses ? m.t - 11 : m.t - 30).attr("y2", axY).attr("stroke", C.accent).attr("stroke-width", 2);
    svg.selectAll("circle.p").data(placed).join("circle").attr("class", "p").attr("cx", (p) => p.cx).attr("cy", (p) => cy0 + p.oy).attr("r", r)
      .attr("fill", (p) => (p.d.teaching ? C.text : C.bg)).attr("fill-opacity", (p) => (p.d.teaching ? 0.6 : 1)).attr("stroke", C.text).attr("stroke-opacity", 0.65)
      .on("mousemove", (ev, p) => tip(ev, tH(p.d.name) + tR(o.label, fmtVal(o.fmt, p.d.v, o.digits)) + (p.d.beds ? tR("Beds", num(p.d.beds)) : "") + tS(p.d.teaching ? "Teaching hospital" : "Non-teaching hospital")))
      .on("mouseleave", untip);
    halo(svg.append("text").attr("x", medX).attr("y", medY).attr("text-anchor", "start").attr("fill", C["text-2"]).attr("font-size", FS).attr("stroke-width", 4).text(medTxt));
    if (xo != null) {
      const oTxt = `${o.oursLabel || "Contoso"} ${fmtVal(o.fmt, o.ours, o.digits)}`, oW = textW(oTxt, FS, 600);
      const oX = clamp(oursRight ? xo + 6 : xo - 6 - oW, 2, W - oW - 2);
      halo(svg.append("text").attr("x", oX).attr("y", oY).attr("text-anchor", "start").attr("fill", C.accent).attr("font-size", FS).attr("font-weight", 600).text(oTxt));
    }
  }

  // --- revenue to cash bridge: charges to net revenue at full scale, then net revenue to cash zoomed in --------------
  function bridge(el, S) {
    const W = elW(el), H = 330, top = 50, base = H - 50;
    const gap = Math.max(34, Math.round(W * 0.045));
    const leftW = Math.round((W - gap) * 0.36);
    const svg = mkSvg(el, W, H);
    const yA = d3.scaleLinear().domain([0, S.gross]).nice(4).range([base, top]);
    const lA = yLabelWidth(yA, "usd", 4), wA = leftW - lA;
    const gA = svg.append("g").attr("transform", `translate(${lA},0)`);
    gridY(gA, yA, wA, "usd", 4);
    gA.append("text").attr("x", 0).attr("y", 13).attr("fill", C.muted).attr("font-size", FS).text("Charges to net revenue");
    const xA = d3.scaleBand().domain([0, 1, 2]).range([0, wA]).paddingInner(0.3).paddingOuter(0.12);
    const bwA = xA.bandwidth();
    const A = [
      { label: "Gross charges", y0: 0, y1: S.gross, fill: C.text, op: 0.82, val: usd(S.gross), sub: "" },
      { label: "Contractual allowances", y0: S.net, y1: S.gross, fill: C.neutral, op: 1, val: `\u2212${usd(S.gross - S.net)}`, sub: `${pct((S.gross - S.net) / S.gross)} of charges` },
      { label: "Net patient revenue", y0: 0, y1: S.net, fill: C.text, op: 0.82, val: usd(S.net), sub: `${pct(S.net / S.gross)} of charges` },
    ];
    A.forEach((b, i) => {
      const bx = xA(i), yt = yA(b.y1), yb = yA(b.y0);
      gA.append("rect").attr("x", bx).attr("y", yt).attr("width", bwA).attr("height", Math.max(1, yb - yt)).attr("rx", 1.5).attr("fill", b.fill).attr("fill-opacity", b.op)
        .on("mousemove", (ev) => tip(ev, tH(b.label) + tR(i === 1 ? "Reduction" : "Amount", b.val) + (b.sub ? tS(b.sub) : ""))).on("mouseleave", untip);
      halo(gA.append("text").attr("x", bx + bwA / 2).attr("y", yt - (b.sub ? 19 : 7)).attr("text-anchor", "middle").attr("fill", C.text).attr("font-size", 12).attr("font-weight", 600).text(b.val));
      if (b.sub) halo(gA.append("text").attr("x", bx + bwA / 2).attr("y", yt - 6).attr("text-anchor", "middle").attr("fill", C.muted).attr("font-size", FS).text(b.sub));
      wrapLabel(gA, bx + bwA / 2, base + 16, b.label, bwA + 18);
      if (i > 0) {
        const yl = yA(i === 1 ? S.gross : S.net);
        gA.append("line").attr("x1", xA(i - 1) + bwA).attr("x2", bx).attr("y1", yl).attr("y2", yl).attr("stroke", C["text-2"]).attr("stroke-dasharray", "2,2");
      }
    });
    const steps = [
      { label: "Net patient revenue", total: true, v: S.net, fill: C.text },
      { label: "Denial write-offs", v: -S.dw, fill: C.accent },
      { label: "Bad debt", v: -S.bd, fill: mix(C.accent, C.bg, 0.35) },
      { label: "Charity care", v: -S.ch, fill: C.kraft },
      { label: S.t >= 0 ? "Not yet collected" : "Collected on earlier services", v: -S.t, fill: C.neutral },
      { label: "Cash collected", total: true, v: S.cash, fill: C.text },
    ];
    let run = S.net;
    steps.forEach((s) => { if (s.total) { run = s.v; } else { s.y0 = run; s.y1 = run + s.v; run = s.y1; } });
    const lowV = d3.min(steps, (s) => (s.total ? s.v : Math.min(s.y0, s.y1))), spanV = (S.net - lowV) || S.net * 0.05;
    const yB = d3.scaleLinear().domain([lowV - spanV * 0.5, S.net + spanV * 0.16]).nice(5).range([base, top]);
    const rx0 = leftW + gap, lB = yLabelWidth(yB, "usd", 5), wB = W - rx0 - lB - 2;
    const gB = svg.append("g").attr("transform", `translate(${rx0 + lB},0)`);
    gridY(gB, yB, wB, "usd", 5);
    gB.append("text").attr("x", 0).attr("y", 13).attr("fill", C.muted).attr("font-size", FS).text("Net revenue to cash, zoomed in; percentages are shares of net revenue");
    const xB = d3.scaleBand().domain(d3.range(steps.length)).range([0, wB]).paddingInner(0.3).paddingOuter(0.08);
    const bwB = xB.bandwidth();
    let prevEnd = null;
    steps.forEach((s, i) => {
      const bx = xB(i);
      const yt = s.total ? yB(s.v) : yB(Math.max(s.y0, s.y1)), yb = s.total ? base : yB(Math.min(s.y0, s.y1));
      gB.append("rect").attr("x", bx).attr("y", yt).attr("width", bwB).attr("height", Math.max(1, yb - yt)).attr("rx", 1.5).attr("fill", s.fill).attr("fill-opacity", s.total ? 0.82 : 1)
        .on("mousemove", (ev) => tip(ev, tH(s.label) + tR(s.total ? "Amount" : "Change", s.total ? usd(s.v) : signed(s.v, usd)) + tS(`${pct(Math.abs(s.v) / S.net)} of net revenue`))).on("mouseleave", untip);
      if (s.total) {
        const yy = base - 14;
        [0, 6].forEach((d) => gB.append("line").attr("x1", bx - 2).attr("x2", bx + bwB + 2).attr("y1", yy + d + 3).attr("y2", yy + d - 3).attr("stroke", C.bg).attr("stroke-width", 2.5));
      }
      const sub = s.total ? (i === steps.length - 1 ? `${pct(S.cash / S.net)} of net` : "") : pct(Math.abs(s.v) / S.net);
      halo(gB.append("text").attr("x", bx + bwB / 2).attr("y", yt - (sub ? 19 : 7)).attr("text-anchor", "middle").attr("fill", C.text).attr("font-size", 12).attr("font-weight", 600)
        .text(s.total ? usd(s.v) : signed(s.v, usd)));
      if (sub) halo(gB.append("text").attr("x", bx + bwB / 2).attr("y", yt - 6).attr("text-anchor", "middle").attr("fill", C.muted).attr("font-size", FS).text(fitText(sub, bwB + 24, FS)));
      wrapLabel(gB, bx + bwB / 2, base + 16, s.label, bwB + 14);
      if (prevEnd != null) gB.append("line").attr("x1", xB(i - 1) + bwB).attr("x2", bx).attr("y1", yB(prevEnd)).attr("y2", yB(prevEnd)).attr("stroke", C["text-2"]).attr("stroke-dasharray", "2,2");
      prevEnd = s.total ? s.v : s.y1;
    });
    const [z0, z1] = yB.domain();
    const zx = lA + xA(2) + bwA + 5, zt = yA(Math.min(z1, yA.domain()[1])), zb = yA(Math.max(z0, 0));
    svg.append("line").attr("x1", zx).attr("x2", zx).attr("y1", zt).attr("y2", zb).attr("stroke", C["text-2"]).attr("stroke-width", 1.6);
    svg.append("path").attr("d", `M${zx},${zt} L${rx0},${top} M${zx},${zb} L${rx0},${base}`).attr("fill", "none").attr("stroke", C["border-strong"]).attr("stroke-dasharray", "2,3");
  }

  // --- monthly gross charges, net revenue and cash, and cash as a share of net revenue (three aligned panels) --------
  function revCash(el, rows, P) {
    if (!rows.length) { el.innerHTML = NO_DATA; return; }
    const W = elW(el), top = 22, h1 = 66, h2 = 150, h3 = 62, gap = 30, bot = 22;
    const t2 = top + h1 + gap, t3 = t2 + h2 + gap, H = t3 + h3 + bot;
    const y1 = d3.scaleLinear().domain([0, d3.max(rows, (r) => r.gross_charges) || 1]).nice(2).range([top + h1, top]);
    const vals = rows.flatMap((r) => [r.net_revenue, r.cash]);
    const lo = d3.min(vals), hi = d3.max(vals), sp = hi - lo || hi * 0.1;
    const y2 = d3.scaleLinear().domain([lo - sp * 0.3, hi + sp * 0.15]).nice(4).range([t2 + h2, t2]);
    const ratio = rows.map((r) => (r.net_revenue ? r.cash / r.net_revenue : null));
    const rlo = Math.min(d3.min(ratio), 1), rhi = Math.max(d3.max(ratio), 1), rs = rhi - rlo || 0.05;
    const y3 = d3.scaleLinear().domain([rlo - rs * 0.2, rhi + rs * 0.15]).nice(3).range([t3 + h3, t3]);
    const L = Math.max(yLabelWidth(y1, "usd", 2), yLabelWidth(y2, "usd", 4), yLabelWidth(y3, "pct", 3));
    const last = rows[rows.length - 1];
    const endTxt = { net: `Net revenue ${usd(last.net_revenue)}`, cash: `Cash ${usd(last.cash)}` };
    const endW = Math.max(textW(endTxt.net, FS, 700), textW(endTxt.cash, FS, 700), textW(pct(last.cash / last.net_revenue), FS, 700)) + 16;
    const w = Math.max(140, W - L - endW);
    const x = d3.scaleBand().domain(rows.map((r) => r.month)).range([0, w]).paddingInner(0.28).paddingOuter(0.1);
    const xc = (m) => x(m) + x.bandwidth() / 2, edge = (m) => x(m) - (x.step() * x.paddingInner()) / 2;
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${L},0)`);
    const hl = g.append("rect").attr("y", top - 4).attr("height", t3 + h3 - top + 8).attr("width", x.step()).attr("fill", C["surface-2"]).attr("opacity", 0);
    gridY(g, y1, w, "usd", 2); gridY(g, y2, w, "usd", 4); gridY(g, y3, w, "pct", 3);
    [[top - 10, `Gross charges, ${usd(last.gross_charges)} in ${monthLong(last.month)}`], [t2 - 10, "Net revenue and cash"], [t3 - 10, "Cash as a share of net revenue"]].forEach(([yy, t]) =>
      g.append("text").attr("x", 0).attr("y", yy).attr("fill", C.text).attr("font-size", FS + 1).attr("font-weight", 600).text(t));
    g.selectAll("rect.gb").data(rows).join("rect").attr("class", "gb").attr("x", (r) => x(r.month)).attr("width", x.bandwidth()).attr("y", (r) => y1(r.gross_charges))
      .attr("height", (r) => Math.max(0, y1(0) - y1(r.gross_charges))).attr("rx", 1).attr("fill", C.neutral).attr("fill-opacity", 0.85);
    g.append("path").datum(rows).attr("fill", C.neutral).attr("fill-opacity", 0.22)
      .attr("d", d3.area().x((r) => xc(r.month)).y0((r) => y2(r.net_revenue)).y1((r) => y2(r.cash)).curve(d3.curveMonotoneX));
    const ln = (k) => d3.line().x((r) => xc(r.month)).y((r) => y2(r[k])).curve(d3.curveMonotoneX);
    g.append("path").datum(rows).attr("fill", "none").attr("stroke", C.text).attr("stroke-width", 2).attr("d", ln("net_revenue"));
    g.append("path").datum(rows).attr("fill", "none").attr("stroke", C.accent).attr("stroke-width", 2.4).attr("d", ln("cash"));
    placeLabels([{ y: y2(last.net_revenue), t: endTxt.net, c: C.text }, { y: y2(last.cash), t: endTxt.cash, c: C.accent }], FS + 3, t2, t2 + h2).forEach((l) =>
      g.append("text").attr("x", w + 6).attr("y", l.y + 4).attr("fill", l.c).attr("font-size", FS).attr("font-weight", 700).text(l.t));
    g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y3(1)).attr("y2", y3(1)).attr("stroke", C.text).attr("stroke-opacity", 0.75).attr("stroke-dasharray", "5,4");
    halo(g.append("text").attr("x", 4).attr("y", y3(1) - 5).attr("fill", C.text).attr("font-size", FS).text("100%, cash equal to net revenue"));
    g.append("text").attr("x", w + 6).attr("y", y3(last.cash / last.net_revenue) + 4).attr("fill", C.text).attr("font-size", FS).attr("font-weight", 700).text(pct(last.cash / last.net_revenue));
    g.append("path").datum(rows).attr("fill", "none").attr("stroke", C["text-2"]).attr("stroke-width", 1.6)
      .attr("d", d3.line().x((r) => xc(r.month)).y((r) => y3(r.cash / r.net_revenue)).curve(d3.curveMonotoneX));
    const minR = rows.reduce((a, r) => (r.cash / r.net_revenue < a.cash / a.net_revenue ? r : a), rows[0]);
    g.selectAll("circle.rt").data(rows).join("circle").attr("class", "rt").attr("cx", (r) => xc(r.month)).attr("cy", (r) => y3(r.cash / r.net_revenue))
      .attr("r", (r) => (r === minR ? 3.4 : 2)).attr("fill", (r) => (r === minR ? C.accent : C["text-2"]));
    halo(g.append("text").attr("x", xc(minR.month)).attr("y", y3(minR.cash / minR.net_revenue) + 14).attr("text-anchor", "middle").attr("fill", C.accent).attr("font-size", FS)
      .attr("font-weight", 600).text(pct(minR.cash / minR.net_revenue)));
    bandLabels(g, x, rows, t3 + h3 + 16, w, "month");
    rows.forEach((r, i) => {
      if (i === 0 || r.month.slice(5, 7) !== P.fyStart.slice(5, 7)) return;
      const xp = edge(r.month);
      g.append("line").attr("x1", xp).attr("x2", xp).attr("y1", top - 4).attr("y2", t3 + h3).attr("stroke", C["border-strong"]).attr("stroke-dasharray", "3,3");
      halo(g.append("text").attr("x", xp + 4).attr("y", top + 8).attr("fill", C["text-2"]).attr("font-size", FS).text(`FY${fyOfMonth(r.month, P)}`));
    });
    g.selectAll("rect.hit").data(rows).join("rect").attr("class", "hit").attr("x", (r) => edge(r.month)).attr("width", x.step()).attr("y", top - 4).attr("height", t3 + h3 - top + 8).attr("fill", "transparent")
      .on("mouseenter", (ev, r) => hl.attr("x", edge(r.month)).attr("opacity", 1))
      .on("mousemove", (ev, r) => tip(ev, tH(monthLong(r.month)) + tR("Gross charges", usd(r.gross_charges), C.neutral) + tR("Net revenue", usd(r.net_revenue), C.text) + tR("Cash", usd(r.cash), C.accent) + tR("Cash / net revenue", pct(r.cash / r.net_revenue))))
      .on("mouseleave", () => { hl.attr("opacity", 0); untip(); });
  }

  // --- stacked columns by month with markers ----------------------------------------------------------------------------
  function vstack(el, o) {
    const rows = arr(o.rows), keys = arr(o.keys);
    if (!rows.length || !keys.length) { el.innerHTML = NO_DATA; return; }
    const calls = arr(o.callouts).filter((c) => rows.some((r) => r.x === c.x));
    const W = elW(el), H = o.height || 250, top = arr(o.markers).length ? 34 : 22, bot = 22;
    const total = (r) => d3.sum(keys, (k) => Math.max(0, r[k.k] || 0));
    const st = d3.stack().keys(keys.map((k) => k.k)).value((d, k) => Math.max(0, d[k] || 0))(rows);
    const y = d3.scaleLinear().domain([0, (d3.max(rows, total) || 1) * (calls.length ? 1.16 + 0.06 * d3.max(calls, (c) => c.lines.length) : 1.05)]).nice(4);
    const L = yLabelWidth(y, o.fmt, 4), w = W - L - 8, h = H - top - bot;
    y.range([top + h, top]);
    const x = d3.scaleBand().domain(rows.map((r) => r.x)).range([0, w]).paddingInner(0.22).paddingOuter(0.06);
    const edge = (v) => x(v) - (x.step() * x.paddingInner()) / 2;
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${L},0)`);
    const hl = g.append("rect").attr("y", top - 6).attr("height", h + 6).attr("width", x.step()).attr("fill", C["surface-2"]).attr("opacity", 0);
    gridY(g, y, w, o.fmt, 4);
    st.forEach((layer, i) => {
      g.selectAll(null).data(layer).join("rect").attr("x", (d) => x(d.data.x)).attr("width", x.bandwidth()).attr("y", (d) => y(d[1])).attr("height", (d) => Math.max(0, y(d[0]) - y(d[1])))
        .attr("fill", keys[i].color).attr("fill-opacity", keys[i].op || (keys[i].color === C.text ? 0.72 : 0.9));
    });
    arr(o.markers).forEach((mk) => {
      if (!rows.some((r) => r.x === mk.x)) return;
      const xp = edge(mk.x);
      g.append("line").attr("x1", xp).attr("x2", xp).attr("y1", top - 8).attr("y2", top + h).attr("stroke", C.accent).attr("stroke-dasharray", "3,3");
      if (mk.label) halo(g.append("text").attr("x", xp + 4).attr("y", top - 12).attr("fill", C.accent).attr("font-size", FS).attr("font-weight", 600).text(mk.label));
    });
    // values written above chosen bars: the total, then any part worth naming
    calls.forEach((c) => {
      const r = rows.find((q) => q.x === c.x), cx = x(c.x) + x.bandwidth() / 2, n = c.lines.length;
      c.lines.forEach((ln, i) => halo(g.append("text").attr("x", cx).attr("y", y(total(r)) - 6 - (n - 1 - i) * (FS + 3)).attr("text-anchor", "middle")
        .attr("fill", ln.color || C.text).attr("font-size", FS).attr("font-weight", 700).attr("class", "tn").text(ln.text)));
    });
    bandLabels(g, x, rows, top + h + 16, w, "x");
    g.selectAll("rect.hit").data(rows).join("rect").attr("class", "hit").attr("x", (r) => edge(r.x)).attr("width", x.step()).attr("y", top - 6).attr("height", h + 6).attr("fill", "transparent")
      .on("mouseenter", (ev, r) => hl.attr("x", edge(r.x)).attr("opacity", 1))
      .on("mousemove", (ev, r) => tip(ev, tH(monthLong(r.x)) + keys.slice().reverse().map((k) => tR(k.label, fmtVal(o.fmt, r[k.k] || 0), k.color)).join("") + tR("Total", fmtVal(o.fmt, total(r)))))
      .on("mouseleave", () => { hl.attr("opacity", 0); untip(); });
  }

  // --- diverging columns: inflows above the line, write-offs below ------------------------------------------------------
  function diverging(el, o) {
    const rows = arr(o.rows), up = arr(o.up), dn = arr(o.down);
    if (!rows.length) { el.innerHTML = NO_DATA; return; }
    const W = elW(el), H = o.height || 260, top = 16, bot = 22;
    const sumK = (r, ks) => d3.sum(ks, (k) => Math.max(0, r[k.k] || 0));
    const hiV = d3.max(rows, (r) => sumK(r, up)) || 1, loV = d3.max(rows, (r) => sumK(r, dn)) || 0;
    const y = d3.scaleLinear().domain([-loV * 1.1, hiV * 1.06]).nice(5);
    const L = yLabelWidth(y, o.fmt, 5), w = W - L - 8, h = H - top - bot;
    y.range([top + h, top]);
    const x = d3.scaleBand().domain(rows.map((r) => r.x)).range([0, w]).paddingInner(0.22).paddingOuter(0.06);
    const edge = (v) => x(v) - (x.step() * x.paddingInner()) / 2;
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${L},0)`);
    const hl = g.append("rect").attr("y", top).attr("height", h).attr("width", x.step()).attr("fill", C["surface-2"]).attr("opacity", 0);
    const ticks = y.ticks(5), tf = tickFmt(o.fmt, ticks);
    ticks.forEach((v) => {
      g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(v)).attr("y2", y(v)).attr("stroke", C.grid);
      g.append("text").attr("x", -8).attr("y", y(v) + 3.5).attr("text-anchor", "end").attr("fill", C.muted).attr("font-size", FS).text(tf(Math.abs(v)));
    });
    rows.forEach((r) => {
      let acc = 0;
      up.forEach((k) => { const v = Math.max(0, r[k.k] || 0); g.append("rect").attr("x", x(r.x)).attr("width", x.bandwidth()).attr("y", y(acc + v)).attr("height", Math.max(0, y(acc) - y(acc + v))).attr("fill", k.color).attr("fill-opacity", k.color === C.text ? 0.72 : 0.9); acc += v; });
      acc = 0;
      dn.forEach((k) => { const v = Math.max(0, r[k.k] || 0); g.append("rect").attr("x", x(r.x)).attr("width", x.bandwidth()).attr("y", y(-acc)).attr("height", Math.max(0, y(-acc - v) - y(-acc))).attr("fill", k.color).attr("fill-opacity", 0.95); acc += v; });
    });
    g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(0)).attr("y2", y(0)).attr("stroke", C.text).attr("stroke-width", 1);
    bandLabels(g, x, rows, top + h + 16, w, "x");
    g.selectAll("rect.hit").data(rows).join("rect").attr("class", "hit").attr("x", (r) => edge(r.x)).attr("width", x.step()).attr("y", top).attr("height", h).attr("fill", "transparent")
      .on("mouseenter", (ev, r) => hl.attr("x", edge(r.x)).attr("opacity", 1))
      .on("mousemove", (ev, r) => tip(ev, tH(monthLong(r.x)) + [...up, ...dn].map((k) => tR(k.label, fmtVal(o.fmt, r[k.k] || 0), k.color)).join("")))
      .on("mouseleave", () => { hl.attr("opacity", 0); untip(); });
  }

  // --- account drill-down from the account sample (opens the account drawer) ---------------------------------------------
  function accountsWhere(pred) {
    const A = window.RCM_ACCOUNTS || {}, out = [];
    Object.keys(A).forEach((id) => { const a = A[id]; if (a && pred(a)) out.push(a); });
    return out.sort((a, b) => (b.bal || 0) - (a.bal || 0));
  }
  function lastEvent(a) { const t = arr(a.timeline); return t.length ? `${t[t.length - 1].e} \u00b7 ${R().dateShort(t[t.length - 1].d)}` : ""; }
  function drillList(el, o) {
    if (!el) return;
    const all = arr(o.accounts), rows = all.slice(0, o.limit || 8);
    if (!rows.length) {
      el.innerHTML = `<div class="ins-drill-head"><p><b>${esc(o.title)}</b> <span>${esc(o.empty || "No accounts in the account sample match this selection.")}</span></p>${o.onClose ? '<button type="button" class="btn" data-drill-close>Close the list</button>' : ""}</div>`;
    } else {
      el.innerHTML = `<div class="ins-drill-head"><p><b>${esc(o.title)}</b> <span>${all.length > rows.length ? `${rows.length} of ${num(all.length)} in the account sample, largest balance first` : `${num(all.length)} in the account sample`}. Click an account to open it.</span></p>${o.onClose ? '<button type="button" class="btn" data-drill-close>Close the list</button>' : ""}</div>
        <div class="table-wrap"><table class="wl ins-wl${o.compact ? " compact" : ""}"><thead><tr><th>Patient and account</th>${o.compact ? "" : "<th>Service</th>"}${o.hidePayer ? "" : "<th>Payer</th>"}<th>Latest event</th><th class="num">Balance</th></tr></thead><tbody>
        ${rows.map((a) => `<tr class="clickable" data-id="${esc(a.id)}" tabindex="0">
          <td class="who">${esc(a.name)}${a.linked ? ' <span class="badge-linked">Epic chart</span>' : ""}<span class="wl-sub" title="${esc(a.svc)}">${o.compact ? `${esc(facShort(a.fac))} \u00b7 ${esc(a.svc)}` : `${esc(a.id)} \u00b7 ${esc(facShort(a.fac))} \u00b7 ${esc(a.cls)}`}</span></td>
          ${o.compact ? "" : `<td class="svc" title="${esc(a.svc)}">${esc(a.svc)}</td>`}
          ${o.hidePayer ? "" : `<td>${esc(payerShortByName(a.payer))}<span class="wl-sub">${esc(a.plan)}</span></td>`}
          <td class="ev" title="${esc(lastEvent(a))}">${esc(lastEvent(a))}<span class="wl-sub">${esc(a.status)}</span></td><td class="num">${R().usdFull(a.bal)}</td></tr>`).join("")}
        </tbody></table></div>`;
      el.querySelectorAll("tbody tr").forEach((tr) => {
        const a = rows.find((q) => String(q.id) === tr.dataset.id);
        if (!a) return;
        const open = () => { if (window.RCMDrawer) window.RCMDrawer.open(a.id); };
        tr.addEventListener("click", open);
        tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter") open(); });
        ask(tr, {
          kind: "Account", title: `${a.name} \u00b7 account ${a.id}`, sub: `${a.svc} \u00b7 ${a.payer} \u00b7 ${a.status}`,
          context: `Account ${a.id}: ${a.cls} at ${R().facName(a.fac)}, ${a.svc}, payer ${a.payer} ${a.plan}, charges ${R().usdFull(a.gross)}, expected payment ${R().usdFull(a.exp)}, balance ${R().usdFull(a.bal)}, status ${a.status}. Latest event: ${lastEvent(a)}.`,
          prompts: [`What happened on account ${a.id}, and what is the next step?`, `How much of account ${a.id} is likely to be collected?`, o.prompt ? o.prompt(a) : null],
        });
      });
    }
    const cb = el.querySelector("[data-drill-close]");
    if (cb) cb.addEventListener("click", () => { el.innerHTML = ""; if (o.onClose) o.onClose(); });
  }

  // ================================================================================================================
  // Header
  // ================================================================================================================
  function mapAwardName() {
    const p = arr((DATA().bench || {}).published).find((q) => /MAP Award/i.test(q.source || ""));
    return p ? (String(p.source).match(/HFMA \d{4} MAP Award/) || ["HFMA MAP Award"])[0] : "HFMA MAP Award";
  }
  function header(P) {
    const D = DATA();
    const nr = kpi("net_revenue"), ar = kpi("ar_days"), dr = kpi("denial_rate"), dwo = kpi("denial_wo");
    const h = document.getElementById("insHeadline"), l = document.getElementById("insLede");
    // lead with the measure furthest from its benchmark, then the revenue it sits on; the strip below has the rest
    const parts = [];
    if (ar.value != null) {
      const gap = ar.target != null ? ar.value - ar.target : null;
      parts.push(`Net days in AR ${ar.prior != null && ar.value > ar.prior ? "reached" : "stand at"} ${d1(ar.value)}${gap != null ? `, ${d1(Math.abs(gap))} days ${gap > 0 ? "above" : "below"} the MAP Award median` : ""}.`);
    }
    if (nr.value != null) {
      const chg = nr.prior ? nr.value / nr.prior - 1 : null;
      parts.push(`Through ${R().date(P.asOf)}, net revenue ${chg != null ? `${chg >= 0 ? "rose" : "fell"} ${pct(Math.abs(chg))} to` : "is"} ${usd(nr.value)}.`);
    }
    if (h) h.textContent = parts.join(" ");
    const fy = arr(D.kpi_month).filter((r) => r.month >= P.fyStart);
    const dwoAmt = sum(fy, "denial_writeoff");
    const lede = [];
    if (dr.value != null) lede.push(`Payers denied <b>${pct(dr.value)}</b> of claims on first submission, against ${pct(dr.prior)} a year earlier, and denial write-offs reached <b>${usd(dwoAmt)}</b>, ${pct(dwo.value, 2)} of net revenue${dwo.target != null ? ` against a ${esc(benchName(dwo.target_label) || "published median")} of ${pct(dwo.target)}` : ""}.`);
    if (l) l.innerHTML = lede.join(" ");
  }

  // ================================================================================================================
  // 01 Revenue to cash
  // ================================================================================================================
  function chRevenue(P) {
    const D = DATA();
    const km = arr(D.kpi_month).slice().sort((a, b) => (a.month < b.month ? -1 : 1));
    const agg = (rows) => ({ gross: sum(rows, "gross_charges"), net: sum(rows, "net_revenue"), cash: sum(rows, "cash"), dw: sum(rows, "denial_writeoff"), bd: sum(rows, "bad_debt"), ch: sum(rows, "charity"), n: rows.length });
    const A = agg(km.filter((r) => r.month >= P.fyStart));
    const B = agg(km.filter((r) => r.month >= P.prevStart && r.month < P.fyStart));
    const curves = arr(D.curves);
    const days = Array.from(new Set(curves.map((c) => c.days))).sort((a, b) => a - b);
    const DAY = days.includes(30) ? 30 : days[Math.min(1, days.length - 1)];
    const cv = (fc, d) => { const r = curves.find((q) => q.fin_class === fc && q.days === d); return r ? r.share : null; };
    const ma = cv("Medicare Advantage", DAY), mc = cv("Medicare", DAY);
    const leak = A.dw + A.bd + A.ch;
    const inner = R().chapter({
      view: VIEW, id: "ins-revenue", num: "01", short: "Revenue to cash",
      title: A.gross ? `Gross charges of ${usd(A.gross)} became ${usd(A.net)} of net revenue in ${P.fy} to date, and ${usd(A.cash)} of cash came in` : "Revenue to cash",
      desc: A.gross ? `Contractual allowances take ${pct(1 - A.net / A.gross)} of gross charges. Denial write-offs, bad debt and charity take another ${pct(leak / A.net)} of net revenue.${ma != null && mc != null ? ` Medicare Advantage plans pay ${pct(ma, 0)} of expected payment within ${DAY} days of discharge; traditional Medicare pays ${pct(mc, 0)}.` : ""}` : "",
    });
    keepCollapse(inner);
    if (!km.length) { inner.innerHTML = NO_DATA; return; }
    const nr = kpi("net_revenue"), cash = kpi("cash");
    const full = km.filter((r) => !P.partial || r.month < P.curMonth);
    const S = (which) => { const s = which === "prev" ? B : A; return Object.assign({ label: which === "prev" ? P.prevFy : `${P.fy} to date` }, s, { t: s.net - s.dw - s.bd - s.ch - s.cash }); };
    if (B.n < 12) ST.bridge = "fytd";
    const bridgeText = (s) => ({
      eyebrow: `Revenue to cash, ${s.label}`,
      title: `Of ${usd(s.gross)} in charges, ${usd(s.net)} was expected payment and ${usd(s.cash)} arrived as cash`,
    });
    const s0 = S(ST.bridge);

    // facility table rows
    const fm = arr(D.fac_month);
    const lflEnd = P.lastFull, lflPrevEnd = addYears(P.lastFull, -1);
    const facs = arr((D.meta || {}).facilities).map((f) => {
      const rows = fm.filter((r) => r.facility_code === f.code).sort((a, b) => (a.month < b.month ? -1 : 1));
      const cur = rows.filter((r) => r.month >= P.fyStart);
      const lfl = sum(rows.filter((r) => r.month >= P.fyStart && r.month <= lflEnd), "net_revenue");
      const pre = sum(rows.filter((r) => r.month >= P.prevStart && r.month <= lflPrevEnd), "net_revenue");
      const wavg = (k) => { const v = cur.filter((r) => r[k] != null); const wt = sum(v, "accounts"); return wt ? sum(v, (r) => r[k] * r.accounts) / wt : null; };
      const last = rows.filter((r) => r.dnfb_days != null).slice(-1)[0];
      return {
        key: f.code, code: f.code, name: f.name, sub: `${f.city} \u00b7 ${f.kind}`, net: sum(cur, "net_revenue"), gross: sum(cur, "gross"),
        chg: pre ? lfl / pre - 1 : null, denial: wavg("denial_rate"), clean: wavg("clean_claim_rate"), cmi: wavg("cmi"), ed: wavg("ed_elig_verified"),
        dnfb: last ? last.dnfb_days : null, spark: rows.filter((r) => !P.partial || r.month < P.curMonth).map((r) => ({ m: r.month, v: r.net_revenue })),
      };
    });
    const sysNet = sum(facs, "net");
    facs.forEach((f) => { f.share = sysNet ? f.net / sysNet : null; f.real = f.gross ? f.net / f.gross : null; });
    const topFac = facs.slice().sort((a, b) => b.net - a.net)[0];
    const worstChg = facs.filter((f) => f.chg != null).sort((a, b) => a.chg - b.chg)[0];

    const curveFcs = Array.from(new Set(curves.map((c) => c.fin_class)));
    const maxDay = days[days.length - 1];
    const ratioFy = nr.value && cash.value != null ? cash.value / nr.value : null, ratioPy = nr.prior && cash.prior != null ? cash.prior / nr.prior : null;

    inner.innerHTML = `<div class="bento">
      <div class="span-12">${fig({
        eyebrow: bridgeText(s0).eyebrow, title: bridgeText(s0).title, chart: "ins-bridge",
        sub: "Contractual allowances are the discount from list price that each payer's contract sets. The right-hand panel zooms in on net revenue, where denial write-offs, bad debt and charity come off before cash.",
        more: (B.n >= 12 ? chips("bridge", [{ v: "fytd", label: `${P.fy} to date` }, { v: "prev", label: P.prevFy }], ST.bridge, "Period") : "") + info("How the bridge is built", [
          { label: "Gross charges", html: "List prices from the chargemaster for every service, before any discount." },
          { label: "Contractual allowances", html: "The difference between charges and what each payer's contract says it will pay. Net patient revenue is gross charges less contractual allowances." },
          { label: "Write-offs", html: "Denial write-offs are denied claims closed without payment; HFMA's MAP Key AR-6 divides them by net revenue. Bad debt is patient balances sent to collection. Charity care is care forgiven under the financial assistance policy." },
          { label: "Cash as a share of net revenue (FM-2)", html: "Cash collected in the period divided by net revenue for the same period. Near 100% means revenue turns into cash as fast as it is booked. Cash includes payments for earlier services, so the step before cash is the timing difference." },
        ]),
        note: "Write-offs are the amounts posted in the period. The bar before cash is net revenue not yet collected, mostly growth in receivables.",
      })}</div>
      <div class="span-12">${fig({
        eyebrow: "Monthly gross charges, net revenue and cash", chart: "ins-revcash",
        title: ratioFy != null ? `Cash ran at ${pct(ratioFy)} of net revenue this year, against ${pct(ratioPy)} a year earlier` : "Monthly gross charges, net revenue and cash",
        sub: `Gross charges are list prices, net revenue is the expected payment after contractual allowances, and cash is what arrived in the month.${P.partial ? ` ${monthLong(P.curMonth)} has ${P.partialDays} days of data and is left off.` : ""}`,
      })}</div>
      <div class="span-12">${fig({
        eyebrow: "Collection curves by financial class", chart: "ins-curves",
        title: ma != null && mc != null ? `Medicare Advantage plans pay ${pct(ma, 0)} of expected payment within ${DAY} days; traditional Medicare pays ${pct(mc, 0)}` : "Collection curves by financial class",
        sub: `Share of expected payment received by days after discharge, for discharges with at least ${maxDay} days of follow-up.${curveFcs.includes("Self-pay") ? "" : " Self-pay is left out."}`,
      })}</div>
      <div class="span-12">${fig({
        eyebrow: `Net revenue by hospital, ${P.fy} to date`, chart: "ins-facrev",
        title: topFac ? `${topFac.name} books ${pct(topFac.share, 0)} of system net revenue${worstChg && worstChg.chg < 0 ? `; ${R().facName(worstChg.code)} is down ${pct(-worstChg.chg)} on last year` : ""}` : "Net revenue by hospital",
        sub: `The change compares ${monthLong(P.fyStart)} to ${monthLong(lflEnd)} with the same months a year earlier. Rates are weighted by accounts; DNFB days are for the latest month. Orange marks the weakest hospital in each column. Click a column heading to sort.`,
      })}</div>
    </div>`;

    // bridge
    const fb = figOf(inner, "ins-bridge");
    const drawBridge = () => {
      const s = S(ST.bridge);
      setFig(fb.fig, "ins-bridge", bridgeText(s));
      bridge(fb.el, s);
      ask(fb.fig, {
        title: `Revenue to cash, ${s.label}`, sub: `${usd(s.gross)} charges to ${usd(s.cash)} cash`,
        context: `Revenue to cash bridge, ${s.label}: gross charges ${usd(s.gross)}; contractual allowances ${usd(s.gross - s.net)} (${pct((s.gross - s.net) / s.gross)} of charges); net patient revenue ${usd(s.net)}; denial write-offs ${usd(s.dw)} (${pct(s.dw / s.net, 2)} of net revenue); bad debt ${usd(s.bd)}; charity care ${usd(s.ch)}; not yet collected ${usd(s.t)}; cash collected ${usd(s.cash)} (${pct(s.cash / s.net)} of net revenue).`,
        prompts: ["Which payers have the largest contractual allowances relative to charges?", "How much of the denial write-offs could have been prevented, and by which team?", "How much of the gap between net revenue and cash is timing, and how much is lost?"],
      });
    };
    drawBridge();
    bindChips(fb.fig, "bridge", (v) => { ST.bridge = v; drawBridge(); });

    // monthly revenue and cash
    const fr = figOf(inner, "ins-revcash");
    revCash(fr.el, full, P);
    const minR = full.reduce((a, r) => (r.cash / r.net_revenue < a.cash / a.net_revenue ? r : a), full[0]);
    ask(fr.fig, {
      title: "Monthly gross charges, net revenue and cash", sub: ratioFy != null ? `Cash ${pct(ratioFy)} of net revenue` : "",
      context: `${P.fy} to date: gross charges ${usd(A.gross)}, net revenue ${usd(A.net)}, cash ${usd(A.cash)}; cash was ${pct(ratioFy)} of net revenue against ${pct(ratioPy)} a year earlier. Lowest month: ${monthLong(minR.month)} at ${pct(minR.cash / minR.net_revenue)}.`,
      prompts: [`Why was cash only ${pct(minR.cash / minR.net_revenue)} of net revenue in ${monthLong(minR.month)}?`, "Which payers explain the gap between net revenue and cash this year?", "Is the gap between net revenue and cash growing, and what would close it?"],
    });

    // collection curves
    const fc = figOf(inner, "ins-curves");
    const order = curveFcs.slice().sort((a, b) => (cv(b, DAY) || 0) - (cv(a, DAY) || 0));
    const series = order.map((f) => ({
      name: f, points: curves.filter((c) => c.fin_class === f).sort((a, b) => a.days - b.days).map((c) => ({ x: c.days, y: c.share })),
      color: f === "Medicare Advantage" ? C.accent : f === "Medicare" ? C.text : C.neutral, emph: f === "Medicare Advantage" || f === "Medicare",
      width: f === "Medicare" ? 2.2 : f === "Medicare Advantage" ? 2.6 : 1.4, labelColor: f === "Medicare Advantage" || f === "Medicare" ? null : C["text-2"], dots: f === "Medicare Advantage" || f === "Medicare",
    }));
    const hc = lineChart(fc.el, {
      series, xType: "linear", fmt: "pct", digits: 0, yMax: 1, height: 320, xTicks: days, tipTitle: (k) => `${k} days after discharge`,
      endCols: [{ head: `By day ${DAY}`, v: (s) => cv(s.name, DAY) }, { head: `By day ${maxDay}`, v: (s) => cv(s.name, maxDay) }],
    });
    if (hc && ma != null && mc != null) {
      const xp = hc.x(DAY);
      hc.g.append("line").attr("x1", xp).attr("x2", xp).attr("y1", hc.y(mc)).attr("y2", hc.y(ma)).attr("stroke", C.accent).attr("stroke-width", 1.4).attr("stroke-dasharray", "2,2");
      halo(hc.g.append("text").attr("x", xp + 6).attr("y", (hc.y(mc) + hc.y(ma)) / 2 + 4).attr("fill", C.accent).attr("font-size", FS).attr("font-weight", 600)
        .text(`${Math.round((mc - ma) * 100)} points apart at day ${DAY}`));
    }
    ask(fc.fig, {
      title: "Collection curves by financial class", sub: `Day ${DAY}: Medicare Advantage ${pct(ma, 0)}, Medicare ${pct(mc, 0)}`,
      context: `Share of expected payment collected by days after discharge. ${order.map((f) => `${f}: ${pct(cv(f, DAY), 0)} at day ${DAY}, ${pct(cv(f, maxDay), 0)} at day ${maxDay}`).join("; ")}.`,
      prompts: ["Which Medicare Advantage plans pay slowest, and on which claim types?", "How much cash would arrive sooner if Medicare Advantage paid on the traditional Medicare curve?", "Which denial categories hold up Medicare Advantage payments most?"],
    });

    // facility table
    const ft = figOf(inner, "ins-facrev");
    const sysRow = {
      name: "All hospitals", net: sysNet, gross: sum(facs, "gross"), share: 1,
      chg: (() => { const a = sum(fm.filter((r) => r.month >= P.fyStart && r.month <= lflEnd), "net_revenue"), b = sum(fm.filter((r) => r.month >= P.prevStart && r.month <= lflPrevEnd), "net_revenue"); return b ? a / b - 1 : null; })(),
    };
    sysRow.real = sysRow.gross ? sysRow.net / sysRow.gross : null;
    const drawFac = () => scoreTable(ft.el, {
      rows: facs, sort: ST.facSort, onSort: (s) => { ST.facSort = s; drawFac(); },
      cols: [
        { key: "name", label: "Hospital", render: (r) => `<b>${esc(r.name)}</b><span class="wl-sub">${esc(r.sub)}</span>`, sortVal: (r) => r.name, footRender: () => "<b>All hospitals</b>" },
        { key: "net", label: "Net revenue", fmt: "usd", num: true },
        { key: "chg", label: "vs last year", num: true, worst: "min", render: (r) => (r.chg == null ? "\u2014" : `<span class="${r.chg >= 0 ? "good" : "bad"}">${signed(r.chg, (v) => pct(v))}</span>`), footRender: (f) => (f.chg == null ? "" : signed(f.chg, (v) => pct(v))) },
        { key: "share", label: "Share", fmt: "pct", digits: 0, num: true, optL: true },
        { key: "real", label: "Net to gross", fmt: "pct", num: true, optL: true, title: "Net revenue as a share of gross charges" },
        { key: "denial", label: "Denial rate", fmt: "pct", num: true, worst: "max" },
        { key: "clean", label: "Clean claims", fmt: "pct", num: true, worst: "min", optM: true, title: "Claims with no edit, rejection or denial on first submission (CL-1)" },
        { key: "cmi", label: "CMI", fmt: "num3", digits: 2, num: true, worst: "min", optM: true, title: "Case mix index, inpatient" },
        { key: "dnfb", label: "DNFB days", fmt: "days", num: true, worst: "max", title: "Unbilled gross charges over average daily gross charges, latest month (PB-1)" },
        { key: "ed", label: "ED eligibility", fmt: "pct", digits: 0, num: true, worst: "min", title: "Emergency visits with eligibility verified" },
        { key: "spark", label: "Net revenue, monthly", spark: (r) => r.spark },
      ],
      foot: sysRow,
      ask: (r) => ({
        kind: "Hospital", title: r.name, sub: `${usd(r.net)} net revenue ${P.fy} to date`,
        context: `${r.name} (${r.sub}), ${P.fy} to date: net revenue ${usd(r.net)} (${pct(r.share, 0)} of the system), ${r.chg == null ? "" : `${signed(r.chg, (v) => pct(v))} on the same months last year, `}net to gross ${pct(r.real)}, denial rate ${pct(r.denial)}, clean claim rate ${pct(r.clean)}, case mix index ${fmtVal("num3", r.cmi, 2)}, DNFB days ${d1(r.dnfb)}, emergency eligibility verified ${pct(r.ed, 0)}.`,
        prompts: [`Why is ${r.name}'s net revenue ${r.chg != null && r.chg < 0 ? "down" : "up"} on last year?`, `What is driving denials at ${r.name}?`, `Which ${r.name} accounts are unbilled, and why?`],
      }),
    });
    drawFac();
    ask(ft.fig, {
      title: `Net revenue by hospital, ${P.fy} to date`, sub: topFac ? `${topFac.name} ${pct(topFac.share, 0)} of the system` : "",
      context: `Net revenue by hospital, ${P.fy} to date: ${facs.slice().sort((a, b) => b.net - a.net).map((f) => `${f.name} ${usd(f.net)} (${f.chg == null ? "n/a" : signed(f.chg, (v) => pct(v))})`).join("; ")}.`,
      prompts: ["Which hospital's revenue change needs attention first, and why?", "Compare denial and clean claim rates across the hospitals.", "Which hospital has the most unbilled dollars relative to its revenue?"],
    });
  }

  // ================================================================================================================
  // 02 Accounts receivable
  // ================================================================================================================
  function pivot(rows, key) {
    const m = new Map();
    arr(rows).forEach((r) => {
      const k = r[key];
      if (!m.has(k)) m.set(k, { key: k, b: {}, total: 0, over90: 0 });
      const o = m.get(k);
      o.b[r.bucket] = (o.b[r.bucket] || 0) + (r.balance || 0);
      o.total += r.balance || 0;
      if (BUCKETS.indexOf(r.bucket) >= 3) o.over90 += r.balance || 0;
    });
    return m;
  }
  const bucketColors = () => BUCKETS.map((b, i) => (i < 3 ? mix(C.bg, C.text, [0.18, 0.36, 0.56][i]) : mix(C.bg, C.accent, [0.42, 0.6, 0.8, 1][i - 3])));
  const bucketLabel = (b) => (b === "365+" ? "Over 365" : `${b.replace("-", "\u2013")} days`);

  function chAR(P) {
    const D = DATA(), ar = D.ar || {};
    const kd = kpi("ar_days"), k90 = kpi("ar_90"), nr = kpi("net_revenue");
    const fc = Array.from(pivot(ar.by_fin_class, "fin_class").values()).sort((a, b) => b.total - a.total);
    const py = Array.from(pivot(ar.by_payer, "payer_id").values()).filter((p) => p.total > 0).sort((a, b) => b.total - a.total);
    const total = ar.total || sum(fc, "total"), over90 = sum(fc, "over90");
    const aged = fc.slice().sort((a, b) => b.over90 - a.over90)[0];
    const inner = R().chapter({
      view: VIEW, id: "ins-ar", num: "02", short: "Accounts receivable",
      title: `Net days in AR ${kd.value > kd.prior ? "rose" : "fell"} to ${d1(kd.value)} from ${d1(kd.prior)} a year ago; ${usd(over90)} of the ${usd(total)} in receivables is more than 90 days from service`,
      desc: `Billed AR over 90 days is ${pct(k90.value)} of billed AR${k90.target != null ? `, against a ${benchName(k90.target_label) || "published median"} of ${pct(k90.target)}` : ""}.${aged && over90 ? ` ${aged.key} holds ${pct(aged.over90 / over90, 0)} of the balance over 90 days.` : ""} Each day of net AR holds about ${usd(nr.value / P.elapsed)} of revenue.`,
    });
    keepCollapse(inner);
    if (!fc.length) { inner.innerHTML = NO_DATA; return; }
    const colors = bucketColors();
    const km = arr(D.kpi_month).slice().sort((a, b) => (a.month < b.month ? -1 : 1));
    const peers = arr((D.bench || {}).peers);
    const peerMed = d3.median(peers, (p) => p.net_days_in_ar);
    const pub = arr((D.bench || {}).published);
    const kod = pub.find((p) => p.metric === "Net days in AR" && /Kodiak/i.test(p.source));
    const last12 = km.slice(-12);
    const low = last12.reduce((a, r) => (r.net_days_in_ar < a.net_days_in_ar ? r : a), last12[0] || {});
    const status = arr(ar.by_status).slice().sort((a, b) => b.balance - a.balance);
    const st = (re) => status.find((s) => re.test(s.status)) || null;
    const awaiting = st(/awaiting payer/i), denied = st(/denied/i);
    const big = py.filter((p) => p.total >= total * 0.02 && ((R().PAYER[p.key] || {}).fin_class || "") !== "Self-pay");
    const pyWorst = big.slice().sort((a, b) => b.over90 / b.total - a.over90 / a.total)[0];
    const mapName = mapAwardName();

    inner.innerHTML = `<div class="bento">
      <div class="span-7">${fig({
        eyebrow: "Receivables by financial class and age", chart: "ins-agefc",
        title: aged ? `${aged.key} carries ${usd(aged.over90)} of receivables more than 90 days from service, the most of any financial class` : "Receivables by financial class and age",
        sub: "Open balance by days since the date of service, including unbilled and patient balances. Orange segments are more than 90 days old.",
        legend: BUCKETS.map((b, i) => ({ label: b === "365+" ? "365+" : b.replace("-", "\u2013"), color: colors[i] })),
      })}</div>
      <div class="span-5">${fig({
        eyebrow: "Net days in AR and AR over 90 days, monthly", chart: "ins-artrend",
        title: low && kd.value - low.net_days_in_ar > 0.5 ? `Net days in AR climbed from ${d1(low.net_days_in_ar)} in ${monthLong(low.month)} to ${d1(kd.value)}` : `Net days in AR held near ${d1(kd.value)}`,
        sub: `Month-end net days in AR (FM-1) and the share of billed AR more than 90 days from service. Dashed lines are published medians.${P.partial ? ` ${monthLong(P.curMonth)} has ${P.partialDays} days of data and is drawn dotted.` : ""}`,
        more: info("How net days in AR is measured", [
          { label: "Net days in AR (FM-1)", html: "Net patient receivables divided by average daily net patient revenue over the last three months. Fewer days means services turn into cash sooner." },
          { label: "AR over 90 days", html: "Billed balances more than 90 days from the date of service, as a share of all billed receivables. Unbilled accounts and credit balances are left out." },
          { label: "The medians", html: `${esc(mapName)} is the median of HFMA's MAP Award winners. Kodiak Solutions publishes medians from its benchmarking clients. The Massachusetts median is net patient receivables over net patient revenue times 365 for the hospitals in the CMS cost report.` },
          { label: "Why it matters", html: `At this system's revenue, each day of net AR holds about <b>${usd(nr.value / P.elapsed)}</b>.${kd.target != null && kd.value > kd.target ? ` Closing the gap to the MAP Award median would bring about <b>${usd((kd.value - kd.target) * nr.value / P.elapsed)}</b> into cash.` : ""}` },
        ]),
      })}</div>
      <div class="span-12">${fig({
        eyebrow: "Receivables by payer and age", chart: "ins-agepy",
        title: pyWorst ? `Among insurers, ${R().payerName(pyWorst.key)} has the largest share of its balance more than 90 days old, ${pct(pyWorst.over90 / pyWorst.total, 0)}` : "Receivables by payer and age",
        sub: "Open balance by payer and days since service. Shading shows each bucket's share of the payer's balance; orange columns are more than 90 days old.",
      })}</div>
      <div class="span-12">${fig({
        eyebrow: "Receivables by status today", chart: "ins-arstatus",
        title: awaiting && denied ? `${usd(awaiting.balance)} is with payers awaiting payment, and ${usd(denied.balance)} is denied and in rework or appeal` : "Receivables by status today",
        sub: "Open balance by where each account sits today. Click a status to list accounts from the sample.",
      })}<div class="ins-drill" data-drill="ar"></div></div>
    </div>`;

    // aging by financial class
    const f1 = figOf(inner, "ins-agefc");
    hbars(f1.el, {
      rows: fc.map((r) => ({ key: r.key, label: r.key, segs: BUCKETS.map((b, i) => ({ v: r.b[b] || 0, color: colors[i], opacity: 1 })), r })),
      valueLabels: false, labelMax: 0.3, rowHeight: 40, barH: 22,
      cols: [{ label: "Balance", w: 66, text: (x) => usd(x.r.total) }, { label: "Over 90", w: 58, text: (x) => pct(x.r.over90 / x.r.total, 0), color: (x) => (x.key === (aged && aged.key) ? C.accent : C["text-2"]), bold: (x) => x.key === (aged && aged.key) }],
      tip: (x) => tH(x.key) + BUCKETS.map((b, i) => tR(bucketLabel(b), usd(x.r.b[b] || 0), colors[i])).join("") + tR("Total", usd(x.r.total)),
      ask: (x) => ({ kind: "Financial class", title: `${x.key} receivables`, sub: `${usd(x.r.total)}, ${pct(x.r.over90 / x.r.total, 0)} over 90 days`, context: `${x.key} receivables: ${BUCKETS.map((b) => `${b} days ${usd(x.r.b[b] || 0)}`).join(", ")}; total ${usd(x.r.total)}.`, prompts: [`Why is ${x.key} AR over 90 days ${usd(x.r.over90)}?`, `Which ${x.key} payers hold the oldest balances?`, `Which ${x.key} accounts should AR follow-up work first?`] }),
    });
    ask(f1.fig, { title: "Receivables by financial class and age", sub: `${usd(over90)} over 90 days`, context: `Receivables ${usd(total)}, ${usd(over90)} more than 90 days from service. By class: ${fc.map((r) => `${r.key} ${usd(r.total)} (${pct(r.over90 / r.total, 0)} over 90)`).join("; ")}.`, prompts: ["Which financial class is aging fastest, and why?", "How much of the aged balance is denied versus waiting on the payer?", "Where would AR follow-up recover the most cash this month?"] });

    // AR trend
    const f2 = figOf(inner, "ins-artrend");
    const chgOf = (a, b, f, unit, bTxt) => (a == null || b == null ? "" : Math.abs(a - b) < 1e-9 ? `level with ${bTxt} a year ago` : `${a > b ? "up" : "down"} ${f(Math.abs(a - b))}${unit} from ${bTxt} a year ago`);
    const daysChg = chgOf(kd.value, kd.prior, d1, " days", d1(kd.prior));
    const ptsChg = chgOf(k90.value, k90.prior, (v) => (v * 100).toFixed(1), " pts", pct(k90.prior));
    f2.el.innerHTML = `<div class="ins-panel has-ph">${panelHead("Net days in AR", d1(kd.value), daysChg)}<div data-p="a"></div></div>
      <div class="ins-panel has-ph">${panelHead("Billed AR over 90 days", pct(k90.value), ptsChg)}<div data-p="b"></div></div>`;
    const refsA = [
      kd.target != null ? { y: kd.target, label: `MAP Award median ${d1(kd.target)}`, below: true } : null,
      peerMed != null ? { y: peerMed, label: `Massachusetts median ${d1(peerMed)}` } : null,
      kod ? { y: kod.value, label: `Kodiak median ${d1(kod.value)}` } : null,
    ];
    lineChart(f2.el.querySelector('[data-p="a"]'), { series: [{ name: "Net days in AR", points: km.map((r) => ({ x: r.month, y: r.net_days_in_ar })), color: C.accent, emph: true, dots: true }], refs: refsA, fmt: "days", zero: false, height: 200, digits: 1, lastFmt: (v) => `${d1(v)} days`, partialFrom: P.partial ? P.curMonth : null });
    lineChart(f2.el.querySelector('[data-p="b"]'), { series: [{ name: "Billed AR over 90 days", points: km.map((r) => ({ x: r.month, y: r.ar_over_90_pct })), color: C.accent, emph: true, dots: true }], refs: k90.target != null ? [{ y: k90.target, label: `${benchName(k90.target_label) || "Published median"} ${pct(k90.target)}` }] : [], fmt: "pct", height: 150, yTicks: 3, partialFrom: P.partial ? P.curMonth : null });
    ask(f2.fig, { title: "Net days in AR and AR over 90 days", sub: `${d1(kd.value)} days; ${pct(k90.value)} over 90`, context: `Net days in AR ${d1(kd.value)} (a year ago ${d1(kd.prior)}; low of the last 12 months ${d1(low.net_days_in_ar)} in ${monthLong(low.month)}). Benchmarks: MAP Award median ${d1(kd.target)}, Massachusetts median ${d1(peerMed)}, Kodiak median ${kod ? d1(kod.value) : "n/a"}. Billed AR over 90 days ${pct(k90.value)} against a Kodiak median of ${pct(k90.target)}.`, prompts: [`What drove net days in AR up from ${d1(low.net_days_in_ar)} to ${d1(kd.value)}?`, "How much cash would reaching the MAP Award median release?", "Which payers and hospitals add the most days to AR?"] });

    // aging by payer
    const f3 = figOf(inner, "ins-agepy");
    const maxShare90 = d3.max(py, (p) => d3.max(BUCKETS.slice(3), (b) => (p.b[b] || 0) / p.total)) || 1;
    // insurers first; self-pay sits under a rule because the title compares insurers
    const isSelf = (p) => /self-pay/i.test((R().PAYER[p.key] || {}).fin_class || "");
    const pyOrd = py.filter((p) => !isSelf(p)).concat(py.filter(isSelf)), firstSelf = pyOrd.find(isSelf);
    heatTable(f3.el, {
      rowHead: "Payer", cols: BUCKETS.map((b) => ({ label: b === "365+" ? "365+" : b.replace("-", "\u2013"), title: bucketLabel(b) })),
      rows: pyOrd.map((p) => { const fc = (R().PAYER[p.key] || {}).fin_class || ""; return { key: p.key, label: R().payerShort(p.key), sub: fc !== R().payerShort(p.key) ? fc : "", vals: BUCKETS.map((b) => p.b[b] || 0), p, cls: p === firstSelf && pyOrd[0] !== p ? "divide" : "" }; }),
      fmt: (v) => (v ? usd(v) : "\u00b7"),
      t: (v, i, j) => { const share = v / pyOrd[i].total; return j < 3 ? Math.min(0.42, share * 0.55) : share / maxShare90; },
      hue: (j) => (j < 3 ? C.text : C.accent),
      extra: [{ label: "Total", text: (r) => usd(r.p.total) }, { label: "% over 90 days", text: (r) => pct(r.p.over90 / r.p.total, 0), cls: (r) => (pyWorst && r.key === pyWorst.key ? "bad" : "") }],
      cellTip: (r, c, v) => tH(R().payerName(r.key)) + tR(c.title, usd(v)) + tR("Share of payer balance", pct(v / r.p.total, 0)),
      ask: (r) => ({ kind: "Payer", title: `${R().payerName(r.key)} receivables`, sub: `${usd(r.p.total)}, ${pct(r.p.over90 / r.p.total, 0)} over 90 days`, context: `${r.label} open balance ${usd(r.p.total)}: ${BUCKETS.map((b) => `${b} days ${usd(r.p.b[b] || 0)}`).join(", ")}.`, prompts: [`Why does ${r.label} have ${usd(r.p.over90)} more than 90 days old?`, `Which ${r.label} claims are close to the timely filing limit?`, `What is ${r.label} denying or holding?`] }),
    });
    ask(f3.fig, { title: "Receivables by payer and age", sub: pyWorst ? `${R().payerName(pyWorst.key)} ${pct(pyWorst.over90 / pyWorst.total, 0)} over 90` : "", context: `Open balance by payer: ${py.map((p) => `${R().payerName(p.key)} ${usd(p.total)} (${pct(p.over90 / p.total, 0)} over 90 days)`).join("; ")}.`, prompts: ["Which payers' aged balances are growing fastest?", "Which aged balances are denials and which are no response from the payer?", "Draft an escalation list for the payers with the oldest balances."] });

    // AR by status
    const f4 = figOf(inner, "ins-arstatus");
    const drillEl = inner.querySelector('[data-drill="ar"]');
    const showDrill = () => {
      if (!ST.arStatus) { drillEl.innerHTML = ""; return; }
      drillList(drillEl, { title: ST.arStatus, accounts: accountsWhere((a) => a.status === ST.arStatus), onClose: () => { ST.arStatus = null; drawStatus(); }, prompt: (a) => `Why is account ${a.id} in "${a.status}"?` });
    };
    const drawStatus = () => hbars(f4.el, {
      rows: status.map((s) => { const n = accountsWhere((a) => a.status === s.status).length; return { key: s.status, label: s.status, value: s.balance, s, n, noClick: !n, highlight: /denied|unbilled/i.test(s.status) }; }),
      fmt: "usd", selected: ST.arStatus, labelMax: 0.32,
      cols: [{ label: "Accounts", w: 74, text: (x) => num(x.s.accounts) }, { label: "Share", w: 56, text: (x) => pct(x.s.balance / total, 0) }],
      tip: (x) => tH(x.label) + tR("Balance", usd(x.s.balance)) + tR("Accounts", num(x.s.accounts)) + tR("Average balance", usd(x.s.balance / Math.max(1, x.s.accounts))) + tS(x.n ? `Click to list ${num(x.n)} accounts from the drill-down sample` : "The drill-down sample has no accounts in this status"),
      onClick: (x) => { ST.arStatus = ST.arStatus === x.key ? null : x.key; drawStatus(); showDrill(); },
      ask: (x) => ({ kind: "AR status", title: x.label, sub: `${usd(x.s.balance)} on ${num(x.s.accounts)} accounts`, context: `Receivables in status "${x.label}": ${usd(x.s.balance)} on ${num(x.s.accounts)} accounts, ${pct(x.s.balance / total, 0)} of all receivables.`, prompts: [`Which accounts in "${x.label}" should be worked first?`, `How long have accounts been in "${x.label}"?`, `What would move "${x.label}" balances to cash fastest?`] }),
    });
    drawStatus();
    showDrill();
    ask(f4.fig, { title: "Receivables by status today", sub: usd(total), context: `Receivables by status: ${status.map((s) => `${s.status} ${usd(s.balance)} (${num(s.accounts)} accounts)`).join("; ")}.`, prompts: ["Which status holds the most cash that could be collected this month?", "How much of the denied balance is likely to be recovered?", "Why are so many accounts still unbilled?"] });
  }

  // ================================================================================================================
  // 03 Denials
  // ================================================================================================================
  let selectPayer = () => {};

  function chDenials(P) {
    const D = DATA(), dn = D.denials || {};
    const cats = arr(dn.by_category).slice().sort((a, b) => b.amt - a.amt);
    const totN = sum(cats, "n") || dn.fy_denials || 0, totAmt = sum(cats, "amt"), totWo = sum(cats, "wo");
    const rate = dn.fy_claims ? dn.fy_denials / dn.fy_claims : kpi("denial_rate").value;
    const own = arr(dn.owner);
    const prevN = sum(own.filter((o) => o.preventable), "n"), prevAmt = sum(own.filter((o) => o.preventable), "amt");
    const byWo = cats.slice().sort((a, b) => b.wo - a.wo);
    const inner = R().chapter({
      view: VIEW, id: "ins-denials", num: "03", short: "Denials",
      title: `Payers denied ${num(dn.fy_denials || totN)} claims this year, ${pct(rate)} of ${num(dn.fy_claims)}, worth ${usd(totAmt)}`,
      desc: `${pct(totN ? prevN / totN : 0, 0)} of denials were preventable by the teams that own registration, authorization, coding, billing and enrollment.${byWo.length > 1 ? ` ${byWo[0].category} and ${lower(byWo[1].category)} denials account for ${pct((byWo[0].wo + byWo[1].wo) / totWo, 0)} of the dollars written off.` : ""}`,
    });
    keepCollapse(inner);
    if (!cats.length) { inner.innerHTML = NO_DATA; return; }

    // weekly small multiples
    const wk = arr(dn.weekly).filter((r) => r.week <= P.asOf);
    const weeks = Array.from(new Set(wk.map((r) => r.week))).sort();
    const byCat = group(wk, "category");
    const catNames = cats.map((c) => c.category).filter((c) => byCat.has(c));
    Array.from(byCat.keys()).forEach((c) => { if (!catNames.includes(c)) catNames.push(c); });
    const nRecent = Math.min(8, Math.max(1, Math.floor(weeks.length / 4))), nBase = Math.min(26, weeks.length - nRecent);
    const recentW = weeks.slice(-nRecent), baseW = weeks.slice(0, nBase);
    const panel = (name, pts) => {
      const m = new Map(pts.map((p) => [p.x, p]));
      const recent = mean(recentW.map((w) => (m.get(w) || { y: 0 }).y)), base = mean(baseW.map((w) => (m.get(w) || { y: 0 }).y));
      return { name, points: pts, recent, base, up: base != null && recent > base * 1.3 && recent - base > 0.0003 };
    };
    const allPts = weeks.map((w) => { const rs = wk.filter((r) => r.week === w); return { x: w, y: sum(rs, "rate"), n: sum(rs, "n"), amt: sum(rs, "amt") }; });
    const panels = [Object.assign(panel("All categories", allPts), { total: true })].concat(catNames.map((c) => {
      const m = new Map(arr(byCat.get(c)).map((r) => [r.week, r]));
      return panel(c, weeks.map((w) => { const r = m.get(w); return { x: w, y: r ? r.rate : 0, n: r ? r.n : 0, amt: r ? r.amt : 0 }; }));
    }));
    const risers = panels.filter((p) => !p.total && p.up).sort((a, b) => b.recent / Math.max(b.base, 1e-6) - a.recent / Math.max(a.base, 1e-6));
    const riser = risers[0];
    // the rising categories sit next to the total, so the headline panel is the second one read
    panels.splice(0, panels.length, panels[0], ...risers, ...panels.slice(1).filter((p) => !risers.includes(p)));

    // payer x category heat
    const pay = arr(D.payers).slice().sort((a, b) => b.denial_rate - a.denial_rate);
    const heat = arr(dn.heat);
    const hv = (pid, c) => { const r = heat.find((h) => h.payer_id === pid && h.denial_category === c); return r ? r.rate : null; };
    const hRows = pay.map((p) => ({ key: p.payer_id, label: R().payerShort(p.payer_id), sub: p.fin_class !== R().payerShort(p.payer_id) ? p.fin_class : "", vals: catNames.map((c) => hv(p.payer_id, c)), p }));
        let outlier = null;
    hRows.forEach((r) => r.vals.forEach((v, j) => {
      if (v == null || v < 0.003) return;
      const others = mean(hRows.filter((q) => q !== r).map((q) => q.vals[j] || 0));
      const ratio = others ? v / others : 0;
      if (!outlier || ratio > outlier.ratio) outlier = { r, j, v, ratio };
    }));

    // CARC pareto
    const carc = arr(dn.carc).slice().sort((a, b) => b.amt - a.amt);
    const carcTot = sum(carc, "amt");
    let cum = 0;
    carc.forEach((c) => { cum += c.amt; c.cum = carcTot ? cum / carcTot : 0; });
    const n80 = carc.findIndex((c) => c.cum >= 0.8) + 1;

    // owners
    const ownRows = [];
    [true, false].forEach((pv) => {
      const g = own.filter((o) => !!o.preventable === pv).sort((a, b) => b.amt - a.amt);
      if (!g.length) return;
      ownRows.push({ group: pv ? `Preventable, ${pct(sum(g, "amt") / totAmt, 0)} of denied dollars` : `Not preventable, ${pct(sum(g, "amt") / totAmt, 0)} of denied dollars` });
      g.forEach((o) => { const m = /^(.*?)\s*\((.+)\)$/.exec(o.owner); ownRows.push({ key: o.owner, label: m ? m[1] : o.owner, sub: m ? cap(m[2]) : "", value: o.amt, overlay: o.wo, o }); });
    });

    // outcomes
    const out = arr(dn.outcome).slice().sort((a, b) => b.amt - a.amt);
    const resN = sum(out, "n"), resAmt = sum(out, "amt"), rec = sum(out, "rec"), wo = sum(out, "wo");
    const toPatient = sum(out.filter((o) => /patient/i.test(o.outcome)), "amt");
    const other = Math.max(0, resAmt - rec - wo - toPatient);
    const openAmt = Math.max(0, totAmt - resAmt), openN = Math.max(0, totN - resN);

    // by facility
    const bf = arr(dn.by_facility);
    const fm = arr(D.fac_month).filter((r) => r.month >= P.fyStart);
    const facNet = (code) => sum(fm.filter((r) => r.facility_code === code), "net_revenue");
    const fCats = catNames.slice(0, 5), fRest = catNames.slice(5);
    const fRows = arr((D.meta || {}).facilities).map((f) => {
      const net = facNet(f.code), rows = bf.filter((r) => r.facility_code === f.code);
      const amt = sum(rows, "amt"), restAmt = sum(rows.filter((q) => fRest.includes(q.category)), "amt");
      const vals = fCats.map((c) => { const r = rows.find((q) => q.category === c); return r && net ? r.amt / net : null; });
      if (fRest.length) vals.push(net ? restAmt / net : null);
      return { key: f.code, label: f.name, net, amt, n: sum(rows, "n"), total: net ? amt / net : null, vals };
    }).sort((a, b) => (b.total || 0) - (a.total || 0));
    const fCols = fCats.map((c) => ({ label: catShort(c), title: c })).concat(fRest.length ? [{ label: "Other", title: `Other categories: ${fRest.join(", ")}` }] : []);
    const fColMax = fCols.map((c, j) => d3.max(fRows, (r) => r.vals[j] || 0) || 1);
    const fColMin = fCols.map((c, j) => d3.min(fRows, (r) => r.vals[j] || 0) || 0);
    const fWorst = fRows[0];

    inner.innerHTML = `<div class="bento">
      <div class="span-12">${fig({
        eyebrow: "Weekly initial denial rate by category", chart: "ins-dnweekly",
        title: riser ? `${riser.name} denials rose from ${pct(riser.base, 2)} to ${pct(riser.recent, 2)} of claims a week, the steepest rise of any category` : `The weekly denial rate held near ${pct(panels[0].recent)} of claims`,
        sub: `Denials as a share of claims adjudicated each week, by category. Each panel has its own scale. The dashed line is the average of the first ${baseW.length} weeks shown; the shaded weeks are the last ${recentW.length}. Orange panels are running at least 30% above their base.`,
        more: info("How denials are measured", [
          { label: "Initial denial rate", html: "Primary claims denied in full or in part on first adjudication, divided by primary claims adjudicated. Kodiak uses the same definition for its published median." },
          { label: "Denial write-offs (AR-6)", html: "Denied dollars closed with no payment, divided by net patient revenue. HFMA's MAP Award winners report a median that the benchmark section compares against." },
          { label: "Clean claim rate (CL-1)", html: "Claims that pass every edit with no manual touch and are accepted and paid on first submission. A low clean claim rate shows up later as denials and rework." },
          { label: "Reason codes", html: "Payers explain each denial with a claim adjustment reason code (CARC) on the 835 remittance. The app groups codes into categories and assigns each category to the team that owns the fix." },
        ]),
      })}</div>
      <div class="span-12">${fig({
        eyebrow: `Denial rate by payer and category, ${P.fy} to date`, chart: "ins-dnheat",
        title: outlier ? `${outlier.r.label} denies ${lower(catNames[outlier.j])} at ${pct(outlier.v)} of claims, ${outlier.ratio.toFixed(1)} times the other payers' average` : "Denial rate by payer and category",
        sub: "Denials in each category as a share of the payer's claims. Shading compares payers within each category. Click a payer to open its profile in the payer scorecard.",
      })}</div>
      <div class="span-7">${fig({
        eyebrow: "Denied dollars by reason code (Pareto)", chart: "ins-carc",
        title: carc.length ? `${word(n80) === "no" ? n80 : cap(word(n80))} reason codes make up 80% of denied dollars; ${carc[0].label} leads with ${usd(carc[0].amt)}` : "Denied dollars by reason code",
        sub: "Denied dollars by claim adjustment reason code this fiscal year. The orange inner bar is the part written off. Click a code to list denied accounts from the sample.",
      })}</div>
      <div class="span-5">${fig({
        eyebrow: "Denied dollars by the team that owns the fix", chart: "ins-owner",
        title: `Preventable denials were ${pct(totN ? prevN / totN : 0, 0)} of denied claims and ${pct(totAmt ? prevAmt / totAmt : 0, 0)} of denied dollars`,
        sub: "Denied dollars this fiscal year; the orange inner bar is the part written off.",
        legend: [{ label: "Denied", color: "var(--text)" }, { label: "Written off", color: "var(--accent)" }],
      })}</div>
      <div class="span-12 ins-drill-cell"><div class="ins-drill" data-drill="carc"></div></div>
      <div class="span-5">${fig({
        eyebrow: "What happened to this year's denials", chart: "ins-outcome",
        title: `${usd(rec)} of the ${usd(resAmt)} in resolved denials was recovered (${pct(resAmt ? rec / resAmt : 0, 0)}); ${usd(openAmt)} is still open`,
        sub: `${num(totN)} denials this fiscal year: ${num(resN)} resolved and ${num(openN)} still in rework or appeal.`,
      })}</div>
      <div class="span-7">${fig({
        eyebrow: `Denied dollars by hospital and category, ${P.fy} to date`, chart: "ins-dnfac",
        title: fWorst && fWorst.total != null ? `${fWorst.label} has the most denied dollars relative to revenue, ${pct(fWorst.total)} of its net revenue` : "Denied dollars by hospital",
        sub: "Denied dollars in each category as a share of the hospital's net revenue, for the five largest categories. Shading compares hospitals within each category.",
      })}</div>
    </div>`;

    // small multiples
    const f1 = figOf(inner, "ins-dnweekly");
    f1.el.innerHTML = `<div class="ins-sm">${panels.map((p, i) => `<div class="ins-sm-cell${p.up ? " up" : ""}${p.total ? " tot" : ""}" data-i="${i}">
      <div class="ins-sm-head"><span class="ins-sm-name">${esc(p.name)}</span><span class="ins-sm-val">${pct(p.recent, 2)}</span></div>
      <div class="ins-sm-sub"><span>First ${baseW.length} weeks ${pct(p.base, 2)}</span><span>last ${recentW.length} weeks</span></div>
      <div class="ins-sm-chart"></div></div>`).join("")}</div>`;
    f1.el.querySelectorAll(".ins-sm-cell").forEach((cell) => {
      const p = panels[+cell.dataset.i];
      miniLine(cell.querySelector(".ins-sm-chart"), p.points, { name: p.name, base: p.base, recentFrom: recentW[0], color: p.up ? C.accent : C.text, height: 70 });
      ask(cell, { kind: "Denial category", title: `${p.name}, weekly denial rate`, sub: `${pct(p.recent, 2)} over the last ${recentW.length} weeks`, context: `${p.name}: weekly denial rate averaged ${pct(p.base, 2)} over the first ${baseW.length} weeks shown and ${pct(p.recent, 2)} over the last ${recentW.length} weeks.`, prompts: [`Which payers and services drive the change in ${lower(p.name)} denials?`, `When did ${lower(p.name)} denials start to change, and what changed then?`, `Which open ${lower(p.name)} denials should be worked first?`] });
    });
    ask(f1.fig, { title: "Weekly initial denial rate by category", sub: riser ? `${riser.name} rising` : "", context: `Weekly denial rate, base versus last ${recentW.length} weeks: ${panels.map((p) => `${p.name} ${pct(p.base, 2)} to ${pct(p.recent, 2)}`).join("; ")}.`, prompts: ["Which denial categories are rising, and which payers are behind them?", "What changed in the weeks when the denial rate turned up?", "How many dollars will the rising categories cost this quarter if nothing changes?"] });

    // heat
    const f2 = figOf(inner, "ins-dnheat");
    const allIdx = catNames.map((c, j) => j);
    let keep = allIdx;
    if (elW(f2.el) < 900 && catNames.length > 7) {
      keep = allIdx.slice(0, 5);
      keep.push(outlier && !keep.includes(outlier.j) ? outlier.j : 5);
    }
    const restIdx = allIdx.filter((j) => !keep.includes(j));
    const hCols = keep.map((j) => ({ label: catShort(catNames[j]), title: catNames[j] })).concat(restIdx.length ? [{ label: "Other", title: `Other categories: ${restIdx.map((j) => catNames[j]).join(", ")}` }] : []);
    const hShow = hRows.map((r) => Object.assign({}, r, { full: r.vals, vals: keep.map((j) => r.vals[j]).concat(restIdx.length ? [d3.sum(restIdx, (j) => r.vals[j] || 0)] : []) }));
    const sMax = hCols.map((c, j) => d3.max(hShow, (r) => r.vals[j] || 0) || 1), sMin = hCols.map((c, j) => d3.min(hShow, (r) => r.vals[j] || 0) || 0);
    heatTable(f2.el, {
      rowHead: "Payer", cols: hCols, rows: hShow,
      fmt: (v) => (v == null ? "\u00b7" : pct(v)), t: (v, i, j) => (sMax[j] > sMin[j] ? (v - sMin[j]) / (sMax[j] - sMin[j]) : 0), mixFn: (t) => 0.03 + 0.8 * Math.pow(t, 1.7),
      extra: [{ label: "All categories", text: (r) => pct(r.p.denial_rate), cls: (r) => (r.key === hRows[0].key ? "bad" : "") }],
      onRow: (r) => selectPayer(r.key, true),
      cellTip: (r, c, v) => tH(`${R().payerName(r.key)}`) + tR(c.title, pct(v, 2)) + tS(`Share of ${r.label}'s claims this fiscal year`),
      ask: (r) => ({ kind: "Payer", title: `${R().payerName(r.key)} denials`, sub: `${pct(r.p.denial_rate)} of claims`, context: `${R().payerName(r.key)} denial rate ${pct(r.p.denial_rate)} this fiscal year. By category: ${catNames.map((c, j) => `${c} ${pct(r.full[j] || 0, 2)}`).join(", ")}.`, prompts: [`Why does ${r.label} deny ${lower(catNames[r.full.indexOf(d3.max(r.full))] || "claims")} so often?`, `What would it take to bring ${r.label}'s denial rate to the system average?`, `Which ${r.label} denials are worth appealing?`] }),
    });
    ask(f2.fig, { title: "Denial rate by payer and category", sub: outlier ? `${outlier.r.label} ${lower(catNames[outlier.j])} ${outlier.ratio.toFixed(1)}x` : "", context: `Denial rate by payer this fiscal year: ${hRows.map((r) => `${r.label} ${pct(r.p.denial_rate)}`).join(", ")}.${outlier ? ` Largest outlier: ${outlier.r.label} ${catNames[outlier.j]} at ${pct(outlier.v)}, ${outlier.ratio.toFixed(1)} times the other payers.` : ""}`, prompts: ["Which payer and category combination costs the most in denied dollars?", "Which payers changed their denial behavior this year?", "Prepare talking points on denials for the next meeting with the worst payer."] });

    // CARC
    const f3 = figOf(inner, "ins-carc");
    const carcDrill = inner.querySelector('[data-drill="carc"]');
    const carcKey = (c) => `${c.carc}`;
    const carcAccounts = (c) => { const tag = `Denied ${c.label} ${c.category}`; return accountsWhere((a) => arr(a.timeline).some((t) => t.e === tag || t.e.startsWith(`${tag} `))); };
    const showCarc = () => {
      const c = carc.find((q) => carcKey(q) === ST.carc);
      if (!c) { carcDrill.innerHTML = ""; return; }
      drillList(carcDrill, { title: `${c.label} ${c.desc}`, accounts: carcAccounts(c), onClose: () => { ST.carc = null; drawCarc(); }, prompt: (a) => `Is account ${a.id}'s ${c.label} denial worth appealing?` });
    };
    const TOPN = clamp(n80 || 10, 6, 15), carcRest = carc.slice(TOPN);
    const restRow = carcRest.length ? [{ key: "__rest", label: `${carcRest.length} other codes`, sub: carcRest.map((c) => c.label).join(", "), value: sum(carcRest, "amt"), overlay: sum(carcRest, "wo"), rest: true,
      c: { label: `${carcRest.length} other codes`, desc: carcRest.map((c) => c.label).join(", "), category: "Several categories", n: sum(carcRest, "n"), amt: sum(carcRest, "amt"), wo: sum(carcRest, "wo"), cum: 1 } }] : [];
    const drawCarc = () => hbars(f3.el, {
      rows: carc.slice(0, TOPN).map((c) => { const n = carcAccounts(c).length; return { key: carcKey(c), label: c.label, sub: c.desc, value: c.amt, overlay: c.wo, c, n, noClick: !n }; }).concat(restRow),
      fmt: "usd", labelMax: 0.44, rowHeight: 32, barH: 12, selected: ST.carc,
      cols: [{ label: "Written off", w: 70, text: (x) => usd(x.c.wo) }, { label: "Cumulative", w: 70, text: (x) => pct(x.c.cum, 0), color: (x) => (x.c.cum <= 0.8 ? C.text : C.muted) }],
      tip: (x) => tH(`${x.c.label} ${x.c.desc}`) + tR("Category", x.c.category) + tR("Denied claims", num(x.c.n)) + tR("Denied dollars", usd(x.c.amt)) + tR("Written off", usd(x.c.wo)) + tR("Cumulative share", pct(x.c.cum, 0)) + (x.rest ? "" : tS(x.n ? `Click to list ${num(x.n)} denied accounts from the drill-down sample` : "The drill-down sample has no accounts with this code")),
      onClick: (x) => { if (x.rest || !x.n) return; ST.carc = ST.carc === x.key ? null : x.key; drawCarc(); showCarc(); },
      ask: (x) => ({ kind: "Reason code", title: `${x.c.label} ${x.c.desc}`, sub: `${usd(x.c.amt)} denied, ${usd(x.c.wo)} written off`, context: `Reason code ${x.c.label} (${x.c.desc}), category ${x.c.category}: ${num(x.c.n)} denied claims, ${usd(x.c.amt)} denied and ${usd(x.c.wo)} written off this fiscal year.`, prompts: [`Which payers and services drive ${x.c.label} denials?`, `How do we prevent ${x.c.label} denials before the claim goes out?`, `Which ${x.c.label} denials are still open and worth appealing?`] }),
    });
    drawCarc();
    showCarc();
    ask(f3.fig, { title: "Denied dollars by reason code", sub: `${n80} codes make up 80%`, context: `Top reason codes by denied dollars: ${carc.slice(0, 8).map((c) => `${c.label} ${c.desc} ${usd(c.amt)} (${usd(c.wo)} written off)`).join("; ")}.`, prompts: ["Which reason codes have the highest write-off rate, and why?", "Which codes point to a front-end process we can fix?", "Draft a denial prevention plan for the top three reason codes."] });

    // owners
    const f4 = figOf(inner, "ins-owner");
    hbars(f4.el, {
      rows: ownRows, fmt: "usd", labelMax: 0.42, valueW: 58, rowHeight: 30,
      cols: [{ label: "Claims", w: 50, text: (x) => num(x.o.n) }, { label: "Written off", w: 64, text: (x) => usd(x.o.wo), color: () => C.accent }],
      tip: (x) => tH(x.o.owner) + tR("Denied claims", num(x.o.n)) + tR("Denied dollars", usd(x.o.amt)) + tR("Written off", usd(x.o.wo)) + tR("Write-off rate", pct(x.o.wo / x.o.amt, 0)) + tS(x.o.preventable ? "Preventable" : "Not preventable"),
      ask: (x) => ({ kind: "Denial owner", title: `${x.o.owner} denials`, sub: `${usd(x.o.amt)} denied`, context: `${x.o.owner}: ${num(x.o.n)} denied claims, ${usd(x.o.amt)} denied and ${usd(x.o.wo)} written off this fiscal year; ${x.o.preventable ? "preventable" : "not preventable"}.`, prompts: [`What are the top causes of ${x.o.owner} denials?`, `Which work queue changes would cut ${x.o.owner} denials fastest?`, `How has ${x.o.owner}'s denial volume changed month by month?`] }),
    });
    ask(f4.fig, { title: "Denied dollars by owner", sub: `${pct(totN ? prevN / totN : 0, 0)} preventable`, context: `Denials by owner this fiscal year: ${own.map((o) => `${o.owner} ${usd(o.amt)} denied, ${usd(o.wo)} written off${o.preventable ? " (preventable)" : ""}`).join("; ")}.`, prompts: ["Which team's denials cost the most after appeals?", "What would a 20% cut in preventable denials be worth?", "Which preventable denials are increasing?"] });

    // outcomes
    const f5 = figOf(inner, "ins-outcome");
    f5.el.innerHTML = '<div class="ins-panel" data-p="sum"></div><div class="ins-panel" data-p="rows"></div>';
    const sumEl = f5.el.querySelector('[data-p="sum"]');
    const parts = [{ k: "Recovered", v: rec, c: C.good }, { k: "Written off", v: wo, c: C.accent }, { k: "Moved to the patient", v: toPatient + other, c: C.neutral }, { k: "Still open", v: openAmt, c: C["surface-3"] }];
    (function drawSum() {
      const tot = d3.sum(parts, (q) => q.v) || 1;
      sumEl.innerHTML = `${panelHead(`All ${usd(tot)} denied this fiscal year, including ${usd(openAmt)} still open`)}<div class="ins-sumbar"></div><ul class="ins-sumkey"></ul>`;
      const barEl = sumEl.querySelector(".ins-sumbar"), W = elW(barEl), svg = mkSvg(barEl, W, 22);
      let x0 = 0;
      parts.forEach((q) => {
        const w = (q.v / tot) * W;
        svg.append("rect").attr("x", x0).attr("y", 2).attr("width", Math.max(0, w - 1)).attr("height", 18).attr("fill", q.c)
          .on("mousemove", (ev) => tip(ev, tH(q.k) + tR("Denied dollars", usd(q.v)) + tR("Share", pct(q.v / tot, 0)))).on("mouseleave", untip);
        x0 += w;
      });
      sumEl.querySelector(".ins-sumkey").innerHTML = parts.map((q) => `<li><i style="background:${q.c}"></i><b>${pct(q.v / tot, 0)}</b> ${esc(lower(q.k))} <span>${usd(q.v)}</span></li>`).join("");
    })();
    hbars(f5.el.querySelector('[data-p="rows"]'), {
      rows: out.map((o) => ({ key: o.outcome, label: o.outcome, segs: [{ v: o.rec, color: C.good, opacity: 0.9 }, { v: o.wo, color: C.accent, opacity: 1 }, { v: Math.max(0, o.amt - o.rec - o.wo), color: C.neutral, opacity: 0.9 }], o })),
      valueText: (x) => usd(x.o.amt), labelMax: 0.46,
      cols: [{ label: "Claims", w: 56, text: (x) => num(x.o.n) }, { label: "Recovered", w: 66, text: (x) => pct(x.o.amt ? x.o.rec / x.o.amt : 0, 0) }],
      tip: (x) => tH(x.label) + tR("Claims", num(x.o.n)) + tR("Denied dollars", usd(x.o.amt)) + tR("Recovered", usd(x.o.rec), C.good) + tR("Written off", usd(x.o.wo), C.accent),
      ask: (x) => ({ kind: "Denial outcome", title: x.label, sub: `${num(x.o.n)} claims, ${usd(x.o.amt)}`, context: `Denial outcome "${x.label}" this fiscal year: ${num(x.o.n)} claims, ${usd(x.o.amt)} denied, ${usd(x.o.rec)} recovered, ${usd(x.o.wo)} written off.`, prompts: [`Which payers and categories end in "${x.label}" most often?`, `What would have changed the result for "${x.label}" denials?`, `How long does it take to reach "${x.label}"?`] }),
    });
    ask(f5.fig, { title: "What happened to this year's denials", sub: `${usd(rec)} recovered, ${usd(wo)} written off`, context: `This fiscal year's denials: ${usd(totAmt)} denied; resolved ${usd(resAmt)} of which ${usd(rec)} recovered and ${usd(wo)} written off; ${usd(toPatient)} moved to the patient; ${usd(openAmt)} still open on ${num(openN)} claims.`, prompts: ["Which open denials are most likely to be recovered, and what are they worth?", "Why were denials written off after an appeal was lost?", "How many appeal windows were missed, and on which payers?"] });

    // by facility
    const f6 = figOf(inner, "ins-dnfac");
    heatTable(f6.el, {
      rowHead: "Hospital", cols: fCols,
      rows: fRows.map((r) => Object.assign({}, r, { label: facShort(r.key) })), fmt: (v) => (v == null ? "\u00b7" : pct(v)),
      t: (v, i, j) => (fColMax[j] > fColMin[j] ? (v - fColMin[j]) / (fColMax[j] - fColMin[j]) : 0), mixFn: (t) => 0.03 + 0.8 * Math.pow(t, 1.7),
      extra: [{ label: "All", text: (r) => (r.total == null ? "\u2014" : pct(r.total)), cls: (r) => (r.key === (fWorst && fWorst.key) ? "bad" : "") }],
      cellTip: (r, c, v) => tH(R().facName(r.key)) + tR(c.title, pct(v, 2)) + tS("Denied dollars as a share of the hospital's net revenue"),
      ask: (r) => ({ kind: "Hospital", title: `${R().facName(r.key)} denials`, sub: `${usd(r.amt)} denied, ${pct(r.total)} of net revenue`, context: `${R().facName(r.key)}: ${num(r.n)} denials, ${usd(r.amt)} denied this fiscal year, ${pct(r.total)} of its net revenue of ${usd(r.net)}.`, prompts: [`Which departments at ${R().facName(r.key)} cause the most denials?`, `How does ${R().facName(r.key)} compare with the other hospitals on eligibility denials?`, `What should ${R().facName(r.key)} fix first to cut denials?`] }),
    });
    ask(f6.fig, { title: "Denied dollars by hospital and category", sub: fWorst ? `${fWorst.label} ${pct(fWorst.total)} of net revenue` : "", context: `Denied dollars as a share of net revenue by hospital: ${fRows.map((r) => `${r.label} ${pct(r.total)}`).join(", ")}.`, prompts: ["Which hospital has the most preventable denials per dollar of revenue?", "Why are eligibility denials higher at some hospitals?", "Which hospital improved the most this year?"] });
  }

  // ================================================================================================================
  // 04 Payers
  // ================================================================================================================
  function chPayers(P) {
    const D = DATA();
    const pay = arr(D.payers).map((p) => Object.assign({ key: p.payer_id }, p));
    const claims = sum(pay, "claims");
    const wavg = (k) => { const v = pay.filter((p) => p[k] != null); const c = sum(v, "claims"); return c ? sum(v, (p) => p[k] * p.claims) / c : null; };
    const billed = sum(pay, "billed_ar");
    const sys = {
      payer: "All payers", claims, net_revenue: sum(pay, "net_revenue"), denial_rate: wavg("denial_rate"), denied_amt: sum(pay, "denied_amt"), days_to_pay: wavg("days_to_pay"),
      underpaid_rate: wavg("underpaid_rate"), underpaid_amt: sum(pay, "underpaid_amt"), appeal_overturn: wavg("appeal_overturn"), billed_ar: billed,
      ar_over_90: billed ? sum(pay, (p) => (p.ar_over_90 || 0) * (p.billed_ar || 0)) / billed : null, net_collection_rate: wavg("net_collection_rate"),
    };
    const worstDen = pay.slice().sort((a, b) => b.denial_rate - a.denial_rate)[0];
    const under = pay.slice().sort((a, b) => b.underpaid_rate - a.underpaid_rate);
    const maPay = pay.filter((p) => p.fin_class === "Medicare Advantage"), mcPay = pay.filter((p) => p.fin_class === "Medicare");
    const dtp = (ps) => { const c = sum(ps, "claims"); return c ? sum(ps, (p) => p.days_to_pay * p.claims) / c : null; };
    const inner = R().chapter({
      view: VIEW, id: "ins-payers", num: "04", short: "Payers",
      title: worstDen ? `${worstDen.short} has the highest denial rate at ${pct(worstDen.denial_rate)}${under.length > 1 && under[0].underpaid_rate > 0 ? `; ${under[0].short} underpays ${pct(under[0].underpaid_rate)} of claims, ${(under[0].underpaid_rate / Math.max(under[1].underpaid_rate, 1e-6)).toFixed(1)} times the next payer` : ""}` : "Payers",
      desc: `Claims, denials, payment speed, underpayments, appeals and aging for each payer this fiscal year.${maPay.length && mcPay.length ? ` Medicare Advantage plans take ${d1(dtp(maPay))} days to pay a clean claim on average; traditional Medicare takes ${d1(dtp(mcPay))}.` : ""} Click a payer to see its profile.`,
    });
    keepCollapse(inner);
    if (!pay.length) { inner.innerHTML = NO_DATA; return; }
    if (ST.payer == null || !pay.some((p) => p.key === ST.payer)) ST.payer = pay.slice().sort((a, b) => b.denied_amt - a.denied_amt)[0].key;
    const rising = (sp) => { const s = arr(sp); if (s.length < 15) return false; const a = mean(s.slice(0, 12).map((q) => q.v)), b = mean(s.slice(-3).map((q) => q.v)); return a && b > a * 1.15; };

    inner.innerHTML = `<div class="bento">
      <div class="span-12">${fig({
        eyebrow: `Payer scorecard, ${P.fy} to date`, chart: "ins-payscore",
        title: `${worstDen.short} has the highest denial rate at ${pct(worstDen.denial_rate)}; orange marks the weakest payer on each measure`,
        sub: "Click a column heading to sort, or a payer to open its profile below. The sparkline is the payer's monthly denial rate over two years; orange means the last three months are well above its first year.",
        more: info("What each measure means", [
          { label: "Denial rate and denied dollars", html: "Primary claims denied in full or in part on first adjudication this fiscal year, and their expected payment." },
          { label: "Days to pay", html: "Median days from claim submission to payment for claims paid without a denial." },
          { label: "Underpaid", html: "Share of paid claims where the payer allowed less than the contract, and the dollars short. Patterns are investigated under Underpayments, in AR and cash." },
          { label: "Appeals won and net collection", html: "Appeals won is the share of appealed denials with money recovered. Net collection is what the payer paid, including recovered denials, secondary payments and underpayments, over the expected payment for services that have had time to settle. The patient's share is not included, so high-deductible plans score lower." },
        ]),
      })}</div>
      <div class="span-5">${fig({ eyebrow: "Denial rate against days to pay", chart: "ins-payscatter", title: "", sub: "Each circle is a payer, sized by net revenue. Dashed lines are the all-payer averages, weighted by claims. Click a circle to open the payer." })}</div>
      <div class="span-7">${fig({ eyebrow: "Payer profile", chart: "ins-payprof", title: "", sub: "" })}</div>
      <div class="span-5">${fig({ eyebrow: "Payer receivables and appeals", chart: "ins-payar", title: "", sub: "" })}</div>
      <div class="span-7">${fig({ eyebrow: "Denied accounts", chart: "ins-payacct", title: "", sub: "" })}</div>
    </div>`;

    const fs = figOf(inner, "ins-payscore"), fsc = figOf(inner, "ins-payscatter"), fp = figOf(inner, "ins-payprof"), fa = figOf(inner, "ins-payar"), fx = figOf(inner, "ins-payacct");
    const cols = [
      { key: "payer", label: "Payer", render: (r) => `<b>${esc(r.payer)}</b><span class="wl-sub">${esc(r.fin_class)} \u00b7 timely filing ${esc(r.timely_filing_days)} days</span>`, sortVal: (r) => r.payer, footRender: () => "<b>All payers</b>" },
      { key: "claims", label: "Claims", fmt: "num", num: true, opt: true },
      { key: "net_revenue", label: "Net revenue", fmt: "usd", num: true },
      { key: "denial_rate", label: "Denial rate", fmt: "pct", num: true, worst: "max" },
      { key: "denied_amt", label: "Denied", fmt: "usd", num: true, opt: true },
      { key: "days_to_pay", label: "Days to pay", fmt: "days", digits: 0, num: true, worst: "max" },
      { key: "underpaid_rate", label: "Underpaid", fmt: "pct", num: true, worst: "max", title: "Share of paid claims paid below the contract" },
      { key: "underpaid_amt", label: "Underpaid $", fmt: "usd", num: true, opt: true },
      { key: "appeal_overturn", label: "Appeals won", fmt: "pct", digits: 0, num: true, worst: "min", optM: true },
      { key: "ar_over_90", label: "AR over 90", fmt: "pct", num: true, worst: "max", optM: true, title: "Billed AR more than 90 days from service" },
      { key: "net_collection_rate", label: "Net collection", fmt: "pct", num: true, worst: "min", optM: true },
      { key: "spark", label: "Denial rate trend", spark: (r) => arr(r.spark).slice(-24), sparkOpts: (r) => ({ color: rising(r.spark) ? C.accent : C["text-2"] }) },
    ];
    const payerAsk = (r) => ({
      kind: "Payer", title: r.payer, sub: `${r.fin_class} \u00b7 ${usd(r.net_revenue)} net revenue`,
      context: `${r.payer} (${r.fin_class}) this fiscal year: ${num(r.claims)} claims, net revenue ${usd(r.net_revenue)}, denial rate ${pct(r.denial_rate)} (all payers ${pct(sys.denial_rate)}), denied ${usd(r.denied_amt)}, median ${d1(r.days_to_pay)} days to pay, ${pct(r.underpaid_rate)} of paid claims underpaid (${usd(r.underpaid_amt)}), ${pct(r.appeal_overturn, 0)} of appeals won, billed AR ${usd(r.billed_ar)} with ${pct(r.ar_over_90)} over 90 days, net collection ${pct(r.net_collection_rate)}, timely filing ${r.timely_filing_days} days.`,
      prompts: [`Summarize ${r.payer}'s performance for the next contract meeting.`, `What is ${r.short} denying, and how much of it is preventable?`, `Is ${r.short} paying according to the contract?`, `Which ${r.short} claims are at risk of missing timely filing?`],
    });
    const drawScore = () => scoreTable(fs.el, { rows: pay, cols, sort: ST.paySort, onSort: (s) => { ST.paySort = s; drawScore(); }, selected: ST.payer, onRow: (r) => selectPayer(r.key, false), foot: sys, ask: payerAsk });
    ask(fs.fig, { title: `Payer scorecard, ${P.fy} to date`, sub: `${pay.length} payers`, context: `Payer scorecard this fiscal year: ${pay.map((p) => `${p.short}: denial ${pct(p.denial_rate)}, ${d1(p.days_to_pay)} days to pay, underpaid ${pct(p.underpaid_rate)}, appeals won ${pct(p.appeal_overturn, 0)}, AR over 90 ${pct(p.ar_over_90)}`).join("; ")}.`, prompts: ["Rank the payers by the dollars their behavior costs us.", "Which payers got worse this year, and on which measures?", "Which contract terms should we renegotiate first?"] });

    const drawScatter = () => {
      const el = fsc.el, W = elW(el), H = 360, m = { t: 22, r: 16, b: 36, l: 46 };
      const w = W - m.l - m.r, h = H - m.t - m.b;
      const xe = d3.extent(pay, (p) => p.days_to_pay);
      const x = d3.scaleLinear().domain([xe[0] - 3, xe[1] + 3]).nice().range([0, w]);
      const ye = d3.extent(pay, (p) => p.denial_rate);
      const y = d3.scaleLinear().domain([Math.max(0, ye[0] - 0.015), ye[1] + 0.015]).nice().range([h, 0]);
      const rS = d3.scaleSqrt().domain([0, d3.max(pay, (p) => p.net_revenue) || 1]).range([0, Math.min(17, w / 22)]);
      const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
      gridY(g, y, w, "pct", 4);
      numAxis(g, x, h, w, x.ticks(Math.max(3, Math.floor(w / 70))));
      g.append("text").attr("x", w).attr("y", h + 31).attr("text-anchor", "end").attr("fill", C.muted).attr("font-size", FS).text("Median days to pay");
      g.append("text").attr("x", 0).attr("y", -10).attr("fill", C.muted).attr("font-size", FS).text("Initial denial rate (axis starts above zero)");
      if (sys.days_to_pay != null) g.append("line").attr("x1", x(sys.days_to_pay)).attr("x2", x(sys.days_to_pay)).attr("y1", 0).attr("y2", h).attr("stroke", C["text-2"]).attr("stroke-dasharray", "4,3").attr("stroke-opacity", 0.7);
      if (sys.denial_rate != null) g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(sys.denial_rate)).attr("y2", y(sys.denial_rate)).attr("stroke", C["text-2"]).attr("stroke-dasharray", "4,3").attr("stroke-opacity", 0.7);
      halo(g.append("text").attr("x", w - 2).attr("y", 12).attr("text-anchor", "end").attr("fill", C.muted).attr("font-size", FS).text("Slower and denies more"));
      const sorted = pay.slice().sort((a, b) => (a.key === ST.payer ? 1 : 0) - (b.key === ST.payer ? 1 : 0) || b.net_revenue - a.net_revenue);
      const boxes = [];
      sorted.forEach((p) => {
        const cx = x(p.days_to_pay), cy = y(p.denial_rate), r = Math.max(4, rS(p.net_revenue)), sel = p.key === ST.payer;
        g.append("circle").attr("cx", cx).attr("cy", cy).attr("r", r).attr("fill", sel ? C.accent : C.text).attr("fill-opacity", sel ? 0.85 : 0.16)
          .attr("stroke", sel ? C.accent : C.text).attr("stroke-opacity", sel ? 1 : 0.55).style("cursor", "pointer")
          .on("mousemove", (ev) => tip(ev, tH(p.payer) + tR("Denial rate", pct(p.denial_rate)) + tR("Days to pay", d1(p.days_to_pay)) + tR("Net revenue", usd(p.net_revenue)) + tS("Click to open the profile")))
          .on("mouseleave", untip).on("click", () => selectPayer(p.key, false));
        boxes.push({ x0: cx - r, x1: cx + r, y0: cy - r, y1: cy + r });
      });
      sorted.slice().reverse().forEach((p) => {
        const cx = x(p.days_to_pay), cy = y(p.denial_rate), r = Math.max(4, rS(p.net_revenue)), tw = textW(p.short, 11, 600);
        const d = r * 0.72 + 3;
        const cand = [[r + 4, 4, "start"], [-(r + 4), 4, "end"], [0, -(r + 5), "middle"], [0, r + 13, "middle"], [d, -d, "start"], [d, d + 9, "start"], [-d, -d, "end"], [-d, d + 9, "end"]];
        let chosen = null, fallback = null;
        cand.forEach(([dx, dy, an]) => {
          if (chosen) return;
          const lx = cx + dx, x0 = an === "start" ? lx : an === "end" ? lx - tw : lx - tw / 2, b = { x0, x1: x0 + tw, y0: cy + dy - 10, y1: cy + dy + 2 };
          if (b.x0 < -m.l + 2 || b.x1 > w + m.r - 2 || b.y0 < -m.t || b.y1 > h) return;
          const c = { lx, ly: cy + dy, an, b };
          if (!fallback) fallback = c;
          if (!boxes.some((q) => !(b.x1 < q.x0 || b.x0 > q.x1 || b.y1 < q.y0 || b.y0 > q.y1))) chosen = c;
        });
        if (!chosen && p.key === ST.payer) chosen = fallback;
        if (!chosen) return;
        boxes.push(chosen.b);
        halo(g.append("text").attr("x", chosen.lx).attr("y", chosen.ly).attr("text-anchor", chosen.an).attr("fill", p.key === ST.payer ? C.accent : C["text-2"]).attr("font-size", FS).attr("font-weight", p.key === ST.payer ? 600 : 500).attr("pointer-events", "none").text(p.short));
      });
      const sp = pay.find((p) => p.key === ST.payer);
      setFig(fsc.fig, "ins-payscatter", { title: sp ? `${sp.short} denies ${pct(sp.denial_rate)} of claims and pays in ${d1(sp.days_to_pay)} days; the all-payer averages are ${pct(sys.denial_rate)} and ${d1(sys.days_to_pay)}` : "Denial rate against days to pay" });
      ask(fsc.fig, { title: "Denial rate against days to pay", sub: "Payers", context: `Denial rate and median days to pay by payer: ${pay.map((p) => `${p.short} ${pct(p.denial_rate)} and ${d1(p.days_to_pay)} days`).join("; ")}. Averages ${pct(sys.denial_rate)} and ${d1(sys.days_to_pay)} days.`, prompts: ["Which payers are both slow and deny often, and what does that cost in cash?", "Which payers moved toward the slow and high-denial corner this year?", "Which payer should be escalated first?"] });
    };

    const drawProfile = () => {
      const p = pay.find((q) => q.key === ST.payer);
      if (!p) return;
      const heat = arr((D.denials || {}).heat), catsAll = arr((D.denials || {}).by_category).map((c) => c.category);
      const avgCat = (c) => { const rs = pay.map((q) => ({ q, r: heat.find((h) => h.payer_id === q.key && h.denial_category === c) })).filter((z) => z.r); const cl = sum(rs, (z) => z.q.claims); return cl ? sum(rs, (z) => z.r.rate * z.q.claims) / cl : null; };
      const pc = catsAll.map((c) => { const r = heat.find((h) => h.payer_id === p.key && h.denial_category === c); return { c, v: r ? r.rate : 0, avg: avgCat(c) }; }).sort((a, b) => b.v - a.v);
      const worstCat = pc.filter((z) => z.avg && z.v > 0.002).sort((a, b) => b.v / b.avg - a.v / a.avg)[0];
      setFig(fp.fig, "ins-payprof", {
        eyebrow: `Payer profile, ${p.payer}`,
        title: `${p.payer} denies ${pct(p.denial_rate)} of claims${Math.abs(p.denial_rate - sys.denial_rate) < 0.0005 ? ", the same rate as all payers" : ` against ${pct(sys.denial_rate)} for all payers`}${worstCat && worstCat.v / worstCat.avg > 1.3 ? `; ${lower(worstCat.c)} runs ${(worstCat.v / worstCat.avg).toFixed(1)} times the average` : ""}`,
        sub: `${esc(p.fin_class)}, timely filing ${esc(p.timely_filing_days)} days. Monthly denial rate against all payers, and this payer's denial rate by category with the all-payer rate marked.`,
      });
      const cmp = (v, s, f, lowerBetter) => (v == null || s == null ? "" : `<small class="${(lowerBetter ? v > s : v < s) ? "bad" : "good"}">all ${f(s)}</small>`);
      fp.el.innerHTML = `<dl class="ins-ledger">
        <div><dt>Net revenue</dt><dd>${usd(p.net_revenue)}<small>${pct(p.net_revenue / sys.net_revenue, 0)} of total</small></dd></div>
        <div><dt>Denial rate</dt><dd>${pct(p.denial_rate)}${cmp(p.denial_rate, sys.denial_rate, (v) => pct(v), true)}</dd></div>
        <div><dt>Days to pay</dt><dd>${d1(p.days_to_pay)}${cmp(p.days_to_pay, sys.days_to_pay, d1, true)}</dd></div>
        <div><dt>Underpaid</dt><dd>${usd(p.underpaid_amt)}<small>${pct(p.underpaid_rate)} of claims</small></dd></div>
      </dl><div class="ins-prof-grid"><div><div class="ins-prof-h">Monthly denial rate</div><div data-p="trend"></div></div><div><div class="ins-prof-h">Denial rate by category</div><div data-p="cats"></div></div></div>`;
      const km = arr(D.kpi_month);
      lineChart(fp.el.querySelector('[data-p="trend"]'), {
        series: [{ name: p.short, points: arr(p.spark).map((q) => ({ x: q.m, y: q.v })), color: C.accent, emph: true }, { name: "All payers", points: km.map((r) => ({ x: r.month, y: r.initial_denial_rate })), color: C.text, width: 1.6 }],
        fmt: "pct", height: 190, zero: false,
      });
      hbars(fp.el.querySelector('[data-p="cats"]'), {
        rows: pc.slice(0, 7).map((z) => ({ key: z.c, label: catShort(z.c), value: z.v, mark: z.avg, highlight: worstCat && z.c === worstCat.c && z.v / z.avg > 1.3, z })),
        fmt: "pct", digits: 1, labelMax: 0.46, rowHeight: 22, barH: 11, valueW: 44,
        tip: (x) => tH(x.z.c) + tR(p.short, pct(x.z.v, 2)) + tR("All payers", pct(x.z.avg, 2)),
        ask: (x) => ({ kind: "Payer denials", title: `${p.short} ${lower(x.z.c)} denials`, sub: `${pct(x.z.v, 2)} against ${pct(x.z.avg, 2)} for all payers`, context: `${p.payer} denies ${lower(x.z.c)} on ${pct(x.z.v, 2)} of its claims this fiscal year; the all-payer rate is ${pct(x.z.avg, 2)}.`, prompts: [`Which ${p.short} services get ${lower(x.z.c)} denials?`, `Did ${p.short} change a policy that explains its ${lower(x.z.c)} denials?`, `How many ${p.short} ${lower(x.z.c)} denials were overturned on appeal?`] }),
      });
      ask(fp.fig, payerAsk(p));

      // receivables and appeals
      const pv = pivot(arr((D.ar || {}).by_payer).filter((r) => r.payer_id === p.key), "payer_id").get(p.key);
      const apps = arr((D.denials || {}).appeals).filter((a) => a.payer_id === p.key).sort((a, b) => b.amt - a.amt);
      setFig(fa.fig, "ins-payar", {
        eyebrow: `Receivables and appeals, ${p.short}`,
        title: pv ? `${usd(pv.total)} is open with ${p.short}, ${pct(pv.over90 / Math.max(pv.total, 1), 0)} of it more than 90 days from service` : `${p.short} receivables`,
        sub: "Open balance by days since service, and appeals resolved this fiscal year by category.",
      });
      fa.el.innerHTML = '<div data-p="age"></div><div data-p="apps"></div>';
      if (pv) {
        const ageEl = fa.el.querySelector('[data-p="age"]'), colors = bucketColors();
        ageEl.innerHTML = '<div class="ins-agebar"></div>';
        const barEl = ageEl.querySelector(".ins-agebar"), W = elW(barEl), H = 30, svg = mkSvg(barEl, W, H);
        let x0 = 0;
        BUCKETS.forEach((b, i) => {
          const v = pv.b[b] || 0, w = (v / Math.max(pv.total, 1)) * W;
          svg.append("rect").attr("x", x0).attr("y", 6).attr("width", Math.max(0, w - 1)).attr("height", 20).attr("fill", colors[i])
            .on("mousemove", (ev) => tip(ev, tH(bucketLabel(b)) + tR("Balance", usd(v)) + tR("Share", pct(v / pv.total, 0)))).on("mouseleave", untip);
          x0 += w;
        });
        // every age bucket named with its balance, in the bar's order, so the orange tail is readable without hovering
        ageEl.insertAdjacentHTML("beforeend", `<ul class="ins-agekey">${BUCKETS.map((b, i) => `<li${i >= 3 ? ' class="old"' : ""}><i style="background:${colors[i]}"></i><span>${esc(bucketLabel(b))}</span><b>${usd(pv.b[b] || 0)}</b></li>`).join("")}</ul>`);
      }
      const appEl = fa.el.querySelector('[data-p="apps"]');
      appEl.innerHTML = apps.length ? `<table class="wl ins-apps"><thead><tr><th>Category appealed</th><th class="num">Appeals</th><th class="num">Won</th><th class="num">Recovered</th></tr></thead><tbody>${apps.map((a) => `<tr><td>${esc(a.category)}</td><td class="num">${num(a.n)}</td><td class="num${a.overturn_rate < 0.5 ? " bad" : ""}">${pct(a.overturn_rate, 0)}</td><td class="num">${usd(a.rec)}</td></tr>`).join("")}</tbody></table>` : '<p class="fig-note">No appeals resolved for this payer this fiscal year.</p>';
      appEl.querySelectorAll("tbody tr").forEach((tr, i) => { const a = apps[i]; ask(tr, { kind: "Appeals", title: `${p.short} ${lower(a.category)} appeals`, sub: `${pct(a.overturn_rate, 0)} won`, context: `${p.payer} ${a.category} appeals this fiscal year: ${num(a.n)} resolved, ${num(a.won)} won (${pct(a.overturn_rate, 0)}), ${usd(a.amt)} appealed and ${usd(a.rec)} recovered.`, prompts: [`Why do ${p.short} ${lower(a.category)} appeals succeed or fail?`, `Which open ${p.short} ${lower(a.category)} denials should we appeal?`, `Draft an appeal template for ${p.short} ${lower(a.category)} denials.`] }); });
      ask(fa.fig, { title: `${p.short} receivables and appeals`, sub: pv ? usd(pv.total) : "", context: `${p.payer} open balance ${pv ? usd(pv.total) : "n/a"}${pv ? `: ${BUCKETS.map((b) => `${b} days ${usd(pv.b[b] || 0)}`).join(", ")}` : ""}. Appeals: ${apps.map((a) => `${a.category} ${num(a.n)} appealed, ${pct(a.overturn_rate, 0)} won`).join("; ")}.`, prompts: [`Which ${p.short} balances should AR follow-up chase this week?`, `Where do ${p.short} appeals fail most often?`, `How much ${p.short} AR is at risk of timely filing?`] });

      // denied accounts
      const accts = accountsWhere((a) => a.payer === p.payer && (/denied/i.test(a.status) || arr(a.timeline).some((t) => /^Denied/.test(t.e))));
      setFig(fx.fig, "ins-payacct", { eyebrow: `Denied accounts, ${p.short}`, title: `${num(accts.length)} ${p.short} accounts in the account sample have a denial`, sub: "Accounts from the drill-down sample with a denial from this payer, largest balance first. Click an account to open its timeline and chart evidence." });
      drillList(fx.el, { title: `${p.payer} denials`, accounts: accts, limit: 7, hidePayer: true, compact: true, prompt: (a) => `Should we appeal ${p.short}'s denial on account ${a.id}?` });
      ask(fx.fig, { title: `Denied ${p.short} accounts`, sub: `${num(accts.length)} in the sample`, context: `${num(accts.length)} accounts from the sample have a ${p.payer} denial.`, prompts: [`Which of these ${p.short} denials should we appeal first?`, `What do these ${p.short} denials have in common?`, `Draft an appeal for the largest ${p.short} denial.`] });
    };

    selectPayer = (id, scroll) => {
      ST.payer = id;
      drawScore();
      drawScatter();
      drawProfile();
      if (scroll && fsc.fig) {
        if (!fsc.fig.id) fsc.fig.id = "ins-payer-scatter";
        if (R().goTo) R().goTo(fsc.fig.id); else fsc.fig.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    };
    drawScore();
    drawScatter();
    drawProfile();
  }

  // ================================================================================================================
  // 05 Mid-cycle: DNFB, coding and CDI
  // ================================================================================================================
  const REASON_ORDER = ["Within bill hold", "Coding not complete", "CDI query open", "Claim edit hold", "Charge review"];
  function reasonColor(r) {
    return { "Within bill hold": C.neutral, "Coding not complete": C.accent, "CDI query open": C.fig, "Claim edit hold": C.kraft, "Charge review": C["text-2"] }[r] || C.sky;
  }

  function chMidcycle(P) {
    const D = DATA(), mid = D.mid || {};
    const kd = kpi("dnfb_days");
    const dn = arr(mid.dnfb);
    const dates = Array.from(new Set(dn.map((r) => r.date))).sort();
    const lastDate = dates[dates.length - 1];
    const byFac = group(dn, "facility_code");
    const now = dn.filter((r) => r.date === lastDate);
    const totalNow = sum(now, "dnfb_amt");
    const top = now.slice().sort((a, b) => b.dnfb_amt - a.dnfb_amt)[0];
    const topSeries = top ? arr(byFac.get(top.facility_code)).slice().sort((a, b) => (a.date < b.date ? -1 : 1)) : [];
    const startAvg = mean(topSeries.slice(0, 14).map((r) => r.dnfb_amt));
    const lag = arr(mid.coding_lag);
    const lagWeeks = Array.from(new Set(lag.map((r) => r.week))).sort().slice(-4);
    const lagRecent = (code) => mean(lag.filter((r) => r.facility_code === code && lagWeeks.includes(r.week)).map((r) => r.lag));
    const facCodes = arr((D.meta || {}).facilities).map((f) => f.code);
    const lagTop = facCodes.slice().sort((a, b) => (lagRecent(b) || 0) - (lagRecent(a) || 0))[0];
    const lagOthers = mean(facCodes.filter((c) => c !== lagTop).map(lagRecent));
    const cdi = arr(mid.cdi);
    const medRev = d3.median(cdi, (c) => c.reviewed) || 0;
    const lowCdi = cdi.filter((c) => c.reviewed < medRev * 0.75);
    const restCdi = cdi.filter((c) => !lowCdi.includes(c));
    const wRev = (rows) => { const d = sum(rows, "discharges"); return d ? sum(rows, (c) => c.reviewed * c.discharges) / d : null; };
    const inner = R().chapter({
      view: VIEW, id: "ins-midcycle", num: "05", short: "Mid-cycle: DNFB, coding and CDI",
      title: top ? `Unbilled charges reached ${usd(totalNow)} on ${R().date(lastDate)}; ${R().facName(top.facility_code)} holds ${usd(top.dnfb_amt)}, up from a ${MONTHS[parse(dates[0]).getMonth()]} average of ${usd(startAvg)}` : "Mid-cycle",
      desc: `DNFB days are ${d1(kd.value)}${kd.target != null ? ` against a ${benchName(kd.target_label) || "published median"} of ${d1(kd.target)}` : ""}.${lagTop ? ` Inpatient coding takes ${d1(lagRecent(lagTop))} days from discharge to final bill at ${R().facName(lagTop)} against ${d1(lagOthers)} at the other hospitals.` : ""}${lowCdi.length ? ` ${joinAnd(lowCdi.map((c) => facShort(c.facility_code)))} review ${pct(wRev(lowCdi), 0)} of inpatient records for documentation; the other hospitals review ${pct(wRev(restCdi), 0)}.` : ""}`,
    });
    keepCollapse(inner);
    if (!dn.length && !cdi.length) { inner.innerHTML = NO_DATA; return; }
    const reasons = arr(mid.reasons);
    const rFac = facCodes.map((code) => {
      const rows = reasons.filter((r) => r.facility_code === code);
      const by = {};
      rows.forEach((r) => { by[r.reason] = r; });
      return { key: code, by, total: sum(rows, "amt"), n: sum(rows, "n"), oldest: d3.max(rows, (r) => r.oldest) || 0 };
    }).filter((r) => r.total > 0).sort((a, b) => b.total - a.total);
    const reasonNames = REASON_ORDER.filter((r) => reasons.some((q) => q.reason === r)).concat(Array.from(new Set(reasons.map((q) => q.reason))).filter((r) => !REASON_ORDER.includes(r)));
    const rTop = rFac[0];
    const codingTop = rTop && rTop.by["Coding not complete"] ? rTop.by["Coding not complete"].amt : 0;
    const pbs = mid.pb_summary || {};
    const pb = arr(mid.pb_lag).slice().sort((a, b) => b.lag - a.lag).slice(0, 15);
    const late = arr(mid.late).slice().sort((a, b) => b.late_charge_rate - a.late_charge_rate);

    inner.innerHTML = `<div class="bento">
      <div class="span-7">${fig({
        eyebrow: "Unbilled charges by hospital, daily", chart: "ins-dnfb",
        title: top ? `Unbilled charges at ${R().facName(top.facility_code)} went from ${usd(startAvg)} to ${usd(top.dnfb_amt)}; the other hospitals together hold ${usd(totalNow - top.dnfb_amt)}` : "Unbilled charges by hospital",
        sub: "Gross charges for discharged accounts not yet final billed (DNFB), each day.",
        more: chips("dnfb", [{ v: "amt", label: "Dollars" }, { v: "n", label: "Accounts" }], ST.dnfb, "Measure") + info("How DNFB is measured", [
          { label: "DNFB days (PB-1)", html: "Gross charges for accounts discharged but not final billed, divided by average daily gross charges. HFMA's MAP Award median combines DNFB with final billed, not submitted (DNSP)." },
          { label: "Bill hold", html: "Every account waits a few days after discharge for late charges before it can bill. Dollars inside the bill hold are expected; dollars past it are the backlog." },
          { label: "Coding lag", html: "Days from inpatient discharge to the final bill. Coding, CDI queries and charge review all add to it." },
          { label: "Why it matters", html: `At this system's volume, one DNFB day holds about <b>${usd(sum(arr(D.kpi_month).filter((r) => r.month >= P.fyStart), "gross_charges") / P.elapsed)}</b> of gross charges out of the billing cycle.` },
        ]),
      })}</div>
      <div class="span-5">${fig({
        eyebrow: "Why accounts are unbilled, by hospital", chart: "ins-dnfbwhy",
        title: rTop ? `${usd(codingTop)} at ${R().facName(rTop.key)} is waiting on coding, ${pct(codingTop / rTop.total, 0)} of its unbilled charges` : "Why accounts are unbilled",
        sub: "Each hospital's unbilled gross charges today, split by the reason the account is held; the columns give the dollars and the oldest account. Click a hospital to list its unbilled accounts from the sample.",
        legend: reasonNames.map((r) => ({ label: r, color: reasonColor(r) })),
      })}</div>
      <div class="span-12 ins-drill-cell"><div class="ins-drill" data-drill="dnfb"></div></div>
      <div class="span-6">${fig({
        eyebrow: "Inpatient coding lag by hospital, weekly", chart: "ins-codelag",
        title: lagTop ? `${R().facName(lagTop)} averaged ${d1(lagRecent(lagTop))} days from discharge to final bill over the last ${word(lagWeeks.length)} weeks; the other hospitals averaged ${d1(lagOthers)}` : "Inpatient coding lag",
        sub: "Average days from inpatient discharge to final bill, by week of discharge. The latest weeks are left off until most of their accounts have billed.",
      })}</div>
      <div class="span-6">${fig({
        eyebrow: "Professional charge lag by provider", chart: "ins-pblag",
        title: pbs.providers ? `${num(pbs.slow_providers)} of ${num(pbs.providers)} providers post charges slowly and account for ${pct(pbs.slow_share_of_lag_days, 0)} of charge lag days` : "Professional charge lag by provider",
        sub: `Average days from a professional visit to the charge posting, this fiscal year. The ${pb.length} slowest providers are shown.`,
      })}</div>
      <div class="span-7">${fig({
        eyebrow: `Documentation integrity and case mix by hospital, ${P.fy} to date`, chart: "ins-cdi",
        title: lowCdi.length ? `${joinAnd(lowCdi.map((c) => facShort(c.facility_code)))} review ${pct(wRev(lowCdi), 0)} of inpatient records; the other hospitals review ${pct(wRev(restCdi), 0)}` : "Documentation integrity and case mix",
        sub: "Clinical documentation integrity (CDI) coverage of inpatient stays. Missed means a stay with clinical signs of a complication or comorbidity (CC or MCC) that was not captured. Orange marks the weakest hospital in each column.",
        more: info("CDI terms", [
          { label: "Reviewed", html: "Share of inpatient stays a CDI specialist reviewed while the patient was in hospital." },
          { label: "Queried and agreed", html: "A query asks the physician to clarify the documentation. Agreed queries changed the record and usually the DRG." },
          { label: "Case mix index (FM-5)", html: "Average MS-DRG weight of inpatient discharges. Missed complications lower it and lower payment." },
          { label: "Late charges", html: "Charges that post after the account has billed. They force a corrected or late claim." },
        ]),
      })}</div>
      <div class="span-5">${fig({
        eyebrow: `Late charges by hospital, ${P.fy} to date`, chart: "ins-late",
        title: late.length ? `Late charges hit between ${pct(late[late.length - 1].late_charge_rate)} and ${pct(late[0].late_charge_rate)} of accounts at each hospital` : "Late charges by hospital",
        sub: "Share of accounts with a charge that posted after the account billed.",
      })}</div>
    </div>`;

    // DNFB lines
    const f1 = figOf(inner, "ins-dnfb");
    const drawDnfb = () => {
      const key = ST.dnfb === "n" ? "dnfb_accounts" : "dnfb_amt";
      const series = facCodes.filter((c) => byFac.has(c)).map((code) => {
        const pts = arr(byFac.get(code)).slice().sort((a, b) => (a.date < b.date ? -1 : 1)).map((r) => ({ x: r.date, y: r[key] }));
        const isTop = top && code === top.facility_code;
        return { name: facShort(code), points: pts, color: isTop ? C.accent : C.neutral, emph: isTop, width: isTop ? 2.2 : 1.2, labelColor: isTop ? null : C.muted };
      });
      lineChart(f1.el, { series, fmt: ST.dnfb === "n" ? "num" : "usd", height: 290, period: "day" });
    };
    drawDnfb();
    bindChips(f1.fig, "dnfb", (v) => { ST.dnfb = v; drawDnfb(); });
    ask(f1.fig, { title: "Unbilled charges by hospital", sub: `${usd(totalNow)} on ${R().date(lastDate)}`, context: `Unbilled (DNFB) charges on ${R().date(lastDate)}: ${now.slice().sort((a, b) => b.dnfb_amt - a.dnfb_amt).map((r) => `${R().facName(r.facility_code)} ${usd(r.dnfb_amt)} (${num(r.dnfb_accounts)} accounts)`).join("; ")}. DNFB days ${d1(kd.value)} against ${d1(kd.target)}.`, prompts: [`Why did unbilled charges at ${top ? R().facName(top.facility_code) : "the largest hospital"} rise, and when did it start?`, "How many coders would clear the backlog in four weeks?", "Which unbilled accounts are closest to timely filing limits?"] });

    // reasons
    const f2 = figOf(inner, "ins-dnfbwhy");
    const drill = inner.querySelector('[data-drill="dnfb"]');
    const showDrill = () => {
      if (!ST.dnfbFac) { drill.innerHTML = ""; return; }
      drillList(drill, { title: `Unbilled accounts at ${R().facName(ST.dnfbFac)}`, accounts: accountsWhere((a) => a.fac === ST.dnfbFac && /unbilled/i.test(a.status)), onClose: () => { ST.dnfbFac = null; drawWhy(); }, prompt: (a) => `What is holding account ${a.id} from billing?` });
    };
    const drawWhy = () => hbars(f2.el, {
      rows: rFac.map((r) => { const n = accountsWhere((a) => a.fac === r.key && /unbilled/i.test(a.status)).length; return { key: r.key, label: facShort(r.key), segs: reasonNames.map((nm) => { const v = r.by[nm] && r.total ? r.by[nm].amt / r.total : 0; return { v, color: reasonColor(nm), opacity: 1, label: v >= 0.12 ? pct(v, 0) : "", labelLong: v >= 0.3 ? `${/coding/i.test(nm) ? "Coding" : nm.split(" ").slice(0, 2).join(" ")} ${pct(v, 0)}` : "" }; }), r, n, noClick: !n }; }),
      valueLabels: false, labelMax: 0.3, rowHeight: 30, barH: 18, selected: ST.dnfbFac, max: 1, head: "Share of unbilled charges",
      cols: [{ label: "Unbilled", w: 62, text: (x) => usd(x.r.total) }, { label: "Oldest", w: 52, text: (x) => `${x.r.oldest} d` }],
      tip: (x) => tH(R().facName(x.key)) + reasonNames.filter((nm) => x.r.by[nm]).map((nm) => tR(`${nm} (${num(x.r.by[nm].n)})`, usd(x.r.by[nm].amt), reasonColor(nm))).join("") + tR("Oldest account", `${x.r.oldest} days`) + tS(x.n ? `Click to list ${num(x.n)} unbilled accounts from the drill-down sample` : "The drill-down sample has no unbilled accounts here"),
      onClick: (x) => { ST.dnfbFac = ST.dnfbFac === x.key ? null : x.key; drawWhy(); showDrill(); },
      ask: (x) => ({ kind: "Hospital", title: `${R().facName(x.key)} unbilled accounts`, sub: `${usd(x.r.total)} on ${num(x.r.n)} accounts`, context: `${R().facName(x.key)} unbilled: ${reasonNames.filter((nm) => x.r.by[nm]).map((nm) => `${nm} ${usd(x.r.by[nm].amt)} on ${num(x.r.by[nm].n)} accounts (oldest ${x.r.by[nm].oldest} days)`).join("; ")}.`, prompts: [`What would clear the coding backlog at ${R().facName(x.key)} fastest?`, `Which ${facShort(x.key)} accounts have waited longest, and why?`, `How much cash is delayed by unbilled accounts at ${R().facName(x.key)}?`] }),
    });
    drawWhy();
    showDrill();
    ask(f2.fig, { title: "Why accounts are unbilled", sub: usd(sum(rFac, "total")), context: `Unbilled charges by reason and hospital: ${rFac.map((r) => `${facShort(r.key)} ${usd(r.total)} (${reasonNames.filter((nm) => r.by[nm]).map((nm) => `${lower(nm)} ${usd(r.by[nm].amt)}`).join(", ")})`).join("; ")}.`, prompts: ["How much of the unbilled balance is past the normal bill hold?", "Which reason is growing fastest?", "Which claim edits hold the most dollars?"] });

    // coding lag
    const f3 = figOf(inner, "ins-codelag");
    lineChart(f3.el, {
      series: facCodes.map((code) => ({ name: facShort(code), points: lag.filter((r) => r.facility_code === code).sort((a, b) => (a.week < b.week ? -1 : 1)).map((r) => ({ x: r.week, y: r.lag })), color: code === lagTop ? C.accent : C.neutral, emph: code === lagTop, width: code === lagTop ? 2.2 : 1.2, labelColor: code === lagTop ? null : C.muted })),
      fmt: "days", digits: 1, height: 270, period: "week",
    });
    ask(f3.fig, { title: "Inpatient coding lag by hospital", sub: lagTop ? `${facShort(lagTop)} ${d1(lagRecent(lagTop))} days` : "", context: `Average days from inpatient discharge to final bill over the last ${lagWeeks.length} weeks: ${facCodes.map((c) => `${R().facName(c)} ${d1(lagRecent(c))}`).join(", ")}.`, prompts: [`When did ${lagTop ? R().facName(lagTop) : "the slowest hospital"}'s coding lag start to rise?`, "How many coding hours would bring the lag back to the system norm?", "Which DRGs take longest to code?"] });

    // PB lag
    const f4 = figOf(inner, "ins-pblag");
    hbars(f4.el, {
      rows: pb.map((r) => ({ key: r.attending_prov_id, label: properName(r.attending_name), value: r.lag, highlight: false, r })),
      fmt: "days", digits: 1, labelMax: 0.4, rowHeight: 20, barH: 10,
      cols: [{ label: "Visits", w: 54, text: (x) => num(x.r.visits) }],
      tip: (x) => tH(x.label) + tR("Average charge lag", `${d1(x.r.lag)} days`) + tR("Visits this year", num(x.r.visits)) + tS(x.r.slow ? "Flagged as a slow poster" : ""),
      ask: (x) => ({ kind: "Provider", title: `${x.label} charge lag`, sub: `${d1(x.r.lag)} days over ${num(x.r.visits)} visits`, context: `Provider ${x.label} (${x.r.attending_prov_id}) posts professional charges an average of ${d1(x.r.lag)} days after the visit, over ${num(x.r.visits)} visits this fiscal year.`, prompts: [`Which of ${x.label}'s visits are still without charges?`, "What would a 3-day charge posting rule recover?", `How does ${x.label}'s lag compare with others in the same specialty?`] }),
    });
    ask(f4.fig, { title: "Professional charge lag by provider", sub: `${num(pbs.slow_providers)} slow providers`, context: `${num(pbs.slow_providers)} of ${num(pbs.providers)} providers are slow to post charges and account for ${pct(pbs.slow_share_of_lag_days, 0)} of charge lag days. Slowest: ${pb.slice(0, 5).map((r) => `${properName(r.attending_name)} ${d1(r.lag)} days`).join(", ")}.`, prompts: ["Which departments have the most slow-posting providers?", "How much cash is delayed by slow charge posting?", "Draft a note to department chairs about charge lag."] });

    // CDI table
    const f5 = figOf(inner, "ins-cdi");
    const lateBy = Object.fromEntries(late.map((r) => [r.facility_code, r.late_charge_rate]));
    const cdiRows = cdi.map((c) => ({ key: c.facility_code, name: facShort(c.facility_code), discharges: c.discharges, reviewed: c.reviewed, queried: c.queried, agreed: c.agreed, agreeRate: c.queried * c.discharges ? c.agreed / (c.queried * c.discharges) : null, missed: c.missed, cmi: c.cmi, late: lateBy[c.facility_code] }));
    const drawCdi = () => scoreTable(f5.el, {
      rows: cdiRows, sort: ST.cdiSort, onSort: (s) => { ST.cdiSort = s; drawCdi(); },
      cols: [
        { key: "name", label: "Hospital", render: (r) => `<b>${esc(r.name)}</b>`, sortVal: (r) => r.name },
        { key: "discharges", label: "Stays", fmt: "num", num: true, title: "Inpatient discharges this fiscal year" },
        { key: "reviewed", label: "Reviewed", num: true, worst: "min", render: (r) => `<span class="ins-inbar"><i style="width:${(100 * clamp(r.reviewed, 0, 1)).toFixed(0)}%"></i></span>${pct(r.reviewed, 0)}` },
        { key: "queried", label: "Queried", fmt: "pct", num: true, worst: "min" },
        { key: "agreeRate", label: "Agreed", fmt: "pct", digits: 0, num: true, title: "Share of queries the physician agreed with" },
        { key: "missed", label: "Missed", fmt: "pct", num: true, worst: "max", title: "Stays with an uncaptured CC or MCC" },
        { key: "cmi", label: "CMI", fmt: "num3", digits: 2, num: true, worst: "min" },
      ],
      ask: (r) => ({ kind: "Hospital", title: `${R().facName(r.key)} CDI`, sub: `${pct(r.reviewed, 0)} reviewed, CMI ${fmtVal("num3", r.cmi, 2)}`, context: `${R().facName(r.key)} this fiscal year: ${num(r.discharges)} inpatient stays, ${pct(r.reviewed, 0)} reviewed by CDI, ${pct(r.queried)} queried, ${num(r.agreed)} queries agreed, ${pct(r.missed)} with a missed CC or MCC, case mix index ${fmtVal("num3", r.cmi, 2)}.`, prompts: [`What is ${r.name}'s missed CC and MCC capture worth?`, `How many CDI specialists would ${r.name} need to review most stays?`, `Which diagnoses does ${r.name} miss most often?`] }),
    });
    drawCdi();
    ask(f5.fig, { title: "Documentation integrity and case mix", sub: lowCdi.length ? `${joinAnd(lowCdi.map((c) => facShort(c.facility_code)))} low coverage` : "", context: `CDI review rate by hospital: ${cdiRows.map((r) => `${r.name} ${pct(r.reviewed, 0)} reviewed, ${pct(r.missed)} missed, CMI ${fmtVal("num3", r.cmi, 2)}`).join("; ")}.`, prompts: ["What is the revenue impact of the CDI coverage gap?", "Which hospitals' case mix is lower than their patients suggest?", "Where should we add CDI staff first?"] });

    // late charges
    const f6 = figOf(inner, "ins-late");
    hbars(f6.el, {
      rows: late.map((r, i) => ({ key: r.facility_code, label: facShort(r.facility_code), value: r.late_charge_rate, highlight: i === 0 && r.late_charge_rate > 1.25 * (d3.median(late, (q) => q.late_charge_rate) || 0) })),
      fmt: "pct", digits: 2, labelMax: 0.34, rowHeight: 24,
      tip: (x) => tH(R().facName(x.key)) + tR("Accounts with a late charge", pct(x.value, 2)),
      ask: (x) => ({ kind: "Hospital", title: `${R().facName(x.key)} late charges`, sub: pct(x.value, 2), context: `${R().facName(x.key)}: ${pct(x.value, 2)} of accounts this fiscal year had a charge post after the account billed.`, prompts: [`Which departments at ${x.label} post charges late?`, "How many corrected claims did late charges cause?", "What charge cut-off rules would reduce late charges?"] }),
    });
    ask(f6.fig, { title: "Late charges by hospital", sub: "", context: `Late charge rate by hospital: ${late.map((r) => `${R().facName(r.facility_code)} ${pct(r.late_charge_rate, 2)}`).join(", ")}.`, prompts: ["Which departments post the most late charges?", "How many claims were rebilled because of late charges?", "Is the late charge rate changing month by month?"] });
  }

  // ================================================================================================================
  // 06 Patient access
  // ================================================================================================================
  function changePoint(vals, minSide) {
    const n = vals.length, k0 = minSide || 4;
    let best = null;
    for (let k = k0; k <= n - k0; k++) {
      const a = mean(vals.slice(0, k)), b = mean(vals.slice(k));
      const score = Math.abs(a - b) * Math.sqrt((k * (n - k)) / n);
      if (!best || score > best.score) best = { k, a, b, score };
    }
    return best;
  }

  function chAccess(P) {
    const D = DATA(), acc = D.access || {};
    const ed = arr(acc.ed_weekly).filter((r) => r.week <= P.asOf);
    const sites = Array.from(new Set(ed.map((r) => r.site)));
    const focus = sites.find((s) => !/other/i.test(s)) || sites[0], others = sites.find((s) => s !== focus);
    const ser = (site, off, k) => ed.filter((r) => r.site === site && !!r.off_hours === off).sort((a, b) => (a.week < b.week ? -1 : 1)).map((r) => ({ x: r.week, y: r[k], n: r.n }));
    const fOff = ser(focus, true, "verified");
    const cp = fOff.length > 10 ? changePoint(fOff.map((p) => p.y), 4) : null;
    const cWeek = cp ? fOff[cp.k].x : null;
    const regOff = ser(focus, true, "reg_err");
    const regB = cp ? mean(regOff.slice(0, cp.k).map((p) => p.y)) : null, regA = cp ? mean(regOff.slice(cp.k).map((p) => p.y)) : null;
    const oOff = others ? ser(others, true, "verified") : [];
    const othersAfter = cWeek ? mean(oOff.filter((p) => p.x >= cWeek).map((p) => p.y)) : mean(oOff.map((p) => p.y));
    const auth = arr(acc.auth_monthly);
    const authFy = auth.filter((r) => r.month >= P.fyStart);
    const authAll = sum(authFy, "n") ? sum(authFy, (r) => r.missing * r.n) / sum(authFy, "n") : null;
    const authPayers = Array.from(new Set(auth.map((r) => r.payer_id)));
    const classes = Array.from(new Set(auth.map((r) => r.patient_class))).sort();
    const cellFy = (pid, cls) => { const rs = authFy.filter((r) => r.payer_id === pid && r.patient_class === cls); const n = sum(rs, "n"); return n ? { v: sum(rs, (r) => r.missing * r.n) / n, n } : null; };
    let authMax = null;
    authPayers.forEach((pid) => classes.forEach((cls) => { const c = cellFy(pid, cls); if (c && c.n >= 50 && (!authMax || c.v > authMax.v)) authMax = { pid, cls, v: c.v }; }));
    const pos = arr(acc.pos_monthly).slice().sort((a, b) => (a.month < b.month ? -1 : 1));
    const posFy = mean(pos.filter((r) => r.month >= P.fyStart).map((r) => r.pos_rate));
    const inner = R().chapter({
      view: VIEW, id: "ins-access", num: "06", short: "Patient access",
      title: cp ? `Night and weekend ED eligibility checks at ${focus} fell from ${pct(cp.a, 0)} to ${pct(cp.b, 0)} of visits from the week ending ${R().date(cWeek)}; the ${lower(others || "other hospitals")} held at ${pct(othersAfter, 0)}` : "Patient access",
      desc: `${regB != null ? `Registration errors on those visits rose from ${pct(regB, 0)} to ${pct(regA, 0)}. ` : ""}${authAll != null ? `Authorizations were missing on ${pct(authAll)} of visits that needed one this year${authMax ? `, and ${R().payerShort(authMax.pid)} ${lower(authMax.cls)} is highest at ${pct(authMax.v)}` : ""}. ` : ""}${posFy != null ? `Staff collected at the visit on ${pct(posFy, 0)} of visits with a patient share.` : ""}`,
    });
    keepCollapse(inner);
    if (!ed.length && !auth.length) { inner.innerHTML = NO_DATA; return; }
    const elig = arr(acc.elig_monthly);
    const months = Array.from(new Set(elig.map((r) => r.month))).sort();
    const facCodes = arr((D.meta || {}).facilities).map((f) => f.code);
    const eRows = facCodes.map((code) => {
      const m = new Map(elig.filter((r) => r.facility_code === code).map((r) => [r.month, r.verified]));
      const fy = elig.filter((r) => r.facility_code === code && r.month >= P.fyStart).map((r) => r.verified);
      return { key: code, label: facShort(code), vals: months.map((mo) => (m.has(mo) ? m.get(mo) : null)), last: m.get(months[months.length - 1]), fy: mean(fy) };
    });
    const eAll = eRows.flatMap((r) => r.vals).filter((v) => v != null);
    const eLo = d3.min(eAll), eHi = d3.max(eAll);
    const eWorst = eRows.slice().sort((a, b) => (a.last || 1) - (b.last || 1))[0];
    if (!ST.auth || !authPayers.includes(ST.auth.pid)) {
      let best = null;
      const recentM = Array.from(new Set(auth.map((r) => r.month))).sort().slice(-4);
      authPayers.forEach((pid) => classes.forEach((cls) => {
        const rs = auth.filter((r) => r.payer_id === pid && r.patient_class === cls);
        const rec = rs.filter((r) => recentM.includes(r.month)), old = rs.filter((r) => r.month < P.fyStart);
        const nR = sum(rec, "n"), nO = sum(old, "n");
        if (nR < 40 || nO < 40) return;
        const d = sum(rec, (r) => r.missing * r.n) / nR - sum(old, (r) => r.missing * r.n) / nO;
        if (!best || d > best.d) best = { pid, cls, d };
      }));
      ST.auth = best ? { pid: best.pid, cls: best.cls } : authMax ? { pid: authMax.pid, cls: authMax.cls } : null;
    }
    const est = arr(acc.estimates).slice().sort((a, b) => b.estimate_rate - a.estimate_rate);
    const estTop = est[0], estRest = est.slice(1);

    inner.innerHTML = `<div class="bento">
      <div class="span-12">${fig({
        eyebrow: "Emergency registration, nights and weekends against weekday daytime", chart: "ins-edelig",
        title: cp ? `${focus} verified coverage on an average ${pct(cp.b, 0)} of night and weekend ED visits since the change, against ${pct(cp.a, 0)} before` : "Emergency registration",
        sub: "Share of emergency visits with insurance eligibility verified (top) and with a registration error (bottom), by week. Nights and weekends are visits from 7 pm to 7 am and on Saturday or Sunday.",
        more: info("Patient access terms", [
          { label: "Eligibility verification", html: "An electronic check (X12 270/271) that the patient's coverage is active, with the right plan and subscriber ID, before or during the visit." },
          { label: "Registration error", html: "Coverage terminated, the wrong payer selected, a subscriber ID mismatch or missing secondary coverage, found when the claim is edited or denied." },
          { label: "Prior authorization", html: "The payer's approval for a service in advance. A visit that needed one and had none on file is usually denied with CARC 197." },
          { label: "Point-of-service cash (PA-7)", html: "Patient payments collected at or before the visit as a share of all patient cash. The chart below counts visits with a payment instead of dollars." },
        ]),
      })}</div>
      <div class="span-12">${fig({
        eyebrow: "Eligibility verified by hospital and month", chart: "ins-eligheat",
        title: eWorst ? `${R().facName(eWorst.key)} verifies eligibility on ${pct(eWorst.last, 0)} of visits, the lowest of the ${word(eRows.length)} hospitals` : "Eligibility verified by hospital and month",
        sub: "Share of all visits with eligibility verified, by month of service. Darker orange is lower.",
      })}</div>
      <div class="span-7">${fig({
        eyebrow: `Missing authorizations by payer and service, ${P.fy} to date`, chart: "ins-authheat",
        title: authMax ? `${R().payerShort(authMax.pid)} ${lower(authMax.cls)} visits were missing an authorization ${pct(authMax.v)} of the time, the most of any payer and service` : "Missing authorizations by payer and service",
        sub: "Share of visits that needed a prior authorization and had none on file. Click a cell to see its trend.",
      })}</div>
      <div class="span-5">${fig({ eyebrow: "Missing authorizations by month", chart: "ins-authtrend", title: "", sub: "" })}</div>
      <div class="span-6">${fig({
        eyebrow: "Collections at the visit, monthly", chart: "ins-pos",
        title: posFy != null ? `Staff collect at the visit on ${pct(posFy, 0)} of visits with a patient share, but those payments are ${pct(kpi("pos").value, 0)} of patient cash` : "Collections at the visit",
        sub: "Visits with a patient share where a payment was taken at or before the visit, and point-of-service cash as a share of all patient cash (PA-7). Benchmarks for PA-7 are under Benchmarks.",
      })}</div>
      <div class="span-6">${fig({
        eyebrow: "Price estimates before scheduled visits", chart: "ins-est",
        title: estTop ? `${estTop.fin_class} patients got an estimate before ${pct(estTop.estimate_rate, 0)} of scheduled visits; the other classes ${pct(d3.min(estRest, (e) => e.estimate_rate), 0)} to ${pct(d3.max(estRest, (e) => e.estimate_rate), 0)}` : "Price estimates",
        sub: "Share of scheduled visits where the patient received a cost estimate in advance, by financial class.",
      })}</div>
    </div>`;

    // ED panels
    const f1 = figOf(inner, "ins-edelig");
    const befAft = (a, b, d) => (cp ? `${focus} nights and weekends averaged ${pct(a, d)} before the change and ${pct(b, d)} since` : "");
    f1.el.innerHTML = `<div class="ins-panel has-ph">${panelHead("Insurance verified on ED visits", "", befAft(cp && cp.a, cp && cp.b, 0))}<div data-p="a"></div></div>
      <div class="ins-panel has-ph">${panelHead("Registration errors on ED visits", "", befAft(regB, regA, 0))}<div data-p="b"></div></div>`;
    const mk = cWeek ? [{ x: cWeek, label: `Change, week ending ${R().dateShort(cWeek)}` }] : [];
    lineChart(f1.el.querySelector('[data-p="a"]'), {
      series: [
        { name: `${focus}, nights and weekends`, label: `${focus}, nights`, points: fOff, color: C.accent, emph: true },
        others ? { name: `${others}, nights and weekends`, label: `${others}, nights`, points: oOff, color: C.text, width: 1.8 } : null,
        { name: `${focus}, weekday daytime`, label: `${focus}, daytime`, points: ser(focus, false, "verified"), color: C.neutral, width: 1.3, labelColor: C["text-2"] },
        others ? { name: `${others}, weekday daytime`, label: `${others}, daytime`, points: ser(others, false, "verified"), color: C.neutral, width: 1.3, labelColor: C["text-2"] } : null,
      ].filter(Boolean),
      fmt: "pct", digits: 0, zero: false, height: 250, period: "week", markers: mk,
    });
    lineChart(f1.el.querySelector('[data-p="b"]'), {
      series: [
        { name: `${focus}, nights and weekends`, label: `${focus}, nights`, points: regOff, color: C.accent, emph: true },
        others ? { name: `${others}, nights and weekends`, label: `${others}, nights`, points: ser(others, true, "reg_err"), color: C.text, width: 1.6 } : null,
      ].filter(Boolean),
      fmt: "pct", digits: 0, height: 160, period: "week", markers: mk, yTicks: 3,
    });
    ask(f1.fig, { title: "Emergency registration, nights and weekends", sub: cp ? `${focus} ${pct(cp.a, 0)} to ${pct(cp.b, 0)}` : "", context: cp ? `${focus} night and weekend ED visits with eligibility verified averaged ${pct(cp.a, 0)} before the week ending ${R().date(cWeek)} and ${pct(cp.b, 0)} after; the ${lower(others || "other hospitals")} averaged ${pct(othersAfter, 0)}. Registration errors on those visits went from ${pct(regB, 1)} to ${pct(regA, 1)}.` : "Emergency registration by week.", prompts: [`What changed in ${focus} ED registration around ${cWeek ? R().date(cWeek) : "that week"}?`, "How many eligibility denials and dollars has this caused so far?", "Which registration shifts and staff need help first?"] });

    // eligibility heat
    const f2 = figOf(inner, "ins-eligheat");
    const avail = elW(f2.el) - 150 - 130, colW = avail / Math.max(1, months.length);
    heatTable(f2.el, {
      rowHead: "Hospital", dense: true, showEvery: colW >= 30 ? 1 : colW >= 16 ? 3 : 6,
      cols: months.map((mo) => ({ label: parse(mo).getMonth() === 0 ? R().monthLabel(mo) : MONTHS[parse(mo).getMonth()], title: monthLong(mo) })),
      rows: eRows, fmt: (v) => pct(v), t: (v) => (eHi > eLo ? (eHi - v) / (eHi - eLo) : 0),
      extra: [{ label: `${P.fy} to date`, text: (r) => pct(r.fy) }, { label: "Latest", text: (r) => pct(r.last), cls: (r) => (r === eWorst ? "bad" : "") }],
      cellTip: (r, c, v) => tH(`${R().facName(r.key)}, ${c.title}`) + tR("Eligibility verified", pct(v)),
      ask: (r) => ({ kind: "Hospital", title: `${R().facName(r.key)} eligibility`, sub: `${pct(r.last)} latest month`, context: `${R().facName(r.key)} visits with eligibility verified: ${pct(r.fy)} this fiscal year, ${pct(r.last)} in the latest month.`, prompts: [`Which ${r.label} departments skip eligibility checks?`, `How many eligibility denials has ${r.label} had this year?`, "What would real-time eligibility checks at registration save?"] }),
    });
    ask(f2.fig, { title: "Eligibility verified by hospital and month", sub: eWorst ? `${eWorst.label} lowest` : "", context: `Eligibility verified this fiscal year by hospital: ${eRows.map((r) => `${R().facName(r.key)} ${pct(r.fy)}`).join(", ")}.`, prompts: ["Which hospital's eligibility rate dropped, and when?", "How do eligibility misses turn into denials and write-offs?", "Where should we add registration staff?"] });

    // authorization heat and trend
    const f3 = figOf(inner, "ins-authheat"), f4 = figOf(inner, "ins-authtrend");
    const aRows = authPayers.map((pid) => ({ key: pid, label: R().payerShort(pid), vals: classes.map((cls) => { const c = cellFy(pid, cls); return c ? c.v : null; }), tot: (() => { const rs = authFy.filter((r) => r.payer_id === pid), n = sum(rs, "n"); return n ? sum(rs, (r) => r.missing * r.n) / n : null; })() }))
      .sort((a, b) => (b.tot || 0) - (a.tot || 0));
    const aMax = d3.max(aRows.flatMap((r) => r.vals).filter((v) => v != null)) || 1;
    const drawAuthTrend = () => {
      if (!ST.auth) { f4.el.innerHTML = NO_DATA; return; }
      const { pid, cls } = ST.auth;
      const mine = auth.filter((r) => r.payer_id === pid && r.patient_class === cls).sort((a, b) => (a.month < b.month ? -1 : 1));
      const allM = Array.from(new Set(auth.map((r) => r.month))).sort();
      const peer = allM.map((mo) => { const rs = auth.filter((r) => r.month === mo && r.patient_class === cls && r.payer_id !== pid), n = sum(rs, "n"); return { x: mo, y: n ? sum(rs, (r) => r.missing * r.n) / n : null }; });
      const first = mean(mine.slice(0, 6).map((r) => r.missing)), lastV = mean(mine.slice(-3).map((r) => r.missing));
      setFig(f4.fig, "ins-authtrend", { title: `${R().payerShort(pid)} ${lower(cls)} visits missing an authorization averaged ${pct(lastV)} over the last three months, up from ${pct(first)} in the first six`, sub: `Monthly share of ${lower(cls)} visits needing authorization with none on file, against the other payers for the same service.${P.partial && mine.length && mine[mine.length - 1].month === P.curMonth ? ` ${monthLong(P.curMonth)} has ${P.partialDays} days of data and is drawn dotted.` : ""}` });
      lineChart(f4.el, { series: [{ name: `${R().payerShort(pid)} ${lower(cls)}`, label: R().payerShort(pid), points: mine.map((r) => ({ x: r.month, y: r.missing })), color: C.accent, emph: true, dots: true }, { name: "Other payers", points: peer, color: C.text, width: 1.6 }], fmt: "pct", digits: 1, height: 250, partialFrom: P.partial ? P.curMonth : null });
      ask(f4.fig, { title: `${R().payerName(pid)} ${lower(cls)} authorizations`, sub: `${pct(first)} to ${pct(lastV)}`, context: `${R().payerName(pid)} ${cls} visits missing a required authorization: ${pct(first)} in the first six months shown, ${pct(lastV)} in the last three; other payers ${pct(mean(peer.slice(-3).map((q) => q.y)))}.`, prompts: [`Did ${R().payerShort(pid)} change its authorization list for ${lower(cls)}?`, `Which ${lower(cls)} services need ${R().payerShort(pid)} authorization now?`, "How many upcoming visits are at risk of the same denial?"] });
    };
    const drawAuth = () => heatTable(f3.el, {
      rowHead: "Payer", cols: classes.map((c) => ({ label: c, title: c })), rows: aRows,
      fmt: (v) => pct(v), t: (v) => v / aMax, onCell: (r, c) => { ST.auth = { pid: r.key, cls: c.label }; drawAuth(); drawAuthTrend(); },
      selCell: (r, c) => ST.auth && ST.auth.pid === r.key && ST.auth.cls === c.label,
      extra: [{ label: "All services", text: (r) => pct(r.tot) }],
      cellTip: (r, c, v) => tH(`${R().payerName(r.key)}, ${c.label}`) + tR("Missing authorization", pct(v)) + tS("Click to see the monthly trend"),
      ask: (r) => ({ kind: "Payer", title: `${R().payerName(r.key)} authorizations`, sub: `${pct(r.tot)} missing`, context: `${R().payerName(r.key)} visits missing a required authorization this fiscal year: ${classes.map((c, j) => `${c} ${pct(r.vals[j])}`).join(", ")}.`, prompts: [`Which ${r.label} services are most often missing authorization?`, `Has ${r.label} changed its authorization rules this year?`, `How many ${r.label} authorization denials have been overturned?`] }),
    });
    drawAuth();
    drawAuthTrend();
    ask(f3.fig, { title: "Missing authorizations by payer and service", sub: authAll != null ? `${pct(authAll)} overall` : "", context: `Visits missing a required authorization this fiscal year: ${pct(authAll)} overall. By payer: ${aRows.map((r) => `${r.label} ${pct(r.tot)}`).join(", ")}.`, prompts: ["Which payer and service combinations got worse this year?", "How much did missing authorizations cost in denials?", "Which upcoming scheduled visits still need an authorization?"] });

    // POS
    const f5 = figOf(inner, "ins-pos");
    const pk = kpi("pos");
    lineChart(f5.el, {
      series: [{ name: "Visits with a payment at the visit", label: "Share of visits", points: pos.map((r) => ({ x: r.month, y: r.pos_rate })), color: C.text, dots: true },
        { name: "Point-of-service cash (PA-7)", label: "Share of cash", points: arr(D.kpi_month).map((r) => ({ x: r.month, y: r.pos_cash_pct })), color: C.accent, emph: true, dots: true }],
      fmt: "pct", digits: 1, height: 240,
    });
    ask(f5.fig, { title: "Collections at the visit", sub: posFy != null ? pct(posFy, 0) : "", context: `Share of visits with a patient share where a payment was collected at or before the visit: ${pct(posFy)} this fiscal year. Point-of-service cash (PA-7) is ${pct(pk.value)} of patient cash against ${pk.target_label || "the benchmark"}.`, prompts: ["Which departments collect least at the visit?", "How much more cash would we collect at the visit with estimates for every scheduled visit?", "Why is point-of-service cash below the benchmark?"] });

    // estimates
    const f6 = figOf(inner, "ins-est");
    hbars(f6.el, {
      rows: est.map((e, i) => ({ key: e.fin_class, label: e.fin_class, value: e.estimate_rate, color: i === 0 ? C.text : C.neutral, opacity: 1 })),
      fmt: "pct", digits: 0, max: 1, labelMax: 0.36, rowHeight: 24,
      tip: (x) => tH(x.label) + tR("Scheduled visits with an estimate", pct(x.value)),
      ask: (x) => ({ kind: "Financial class", title: `${x.label} estimates`, sub: pct(x.value, 0), context: `${x.label}: ${pct(x.value)} of scheduled visits received a cost estimate in advance.`, prompts: [`Which ${x.label} services most often go without an estimate?`, "Do patients with an estimate pay more at the visit?", "What would the No Surprises Act good-faith estimate rule require here?"] }),
    });
    ask(f6.fig, { title: "Price estimates before scheduled visits", sub: "", context: `Scheduled visits with a cost estimate, by financial class: ${est.map((e) => `${e.fin_class} ${pct(e.estimate_rate, 0)}`).join(", ")}.`, prompts: ["Where would more estimates raise point-of-service collections most?", "Which scheduled services never get an estimate?", "How do estimates affect bad debt later?"] });
  }

  // ================================================================================================================
  // 07 Patient financial experience
  // ================================================================================================================
  function chPatient(P) {
    const D = DATA(), pt = D.patient || {}, ar = D.ar || {};
    const hd = arr(pt.hdhp).slice().sort((a, b) => (a.month < b.month ? -1 : 1));
    const jans = hd.filter((r) => r.month.slice(5, 7) === "01");
    const jan = jans[jans.length - 1];
    const dec = jan ? hd.find((r) => r.month === isoOf(new Date(parse(jan.month).getFullYear(), parse(jan.month).getMonth() - 1, 1))) : null;
    const resp = arr(pt.resp_monthly);
    const respFy = resp.filter((r) => r.month >= P.fyStart);
    const hdhpResp = sum(respFy.filter((r) => r.plan_type === "HDHP"), "patient_resp") / Math.max(1, sum(respFy, "patient_resp"));
    const hdhpShare = mean(hd.filter((r) => r.month >= P.fyStart).map((r) => r.hdhp_share));
    const planSt = arr(ar.by_status).find((x) => /payment plan/i.test(x.status));
    const planAccts = planSt ? planSt.accounts : pt.plans;
    const inner = R().chapter({
      view: VIEW, id: "ins-patient", num: "07", short: "Patient financial experience",
      title: `Patients owe ${usd(pt.open_balance)} on ${num(pt.open_accounts)} accounts, and ${num(planAccts)} accounts are on payment plans`,
      desc: `${jan && dec ? `The patient's share of expected payment jumps every January when deductibles reset, from ${pct(dec.resp_share)} in ${monthLong(dec.month)} to ${pct(jan.resp_share)} in ${monthLong(jan.month)}. ` : ""}High-deductible plans cover ${pct(hdhpShare, 0)} of visits and ${pct(hdhpResp, 0)} of what patients owe.${pt.days_to_pay != null ? ` Patients pay a median ${num(pt.days_to_pay)} days after the first statement.` : ""}`,
    });
    keepCollapse(inner);
    if (!resp.length && !hd.length) { inner.innerHTML = NO_DATA; return; }
    // responsibility by plan type
    const plans = Array.from(group(resp, "plan_type").entries()).map(([k, rs]) => ({ k, total: sum(rs, "patient_resp") })).sort((a, b) => b.total - a.total);
    const grand = sum(plans, "total") || 1;
    const major = plans.filter((p) => p.total / grand >= 0.03).map((p) => p.k), minor = plans.filter((p) => !major.includes(p.k)).map((p) => p.k);
    const pal = [C.text, C.olive, C.sky, C.kraft, C.fig, C["text-2"]];
    let pi = 0;
    // orange for HDHP, two alternating grays for the other plan types (hover gives each one)
    const grays = [mix(C.bg, C.text, 0.4), mix(C.bg, C.text, 0.22)];
    const keys = major.map((k) => ({ k, label: k, color: k === "HDHP" ? C.accent : grays[pi++ % 2], op: 1 }));
    if (minor.length) keys.push({ k: "__other", label: `Other (${joinAnd(minor)})`, color: grays[pi++ % 2], op: 1 });
    keys.reverse();
    const monthsAll = Array.from(new Set(resp.map((r) => r.month))).sort().filter((m) => !P.partial || m < P.curMonth);
    const vRows = monthsAll.map((m) => { const o = { x: m }; resp.filter((r) => r.month === m).forEach((r) => { const k = major.includes(r.plan_type) ? r.plan_type : "__other"; o[k] = (o[k] || 0) + r.patient_resp; }); return o; });
    const vTot = (r) => d3.sum(keys, (k) => r[k.k] || 0);
    const vJan = jan ? vRows.find((r) => r.x === jan.month) : null, vDec = dec ? vRows.find((r) => r.x === dec.month) : null;
    // patient cash flows
    const pc = arr(pt.cash);
    const cashMonths = Array.from(new Set(pc.map((r) => r.month))).sort().filter((m) => !P.partial || m < P.curMonth);
    const flowRows = cashMonths.map((m) => { const o = { x: m }; pc.filter((r) => r.month === m).forEach((r) => { o[r.flow] = r.amount; }); return o; });
    const fyFlows = (f) => sum(pc.filter((r) => r.month >= P.fyStart && r.flow === f), "amount");
    const paid = fyFlows("Patient payment") + fyFlows("Point-of-service collection"), bdFy = fyFlows("Bad debt"), chFy = fyFlows("Charity care");
    // balances
    const pst = arr(ar.by_status).filter((s) => /patient|payment plan|self-pay/i.test(s.status)).sort((a, b) => b.balance - a.balance);
    const plan = pst.find((s) => /payment plan/i.test(s.status));

    inner.innerHTML = `<div class="bento">
      <div class="span-7">${fig({
        eyebrow: "Patient responsibility by plan type, monthly", chart: "ins-resp",
        title: vJan && vDec ? `What patients owe after insurance rose from ${usd(vTot(vDec))} in ${monthLong(dec.month)} to ${usd(vTot(vJan))} in ${monthLong(jan.month)} as deductibles reset` : "Patient responsibility by plan type",
        sub: `Deductibles, copays and coinsurance by month of service. Orange is high-deductible health plans (HDHP); the gray bands are the other plan types, named on hover.${P.partial ? ` ${monthLong(P.curMonth)} is left off.` : ""}`,
      })}</div>
      <div class="span-5">${fig({
        eyebrow: "Patient share of expected payment", chart: "ins-hdhp",
        title: jan && dec ? `The patient share of expected payment rose from ${pct(dec.resp_share)} in December to ${pct(jan.resp_share)} in January` : "Patient share of expected payment",
        sub: "Patient responsibility as a share of expected payment, and high-deductible plans as a share of visits, by month of service.",
      })}</div>
      <div class="span-7">${fig({
        eyebrow: "Patient payments and write-offs, monthly", chart: "ins-ptcash",
        title: `Patients paid ${usd(paid)} this fiscal year; ${usd(bdFy)} went to bad debt and ${usd(chFy)} to charity care`,
        sub: `Payments above the line, write-offs below it.${P.partial ? ` ${monthLong(P.curMonth)} is left off the chart.` : ""}`,
        legend: [{ label: "Patient payments", color: "var(--text)" }, { label: "Collected at the visit", color: "var(--olive)" }, { label: "Bad debt", color: "var(--accent)" }, { label: "Charity care", color: "var(--kraft)" }],
        more: info("Patient balance terms", [
          { label: "Patient responsibility", html: "The deductible, copay and coinsurance the plan assigns to the patient after adjudication." },
          { label: "Bad debt (AR-7)", html: "Patient balances written off as uncollectible and sent to an agency. The KPI strip divides it by net revenue so it compares with the CMS cost report." },
          { label: "Charity care (AR-8)", html: "Balances forgiven under the financial assistance policy. Screening patients early moves balances from bad debt to charity, where they belong." },
          { label: "Days to pay", html: "Median days from the first patient statement to the first patient payment." },
        ]),
      })}</div>
      <div class="span-5">${fig({
        eyebrow: "Open patient balances by status", chart: "ins-ptbal",
        title: plan ? `${usd(plan.balance)} sits on payment plans across ${num(plan.accounts)} accounts` : "Open patient balances",
        sub: "Patient balances today. The bars are whole-account balances by status, so they add to more than the patient-owed total. Click a status to list accounts from the sample.",
      })}</div>
      <div class="span-12 ins-drill-cell"><div class="ins-drill" data-drill="pt"></div></div>
    </div>`;

    const f1 = figOf(inner, "ins-resp");
    vstack(f1.el, {
      rows: vRows, keys, fmt: "usd", height: 300, markers: vRows.filter((r) => r.x.slice(5, 7) === "01").map((r) => ({ x: r.x, label: "Deductibles reset" })),
      callouts: vJan && vDec ? [{ x: vDec.x, lines: [{ text: usd(vTot(vDec)) }] }, { x: vJan.x, lines: [{ text: usd(vTot(vJan)) }, ...(vJan.HDHP ? [{ text: `HDHP ${usd(vJan.HDHP)}`, color: C.accent }] : [])] }] : [],
    });
    ask(f1.fig, { title: "Patient responsibility by plan type", sub: vJan ? `${usd(vTot(vJan))} in ${monthLong(jan.month)}` : "", context: `Patient responsibility by month and plan type. This fiscal year by plan: ${plans.map((p) => `${p.k} ${usd(sum(respFy.filter((r) => r.plan_type === p.k), "patient_resp"))}`).join(", ")}.${vJan && vDec ? ` ${monthLong(dec.month)} ${usd(vTot(vDec))}, ${monthLong(jan.month)} ${usd(vTot(vJan))}.` : ""}`, prompts: ["How much more patient balance should we expect next January?", "Which plan types leave patients owing the most per visit?", "How should collection staffing change in the first quarter of the year?"] });

    const f2 = figOf(inner, "ins-hdhp");
    lineChart(f2.el, {
      series: [{ name: "Patient share of expected payment", label: "Patient share", points: hd.map((r) => ({ x: r.month, y: r.resp_share })), color: C.accent, emph: true, dots: true }, { name: "HDHP share of visits", label: "HDHP visits", points: hd.map((r) => ({ x: r.month, y: r.hdhp_share })), color: C.text, width: 1.7 }],
      fmt: "pct", digits: 1, height: 280, markers: hd.filter((r) => r.month.slice(5, 7) === "01").map((r) => ({ x: r.month, label: "Jan", color: C["text-2"] })),
    });
    ask(f2.fig, { title: "Patient share of expected payment", sub: jan && dec ? `${pct(dec.resp_share)} to ${pct(jan.resp_share)}` : "", context: `Patient responsibility as a share of expected payment by month; ${jan && dec ? `${pct(dec.resp_share)} in ${monthLong(dec.month)}, ${pct(jan.resp_share)} in ${monthLong(jan.month)}` : ""}. High-deductible plans are ${pct(hdhpShare, 0)} of visits this fiscal year.`, prompts: ["Why does the patient share stay high through spring?", "Which services do HDHP patients delay or skip?", "Should we take deposits for HDHP patients in January?"] });

    const f3 = figOf(inner, "ins-ptcash");
    diverging(f3.el, { rows: flowRows, up: [{ k: "Patient payment", label: "Patient payments", color: C.text }, { k: "Point-of-service collection", label: "Collected at the visit", color: C.olive }], down: [{ k: "Bad debt", label: "Bad debt", color: C.accent }, { k: "Charity care", label: "Charity care", color: C.kraft }], fmt: "usd", height: 280 });
    ask(f3.fig, { title: "Patient payments and write-offs", sub: `${usd(paid)} paid, ${usd(bdFy)} bad debt`, context: `This fiscal year patients paid ${usd(paid)} (${usd(fyFlows("Point-of-service collection"))} at the visit); bad debt ${usd(bdFy)} and charity care ${usd(chFy)}.`, prompts: ["How much bad debt belonged to patients who qualified for financial assistance?", "Is bad debt rising faster than patient payments?", "What would earlier payment plans do to bad debt?"] });

    const f4 = figOf(inner, "ins-ptbal");
    const drill = inner.querySelector('[data-drill="pt"]');
    const showDrill = () => {
      if (!ST.ptStatus) { drill.innerHTML = ""; return; }
      drillList(drill, { title: ST.ptStatus, accounts: accountsWhere((a) => a.status === ST.ptStatus), onClose: () => { ST.ptStatus = null; drawBal(); }, prompt: (a) => `Is the patient on account ${a.id} likely to pay, and what should we offer?` });
    };
    const drawBal = () => {
      f4.el.innerHTML = `<dl class="ins-ledger">
        <div><dt>Open patient balance</dt><dd>${usd(pt.open_balance)}</dd></div>
        <div><dt>Accounts</dt><dd>${num(pt.open_accounts)}</dd></div>
        <div><dt>On payment plans</dt><dd>${num(planAccts)}</dd></div>
        <div><dt>Median days to pay</dt><dd>${pt.days_to_pay != null ? num(pt.days_to_pay) : "\u2014"}</dd></div>
      </dl><div data-p="bars"></div>`;
      hbars(f4.el.querySelector('[data-p="bars"]'), {
        rows: pst.map((s) => { const n = accountsWhere((a) => a.status === s.status).length; return { key: s.status, label: s.status, value: s.balance, s, n, noClick: !n }; }), fmt: "usd", labelMax: 0.56, selected: ST.ptStatus, valueW: 52,
        cols: [{ label: "Accounts", w: 64, text: (x) => num(x.s.accounts) }],
        tip: (x) => tH(x.label) + tR("Balance", usd(x.s.balance)) + tR("Accounts", num(x.s.accounts)) + tR("Average", usd(x.s.balance / Math.max(1, x.s.accounts))) + tS(x.n ? `Click to list ${num(x.n)} accounts from the drill-down sample` : "The drill-down sample has no accounts in this status"),
        onClick: (x) => { ST.ptStatus = ST.ptStatus === x.key ? null : x.key; drawBal(); showDrill(); },
        ask: (x) => ({ kind: "Patient balances", title: x.label, sub: `${usd(x.s.balance)} on ${num(x.s.accounts)} accounts`, context: `Patient balances in status "${x.label}": ${usd(x.s.balance)} on ${num(x.s.accounts)} accounts.`, prompts: [`How many "${x.label}" accounts are likely to go to bad debt?`, `Which "${x.label}" patients should be screened for financial assistance?`, `What is the average age of "${x.label}" balances?`] }),
      });
    };
    drawBal();
    showDrill();
    ask(f4.fig, { title: "Open patient balances", sub: usd(pt.open_balance), context: `Open patient balances ${usd(pt.open_balance)} on ${num(pt.open_accounts)} accounts; ${num(planAccts)} accounts on payment plans; median ${pt.days_to_pay} days from first statement to payment. By status: ${pst.map((s) => `${s.status} ${usd(s.balance)}`).join("; ")}.`, prompts: ["Which patient balances are most likely to become bad debt?", "How many patients would qualify for presumptive charity?", "Would text-to-pay shorten the days to pay?"] });
  }

  // ================================================================================================================
  // 08 Benchmarks
  // ================================================================================================================
  function chBenchmarks(P) {
    const D = DATA(), B = D.bench || {};
    const pub = arr(B.published), peers = arr(B.peers);
    const km = arr(D.kpi_month).filter((r) => r.month >= P.fyStart);
    const gross = sum(km, "gross_charges"), net = sum(km, "net_revenue"), charity = sum(km, "charity");
    const kd = kpi("ar_days"), kb = kpi("bad_debt");
    const med = (k) => d3.median(peers, (p) => p[k]);
    const findPub = (re, src) => pub.find((p) => re.test(p.metric) && (!src || src.test(p.source)));
    const ref = (p, label) => (p ? { v: p.value, src: label || p.source } : null);
    const mapName = mapAwardName();
    const rows = [
      { id: "ar_days", label: "Net days in AR", code: "FM-1", fmt: "days", better: "down", refs: [ref(findPub(/net days in ar/i, /MAP/), `${mapName} median`), ref(findPub(/net days in ar/i, /Kodiak/)), peers.length ? { v: med("net_days_in_ar"), src: "Massachusetts median, CMS cost report" } : null] },
      { id: "ar_90", label: "Billed AR over 90 days", code: "", fmt: "pct", better: "down", refs: [ref(findPub(/ar over 90/i))] },
      { id: "denial_rate", label: "Initial denial rate", code: "", fmt: "pct", digits: 2, better: "down", refs: [ref(findPub(/initial denial/i))] },
      { id: "denial_wo", label: "Denial write-offs, % of net revenue", code: "AR-6", fmt: "pct", digits: 2, better: "down", refs: [ref(findPub(/denial write-offs/i), `${mapName} median`), ref(findPub(/final denials/i))] },
      { id: "dnfb_days", label: "DNFB days", code: "PB-1", fmt: "days", better: "down", refs: [kpi("dnfb_days").target != null ? { v: kpi("dnfb_days").target, src: `${mapName} DNSP median` } : null] },
      { id: "clean_claim", label: "Clean claim rate", code: "CL-1", fmt: "pct", better: "up", refs: [] },
      { id: "pos", label: "Point-of-service cash", code: "PA-7", fmt: "pct", better: "up", refs: [ref(findPub(/point-of-service/i), `${mapName} median`), kpi("pos").target != null ? { v: kpi("pos").target, src: benchName(kpi("pos").target_label) || "Published" } : null] },
      { id: "bad_debt", label: "Bad debt, % of net revenue", code: "AR-7", fmt: "pct", digits: 2, better: "down", refs: [ref(findPub(/bad debt/i)), peers.length ? { v: med("bad_debt_pct_npr"), src: "Massachusetts median, CMS cost report" } : null] },
      { id: "charity", label: "Charity care, % of net revenue", code: "AR-8", fmt: "pct", digits: 2, better: null, value: net ? charity / net : null, refs: [peers.length ? { v: med("charity_cost_pct_npr"), src: "Massachusetts median charity cost, CMS cost report" } : null] },
      { id: "cost_to_collect", label: "Cost to collect", code: "FM-6", fmt: "pct", digits: 2, better: "down", refs: [ref(findPub(/cost to collect/i))] },
      { id: "cash", label: "Cash as % of net revenue", code: "FM-2", fmt: "pct", better: "up", value: kpi("cash").value / kpi("net_revenue").value, prior: kpi("cash").prior / kpi("net_revenue").prior, refs: [] },
      { id: "cmi", label: "Case mix index", code: "FM-5", fmt: "num3", digits: 3, better: "up", refs: [] },
    ].map((r) => {
      const k = kpi(r.id);
      const v = r.value != null ? r.value : k.value, pr = r.prior != null ? r.prior : k.prior;
      const refs = r.refs.filter((q) => q && q.v != null && isFinite(q.v));
      const b = refs[0];
      const worse = b && r.better ? (r.better === "down" ? v > b.v : v < b.v) : null;
      return Object.assign({}, r, { key: r.id, v, pr, refs, b, worse });
    });
    const withB = rows.filter((r) => r.b && r.better), worseN = withB.filter((r) => r.worse).length;
    const better = withB.filter((r) => !r.worse).map((r) => lower(r.label));
    const share = (k, ours) => { const vals = peers.map((p) => p[k]).filter((v) => v != null && isFinite(v)); return vals.length ? vals.filter((v) => v < ours).length / vals.length : null; };
    const arShare = share("net_days_in_ar", kd.value);
    const tic = B.tic || (D.meta || {}).tic || null;
    const comm = arr(D.payers).filter((p) => p.fin_class === "Commercial");
    const commRate = sum(comm, "claims") ? sum(comm, (p) => p.denial_rate * p.claims) / sum(comm, "claims") : null;
    const drgNames = {};
    arr((D.sched || {}).rows).forEach((r) => { if (r.drg && r.drg_name) drgNames[r.drg] = r.drg_name; });
    Object.values(window.RCM_ACCOUNTS || {}).forEach((a) => { const m = /^DRG (\d{3}) (.+)$/.exec(a.svc || ""); if (m && !drgNames[m[1]]) drgNames[m[1]] = m[2]; });
    const drg = arr(B.drg).slice().sort((a, b) => b.discharges - a.discharges).slice(0, 15).map((d) => Object.assign({ ratio: d.avg_medicare ? d.avg_charge / d.avg_medicare : null, name: drgNames[d.drg] || "" }, d)).sort((a, b) => b.ratio - a.ratio);
    const ourRatio = net ? gross / net : null;
    const inner = R().chapter({
      view: VIEW, id: "ins-benchmarks", num: "08", short: "Benchmarks",
      title: `${cap(word(worseN))} of ${word(withB.length)} measures with a published benchmark are worse than it; net days in AR of ${d1(kd.value)} are higher than ${pct(arShare, 0)} of Massachusetts hospitals`,
      desc: `Fiscal year to date against ${mapName} medians, Kodiak medians and ${num(peers.length)} Massachusetts acute hospitals in the CMS cost report.${better.length ? ` The system beats the benchmark on ${joinAnd(better)}.` : ""}`,
    });
    keepCollapse(inner);
    const strips = [
      { k: "net_days_in_ar", label: "Net days in AR", fmt: "days", ours: kd.value, digits: 1 },
      { k: "bad_debt_pct_npr", label: "Bad debt, % of net patient revenue", fmt: "pct", ours: kb.value, digits: 1 },
      { k: "charity_cost_pct_npr", label: "Charity care cost, % of net patient revenue", fmt: "pct", ours: net ? charity / net : null, digits: 1 },
      { k: "contractual_pct", label: "Contractual allowances, % of gross charges", fmt: "pct", ours: gross ? 1 - net / gross : null, digits: 1 },
    ];

    inner.innerHTML = `<div class="bento">
      <div class="span-12">${fig({
        eyebrow: `Every KPI against published benchmarks, ${P.fy} to date`, chart: "ins-bench",
        title: `${cap(word(worseN))} of ${word(withB.length)} benchmarked measures trail the published figure${better.length ? `; ${joinAnd(better)} ${better.length > 1 ? "beat it" : "beats it"}` : ""}`,
        sub: "The first benchmark listed is the one compared. In the position column the filled dot is this year, the hollow dot last year and the ticks the benchmarks; blue is better than the benchmark and orange is worse.",
        more: info("HFMA MAP Keys used on this page", [
          { label: "FM-1 Net days in AR", html: "Net patient receivables divided by average daily net patient revenue." },
          { label: "AR-6 Denial write-offs", html: "Final denial write-offs as a share of net patient revenue." },
          { label: "PB-1 DNFB days", html: "Gross dollars discharged not final billed, divided by average daily gross revenue." },
          { label: "CL-1 Clean claim rate", html: "Claims that pass edits with no manual intervention, as a share of claims submitted." },
          { label: "PA-7 Point-of-service cash", html: "Patient cash collected at or before the visit as a share of all patient cash." },
          { label: "Sources", html: "HFMA 2026 MAP Award statistics; Kodiak Solutions revenue cycle benchmarks; CMS Hospital Provider Cost Report 2024; CMS Medicare Inpatient Hospitals by Provider and Service 2024; CMS Transparency in Coverage public use file." },
        ]),
      })}</div>
      <div class="span-12">${fig({
        eyebrow: "Contoso against Massachusetts acute hospitals", chart: "ins-peers",
        title: `Net days in AR are higher than ${pct(arShare, 0)} of Massachusetts hospitals; bad debt is higher than ${pct(share("bad_debt_pct_npr", kb.value), 0)}`,
        sub: `${num(peers.length)} short-term acute hospitals in the CMS Hospital Provider Cost Report. Filled dots are teaching hospitals. Contoso's figures are this fiscal year to date.`,
        legend: [{ label: "Teaching", color: "var(--text)" }, { label: "Non-teaching", cls: "ins-sw-hollow" }, { label: "Contoso", cls: "line", color: "var(--accent)" }],
      })}</div>
      <div class="span-7">${fig({
        eyebrow: "Massachusetts charges against Medicare payment by DRG", chart: "ins-drg",
        title: drg.length ? `Massachusetts hospitals charge ${fmtVal("x", d3.min(drg, (d) => d.ratio), 1)} to ${fmtVal("x", d3.max(drg, (d) => d.ratio), 1)} what Medicare pays for their ${word(drg.length) === "no" ? drg.length : drg.length} most common DRGs` : "Charges against Medicare payment by DRG",
        sub: "Average submitted charge divided by average Medicare payment for inpatient stays in Massachusetts, from CMS Medicare Inpatient Hospitals by Provider and Service. The dashed line is Contoso's gross charges per dollar of net revenue across all payers this year.",
      })}</div>
      <div class="span-5">${fig({
        eyebrow: "Marketplace insurers' denial rates", chart: "ins-tic",
        title: tic && commRate != null ? `Marketplace insurers denied ${pct(tic.in_network_denial_rate)} of in-network claims in ${tic.data_year}; Contoso's commercial payers deny ${pct(commRate)} on first submission` : "Marketplace insurers' denial rates",
        sub: tic ? `${num(tic.issuers)} HealthCare.gov issuers in the CMS Transparency in Coverage file. The band runs from the 10th to the 90th percentile of issuers. Marketplace rates count every denied claim, while Contoso's count first-pass denials of hospital claims, so the two measure slightly different things.` : "",
      })}</div>
    </div>
    <p class="fig-note ins-src">Sources: HFMA 2026 MAP Award statistics; Kodiak Solutions revenue cycle benchmarks; CMS Hospital Provider Cost Report 2024; CMS Medicare Inpatient Hospitals by Provider and Service 2024; ${esc(tic && tic.source ? tic.source : "CMS Transparency in Coverage public use file")}. Contoso Health figures are synthetic.</p>`;

    // benchmark table with position dots
    const f1 = figOf(inner, "ins-bench");
    const gapTxt = (r) => {
      if (!r.b) return "No neutral public benchmark";
      const d = r.v - r.b.v;
      const f = r.fmt === "pct" ? ptsTxt(d, r.digits && r.digits > 1 ? 2 : 1) : r.fmt === "days" ? `${d > 0 ? "+" : d < 0 ? "\u2212" : ""}${Math.abs(d).toFixed(1)} days` : `${d > 0 ? "+" : d < 0 ? "\u2212" : ""}${Math.abs(d).toFixed(3)}`;
      return f;
    };
    f1.el.innerHTML = `<div class="table-wrap"><table class="ins-score ins-bm"><thead><tr><th>Measure</th><th class="num">${esc(P.fy)} to date</th><th class="num">Last year</th><th class="num">Benchmark</th><th>Source</th><th class="num">Gap</th><th class="bul opt-m">Position</th></tr></thead><tbody>
      ${rows.map((r, i) => `<tr data-i="${i}"><td><b>${esc(r.label)}</b>${r.code ? `<span class="wl-sub">HFMA MAP Key ${esc(r.code)}</span>` : ""}</td>
        <td class="num ${r.worse === true ? "bad" : r.worse === false ? "good" : ""}"><b>${esc(fmtVal(r.fmt, r.v, r.digits))}</b></td><td class="num">${esc(fmtVal(r.fmt, r.pr, r.digits))}</td>
        <td class="num">${r.b ? esc(fmtVal(r.fmt, r.b.v, r.digits)) : "\u2014"}${r.refs.length > 1 ? `<span class="wl-sub">${r.refs.slice(1).map((q) => esc(fmtVal(r.fmt, q.v, r.digits))).join(" \u00b7 ")}</span>` : ""}</td>
        <td>${r.b ? esc(r.b.src) : '<span class="ins-muted">None published</span>'}${r.refs.length > 1 ? `<span class="wl-sub">${r.refs.slice(1).map((q) => esc(q.src)).join(" \u00b7 ")}</span>` : ""}</td>
        <td class="num ${r.worse === true ? "bad" : r.worse === false ? "good" : ""}">${esc(r.b ? gapTxt(r) : "\u2014")}</td><td class="bul opt-m"></td></tr>`).join("")}
      </tbody></table></div>`;
    f1.el.querySelectorAll("tbody tr").forEach((tr) => {
      const r = rows[+tr.dataset.i], cell = tr.querySelector("td.bul");
      const vals = [r.v, r.pr, ...r.refs.map((q) => q.v)].filter((v) => v != null && isFinite(v));
      if (vals.length && r.refs.length) {
        const W = 200, H = 26, x = d3.scaleLinear().domain([0, d3.max(vals) * 1.12]).range([6, W - 6]);
        const svg = d3.select(cell).append("svg").attr("width", W).attr("height", H).attr("viewBox", `0 0 ${W} ${H}`);
        svg.append("line").attr("x1", 6).attr("x2", W - 6).attr("y1", 13).attr("y2", 13).attr("stroke", C.border);
        r.refs.forEach((q, j) => svg.append("line").attr("x1", x(q.v)).attr("x2", x(q.v)).attr("y1", 5).attr("y2", 21).attr("stroke", j === 0 ? C.text : C.neutral).attr("stroke-width", j === 0 ? 1.8 : 1.2).append("title").text(`${q.src}: ${fmtVal(r.fmt, q.v, r.digits)}`));
        if (r.pr != null) svg.append("circle").attr("cx", x(r.pr)).attr("cy", 13).attr("r", 4).attr("fill", C.bg).attr("stroke", C["text-2"]).attr("stroke-width", 1.3);
        svg.append("circle").attr("cx", x(r.v)).attr("cy", 13).attr("r", 5).attr("fill", r.worse === true ? C.accent : r.worse === false ? C.good : C.text);
      }
      ask(tr, { kind: "Benchmark", title: r.label, sub: `${fmtVal(r.fmt, r.v, r.digits)}${r.b ? ` against ${fmtVal(r.fmt, r.b.v, r.digits)}` : ""}`, context: `${r.label}${r.code ? ` (HFMA MAP Key ${r.code})` : ""}: ${fmtVal(r.fmt, r.v, r.digits)} this fiscal year to date, ${fmtVal(r.fmt, r.pr, r.digits)} last year. Benchmarks: ${r.refs.length ? r.refs.map((q) => `${q.src} ${fmtVal(r.fmt, q.v, r.digits)}`).join("; ") : "none published"}.`, prompts: [`What would it take to reach the benchmark on ${lower(r.label)}?`, `Which hospitals and payers pull ${lower(r.label)} the wrong way?`, `How is ${lower(r.label)} defined, and does our definition match the benchmark's?`] });
    });
    ask(f1.fig, { title: "KPIs against published benchmarks", sub: `${worseN} of ${withB.length} worse`, context: `Benchmark comparison this fiscal year: ${rows.map((r) => `${r.label} ${fmtVal(r.fmt, r.v, r.digits)}${r.b ? ` against ${fmtVal(r.fmt, r.b.v, r.digits)} (${r.b.src})` : ""}`).join("; ")}.`, prompts: ["Which benchmark gaps are worth the most in cash?", "Rank the gaps by how fast we could close them.", "Prepare a one-page benchmark summary for the board finance committee."] });

    // peer strips
    const f2 = figOf(inner, "ins-peers");
    f2.el.innerHTML = `<div class="ins-strips">${strips.map((s, i) => `<div class="ins-strip" data-i="${i}"><div class="ins-strip-h"><b>${esc(s.label)}</b><span></span></div><div class="ins-strip-c"></div></div>`).join("")}</div>`;
    f2.el.querySelectorAll(".ins-strip").forEach((node) => {
      const s = strips[+node.dataset.i];
      const vals = peers.map((p) => ({ name: String(p.hospital || "").replace(/\s+/g, " ").trim(), v: p[s.k], teaching: p.teaching, beds: p.beds })).filter((d) => d.v != null && isFinite(d.v));
      const md = d3.median(vals, (d) => d.v), sh = s.ours != null ? vals.filter((d) => d.v < s.ours).length : null;
      node.querySelector(".ins-strip-h span").textContent = s.ours != null ? `Contoso ${fmtVal(s.fmt, s.ours, s.digits)}, higher than ${num(sh)} of ${num(vals.length)} hospitals; median ${fmtVal(s.fmt, md, s.digits)}` : "";
      beeswarm(node.querySelector(".ins-strip-c"), { values: vals, ours: s.ours, fmt: s.fmt, digits: s.digits, label: s.label });
      ask(node, { kind: "Peer benchmark", title: s.label, sub: s.ours != null ? `Contoso ${fmtVal(s.fmt, s.ours, s.digits)}, median ${fmtVal(s.fmt, md, s.digits)}` : "", context: `${s.label} across ${vals.length} Massachusetts acute hospitals (CMS cost report): median ${fmtVal(s.fmt, md, s.digits)}, range ${fmtVal(s.fmt, d3.min(vals, (d) => d.v), s.digits)} to ${fmtVal(s.fmt, d3.max(vals, (d) => d.v), s.digits)}. Contoso this fiscal year ${fmtVal(s.fmt, s.ours, s.digits)}.`, prompts: [`Which Massachusetts hospitals of our size do best on ${lower(s.label)}?`, `How do teaching hospitals compare on ${lower(s.label)}?`, `What would reaching the Massachusetts median on ${lower(s.label)} be worth?`] });
    });
    ask(f2.fig, { title: "Contoso against Massachusetts hospitals", sub: "CMS cost report", context: `Contoso against ${peers.length} Massachusetts acute hospitals: ${strips.map((s) => `${s.label} ${fmtVal(s.fmt, s.ours, s.digits)} against a median of ${fmtVal(s.fmt, med(s.k), s.digits)}`).join("; ")}.`, prompts: ["Which peers should we compare ourselves with, and why?", "Where do we rank among teaching hospitals?", "How reliable are cost report figures for benchmarking?"] });

    // DRG ratios
    const f3 = figOf(inner, "ins-drg");
    hbars(f3.el, {
      rows: drg.map((d) => ({ key: d.drg, label: `DRG ${d.drg}`, sub: d.name || "", value: d.ratio, d })),
      fmt: "x", digits: 2, labelMax: 0.36, rowHeight: 32, barH: 12, min: 0, valueW: 46,
      cols: [{ label: "Stays", w: 52, text: (x) => num(x.d.discharges) }, { label: "Charge", w: 54, text: (x) => usd(x.d.avg_charge) }, { label: "Medicare", w: 60, text: (x) => usd(x.d.avg_medicare) }],
      ref: ourRatio ? { v: ourRatio, label: `Contoso, all payers ${fmtVal("x", ourRatio, 2)}` } : null,
      tip: (x) => tH(`${x.label} ${x.d.name || ""}`) + tR("Stays", num(x.d.discharges)) + tR("Average charge", usd(x.d.avg_charge)) + tR("Average Medicare payment", usd(x.d.avg_medicare)) + tR("Average total payment", usd(x.d.avg_total)) + tR("Charge to Medicare payment", fmtVal("x", x.d.ratio, 2)),
      ask: (x) => ({ kind: "DRG", title: x.label, sub: `${fmtVal("x", x.d.ratio, 2)} charge to Medicare payment`, context: `${x.label} in Massachusetts: ${num(x.d.discharges)} Medicare stays, average charge ${usd(x.d.avg_charge)}, average Medicare payment ${usd(x.d.avg_medicare)}, ratio ${fmtVal("x", x.d.ratio, 2)}.`, prompts: [`How do our charges for DRG ${x.d.drg} compare with Massachusetts hospitals?`, `What does Medicare Advantage pay us for DRG ${x.d.drg} against traditional Medicare?`, `Which payers deny DRG ${x.d.drg} stays most often?`] }),
    });
    ask(f3.fig, { title: "Charges against Medicare payment by DRG", sub: "Massachusetts", context: `Massachusetts charge to Medicare payment ratios: ${drg.map((d) => `DRG ${d.drg} ${fmtVal("x", d.ratio, 2)}`).join(", ")}. Contoso gross charges per dollar of net revenue: ${fmtVal("x", ourRatio, 2)}.`, prompts: ["Is our chargemaster priced in line with Massachusetts hospitals?", "Which DRGs have the widest gap between charges and payment?", "How would price transparency rules affect these charges?"] });

    // TIC range
    const f4 = figOf(inner, "ins-tic");
    if (tic) {
      const el = f4.el, W = elW(el), H = 250, m = { l: 14, r: 22 };
      const pts = [tic.issuer_rate_p10, tic.issuer_rate_p50, tic.issuer_rate_p90, tic.in_network_denial_rate, commRate, ...comm.map((p) => p.denial_rate)].filter((v) => v != null);
      const x = d3.scaleLinear().domain([0, d3.max(pts) * 1.1]).nice().range([m.l, W - m.r]);
      const svg = mkSvg(el, W, H);
      const cx = (t, v) => clamp(x(v) - textW(t, FS) / 2, 2, W - textW(t, FS) - 2);
      const yb = 62, yo = 150, axY = H - 26;
      svg.append("text").attr("x", m.l).attr("y", 14).attr("fill", C.muted).attr("font-size", FS).text(`Marketplace issuers, ${tic.data_year}`);
      svg.append("rect").attr("x", x(tic.issuer_rate_p10)).attr("y", yb - 11).attr("width", x(tic.issuer_rate_p90) - x(tic.issuer_rate_p10)).attr("height", 22).attr("fill", C.neutral).attr("fill-opacity", 0.45).attr("rx", 2)
        .on("mousemove", (ev) => tip(ev, tH("Marketplace issuers") + tR("10th percentile", pct(tic.issuer_rate_p10)) + tR("Median issuer", pct(tic.issuer_rate_p50)) + tR("90th percentile", pct(tic.issuer_rate_p90)) + tR("All in-network claims", pct(tic.in_network_denial_rate)))).on("mouseleave", untip);
      svg.append("line").attr("x1", x(tic.issuer_rate_p50)).attr("x2", x(tic.issuer_rate_p50)).attr("y1", yb - 11).attr("y2", yb + 11).attr("stroke", C["text-2"]).attr("stroke-width", 2);
      svg.append("line").attr("x1", x(tic.in_network_denial_rate)).attr("x2", x(tic.in_network_denial_rate)).attr("y1", yb - 16).attr("y2", yb + 11).attr("stroke", C.text).attr("stroke-width", 2);
      const allT = `All in-network claims ${pct(tic.in_network_denial_rate)}`;
      halo(svg.append("text").attr("x", cx(allT, tic.in_network_denial_rate)).attr("y", yb - 20).attr("fill", C.text).attr("font-size", FS).attr("font-weight", 600).text(allT));
      [[tic.issuer_rate_p10, `10th ${pct(tic.issuer_rate_p10)}`], [tic.issuer_rate_p50, `Median issuer ${pct(tic.issuer_rate_p50)}`], [tic.issuer_rate_p90, `90th ${pct(tic.issuer_rate_p90)}`]].forEach(([v, t]) =>
        svg.append("text").attr("x", cx(t, v)).attr("y", yb + 26).attr("fill", C.muted).attr("font-size", FS).text(t));
      svg.append("text").attr("x", m.l).attr("y", yo - 46).attr("fill", C.muted).attr("font-size", FS).text("Contoso commercial payers, first-pass denial rate");
      svg.append("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", yo).attr("y2", yo).attr("stroke", C.border);
      const placed = [];
      comm.slice().sort((a, b) => a.denial_rate - b.denial_rate).forEach((p) => {
        const xp = x(p.denial_rate);
        svg.append("circle").attr("cx", xp).attr("cy", yo).attr("r", 4.5).attr("fill", C.bg).attr("stroke", C.text).attr("stroke-opacity", 0.75).attr("stroke-width", 1.3)
          .on("mousemove", (ev) => tip(ev, tH(p.payer) + tR("First-pass denial rate", pct(p.denial_rate)) + tR("Claims", num(p.claims)))).on("mouseleave", untip);
        const tw = textW(p.short, 10), x0 = clamp(xp - tw / 2, 2, W - tw - 2);
        const rowY = [yo + 18, yo + 30, yo + 42].find((yy) => !placed.some((q) => q.y === yy && !(x0 + tw + 3 < q.x0 || x0 > q.x1 + 3)));
        if (rowY == null) return;
        placed.push({ y: rowY, x0, x1: x0 + tw });
        svg.append("text").attr("x", x0).attr("y", rowY).attr("fill", C["text-2"]).attr("font-size", FS - 1).text(p.short);
      });
      if (commRate != null) {
        svg.append("line").attr("x1", x(commRate)).attr("x2", x(commRate)).attr("y1", yo - 20).attr("y2", yo + 6).attr("stroke", C.accent).attr("stroke-width", 2.2);
        const wT = `Weighted by claims ${pct(commRate)}`;
        halo(svg.append("text").attr("x", clamp(x(commRate) - textW(wT, FS, 600) / 2, 2, W - textW(wT, FS, 600) - 2)).attr("y", yo - 24).attr("fill", C.accent).attr("font-size", FS).attr("font-weight", 600).text(wT));
      }
      svg.append("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", axY).attr("y2", axY).attr("stroke", C["border-strong"]);
      const ticks = x.ticks(5), tf = tickFmt("pct", ticks);
      ticks.forEach((t) => { svg.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", axY).attr("y2", axY + 4).attr("stroke", C["border-strong"]); svg.append("text").attr("x", x(t)).attr("y", axY + 16).attr("text-anchor", "middle").attr("fill", C.muted).attr("font-size", FS).text(tf(t)); });
      ask(f4.fig, { title: "Marketplace insurers' denial rates", sub: `${pct(tic.in_network_denial_rate)} marketplace, ${pct(commRate)} Contoso commercial`, context: `CMS Transparency in Coverage, ${tic.data_year}: ${num(tic.issuers)} HealthCare.gov issuers denied ${pct(tic.in_network_denial_rate)} of ${num(tic.claims_received_in_network)} in-network claims; issuer 10th, 50th and 90th percentiles ${pct(tic.issuer_rate_p10)}, ${pct(tic.issuer_rate_p50)} and ${pct(tic.issuer_rate_p90)}. Contoso commercial payers' first-pass denial rate ${pct(commRate)}: ${comm.map((p) => `${p.short} ${pct(p.denial_rate)}`).join(", ")}.`, prompts: ["Which of our commercial payers deny more than a typical marketplace issuer?", "How should we use the Transparency in Coverage denial data in contract talks?", "What do marketplace denial rates miss compared with our own data?"] });
    } else f4.el.innerHTML = NO_DATA;
  }

  // ================================================================================================================
  // Render
  // ================================================================================================================
  let fontsQueued = false;
  function render() {
    const D = DATA();
    if (!D || !D.meta || !window.d3) return;
    if (!fontsQueued && document.fonts && document.fonts.status !== "loaded") {
      fontsQueued = true;
      document.fonts.ready.then(() => { if (R().STATE.view === VIEW) R().rerender(VIEW); });
    }
    FONT = getComputedStyle(document.body).fontFamily || FONT;
    refreshColors();
    FIG = 0;
    INFO = 0;
    const P = periods();
    try { header(P); } catch (e) { console.error(e); }
    const fEl = document.getElementById("insFindings");
    if (fEl && window.RCMFindings) { try { window.RCMFindings.render(fEl, ["Insights", "Intelligence"]); } catch (e) { console.error(e); } }
    const kEl = document.getElementById("insKpis");
    if (kEl) { try { R().renderKpis(kEl, KPI_IDS); } catch (e) { console.error(e); } }
    R().clearChapters(VIEW);
    [chRevenue, chAR, chDenials, chPayers, chMidcycle, chAccess, chPatient, chBenchmarks].forEach((fn) => { try { fn(P); } catch (e) { console.error(e); } });
  }

  if (window.RCM && window.RCM.onRender) window.RCM.onRender(VIEW, render);
  document.addEventListener("contextmenu", (ev) => { if (ev.target && ev.target.closest && ev.target.closest("#view-insights") && window.RCM) window.RCM.hideTip(); }, true);
})();
