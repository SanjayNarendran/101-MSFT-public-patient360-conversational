/* The forecasts and detectors on Insights (this was the Intelligence tab): early warnings on payer behavior, denial
   risk before submission with the tested fix, the 13-week cash forecast and its backtest, underpayment patterns,
   documentation and charge integrity, patient propensity, the coding backlog forecast, a scenario simulator and the
   model registry. core.js places each chapter in its topic on the Insights rail, and the six forecast tiles join the
   measures strip. Every number in the text is computed from RCM_DATA, so a rebuild keeps the words right. Charts that
   charts.js lacks are drawn here with D3. */
(function () {
  "use strict";

  const VIEW = "insights";
  const R = () => window.RCM;
  const css = (v) => R().css(v);
  const esc = (s) => R().esc(s);
  const usd = (v, d) => R().usd(v, d);
  const usdFull = (v) => R().usdFull(v);
  const pct = (v, d) => R().pct(v, d);
  const num = (v, d) => R().num(v, d);
  const fdate = (s) => R().date(s);
  const fshort = (s) => R().dateShort(s);
  const parse = (s) => R().parseDate(s);
  const DAY = 864e5;
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const RISK_LINE = 0.35;
  const FIX_NOUN = {
    "Attach the authorization": "missing authorizations",
    "Verify eligibility and correct registration": "unverified coverage and registration errors",
    "Rework the overridden claim edit": "overridden claim edits",
  };
  const SLICE = { payer: "Payer and patient class", "service line": "Service line, all payers", hospital: "Hospital and patient class" };
  const PLAN = { x: 0.5, y: 20, z: 50, n: 2, anthem: true };
  const ZERO = { x: 0, y: 0, z: 0, n: 0, anthem: false };
  const S = { riskMetric: "amt", riskFilter: "all", riskRows: 10, scen: Object.assign({}, PLAN) };
  let FIG = 0;
  const nextFig = () => ++FIG;

  // ---- small helpers -----------------------------------------------------------------------------------------------
  const sum = (a, f) => (a || []).reduce((s, x) => { const v = f ? f(x) : x; return s + (v == null || isNaN(v) ? 0 : +v); }, 0);
  const avg = (a, f) => (a && a.length ? sum(a, f) / a.length : null);
  const median = (a) => {
    const s = (a || []).filter((v) => v != null && !isNaN(v)).sort((p, q) => p - q);
    if (!s.length) return null;
    const k = s.length >> 1;
    return s.length % 2 ? s[k] : (s[k - 1] + s[k]) / 2;
  };
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const addDays = (s, n) => { const d = parse(s); d.setDate(d.getDate() + n); return iso(d); };
  const daysBetween = (a, b) => Math.round((parse(b) - parse(a)) / DAY);
  const monthYear = (s) => { const d = parse(s); return `${MONTHS[d.getMonth()]} ${d.getFullYear()}`; };
  const monthEnd = (s) => { const d = parse(s); return new Date(d.getFullYear(), d.getMonth() + 1, 0); };
  const count = (n, one, many) => `${num(n)} ${n === 1 ? one : many || `${one}s`}`;
  const numWords = (n) => ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"][n] || num(n);
  const lc = (s) => String(s || "").toLowerCase();
  const upFirst = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");
  const fx = (v, d) => (v == null || isNaN(v) ? "—" : Number(v).toFixed(d));
  const signed = (v, d = 1) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}`;
  const points = (v) => `${(Math.abs(v) * 100).toFixed(1)} points`;
  const isoText = (s) => String(s || "").replace(/(\d{4}-\d{2}-\d{2})/g, (m) => fdate(m));
  const stamp = (s) => { const t = String(s || "").match(/[ T](\d{2}:\d{2})/); return `${fdate(s)}${t ? `, ${t[1]}` : ""}`; };
  const facShort = (code) => String(R().facName(code)).replace(/^Contoso /, "").replace(/ Hospital$/, "");
  const joinAnd = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a[a.length - 1]}`);
  const ACRONYM = new Set(["CT", "CTA", "MR", "MRI", "MRA", "PET", "XR", "US", "NM", "DEXA", "EKG", "ECG"]);
  const studyCase = (s) => String(s || "").split(/\s+/).map((wd) => (ACRONYM.has(wd.toUpperCase()) ? wd.toUpperCase() : wd.toLowerCase())).join(" ");

  // ---- tooltips and Ask Copilot ---------------------------------------------------------------------------------------
  const tip = (ev, html) => R().showTip(ev, html);
  const untip = () => R().hideTip();
  const ttHead = (s) => `<div class="tt-head">${s}</div>`;
  const ttRow = (label, value, color) => `<div class="tt-row">${color ? `<i style="background:${color}"></i>` : ""}${esc(label)}<b>${value}</b></div>`;
  const ttSub = (s) => `<div class="tt-sub">${s}</div>`;

  function ask(el, kind, title, sub, context, prompts) {
    if (!el) return;
    R().bindAsk(el, { kind, title, sub, context: `${context} Data as of ${fdate(R().DATA.meta.as_of)}.`, prompts: (prompts || []).filter(Boolean).slice(0, 4) });
  }
  const chartEl = (root, name) => root.querySelector(`[data-chart="${name}"]`);
  function askFig(root, name, title, sub, context, prompts) {
    const el = chartEl(root, name);
    ask(el && el.closest(".fig"), "Chart", title, sub, context, prompts);
  }
  function openAccount(id, fallback) {
    if (!window.RCMDrawer) return;
    window.RCMDrawer.open(id, R().accounts()[String(id)] ? undefined : fallback);
  }
  function onActivate(el, fn) {
    el.tabIndex = 0;
    el.addEventListener("click", fn);
    el.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); fn(); } });
  }

  // ---- SVG helpers --------------------------------------------------------------------------------------------------
  const widthOf = (el, min) => Math.max(min || 240, Math.floor(el.getBoundingClientRect().width || el.clientWidth || 600));
  function svgOf(el, W, H) {
    el.innerHTML = "";
    return d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H)
      .attr("font-family", "var(--font)").attr("font-size", 12).style("font-variant-numeric", "tabular-nums");
  }
  function gridY(g, y, w, f, n) {
    const t = y.ticks(n || 4), step = t.length > 1 ? t[1] - t[0] : null;
    g.append("g").selectAll("line").data(t).join("line").attr("x1", 0).attr("x2", w).attr("y1", (d) => y(d)).attr("y2", (d) => y(d)).attr("stroke", css("--grid"));
    g.append("g").selectAll("text").data(t).join("text").attr("x", -8).attr("y", (d) => y(d) + 3.5).attr("text-anchor", "end")
      .attr("fill", css("--muted")).attr("font-size", 12).text((d) => f(d, step));
  }
  function axisTime(g, x, h, w) {
    const [a, b] = x.domain(), months = (b - a) / (30.44 * DAY);
    const ax = d3.axisBottom(x).tickSize(4);
    if (months >= 2) {
      const raw = Math.max(1, Math.ceil(months / Math.max(2, w / 62)));
      const every = [1, 2, 3, 6, 12].find((k) => k >= raw) || 12;
      ax.ticks(d3.timeMonth.every(every)).tickFormat((d) => (d.getMonth() === 0 ? d3.timeFormat("%Y")(d) : d3.timeFormat("%b")(d)));
    } else {
      ax.ticks(Math.max(2, Math.floor(w / 84))).tickFormat(d3.timeFormat("%-d %b"));
    }
    const s = g.append("g").attr("transform", `translate(0,${h})`).call(ax);
    s.select(".domain").attr("stroke", css("--border-strong"));
    s.selectAll("line").attr("stroke", css("--border-strong"));
    s.selectAll("text").attr("fill", css("--muted")).attr("font-size", 12);
  }
  const halo = (t) => t.attr("paint-order", "stroke").attr("stroke", css("--bg")).attr("stroke-width", 3).attr("stroke-linejoin", "round");
  const axisPct = (v, step) => `${(v * 100).toFixed(step != null && step < 0.01 ? (step < 0.001 ? 2 : 1) : 0)}%`;
  const axisUsd = (v) => usd(v, Math.abs(v) >= 1e6 && Math.abs(v) < 1e7 && Math.round(v / 1e5) % 10 !== 0 ? 1 : 0);
  const axisNum = (v) => d3.format("~s")(v);
  function wrapLabel(t, text, maxChars, lineH) {
    const words = String(text).split(" "), lines = [];
    let cur = "";
    words.forEach((wd) => {
      if (cur && `${cur} ${wd}`.length > maxChars) { lines.push(cur); cur = wd; } else cur = cur ? `${cur} ${wd}` : wd;
    });
    if (cur) lines.push(cur);
    const shown = lines.slice(0, 2);
    if (lines.length > 2) shown[1] = `${shown[1]}…`;
    shown.forEach((ln, i) => t.append("tspan").attr("x", t.attr("x")).attr("dy", i === 0 ? -((shown.length - 1) * lineH) / 2 : lineH).text(ln));
  }

  // ---- generic charts -------------------------------------------------------------------------------------------------
  /* Time series with direct labels, reference lines, shaded spans and dated markers.
     series: [{name, points:[{x, y}], color, width, opacity, dash, area, label, tip, endDot}] */
  function multiLine(el, spec) {
    const series = (spec.series || []).map((s) => Object.assign({}, s, { points: (s.points || []).filter((p) => p && p.y != null && !isNaN(p.y)) }))
      .filter((s) => s.points.length);
    if (!series.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return null; }
    const labeled = series.filter((s) => s.label);
    const marks = (spec.markers || []).filter((mk) => mk && mk.x);
    const extra = Math.max(0, marks.length - 1) * 13;
    const W = widthOf(el), H = (spec.height || 240) + extra;
    const m = { t: 22 + extra, r: labeled.length ? spec.labelWidth || 124 : 18, b: 26, l: spec.left || 54 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const xs = series.flatMap((s) => s.points.map((p) => parse(p.x))).concat((spec.xExtra || []).filter(Boolean).map(parse));
    const x = d3.scaleTime().domain(d3.extent(xs)).range([0, w]);
    const ys = series.flatMap((s) => s.points.map((p) => p.y)).concat((spec.refs || []).map((r) => r.y));
    let lo = d3.min(ys);
    const hi = d3.max(ys);
    if (spec.zero === false) lo -= (hi - lo) * 0.3; else lo = Math.min(0, lo);
    const y = d3.scaleLinear().domain([lo, hi + (hi - lo) * 0.08 || 1]).nice().range([h, 0]);
    const f = spec.fmt || axisNum;
    gridY(g, y, w, spec.axisFmt || f, spec.ticks);
    axisTime(g, x, h, w);
    (spec.shades || []).forEach((sh) => {
      const x0 = Math.max(0, x(parse(sh.from))), x1 = sh.to ? Math.min(w, x(parse(sh.to))) : w;
      if (x1 > x0) g.append("rect").attr("x", x0).attr("y", 0).attr("width", x1 - x0).attr("height", h).attr("fill", sh.color || css("--accent")).attr("fill-opacity", sh.opacity || 0.06);
    });
    (spec.refs || []).forEach((r) => {
      const yy = y(r.y);
      g.append("line").attr("x1", 0).attr("x2", w).attr("y1", yy).attr("y2", yy).attr("stroke", r.color || css("--text-2")).attr("stroke-dasharray", "4,3").attr("stroke-opacity", 0.8);
    });
    series.forEach((s) => {
      const col = s.color || css("--text"), curve = s.curve || d3.curveMonotoneX;
      if (s.area) g.append("path").datum(s.points).attr("fill", col).attr("fill-opacity", s.area).attr("d", d3.area().x((d) => x(parse(d.x))).y0(y(Math.max(lo, 0))).y1((d) => y(d.y)).curve(curve));
      g.append("path").datum(s.points).attr("fill", "none").attr("stroke", col).attr("stroke-width", s.width || 2).attr("stroke-opacity", s.opacity == null ? 1 : s.opacity)
        .attr("stroke-linejoin", "round").attr("stroke-dasharray", s.dash ? (typeof s.dash === "string" ? s.dash : "5,4") : null)
        .attr("d", d3.line().x((d) => x(parse(d.x))).y((d) => y(d.y)).curve(curve));
      if (s.endDot) { const l = s.points[s.points.length - 1]; g.append("circle").attr("cx", x(parse(l.x))).attr("cy", y(l.y)).attr("r", 3.2).attr("fill", col); }
    });
    (spec.refs || []).filter((r) => r.label).forEach((r) => {
      const yy = y(r.y);
      halo(g.append("text").attr("x", r.left ? 4 : w - 4).attr("y", r.below ? yy + 14 : yy - 5).attr("text-anchor", r.left ? "start" : "end").attr("fill", r.color || css("--text-2")).attr("font-size", 12).text(r.label));
    });
    marks.forEach((mk, i) => {
      const xp = x(parse(mk.x));
      if (!(xp >= -0.5 && xp <= w + 0.5)) return;
      const col = mk.color || css("--accent"), ly = -8 - i * 13, end = xp > w - 150;
      g.append("line").attr("x1", xp).attr("x2", xp).attr("y1", ly + 3).attr("y2", h).attr("stroke", col).attr("stroke-width", 1.2).attr("stroke-dasharray", mk.solid ? null : "3,3");
      halo(g.append("text").attr("x", end ? xp - 5 : xp + 5).attr("y", ly).attr("text-anchor", end ? "end" : "start").attr("fill", col).attr("font-size", 12).attr("font-weight", 600).text(mk.label || ""));
    });
    // Each labelled line ends with its name and its latest value, in its own colour; labels too close are pushed apart.
    const LH = 15, endFmt = spec.labelFmt || spec.tipFmt || f;
    const labs = labeled.map((s) => { const l = s.points[s.points.length - 1]; return { s, x: x(parse(l.x)), y: y(l.y), v: l.y }; }).sort((p, q) => p.y - q.y);
    for (let i = 1; i < labs.length; i++) if (labs[i].y - labs[i - 1].y < LH && Math.abs(labs[i].x - labs[i - 1].x) < 120) labs[i].y = labs[i - 1].y + LH;
    if (labs.length && labs[labs.length - 1].y > h - 6) {
      labs[labs.length - 1].y = h - 6;
      for (let i = labs.length - 2; i >= 0; i--) if (labs[i + 1].y - labs[i].y < LH && Math.abs(labs[i].x - labs[i + 1].x) < 120) labs[i].y = labs[i + 1].y - LH;
    }
    labs.forEach((l) => {
      const t = halo(g.append("text").attr("x", l.x + 7).attr("y", l.y + 4).attr("fill", l.s.labelColor || l.s.color || css("--text")).attr("font-size", 12.5).attr("font-weight", 600));
      t.append("tspan").text(typeof l.s.label === "string" ? l.s.label : l.s.name);
      if (spec.endValues !== false && l.s.endValue !== false) t.append("tspan").attr("font-weight", 700).text(` ${endFmt(l.v)}`);
    });
    const keys = Array.from(new Set(series.flatMap((s) => s.points.map((p) => p.x)))).sort();
    const maps = series.map((s) => new Map(s.points.map((p) => [p.x, p])));
    const cross = g.append("line").attr("y1", 0).attr("y2", h).attr("stroke", css("--text-2")).attr("stroke-opacity", 0);
    g.append("rect").attr("width", w).attr("height", h).attr("fill", "transparent")
      .on("mousemove", (ev) => {
        const t = x.invert(d3.pointer(ev)[0]);
        const k = keys[d3.minIndex(keys, (q) => Math.abs(parse(q) - t))];
        cross.attr("x1", x(parse(k))).attr("x2", x(parse(k))).attr("stroke-opacity", 0.45);
        const rows = series.map((s, i) => ({ s, p: maps[i].get(k) })).filter((o) => o.p && o.s.tip !== false)
          .map((o) => ttRow(o.s.name, (spec.tipFmt || f)(o.p.y), o.s.color || css("--text"))).join("");
        tip(ev, ttHead(spec.tipTitle ? spec.tipTitle(k) : fdate(k)) + rows + (spec.tipExtra ? spec.tipExtra(k) : ""));
      })
      .on("mouseleave", () => { cross.attr("stroke-opacity", 0); untip(); });
    return { x, y, g, w, h };
  }

  /* Horizontal bars with the value and a muted note after each bar. rows: [{label, value, sub, highlight, color, opacity, tip}] */
  function hbars(el, rows, opt = {}) {
    if (!rows.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const W = widthOf(el), rh = opt.rowHeight || 36;
    const lw = opt.labelWidth || Math.min(200, Math.max(100, d3.max(rows, (r) => String(r.label).length) * 6.4 + 12));
    const f = opt.fmt || usd;
    // Room after the longest bar for its value and note, so the text never runs off the edge.
    const need = (d3.max(rows, (r) => `${f(r.value)}  ${r.sub || ""}`.length) || 10) * 6.7 + 14;
    const m = { t: 4, r: Math.min(W * 0.55, Math.max(opt.right || 150, need)), b: 4, l: lw };
    const H = m.t + m.b + rows.length * rh, w = Math.max(60, W - m.l - m.r);
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleLinear().domain([0, d3.max(rows, (r) => r.value) || 1]).range([0, w]);
    rows.forEach((r, i) => {
      const yy = i * rh, bh = Math.min(16, rh - 14), by = rows.some((q) => q.sub2) ? yy + 6 : yy + (rh - bh) / 2;
      const row = g.append("g").style("cursor", opt.onClick ? "pointer" : null);
      row.append("rect").attr("x", -m.l).attr("y", yy).attr("width", W).attr("height", rh).attr("fill", "transparent");
      const t = row.append("text").attr("x", -10).attr("y", rows.some((q) => q.sub2) ? by + bh / 2 + 4 : yy + rh / 2 + 4).attr("text-anchor", "end").attr("fill", r.highlight ? css("--text") : css("--text-2"))
        .attr("font-size", 12).attr("font-weight", r.highlight ? 600 : 400);
      wrapLabel(t, r.label, Math.floor((lw - 14) / 6.2), 13);
      row.append("rect").attr("x", 0).attr("y", by).attr("width", Math.max(1, x(r.value))).attr("height", bh).attr("rx", 1.5)
        .attr("fill", r.color || (r.highlight ? css("--accent") : css("--text"))).attr("fill-opacity", r.opacity != null ? r.opacity : r.highlight ? 1 : 0.78);
      const v = row.append("text").attr("x", x(r.value) + 8).attr("y", by + bh / 2 + 4.5).attr("font-size", 12.5);
      v.append("tspan").attr("fill", css("--text")).attr("font-weight", 600).text(f(r.value));
      if (r.sub) v.append("tspan").attr("fill", css("--text-2")).attr("dx", 6).text(r.sub);
      if (r.sub2) row.append("text").attr("x", 0).attr("y", by + bh + 15).attr("font-size", 13).attr("fill", css("--text-2")).text(r.sub2);
      row.on("mousemove", (ev) => tip(ev, r.tip || `${ttHead(esc(r.label))}${ttRow(opt.valueLabel || "Value", f(r.value))}${r.sub ? ttSub(esc(r.sub)) : ""}`)).on("mouseleave", untip);
      if (opt.onClick) row.on("click", () => opt.onClick(r));
    });
  }

  /* Vertical bars over categories. rows: [{label, value, color, opacity, tip}] */
  function vbars(el, rows, opt = {}) {
    if (!rows.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const W = widthOf(el), H = opt.height || 230, m = { t: opt.labelEnds ? 26 : 18, r: 8, b: opt.xTitle ? 40 : 28, l: 54 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleBand().domain(rows.map((r) => r.label)).range([0, w]).padding(0.18);
    const y = d3.scaleLinear().domain([0, (d3.max(rows, (r) => r.value) || 1) * 1.08]).nice().range([h, 0]);
    const f = opt.fmt || usd;
    gridY(g, y, w, opt.axisFmt || axisUsd);
    rows.forEach((r) => {
      g.append("rect").attr("x", x(r.label)).attr("width", x.bandwidth()).attr("y", y(r.value)).attr("height", Math.max(0, h - y(r.value))).attr("rx", 1.5)
        .attr("fill", r.color || css("--text")).attr("fill-opacity", r.opacity != null ? r.opacity : 0.8)
        .on("mousemove", (ev) => tip(ev, r.tip || `${ttHead(esc(r.label))}${ttRow(opt.valueLabel || "Value", f(r.value))}`)).on("mouseleave", untip);
    });
    if (opt.labelEnds) [rows[0], rows[rows.length - 1]].forEach((r, k) => halo(g.append("text").attr("x", x(r.label) + (k ? x.bandwidth() : 0)).attr("y", y(r.value) - 6)
      .attr("text-anchor", k ? "end" : "start").attr("fill", css("--text")).attr("font-size", 12.5).attr("font-weight", 600).text(`${r.label} · ${f(r.value)}`)));
    const every = Math.ceil(rows.length / Math.max(3, Math.floor(w / 58)));
    g.append("g").selectAll("text").data(rows.filter((r, i) => i % every === 0)).join("text").attr("x", (r) => x(r.label) + x.bandwidth() / 2).attr("y", h + 15)
      .attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", 12).text((r) => r.short || r.label);
    if (opt.xTitle) g.append("text").attr("x", w).attr("y", h + 32).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", 12).text(opt.xTitle);
  }

  /* Weekly actuals with a P10-P90 band and the P50; optional actual dots inside the band for a backtest. */
  function bandChart(el, spec) {
    const act = (spec.actual || []).filter((p) => p.y != null), bd = spec.band || [], chk = (spec.check || []).filter((p) => p.y != null);
    if (!act.length && !bd.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const W = widthOf(el), H = spec.height || 280, m = { t: 28, r: bd.length ? 104 : 18, b: 26, l: 58 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleTime().domain(d3.extent(act.map((p) => parse(p.x)).concat(bd.map((p) => parse(p.x))))).range([0, w]);
    const vals = act.map((p) => p.y).concat(bd.flatMap((p) => [p.p10, p.p90])).concat(chk.map((p) => p.y));
    const lo = d3.min(vals), hi = d3.max(vals);
    const y = d3.scaleLinear().domain([Math.max(0, lo - (hi - lo) * 0.4), hi + (hi - lo) * 0.08]).nice().range([h, 0]);
    gridY(g, y, w, axisUsd);
    axisTime(g, x, h, w);
    if (bd.length) {
      g.append("path").datum(bd).attr("fill", css("--accent")).attr("fill-opacity", 0.14)
        .attr("d", d3.area().x((d) => x(parse(d.x))).y0((d) => y(d.p10)).y1((d) => y(d.p90)).curve(d3.curveMonotoneX));
      g.append("path").datum(bd).attr("fill", "none").attr("stroke", css("--accent")).attr("stroke-width", 2).attr("stroke-dasharray", "5,3")
        .attr("d", d3.line().x((d) => x(parse(d.x))).y((d) => y(d.p50)).curve(d3.curveMonotoneX));
      const xb = x(parse(bd[0].x)), before = act.filter((p) => p.x < bd[0].x);
      const xa = before.length ? x(parse(before[before.length - 1].x)) : null;
      const xs = xa != null ? (xa + xb) / 2 : xb;
      g.append("line").attr("x1", xs).attr("x2", xs).attr("y1", -10).attr("y2", h).attr("stroke", css("--text-2")).attr("stroke-dasharray", "2,3");
      g.append("text").attr("x", xs + 5).attr("y", -14).attr("fill", css("--text-2")).attr("font-size", 12).text(spec.splitLabel || "Forecast");
    }
    if (act.length) g.append("path").datum(act).attr("fill", "none").attr("stroke", css("--text")).attr("stroke-width", 2).attr("d", d3.line().x((d) => x(parse(d.x))).y((d) => y(d.y)).curve(d3.curveMonotoneX));
    if (chk.length) {
      g.append("path").datum(chk).attr("fill", "none").attr("stroke", css("--text")).attr("stroke-width", 1.3).attr("stroke-opacity", 0.75)
        .attr("d", d3.line().x((d) => x(parse(d.x))).y((d) => y(d.y)).curve(d3.curveMonotoneX));
      g.append("g").selectAll("circle").data(chk).join("circle").attr("cx", (d) => x(parse(d.x))).attr("cy", (d) => y(d.y)).attr("r", 3.6)
        .attr("fill", css("--text")).attr("stroke", css("--bg")).attr("stroke-width", 1.2);
    }
    // Ring each backtest week that landed outside the band, with its actual and the bound it crossed.
    const bandAt = new Map(bd.map((p) => [p.x, p]));
    chk.filter((p) => { const b = bandAt.get(p.x); return b && (p.y < b.p10 || p.y > b.p90); }).forEach((p) => {
      const b = bandAt.get(p.x), lowMiss = p.y < b.p10, cx = x(parse(p.x)), cy = y(p.y);
      g.append("circle").attr("cx", cx).attr("cy", cy).attr("r", 8).attr("fill", "none").attr("stroke", css("--accent")).attr("stroke-width", 2);
      const t = halo(g.append("text").attr("x", cx).attr("y", lowMiss ? cy + 24 : cy - 14).attr("text-anchor", cx > w * 0.7 ? "end" : cx < w * 0.3 ? "start" : "middle")
        .attr("fill", css("--accent-strong")).attr("font-size", 12.5).attr("font-weight", 600));
      t.text(`${usd(p.y)} actual, ${lowMiss ? "P10" : "P90"} ${usd(lowMiss ? b.p10 : b.p90)}`);
    });
    // Direct labels: P90, P50 and P10 of the last forecast week and the latest actual at the right edge, pushed apart
    // when they would touch; the actual line that stops before the forecast gets its label at its last point.
    const ends = [];
    if (bd.length) {
      const lb = bd[bd.length - 1];
      ends.push({ y: y(lb.p90), name: "P90", v: lb.p90, col: css("--text-2"), wt: 500 }, { y: y(lb.p50), name: "P50", v: lb.p50, col: css("--accent"), wt: 700 },
        { y: y(lb.p10), name: "P10", v: lb.p10, col: css("--text-2"), wt: 500 });
    }
    if (chk.length) { const lc = chk[chk.length - 1]; ends.push({ y: y(lc.y), name: "Actual", v: lc.y, col: css("--text"), wt: 700 }); }
    ends.sort((p, q) => p.y - q.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 15) ends[i].y = ends[i - 1].y + 15;
    ends.forEach((e) => {
      const t = halo(g.append("text").attr("x", w + 8).attr("y", e.y + 4).attr("fill", e.col).attr("font-size", 12.5).attr("font-weight", e.wt));
      t.append("tspan").text(`${e.name} `);
      t.append("tspan").attr("font-weight", 700).text(usd(e.v));
    });
    if (act.length && !chk.length && bd.length) {
      const la = act[act.length - 1], xa = x(parse(la.x)), near = act.slice(-4).map((p) => y(p.y));
      const lo2 = d3.max(near), hi2 = d3.min(near), below = h - lo2 > hi2;
      const t = halo(g.append("text").attr("x", xa + 2).attr("y", below ? lo2 + 18 : hi2 - 10).attr("text-anchor", "end").attr("fill", css("--text")).attr("font-size", 12.5).attr("font-weight", 600));
      t.append("tspan").text("Actual ");
      t.append("tspan").attr("font-weight", 700).text(usd(la.y));
    }
    const bmap = new Map(bd.map((p) => [p.x, p])), amap = new Map(act.concat(chk).map((p) => [p.x, p]));
    const keys = Array.from(new Set(act.map((p) => p.x).concat(bd.map((p) => p.x)))).sort();
    const cross = g.append("line").attr("y1", 0).attr("y2", h).attr("stroke", css("--text-2")).attr("stroke-opacity", 0);
    g.append("rect").attr("width", w).attr("height", h).attr("fill", "transparent")
      .on("mousemove", (ev) => {
        const t = x.invert(d3.pointer(ev)[0]);
        const k = keys[d3.minIndex(keys, (q) => Math.abs(parse(q) - t))];
        const b = bmap.get(k), a = amap.get(k);
        cross.attr("x1", x(parse(k))).attr("x2", x(parse(k))).attr("stroke-opacity", 0.45);
        tip(ev, ttHead(`Week ending ${fdate(k)}`) + (a ? ttRow("Actual", usd(a.y), css("--text")) : "") +
          (b ? ttRow("P90", usd(b.p90)) + ttRow("P50", usd(b.p50), css("--accent")) + ttRow("P10", usd(b.p10)) : "") +
          (a && b && a.y ? ttSub(`P50 off by ${pct(Math.abs(b.p50 - a.y) / a.y)}${a.y >= b.p10 && a.y <= b.p90 ? ", inside the band" : ", outside the band"}`) : ""));
      })
      .on("mouseleave", () => { cross.attr("stroke-opacity", 0); untip(); });
  }

  // ---- facts: the derived numbers used in the text ------------------------------------------------------------------
  /* The week a slice's denial rate stepped up: the split that best fits two binomial rates (lower, then higher),
     searched up to the week the test fired. */
  function onsetOf(s) {
    const W = s.weeks || [], r = s.rate || [], n = s.n || [];
    if (W.length < 8) return null;
    let fi = W.indexOf(s.first_detected);
    if (fi < 0) fi = W.length - 1;
    const cd = [0], cn = [0];
    W.forEach((_, i) => { cd.push(cd[i] + (r[i] || 0) * (n[i] || 0)); cn.push(cn[i] + (n[i] || 0)); });
    const Dt = cd[W.length], Nt = cn[W.length];
    const ll = (d, k) => { if (k <= 0) return 0; const p = d / k; return p <= 0 || p >= 1 ? 0 : d * Math.log(p) + (k - d) * Math.log(1 - p); };
    let best = -Infinity, at = null;
    for (let k = 4; k <= fi; k++) {
      const pre = cd[k] / Math.max(1, cn[k]), post = (Dt - cd[k]) / Math.max(1, Nt - cn[k]);
      if (post <= pre) continue;
      const v = ll(cd[k], cn[k]) + ll(Dt - cd[k], Nt - cn[k]);
      if (v > best) { best = v; at = k; }
    }
    return at == null ? null : W[at];
  }

  function gapFacts(G, findings) {
    const wk = G.weekly || [], rows = G.rows || [];
    const by = d3.group(wk, (r) => r.facility_code);
    const share = (a) => sum(a, (r) => r.missing) / Math.max(1, sum(a, (r) => r.n));
    let hot = null;
    by.forEach((list, fac) => {
      const s = list.slice().sort((p, q) => (p.week < q.week ? -1 : 1));
      const jump = share(s.slice(-8)) - share(s.slice(0, -8));
      if (!hot || jump > hot.jump) hot = { fac, jump, s };
    });
    const out = { weekly: wk, by, rows, hot: null };
    if (!hot || hot.jump < 0.02) return out;
    let startWeek = null;
    for (let i = 4; i < hot.s.length; i++) {
      const prior = median(hot.s.slice(0, i).map((r) => r.missing / Math.max(1, r.n)));
      const v = hot.s[i].missing / Math.max(1, hot.s[i].n);
      if (v >= 0.05 && v >= 5 * Math.max(prior || 0, 0.002)) { startWeek = hot.s[i].week; break; }
    }
    if (!startWeek) return out;
    const fnd = findings.find((x) => x.section === "int-integrity" && x.visual && x.visual.marker && x.visual.marker.x);
    const since = hot.s.filter((r) => r.week >= startWeek);
    const others = wk.filter((r) => r.facility_code !== hot.fac && r.week >= startWeek);
    const before = wk.filter((r) => r.facility_code === hot.fac && r.week < startWeek);
    return Object.assign(out, {
      hot: hot.fac, startWeek, change: fnd ? fnd.visual.marker.x : addDays(startWeek, -6), changeLabel: fnd ? fnd.visual.marker.label : "",
      missing: sum(since, (r) => r.missing), studies: sum(since, (r) => r.n), share: share(since), otherShare: share(others), beforeShare: share(before),
    });
  }

  function backlogFacts(B, D) {
    const f = B.forecast || [];
    const dates = Array.from(new Set(f.map((r) => r.date))).sort();
    const coders = Array.from(new Set(f.map((r) => r.added_coders))).sort((p, q) => p - q);
    const idx = new Map(f.map((r) => [`${r.added_coders}|${r.date}`, r.dnfb_amt]));
    const at = (n, d) => idx.get(`${n}|${d}`);
    const floor = f.length ? d3.min(f, (r) => r.dnfb_amt) : null;
    let perCoder = null;
    if (coders.length > 1 && B.avg_charges) {
      const inc = dates.slice(0, 6).map((d, i) => (at(0, d) - at(1, d)) - (i ? at(0, dates[i - 1]) - at(1, dates[i - 1]) : 0));
      perCoder = d3.max(inc) / B.avg_charges;
    }
    const dn = (D.mid || {}).dnfb || [];
    const lastDate = dn.length ? d3.max(dn, (r) => r.date) : null;
    const latest = dn.filter((r) => r.date === lastDate);
    const fac = latest.length && B.current_dnfb != null ? latest.slice().sort((p, q) => Math.abs(p.dnfb_amt - B.current_dnfb) - Math.abs(q.dnfb_amt - B.current_dnfb))[0].facility_code : null;
    return Object.assign({}, B, { dates, coders, at, floor, perCoder, end: dates[dates.length - 1], current: B.current_dnfb, fac,
      floorDays: floor && B.daily_discharges && B.avg_charges ? floor / (B.daily_discharges * B.avg_charges) : null });
  }

  function facts() {
    const D = R().DATA || {}, M = D.models || {}, meta = D.meta || {};
    const asOf = meta.as_of;
    const K = Object.fromEntries((D.kpis || []).map((k) => [k.id, k]));
    const den = M.denial || {}, card = den.card || {};
    const drift = M.drift || {}, series = drift.series || [];
    const key = (o) => [o.slice, o.key1, o.key2, o.category].join("|");
    const A = (drift.alerts || []).map((a) => {
      const s = series.find((x) => key(x) === key(a)) || series.find((x) => x.label === a.label && x.category === a.category) || null;
      return Object.assign({}, a, { s, onset: s ? onsetOf(s) : null });
    }).sort((p, q) => (q.excess_denied || 0) - (p.excess_denied || 0));
    const leads = A.map((a) => a.lead_days).filter((v) => v != null);
    const slow = (drift.slow || []).filter((s) => s && s.payer_id != null);
    const dist = den.dist || [];
    const hiRisk = dist.filter((r) => r.b >= RISK_LINE - 1e-9);
    let n35 = sum(hiRisk, (r) => r.n), amt35 = sum(hiRisk, (r) => r.amt);
    if (!dist.length) { n35 = sum(den.by_fix, (r) => r.n); amt35 = sum(den.by_fix, (r) => r.amt); }
    const cash = M.cash || {}, fc = cash.forecast || [], bt = cash.backtest || [], actual = cash.actual || [];
    const lead0 = fc.length && asOf ? daysBetween(asOf, fc[0].week_end) : 0;
    const under = M.under || {};
    return {
      D, M, meta, asOf, K, den, card, A, leads, avgLead: leads.length ? Math.round(avg(leads)) : null, slow, dist, n35, amt35,
      distN: sum(dist, (r) => r.n), distAmt: sum(dist, (r) => r.amt),
      fc, bt, actual, btOrigin: bt.length ? addDays(bt[0].week_end, -lead0) : null, mape: cash.mape,
      p50: sum(fc, (r) => r.p50), p10: sum(fc, (r) => r.p10), p90: sum(fc, (r) => r.p90), last13: sum(actual.slice(-fc.length), (r) => r.y),
      under, patterns: under.patterns || [], gaps: gapFacts(M.gaps || {}, D.findings || []), bk: backlogFacts(M.backlog || {}, D),
    };
  }

  // ---- a line for the Insights header ------------------------------------------------------------------------------
  function hero(F) {
    const l = document.getElementById("insLede");
    if (!l || !F.A.length) return;
    l.insertAdjacentHTML("beforeend", ` Weekly checks caught <b>${count(F.A.length, "denial shift")}</b> ${F.avgLead} days before the monthly report, on average.`);
  }

  // ---- KPI strip ------------------------------------------------------------------------------------------------------
  // the tile draws these small (data-tiny) and the strip's detail panel draws them tall (data-h)
  function miniSvg(el, H) {
    el.innerHTML = "";
    const tiny = el.dataset.tiny === "1";
    H = +el.dataset.h || H;
    const W = Math.max(tiny ? 40 : 120, Math.floor(el.getBoundingClientRect().width || (tiny ? 64 : 160)));
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H).attr("font-family", "var(--font)");
    return { svg, W, H, tiny };
  }
  const MINI = {
    warn(el, F) {
      const { svg, W, H, tiny } = miniSvg(el, 54);
      const end = parse(F.asOf), start = d3.timeMonth.offset(end, -12);
      const x = d3.scaleTime().domain([start, end]).range([4, W - 4]), yb = tiny ? H - 3 : H - 16;
      svg.append("line").attr("x1", 4).attr("x2", W - 4).attr("y1", yb).attr("y2", yb).attr("stroke", css("--border-strong"));
      const items = F.A.map((a) => ({ d: a.first_detected, c: css("--accent") })).concat(F.slow.filter((s) => s.first_detected).map((s) => ({ d: s.first_detected, c: css("--text") })))
        .sort((p, q) => (p.d < q.d ? -1 : 1));
      items.forEach((it, i) => {
        const xp = x(parse(it.d)), top = tiny ? 3 + (i % 3) * 5 : 8 + (i % 3) * Math.max(8, (H - 40) / 3);
        svg.append("line").attr("x1", xp).attr("x2", xp).attr("y1", yb).attr("y2", top).attr("stroke", it.c).attr("stroke-width", 1.3);
        svg.append("circle").attr("cx", xp).attr("cy", top).attr("r", tiny ? 2 : 3).attr("fill", it.c);
      });
      if (tiny) return;
      svg.append("text").attr("x", 4).attr("y", H - 2).attr("fill", css("--muted")).attr("font-size", 11.5).text(R().monthLabel(iso(start)));
      svg.append("text").attr("x", W - 4).attr("y", H - 2).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", 11.5).text("Today");
    },
    lead(el, F) {
      const rows = F.A.slice().sort((p, q) => q.lead_days - p.lead_days);
      if (!rows.length) return;
      const { svg, W, H } = miniSvg(el, 54);
      const bh = Math.max(3, Math.min(H > 60 ? 16 : 8, (H - 6) / rows.length - 3));
      const x = d3.scaleLinear().domain([0, Math.max(45, d3.max(rows, (r) => r.lead_days))]).range([0, W - 24]);
      rows.forEach((r, i) => {
        const yy = 3 + i * (bh + 3);
        svg.append("rect").attr("x", 0).attr("y", yy).attr("width", x(r.lead_days)).attr("height", bh).attr("rx", 1).attr("fill", css("--accent")).attr("fill-opacity", 0.85);
        if (bh >= 6) svg.append("text").attr("x", x(r.lead_days) + 4).attr("y", yy + bh / 2 + 4).attr("fill", css("--text-2")).attr("font-size", 11).text(r.lead_days);
      });
    },
    auc(el, F) {
      const P = [{ pct: 0, captured: 0 }].concat((F.den.lift || []).slice().sort((p, q) => p.pct - q.pct));
      if (P.length < 3) return;
      const { svg, W, H } = miniSvg(el, 54);
      const x = d3.scaleLinear().domain([0, 100]).range([3, W - 3]), y = d3.scaleLinear().domain([0, 1]).range([H - 3, 5]);
      svg.append("line").attr("x1", x(0)).attr("y1", y(0)).attr("x2", x(100)).attr("y2", y(1)).attr("stroke", css("--text-2")).attr("stroke-dasharray", "3,3").attr("stroke-opacity", 0.7);
      svg.append("path").datum(P).attr("fill", css("--text")).attr("fill-opacity", 0.06).attr("d", d3.area().x((d) => x(d.pct)).y0((d) => y(d.pct / 100)).y1((d) => y(d.captured)).curve(d3.curveMonotoneX));
      svg.append("path").datum(P).attr("fill", "none").attr("stroke", css("--text")).attr("stroke-width", 1.7).attr("d", d3.line().x((d) => x(d.pct)).y((d) => y(d.captured)).curve(d3.curveMonotoneX));
      const p10 = P.find((p) => p.pct === 10);
      if (p10) svg.append("circle").attr("cx", x(10)).attr("cy", y(p10.captured)).attr("r", 3).attr("fill", css("--accent"));
    },
    risk(el, F) {
      const bins = d3.range(20).map((i) => +(i * 0.05).toFixed(2));
      const v = bins.map((b) => sum(F.dist.filter((r) => Math.abs(r.b - b) < 1e-6), (r) => r.amt));
      if (!sum(v)) return;
      const { svg, W, H } = miniSvg(el, 54);
      const x = d3.scaleBand().domain(bins).range([0, W]).padding(0.16), y = d3.scaleLinear().domain([0, d3.max(v)]).range([H - 2, 4]);
      bins.forEach((b, i) => svg.append("rect").attr("x", x(b)).attr("width", x.bandwidth()).attr("y", y(v[i])).attr("height", Math.max(0.5, H - 2 - y(v[i])))
        .attr("fill", b >= RISK_LINE - 1e-9 ? css("--accent") : css("--text")).attr("fill-opacity", b >= RISK_LINE - 1e-9 ? 0.95 : 0.35));
    },
    cash(el, F) {
      const act = F.actual.slice(-13), bd = F.fc;
      if (!bd.length) return;
      const { svg, W, H } = miniSvg(el, 54);
      const xs = act.map((p) => parse(p.x)).concat(bd.map((p) => parse(p.week_end)));
      const vals = act.map((p) => p.y).concat(bd.flatMap((p) => [p.p10, p.p90]));
      const x = d3.scaleTime().domain(d3.extent(xs)).range([2, W - 2]), y = d3.scaleLinear().domain([d3.min(vals) * 0.92, d3.max(vals)]).range([H - 3, 4]);
      svg.append("path").datum(bd).attr("fill", css("--accent")).attr("fill-opacity", 0.18).attr("d", d3.area().x((d) => x(parse(d.week_end))).y0((d) => y(d.p10)).y1((d) => y(d.p90)).curve(d3.curveMonotoneX));
      svg.append("path").datum(bd).attr("fill", "none").attr("stroke", css("--accent")).attr("stroke-width", 1.5).attr("stroke-dasharray", "3,2").attr("d", d3.line().x((d) => x(parse(d.week_end))).y((d) => y(d.p50)).curve(d3.curveMonotoneX));
      if (act.length) svg.append("path").datum(act).attr("fill", "none").attr("stroke", css("--text")).attr("stroke-width", 1.6).attr("d", d3.line().x((d) => x(parse(d.x))).y((d) => y(d.y)).curve(d3.curveMonotoneX));
    },
    under(el, F) {
      const mon = F.under.monthly || [];
      if (!mon.length) return;
      const by = d3.rollups(mon, (v) => ({ c: sum(v, (r) => r.claims), u: sum(v, (r) => r.underpaid) }), (r) => r.month).sort((p, q) => (p[0] < q[0] ? -1 : 1));
      const medC = median(by.map((d) => d[1].c));
      const rows = by.filter((d) => d[1].c >= 0.25 * medC).slice(-18);
      const since = (F.patterns[0] || {}).since;
      const { svg, W, H } = miniSvg(el, 54);
      const x = d3.scaleBand().domain(rows.map((d) => d[0])).range([0, W]).padding(0.2);
      const y = d3.scaleLinear().domain([0, d3.max(rows, (d) => d[1].u / d[1].c) || 0.01]).range([H - 2, 4]);
      rows.forEach((d) => svg.append("rect").attr("x", x(d[0])).attr("width", x.bandwidth()).attr("y", y(d[1].u / d[1].c)).attr("height", Math.max(0.5, H - 2 - y(d[1].u / d[1].c)))
        .attr("fill", since && d[0] >= since ? css("--accent") : css("--text")).attr("fill-opacity", since && d[0] >= since ? 0.95 : 0.35));
    },
  };

  // The detail panel draws each measure as a labeled chart: each mark named, both axes and the units shown.
  const PANEL = {
    warn(F) {
      const parts = [];
      if (F.A.length) {
        parts.push({ title: `${upFirst(count(F.A.length, "denial shift"))}: the denial rate before the shift and since`, spec: { kind: "dumbbell", fmt: "pct",
          fromLabel: "Before", toLabel: "Since the shift",
          rows: F.A.map((a) => ({ label: a.label, note: upFirst(lc(a.category)), from: a.baseline_rate, to: a.recent_rate })) } });
      }
      if (F.slow.length) {
        parts.push({ title: `${upFirst(count(F.slow.length, "payment slowdown"))}: days to pay a clean claim, before and since`, spec: { kind: "dumbbell", fmt: "num",
          fromLabel: "Before", toLabel: "Since the slowdown",
          rows: F.slow.map((s) => ({ label: s.payer, from: s.baseline_days, to: s.recent_days })) } });
      }
      return parts;
    },
    lead(F) {
      const rows = F.A.slice().sort((p, q) => q.lead_days - p.lead_days);
      return [{ title: "Days of warning before the monthly denial report would have shown each shift", spec: { kind: "bars", fmt: "num", valueLabel: "Days of warning",
        rows: rows.map((a, i) => ({ label: a.label, note: `${upFirst(lc(a.category))}, fired ${R().dateShort(a.first_detected)}`, value: a.lead_days, highlight: i === 0, sub: `The weekly test fired on ${fdate(a.first_detected)}` })) } }];
    },
    auc(F) {
      const L = (F.den.lift || []).filter((p) => p.pct <= 50).sort((p, q) => p.pct - q.pct);
      return [{ title: "Share of all denials found by checking the claims the model scores riskiest first", spec: { kind: "bars", fmt: "pct", valueLabel: "Share of denials found",
        rows: L.map((p) => ({ label: `Riskiest ${p.pct}% of claims`, value: p.captured, highlight: p.pct === 10, sub: `Checking ${p.pct}% of claims in a random order would find about ${p.pct}% of denials` })) } }];
    },
    risk(F) {
      const bins = d3.range(20).map((i) => +(i * 0.05).toFixed(2));
      return { kind: "columns", fmt: "usd", height: 200, valueLabel: "Expected payment",
        ylabel: "Expected payment on claims not yet paid", xlabel: "Chance the claim is denied, as the model scores it",
        split: { label: `${pct(RISK_LINE, 0)} or higher: ${num(F.n35)} claims, ${usd(F.amt35)}` },
        rows: bins.map((b) => {
          const rs = F.dist.filter((r) => Math.abs(r.b - b) < 1e-6);
          return { label: `${Math.round(b * 100)}–${Math.round(b * 100) + 5}%`, value: sum(rs, (r) => r.amt), highlight: b >= RISK_LINE - 1e-9, sub: `${num(sum(rs, (r) => r.n))} claims` };
        }) };
    },
    cash(F) {
      return { kind: "band", fmt: "usd", height: 220, ylabel: "Cash collected each week",
        splitLabel: "Forecast, low to high estimate shaded",
        actual: F.actual.slice(-F.fc.length).map((p) => ({ x: p.x, y: p.y })),
        band: F.fc.map((p) => ({ x: p.week_end, p10: p.p10, p50: p.p50, p90: p.p90 })) };
    },
    under(F) {
      const mon = F.under.monthly || [], p0 = F.patterns[0];
      const months = Array.from(new Set(mon.map((r) => r.month))).sort();
      const tot = (rs) => ({ c: sum(rs, (r) => r.claims), u: sum(rs, (r) => r.underpaid) });
      const medC = median(months.map((m) => tot(mon.filter((r) => r.month === m)).c));
      const keep = months.filter((m) => tot(mon.filter((r) => r.month === m)).c >= 0.25 * medC).slice(-18);
      const isPat = (r) => p0 && r.payer_id === p0.payer_id && r.patient_class === p0.patient_class;
      const line = (f) => keep.map((m) => { const t = tot(mon.filter((r) => r.month === m && f(r))); return { x: m, y: t.c ? t.u / t.c : null }; });
      const series = p0
        ? [{ name: `${R().payerShort(p0.payer_id)} ${lc(p0.patient_class)}`, points: line(isPat) }, { name: "Every other payer and class", points: line((r) => !isPat(r)) }]
        : [{ name: "All paid claims", points: line(() => true) }];
      return { kind: "line", fmt: "pct", height: 200, ylabel: "Share of paid claims paid below the contract, each month", series,
        marker: p0 ? { x: p0.since, label: `Pattern began ${R().monthLabel(p0.since)}` } : null };
    },
  };

  function kpis(F) {
    const el = document.getElementById("insKpis");
    if (!el) return;
    const c = F.card, u = F.under, p0 = F.patterns[0];
    const valWin = isoText(String(c.validation_window || "").replace(/^Claims submitted /, ""));
    const fixes = (F.den.by_fix || []).filter((r) => r.fix).sort((p, q) => q.amt - p.amt);
    const tiles = [
      { id: "warn", label: "Early warnings active", value: num(F.A.length + F.slow.length),
        sub: `<b>${count(F.A.length, "denial shift")}</b>, ${count(F.slow.length, "payment slowdown")}`, note: "Weekly tests by payer, class, service line and hospital",
        context: `${F.A.length} denial-rate alerts and ${F.slow.length} days-to-pay alerts are active. ${F.A.map((a) => `${a.label} (${lc(a.category)}): ${pct(a.baseline_rate)} to ${pct(a.recent_rate)}, fired ${fdate(a.first_detected)}`).join("; ")}. ${F.slow.map((s) => `${s.payer} days to pay ${num(s.baseline_days)} to ${num(s.recent_days)}`).join("; ")}.`,
        prompts: ["Which early warning is costing the most, and who owns it?", "Draft a note to the payer behind the largest shift.", "Which alerts fired in the last 30 days?"],
        concern: F.A.length + F.slow.length ? 2.2 : -0.5, section: "int-warnings",
        why: F.A.length + F.slow.length ? `<b>${count(F.A.length, "denial shift")}</b> and <b>${count(F.slow.length, "payment slowdown")}</b> are active. Each is a change that a monthly report has not shown yet.` : "No early warning is active.",
        caption: "One row per active alert, named by payer, patient class and denial category. The gray dot is the rate before the change and the orange dot the rate since." },
      { id: "lead", label: "Average lead time", value: F.avgLead != null ? `${F.avgLead}<span class="kpi-unit">days</span>` : "—",
        sub: F.leads.length ? `Range <b>${d3.min(F.leads)}</b> to <b>${d3.max(F.leads)}</b> days` : "", note: "Before the monthly denial report would show the change",
        context: `The weekly test fired ${F.avgLead} days on average before the monthly denial report would have shown each change: ${F.A.map((a) => `${a.label} ${a.lead_days} days`).join(", ")}.`,
        prompts: ["How is the monthly report date worked out?", "What did the extra weeks of warning save on the largest shift?", "Which teams get these alerts, and how fast do they act?"],
        concern: -0.3, section: "int-warnings", why: `How early the weekly checks see a change, so it ranks with the results that are going well: <b>${F.avgLead} days</b> on average.`,
        caption: "One bar per denial shift: the days between the weekly test firing and the day the monthly denial report would have shown the change." },
      { id: "auc", label: "Denial model AUC, validation", value: c.auc != null ? Number(c.auc).toFixed(2) : "—",
        sub: c.top_decile_capture != null ? `Riskiest tenth holds <b>${pct(c.top_decile_capture, 0)}</b> of denials` : "", note: `${num(c.validation_rows)} claims submitted ${valWin}`,
        context: `Denial risk model: AUC ${c.auc} on ${num(c.validation_rows)} validation claims submitted ${valWin}; average precision ${c.average_precision}; the riskiest tenth of claims holds ${pct(c.top_decile_capture, 1)} of denials against a base rate of ${pct(c.base_rate, 1)}.`,
        prompts: ["What do the AUC and the calibration mean for this model?", "Which features matter most, and why?", "How would we monitor this model for drift in Fabric?"],
        concern: -0.4, section: "int-prevent", why: "A measure of the model's quality rather than a result, so it comes last among the forecasts.",
        caption: "Each bar is the share of all denials staff would find by checking that share of claims, riskiest first. Checked in a random order, a share of claims finds about the same share of denials." },
      { id: "risk", label: `Claims at ${pct(RISK_LINE, 0)} or higher denial risk`, value: num(F.n35),
        sub: `<b>${usd(F.amt35)}</b> of expected payment at risk`, note: `Of ${num(c.scored)} unbilled and in-flight claims scored`,
        context: `${num(F.n35)} unbilled or in-flight claims have a denial risk of ${pct(RISK_LINE, 0)} or more, ${usd(F.amt35)} of expected payment at risk. By tested fix: ${(F.den.by_fix || []).map((r) => `${r.fix || "no tested fix"} ${num(r.n)} claims ${usd(r.amt)}`).join("; ")}.`,
        prompts: [fixes[0] ? `Which claims need "${fixes[0].fix.toLowerCase()}" today, by payer?` : "", "Which high-risk claims are still unbilled?", "What share of these will the fixes save?"],
        concern: F.n35 ? 1.3 : -0.2, section: "int-prevent", why: F.n35 ? `<b>${num(F.n35)}</b> claims not yet denied carry a ${pct(RISK_LINE, 0)} or higher denial risk, with <b>${usd(F.amt35)}</b> of expected payment at risk.` : "",
        caption: `Expected payment on unbilled and in-flight claims, in 5-point bands of the model's denial risk. Orange from ${pct(RISK_LINE, 0)}, the claims worth a check before they go out.` },
      { id: "cash", label: `Cash, next ${F.fc.length} weeks (P50)`, value: usd(F.p50),
        sub: `Weekly low and high estimates sum to <b>${usd(F.p10)}</b> and <b>${usd(F.p90)}</b>`, note: F.mape != null ? `Backtest error ${pct(F.mape)} (MAPE)` : "",
        context: `Cash forecast for the next ${F.fc.length} weeks: ${usd(F.p50)} at P50, ${usd(F.p10)} at P10 and ${usd(F.p90)} at P90 (sums of the weekly percentiles). The last ${F.fc.length} weeks brought ${usd(F.last13)}. Run from ${fdate(F.btOrigin)}, the forecast's mean absolute percentage error was ${pct(F.mape)}.`,
        prompts: ["Which weeks have the widest range, and why?", "How much of the forecast depends on Anthem's slower payment?", "What would move the P10 up?"],
        concern: 0, section: "int-cash", why: `A forecast for planning: <b>${usd(F.p50)}</b> expected in the next ${F.fc.length} weeks, against <b>${usd(F.last13)}</b> in the last ${F.fc.length}.`,
        caption: `Cash collected each week: the last ${F.fc.length} weeks in ink, then the next ${F.fc.length} as the median forecast (dashed), with the range from the low (P10) to the high (P90) estimate shaded.` },
      { id: "under", label: "Underpayment variance open", value: usd(u.open_total),
        sub: `<b>${num(u.open_n)}</b> claims paid under contract`, note: p0 ? `${R().payerShort(p0.payer_id)} ${lc(p0.patient_class)} underpaid since ${R().monthLabel(p0.since)}` : "Allowed amounts below the contract model",
        context: `${usd(u.open_total)} of underpayment variance is open on ${num(u.open_n)} claims. Patterns: ${F.patterns.map((p) => `${R().payerName(p.payer_id)} ${lc(p.patient_class)} underpaid ${pct(p.recent_rate, 0)} of claims since ${monthYear(p.since)} against ${pct(p.baseline_rate, 1)} before, ${usd(p.variance)} on ${num(p.claims)} claims`).join("; ") || "none"}.`,
        prompts: ["Which payers hold the most open variance?", p0 ? `Draft the dispute to ${R().payerName(p0.payer_id)} with the claim list.` : "", "How much of the open variance is worth working one claim at a time?"],
        concern: u.open_total ? 0.9 : -0.2, section: "int-underpay", why: `<b>${usd(u.open_total)}</b> of underpayment variance is open on <b>${num(u.open_n)}</b> claims paid under contract.`,
        caption: p0 ? `Share of paid claims each month that the payer paid below the contracted rate: ${R().payerShort(p0.payer_id)} ${lc(p0.patient_class)} against every other payer and class. The dashed line marks the month the pattern began.` : "Share of paid claims each month that the payer paid below the contracted rate." },
    ];
    el.insertAdjacentHTML("beforeend", tiles.map((t) => `<div class="kpi int-kpi" data-kpi="int-${t.id}" data-int-kpi="${t.id}">
      <div class="kpi-label">${esc(t.label)}</div>
      <div class="kpi-value">${t.value}</div>
      <div class="kpi-row"><span class="kpi-sub">${t.sub}</span></div>
      <div class="spark" data-int-spark="${t.id}" data-h="24" data-tiny="1"></div>
      <div class="kpi-note">${esc(t.note)}</div>
    </div>`).join(""));
    tiles.forEach((t) => {
      const tile = el.querySelector(`[data-int-kpi="${t.id}"]`);
      try { MINI[t.id](tile.querySelector(".spark"), F); } catch (e) { console.error(e); }
      ask(tile, "KPI", t.label, tile.querySelector(".kpi-value").textContent, t.context, t.prompts);
      tile.__strip = { concern: t.concern, why: t.why, about: t.note, section: t.section, caption: t.caption, draw: (c) => MINI[t.id](c, F), spec: PANEL[t.id] ? () => PANEL[t.id](F) : null };
    });
  }

  // ---- 01 Early warnings -------------------------------------------------------------------------------------------
  function alertPhrase(a) {
    const cat = upFirst(lc(a.category));
    if (a.slice === "payer" && a.payer_id) return `${cat} denials on ${R().payerShort(a.payer_id)} ${lc(a.patient_class || a.key2)} claims`;
    if (a.slice === "hospital") return `${cat} denials at ${R().facName(a.key1)}, ${lc(a.key2)}`;
    if (a.slice === "service line") return `${cat} denials in ${lc(a.key1)}, all payers`;
    return `${cat} denials for ${a.label}`;
  }
  function alertContext(a) {
    return `Early warning on ${a.label}, ${lc(a.category)} denials: ${pct(a.baseline_rate)} of claims before the change and ${pct(a.recent_rate)} in the last six weeks, ${num(a.ratio, 1)} times the baseline. ` +
      `The weekly test fired on ${fdate(a.first_detected)}; the monthly denial report would have shown it on ${fdate(a.monthly_report_date)}, ${a.lead_days} days later. ` +
      `${usd(a.denied_since)} has been denied since the change, ${usd(a.excess_denied)} of it above the baseline rate.`;
  }
  function alertPrompts(a) {
    return [
      `Which claims, CARC codes and services are behind the ${lc(a.category)} shift for ${a.label}?`,
      a.payer_id ? `What should we raise with ${R().payerName(a.payer_id)}, and what should change at registration or utilization review now?` : `What changed for ${a.label}, and which team owns the fix?`,
      "How much more will this cost by the end of the quarter if nothing changes?",
    ];
  }

  function alertSpark(el, a) {
    const s = a.s;
    if (!s || !(s.weeks || []).length) { el.innerHTML = `<span class="int-muted">No weekly series</span>`; return; }
    const W = widthOf(el, 150), H = 66, m = { t: 6, r: 4, b: 15, l: 4 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const P = s.weeks.map((wk, i) => ({ x: wk, y: (s.rate || [])[i] || 0, n: (s.n || [])[i] || 0 }));
    const end = [P[P.length - 1].x, a.monthly_report_date].filter(Boolean).sort().pop();
    const x = d3.scaleTime().domain([parse(P[0].x), parse(end)]).range([0, w]);
    const y = d3.scaleLinear().domain([0, (d3.max(P, (d) => d.y) || 0.01) * 1.15]).range([h, 0]);
    if (a.onset) {
      const x0 = Math.max(0, x(parse(addDays(a.onset, -6))));
      g.append("rect").attr("x", x0).attr("y", 0).attr("width", Math.max(0, w - x0)).attr("height", h).attr("fill", css("--accent")).attr("fill-opacity", 0.08);
    }
    const base = s.baseline != null ? s.baseline : a.baseline_rate;
    g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(base)).attr("y2", y(base)).attr("stroke", css("--text-2")).attr("stroke-dasharray", "3,3");
    g.append("path").datum(P).attr("fill", "none").attr("stroke", css("--text")).attr("stroke-width", 1.5).attr("stroke-linejoin", "round")
      .attr("d", d3.line().x((d) => x(parse(d.x))).y((d) => y(d.y)));
    const xr = x(parse(a.monthly_report_date));
    g.append("line").attr("x1", xr).attr("x2", xr).attr("y1", 0).attr("y2", h).attr("stroke", css("--text")).attr("stroke-width", 1.3).attr("stroke-dasharray", "1.5,2.5");
    const xf = x(parse(a.first_detected));
    g.append("line").attr("x1", xf).attr("x2", xf).attr("y1", 0).attr("y2", h).attr("stroke", css("--accent")).attr("stroke-width", 1.5);
    const pf = P.find((p) => p.x === a.first_detected);
    if (pf) g.append("circle").attr("cx", xf).attr("cy", y(pf.y)).attr("r", 3.4).attr("fill", css("--accent"));
    g.append("text").attr("x", 0).attr("y", h + 12).attr("fill", css("--muted")).attr("font-size", 11.5).text(R().monthLabel(P[0].x));
    g.append("text").attr("x", w).attr("y", h + 12).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", 11.5).text(R().monthLabel(end));
    const cross = g.append("line").attr("y1", 0).attr("y2", h).attr("stroke", css("--text-2")).attr("stroke-opacity", 0);
    g.append("rect").attr("width", w).attr("height", h).attr("fill", "transparent")
      .on("mousemove", (ev) => {
        const t = x.invert(d3.pointer(ev)[0]);
        const p = P[d3.minIndex(P, (q) => Math.abs(parse(q.x) - t))];
        cross.attr("x1", x(parse(p.x))).attr("x2", x(parse(p.x))).attr("stroke-opacity", 0.5);
        tip(ev, ttHead(`Week ending ${fdate(p.x)}`) + ttRow("Denial rate", pct(p.y)) + ttRow("Baseline", pct(base)) + ttRow("Claims adjudicated", num(p.n)) +
          (p.x === a.first_detected ? ttSub("The weekly test fired this week.") : ""));
      })
      .on("mouseleave", () => { cross.attr("stroke-opacity", 0); untip(); });
  }

  function leadTimeline(el, rows, asOf, onHover) {
    if (!rows.length) { el.innerHTML = `<p class="fig-note">No alerts.</p>`; return; }
    const W = widthOf(el), rh = 44;
    const lw = (d3.max(rows, (r) => Math.max(String(r.label).length * 6.9, String(r.category || "").length * 6.3)) || 120) + 22;
    const m = { t: 30, r: 126, b: 26, l: Math.round(Math.min(W * 0.36, Math.max(150, lw))) };
    const h = rows.length * rh, H = m.t + m.b + h, w = W - m.l - m.r;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const ds = rows.flatMap((r) => [r.onset, r.fired, r.report]).filter(Boolean).concat([asOf]).map(parse);
    const x = d3.scaleTime().domain([d3.timeDay.offset(d3.min(ds), -10), d3.timeDay.offset(d3.max(ds), 8)]).range([0, w]);
    g.append("g").selectAll("line").data(x.ticks(d3.timeMonth.every(1))).join("line").attr("x1", (d) => x(d)).attr("x2", (d) => x(d)).attr("y1", 0).attr("y2", h).attr("stroke", css("--grid"));
    axisTime(g, x, h, w);
    const xt = x(parse(asOf));
    g.append("line").attr("x1", xt).attr("x2", xt).attr("y1", -14).attr("y2", h).attr("stroke", css("--text-2")).attr("stroke-dasharray", "2,3");
    g.append("text").attr("x", xt).attr("y", -18).attr("text-anchor", "middle").attr("fill", css("--text-2")).attr("font-size", 12).text(`Today, ${fshort(asOf)}`);
    rows.forEach((r, i) => {
      const yy = i * rh + rh / 2;
      const row = g.append("g").attr("class", "int-tl-row").attr("data-i", i);
      row.append("rect").attr("class", "int-tl-bg").attr("x", -m.l).attr("y", i * rh).attr("width", W).attr("height", rh).attr("fill", "transparent");
      row.append("text").attr("x", -14).attr("y", yy - 2).attr("text-anchor", "end").attr("fill", css("--text")).attr("font-size", 12).attr("font-weight", 500).text(r.label);
      row.append("text").attr("x", -14).attr("y", yy + 12).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", 12).text(r.category);
      const xf = x(parse(r.fired)), xr = x(parse(r.report));
      if (r.onset) {
        const xo = x(parse(r.onset));
        row.append("line").attr("x1", xo).attr("x2", xf).attr("y1", yy).attr("y2", yy).attr("stroke", css("--text-2")).attr("stroke-width", 2).attr("stroke-opacity", 0.6);
        if (xf - xo > 46) row.append("text").attr("x", (xo + xf) / 2).attr("y", yy - 9).attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", 12).text(`${daysBetween(r.onset, r.fired)} days`);
        row.append("circle").attr("cx", xo).attr("cy", yy).attr("r", 4.2).attr("fill", css("--bg")).attr("stroke", css("--text")).attr("stroke-width", 1.5);
      }
      row.append("rect").attr("x", xf).attr("y", yy - 3.5).attr("width", Math.max(1, xr - xf)).attr("height", 7).attr("fill", css("--accent")).attr("fill-opacity", 0.8);
      row.append("circle").attr("cx", xf).attr("cy", yy).attr("r", 5).attr("fill", css("--accent"));
      row.append("rect").attr("x", xr - 4.5).attr("y", yy - 4.5).attr("width", 9).attr("height", 9).attr("transform", `rotate(45 ${xr} ${yy})`)
        .attr("fill", css("--bg")).attr("stroke", css("--text")).attr("stroke-width", 1.5);
      halo(row.append("text").attr("x", xr + 11).attr("y", yy + 4).attr("fill", css("--accent")).attr("font-size", 12).attr("font-weight", 600).text(`${r.lead} days earlier`));
      row.on("mousemove", (ev) => tip(ev, ttHead(esc(r.label)) + ttSub(esc(r.category)) +
          (r.onset ? ttRow("Denials began rising", `week ending ${fshort(r.onset)}`) : "") + ttRow("Weekly test fired", fdate(r.fired)) +
          ttRow("Monthly report", fdate(r.report)) + ttRow("Days gained", num(r.lead))))
        .on("mouseleave", untip)
        .on("mouseenter.h", () => onHover && onHover(i, true)).on("mouseleave.h", () => onHover && onHover(i, false));
    });
  }

  function dtpStats(F, sl) {
    const dtp = (F.M.drift || {}).dtp || [];
    const out = [];
    d3.group(dtp, (r) => r.payer_id).forEach((rows, pid) => {
      const v = rows.slice().sort((p, q) => (p.week < q.week ? -1 : 1)).map((r) => r.dtp);
      if (v.length < 12) return;
      const hot = sl && pid === sl.payer_id;
      const base = hot ? sl.baseline_days : median(v.slice(-30, -9)), rec = hot ? sl.recent_days : median(v.slice(-5));
      out.push({ payer_id: pid, base, rec, delta: rec - base });
    });
    return out.sort((p, q) => q.delta - p.delta);
  }

  function dtpChart(el, F, sl) {
    const dtp = (F.M.drift || {}).dtp || [];
    const by = d3.group(dtp, (r) => r.payer_id);
    const weeks = Array.from(new Set(dtp.map((r) => r.week))).sort();
    const others = Array.from(by.keys()).filter((p) => p !== sl.payer_id);
    const val = new Map(dtp.map((r) => [`${r.payer_id}|${r.week}`, r.dtp]));
    const series = others.map((pid) => ({ name: R().payerShort(pid), points: weeks.map((wk) => ({ x: wk, y: val.get(`${pid}|${wk}`) })), color: css("--neutral"), width: 1, opacity: 0.55, tip: false }));
    series.push({ name: "Other payers, median", label: "Other payers", points: weeks.map((wk) => ({ x: wk, y: median(others.map((p) => val.get(`${p}|${wk}`))) })), color: css("--text"), width: 1.6 });
    series.push({ name: R().payerShort(sl.payer_id), label: R().payerShort(sl.payer_id), points: (by.get(sl.payer_id) || []).map((r) => ({ x: r.week, y: r.dtp })), color: css("--accent"), width: 2.4, endDot: true });
    multiLine(el, {
      height: 260, series, fmt: (v) => `${Math.round(v)}`, tipFmt: (v) => `${num(v, 1)} days`, labelFmt: (v) => `${Math.round(v)} days`, labelWidth: 150,
      refs: [{ y: sl.baseline_days, label: `${R().payerShort(sl.payer_id)} before the shift, ${Math.round(sl.baseline_days)} days`, left: true }],
      markers: sl.first_detected ? [{ x: sl.first_detected, label: `Test fired ${fshort(sl.first_detected)}` }] : [], xExtra: [sl.first_detected],
      tipTitle: (k) => `Submitted week ending ${fdate(k)}`,
    });
  }

  function dtpDumbbell(el, rows, hot) {
    if (!rows.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const W = widthOf(el), rh = 24, m = { t: 26, r: 66, b: 6, l: 100 };
    const H = m.t + m.b + rows.length * rh, w = W - m.l - m.r;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const all = rows.flatMap((r) => [r.base, r.rec]);
    const x = d3.scaleLinear().domain([Math.floor((d3.min(all) - 2) / 5) * 5, Math.ceil((d3.max(all) + 2) / 5) * 5]).range([0, w]);
    x.ticks(5).forEach((t) => {
      g.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", -4).attr("y2", rows.length * rh).attr("stroke", css("--grid"));
      g.append("text").attr("x", x(t)).attr("y", -10).attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", 12).text(t);
    });
    rows.forEach((r, i) => {
      const yy = i * rh + rh / 2, on = hot.has(r.payer_id);
      const row = g.append("g");
      row.append("rect").attr("x", -m.l).attr("y", i * rh).attr("width", W).attr("height", rh).attr("fill", "transparent");
      row.append("text").attr("x", -10).attr("y", yy + 4).attr("text-anchor", "end").attr("fill", on ? css("--text") : css("--text-2")).attr("font-size", 12).attr("font-weight", on ? 600 : 400).text(R().payerShort(r.payer_id));
      row.append("line").attr("x1", x(r.base)).attr("x2", x(r.rec)).attr("y1", yy).attr("y2", yy).attr("stroke", on ? css("--accent") : css("--border-strong")).attr("stroke-width", 2);
      row.append("circle").attr("cx", x(r.base)).attr("cy", yy).attr("r", 4).attr("fill", css("--bg")).attr("stroke", css("--text-2")).attr("stroke-width", 1.4);
      row.append("circle").attr("cx", x(r.rec)).attr("cy", yy).attr("r", 4.2).attr("fill", on ? css("--accent") : css("--text"));
      row.append("text").attr("x", x(Math.max(r.base, r.rec)) + 10).attr("y", yy + 4).attr("fill", on ? css("--accent") : css("--text-2")).attr("font-size", 12.5).attr("font-weight", on ? 600 : 400)
        .text(`${Math.round(r.base)} → ${Math.round(r.rec)}`);
      row.on("mousemove", (ev) => tip(ev, ttHead(esc(R().payerName(r.payer_id))) + ttRow("Before, median", `${num(r.base, 1)} days`) + ttRow("Last five weeks", `${num(r.rec, 1)} days`) +
        ttRow("Change", `${signed(r.rec - r.base)} days`))).on("mouseleave", untip);
    });
  }

  function chWarnings(F) {
    const A = F.A, sl = F.slow[0];
    const lo = d3.min(F.leads), hi = d3.max(F.leads), excess = sum(A, (a) => a.excess_denied);
    const inner = R().chapter({
      view: VIEW, id: "int-warnings", num: "01", short: "Early warnings",
      title: A.length ? `${upFirst(count(A.length, "shift"))} in denials flagged ${lo === hi ? lo : `${lo} to ${hi}`} days before the monthly report; ${usd(excess)} denied above baseline since they began`
        : "The weekly tests found no shift in denials in the last 52 weeks",
      desc: "Each week the denial rate of every payer and patient class, service line and hospital is tested against its own 26-week baseline. Replayed week by week, each alert shows the day it would have fired and the day the monthly denial report would have shown the same change.",
      caveat: "The data is synthetic, with payer changes built in on set dates. The test reads only the claims and finds them the way it would find real ones.",
    });
    const top = A[0];
    const det = A.filter((a) => a.onset).map((a) => daysBetween(a.onset, a.first_detected));
    const f1 = nextFig(), f2 = nextFig(), f3 = sl ? nextFig() : 0, f4 = sl ? nextFig() : 0;
    const stats = sl ? dtpStats(F, sl) : [];
    const others = stats.filter((r) => !sl || r.payer_id !== sl.payer_id);
    const fyDays = daysBetween(F.meta.fy_start, F.asOf) + 1;
    const prow = sl ? (F.D.payers || []).find((p) => p.payer_id === sl.payer_id) : null;
    const perDay = prow ? prow.net_revenue / Math.max(1, fyDays) : 0;
    const delay = sl ? sl.recent_days - sl.baseline_days : 0;
    const dtpWeeks = Array.from(new Set(((F.M.drift || {}).dtp || []).map((r) => r.week))).sort();
    const lagWeeks = dtpWeeks.length ? Math.round(daysBetween(dtpWeeks[dtpWeeks.length - 1], F.asOf) / 7) : null;
    const slowName = sl ? R().payerName(sl.payer_id) : "";
    inner.innerHTML = `
      ${R().moreInfo("intMoreWarn", "How the early warnings work", [
        { label: "What it is", html: "A test that watches denial rates and payment speed for every payer and patient class, service line and hospital, and flags a change in the week it becomes statistically clear. Monthly reports show the same change only after the month closes." },
        { label: "The weekly test", html: "Each week the denials of the last 5 weeks in one category are compared with the 26 weeks before them. The test fires when the recent rate is more than 5 standard errors above the baseline (a binomial z-score), at least 1.7 times the baseline, at least one percentage point higher and backed by 20 or more denials. It is replayed for every past week, so each alert carries the first date it would have fired." },
        { label: "The monthly report date", html: "A monthly denial report shows a change in the first full month after it starts and is published around the 15th of the following month. The lead time is the number of days between the alert and that publication date. The start of the change is estimated from the weekly series: the split that best fits a lower rate followed by a higher one." },
        { label: "Days to pay", html: `The median days from submission to payment for claims paid without a denial, by submission week. A payer is flagged when its last five weeks run 6 or more days slower than the 21 weeks before. Recent weeks are still being paid, so the test reads claims submitted about ${lagWeeks || 5} weeks earlier.` },
      ])}
      <div class="bento">
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f1} · Denial-rate alerts, replayed week by week`,
          title: top ? `${alertPhrase(top)} went from ${pct(top.baseline_rate)} to ${pct(top.recent_rate)} of claims, and the test fired ${top.lead_days} days before the monthly report` : "No denial-rate alerts are open",
          sub: "Weekly denial rate in the alert's category over the last 52 weeks. Shaded: after the rate stepped up. Right-click a row to ask Copilot about it.",
          legend: [{ label: "Weekly rate", cls: "line ink" }, { label: "Baseline", cls: "target" }, { label: "Test fired", color: "var(--accent)" }, { label: "Monthly report", cls: "int-sw-report-line" }],
          chart: "int-ledger" })}
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f2} · From the change to the alert to the monthly report`,
          title: det.length ? `The test fired ${Math.round(avg(det))} days after denials began rising, on average, and ${F.avgLead} days before the monthly report` : "When each alert fired",
          sub: "Denials began rising: the week the rate stepped up, estimated from the weekly series. Orange: the days gained over the monthly report.",
          legend: [{ label: "Denials began rising", cls: "int-sw-onset" }, { label: "Test fired", color: "var(--accent)" }, { label: "Monthly report", cls: "int-sw-report" }],
          chart: "int-leadtl" })}
        ${sl ? R().fig({ cls: "span-7", eyebrow: `Fig ${f3} · Median days from submission to payment, clean claims`,
          title: `${slowName} now takes ${num(sl.recent_days)} days to pay a clean claim, the median of the last five weeks, up from ${num(sl.baseline_days)}${perDay ? `; about ${usd(perDay * delay)} of cash arrives later` : sl.first_detected ? `; the test fired on ${fdate(sl.first_detected)}` : ""}`,
          sub: `Median by submission week; grey lines are the other payers one by one. Claims submitted in the last ${lagWeeks || 5} weeks are still being paid, so they are left out.`,
          chart: "int-dtp",
          note: perDay ? `At ${usd(perDay)} of ${esc(R().payerShort(sl.payer_id))} net revenue a day this fiscal year, ${num(delay)} extra days hold back about <b>${usd(perDay * delay)}</b> of cash. The cash forecast in 13-week cash forecast already carries the slower payment.` : "" }) : ""}
        ${sl ? R().fig({ cls: "span-5", eyebrow: `Fig ${f4} · Days to pay before the shift and in the last five weeks`,
          title: others.length ? `${R().payerShort(sl.payer_id)} moved ${signed(sl.recent_days - sl.baseline_days, 0)} days; the other payers moved ${signed(d3.min(others, (r) => r.delta), 0)} to ${signed(d3.max(others, (r) => r.delta), 0)}` : "Days to pay by payer",
          sub: "Median days from submission to payment, the 21 weeks before against the last five.",
          legend: [{ label: "Before", cls: "int-sw-onset" }, { label: "Last five weeks", cls: "ink" }],
          chart: "int-dtp-db" }) : ""}
      </div>`;

    const led = chartEl(inner, "int-ledger");
    const tlRows = A.map((a) => ({ label: a.label, category: a.category, onset: a.onset, fired: a.first_detected, report: a.monthly_report_date, lead: a.lead_days }));
    const tlEl = chartEl(inner, "int-leadtl");
    const hiliteTl = (i, on) => { const r = tlEl.querySelector(`.int-tl-row[data-i="${i}"]`); if (r) r.classList.toggle("on", on); };
    const hiliteLed = (i, on) => { const r = led.querySelector(`.int-led-row[data-i="${i}"]`); if (r) r.classList.toggle("on", on); };
    if (A.length) {
      led.innerHTML = `<div class="int-ledger">
        <div class="int-led-head"><span>Where and what</span><span>Weekly denial rate, last 52 weeks</span><span class="num">Baseline to recent</span><span class="num">Above baseline</span><span>Test fired</span><span class="num">Days ahead</span></div>
        ${A.map((a, i) => `<div class="int-led-row" data-i="${i}">
          <div class="int-led-name"><b><span class="int-n">${i + 1}</span>${esc(a.label)}</b><span>${esc(a.category)}</span><span>${esc(SLICE[a.slice] || a.slice)}</span></div>
          <div class="int-led-spark"></div>
          <div class="num"><b>${pct(a.baseline_rate)} → ${pct(a.recent_rate)}</b><span>${num(a.ratio, 1)}× the baseline</span></div>
          <div class="num"><b>${usd(a.excess_denied)}</b><span>of ${usd(a.denied_since)} denied</span></div>
          <div><b>${fdate(a.first_detected)}</b><span>Report ${fdate(a.monthly_report_date)}</span></div>
          <div class="num int-led-lead"><b>${num(a.lead_days)}</b><span>days</span></div>
        </div>`).join("")}
      </div>`;
      led.querySelectorAll(".int-led-row").forEach((row) => {
        const i = +row.dataset.i, a = A[i];
        alertSpark(row.querySelector(".int-led-spark"), a);
        ask(row, "Early warning", `${a.label} · ${a.category}`, `${pct(a.baseline_rate)} to ${pct(a.recent_rate)} · fired ${fdate(a.first_detected)}`, alertContext(a), alertPrompts(a));
        row.addEventListener("mouseenter", () => hiliteTl(i, true));
        row.addEventListener("mouseleave", () => hiliteTl(i, false));
      });
    } else {
      led.innerHTML = `<p class="fig-note">No slice has a denial rate above its baseline by the test's margins.</p>`;
    }
    askFig(inner, "int-ledger", "Early warnings on denial rates", `${count(A.length, "alert")}, ${usd(excess)} above baseline`,
      `Denial-rate alerts: ${A.map((a) => `${a.label} (${lc(a.category)}) ${pct(a.baseline_rate)} to ${pct(a.recent_rate)}, fired ${fdate(a.first_detected)}, ${a.lead_days} days before the monthly report, ${usd(a.excess_denied)} above baseline`).join("; ") || "none"}.`,
      ["Which of these shifts should we raise with the payer first?", "What do the claims behind the largest shift have in common?", "How many false alarms does the weekly test raise?"]);
    leadTimeline(tlEl, tlRows, F.asOf, hiliteLed);
    askFig(inner, "int-leadtl", "Early warning lead times", `${F.avgLead} days ahead on average`,
      `For each alert: ${A.map((a) => `${a.label} (${lc(a.category)}): denials began rising around the week ending ${a.onset ? fdate(a.onset) : "unknown"}, the weekly test fired ${fdate(a.first_detected)}, the monthly report would show it ${fdate(a.monthly_report_date)} (${a.lead_days} days later)`).join("; ")}.`,
      ["Why does the weekly test fire weeks before the monthly report?", "Could the test fire even earlier, and what would that cost in false alarms?", "Which alert was caught fastest after the change began?"]);
    if (sl) {
      dtpChart(chartEl(inner, "int-dtp"), F, sl);
      askFig(inner, "int-dtp", `${slowName} days to pay`, `${num(sl.baseline_days)} to ${num(sl.recent_days)} days`,
        `${slowName} median days from submission to payment for clean claims rose from ${num(sl.baseline_days)} to ${num(sl.recent_days)}; the days-to-pay test fired on ${fdate(sl.first_detected)}. At ${usd(perDay)} of net revenue a day, the delay holds back about ${usd(perDay * delay)} of cash.`,
        [`Which ${slowName} claims are past ${num(sl.baseline_days)} days without payment?`, `What should we raise with ${slowName}'s provider representative?`, "How much does the slowdown change the 13-week cash forecast?"]);
      const hot = new Set(F.slow.map((s) => s.payer_id));
      dtpDumbbell(chartEl(inner, "int-dtp-db"), stats, hot);
      askFig(inner, "int-dtp-db", "Days to pay by payer, before and now", `${stats.length} payers`,
        `Median days to pay before the shift and in the last five weeks: ${stats.map((r) => `${R().payerShort(r.payer_id)} ${num(r.base, 1)} to ${num(r.rec, 1)}`).join("; ")}.`,
        ["Which payers are slowest to pay, and is it getting worse?", "Which payers pay inside their prompt-pay terms?", `Show ${slowName}'s payment speed by claim type.`]);
    }
  }

  // ---- 02 Denial prevention ----------------------------------------------------------------------------------------
  function riskHist(el, dist, metric) {
    if (!dist.length) { el.innerHTML = `<p class="fig-note">No scores.</p>`; return; }
    const W = widthOf(el), H = 270, m = { t: 34, r: 12, b: 38, l: 56 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const stages = d3.rollups(dist, (v) => sum(v, (r) => r.n), (r) => r.stage).sort((p, q) => q[1] - p[1]).map((d) => d[0]);
    const bins = d3.range(20).map((i) => +(i * 0.05).toFixed(2));
    const look = new Map(dist.map((r) => [`${(+r.b).toFixed(2)}|${r.stage}`, r]));
    const rows = bins.map((b) => {
      const o = { b };
      stages.forEach((s) => { const r = look.get(`${b.toFixed(2)}|${s}`); o[s] = r ? r[metric] : 0; o[`${s}|n`] = r ? r.n : 0; o[`${s}|amt`] = r ? r.amt : 0; });
      return o;
    });
    const x = d3.scaleBand().domain(bins).range([0, w]).paddingInner(0.14).paddingOuter(0.05);
    const y = d3.scaleLinear().domain([0, (d3.max(rows, (r) => sum(stages, (s) => r[s])) || 1) * 1.06]).nice().range([h, 0]);
    gridY(g, y, w, metric === "amt" ? axisUsd : axisNum);
    const hiOn = (b) => b >= RISK_LINE - 1e-9;
    d3.stack().keys(stages)(rows).forEach((layer, li) => {
      g.append("g").selectAll("rect").data(layer).join("rect")
        .attr("x", (d) => x(d.data.b)).attr("width", x.bandwidth()).attr("y", (d) => y(d[1])).attr("height", (d) => Math.max(0, y(d[0]) - y(d[1])))
        .attr("fill", (d) => (hiOn(d.data.b) ? css("--accent") : css("--text")))
        .attr("fill-opacity", (d) => (hiOn(d.data.b) ? (li === 0 ? 0.95 : 0.45) : li === 0 ? 0.62 : 0.26));
    });
    const xt = x(RISK_LINE) - (x.step() * x.paddingInner()) / 2;
    const hiRows = rows.filter((r) => hiOn(r.b));
    const hiN = sum(hiRows, (r) => sum(stages, (s) => r[`${s}|n`])), hiAmt = sum(hiRows, (r) => sum(stages, (s) => r[`${s}|amt`]));
    g.append("line").attr("x1", xt).attr("x2", xt).attr("y1", -18).attr("y2", h).attr("stroke", css("--accent")).attr("stroke-dasharray", "3,3");
    g.append("text").attr("x", xt + 6).attr("y", -22).attr("fill", css("--accent")).attr("font-size", 12).attr("font-weight", 600)
      .text(`${pct(RISK_LINE, 0)} and over: ${num(hiN)} claims, ${usd(hiAmt)} at risk`);
    g.append("g").selectAll("text").data(bins.filter((b, i) => i % 2 === 0)).join("text").attr("x", (b) => x(b) - (x.step() * x.paddingInner()) / 2).attr("y", h + 15)
      .attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", 12).text((b) => `${Math.round(b * 100)}%`);
    g.append("text").attr("x", w).attr("y", h + 32).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", 12).text("Predicted denial risk");
    g.append("g").selectAll("rect").data(rows).join("rect").attr("x", (d) => x(d.b) - (x.step() * x.paddingInner()) / 2).attr("width", x.step()).attr("y", 0).attr("height", h).attr("fill", "transparent")
      .on("mousemove", (ev, d) => tip(ev, ttHead(`Risk ${Math.round(d.b * 100)}% to ${Math.round(d.b * 100 + 5)}%`) +
        stages.map((s) => ttRow(s, `${num(d[`${s}|n`])} claims, ${usd(d[`${s}|amt`])}`)).join("")))
      .on("mouseleave", untip);
  }

  const STAGE_SHORT = { "Submitted, awaiting payer": "Awaiting payer", "Not yet billed": "Not yet billed" };
  function riskRow(r, acc) {
    const code = r.drg ? `DRG ${r.drg}` : r.proc_code ? `CPT ${r.proc_code}` : "";
    const svc = acc && acc.svc ? String(acc.svc) : "";
    const desc = r.drg ? svc.replace(/^DRG \S+\s*/, "") : svc.replace(/^[0-9A-Z]{4,5}\s+/, "");
    return `<tr class="clickable" data-id="${esc(r.account_id)}">
      <td class="num int-nowrap int-atrisk"><b>${usd(r.at_risk_amt)}</b><span class="wl-sub">of ${usd(r.expected_allowed)}</span></td>
      <td><b>${esc(r.patient_name)}</b>${r.chart_linked ? ` <span class="badge-linked">Epic chart</span>` : ""}<span class="wl-sub mono">${esc(r.account_id)}</span></td>
      <td class="int-fix">${r.fix ? `${esc(r.fix)}<span class="wl-sub int-nowrap">${pct(r.denial_risk, 0)} → <b class="int-good">${pct(r.risk_after_fix, 0)}</b></span>` : `<span class="int-muted">Review the claim</span>`}</td>
      <td class="num int-nowrap"><span class="int-risk"><i style="width:${Math.round(r.denial_risk * 100)}%"></i></span>${pct(r.denial_risk, 0)}<span class="wl-sub">${esc(STAGE_SHORT[r.stage] || r.stage)}</span></td>
      <td class="int-cat int-c-cat">${r.likely_category ? esc(r.likely_category) : `<span class="int-muted">No single category</span>`}</td>
      <td>${esc(facShort(r.facility_code))}<span class="wl-sub">${esc(R().payerShort(r.payer_id))} · ${esc(r.patient_class)}</span></td>
      <td class="int-c-svc">${esc(code)}<span class="wl-sub int-trunc" title="${esc(desc)}">${esc(desc)}</span></td>
    </tr>`;
  }

  function riskTable(box, F) {
    const top = (F.den.top || []).slice();
    const filters = [
      { id: "all", label: "All", f: () => true },
      { id: "fix", label: "With a tested fix", f: (r) => !!r.fix },
      { id: "unbilled", label: "Not yet billed", f: (r) => r.stage === "Not yet billed" },
      { id: "flight", label: "Submitted, awaiting payer", f: (r) => r.stage !== "Not yet billed" },
    ];
    const draw = () => {
      const accts = R().accounts();
      const flt = filters.find((x) => x.id === S.riskFilter) || filters[0];
      const rows = top.filter(flt.f), shown = rows.slice(0, S.riskRows);
      const shownLine = `${num(shown.length)} shown, ${usd(sum(shown, (r) => r.at_risk_amt))} at risk · ${usd(sum(rows, (r) => r.at_risk_amt))} across all ${num(rows.length)}`;
      box.innerHTML = `<div class="chips-row int-chips" role="group" aria-label="Filter the claims">${filters.map((x) => `<button type="button" class="chip-btn${x.id === flt.id ? " on" : ""}" data-f="${x.id}" aria-pressed="${x.id === flt.id}">${esc(x.label)} <span class="int-chip-n">${num(top.filter(x.f).length)}</span></button>`).join("")}</div>
        <div class="int-more int-more-top"><span>${shownLine}</span></div>
        <div class="table-wrap int-wl-wrap"><table class="wl int-wl">
          <thead><tr><th class="num">At risk</th><th>Patient and account</th><th>Tested fix, modeled risk after</th><th class="num">Denial risk, stage</th><th class="int-c-cat">Likely denial</th><th>Hospital and payer</th><th class="int-c-svc">Service</th></tr></thead>
          <tbody>${shown.map((r) => riskRow(r, accts[String(r.account_id)])).join("")}</tbody>
        </table></div>
        <div class="int-more">${rows.length > shown.length ? `<button type="button" class="btn" data-more>Show ${num(Math.min(20, rows.length - shown.length))} more claims</button>` : ""}<span>${shownLine}</span></div>`;
      box.querySelectorAll("[data-f]").forEach((b) => b.addEventListener("click", () => { S.riskFilter = b.dataset.f; S.riskRows = 10; draw(); }));
      const more = box.querySelector("[data-more]");
      if (more) more.addEventListener("click", () => { S.riskRows += 20; draw(); });
      box.querySelectorAll("tbody tr").forEach((tr) => {
        const r = top.find((q) => String(q.account_id) === tr.dataset.id);
        if (!r) return;
        onActivate(tr, () => openAccount(r.account_id, { patient_name: r.patient_name, service: r.drg ? `DRG ${r.drg}` : r.proc_code, service_desc: "", payer: R().payerName(r.payer_id), service_date: F.asOf, reason: `Denial risk ${pct(r.denial_risk, 0)}`, queue: r.stage }));
        ask(tr, "Claim", `${r.patient_name} · account ${r.account_id}`, `${pct(r.denial_risk, 0)} denial risk · ${usd(r.at_risk_amt)} at risk`,
          `Claim on account ${r.account_id} (${r.patient_name}, ${R().facName(r.facility_code)}, ${r.patient_class}, ${R().payerName(r.payer_id)}, ${r.drg ? `DRG ${r.drg}` : `CPT ${r.proc_code}`}), ${lc(r.stage)}. Denial risk ${pct(r.denial_risk, 1)}${r.likely_category ? `, most likely ${lc(r.likely_category)}` : ""}; expected payment ${usd(r.expected_allowed)}, ${usd(r.at_risk_amt)} at risk.${r.fix ? ` Tested fix: ${lc(r.fix)}, which brings the risk to ${pct(r.risk_after_fix, 1)}.` : " No tested fix applies."}`,
          [`Why does the model score this claim at ${pct(r.denial_risk, 0)}?`, r.fix ? `What exactly has to happen to ${lc(r.fix)} on this claim, and who does it?` : "What should a biller check on this claim before the payer answers?",
            `Which other ${R().payerShort(r.payer_id)} claims share this issue?`]);
      });
    };
    draw();
  }

  function cardTable(rows) {
    return `<table class="int-card"><tbody>${rows.filter((r) => r[1] != null && r[1] !== "").map((r) => `<tr><th>${esc(r[0])}</th><td>${r[1]}</td></tr>`).join("")}</tbody></table>`;
  }

  function calibChart(el, cal) {
    if (!cal.length) { el.innerHTML = `<p class="fig-note">No calibration data.</p>`; return; }
    const W = widthOf(el), H = 330, m = { t: 26, r: 12, b: 44, l: 50 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleBand().domain(cal.map((r, i) => i)).range([0, w]).padding(0.28);
    const y = d3.scaleLinear().domain([0, d3.max(cal, (r) => Math.max(r.pred, r.obs)) * 1.12]).nice().range([h, 0]);
    gridY(g, y, w, axisPct);
    cal.forEach((r, i) => {
      const x0 = x(i), bw = x.bandwidth(), last = i === cal.length - 1;
      g.append("rect").attr("x", x0).attr("width", bw).attr("y", y(r.obs)).attr("height", Math.max(0.5, h - y(r.obs))).attr("rx", 1.5)
        .attr("fill", last ? css("--accent") : css("--text")).attr("fill-opacity", last ? 0.92 : 0.72);
      g.append("line").attr("x1", x0 - 4).attr("x2", x0 + bw + 4).attr("y1", y(r.pred)).attr("y2", y(r.pred)).attr("stroke", css("--good")).attr("stroke-width", 2.4);
      halo(g.append("text").attr("x", x0 + bw / 2).attr("y", Math.min(y(r.obs), y(r.pred)) - 7).attr("text-anchor", "middle").attr("fill", last ? css("--accent") : css("--text-2"))
        .attr("font-size", 12).attr("font-weight", last ? 600 : 400).text(pct(r.obs, r.obs < 0.1 ? 1 : 0)));
      g.append("text").attr("x", x0 + bw / 2).attr("y", h + 15).attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", 12).text(i + 1);
      g.append("rect").attr("x", x0 - (x.step() * x.paddingInner()) / 2).attr("width", x.step()).attr("y", 0).attr("height", h).attr("fill", "transparent")
        .on("mousemove", (ev) => tip(ev, ttHead(`Tenth ${i + 1} of ${cal.length} by predicted risk`) + ttRow("Claims", num(r.n)) + ttRow("Predicted denial rate", pct(r.pred), css("--good")) +
          ttRow("Observed", pct(r.obs), css("--text")) + ttRow("Gap", `${signed((r.obs - r.pred) * 100)} points`)))
        .on("mouseleave", untip);
    });
    g.append("text").attr("x", w).attr("y", h + 34).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", 12).text("Tenths of validation claims, lowest predicted risk to highest");
  }

  function liftChart(el, lift) {
    const P = [{ pct: 0, captured: 0 }].concat((lift || []).slice().sort((p, q) => p.pct - q.pct));
    if (P.length < 3) { el.innerHTML = `<p class="fig-note">No lift data.</p>`; return; }
    const W = widthOf(el), H = 280, m = { t: 24, r: 18, b: 42, l: 50 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleLinear().domain([0, 100]).range([0, w]), y = d3.scaleLinear().domain([0, 1]).range([h, 0]);
    gridY(g, y, w, axisPct, 4);
    [0, 20, 40, 60, 80, 100].forEach((t) => g.append("text").attr("x", x(t)).attr("y", h + 15).attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", 12).text(`${t}%`));
    g.append("path").datum(P).attr("fill", css("--text")).attr("fill-opacity", 0.06)
      .attr("d", d3.area().x((d) => x(d.pct)).y0((d) => y(d.pct / 100)).y1((d) => y(d.captured)).curve(d3.curveMonotoneX));
    g.append("line").attr("x1", x(0)).attr("y1", y(0)).attr("x2", x(100)).attr("y2", y(1)).attr("stroke", css("--text-2")).attr("stroke-dasharray", "4,3");
    g.append("text").attr("x", x(66)).attr("y", y(0.66) + 16).attr("fill", css("--muted")).attr("font-size", 12).attr("transform", `rotate(${(-Math.atan2(h, w) * 180) / Math.PI} ${x(66)} ${y(0.66) + 16})`).text("Random order");
    g.append("path").datum(P).attr("fill", "none").attr("stroke", css("--text")).attr("stroke-width", 2).attr("d", d3.line().x((d) => x(d.pct)).y((d) => y(d.captured)).curve(d3.curveMonotoneX));
    P.slice(1).forEach((p) => {
      const hot = p.pct === 10;
      g.append("circle").attr("cx", x(p.pct)).attr("cy", y(p.captured)).attr("r", hot ? 5.2 : 3).attr("fill", hot ? css("--accent") : css("--text"));
      g.append("circle").attr("cx", x(p.pct)).attr("cy", y(p.captured)).attr("r", 10).attr("fill", "transparent")
        .on("mousemove", (ev) => tip(ev, ttHead(`Riskiest ${p.pct}% of claims`) + ttRow("Share of denials caught", pct(p.captured)) + ttRow("Random order would catch", `${p.pct}%`) + ttRow("Lift", `${num(p.captured / (p.pct / 100), 1)}×`)))
        .on("mouseleave", untip);
    });
    const p10 = P.find((p) => p.pct === 10);
    if (p10) g.append("text").attr("x", x(10) + 10).attr("y", y(p10.captured) + 16).attr("fill", css("--accent")).attr("font-size", 12).attr("font-weight", 600).text(`Riskiest 10%: ${pct(p10.captured, 0)} of denials`);
    g.append("text").attr("x", w).attr("y", h + 33).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", 12).text("Share of claims worked, riskiest first");
  }

  function chPrevent(F) {
    const c = F.card, den = F.den, top = den.top || [];
    const trainWin = isoText(String(c.train_window || "").replace(/^Claims submitted /, ""));
    const valWin = isoText(String(c.validation_window || "").replace(/^Claims submitted /, ""));
    const inner = R().chapter({
      view: VIEW, id: "int-prevent", num: "02", short: "Denial prevention",
      title: `${num(F.n35)} claims not yet denied carry a denial risk of ${pct(RISK_LINE, 0)} or more, ${usd(F.amt35)} of expected payment; the riskiest tenth of claims holds ${pct(c.top_decile_capture, 0)} of denials`,
      desc: `A gradient-boosted model scores every unbilled and in-flight claim on ${c.features || "the"} facts known before the payer answers. It names the likely denial category and scores the claim again with the fix applied, so staff start with the claims that can still be saved.`,
    });
    const f5 = nextFig(), f6 = nextFig(), f7 = nextFig(), f8 = nextFig(), f9 = nextFig(), f10 = nextFig(), f11 = nextFig(), f12 = nextFig();
    const byFix = (den.by_fix || []).slice().sort((p, q) => q.amt - p.amt);
    const fixable = byFix.filter((r) => r.fix);
    const fixShare = F.amt35 ? sum(fixable, (r) => r.amt) / F.amt35 : 0;
    const topFix = fixable[0];
    const fstat = {};
    top.forEach((r) => { const k = r.fix || ""; const s = (fstat[k] = fstat[k] || { n: 0, before: 0, after: 0 }); s.n += 1; s.before += r.denial_risk; s.after += r.risk_after_fix; });
    const topFixN = top.filter((r) => r.fix).length;
    const topAfter = topFixN ? sum(top.filter((r) => r.fix), (r) => r.risk_after_fix) / topFixN : null;
    const topBefore = topFixN ? sum(top.filter((r) => r.fix), (r) => r.denial_risk) / topFixN : null;
    const cal = den.calibration || [];
    const maxGap = d3.max(cal, (r) => Math.abs(r.pred - r.obs)) || 0;
    const lift = den.lift || [];
    const capAt = (p) => (lift.find((r) => r.pct === p) || {}).captured;
    const imp = (den.importance || []).slice().sort((p, q) => q.importance - p.importance);
    const wk = den.weekly || [];
    const mae = avg(wk, (r) => Math.abs(r.obs - r.pred));
    const worst = wk.length ? wk.reduce((p, q) => (q.obs - q.pred > p.obs - p.pred ? q : p)) : null;
    const inWin = wk.length ? F.A.filter((a) => a.first_detected >= addDays(wk[0].week, -6) && a.first_detected <= wk[wk.length - 1].week) : [];
    const fixRows = byFix.map((r) => {
      const st = fstat[r.fix || ""];
      return { label: r.fix || "Review the claim (no tested fix)", value: r.amt, highlight: r === topFix, color: r.fix ? null : css("--neutral"), opacity: r.fix ? null : 1,
        sub: `${num(r.n)} claims`, sub2: r.fix && st ? `Modeled risk ${pct(st.before / st.n, 0)} → ${pct(st.after / st.n, 0)}` : "",
        tip: ttHead(esc(r.fix || "No tested fix")) + ttRow("Claims at 35% or more", num(r.n)) + ttRow("Dollars at risk", usd(r.amt)) +
          (r.fix && st ? ttRow(`Average risk in the work list (${st.n})`, `${pct(st.before / st.n, 0)} → ${pct(st.after / st.n, 0)}`) : "") };
    });
    const cardRows = [
      ["Model", esc(c.name)], ["Algorithm", esc(c.algorithm)], ["Predicts", esc(c.target)],
      ["Features", c.features ? `${num(c.features)}, all known before the payer answers` : ""],
      ["Training", `${num(c.train_rows)} claims submitted ${esc(trainWin)}`], ["Validation", `${num(c.validation_rows)} claims submitted ${esc(valWin)}`],
      ["AUC", c.auc != null ? `<b>${Number(c.auc).toFixed(3)}</b>` : ""], ["Average precision", c.average_precision != null ? `${Number(c.average_precision).toFixed(3)} against a base rate of ${pct(c.base_rate, 1)}` : ""],
      ["Brier score", c.brier != null ? Number(c.brier).toFixed(4) : ""],
      ["Riskiest tenth", c.top_decile_capture != null ? `${pct(c.top_decile_capture, 1)} of all denials; ${pct(c.top_decile_precision, 1)} of these claims were denied` : ""],
      ["Scored today", c.scored != null ? `${num(c.scored)} claims: ${num(c.scored_unbilled)} unbilled, ${num(c.scored_in_flight)} in flight` : ""],
      ["Fixes tested on", (c.fix_counts || []).map((p) => `${esc(lc(p[0]))} (${num(p[1])})`).join(", ")],
    ];
    const metricChips = `<div class="chips-row int-chips" role="group" aria-label="Measure">${[["amt", "Dollars at risk"], ["n", "Claims"]].map(([k, l]) => `<button type="button" class="chip-btn${S.riskMetric === k ? " on" : ""}" data-metric="${k}" aria-pressed="${S.riskMetric === k}">${l}</button>`).join("")}</div>`;
    inner.innerHTML = `
      ${R().moreInfo("intMorePrevent", "How the denial model works", [
        { label: "What it predicts", html: `The chance that a claim is denied in full or in part on first adjudication, for claims not yet billed and claims the payer has not answered. Dollars at risk are the risk times the claim's expected payment.` },
        { label: "What it knows", html: `${num(c.features)} facts known before the payer answers: payer, plan, patient class, hospital, service line, procedure and DRG, authorization status, eligibility and registration errors, claim edits and overrides, coding and charge lag, charges, and the payer's own denial rate over the previous 28 days.` },
        { label: "How it is checked", html: `The split is by time: trained on claims submitted ${esc(trainWin)} and checked on claims submitted ${esc(valWin)}, which it never saw. AUC is the chance a denied claim scores above a paid one; calibration compares predicted with observed rates; lift shows how many denials the riskiest claims hold.` },
        { label: "The tested fix", html: "For a claim with a missing or denied authorization, unverified eligibility, a registration error or an overridden edit, the model scores the claim again as if that issue were fixed. The drop in risk is what the fix is worth, and the risk after the fix is what remains." },
      ])}
      <div class="bento">
        ${R().fig({ cls: "span-7", eyebrow: `Fig ${f5} · Unbilled and in-flight claims by predicted denial risk`,
          title: `Claims at ${pct(RISK_LINE, 0)} risk or more are ${pct(F.distN ? F.n35 / F.distN : 0, 1)} of the claims scored and ${pct(F.distAmt ? F.amt35 / F.distAmt : 0, 0)} of the dollars at risk`,
          sub: "Dollars at risk are the denial risk times the expected payment. Switch to claim counts with the buttons.",
          legend: [{ label: "Submitted, awaiting payer", cls: "int-sw-solid" }, { label: "Not yet billed", cls: "int-sw-light" }],
          more: metricChips, chart: "int-riskhist" })}
        ${R().fig({ cls: "span-5", eyebrow: `Fig ${f6} · Claims at ${pct(RISK_LINE, 0)} risk or more, by the fix the model tested`,
          title: topFix ? `${pct(fixShare, 0)} of the high-risk dollars have a fix the model can test, led by ${FIX_NOUN[topFix.fix] || `“${lc(topFix.fix)}”`} at ${usd(topFix.amt)}` : "High-risk claims by fix",
          sub: "Bars: dollars at risk. Under each bar: the model's average risk before and after the fix for the claims in the work list below.",
          chart: "int-fixbars" })}
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f7} · Work list: the claims with the most dollars at risk`,
          title: `${num(top.length)} claims with the most dollars at risk${topFixN ? `; ${num(topFixN)} have a tested fix that takes their risk from ${pct(topBefore, 0)} to ${pct(topAfter, 0)} on average` : ""}`,
          sub: "Ranked by dollars at risk across all risk levels. Click a row to open the account; right-click to ask Copilot about the claim.", chart: "int-risktable" })}
        <div class="int-subhead span-12"><h4>How well the model works</h4><p>Trained on ${num(c.train_rows)} claims submitted ${esc(trainWin)} and checked on ${num(c.validation_rows)} claims submitted ${esc(valWin)}, which it never saw.</p></div>
        ${R().fig({ cls: "span-5", eyebrow: `Fig ${f8} · Model card`, title: `Validation AUC ${c.auc != null ? Number(c.auc).toFixed(2) : "—"}, Brier score ${c.brier != null ? Number(c.brier).toFixed(3) : "—"}`, chart: "int-card" })}
        ${R().fig({ cls: "span-7", eyebrow: `Fig ${f9} · Calibration on the validation claims`,
          title: `Predicted and observed denial rates agree within ${points(maxGap)} in every tenth of claims`,
          sub: `Validation claims sorted into tenths by predicted risk. Bars: the share denied; blue ticks: the share the model predicted. The riskiest tenth was denied ${pct((cal[cal.length - 1] || {}).obs, 0)} of the time, the safest ${pct((cal[0] || {}).obs, 1)}.`,
          legend: [{ label: "Observed", cls: "int-sw-solid" }, { label: "Predicted", cls: "int-sw-good-line" }], chart: "int-calib" })}
        ${R().fig({ cls: "span-6", eyebrow: `Fig ${f10} · Share of denials caught, working the riskiest claims first`,
          title: capAt(10) != null ? `The riskiest 10% of claims hold ${pct(capAt(10), 0)} of denials${capAt(30) != null ? `, and the riskiest 30% hold ${pct(capAt(30), 0)}` : ""}` : "Lift",
          sub: "Claims sorted by predicted risk, highest first. The dashed line is what a random order would catch.", chart: "int-lift" })}
        ${R().fig({ cls: "span-6", eyebrow: `Fig ${f11} · What moves the score (permutation importance)`,
          title: imp.length > 1 ? `${imp[0].label} and the ${lc(imp[1].label)} carry most of the signal` : "Feature importance",
          sub: "Drop in validation AUC when a feature's values are shuffled. The payer's 28-day denial rates (orange) link the model to the early warnings: when a payer shifts, scores rise with it.",
          chart: "int-imp" })}
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f12} · Predicted and observed denial rate by submission week, validation window`,
          title: wk.length ? (worst && worst.obs - worst.pred > 0.01 ? `Denials ran ${points(worst.obs - worst.pred)} above the forecast in the week ending ${fdate(worst.week)}` : `Week by week the model was within ${points(mae)} of the observed rate on average`) : "Weekly validation",
          sub: inWin.length ? `Within ${points(mae)} a week on average. Orange lines: early warnings that fired in the same weeks (${esc(inWin.map((a) => a.label).join("; "))}); a shift raises observed denials first and reaches the scores within weeks.` : `Within ${points(mae)} a week on average, by submission week.`,
          chart: "int-weekly" })}
      </div>`;

    const drawHist = () => riskHist(chartEl(inner, "int-riskhist"), F.dist, S.riskMetric);
    drawHist();
    inner.querySelectorAll("[data-metric]").forEach((b) => b.addEventListener("click", () => {
      S.riskMetric = b.dataset.metric;
      inner.querySelectorAll("[data-metric]").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", String(x === b)); });
      drawHist();
    }));
    askFig(inner, "int-riskhist", "Denial risk distribution", `${num(F.n35)} claims at ${pct(RISK_LINE, 0)}+`,
      `Of ${num(F.distN)} unbilled and in-flight claims scored (${usd(F.distAmt)} at risk in all), ${num(F.n35)} have a denial risk of ${pct(RISK_LINE, 0)} or more, ${usd(F.amt35)} at risk.`,
      ["Which payers and services make up the high-risk claims?", "How many high-risk claims are still unbilled, and can they be fixed before they go out?", "What is the expected denial count this month from these scores?"]);
    hbars(chartEl(inner, "int-fixbars"), fixRows, { labelWidth: 170, right: 150, rowHeight: 54, valueLabel: "Dollars at risk" });
    askFig(inner, "int-fixbars", "High-risk claims by tested fix", `${pct(fixShare, 0)} fixable`,
      `Claims at ${pct(RISK_LINE, 0)} or more by tested fix: ${byFix.map((r) => `${r.fix || "no tested fix"} ${num(r.n)} claims, ${usd(r.amt)}`).join("; ")}.`,
      [topFix ? `Which claims need "${lc(topFix.fix)}" first, and who works them?` : "", "How much would the fixes save if we did them all this week?", "What should we do with the high-risk claims that have no tested fix?"]);
    riskTable(chartEl(inner, "int-risktable"), F);
    askFig(inner, "int-risktable", "Claims with the most dollars at risk", `${num(top.length)} claims`,
      `Work list of ${num(top.length)} unbilled and in-flight claims with the most dollars at risk, ${usd(sum(top, (r) => r.at_risk_amt))} in all; ${num(topFixN)} have a tested fix.`,
      ["Which of these claims should go first today?", "Group these claims by the team that has to act.", "Which of these payers are under an early warning?"]);
    chartEl(inner, "int-card").innerHTML = cardTable(cardRows);
    askFig(inner, "int-card", "Denial model card", `AUC ${c.auc}`, `Model card: ${c.name}; ${c.algorithm}; target ${c.target}; ${c.train_window}, ${num(c.train_rows)} rows; ${c.validation_window}, ${num(c.validation_rows)} rows; AUC ${c.auc}, average precision ${c.average_precision}, Brier ${c.brier}, base rate ${pct(c.base_rate, 1)}.`,
      ["Is this model good enough to act on, and where is it weakest?", "How often should it be retrained?", "What would make it better?"]);
    calibChart(chartEl(inner, "int-calib"), cal);
    askFig(inner, "int-calib", "Calibration", `within ${points(maxGap)}`, `Calibration by tenth of predicted risk: ${cal.map((r, i) => `${i + 1}: predicted ${pct(r.pred, 1)}, observed ${pct(r.obs, 1)}`).join("; ")}.`,
      ["What does calibration mean for how we use the scores?", "Where does the model over- or under-predict?", "Would the scores still be calibrated after a payer shift?"]);
    liftChart(chartEl(inner, "int-lift"), lift);
    askFig(inner, "int-lift", "Lift", `${pct(capAt(10), 0)} of denials in the riskiest 10%`, `Cumulative share of denials caught when working claims riskiest first: ${lift.map((r) => `${r.pct}% of claims, ${pct(r.captured, 0)} of denials`).join("; ")}.`,
      ["How many claims a day should the team review to catch most denials?", "What is the return on reviewing the riskiest 10%?", "How does this compare with reviewing claims by dollar amount?"]);
    window.RCMCharts.render(chartEl(inner, "int-imp"), { kind: "bars", fmt: "num3", valueLabel: "AUC lost when shuffled",
      rows: imp.map((r) => ({ label: r.label, value: r.importance, highlight: /_rate_28d$/.test(r.feature) })) });
    askFig(inner, "int-imp", "Feature importance", imp.length ? imp[0].label : "", `Permutation importance (drop in AUC): ${imp.map((r) => `${r.label} ${Number(r.importance).toFixed(4)}`).join("; ")}.`,
      ["Why does the procedure matter so much?", "How does the payer's 28-day denial rate connect to the early warnings?", "Which features could we act on before submission?"]);
    multiLine(chartEl(inner, "int-weekly"), {
      height: 250, zero: false, fmt: axisPct, tipFmt: (v) => pct(v), labelFmt: (v) => pct(v, 1), labelWidth: 130,
      series: [{ name: "Observed", label: true, points: wk.map((r) => ({ x: r.week, y: r.obs })), color: css("--text"), width: 2, endDot: true },
        { name: "Predicted", label: true, points: wk.map((r) => ({ x: r.week, y: r.pred })), color: css("--text-2"), width: 2, dash: true }],
      markers: inWin.map((a) => ({ x: a.first_detected, label: a.label })),
      tipTitle: (k) => `Submitted week ending ${fdate(k)}`, tipExtra: (k) => { const r = wk.find((q) => q.week === k); return r ? ttRow("Claims", num(r.n)) : ""; },
    });
    askFig(inner, "int-weekly", "Weekly predicted and observed denial rate", `within ${points(mae)} on average`,
      `Validation weeks: ${wk.map((r) => `${r.week} predicted ${pct(r.pred, 1)}, observed ${pct(r.obs, 1)}`).join("; ")}. Alerts in the window: ${inWin.map((a) => `${a.label} fired ${a.first_detected}`).join("; ") || "none"}.`,
      ["Why did observed denials run above predicted late in the window?", "How fast does the model catch up after a payer shift?", "Should we retrain now?"]);
  }

  // ---- 03 Cash forecast --------------------------------------------------------------------------------------------
  function pipelineBars(el, fc) {
    if (!fc.length) { el.innerHTML = `<p class="fig-note">No forecast.</p>`; return; }
    const W = widthOf(el), H = 270, m = { t: 16, r: 112, b: 28, l: 56 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const rows = fc.map((r) => ({ x: r.week_end, a: r.p50 * r.pipeline_share, b: r.p50 * (1 - r.pipeline_share), s: r.pipeline_share, p50: r.p50 }));
    const x = d3.scaleBand().domain(rows.map((r) => r.x)).range([0, w]).padding(0.2);
    const y = d3.scaleLinear().domain([0, d3.max(rows, (r) => r.p50) * 1.06]).nice().range([h, 0]);
    gridY(g, y, w, axisUsd);
    rows.forEach((r) => {
      g.append("rect").attr("x", x(r.x)).attr("width", x.bandwidth()).attr("y", y(r.a)).attr("height", Math.max(0, h - y(r.a))).attr("fill", css("--text")).attr("fill-opacity", 0.82);
      g.append("rect").attr("x", x(r.x)).attr("width", x.bandwidth()).attr("y", y(r.a + r.b)).attr("height", Math.max(0, y(r.a) - y(r.a + r.b))).attr("fill", css("--neutral")).attr("fill-opacity", 0.9);
      if (h - y(r.a) > 18 && x.bandwidth() > 22) g.append("text").attr("x", x(r.x) + x.bandwidth() / 2).attr("y", y(r.a) + 13).attr("text-anchor", "middle").attr("fill", css("--bg")).attr("font-size", 11.5).text(pct(r.s, 0));
      g.append("rect").attr("x", x(r.x) - (x.step() * x.paddingInner()) / 2).attr("width", x.step()).attr("y", 0).attr("height", h).attr("fill", "transparent")
        .on("mousemove", (ev) => tip(ev, ttHead(`Week ending ${fdate(r.x)}`) + ttRow("Claims open today", usd(r.a), css("--text")) + ttRow("New services, patient and secondary", usd(r.b), css("--neutral")) + ttRow("P50", usd(r.p50))))
        .on("mouseleave", untip);
    });
    const every = Math.ceil(rows.length / Math.max(3, Math.floor(w / 64)));
    g.append("g").selectAll("text").data(rows.filter((r, i) => i % every === 0)).join("text").attr("x", (r) => x(r.x) + x.bandwidth() / 2).attr("y", h + 15)
      .attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", 12).text((r) => fshort(r.x));
    const lr = rows[rows.length - 1], lx = x(lr.x) + x.bandwidth() + 8;
    let ya = y(lr.a / 2), yb = y(lr.a + lr.b / 2);
    if (ya - yb < 34) ya = Math.min(h - 4, yb + 34);
    if (ya - yb < 48) ya = Math.min(h - 4, yb + 48);
    [[yb - 8, ["New services", "and other cash"], lr.b, css("--text-2")], [ya, ["Open claims"], lr.a, css("--text")]].forEach(([yy, names, v, col]) => {
      const t = g.append("text").attr("x", lx).attr("y", yy - 3).attr("fill", col).attr("font-size", 12.5).attr("font-weight", 600);
      names.forEach((nm, i) => t.append("tspan").attr("x", lx).attr("dy", i ? 15 : 0).text(nm));
      t.append("tspan").attr("x", lx).attr("dy", 15).attr("font-weight", 700).text(usd(v));
    });
  }

  function chCash(F) {
    const fc = F.fc, bt = F.bt;
    const btOk = bt.filter((r) => r.actual != null && r.week_end <= F.asOf);
    const errs = btOk.map((r) => Math.abs(r.p50 - r.actual) / r.actual);
    const inside = btOk.filter((r) => r.actual >= r.p10 && r.actual <= r.p90).length;
    const restMape = errs.length > 2 ? avg(errs.slice(1)) : null;
    const spike = fc.length > 2 && fc[0].p50 > 1.4 * median(fc.slice(1).map((r) => r.p50));
    const lowWeek = fc.slice(1).reduce((p, q) => (!p || q.p50 < p.p50 ? q : p), null);
    const inner = R().chapter({
      view: VIEW, id: "int-cash", num: "03", short: "13-week cash forecast",
      title: `${usd(F.p50)} of cash expected in the next ${fc.length} weeks, between ${usd(F.p10)} and ${usd(F.p90)}; run from ${fdate(F.btOrigin)}, the forecast missed by ${pct(F.mape)} on average`,
      desc: `Every open claim is simulated from its payer's own history, given how long the claim has already waited, with the denial odds of the last 60 days. Services not yet delivered follow last year's seasonal pattern, and patient payments continue at their recent rate. The same code run from ${fdate(F.btOrigin)}, with only what was known then, shows how far off it would have been.`,
    });
    const f13 = nextFig(), f14 = nextFig(), f15 = nextFig();
    const ctxBefore = F.actual.filter((p) => bt.length && p.x < bt[0].week_end).slice(-8);
    inner.innerHTML = `
      ${R().moreInfo("intMoreCash", "How the cash forecast works", [
        { label: "Pipeline simulation", html: "A claim at the payer draws its payment day from that payer's past claims that took longer than this one has already waited, so a claim 60 days out is matched with claims that took more than 60 days. Unbilled accounts draw a billing day the same way, by patient class. Each claim is denied at its payer and patient class's denial rate over the last 60 days, and a denied claim recovers the share, on the timing, that the payer's past denials did. Open denials recover by category in the same way. The simulation runs 300 times; P10, P50 and P90 are the 10th, 50th and 90th percentiles of each week's total." },
        { label: "Cash from outside the pipeline", html: "Services not yet delivered are the last eight weeks' insured discharges, scaled week by week by last year's seasonal pattern, then billed and paid like the open claims. Patient payments, point-of-service collections, secondary payments and underpayment recoveries continue at their average over the last 12 weeks. Payments already adjudicated and on their way, and the cash received earlier in the current week, count as known." },
        { label: "Week-to-week spread", html: "Each simulated week is multiplied by a week-to-week variation drawn from the past year's actual weekly cash, and each run shares a level shift of about 1.5% for payer behavior that changes during the 13 weeks." },
        { label: "The 13-week range", html: "The range in the title adds up the weekly P10s and P90s. Weeks partly offset each other, so the true range of the 13-week total is narrower; the sum is the cautious figure for a treasury plan." },
        { label: "The backtest", html: `The same code run as of ${fdate(F.btOrigin)} with only the claims, payer behavior and cash known that day, compared with the cash that arrived. The error is the average weekly absolute difference between P50 and actual cash, as a share of actual cash (MAPE).` },
      ])}
      <div class="bento">
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f13} · Weekly cash, the last ${F.actual.length} weeks and the next ${fc.length}`,
          title: `Weekly median forecasts add up to ${usd(F.p50)} over the next ${fc.length} weeks, against ${usd(F.last13)} collected in the last ${fc.length}`,
          sub: `The band runs from P10 to P90 of the simulations, with P50 dashed.${spike ? " The first forecast week holds every open claim already past its payer's usual payment day, so it runs high." : ""}`,
          chart: "int-band",
          note: lowWeek ? `The lowest forecast week ends ${fdate(lowWeek.week_end)}, at ${usd(lowWeek.p50)} (P10 ${usd(lowWeek.p10)}).` : "" })}
        ${R().fig({ cls: "span-7", eyebrow: `Fig ${f14} · Backtest: the forecast made on ${fdate(F.btOrigin)} against the cash that came in`,
          title: `Off by ${pct(F.mape)} a week on average; ${num(inside)} of ${num(btOk.length)} weeks landed inside the P10 to P90 band`,
          sub: `Dots: actual weekly cash. The forecast used only what was known on ${fdate(F.btOrigin)}.${restMape != null && errs[0] > 2 * restMape ? ` The first week missed by ${pct(errs[0], 0)}; without it the error is ${pct(restMape)}.` : ""}`,
          chart: "int-backtest",
          note: btOk.length && inside / btOk.length < 0.7 ? `A P10 to P90 band should hold about ${num(Math.round(btOk.length * 0.8))} of ${num(btOk.length)} weeks; this one held ${num(inside)}, so it is narrower than the real uncertainty. Plan against the P10 with a margin.` : "" })}
        ${R().fig({ cls: "span-5", eyebrow: `Fig ${f15} · Where each week's cash comes from`,
          title: fc.length ? `${pct(fc[0].pipeline_share, 0)} of week one is cash already in or due on claims open today; by week ${fc.length} it is ${pct(fc[fc.length - 1].pipeline_share, 0)}` : "Pipeline share",
          sub: "P50 by week, split into cash received earlier this week or due on claims already open, and everything else, which in the later weeks is mostly services not yet delivered.",
          chart: "int-pipe" })}
      </div>`;
    bandChart(chartEl(inner, "int-band"), { actual: F.actual, band: fc.map((r) => ({ x: r.week_end, p10: r.p10, p50: r.p50, p90: r.p90 })), splitLabel: `Forecast from ${fshort(F.asOf)}`, height: 290 });
    askFig(inner, "int-band", "13-week cash forecast", `${usd(F.p50)} P50`,
      `Weekly cash forecast: ${fc.map((r) => `${r.week_end} P50 ${usd(r.p50)} (P10 ${usd(r.p10)}, P90 ${usd(r.p90)})`).join("; ")}. Total P50 ${usd(F.p50)}, P10 ${usd(F.p10)}, P90 ${usd(F.p90)}; the last ${fc.length} weeks brought ${usd(F.last13)}.`,
      ["Which weeks are tightest, and why?", "How much of the forecast is Anthem, and how much does its slowdown cost?", "What would it take to lift the P10 by $10M?"]);
    bandChart(chartEl(inner, "int-backtest"), { actual: ctxBefore, band: bt.map((r) => ({ x: r.week_end, p10: r.p10, p50: r.p50, p90: r.p90 })), check: btOk.map((r) => ({ x: r.week_end, y: r.actual })),
      splitLabel: `Forecast made ${fshort(F.btOrigin)}`, height: 280 });
    askFig(inner, "int-backtest", "Cash forecast backtest", `MAPE ${pct(F.mape)}`,
      `Backtest from ${F.btOrigin}: ${btOk.map((r) => `${r.week_end} P50 ${usd(r.p50)}, actual ${usd(r.actual)}`).join("; ")}. MAPE ${pct(F.mape)}; ${inside} of ${btOk.length} weeks inside P10 to P90.`,
      ["Which backtest weeks missed the most, and why?", "Is the forecast biased high or low?", "How would the backtest look run from other dates?"]);
    pipelineBars(chartEl(inner, "int-pipe"), fc);
    askFig(inner, "int-pipe", "Cash by source", "pipeline share by week", `Share of each week's P50 from claims open today: ${fc.map((r) => `${r.week_end} ${pct(r.pipeline_share, 0)}`).join("; ")}.`,
      ["How sure can we be about the later weeks?", "Which open claims carry the most cash in the next four weeks?", "What run-rate assumptions sit behind the later weeks?"]);
  }

  // ---- 04 Underpayments --------------------------------------------------------------------------------------------
  /* Monthly underpaid share for a filter, dropping months too young to have most of their remittances. */
  function underSeries(mon, keep) {
    const rows = d3.rollups(mon.filter(keep), (v) => ({ c: sum(v, (r) => r.claims), u: sum(v, (r) => r.underpaid), v: sum(v, (r) => r.variance) }), (r) => r.month)
      .sort((p, q) => (p[0] < q[0] ? -1 : 1));
    const medC = median(rows.map((d) => d[1].c));
    return rows.filter((d) => d[1].c >= 0.25 * medC).map((d) => ({ x: d[0], y: d[1].c ? d[1].u / d[1].c : 0, c: d[1].c, u: d[1].u, v: d[1].v }));
  }

  function patternSpark(el, pts, since) {
    if (!pts.length) { el.innerHTML = ""; return; }
    const W = widthOf(el, 150), H = 58, m = { t: 4, r: 2, b: 14, l: 2 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleBand().domain(pts.map((p) => p.x)).range([0, w]).padding(0.18), y = d3.scaleLinear().domain([0, d3.max(pts, (p) => p.y) || 0.01]).range([h, 0]);
    pts.forEach((p) => {
      const on = since && p.x >= since;
      g.append("rect").attr("x", x(p.x)).attr("width", x.bandwidth()).attr("y", y(p.y)).attr("height", Math.max(0.8, h - y(p.y))).attr("rx", 1)
        .attr("fill", on ? css("--accent") : css("--text")).attr("fill-opacity", on ? 0.95 : 0.4)
        .on("mousemove", (ev) => tip(ev, ttHead(monthYear(p.x)) + ttRow("Paid under contract", pct(p.y, 1)) + ttRow("Claims", num(p.c)) + ttRow("Variance", usd(p.v)))).on("mouseleave", untip);
    });
    g.append("text").attr("x", 0).attr("y", h + 12).attr("fill", css("--muted")).attr("font-size", 11.5).text(R().monthLabel(pts[0].x));
    g.append("text").attr("x", w).attr("y", h + 12).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", 11.5).text(R().monthLabel(pts[pts.length - 1].x));
  }

  function underHeat(F) {
    const mon = F.under.monthly || [];
    const vol = d3.rollup(mon, (v) => sum(v, (r) => r.claims), (r) => r.month);
    const medV = median(Array.from(vol.values()));
    const months = Array.from(vol.keys()).filter((mm) => vol.get(mm) >= 0.25 * medV).sort();
    const recent = new Set(months.slice(-6)), base = new Set(months.slice(0, -6));
    const classes = d3.rollups(mon, (v) => sum(v, (r) => r.claims), (r) => r.patient_class).sort((p, q) => q[1] - p[1]).map((d) => d[0]);
    const payers = (F.meta.payers || []).map((p) => p.id).filter((id) => mon.some((r) => r.payer_id === id));
    const cell = {};
    mon.forEach((r) => {
      const c = (cell[`${r.payer_id}|${r.patient_class}`] = cell[`${r.payer_id}|${r.patient_class}`] || { rc: 0, ru: 0, rv: 0, bc: 0, bu: 0 });
      if (recent.has(r.month)) { c.rc += r.claims; c.ru += r.underpaid; c.rv += r.variance; } else if (base.has(r.month)) { c.bc += r.claims; c.bu += r.underpaid; }
    });
    const pats = new Set(F.patterns.map((p) => `${p.payer_id}|${p.patient_class}`));
    const max = d3.max(Object.values(cell), (c) => (c.rc ? c.ru / c.rc : 0)) || 1;
    const nCells = Object.values(cell).filter((c) => c.rc).length;
    const html = `<div class="table-wrap int-hm-wrap"><table class="int-hm">
      <thead><tr><th></th>${classes.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${payers.map((pid) => `<tr><th>${esc(R().payerShort(pid))}</th>${classes.map((cls) => {
        const c = cell[`${pid}|${cls}`];
        if (!c || !c.rc) return `<td class="int-hm-na">·</td>`;
        const v = c.ru / c.rc, mix = Math.round(3 + 87 * Math.sqrt(v / max));
        return `<td class="${pats.has(`${pid}|${cls}`) ? "int-hm-hot" : ""}" data-k="${pid}|${esc(cls)}" style="background:color-mix(in srgb, var(--accent) ${mix}%, transparent);${mix > 55 ? "color:var(--pill-ink);" : ""}">${pct(v, v >= 0.1 ? 0 : 1)}</td>`;
      }).join("")}</tr>`).join("")}</tbody></table></div>`;
    return { html, cell, nCells, recentMonths: months.slice(-6), baseMonths: months.slice(0, -6) };
  }

  function chUnderpay(F) {
    const P = F.patterns, p0 = P[0], u = F.under, mon = u.monthly || [];
    const pSeries = P.map((p) => underSeries(mon, (r) => r.payer_id === p.payer_id && r.patient_class === p.patient_class));
    const sinceRate = (pts, since) => { const a = pts.filter((p) => p.x >= since); return sum(a, (p) => p.u) / Math.max(1, sum(a, (p) => p.c)); };
    // The share underpaid in the months since the pattern began, the same figure in the chapter title, Fig 16 and Fig 17.
    const rateSince = (i) => { const r = sinceRate(pSeries[i] || [], P[i].since); return r > 0 && isFinite(r) ? r : P[i].recent_rate; };
    const inner = R().chapter({
      view: VIEW, id: "int-underpay", num: "04", short: "Underpayments",
      title: p0 ? `${R().payerName(p0.payer_id)} underpaid ${pct(rateSince(0), 0)} of ${lc(p0.patient_class)} claims since ${monthYear(p0.since)}, against ${pct(p0.baseline_rate, 0)} before; ${usd(u.open_total)} of variance is open on ${num(u.open_n)} claims`
        : `${usd(u.open_total)} of underpayment variance is open on ${num(u.open_n)} claims`,
      desc: "The contract model prices every remittance at the contracted rate; where the 835 allowed amount comes in lower, the difference is a variance. A pattern test flags payer and class pairs whose underpaid share jumps, which is how a payer still paying last year's fee schedule shows up.",
    });
    const f16 = nextFig(), f17 = nextFig(), f18 = nextFig();
    const heat = underHeat(F);
    const sameClass = p0 ? underSeries(mon, (r) => r.patient_class === p0.patient_class && r.payer_id !== p0.payer_id) : [];
    const rest = p0 ? underSeries(mon, (r) => !(r.patient_class === p0.patient_class)) : underSeries(mon, () => true);
    const otherRate = p0 ? sinceRate(sameClass, p0.since) : null;
    inner.innerHTML = `
      ${R().moreInfo("intMoreUnder", "How underpayments are found", [
        { label: "The contract model", html: "Expected reimbursement comes from the contract terms for each claim's payer, DRG or procedure codes and patient class. The 835 remittance carries what the payer allowed." },
        { label: "Variance", html: "Expected minus allowed. A claim counts as underpaid when the payer allowed less than the contract says. The open variance is what is still owed on those claims today." },
        { label: "The pattern test", html: "Every payer and patient class pair with enough volume is compared month by month: the share underpaid in the last seven months against the months before. A pair is flagged when the recent share is above 20% and more than four times the earlier share." },
        { label: "Why it matters", html: "A fee schedule loaded late underpays every claim by a little. Each variance is too small to chase alone; together they make one dispute with the claim list attached." },
      ])}
      <div class="bento">
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f16} · Underpayment patterns the test found`,
          title: P.length ? `${upFirst(count(P.length, "pattern"))} among ${num(heat.nCells)} payer and class pairs; ${usd(sum(P, (p) => p.variance))} short since ${P.length === 1 ? monthYear(p0.since) : "they began"}` : `No pattern among ${num(heat.nCells)} payer and class pairs`,
          sub: "Bars: share of claims paid under contract by month of service. Orange: since the pattern began. Right-click a row to ask Copilot.",
          chart: "int-patterns",
          note: `Open variance today is <b>${usd(u.open_total)}</b> on ${num(u.open_n)} claims, ${usd(u.open_n ? u.open_total / u.open_n : 0)} a claim on average.` })}
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f17} · Share of claims paid under contract, by month of service`,
          title: p0 ? `${R().payerShort(p0.payer_id)} has underpaid ${pct(sinceRate(pSeries[0], p0.since), 0)} of ${lc(p0.patient_class)} claims since ${R().monthLabel(p0.since)}; other payers stay at ${pct(otherRate, 1)}` : "Underpaid share by month",
          sub: "Months whose remittances are mostly still to come are left out.",
          chart: "int-underlines" })}
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f18} · Underpaid share by payer and patient class, last ${heat.recentMonths.length} months`,
          title: P.length === 1 ? `One cell of ${num(heat.nCells)} stands out: ${R().payerShort(p0.payer_id)}, ${lc(p0.patient_class)}` : `${count(P.length, "cell")} of ${num(heat.nCells)} stand out`,
          sub: `Share of claims paid under contract, ${heat.recentMonths.length ? `${R().monthLabel(heat.recentMonths[0])} to ${R().monthLabel(heat.recentMonths[heat.recentMonths.length - 1])}` : ""}. Outlined: a flagged pattern. Hover a cell for the months before.`,
          legend: [{ label: "Low", cls: "int-sw-ramp-lo" }, { label: "High", cls: "int-sw-ramp-hi" }], chart: "int-underheat" })}
      </div>`;

    const box = chartEl(inner, "int-patterns");
    if (P.length) {
      box.innerHTML = `<div class="int-ledger int-pat">
        <div class="int-led-head"><span>Payer and class</span><span>Share underpaid by month</span><span class="num">Before to since</span><span class="num">Claims underpaid</span><span class="num">Variance</span><span>Since</span></div>
        ${P.map((p, i) => `<div class="int-led-row" data-i="${i}">
          <div class="int-led-name"><b><span class="int-n">${i + 1}</span>${esc(R().payerName(p.payer_id))}</b><span>${esc(p.patient_class)}</span></div>
          <div class="int-led-spark"></div>
          <div class="num"><b>${pct(p.baseline_rate, 1)} → ${pct(rateSince(i), 0)}</b><span>of claims paid under contract</span></div>
          <div class="num"><b>${num(p.claims)}</b><span>claims</span></div>
          <div class="num"><b>${usd(p.variance)}</b><span>${usd(p.variance / Math.max(1, p.claims))} a claim</span></div>
          <div><b>${monthYear(p.since)}</b><span>${num(Math.max(0, Math.round(daysBetween(p.since, F.asOf) / 30.44)))} months open</span></div>
        </div>`).join("")}
      </div>`;
      box.querySelectorAll(".int-led-row").forEach((row) => {
        const i = +row.dataset.i, p = P[i];
        patternSpark(row.querySelector(".int-led-spark"), pSeries[i], p.since);
        ask(row, "Underpayment pattern", `${R().payerName(p.payer_id)} · ${p.patient_class}`, `${pct(rateSince(i), 0)} underpaid since ${monthYear(p.since)}`,
          `${R().payerName(p.payer_id)} has paid ${pct(rateSince(i), 0)} of ${lc(p.patient_class)} claims under the contract since ${monthYear(p.since)}, against ${pct(p.baseline_rate, 1)} before: ${num(p.claims)} claims short by ${usd(p.variance)}.`,
          [`Draft a fee-schedule dispute to ${R().payerName(p.payer_id)} with the claim list.`, "Which procedure codes carry the variance, and by how much each?", "Is the variance consistent with last year's fee schedule?"]);
      });
    } else {
      box.innerHTML = `<p class="fig-note">The test found no payer and class pair whose underpaid share jumped.</p>`;
    }
    askFig(inner, "int-patterns", "Underpayment patterns", `${count(P.length, "pattern")}, ${usd(u.open_total)} open`,
      `Underpayment patterns: ${P.map((p, i) => `${R().payerName(p.payer_id)} ${lc(p.patient_class)} ${pct(p.baseline_rate, 1)} to ${pct(rateSince(i), 0)} underpaid since ${monthYear(p.since)}, ${num(p.claims)} claims, ${usd(p.variance)}`).join("; ") || "none"}. Open variance ${usd(u.open_total)} on ${num(u.open_n)} claims.`,
      ["Which payers hold the open variance, by month?", "Draft the dispute letter for the largest pattern.", "How do we stop a late fee schedule load next January?"]);
    const series = [];
    if (p0) series.push({ name: `${R().payerShort(p0.payer_id)}, ${lc(p0.patient_class)}`, label: `${R().payerShort(p0.payer_id)}, ${lc(p0.patient_class)}`, points: pSeries[0], color: css("--accent"), width: 2.4, endDot: true });
    if (sameClass.length) series.push({ name: `Other payers, ${lc(p0.patient_class)}`, label: `Other payers, ${lc(p0.patient_class)}`, points: sameClass, color: css("--text"), width: 1.8 });
    series.push({ name: p0 ? "All other classes" : "All claims", label: p0 ? "All other classes" : "All claims", points: rest, color: css("--neutral"), labelColor: css("--text-2"), width: 1.8 });
    multiLine(chartEl(inner, "int-underlines"), { height: 230, series, fmt: axisPct, tipFmt: (v) => pct(v, 1), labelWidth: 262, tipTitle: (k) => monthYear(k),
      markers: p0 ? [{ x: p0.since, label: `Since ${R().monthLabel(p0.since)}` }] : [] });
    askFig(inner, "int-underlines", "Underpaid share by month", p0 ? `${R().payerShort(p0.payer_id)} ${lc(p0.patient_class)}` : "",
      p0 ? `Monthly share of claims paid under contract: ${R().payerShort(p0.payer_id)} ${lc(p0.patient_class)} ${pSeries[0].map((p) => `${p.x} ${pct(p.y, 1)}`).join(", ")}; other payers' ${lc(p0.patient_class)} ${pct(otherRate, 1)} since ${p0.since}.` : "Monthly underpaid share.",
      ["When did the pattern start, and does it match a fee schedule date?", "How much will it cost by year end if nothing changes?", "Which other payers pay late fee schedule updates?"]);
    const hm = chartEl(inner, "int-underheat");
    hm.innerHTML = heat.html;
    hm.querySelectorAll("td[data-k]").forEach((td) => {
      const k = td.dataset.k, c = heat.cell[k], [pid, cls] = [k.split("|")[0], k.slice(k.indexOf("|") + 1)];
      td.addEventListener("mousemove", (ev) => tip(ev, ttHead(`${esc(R().payerShort(+pid))}, ${esc(lc(cls))}`) + ttRow("Underpaid, last six months", pct(c.ru / c.rc, 1)) +
        ttRow("Underpaid, the months before", c.bc ? pct(c.bu / c.bc, 1) : "—") + ttRow("Claims, last six months", num(c.rc)) + ttRow("Variance, last six months", usd(c.rv))));
      td.addEventListener("mouseleave", untip);
    });
    askFig(inner, "int-underheat", "Underpaid share by payer and class", `${num(heat.nCells)} pairs`,
      `Underpaid share for the last six months by payer and patient class. Flagged patterns: ${P.map((p) => `${R().payerShort(p.payer_id)} ${lc(p.patient_class)}`).join(", ") || "none"}.`,
      ["Which payer pays closest to contract?", "Which pairs are drifting up but not yet flagged?", "How does our underpayment rate compare with industry figures?"]);
  }

  // ---- 05 Documentation and charge integrity ------------------------------------------------------------------------
  function cdiMatrix(F) {
    const opp = (F.M.cdi || {}).opportunities || [];
    const cdi = (F.D.mid || {}).cdi || [];
    const facs = d3.rollups(opp, (v) => sum(v, (r) => r.value), (r) => r.facility_code).sort((p, q) => q[1] - p[1]).map((d) => d[0]);
    const inds = d3.rollups(opp, (v) => sum(v, (r) => r.value), (r) => r.cdi_indicator).sort((p, q) => q[1] - p[1]).map((d) => d[0]);
    const look = new Map(opp.map((r) => [`${r.facility_code}|${r.cdi_indicator}`, r]));
    const disc = new Map(cdi.map((r) => [r.facility_code, r]));
    const max = d3.max(opp, (r) => r.value) || 1;
    const facN = (f) => sum(opp.filter((r) => r.facility_code === f), (r) => r.n);
    const facV = (f) => sum(opp.filter((r) => r.facility_code === f), (r) => r.value);
    const rate = (f) => { const d = disc.get(f); return d && d.discharges ? (100 * facN(f)) / d.discharges : null; };
    const hiRate = facs.filter((f) => rate(f) != null).sort((p, q) => rate(q) - rate(p)).slice(0, 2);
    const totDisc = sum(cdi, (r) => r.discharges);
    const cellHtml = (v, n, mix) => `<td${mix != null ? ` style="background:color-mix(in srgb, var(--accent) ${mix}%, transparent);${mix > 55 ? "color:var(--pill-ink);" : ""}"` : ""}>${usd(v)}<span>${num(n)}</span></td>`;
    const html = `<div class="table-wrap int-hm-wrap"><table class="int-hm int-cdi">
      <thead><tr><th>Hospital</th><th class="int-hm-tot">Records CDI reviewed</th><th class="int-hm-tot">Missed per 100 discharges</th><th class="int-hm-tot int-hm-sep">All indicators</th>${inds.map((i) => `<th>${esc(i)}</th>`).join("")}</tr></thead>
      <tbody>${facs.map((f) => `<tr data-f="${esc(f)}"><th>${esc(facShort(f))}</th>
        <td class="int-hm-tot${hiRate.includes(f) ? " int-hm-flag" : ""}">${disc.get(f) ? pct(disc.get(f).reviewed, 0) : "—"}</td>
        <td class="int-hm-tot${hiRate.includes(f) ? " int-hm-flag" : ""}">${rate(f) != null ? num(rate(f), 1) : "—"}</td>
        <td class="int-hm-tot int-hm-sep"><b>${usd(facV(f))}</b><span>${num(facN(f))} stays</span></td>${inds.map((i) => {
        const r = look.get(`${f}|${i}`);
        return r ? cellHtml(r.value, r.n, Math.round(4 + 80 * Math.sqrt(r.value / max))).replace("<td", `<td data-k="${esc(f)}|${esc(i)}"`) : `<td class="int-hm-na">·</td>`;
      }).join("")}</tr>`).join("")}</tbody>
      <tfoot><tr><th>All hospitals</th>
        <td class="int-hm-tot">${totDisc ? pct(sum(cdi, (r) => r.reviewed * r.discharges) / totDisc, 0) : "—"}</td>
        <td class="int-hm-tot">${totDisc ? num((100 * sum(opp, (r) => r.n)) / totDisc, 1) : "—"}</td>
        <td class="int-hm-tot int-hm-sep"><b>${usd(sum(opp, (r) => r.value))}</b><span>${num(sum(opp, (r) => r.n))}</span></td>${inds.map((i) => { const a = opp.filter((r) => r.cdi_indicator === i); return `<td>${usd(sum(a, (r) => r.value))}<span>${num(sum(a, (r) => r.n))}</span></td>`; }).join("")}</tr></tfoot>
    </table></div>`;
    const hiDisc = sum(hiRate.map((f) => disc.get(f)).filter(Boolean), (r) => r.discharges);
    const restDisc = sum(cdi.filter((r) => !hiRate.includes(r.facility_code)), (r) => r.discharges);
    return {
      html, facs, inds, hiRate, look, rate, facV, facN, total: sum(opp, (r) => r.value), n: sum(opp, (r) => r.n),
      hiReviewed: hiDisc ? sum(hiRate.map((f) => disc.get(f)).filter(Boolean), (r) => r.reviewed * r.discharges) / hiDisc : null,
      restReviewed: restDisc ? sum(cdi.filter((r) => !hiRate.includes(r.facility_code)), (r) => r.reviewed * r.discharges) / restDisc : null,
    };
  }

  function chIntegrity(F) {
    const g = F.gaps, cm = cdiMatrix(F), rows = g.rows || [];
    const accts = R().accounts();
    // The worked example comes from the hospital and the weeks the pattern covers, so it backs the dated change.
    const after = (r) => !g.change || String(r.service_date || "").slice(0, 10) >= g.change;
    const ex = rows.find((r) => r.facility_code === g.hot && after(r)) || rows.find((r) => r.facility_code === g.hot) || rows[0];
    const head = [];
    if (g.hot) head.push(`${num(g.missing)} imaging studies at ${facShort(g.hot)} have a signed report and no charge since ${fshort(g.change)}`);
    if (cm.n) head.push(`${num(cm.n)} stays this fiscal year had a likely CC or MCC that nobody queried, worth ${usd(cm.total)}`);
    const inner = R().chapter({
      view: VIEW, id: "int-integrity", num: "05", short: "Documentation and charge integrity",
      title: head.join("; ") || "Documentation and charges match",
      desc: "Signed radiology reports and PACS studies are matched to posted charges, and notes and lab results are read for complications the codes leave out. Each gap becomes a work item before the account closes.",
    });
    const f19 = nextFig(), f20 = nextFig(), f21 = ex ? nextFig() : 0, f22 = rows.length ? nextFig() : 0;
    inner.innerHTML = `
      ${R().moreInfo("intMoreIntegrity", "How documentation and charges are matched", [
        { label: "Matching studies to charges", html: "Each PACS study carries an accession number, the procedure and the time it was done; the signed radiology report carries the same accession number. A study with a signed report and no matching technical charge on the account after the usual charge lag is a missing charge. The expected payment comes from the contract model." },
        { label: "Why no work queue shows it", html: "An account with no charges never reaches DNFB, a claim edit or a denial, so it waits in no queue. Matching documentation to charges finds it within days, inside the payer's filing limit." },
        { label: "Documentation opportunities", html: "Rules read notes, reports and lab results for signs of a complication or comorbidity: a rising creatinine for acute kidney injury, low sodium for hyponatremia, a hemoglobin drop with a transfusion for acute blood loss anemia, a BMI of 40 or more. A stay with an indicator, no matching code and no CDI query is an opportunity." },
        { label: "Value", html: "Each opportunity is valued at the typical payment difference between the DRG with and without the CC or MCC. Per 100 discharges compares hospitals of different sizes; the review share is the share of inpatient records CDI looked at this fiscal year." },
      ])}
      <div class="bento">
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f19} · Unqueried documentation opportunities this fiscal year, by hospital and clinical indicator`,
          title: cm.facs.length ? `${R().facName(cm.facs[0])} has the most unqueried value, ${usd(cm.facV(cm.facs[0]))}; ${joinAnd(cm.hiRate.map(facShort))} miss the most per discharge, where CDI reviews ${pct(cm.hiReviewed, 0)} of records against ${pct(cm.restReviewed, 0)} elsewhere` : "Documentation opportunities",
          sub: "Each cell: estimated value of the missed CC or MCC, and the number of stays. Bold figures: the two hospitals that miss the most per discharge. Right-click a hospital to ask Copilot.", chart: "int-cdi" })}
        ${g.hot ? R().fig({ cls: ex ? "span-7" : "span-12", eyebrow: `Fig ${f20} · Imaging studies with no charge posted, share by week`,
          title: `${pct(g.share, 0)} of ${facShort(g.hot)}'s imaging studies have had no charge since ${fshort(g.change)}; the other hospitals ${pct(g.otherShare, 1)}`,
          sub: `${facShort(g.hot)} ran at ${pct(g.beforeShare, 1)} before. ${num(g.missing)} studies of ${num(g.studies)} since the change have no charge. Grey lines are the other hospitals one by one.`,
          chart: "int-gaplines" }) : ""}
        ${ex ? R().fig({ cls: g.hot ? "span-5" : "span-12", eyebrow: `Fig ${f21} · How a missing charge is found`,
          title: `${accts[String(ex.account_id)] ? `${accts[String(ex.account_id)].name}'s` : "One"} ${studyCase(ex.study)} on ${fshort(ex.service_date)} has a signed report and no charge`,
          sub: "One of the Epic patients behind the pattern. Click to open the account with the report.", chart: "int-match" }) : ""}
        ${rows.length ? R().fig({ cls: "span-12", eyebrow: `Fig ${f22} · Epic patients with a signed radiology report and no charge`,
          title: `${upFirst(numWords(rows.length))} chart-linked examples across all dates, ${usdFull(sum(rows, (r) => r.expected))} of expected payment`,
          sub: `A sample from the Epic charts, separate from the ${g.missing ? `${num(g.missing)} studies counted in Fig ${f20}` : "studies counted above"}. These link to the chart, so the drawer shows the report itself. Click a row to open it.`, chart: "int-gaps" }) : ""}
      </div>`;

    const cdiEl = chartEl(inner, "int-cdi");
    cdiEl.innerHTML = cm.html;
    cdiEl.querySelectorAll("td[data-k]").forEach((td) => {
      const r = cm.look.get(td.dataset.k);
      td.addEventListener("mousemove", (ev) => tip(ev, ttHead(`${esc(R().facName(r.facility_code))}`) + ttSub(esc(r.cdi_indicator)) + ttRow("Stays with no query", num(r.n)) + ttRow("Estimated value", usd(r.value)) + ttRow("Per stay", usd(r.value / Math.max(1, r.n)))));
      td.addEventListener("mouseleave", untip);
    });
    cdiEl.querySelectorAll("tbody tr[data-f]").forEach((tr) => {
      const f = tr.dataset.f;
      ask(tr, "Hospital", `${R().facName(f)} documentation opportunities`, `${usd(cm.facV(f))} · ${num(cm.facN(f))} stays`,
        `${R().facName(f)}: ${num(cm.facN(f))} inpatient stays this fiscal year with a likely CC or MCC and no CDI query, worth about ${usd(cm.facV(f))}; ${cm.rate(f) != null ? `${num(cm.rate(f), 1)} per 100 discharges` : ""}. By indicator: ${cm.inds.map((i) => { const r = cm.look.get(`${f}|${i}`); return r ? `${i} ${num(r.n)} (${usd(r.value)})` : ""; }).filter(Boolean).join("; ")}.`,
        [`Which ${facShort(f)} stays should CDI query first?`, "Which physicians' documentation misses these indicators most?", "What would extending CDI review here be worth a year?"]);
    });
    askFig(inner, "int-cdi", "Documentation opportunities", `${usd(cm.total)} unqueried`,
      `Unqueried CC/MCC opportunities this fiscal year: ${cm.facs.map((f) => `${facShort(f)} ${num(cm.facN(f))} stays, ${usd(cm.facV(f))}`).join("; ")}. Highest per discharge: ${cm.hiRate.map(facShort).join(" and ")}.`,
      ["Which indicators are missed most across the system?", "Where would one more CDI specialist pay off most?", "Show the chart evidence for the largest opportunities."]);

    if (g.hot) {
      const facsG = Array.from(g.by.keys());
      const weeks = Array.from(new Set(g.weekly.map((r) => r.week))).sort();
      const series = facsG.filter((f) => f !== g.hot).map((f) => ({ name: facShort(f), color: css("--neutral"), width: 1, opacity: 0.7, tip: false,
        points: g.by.get(f).slice().sort((p, q) => (p.week < q.week ? -1 : 1)).map((r) => ({ x: r.week, y: r.n ? r.missing / r.n : null })) }));
      series.push({ name: "Other hospitals", label: "Other hospitals", color: css("--text"), width: 1.6, points: weeks.map((wk) => {
        const a = g.weekly.filter((r) => r.week === wk && r.facility_code !== g.hot); return { x: wk, y: sum(a, (r) => r.n) ? sum(a, (r) => r.missing) / sum(a, (r) => r.n) : null }; }) });
      const hotRows = g.by.get(g.hot).slice().sort((p, q) => (p.week < q.week ? -1 : 1));
      series.push({ name: facShort(g.hot), label: facShort(g.hot), color: css("--accent"), width: 2.4, endDot: true, points: hotRows.map((r) => ({ x: r.week, y: r.n ? r.missing / r.n : null })) });
      multiLine(chartEl(inner, "int-gaplines"), { height: 250, series, fmt: axisPct, tipFmt: (v) => pct(v, 1), labelWidth: 158,
        markers: [{ x: g.change, label: `${g.changeLabel || "Change"}, ${fshort(g.change)}` }], tipTitle: (k) => `Week ending ${fdate(k)}`,
        tipExtra: (k) => { const r = hotRows.find((q) => q.week === k); return r ? ttSub(`${esc(facShort(g.hot))}: ${num(r.missing)} of ${num(r.n)} studies with no charge`) : ""; } });
      askFig(inner, "int-gaplines", "Imaging studies with no charge", `${facShort(g.hot)} ${pct(g.share, 0)}`,
        `${R().facName(g.hot)}: ${num(g.missing)} of ${num(g.studies)} imaging studies since ${g.change} have no charge posted (${pct(g.share, 1)}), against ${pct(g.beforeShare, 1)} before and ${pct(g.otherShare, 1)} at the other hospitals.`,
        [`What changed at ${facShort(g.hot)} on ${fshort(g.change)}?`, "List the missing charges with their filing deadlines.", "How much of this can still be billed in time?"]);
    }
    if (ex) {
      const a = accts[String(ex.account_id)] || {};
      const m = chartEl(inner, "int-match");
      m.innerHTML = `<ol class="int-match" tabindex="0" role="button" aria-label="Open the account">
        <li><span class="int-match-k">PACS study</span><div><b>${esc(ex.study)}</b><span><span class="mono">${esc(ex.accession)}</span> · ${esc(facShort(ex.facility_code))} · ${esc(stamp(ex.service_date))}</span></div></li>
        <li><span class="int-match-k">Radiology report</span><div><b>Signed ${esc(stamp(ex.report_signed))}</b><span><span class="mono">${esc(ex.report_id)}</span> · same accession number</span></div></li>
        <li class="int-match-gap"><span class="int-match-k">Charges on the account</span><div><b>No charge for CPT ${esc(ex.proc_code)}</b><span>${esc(ex.proc_desc)} · expected payment ${usdFull(ex.expected)}</span>${/without/i.test(ex.study) !== /without/i.test(ex.proc_desc) ? `<span>The study and the expected charge are described differently; review the match before the charge posts.</span>` : ""}</div></li>
      </ol>
      <div class="fd-actions"><button type="button" class="btn btn-ink" data-open>Open the account</button></div>`;
      const open = () => openAccount(ex.account_id, { patient_name: a.name, service: ex.proc_code, service_desc: ex.proc_desc, payer: "", service_date: ex.service_date, reason: "Signed report, no charge", queue: "Charge integrity" });
      m.querySelector("[data-open]").addEventListener("click", open);
      m.querySelector(".int-match").addEventListener("click", open);
      m.querySelector(".int-match").addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); } });
      askFig(inner, "int-match", "A missing charge", `${ex.accession}`,
        `PACS study ${ex.accession} (${ex.study}) at ${R().facName(ex.facility_code)} on ${ex.service_date}; report ${ex.report_id} signed ${ex.report_signed}; no charge posted for CPT ${ex.proc_code} ${ex.proc_desc}; expected payment ${usdFull(ex.expected)}. Account ${ex.account_id}.`,
        ["Show the report and what should have been charged.", "Draft the late charge with the right CPT and modifiers.", "Is this inside the payer's timely filing limit?"]);
    }
    if (rows.length) {
      const box = chartEl(inner, "int-gaps");
      box.innerHTML = `<div class="table-wrap"><table class="wl int-wl">
        <thead><tr><th>Patient and account</th><th>Hospital and date</th><th>Study in PACS</th><th>Signed report</th><th>Charge expected</th><th class="num">Expected payment</th></tr></thead>
        <tbody>${rows.map((r) => { const a = accts[String(r.account_id)] || {}; return `<tr class="clickable" data-id="${esc(r.account_id)}">
          <td><b>${esc(a.name || "Epic patient")}</b> <span class="badge-linked">Epic chart</span><span class="wl-sub mono">${esc(r.account_id)}</span></td>
          <td>${esc(facShort(r.facility_code))}<span class="wl-sub">${esc(stamp(r.service_date))}</span></td>
          <td>${esc(studyCase(r.study).replace(/^./, (c) => c.toUpperCase()))}<span class="wl-sub mono">${esc(r.accession)}</span></td>
          <td><span class="mono">${esc(r.report_id)}</span><span class="wl-sub">Signed ${esc(stamp(r.report_signed))}</span></td>
          <td>CPT ${esc(r.proc_code)}<span class="wl-sub">${esc(r.proc_desc)}</span></td><td class="num"><b>${usdFull(r.expected)}</b></td></tr>`; }).join("")}</tbody></table></div>`;
      box.querySelectorAll("tbody tr").forEach((tr) => {
        const r = rows.find((q) => String(q.account_id) === tr.dataset.id), a = accts[String(r.account_id)] || {};
        onActivate(tr, () => openAccount(r.account_id, { patient_name: a.name, service: r.proc_code, service_desc: r.proc_desc, payer: "", service_date: r.service_date, reason: "Signed report, no charge", queue: "Charge integrity" }));
        ask(tr, "Missing charge", `${a.name || "Epic patient"} · ${r.accession}`, `${r.study} · ${usdFull(r.expected)}`,
          `Account ${r.account_id} at ${R().facName(r.facility_code)}: PACS study ${r.accession} (${r.study}) on ${r.service_date}, report ${r.report_id} signed ${r.report_signed}, no charge posted for CPT ${r.proc_code} ${r.proc_desc}; expected payment ${usdFull(r.expected)}.`,
          ["Show the signed report for this study.", "What charge should be posted, and is it still within the filing limit?", "Are there other studies for this patient with no charge?"]);
      });
      askFig(inner, "int-gaps", "Epic patients with missing charges", `${rows.length} studies`,
        `Chart-linked studies with a signed report and no charge: ${rows.map((r) => `${r.accession} ${r.study} at ${facShort(r.facility_code)}, expected ${usdFull(r.expected)}`).join("; ")}.`,
        ["Open the reports and confirm the charges to post.", "What caused these charges to drop?", "How would Fabric catch these every day?"]);
    }
  }

  // ---- 06 Patient propensity ---------------------------------------------------------------------------------------
  function chPropensity(F) {
    const P = F.M.prop || {}, card = P.card || {}, pres = P.presumptive || {};
    const segs = (P.segments || []).slice().sort((p, q) => q.bal - p.bal);
    const dist = (P.dist || []).slice().sort((p, q) => p.b - q.b);
    const totBal = sum(segs, (s) => s.bal), totN = sum(segs, (s) => s.n);
    const seg = (name) => segs.find((s) => s.segment === name) || { n: 0, bal: 0 };
    const screen = seg("Screen for financial assistance"), online = seg("Likely to pay online");
    const low = dist.filter((r) => r.b < 0.4 - 1e-9), lowBal = sum(low, (r) => r.bal), lowN = sum(low, (r) => r.n);
    const split = card.train_rows && card.validation_rows ? card.train_rows / (card.train_rows + card.validation_rows) : null;
    const inner = R().chapter({
      view: VIEW, id: "int-propensity", num: "06", short: "Patient propensity",
      title: `${usd(pres.amt)} sent to collections in the last 12 months looked like charity care; ${num(screen.n)} open balances worth ${usd(screen.bal)} should be screened first`,
      desc: "A propensity model scores every open patient balance from the first statement. The score sends each balance down its own path, from a payment link to financial-assistance screening, before the account ages into bad debt.",
    });
    const f23 = nextFig(), f24 = nextFig(), f25 = nextFig();
    inner.innerHTML = `
      ${R().moreInfo("intMoreProp", "How the propensity model works", [
        { label: "What it predicts", html: "The chance that the patient pays at least half of the balance, from the balance, financial class and plan type, hospital and patient class, age, patient portal use, an existing payment plan and the area deprivation index of the home address." },
        { label: "The paths", html: "Likely to pay online: a score of 70% or more. Offer a payment plan: 40% to 70%. Screen for financial assistance: a low score with signs of need, such as high area deprivation, Medicaid or self-pay, or a large balance. High risk of bad debt: the other low scores." },
        { label: "Presumptive charity", html: "Accounts written off to bad debt in the last 12 months whose patients matched the presumptive financial-assistance profile. Screening them earlier records the write-off as charity care, which is the right accounting, and keeps the patient out of collections." },
        { label: "How it is checked", html: `Trained on the older ${split ? pct(split, 0) : "part"} of statements and checked on the newest ${split ? pct(1 - split, 0) : "part"}, which it never saw. AUC is the chance that a patient who paid scores above one who did not.` },
      ])}
      <div class="bento">
        ${R().fig({ cls: "span-7", eyebrow: `Fig ${f23} · Open patient balances by recommended path`,
          title: `${num(screen.n)} balances totaling ${usd(screen.bal)} need financial assistance screening; ${pct(totBal ? online.bal / totBal : 0, 0)} of the ${usd(totBal)} open can go out as a payment link`,
          sub: `${num(totN)} balances scored. Orange: the balances to screen for financial assistance before the next statement.`, chart: "int-segs" })}
        ${R().fig({ cls: "span-5", eyebrow: `Fig ${f24} · Open balances by probability of payment`,
          title: `${usd(lowBal)} sits on ${num(lowN)} balances that are under 40% likely to be paid`,
          sub: "Dollars of open patient balance in each tenth of the predicted probability. Orange: under 40%.", chart: "int-prophist" })}
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f25} · Bad debt that looked like charity care, and the model card`,
          title: `${num(pres.n)} accounts went to collections in the last 12 months although the patients likely qualified for financial assistance`,
          chart: "int-pres" })}
      </div>`;
    const SEG_LABEL = { "Likely to pay online": "Send a payment link" };
    hbars(chartEl(inner, "int-segs"), segs.map((s) => ({ label: SEG_LABEL[s.segment] || s.segment, value: s.bal, sub: `${num(s.n)} balances, ${usd(s.n ? s.bal / s.n : 0)} each`, highlight: s.segment === "Screen for financial assistance",
      tip: ttHead(esc(s.segment)) + ttRow("Open balance", usd(s.bal)) + ttRow("Balances", num(s.n)) + ttRow("Average", usd(s.n ? s.bal / s.n : 0)) })), { labelWidth: 190, right: 236, valueLabel: "Open balance" });
    askFig(inner, "int-segs", "Patient balances by path", `${usd(totBal)} open`, `Open patient balances by recommended path: ${segs.map((s) => `${s.segment} ${num(s.n)} balances, ${usd(s.bal)}`).join("; ")}.`,
      ["Which balances should get a payment plan offer this week?", "How many of the screening cases would qualify under our financial assistance policy?", "What would the online payment path collect in 30 days?"]);
    vbars(chartEl(inner, "int-prophist"), dist.map((r) => ({ label: `${Math.round(r.b * 100)}–${Math.round(r.b * 100 + 10)}%`, short: `${Math.round(r.b * 100)}%`, value: r.bal,
      color: r.b < 0.4 - 1e-9 ? css("--accent") : css("--text"), opacity: r.b < 0.4 - 1e-9 ? 0.92 : 0.55,
      tip: ttHead(`${Math.round(r.b * 100)}% to ${Math.round(r.b * 100 + 10)}% likely to pay`) + ttRow("Balances", num(r.n)) + ttRow("Open balance", usd(r.bal)) })), { height: 250, labelEnds: true, xTitle: "Probability the patient pays at least half" });
    askFig(inner, "int-prophist", "Probability of payment", `${usd(lowBal)} under 40%`, `Open patient balances by tenth of payment probability: ${dist.map((r) => `${Math.round(r.b * 100)}%: ${num(r.n)} balances, ${usd(r.bal)}`).join("; ")}.`,
      ["Who are the patients with large balances and low scores?", "Which of them already have a payment plan?", "How should statements differ for each band?"]);
    const pe = chartEl(inner, "int-pres");
    pe.innerHTML = `<div class="int-pres">
      <div class="int-pres-big"><span class="int-pres-v">${usd(pres.amt)}</span>
        <p>written off to bad debt in the last 12 months on ${num(pres.n)} accounts, ${usd(pres.n ? pres.amt / pres.n : 0)} each on average, for patients who matched the presumptive financial-assistance profile. Screening at the first statement moves these to charity care and out of collections; today ${num(screen.n)} open balances worth ${usd(screen.bal)} fit the same profile.</p></div>
      ${cardTable([["Model", esc(card.name || "Propensity to pay")], ["Algorithm", esc(card.algorithm || "")], ["Predicts", esc(card.target || "")],
        ["Validation AUC", card.auc != null ? `<b>${Number(card.auc).toFixed(3)}</b>` : ""], ["Training rows", num(card.train_rows)], ["Validation rows", num(card.validation_rows)],
        ["Balances scored today", num(card.scored)]])}
    </div>`;
    ask(pe.closest(".fig"), "Chart", "Presumptive charity in bad debt", usd(pres.amt),
      `${usd(pres.amt)} went to bad debt in the last 12 months on ${num(pres.n)} accounts whose patients matched the presumptive financial-assistance profile. Propensity model AUC ${card.auc}; ${num(screen.n)} open balances (${usd(screen.bal)}) should be screened now.`,
      ["Which of these accounts can still be moved to charity care?", "What screening rule would have caught them at the first statement?", "How does this affect our community benefit reporting?"]);
  }

  // ---- 07 Coding backlog -------------------------------------------------------------------------------------------
  function chBacklog(F) {
    const bk = F.bk, facName = bk.fac ? R().facName(bk.fac) : "The medical center";
    const end = bk.end, d0 = end ? bk.at(0, end) : null;
    const n1 = bk.coders.find((n) => n > 0);
    const weeks = Math.round(bk.dates.length / 7);
    const gap = (bk.daily_discharges || 0) - (bk.coded_per_day || 0);
    const inner = R().chapter({
      view: VIEW, id: "int-backlog", num: "07", short: "Coding backlog forecast",
      title: d0 != null ? `${facName}'s DNFB reaches ${usd(d0)} by ${fdate(end)} with no change; ${n1 === 1 ? "one added coder brings" : `${num(n1)} added coders bring`} it to ${usd(bk.at(n1, end))}` : "Coding backlog forecast",
      desc: `${num(bk.daily_discharges, 1)} inpatient discharges a day against ${num(bk.coded_per_day, 1)} charts coded, so the queue ${gap >= 0 ? "grows" : "shrinks"} by about ${num(Math.abs(gap), 1)} charts, ${usd(Math.abs(gap) * (bk.avg_charges || 0))} of charges, a day. A queue model runs the next ${num(weeks)} weeks with ${num(bk.coders[0])} to ${num(bk.coders[bk.coders.length - 1])} contract coders added.`,
    });
    const f26 = nextFig(), f27 = nextFig();
    const d14 = bk.dates.includes(addDays(F.asOf, 14)) ? addDays(F.asOf, 14) : bk.dates[Math.min(13, bk.dates.length - 1)];
    const reach = (n) => bk.dates.find((d) => bk.at(n, d) <= bk.floor * 1.001);
    const numWord = (n) => ["no", "one", "two", "three", "four", "five", "six"][n] || num(n);
    const planN = bk.coders.includes(PLAN.n) ? PLAN.n : n1;
    const rPlan = planN != null ? reach(planN) : null, rOne = n1 != null ? reach(n1) : null;
    inner.innerHTML = `
      ${R().moreInfo("intMoreBacklog", "How the backlog forecast works", [
        { label: "Queue model", html: `Arrivals are the average daily inpatient discharges over the last eight weeks, lighter at weekends. Capacity is the charts coded per day over the last four weeks${bk.perCoder ? `, plus about ${num(bk.perCoder, 0)} charts on a weekday for each added contract coder` : ""}.` },
        { label: "The floor", html: bk.floorDays ? `The backlog cannot fall below about ${num(bk.floorDays, 0)} days of discharges, the normal working queue of charts waiting for final documentation and coding.` : "The backlog cannot fall below the normal working queue." },
        { label: "Dollars", html: `Charts in the queue times the average inpatient charges at the hospital, ${usd(bk.avg_charges)} over the last 90 days. DNFB is gross charges, so the net revenue behind it is smaller.` },
        { label: "Why it matters", html: "Each day a chart waits adds to DNFB and to net days in AR, and its cash arrives later by the same amount. Clearing the backlog brings that cash forward." },
      ])}
      <div class="bento">
        ${R().fig({ cls: "span-7", eyebrow: `Fig ${f26} · DNFB at ${facName}, actual and forecast with added coders`,
          title: `${usd(bk.current)} unbilled today; ${usd(d0)} by ${fshort(end)} with no added coders`,
          sub: `Daily unbilled charges. Dashed: the forecast with the current team and with ${numWord(planN)} added contract coder${planN === 1 ? "" : "s"}; Fig ${f27} has every staffing level.`,
          chart: "int-backlog",
          note: `${facName} discharges ${num(bk.daily_discharges, 1)} inpatients a day and codes ${num(bk.coded_per_day, 1)} charts a day${bk.perCoder ? `; each contract coder adds about ${num(bk.perCoder, 0)} charts on a weekday` : ""}.` })}
        ${R().fig({ cls: "span-5", eyebrow: `Fig ${f27} · What each staffing level does`,
          title: rPlan && rOne && planN !== n1 ? `${upFirst(numWord(planN))} added coders reach the working queue by ${fshort(rPlan)}, ${num(daysBetween(rPlan, rOne))} days before one`
            : n1 != null && rOne ? `With ${n1 === 1 ? "one coder" : `${num(n1)} coders`}, the backlog reaches the working queue by ${fshort(rOne)}` : "Staffing levels",
          sub: "Unbilled charges by date for each number of added contract coders.", chart: "int-bktable" })}
      </div>`;
    const hist = ((F.D.mid || {}).dnfb || []).filter((r) => r.facility_code === bk.fac && r.date >= addDays(F.asOf, -150)).sort((p, q) => (p.date < q.date ? -1 : 1)).map((r) => ({ x: r.date, y: r.dnfb_amt }));
    const series = [{ name: "Actual", points: hist, color: css("--text"), width: 2 }];
    // Two lines: the current team and the plan's added coders; Fig 27 lists every staffing level.
    [0, planN].filter((n, i, a) => n != null && a.indexOf(n) === i).forEach((n) => {
      const name = n === 0 ? "Current team" : `${upFirst(numWord(n))} added`;
      series.push({ name, label: name, color: n === 0 ? css("--accent") : css("--text-2"), width: n === 0 ? 2.2 : 2, dash: "5,3",
        points: [{ x: F.asOf, y: bk.current }].concat(bk.dates.map((d) => ({ x: d, y: bk.at(n, d) }))) });
    });
    multiLine(chartEl(inner, "int-backlog"), { height: 270, series, fmt: axisUsd, tipFmt: (v) => usd(v), labelWidth: 176,
      refs: bk.floor ? [{ y: bk.floor, label: `Working queue, about ${num(bk.floorDays, 0)} days of discharges`, left: true, below: true }] : [],
      markers: [{ x: F.asOf, label: `Today, ${fshort(F.asOf)}`, color: css("--text-2") }] });
    askFig(inner, "int-backlog", `${facName} DNFB forecast`, `${usd(bk.current)} today`,
      `${facName} DNFB ${usd(bk.current)} today; by ${end}: ${bk.coders.map((n) => `${n} added coders ${usd(bk.at(n, end))}`).join(", ")}. ${num(bk.daily_discharges, 1)} discharges and ${num(bk.coded_per_day, 1)} charts coded a day.`,
      ["How many contract coders should we bring in, and for how long?", "Which accounts in the backlog are worth the most?", "What does the backlog do to net days in AR and cash?"]);
    chartEl(inner, "int-bktable").innerHTML = `<div class="table-wrap"><table class="data-table compact int-bk">
      <thead><tr><th>Added coders</th><th class="num">${fshort(d14)}</th><th class="num">${fshort(end)}</th><th>Reaches the working queue</th></tr></thead>
      <tbody>${bk.coders.map((n) => { const r = reach(n); return `<tr${n === 0 ? ' class="int-bk-none"' : ""}><td>${n === 0 ? "None" : num(n)}</td><td class="num">${usd(bk.at(n, d14))}</td><td class="num"><b>${usd(bk.at(n, end))}</b></td>
        <td>${r ? `${fshort(r)}, in ${num(daysBetween(F.asOf, r))} days` : `After ${fshort(end)}`}</td></tr>`; }).join("")}</tbody></table></div>`;
    askFig(inner, "int-bktable", "Staffing levels", `${bk.coders.length} cases`, `DNFB by staffing level: ${bk.coders.map((n) => `${n} added: ${usd(bk.at(n, d14))} on ${d14}, ${usd(bk.at(n, end))} on ${end}${reach(n) ? `, working queue by ${reach(n)}` : ""}`).join("; ")}.`,
      ["What do contract coders cost against the cash they bring forward?", "Could overtime do the same as a contract coder?", "When should the contract coders stop?"]);
  }

  // ---- 08 Scenario simulator -----------------------------------------------------------------------------------------
  function scenarioBase(F) {
    const D = F.D, K = F.K, asOf = parse(F.asOf);
    const months = (D.kpi_month || []).filter((m) => monthEnd(m.month) <= asOf);
    const last12 = months.slice(-12), last3 = months.slice(-3);
    const days3 = sum(last3, (m) => monthEnd(m.month).getDate());
    const nr12 = sum(last12, (m) => m.net_revenue), gross12 = sum(last12, (m) => m.gross_charges);
    const kv = (id) => (K[id] && K[id].value != null ? +K[id].value : null);
    const dnfbDays = kv("dnfb_days") || 0, unbilled = (D.ar || {}).unbilled;
    const own = (D.denials || {}).owner || [];
    const woAll = sum(own, (o) => o.wo);
    const sl = F.slow[0] || null;
    const fyDays = daysBetween(F.meta.fy_start, F.asOf) + 1;
    const prow = sl ? (D.payers || []).find((p) => p.payer_id === sl.payer_id) : null;
    return {
      first: last12.length ? last12[0].month : null, last: last12.length ? last12[last12.length - 1].month : null,
      wo12: sum(last12, (m) => m.denial_writeoff), nr12, dailyNR: days3 ? sum(last3, (m) => m.net_revenue) / days3 : 0, n2g: gross12 ? nr12 / gross12 : 0,
      r0: kv("denial_rate") || 0, arDays: kv("ar_days") || 0, dnfbDays,
      dailyGross: unbilled && dnfbDays ? unbilled / dnfbDays : days3 ? sum(last3, (m) => m.gross_charges) / days3 : 0,
      pPrev: woAll ? sum(own.filter((o) => o.preventable), (o) => o.wo) / woAll : 0,
      openU: F.under.open_total || 0, openN: F.under.open_n || 0,
      sl, anthemDaily: prow ? prow.net_revenue / Math.max(1, fyDays) : 0, delay: sl ? Math.max(0, sl.recent_days - sl.baseline_days) : 0,
    };
  }

  function scenarioRun(b, s, F) {
    const bk = F.bk, end = bk.end;
    const fRate = b.r0 > 0 ? Math.min(1, s.x / 100 / b.r0) : 0;
    const woA = b.wo12 * fRate;
    const woB = (b.wo12 - woA) * b.pPrev * (s.y / 100);
    const under = b.openU * (s.z / 100);
    const d0 = end ? bk.at(0, end) : null, dN = end ? bk.at(s.n, end) : null;
    const codeGross = d0 != null && dN != null ? Math.max(0, d0 - dN) : 0;
    const codeCash = codeGross * b.n2g;
    const anthemCash = s.anthem && b.sl ? b.anthemDaily * b.delay : 0;
    const once = under + codeCash + anthemCash, nr = woA + woB, cash = nr + once;
    const now = bk.current != null ? bk.current : d0;
    return {
      woA, woB, under, d0, dN, codeGross, codeCash, anthemCash, once, nr, cash,
      arAfter: b.dailyNR ? b.arDays - (codeCash + anthemCash) / b.dailyNR : b.arDays,
      dnfbNo: b.dailyGross && d0 != null ? b.dnfbDays + (d0 - now) / b.dailyGross : b.dnfbDays,
      dnfbAfter: b.dailyGross && dN != null ? b.dnfbDays + (dN - now) / b.dailyGross : b.dnfbDays,
    };
  }

  function scenarioTitle(b, r) {
    if (r.cash <= 0) return "Move a lever to see what it does to cash, net revenue, AR days and DNFB days";
    return `The plan set below adds ${usd(r.cash)} of cash over 12 months and keeps ${usd(r.nr)} of net revenue a year; net days in AR go from ${b.arDays.toFixed(1)} to ${r.arAfter.toFixed(1)}`;
  }

  function chScenario(F) {
    const b = scenarioBase(F), bk = F.bk, end = bk.end;
    const slowShort = b.sl ? R().payerShort(b.sl.payer_id) : "";
    const inner = R().chapter({
      view: VIEW, id: "int-scenario", num: "08", short: "Scenario simulator",
      title: scenarioTitle(b, scenarioRun(b, S.scen, F)),
      desc: "Arithmetic on this year's baseline, with no model behind it. Each lever changes one number, and the sums below show every value used.",
    });
    const chapterEl = inner.closest(".chapter");
    const f28 = nextFig(), f29 = nextFig();
    const maxN = bk.coders.length ? bk.coders[bk.coders.length - 1] : 0;
    const levers = [
      { id: "x", label: "Lower the initial denial rate by", min: 0, max: 3, step: 0.1, fmt: (v) => `${num(v, 1)} points`,
        sub: (v) => `${pct(b.r0, 1)} this fiscal year to ${pct(Math.max(0, b.r0 - v / 100), 1)}` },
      { id: "y", label: "Prevent this share of preventable denials", min: 0, max: 60, step: 5, fmt: (v) => `${num(v)}%`,
        sub: () => `${pct(b.pPrev, 0)} of denial write-offs were preventable` },
      { id: "z", label: "Recover this share of open underpayments", min: 0, max: 100, step: 5, fmt: (v) => `${num(v)}%`,
        sub: () => `${usd(b.openU)} open on ${num(b.openN)} claims` },
    ];
    if (end) levers.push({ id: "n", label: `Add contract coders at ${bk.fac ? facShort(bk.fac) : "the medical center"}`, min: 0, max: maxN, step: 1, fmt: (v) => num(v),
      sub: (v) => `DNFB on ${fshort(end)}: ${usd(bk.at(v, end))}` });
    inner.innerHTML = `
      <div class="bento int-scn">
        <div class="fig span-5 int-levers">
          <div class="card-head"><div><div class="eyebrow">Fig ${f28} · Levers</div><h3>Set the plan</h3><p class="sub">Each lever starts from this year's numbers. Right-click the results to ask Copilot about the plan.</p></div></div>
          ${levers.map((l) => `<div class="int-lever">
            <div class="int-lever-top"><label for="intLv-${l.id}">${esc(l.label)}</label><output id="intOut-${l.id}" for="intLv-${l.id}">${esc(l.fmt(S.scen[l.id]))}</output></div>
            <input type="range" class="int-range" id="intLv-${l.id}" data-lv="${l.id}" min="${l.min}" max="${l.max}" step="${l.step}" value="${S.scen[l.id]}">
            <div class="int-lever-sub" id="intSub-${l.id}">${esc(l.sub(S.scen[l.id]))}</div>
          </div>`).join("")}
          ${b.sl ? `<div class="int-lever">
            <div class="int-lever-top"><span>${esc(slowShort)} pays at its old speed</span><button type="button" class="chip-btn${S.scen.anthem ? " on" : ""}" data-lv-toggle aria-pressed="${S.scen.anthem}">${S.scen.anthem ? "On" : "Off"}</button></div>
            <div class="int-lever-sub">${num(b.sl.baseline_days)} days to pay a clean claim instead of ${num(b.sl.recent_days)}</div>
          </div>` : ""}
          <div class="fd-actions"><button type="button" class="btn" data-scn="plan">Restore the example plan</button><button type="button" class="btn" data-scn="zero">Set every lever to zero</button></div>
        </div>
        <div class="fig span-7 int-results">
          <div class="card-head"><div><div class="eyebrow">Fig ${f29} · What the plan adds up to, against doing nothing</div><h3 data-scn-title></h3>
            <p class="sub">Cash counts 12 months of avoided write-offs plus the levers that bring cash forward once. Orange bars recur every year; grey bars come once.</p></div></div>
          <div class="int-out" data-scn-out></div>
          <div class="chart" data-chart="int-scn-wf"></div>
        </div>
      </div>
      ${R().moreInfo("intMoreScn", "Show the arithmetic", [{ label: "The sums, with the values used", html: "" }])}`;
    const outEl = inner.querySelector("[data-scn-out]"), titleEl = inner.querySelector("[data-scn-title]");
    const cols = inner.querySelector("#intMoreScn .info-cols");
    const update = () => {
      const s = S.scen, r = scenarioRun(b, s, F);
      levers.forEach((l) => {
        const o = inner.querySelector(`#intOut-${l.id}`), sb = inner.querySelector(`#intSub-${l.id}`);
        if (o) o.textContent = l.fmt(s[l.id]);
        if (sb) sb.textContent = l.sub(s[l.id]);
      });
      const t = scenarioTitle(b, r);
      titleEl.textContent = r.cash > 0 ? `${usd(r.cash)} more cash in 12 months, ${usd(r.nr)} of it recurring` : "No change yet";
      if (chapterEl) {
        chapterEl.dataset.title = t;
        const h2 = chapterEl.querySelector(".chapter-title");
        if (h2) h2.textContent = t;
        const toc = document.querySelector(`#qToc-${VIEW} li[data-target="int-scenario"] .q-toc-title`);
        if (toc) toc.textContent = t;
      }
      outEl.innerHTML = `
        <div><div class="int-out-k">Cash, next 12 months</div><div class="int-out-v${r.cash > 0 ? " int-good" : ""}">${r.cash > 0 ? "+" : ""}${usd(r.cash)}</div><div class="int-out-s">${usd(r.nr)} a year from fewer write-offs and ${usd(r.once)} once</div></div>
        <div><div class="int-out-k">Net revenue kept, per year</div><div class="int-out-v${r.nr > 0 ? " int-good" : ""}">${r.nr > 0 ? "+" : ""}${usd(r.nr)}</div><div class="int-out-s">Denial write-offs ${usd(b.wo12)} a year before the plan</div></div>
        <div><div class="int-out-k">Net days in AR</div><div class="int-out-v">${r.arAfter.toFixed(1)}</div><div class="int-out-s">${b.arDays.toFixed(1)} today, ${signed(r.arAfter - b.arDays)} days</div></div>
        <div><div class="int-out-k">DNFB days on ${end ? fshort(end) : "—"}</div><div class="int-out-v">${r.dnfbAfter.toFixed(1)}</div><div class="int-out-s">${r.dnfbNo.toFixed(1)} with no added coders, ${b.dnfbDays.toFixed(1)} today</div></div>`;
      const wf = chartEl(inner, "int-scn-wf");
      if (r.cash > 0) {
        window.RCMCharts.render(wf, { kind: "waterfall", fmt: "usd", height: 250, steps: [
          { label: "Lower denial rate", value: r.woA }, { label: "Preventable denials", value: r.woB }, { label: "Underpayments recovered", value: r.under },
          { label: "Coding backlog", value: r.codeCash }, { label: `${slowShort || "Payer"} speed`, value: r.anthemCash }, { label: "Cash, 12 months", value: r.cash, total: true }] });
        // Savings that recur every year in orange, cash that comes once in grey, the total in ink.
        const bars = Array.from(wf.querySelectorAll("svg rect")).filter((rc) => rc.getAttribute("fill") && rc.getAttribute("fill") !== "transparent" && rc.getAttribute("fill") !== "none");
        bars.forEach((rc, i) => {
          if (i === bars.length - 1) return;
          rc.setAttribute("fill", i < 2 ? css("--accent") : css("--neutral"));
          rc.setAttribute("fill-opacity", "1");
        });
      } else {
        wf.innerHTML = `<p class="fig-note">Every lever is at zero.</p>`;
      }
      if (cols) {
        const rows = [
          [`Lower the initial denial rate by ${num(s.x, 1)} points`, `Denial write-offs in the 12 months to ${b.last ? R().monthLabel(b.last) : "date"}, ${usd(b.wo12)}, × ${num(s.x, 1)} ÷ ${num(b.r0 * 100, 2)} points`, `${usd(r.woA)} a year`],
          [`Prevent ${num(s.y)}% of preventable denials`, `What remains, ${usd(b.wo12 - r.woA)}, × ${pct(b.pPrev, 0)} preventable × ${num(s.y)}%`, `${usd(r.woB)} a year`],
          [`Recover ${num(s.z)}% of open underpayments`, `${usd(b.openU)} open × ${num(s.z)}%`, `${usd(r.under)} once`],
          end ? [`Add ${num(s.n)} contract coder${s.n === 1 ? "" : "s"}`, `DNFB on ${fshort(end)}: ${usd(r.d0)} with none, ${usd(r.dN)} with ${num(s.n)}; the ${usd(r.codeGross)} difference × ${pct(b.n2g, 1)} net revenue to gross charges`, `${usd(r.codeCash)} once`] : null,
          b.sl ? [`${slowShort} at its old speed${s.anthem ? "" : " (off)"}`, `${usd(b.anthemDaily)} of ${slowShort} net revenue a day this fiscal year × ${num(b.delay)} days`, `${usd(r.anthemCash)} once`] : null,
          ["Cash, next 12 months", `${usd(r.woA)} + ${usd(r.woB)} + ${usd(r.under)} + ${usd(r.codeCash)} + ${usd(r.anthemCash)}`, `<b>${usd(r.cash)}</b>`],
          ["Net days in AR", `${b.arDays.toFixed(1)} − (${usd(r.codeCash)} + ${usd(r.anthemCash)}) ÷ ${usd(b.dailyNR)} of net revenue a day over the last three months`, `<b>${r.arAfter.toFixed(1)}</b>`],
          end ? [`DNFB days on ${fshort(end)}`, `${b.dnfbDays.toFixed(2)} today + (${usd(r.dN)} − ${usd(bk.current)} today) ÷ ${usd(b.dailyGross)} of gross charges a day`, `<b>${r.dnfbAfter.toFixed(1)}</b>`] : null,
        ].filter(Boolean);
        cols.innerHTML = `<div class="int-arith"><span class="info-col-label">The sums, with the values used</span>
          <table class="data-table compact"><thead><tr><th>Lever</th><th>Arithmetic</th><th class="num">Effect</th></tr></thead>
          <tbody>${rows.map((x) => `<tr><td>${esc(x[0])}</td><td>${esc(x[1])}</td><td class="num">${x[2]}</td></tr>`).join("")}</tbody></table>
          <p>The two denial levers overlap, so the second applies to what the first leaves. They change write-offs and cash, and leave AR days alone, because their effect on AR depends on how long rework takes. Coders and faster payment move cash once: the same dollars arrive sooner.</p></div>`;
      }
      ask(inner.querySelector(".int-results"), "Scenario", "Scenario simulator", `${usd(r.cash)} cash in 12 months`,
        `Scenario: lower the initial denial rate by ${num(s.x, 1)} points, prevent ${num(s.y)}% of preventable denials, recover ${num(s.z)}% of open underpayments, add ${num(s.n)} contract coders${b.sl ? `, ${slowShort} ${s.anthem ? "back at" : "not at"} its old speed` : ""}. Result: ${usd(r.cash)} more cash in 12 months (${usd(r.nr)} a year from fewer denial write-offs, ${usd(r.once)} once); net days in AR ${b.arDays.toFixed(1)} to ${r.arAfter.toFixed(1)}; DNFB days ${r.dnfbAfter.toFixed(1)} on ${end} against ${r.dnfbNo.toFixed(1)} with no added coders.`,
        ["Which lever gives the most for the least effort?", "What would it take to cut the denial rate by a full point?", "Turn this plan into owners, targets and dates."]);
    };
    inner.querySelectorAll("[data-lv]").forEach((inp) => inp.addEventListener("input", () => { S.scen[inp.dataset.lv] = +inp.value; update(); }));
    const tg = inner.querySelector("[data-lv-toggle]");
    if (tg) tg.addEventListener("click", () => {
      S.scen.anthem = !S.scen.anthem;
      tg.classList.toggle("on", S.scen.anthem); tg.setAttribute("aria-pressed", String(S.scen.anthem)); tg.textContent = S.scen.anthem ? "On" : "Off";
      update();
    });
    inner.querySelectorAll("[data-scn]").forEach((btn) => btn.addEventListener("click", () => {
      S.scen = Object.assign({}, btn.dataset.scn === "plan" ? PLAN : ZERO);
      inner.querySelectorAll("[data-lv]").forEach((inp) => { inp.value = S.scen[inp.dataset.lv]; });
      if (tg) { tg.classList.toggle("on", S.scen.anthem); tg.setAttribute("aria-pressed", String(S.scen.anthem)); tg.textContent = S.scen.anthem ? "On" : "Off"; }
      update();
    }));
    update();
    ask(inner.querySelector(".int-levers"), "Scenario", "Scenario levers", "Set the plan",
      `Baseline: initial denial rate ${pct(b.r0, 2)}, denial write-offs ${usd(b.wo12)} in 12 months, ${pct(b.pPrev, 0)} preventable; open underpayments ${usd(b.openU)}; net days in AR ${b.arDays.toFixed(1)}; DNFB days ${b.dnfbDays.toFixed(1)}.`,
      ["What is a realistic denial rate target for next year?", "Which preventable denials are easiest to stop?", "How fast can open underpayments be recovered?"]);
  }

  // ---- 09 Model registry ---------------------------------------------------------------------------------------------
  function chModels(F) {
    const M = F.M, c = F.card, pc = (M.prop || {}).card || {}, apM = M.appeal || {}, ac = apM.card || {}, bk = F.bk;
    const built = F.meta.built ? fdate(F.meta.built) : "—";
    const trainWin = isoText(String(c.train_window || "").replace(/^Claims submitted /, ""));
    const valWin = isoText(String(c.validation_window || "").replace(/^Claims submitted /, ""));
    const wk = F.den.weekly || [], last4 = wk.slice(-4);
    const mae = avg(wk, (r) => Math.abs(r.obs - r.pred)) || 0, gapLast = last4.length ? avg(last4, (r) => r.obs - r.pred) : 0;
    const watch = Math.abs(gapLast) > Math.max(0.005, 2 * mae);
    const btOk = F.bt.filter((r) => r.actual != null && r.week_end <= F.asOf);
    const inside = btOk.filter((r) => r.actual >= r.p10 && r.actual <= r.p90).length;
    const split = (cd) => (cd.train_rows && cd.validation_rows ? cd.train_rows / (cd.train_rows + cd.validation_rows) : null);
    const paren = (t) => { const m = String(t || "").match(/^(.*?)\s*\((.*)\)\s*$/); return m ? [m[1], m[2]] : [String(t || ""), ""]; };
    const tt = (main, sub) => ({ main: main || "", sub: sub || "" });
    const models = [
      { name: c.name || "Denial risk before submission", owner: "Business office and patient access",
        method: tt(...paren(c.algorithm)), predicts: tt(c.target), data: tt(`Trained on claims submitted ${trainWin}`, `Validated on ${valWin}`),
        rows: tt(`${num(c.train_rows)} to train`, `${num(c.validation_rows)} to validate`),
        metric: tt(`AUC ${fx(c.auc, 3)}`, `Average precision ${fx(c.average_precision, 3)}; Brier ${fx(c.brier, 4)}`),
        scored: tt(`${num(c.scored)} claims`, `${num(c.scored_unbilled)} unbilled, ${num(c.scored_in_flight)} in flight`),
        drift: tt("Weekly, predicted against observed denial rate as claims adjudicate"),
        status: watch ? ["watch", `Observed ran ${points(gapLast)} ${gapLast > 0 ? "above" : "below"} predicted in the last four validation weeks`] : ["ok", `Within ${points(mae)} a week on average`] },
      { name: pc.name || "Propensity to pay", owner: "Patient financial services",
        method: tt(...paren(pc.algorithm)), predicts: tt(pc.target), data: tt("First statements in time order", split(pc) ? `Oldest ${pct(split(pc), 0)} to train, newest ${pct(1 - split(pc), 0)} to validate` : ""),
        rows: tt(`${num(pc.train_rows)} to train`, `${num(pc.validation_rows)} to validate`), metric: tt(pc.auc != null ? `AUC ${Number(pc.auc).toFixed(3)}` : ""),
        scored: tt(`${num(pc.scored)} balances`), drift: tt("Monthly, share of balances on each path and paid against predicted at 90 days"), status: null },
      { name: ac.name || "Appeal and rework success", owner: "Denials and appeals",
        method: tt(...paren(ac.algorithm)), predicts: tt(ac.target), data: tt("Resolved denials in time order", split(ac) ? `Oldest ${pct(split(ac), 0)} to train, newest ${pct(1 - split(ac), 0)} to validate` : ""),
        rows: tt(`${num(ac.train_rows)} to train`, `${num(ac.validation_rows)} to validate`), metric: tt(ac.auc != null ? `AUC ${Number(ac.auc).toFixed(3)}` : ""),
        scored: tt(`${num(apM.n)} open denials`, `${usd(apM.total_expected)} expected back`), drift: tt("Monthly, recovered against expected by payer and category"), status: null },
      { name: "Payer behavior detector", owner: "Managed care",
        method: tt("Weekly binomial test", "z above 5 and at least 1.7 times the baseline"), predicts: tt("Shifts in denial rate and in days to pay"),
        data: tt("Rolling 26-week baseline", "Against the last 5 weeks, replayed week by week"), rows: tt("Every slice", "Payer and class, service line, hospital"),
        metric: tt(count(F.A.length, "alert"), F.A.length ? `${F.avgLead} days before the monthly report on average` : ""),
        scored: tt(`${count(F.A.length + F.slow.length, "warning")} open`), drift: tt("Each alert reviewed by its owner; closed alerts kept to count false alarms"), status: null },
      { name: "13-week cash forecast", owner: "Finance, treasury",
        method: tt("Simulation of every open claim", "Plus the run-rate of other cash"), predicts: tt("Weekly cash, P10 to P90"),
        data: tt(F.btOrigin ? `Backtest from ${fdate(F.btOrigin)}` : "", `${count(btOk.length, "week")} of actual cash`), rows: tt(`${count(F.fc.length, "week")} ahead`),
        metric: tt(F.mape != null ? `MAPE ${pct(F.mape)}` : "", `${num(inside)} of ${num(btOk.length)} weeks inside P10 to P90`),
        scored: tt(`${usd(F.p50)} at P50`), drift: tt("Backtest rerun every quarter against actual cash"),
        status: F.mape != null ? [F.mape > 0.15 || (btOk.length && inside / btOk.length < 0.7) ? "watch" : "ok", btOk.length && inside / btOk.length < 0.7 ? "Band too narrow for an 80% interval" : `Mean error ${pct(F.mape)}`] : null },
      { name: "Coding backlog queue model", owner: "HIM coding",
        method: tt("Queue model", "Discharges against coding capacity"), predicts: tt(`DNFB for ${num(Math.round(bk.dates.length / 7))} weeks`, `With ${num(bk.coders[0])} to ${num(bk.coders[bk.coders.length - 1])} added coders`),
        data: tt("Discharges over the last 8 weeks", "Coding over the last 4"), rows: tt(count(bk.coders.length, "staffing level")),
        metric: tt("Rates measured, not yet backtested", `${num(bk.daily_discharges, 1)} discharges and ${num(bk.coded_per_day, 1)} charts coded a day`),
        scored: tt(bk.fac ? R().facName(bk.fac) : ""), drift: tt("Weekly, forecast against actual DNFB"), status: null },
    ];
    const inner = R().chapter({
      view: VIEW, id: "int-models", num: "09", short: "Model registry",
      title: `${models.length} models and detectors, last run ${built}; denial risk validates at AUC ${fx(c.auc, 2)} and the cash forecast within ${pct(F.mape)}`,
      desc: "Each model has a card with what it predicts, its data windows, its accuracy on data it never saw, its owner and its drift check. In Fabric they run as notebooks, are registered in MLflow and score the Gold tables with PREDICT.",
    });
    const f30 = nextFig();
    inner.innerHTML = `
      ${R().moreInfo("intMoreModels", "How the models run in Fabric", [
        { label: "Training", html: "Each model trains in a Fabric notebook on the Silver claim, remittance and account tables. MLflow in the workspace records every run's parameters, metrics and model, and the version that passes review is registered." },
        { label: "Scoring", html: "A scoring notebook applies the registered version to the Gold tables with PREDICT each night. The scores land in the Direct Lake semantic model that this app and Copilot read, so a work list and an answer use the same numbers." },
        { label: "Drift checks", html: "Scores are compared each week with the validation set, and predictions with outcomes once claims adjudicate. A model whose calibration slips is retrained on the latest window; the earlier version stays registered so the change can be rolled back." },
        { label: "Governance", html: "Each card names the owner who signs off a new version. The training data never overlaps the period used to validate it, and the card records both windows." },
      ])}
      <div class="bento">
        ${R().fig({ cls: "span-12", eyebrow: `Fig ${f30} · Model registry`, title: `${models.length} models and detectors behind this tab, run ${built} on data through ${fdate(F.asOf)}`,
          sub: "One column per model card. Right-click a model to ask Copilot about it.", chart: "int-registry" })}
      </div>`;
    const reg = chartEl(inner, "int-registry");
    const wbr = (t) => esc(t).replace(/([a-z])([A-Z])/g, "$1<wbr>$2");
    const cell = (v) => `${esc(v.main)}${v.sub ? `<span class="wl-sub">${wbr(v.sub)}</span>` : ""}`;
    const attrs = [
      ["Predicts", (m) => cell(m.predicts)], ["Owner", (m) => esc(m.owner)],
      ["Drift check", (m) => `${m.status ? `<span class="int-tag ${m.status[0]}">${m.status[0] === "ok" ? "Stable" : "Watch"}</span>` : ""}${cell(m.drift)}${m.status ? `<span class="wl-sub">${esc(m.status[1])}</span>` : ""}`],
      ["Accuracy on unseen data", (m) => cell(m.metric)], [`${fshort(F.asOf)} results`, (m) => cell(m.scored)],
      ["Method", (m) => cell(m.method)], ["Training and validation", (m) => cell(m.data)], ["Rows", (m) => cell(m.rows)],
    ];
    reg.innerHTML = `<div class="table-wrap int-reg-wrap"><table class="int-reg">
      <thead><tr><th></th>${models.map((m, i) => `<th data-i="${i}">${esc(m.name)}</th>`).join("")}</tr></thead>
      <tbody>${attrs.map(([label, f]) => `<tr><th>${esc(label)}</th>${models.map((m, i) => `<td data-i="${i}">${f(m)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      <ol class="int-flow" aria-label="How the models run in Fabric">
        <li><span class="int-flow-k">Fabric notebook</span><span>Trains on the Silver claim, remittance and account tables</span></li>
        <li><span class="int-flow-k">MLflow</span><span>Records each run and registers the approved version</span></li>
        <li><span class="int-flow-k">PREDICT</span><span>Scores the Gold tables each night</span></li>
        <li><span class="int-flow-k">Direct Lake semantic model</span><span>Serves the scores to this app and to Copilot</span></li>
        <li><span class="int-flow-k">Activator</span><span>Turns an early warning into a Teams message and a work item</span></li>
      </ol>`;
    const flat = (v) => [v.main, v.sub].filter(Boolean).join(", ");
    reg.querySelectorAll("[data-i]").forEach((el) => {
      const m = models[+el.dataset.i];
      ask(el, "Model", m.name, flat(m.metric), `Model card, ${m.name}: method ${flat(m.method)}; predicts ${flat(m.predicts)}; data ${flat(m.data)}; rows ${flat(m.rows)}; accuracy ${flat(m.metric)}; scored ${flat(m.scored)}; last run ${built}; owner ${m.owner}; drift check ${flat(m.drift)}${m.status ? ` (${m.status[1]})` : ""}.`,
        [`How would the ${lc(m.name)} model be trained and registered in Fabric?`, "What should make this model retrain?", "Where is this model weakest, and how would we know?"]);
    });
    askFig(inner, "int-registry", "Model registry", `${models.length} models`, `Models: ${models.map((m) => `${m.name} (${flat(m.metric)})`).join("; ")}. Last run ${built}.`,
      ["Which model should we trust least today, and why?", "How do these models run on Fabric end to end?", "What would it take to put the denial model into the claim scrubber?"]);
  }

  // ---- render ---------------------------------------------------------------------------------------------------------
  function render() {
    if (!R() || !R().DATA) return;
    FIG = 0;
    untip();
    let F;
    try { F = facts(); } catch (e) { console.error(e); return; }
    // insights.js drew the header, the findings and its tiles and cleared the chapters; these join them
    try { hero(F); } catch (e) { console.error(e); }
    try { kpis(F); } catch (e) { console.error(e); }
    [chWarnings, chPrevent, chCash, chUnderpay, chIntegrity, chPropensity, chBacklog, chScenario, chModels].forEach((fn) => { try { fn(F); } catch (e) { console.error(e); } });
    document.querySelectorAll("#qSections-insights .fig").forEach((fg) => {
      const ch = fg.querySelector(".chart"), h = fg.querySelector("h3");
      if (ch && h && ch.querySelector("svg") && !ch.querySelector("table, input, button, .int-ledger")) { ch.setAttribute("role", "img"); ch.setAttribute("aria-label", h.textContent); }
    });
  }

  R().onRender(VIEW, render);
})();
