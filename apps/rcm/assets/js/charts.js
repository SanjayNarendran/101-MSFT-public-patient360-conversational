/* Chart library: every chart is drawn from a plain spec, so the dashboard, the findings and Copilot's answers share
   one look. Lines and bars are labeled directly (name and latest value, in the series color): orange for the series
   that matters, ink for the second or the reference, gray for context. RCMCharts.render(el, spec) dispatches on spec.kind:

   line       {series:[{name, points:[{x:"2026-01-01", y}], dash, color}], fmt, marker:{x,label}, markers:[...], zero, height, ref:{y,label}}
   bars       {rows:[{label, note, value, highlight, sub}], fmt, height}         horizontal, ranked as given; note is a second line under the label
   bars_time  {points:[{x, y}], fmt, marker, height, xfmt:"day"}                vertical bars over time (months, or days)
   columns    {rows:[{label, value, highlight, sub}], fmt, xlabel, split:{label}} vertical bars over categories
   band       {actual:[{x,y}], band:[{x,p10,p50,p90}], fmt}                     forecast with P10-P90
   curves     {series:[{name, points:[{x:number, y}]}], fmt, xlabel}            numeric x (days)
   strip      {values:[...], mark, mark_label, fmt}                             dot strip with one value marked
   stack      {keys:[...], rows:[{x, <key>: v}], fmt, colors}                   stacked bars over time
   heat       {rows:[...], cols:[...], values:[[...]], fmt, colLabel, rowLabel}  matrix
   waterfall  {steps:[{label, value, total}], fmt}                              bridge from a start to an end
   dumbbell   {rows:[{label, note, from, to}], fmt, fromLabel, toLabel}
   funnel     {rows:[{label, value, sub}], fmt}
   table      {columns:[{key,label,fmt}], rows:[...]}
   Line, bars_time, columns, band and stack take ylabel, a short title over the value axis that says what is counted.
*/
(function () {
  "use strict";
  const R = () => window.RCM;
  const css = (v) => R().css(v);
  const parse = (s) => R().parseDate(s);

  const FS = 12; // label size in px for ticks, direct labels and notes
  function palette() {
    return [css("--text"), css("--accent"), css("--good"), css("--olive"), css("--kraft"), css("--sky"), css("--fig"), css("--neutral")];
  }
  // Line colors follow one rule: orange for the series that matters (the first), ink for the second, gray for context.
  function seriesColors(series) {
    return series.map((s, i) => s.color || (i === 0 ? css("--accent") : i === 1 ? css("--text") : css("--neutral")));
  }
  function fmtv(kind, v) { return R().fmt(kind || "num", v); }
  function axisFmt(kind) {
    return (v) => {
      if (kind === "usd") return R().usd(v, Math.abs(v) >= 1e6 && Math.abs(v) < 1e7 ? 1 : undefined);
      if (kind === "pct" || kind === "pct0") return `${(v * 100).toFixed(Math.abs(v) < 0.1 && v !== 0 ? 1 : 0)}%`;
      if (kind === "days" || kind === "days1") return `${Math.round(v)}`;
      return d3.format("~s")(v);
    };
  }
  let mctx = null, FONT = null;
  function textW(str, size, weight) {
    if (!mctx) mctx = document.createElement("canvas").getContext("2d");
    if (!FONT) FONT = getComputedStyle(document.body).fontFamily || "sans-serif";
    mctx.font = `${weight || 400} ${size || FS}px ${FONT}`;
    return mctx.measureText(String(str == null ? "" : str)).width;
  }
  function fitText(str, px, size, weight) {
    str = String(str == null ? "" : str);
    if (textW(str, size, weight) <= px) return str;
    let lo = 0, hi = str.length;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (textW(`${str.slice(0, mid)}\u2026`, size, weight) <= px) lo = mid; else hi = mid - 1; }
    return lo ? `${str.slice(0, lo).trimEnd()}\u2026` : "";
  }
  // push labels apart vertically (gap px) and keep them inside [lo, hi]
  function spread(labs, gap, lo, hi) {
    labs.sort((a, b) => a.y - b.y);
    for (let i = 1; i < labs.length; i++) if (labs[i].y - labs[i - 1].y < gap) labs[i].y = labs[i - 1].y + gap;
    const over = labs.length ? labs[labs.length - 1].y - hi : 0;
    if (over > 0) labs.forEach((l) => { l.y -= over; });
    for (let i = labs.length - 2; i >= 0; i--) if (labs[i + 1].y - labs[i].y < gap) labs[i].y = labs[i + 1].y - gap;
    if (labs.length && labs[0].y < lo) { const d = lo - labs[0].y; labs.forEach((l) => { l.y += d; }); }
    return labs;
  }
  const halo = (sel) => sel.attr("paint-order", "stroke").attr("stroke", css("--bg")).attr("stroke-width", 3).attr("stroke-linejoin", "round");
  function width(el, fallback) { return Math.max(260, el.clientWidth || fallback || 640); }
  function svgOf(el, w, h) {
    el.innerHTML = "";
    return d3.select(el).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h)
      .attr("font-family", "var(--font)").attr("font-size", FS);
  }
  // tick labels with as many decimals as it takes to tell them apart, the same count on every tick
  function tickFormat(kind, ticks) {
    const base = axisFmt(kind), same = (f) => new Set(ticks.map(f)).size === ticks.length;
    const fixed = kind === "num3" || kind === "num1" || kind === "days" || kind === "days1", pctK = kind === "pct" || kind === "pct0";
    if (!fixed && same(base)) return base;
    for (let d = 0; d <= 3; d++) {
      const f = (v) => (pctK ? `${(v * 100).toFixed(d)}%` : Number(v).toFixed(d));
      if (same(f)) return f;
    }
    return base;
  }
  function gridY(g, y, w, kind, ticks) {
    const t = y.ticks(ticks || 4);
    g.selectAll("line.gy").data(t).join("line").attr("class", "gy").attr("x1", 0).attr("x2", w).attr("y1", y).attr("y2", y)
      .attr("stroke", css("--grid")).attr("stroke-width", 1);
    g.selectAll("text.gyl").data(t).join("text").attr("class", "gyl").attr("x", -8).attr("y", (d) => y(d) + 4).attr("text-anchor", "end")
      .attr("fill", css("--muted")).attr("font-size", FS).text(tickFormat(kind, t));
  }
  function timeAxis(g, x, h, n) {
    const ax = d3.axisBottom(x).ticks(n || 6).tickSize(4).tickFormat((d) => {
      const m = d.getMonth();
      return m === 0 ? d3.timeFormat("%Y")(d) : d3.timeFormat("%b")(d);
    });
    const a = g.append("g").attr("transform", `translate(0,${h})`).call(ax);
    a.select(".domain").attr("stroke", css("--border-strong"));
    a.selectAll("line").attr("stroke", css("--border-strong"));
    a.selectAll("text").attr("fill", css("--muted")).attr("font-size", FS);
  }
  function marker(g, x, h, m, row) {
    if (!m || !m.x) return;
    const xp = x(parse(m.x));
    if (!(xp >= 0)) return;
    const ly = -8 - (row || 0) * (FS + 3);
    g.append("line").attr("x1", xp).attr("x2", xp).attr("y1", ly + 2).attr("y2", h).attr("stroke", css("--text")).attr("stroke-opacity", 0.75).attr("stroke-dasharray", "3,3").attr("stroke-width", 1.2);
    halo(g.append("text").attr("x", xp + 5).attr("y", ly).attr("fill", css("--text")).attr("font-size", FS).attr("font-weight", 600).text(m.label || ""));
  }
  // place marker labels on extra rows when they would overlap
  function markerRows(list, x) {
    const sorted = list.filter((m) => m && m.x).map((m) => ({ m, xp: x(parse(m.x)) })).sort((a, b) => a.xp - b.xp);
    const ends = [];
    sorted.forEach((o) => {
      const wLab = textW(o.m.label || "", FS, 600) + 12;
      let row = ends.findIndex((e) => o.xp > e + 4);
      if (row === -1) { row = ends.length; ends.push(0); }
      ends[row] = o.xp + wLab;
      o.row = row;
    });
    return sorted;
  }
  function tip(html, ev) { R().showTip(ev, html); }
  function untip() { R().hideTip(); }
  // a short title over the value axis, so the reader knows what the lines or bars count
  const yTitleH = (spec) => (spec.ylabel ? FS + 12 : 0);
  function yTitle(g, spec, m, W) {
    if (!spec.ylabel) return;
    g.append("text").attr("x", -m.l).attr("y", -m.t + FS + 1).attr("fill", css("--text-2")).attr("font-size", FS).attr("font-weight", 600).text(fitText(spec.ylabel, W - 8, FS, 600));
  }
  const xText = (spec, x) => (spec.xfmt === "day" ? R().dateShort(x) : /^\d{4}-/.test(x) ? R().monthLabel(x) : String(x));
  // Direct labels at the right of a chart: each one names its line and gives its value(s), in the line's color,
  // pushed apart when they crowd and tied back to the line end with a short leader.
  // items: [{name, y0, x0, color, values:[text], bold}], cols: [{head}] (optional headers over the value columns)
  function endLabels(g, items, o) {
    const { w, h, lead = 12, nameW, colW, heads } = o;
    spread(items, FS + 3, 5, h + 2);
    const ex = w + lead;
    if (heads && heads.some(Boolean)) {
      let cx = ex + nameW;
      heads.forEach((hd, j) => { cx += colW[j]; if (hd) g.append("text").attr("x", cx).attr("y", -8).attr("text-anchor", "end").attr("fill", css("--text-2")).attr("font-size", FS).text(hd); });
    }
    items.forEach((l) => {
      g.append("path").attr("d", `M${l.x0 + 3},${l.y0}L${Math.max(l.x0 + 3, w + 2)},${l.y0}L${ex - 3},${l.y}`).attr("fill", "none").attr("stroke", l.color).attr("stroke-width", 1)
        .attr("stroke-opacity", w - l.x0 > 12 ? 0.55 : 0.7).attr("stroke-dasharray", w - l.x0 > 12 ? "1,3" : null);
      const t = g.append("text").attr("x", ex).attr("y", l.y + 4).attr("fill", l.labelColor || l.color).attr("font-size", FS);
      t.append("tspan").attr("font-weight", l.bold ? 700 : 500).text(fitText(l.name, nameW - 6, FS, l.bold ? 700 : 500));
      let cx = ex + nameW;
      l.values.forEach((v, j) => { cx += colW[j]; t.append("tspan").attr("x", cx).attr("text-anchor", "end").attr("font-weight", l.bold ? 700 : 600).attr("font-variant-numeric", "tabular-nums").text(v); });
    });
  }

  // --- line --------------------------------------------------------------------------------------------------------
  function line(el, spec) {
    const series = (spec.series || []).map((s) => Object.assign({}, s, { points: (s.points || []).filter((p) => p && p.y != null && isFinite(p.y)) })).filter((s) => s.points.length);
    if (!series.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const mlist = (spec.markers || (spec.marker ? [spec.marker] : [])).filter(Boolean);
    const cols = seriesColors(series);
    const multi = series.length > 1;
    const lastOf = (s) => s.points[s.points.length - 1];
    const valTxt = (s) => fmtv(spec.fmt, lastOf(s).y);
    const W = width(el);
    const valW = Math.ceil(d3.max(series, (s) => textW(valTxt(s), FS, 700))) + 10;
    const nameW = multi ? Math.min(Math.ceil(d3.max(series, (s) => textW(s.name, FS, 700))) + 10, W * 0.3) : 0;
    const extra = mlist.length > 1 ? (FS + 3) * (mlist.length - 1) : 0;
    const H = (spec.height || 240) + extra + yTitleH(spec), m = { t: 24 + extra + yTitleH(spec), r: multi ? 12 + nameW + valW + 4 : valW + 8, b: 26, l: 56 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    yTitle(g, spec, m, W);
    const all = series.flatMap((s) => s.points);
    const xs = all.map((p) => parse(p.x));
    const x = d3.scaleTime().domain(d3.extent(xs)).range([0, w]);
    let lo = d3.min(all, (p) => p.y), hi = d3.max(all, (p) => p.y);
    if (spec.ref && spec.ref.y != null) { lo = Math.min(lo, spec.ref.y); hi = Math.max(hi, spec.ref.y); }
    if (spec.zero !== false) lo = Math.min(0, lo);
    const y = d3.scaleLinear().domain([lo, hi + (hi - lo) * 0.08 || 1]).nice().range([h, 0]);
    gridY(g, y, w, spec.fmt);
    timeAxis(g, x, h, Math.max(3, Math.floor(w / 90)));
    if (spec.ref && spec.ref.y != null) {
      const lab = spec.ref.label ? (/\d/.test(spec.ref.label) ? spec.ref.label : `${spec.ref.label} ${fmtv(spec.fmt, spec.ref.y)}`) : fmtv(spec.fmt, spec.ref.y);
      g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(spec.ref.y)).attr("y2", y(spec.ref.y)).attr("stroke", css("--text")).attr("stroke-dasharray", "5,4").attr("stroke-opacity", 0.75);
      const lw = textW(lab, FS, 500), ry = y(spec.ref.y);
      const pos = [{ x: 4, a: "start", dy: -6 }, { x: w - 4, a: "end", dy: -6 }, { x: 4, a: "start", dy: FS + 4 }, { x: w - 4, a: "end", dy: FS + 4 }].map((c) => {
        const x0 = c.a === "start" ? c.x : c.x - lw, x1 = x0 + lw, ty = ry + c.dy - 4;
        let clear = Infinity;
        series.forEach((s) => s.points.forEach((q) => { const qx = x(parse(q.x)); if (qx >= x0 - 4 && qx <= x1 + 4) clear = Math.min(clear, Math.abs(y(q.y) - ty)); }));
        return Object.assign({ clear: ty < -4 || ty > h ? -1 : clear }, c);
      }).sort((a, b) => b.clear - a.clear)[0];
      halo(g.append("text").attr("x", pos.x).attr("text-anchor", pos.a).attr("y", ry + pos.dy).attr("fill", css("--text")).attr("font-size", FS).attr("font-weight", 500).text(lab));
    }
    series.forEach((s, i) => {
      const pts = s.points, col = cols[i];
      if (!multi && !s.dash) {
        g.append("path").datum(pts).attr("fill", col).attr("fill-opacity", 0.07)
          .attr("d", d3.area().x((d) => x(parse(d.x))).y0(y(Math.max(lo, 0))).y1((d) => y(d.y)).curve(d3.curveMonotoneX));
      }
      g.append("path").datum(pts).attr("fill", "none").attr("stroke", col).attr("stroke-width", s.dash ? 1.7 : i === 0 ? 2.4 : 1.8)
        .attr("stroke-dasharray", s.dash ? "5,4" : null).attr("d", d3.line().x((d) => x(parse(d.x))).y((d) => y(d.y)).curve(d3.curveMonotoneX));
      const last = lastOf(s);
      g.append("circle").attr("cx", x(parse(last.x))).attr("cy", y(last.y)).attr("r", 3.2).attr("fill", col).attr("stroke", css("--bg")).attr("stroke-width", 1.2);
    });
    if (multi) {
      endLabels(g, series.map((s, i) => ({ name: s.name, color: cols[i], bold: i === 0, x0: x(parse(lastOf(s).x)), y0: y(lastOf(s).y), y: y(lastOf(s).y), values: [valTxt(s)] })),
        { w, h, nameW, colW: [valW] });
    } else {
      const s = series[0], last = lastOf(s);
      halo(g.append("text").attr("x", x(parse(last.x)) + 7).attr("y", y(last.y) + 4).attr("fill", cols[0]).attr("font-size", FS).attr("font-weight", 700).attr("font-variant-numeric", "tabular-nums").text(valTxt(s)));
    }
    markerRows(mlist, x).forEach((o) => marker(g, x, h, o.m, o.row));
    // crosshair
    const xsU = Array.from(new Set(all.map((p) => p.x))).sort();
    const cross = g.append("line").attr("y1", 0).attr("y2", h).attr("stroke", css("--text-2")).attr("stroke-opacity", 0).attr("stroke-width", 1);
    g.append("rect").attr("width", w).attr("height", h).attr("fill", "transparent")
      .on("mousemove", (ev) => {
        const [mx] = d3.pointer(ev);
        const t = x.invert(mx);
        let best = xsU[0], bd = Infinity;
        xsU.forEach((k) => { const dd = Math.abs(parse(k) - t); if (dd < bd) { bd = dd; best = k; } });
        cross.attr("x1", x(parse(best))).attr("x2", x(parse(best))).attr("stroke-opacity", 0.5);
        const rows = series.map((s, i) => { const p = s.points.find((q) => q.x === best); return p ? `<div class="tt-row"><i style="background:${cols[i]}"></i>${R().esc(s.name)}<b>${fmtv(spec.fmt, p.y)}</b></div>` : ""; }).join("");
        tip(`<div class="tt-head">${R().date(best)}</div>${rows}`, ev);
      })
      .on("mouseleave", () => { cross.attr("stroke-opacity", 0); untip(); });
  }

  // --- curves (numeric x) -------------------------------------------------------------------------------------------
  // Medicare Advantage against traditional Medicare is the usual story: orange and ink, the other classes gray.
  function curves(el, spec) {
    const series = (spec.series || []).filter((s) => s.points && s.points.length);
    if (!series.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const names = series.map((s) => s.name);
    const maTm = names.includes("Medicare Advantage") && names.includes("Medicare");
    const cols = maTm ? series.map((s) => s.color || (s.name === "Medicare Advantage" ? css("--accent") : s.name === "Medicare" ? css("--text") : css("--neutral"))) : seriesColors(series);
    const key = (s, i) => (maTm ? s.name === "Medicare Advantage" || s.name === "Medicare" : i < 2);
    const all = series.flatMap((s) => s.points);
    const xsAll = Array.from(new Set(all.map((p) => p.x))).sort((a, b) => a - b);
    const lastX = xsAll[xsAll.length - 1];
    const at = spec.at != null ? spec.at : xsAll.includes(30) && lastX !== 30 ? 30 : null;
    const valAt = (s, d) => { const p = s.points.find((q) => q.x === d); return p ? fmtv(spec.fmt, p.y) : "\u2014"; };
    const colX = at != null ? [at, lastX] : [lastX];
    const heads = colX.map((d) => `Day ${d}`);
    const colW = colX.map((d, j) => Math.ceil(Math.max(textW(heads[j], FS), d3.max(series, (s) => textW(valAt(s, d), FS, 700)))) + 12);
    const W = width(el);
    const nameW = Math.min(Math.ceil(d3.max(series, (s) => textW(s.name, FS, 700))) + 10, W * 0.3);
    const H = spec.height || 240, m = { t: 18 + FS + 6, r: 12 + nameW + d3.sum(colW) + 4, b: 34, l: 48 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleLinear().domain(d3.extent(all, (p) => p.x)).range([0, w]);
    const y = d3.scaleLinear().domain([0, Math.max(1, d3.max(all, (p) => p.y))]).range([h, 0]);
    gridY(g, y, w, spec.fmt);
    const ax = g.append("g").attr("transform", `translate(0,${h})`).call(d3.axisBottom(x).tickValues(xsAll).tickSize(4));
    ax.select(".domain").attr("stroke", css("--border-strong")); ax.selectAll("line").attr("stroke", css("--border-strong"));
    ax.selectAll("text").attr("fill", css("--muted")).attr("font-size", FS);
    g.append("text").attr("x", w).attr("y", h + 30).attr("text-anchor", "end").attr("fill", css("--text-2")).attr("font-size", FS).text(spec.xlabel || "Days after discharge");
    const order = series.map((s, i) => i).sort((a, b) => (key(series[a], a) ? 1 : 0) - (key(series[b], b) ? 1 : 0));
    order.forEach((i) => {
      const s = series[i], col = cols[i], k = key(s, i);
      g.append("path").datum(s.points).attr("fill", "none").attr("stroke", col).attr("stroke-width", k ? 2.4 : 1.4)
        .attr("d", d3.line().x((d) => x(d.x)).y((d) => y(d.y)).curve(d3.curveMonotoneX));
      g.selectAll(null).data(s.points).join("circle").attr("cx", (d) => x(d.x)).attr("cy", (d) => y(d.y)).attr("r", k ? 2.8 : 0).attr("fill", col);
    });
    // hover targets on every point, above the lines
    series.forEach((s, i) => {
      g.selectAll(null).data(s.points).join("circle").attr("cx", (d) => x(d.x)).attr("cy", (d) => y(d.y)).attr("r", 7).attr("fill", "transparent")
        .on("mousemove", (ev, d) => tip(`<div class="tt-head">${R().esc(s.name)}</div><div class="tt-row">Day ${d.x}<b>${fmtv(spec.fmt, d.y)}</b></div>`, ev)).on("mouseleave", untip);
    });
    if (at != null && maTm) {
      const ma = series.find((s) => s.name === "Medicare Advantage").points.find((p) => p.x === at), tm = series.find((s) => s.name === "Medicare").points.find((p) => p.x === at);
      if (ma && tm && Math.abs(tm.y - ma.y) > 0.05) {
        g.append("line").attr("x1", x(at)).attr("x2", x(at)).attr("y1", y(tm.y)).attr("y2", y(ma.y)).attr("stroke", css("--accent")).attr("stroke-width", 1.4).attr("stroke-dasharray", "2,2");
        halo(g.append("text").attr("x", x(at) + 6).attr("y", (y(tm.y) + y(ma.y)) / 2 + 4).attr("fill", css("--accent")).attr("font-size", FS).attr("font-weight", 600)
          .text(`${Math.round(Math.abs(tm.y - ma.y) * 100)} points apart at day ${at}`));
      }
    }
    endLabels(g, series.map((s, i) => { const l = s.points[s.points.length - 1]; return { name: s.name, color: cols[i], labelColor: key(s, i) ? cols[i] : css("--text-2"), bold: key(s, i), x0: x(l.x), y0: y(l.y), y: y(l.y), values: colX.map((d) => valAt(s, d)) }; }),
      { w, h, nameW, colW, heads });
  }

  // --- horizontal bars ---------------------------------------------------------------------------------------------
  function bars(el, spec) {
    const rows = spec.rows || [];
    if (!rows.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const two = rows.some((r) => r.note);
    const W = width(el), rh = spec.rowHeight || (two ? 40 : 28), m = { t: 6, r: 84, b: 6, l: Math.min(Math.max(160, W * 0.42), 320, Math.max(90, (spec.labelWidth || 0) || Math.ceil(d3.max(rows, (r) => Math.max(textW(r.label, FS, r.highlight ? 600 : 400), textW(r.note || "", FS - 1)))) + 16)) };
    const anyHi = rows.some((r) => r.highlight);
    const H = m.t + m.b + rows.length * rh, w = W - m.l - m.r;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const mx = d3.max(rows, (r) => Math.abs(r.value)) || 1;
    const x = d3.scaleLinear().domain([0, mx]).range([0, w]);
    const row = g.selectAll("g.r").data(rows).join("g").attr("class", "r").attr("transform", (d, i) => `translate(0,${i * rh})`);
    row.append("text").attr("x", -10).attr("y", (d) => (d.note ? rh / 2 - 2 : rh / 2 + 4)).attr("text-anchor", "end").attr("fill", (d) => (d.highlight || !anyHi ? css("--text") : css("--text-2")))
      .attr("font-size", FS).attr("font-weight", (d) => (d.highlight ? 600 : 400)).text((d) => fitText(d.label, m.l - 16, FS, d.highlight ? 600 : 400));
    row.filter((d) => d.note).append("text").attr("x", -10).attr("y", rh / 2 + 12).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", FS - 1)
      .text((d) => fitText(d.note, m.l - 16, FS - 1));
    row.append("rect").attr("x", 0).attr("y", two ? 9 : 5).attr("height", rh - (two ? 18 : 10)).attr("width", (d) => Math.max(1, x(Math.abs(d.value)))).attr("rx", 1.5)
      .attr("fill", (d) => (d.highlight ? css("--accent") : d.color || (anyHi ? css("--neutral") : css("--text")))).attr("fill-opacity", (d) => (d.highlight || anyHi ? 1 : 0.78));
    row.append("text").attr("x", (d) => x(Math.abs(d.value)) + 6).attr("y", rh / 2 + 4).attr("fill", (d) => (d.highlight ? css("--accent-strong") : css("--text"))).attr("font-size", FS)
      .attr("font-weight", (d) => (d.highlight ? 700 : 500)).attr("font-variant-numeric", "tabular-nums").text((d) => fmtv(spec.fmt, d.value));
    row.append("rect").attr("x", -m.l).attr("width", W).attr("height", rh).attr("fill", "transparent")
      .on("mousemove", (ev, d) => tip(`<div class="tt-head">${R().esc(d.label)}</div><div class="tt-row">${R().esc(spec.valueLabel || "Value")}<b>${fmtv(spec.fmt, d.value)}</b></div>${d.sub ? `<div class="tt-sub">${R().esc(d.sub)}</div>` : ""}`, ev))
      .on("mouseleave", untip)
      .on("click", (ev, d) => { if (spec.onClick) spec.onClick(d); });
  }

  // --- vertical bars over time ----------------------------------------------------------------------------------------
  function barsTime(el, spec) {
    const pts = (spec.points || []).filter((p) => p.y != null);
    if (!pts.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const W = width(el), H = (spec.height || 220) + yTitleH(spec), m = { t: 26 + yTitleH(spec), r: 14, b: 26, l: 56 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    yTitle(g, spec, m, W);
    const x = d3.scaleBand().domain(pts.map((p) => p.x)).range([0, w]).padding(0.22);
    const lastP = pts[pts.length - 1];
    const y = d3.scaleLinear().domain([0, d3.max(pts, (p) => p.y) * 1.08 || 1]).nice().range([h, 0]);
    gridY(g, y, w, spec.fmt);
    const mk = spec.marker && spec.marker.x;
    g.selectAll("rect.b").data(pts).join("rect").attr("class", "b").attr("x", (d) => x(d.x)).attr("width", x.bandwidth())
      .attr("y", (d) => y(d.y)).attr("height", (d) => h - y(d.y)).attr("rx", 1.5)
      .attr("fill", (d) => (mk ? (d.x >= mk ? css("--accent") : css("--neutral")) : css("--text"))).attr("fill-opacity", (d) => (mk ? 1 : 0.78))
      .on("mousemove", (ev, d) => tip(`<div class="tt-head">${R().esc(xText(spec, d.x))}</div><div class="tt-row">${R().esc(spec.valueLabel || "Value")}<b>${fmtv(spec.fmt, d.y)}</b></div>`, ev))
      .on("mouseleave", untip);
    const every = Math.ceil(pts.length / Math.max(4, Math.floor(w / 60)));
    g.selectAll("text.xl").data(pts.filter((d, i) => i % every === 0)).join("text").attr("class", "xl").attr("x", (d) => x(d.x) + x.bandwidth() / 2)
      .attr("y", h + 16).attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", FS).text((d) => xText(spec, d.x));
    if (mk) {
      const first = pts.find((p) => p.x >= mk);
      if (first) {
        const xp = x(first.x) - x.step() * x.paddingInner() / 2;
        g.append("line").attr("x1", xp).attr("x2", xp).attr("y1", -10).attr("y2", h).attr("stroke", css("--text")).attr("stroke-opacity", 0.75).attr("stroke-dasharray", "3,3");
        halo(g.append("text").attr("x", xp + 5).attr("y", -12).attr("fill", css("--text")).attr("font-size", FS).attr("font-weight", 600).text(spec.marker.label || ""));
      }
    }
    // the latest bar carries its value
    halo(g.append("text").attr("x", x(lastP.x) + x.bandwidth()).attr("y", y(lastP.y) - 6).attr("text-anchor", "end")
      .attr("fill", mk && lastP.x >= mk ? css("--accent-strong") : css("--text")).attr("font-size", FS).attr("font-weight", 700).attr("font-variant-numeric", "tabular-nums").text(fmtv(spec.fmt, lastP.y)));
  }

  // --- vertical bars over categories (score bands, buckets) ----------------------------------------------------------
  function columns(el, spec) {
    const rows = (spec.rows || []).filter((r) => r.value != null);
    if (!rows.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const xt = spec.xlabel ? FS + 10 : 0;
    const W = width(el), H = (spec.height || 220) + yTitleH(spec) + xt, m = { t: 26 + yTitleH(spec), r: 14, b: 26 + xt, l: 56 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    yTitle(g, spec, m, W);
    const x = d3.scaleBand().domain(rows.map((r, i) => i)).range([0, w]).padding(0.18);
    const lo = Math.min(0, d3.min(rows, (r) => r.value)), hi = Math.max(0, d3.max(rows, (r) => r.value));
    const y = d3.scaleLinear().domain([lo * 1.08, hi * 1.08 || 1]).nice().range([h, 0]);
    gridY(g, y, w, spec.fmt);
    if (lo < 0) g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(0)).attr("y2", y(0)).attr("stroke", css("--text-2")).attr("stroke-width", 1.2);
    const anyHi = rows.some((r) => r.highlight);
    g.selectAll("rect.c").data(rows).join("rect").attr("class", "c").attr("x", (d, i) => x(i)).attr("width", x.bandwidth())
      .attr("y", (d) => y(Math.max(0, d.value))).attr("height", (d) => Math.max(0.5, Math.abs(y(d.value) - y(0)))).attr("rx", 1.5)
      .attr("fill", (d) => (d.highlight ? css("--accent") : anyHi ? css("--neutral") : css("--text"))).attr("fill-opacity", (d) => (d.highlight || anyHi ? 1 : 0.78))
      .on("mousemove", (ev, d) => tip(`<div class="tt-head">${R().esc(d.label)}</div><div class="tt-row">${R().esc(spec.valueLabel || "Value")}<b>${fmtv(spec.fmt, d.value)}</b></div>${d.sub ? `<div class="tt-sub">${R().esc(d.sub)}</div>` : ""}`, ev))
      .on("mouseleave", untip);
    const lw = d3.max(rows, (r) => textW(r.label, FS)) + 10;
    const every = Math.max(1, Math.ceil(rows.length / Math.max(2, Math.floor(w / lw))));
    g.selectAll("text.xl").data(rows.map((r, i) => ({ r, i })).filter((d) => d.i % every === 0)).join("text").attr("class", "xl")
      .attr("x", (d) => x(d.i) + x.bandwidth() / 2).attr("y", h + 16).attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", FS).text((d) => d.r.label);
    if (spec.xlabel) g.append("text").attr("x", w / 2).attr("y", h + 16 + FS + 8).attr("text-anchor", "middle").attr("fill", css("--text-2")).attr("font-size", FS).text(spec.xlabel);
    const i0 = rows.findIndex((r) => r.highlight);
    if (spec.split && spec.split.label && i0 > 0) {
      const xp = x(i0) - (x.step() * x.paddingInner()) / 2, tw = textW(spec.split.label, FS, 600), right = xp + 5 + tw <= w;
      g.append("line").attr("x1", xp).attr("x2", xp).attr("y1", -10).attr("y2", h).attr("stroke", css("--text")).attr("stroke-opacity", 0.75).attr("stroke-dasharray", "3,3");
      halo(g.append("text").attr("x", right ? xp + 5 : xp - 5).attr("text-anchor", right ? "start" : "end").attr("y", -12).attr("fill", css("--text")).attr("font-size", FS).attr("font-weight", 600).text(spec.split.label));
    }
  }

  // --- forecast band -----------------------------------------------------------------------------------------------
  function band(el, spec) {
    const act = (spec.actual || []).filter((p) => p.y != null), bd = spec.band || [];
    const endTxt = bd.length ? fmtv(spec.fmt, bd[bd.length - 1].p50) : "", rangeTxt = bd.length ? `${fmtv(spec.fmt, bd[bd.length - 1].p10)} to ${fmtv(spec.fmt, bd[bd.length - 1].p90)}` : "";
    const W = width(el), H = (spec.height || 250) + yTitleH(spec), m = { t: 24 + yTitleH(spec), r: Math.max(18, Math.ceil(Math.max(textW(endTxt, FS, 700), textW(rangeTxt, FS))) + 12), b: 26, l: 56 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    yTitle(g, spec, m, W);
    const xs = [...act.map((p) => parse(p.x)), ...bd.map((p) => parse(p.x))];
    const x = d3.scaleTime().domain(d3.extent(xs)).range([0, w]);
    const hi = d3.max([...act.map((p) => p.y), ...bd.map((p) => p.p90)]) * 1.06;
    const lo = Math.min(0, d3.min([...act.map((p) => p.y), ...bd.map((p) => p.p10)]));
    const y = d3.scaleLinear().domain([lo, hi]).nice().range([h, 0]);
    gridY(g, y, w, spec.fmt);
    timeAxis(g, x, h, Math.max(3, Math.floor(w / 90)));
    if (bd.length) {
      g.append("path").datum(bd).attr("fill", css("--accent")).attr("fill-opacity", 0.14)
        .attr("d", d3.area().x((d) => x(parse(d.x))).y0((d) => y(d.p10)).y1((d) => y(d.p90)).curve(d3.curveMonotoneX));
      g.append("path").datum(bd).attr("fill", "none").attr("stroke", css("--accent")).attr("stroke-width", 2).attr("stroke-dasharray", "5,3")
        .attr("d", d3.line().x((d) => x(parse(d.x))).y((d) => y(d.p50)).curve(d3.curveMonotoneX));
      const x0 = x(parse(bd[0].x));
      g.append("line").attr("x1", x0).attr("x2", x0).attr("y1", -6).attr("y2", h).attr("stroke", css("--text-2")).attr("stroke-dasharray", "2,3");
      g.append("text").attr("x", x0 + 5).attr("y", -10).attr("fill", css("--text")).attr("font-size", FS).attr("font-weight", 600).text(spec.splitLabel || "Forecast, with the likely range shaded");
    }
    if (act.length) {
      g.append("path").datum(act).attr("fill", "none").attr("stroke", css("--text")).attr("stroke-width", 2)
        .attr("d", d3.line().x((d) => x(parse(d.x))).y((d) => y(d.y)).curve(d3.curveMonotoneX));
      const la = act[act.length - 1];
      g.append("circle").attr("cx", x(parse(la.x))).attr("cy", y(la.y)).attr("r", 3.2).attr("fill", css("--text")).attr("stroke", css("--bg")).attr("stroke-width", 1.2);
      halo(g.append("text").attr("x", x(parse(la.x)) - 6).attr("y", y(la.y) - 9).attr("text-anchor", "end").attr("fill", css("--text")).attr("font-size", FS).attr("font-weight", 700)
        .attr("font-variant-numeric", "tabular-nums").text(`Actual ${fmtv(spec.fmt, la.y)}`));
    }
    if (bd.length) {
      const lb = bd[bd.length - 1], bx = x(parse(lb.x));
      g.append("text").attr("x", bx + 6).attr("y", y(lb.p50) + 4).attr("fill", css("--accent-strong")).attr("font-size", FS).attr("font-weight", 700).attr("font-variant-numeric", "tabular-nums").text(endTxt);
      g.append("text").attr("x", bx + 6).attr("y", y(lb.p50) + 4 + FS + 3).attr("fill", css("--text-2")).attr("font-size", FS).attr("font-variant-numeric", "tabular-nums").text(rangeTxt);
    }
    if (spec.check && spec.check.length) {
      g.selectAll("circle.chk").data(spec.check).join("circle").attr("class", "chk").attr("cx", (d) => x(parse(d.x))).attr("cy", (d) => y(d.y)).attr("r", 3)
        .attr("fill", css("--bg")).attr("stroke", css("--text")).attr("stroke-width", 1.4);
    }
    const pts = [...act.map((p) => ({ x: p.x, a: p.y })), ...bd.map((p) => ({ x: p.x, p10: p.p10, p50: p.p50, p90: p.p90 }))];
    g.append("rect").attr("width", w).attr("height", h).attr("fill", "transparent")
      .on("mousemove", (ev) => {
        const t = x.invert(d3.pointer(ev)[0]);
        let best = pts[0], bdist = Infinity;
        pts.forEach((p) => { const dd = Math.abs(parse(p.x) - t); if (dd < bdist) { bdist = dd; best = p; } });
        tip(best.a != null ? `<div class="tt-head">Week ending ${R().date(best.x)}</div><div class="tt-row">Actual<b>${fmtv(spec.fmt, best.a)}</b></div>`
          : `<div class="tt-head">Week ending ${R().date(best.x)}</div><div class="tt-row">P90<b>${fmtv(spec.fmt, best.p90)}</b></div><div class="tt-row">P50<b>${fmtv(spec.fmt, best.p50)}</b></div><div class="tt-row">P10<b>${fmtv(spec.fmt, best.p10)}</b></div>`, ev);
      })
      .on("mouseleave", untip);
  }

  // --- strip ---------------------------------------------------------------------------------------------------------
  function strip(el, spec) {
    const vals = (spec.values || []).filter((v) => v != null && isFinite(v)).sort((a, b) => a - b);
    const W = width(el), H = spec.height || 120, m = { t: 30, r: 24, b: 28, l: 24 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const all = spec.mark != null ? [...vals, spec.mark] : vals;
    const x = d3.scaleLinear().domain(d3.extent(all)).nice().range([0, w]);
    const ax = g.append("g").attr("transform", `translate(0,${h})`).call(d3.axisBottom(x).ticks(6).tickSize(4).tickFormat(axisFmt(spec.fmt)));
    ax.select(".domain").attr("stroke", css("--border-strong")); ax.selectAll("line").attr("stroke", css("--border-strong"));
    ax.selectAll("text").attr("fill", css("--muted")).attr("font-size", FS);
    const bins = {};
    vals.forEach((v) => { const k = Math.round(x(v) / 7); bins[k] = (bins[k] || 0) + 1; });
    const seen = {};
    g.selectAll("circle.s").data(vals).join("circle").attr("class", "s").attr("cx", (v) => x(v)).attr("cy", (v) => { const k = Math.round(x(v) / 7); seen[k] = (seen[k] || 0) + 1; return h - 6 - (seen[k] - 1) * 7; })
      .attr("r", 3).attr("fill", css("--text")).attr("fill-opacity", 0.45)
      .on("mousemove", (ev, v) => tip(`<div class="tt-row">${R().esc(spec.label || "Hospital")}<b>${fmtv(spec.fmt, v)}</b></div>`, ev)).on("mouseleave", untip);
    const med = d3.median(vals);
    if (med != null) {
      g.append("line").attr("x1", x(med)).attr("x2", x(med)).attr("y1", -4).attr("y2", h).attr("stroke", css("--text-2")).attr("stroke-dasharray", "3,3");
      const right = spec.mark != null && spec.mark > med;
      g.append("text").attr("x", x(med) + (right ? -5 : 5)).attr("y", -6).attr("text-anchor", right ? "end" : "start").attr("fill", css("--text-2")).attr("font-size", FS).text(`Median ${fmtv(spec.fmt, med)}`);
    }
    if (spec.mark != null) {
      g.append("line").attr("x1", x(spec.mark)).attr("x2", x(spec.mark)).attr("y1", -18).attr("y2", h).attr("stroke", css("--accent")).attr("stroke-width", 2);
      g.append("text").attr("x", x(spec.mark) + 6).attr("y", -20).attr("fill", css("--accent")).attr("font-size", FS).attr("font-weight", 600).text(`${spec.mark_label || "Us"} ${fmtv(spec.fmt, spec.mark)}`);
    }
  }

  // --- stacked bars over time -----------------------------------------------------------------------------------------
  function stack(el, spec) {
    const rows = spec.rows || [], keys = spec.keys || [];
    if (!rows.length) { el.innerHTML = `<p class="fig-note">No data.</p>`; return; }
    const lastRow = rows[rows.length - 1];
    const sqW = textW("\u25A0 ", FS, 700), valW = (k) => textW(fmtv(spec.fmt, lastRow[k] || 0), FS, 700);
    const W = width(el), H = (spec.height || 240) + yTitleH(spec), m = { t: 14 + yTitleH(spec), r: Math.min(W * 0.35, Math.ceil(d3.max(keys, (k) => sqW + textW(k, FS, 500) + 5 + valW(k)) || 0) + 20), b: 26, l: 56 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    yTitle(g, spec, m, W);
    const x = d3.scaleBand().domain(rows.map((r) => r.x)).range([0, w]).padding(0.2);
    const st = d3.stack().keys(keys).value((d, k) => d[k] || 0)(rows);
    const y = d3.scaleLinear().domain([0, d3.max(st[st.length - 1], (d) => d[1]) * 1.05 || 1]).nice().range([h, 0]);
    gridY(g, y, w, spec.fmt);
    const pal = spec.colors || palette();
    st.forEach((layer, i) => {
      g.selectAll(null).data(layer).join("rect").attr("x", (d) => x(d.data.x)).attr("width", x.bandwidth()).attr("y", (d) => y(d[1])).attr("height", (d) => Math.max(0, y(d[0]) - y(d[1])))
        .attr("fill", pal[i % pal.length]).attr("fill-opacity", 0.85)
        .on("mousemove", (ev, d) => tip(`<div class="tt-head">${R().esc(xText(spec, d.data.x))}</div>${keys.map((k, j) => `<div class="tt-row"><i style="background:${pal[j % pal.length]}"></i>${R().esc(k)}<b>${fmtv(spec.fmt, d.data[k] || 0)}</b></div>`).join("")}`, ev))
        .on("mouseleave", untip);
    });
    const every = Math.ceil(rows.length / Math.max(4, Math.floor(w / 60)));
    g.selectAll("text.xl").data(rows.filter((d, i) => i % every === 0)).join("text").attr("class", "xl").attr("x", (d) => x(d.x) + x.bandwidth() / 2)
      .attr("y", h + 16).attr("text-anchor", "middle").attr("fill", css("--muted")).attr("font-size", FS).text((d) => xText(spec, d.x));
    // each layer named with its latest value beside the last column
    const xl = x(lastRow.x) + x.bandwidth();
    const labs = st.map((layer, i) => { const d = layer[layer.length - 1]; const mid = (y(d[0]) + y(d[1])) / 2; return { i, k: keys[i], y0: mid, y: mid }; }).filter((l) => (lastRow[l.k] || 0) > 0);
    spread(labs, FS + 3, 5, h);
    labs.forEach((l) => {
      const col = pal[l.i % pal.length];
      g.append("path").attr("d", `M${xl + 2},${l.y0}L${xl + 10},${l.y}`).attr("fill", "none").attr("stroke", col).attr("stroke-opacity", 0.7);
      const t = g.append("text").attr("x", xl + 13).attr("y", l.y + 4).attr("font-size", FS).attr("fill", css("--text"));
      t.append("tspan").attr("fill", col).attr("font-weight", 700).text("\u25A0 ");
      t.append("tspan").attr("font-weight", 500).text(fitText(l.k, m.r - 18 - sqW - 5 - valW(l.k), FS, 500));
      t.append("tspan").attr("font-weight", 700).attr("dx", 5).text(fmtv(spec.fmt, lastRow[l.k] || 0));
    });
  }

  // --- heat matrix ---------------------------------------------------------------------------------------------------
  function heat(el, spec) {
    const rows = spec.rows || [], cols = spec.cols || [], vals = spec.values || [];
    const W = width(el), cw = Math.max(44, Math.min(110, (W - 180) / Math.max(1, cols.length))), rh = 28;
    const m = { t: 92, r: 8, b: 8, l: spec.labelWidth || 180 };
    const H = m.t + m.b + rows.length * rh;
    const svg = svgOf(el, m.l + m.r + cols.length * cw, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    svg.attr("width", Math.min(W, m.l + m.r + cols.length * cw));
    const mx = d3.max(vals.flat().filter((v) => v != null)) || 1;
    const col = d3.scaleLinear().domain([0, mx]).range([0, 1]);
    cols.forEach((c, j) => {
      g.append("text").attr("transform", `translate(${j * cw + cw / 2},-8) rotate(-38)`).attr("text-anchor", "start").attr("fill", css("--text-2")).attr("font-size", FS).text(c);
    });
    rows.forEach((r, i) => {
      g.append("text").attr("x", -10).attr("y", i * rh + rh / 2 + 4).attr("text-anchor", "end").attr("fill", css("--text-2")).attr("font-size", FS).text(r);
      cols.forEach((c, j) => {
        const v = vals[i] ? vals[i][j] : null;
        const cell = g.append("rect").attr("x", j * cw + 1).attr("y", i * rh + 1).attr("width", cw - 2).attr("height", rh - 2).attr("rx", 1.5)
          .attr("fill", v == null ? css("--surface-2") : css("--accent")).attr("fill-opacity", v == null ? 1 : 0.08 + 0.85 * col(v));
        cell.on("mousemove", (ev) => tip(`<div class="tt-head">${R().esc(r)}</div><div class="tt-row">${R().esc(c)}<b>${fmtv(spec.fmt, v)}</b></div>`, ev)).on("mouseleave", untip);
        if (v != null && cw >= 46) {
          g.append("text").attr("x", j * cw + cw / 2).attr("y", i * rh + rh / 2 + 4).attr("text-anchor", "middle").attr("pointer-events", "none")
            .attr("fill", col(v) > 0.55 ? "#fff" : css("--text")).attr("font-size", FS).text(fmtv(spec.fmt, v));
        }
      });
    });
  }

  // --- waterfall -----------------------------------------------------------------------------------------------------
  function waterfall(el, spec) {
    const steps = spec.steps || [];
    const W = width(el), H = spec.height || 260, m = { t: 20, r: 12, b: 58, l: 60 };
    const w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    let run = 0;
    const bars_ = steps.map((s) => {
      if (s.total) { const b = { ...s, y0: 0, y1: s.value }; run = s.value; return b; }
      const b = { ...s, y0: run, y1: run + s.value }; run += s.value; return b;
    });
    const x = d3.scaleBand().domain(steps.map((s) => s.label)).range([0, w]).padding(0.25);
    const y = d3.scaleLinear().domain([0, d3.max(bars_, (b) => Math.max(b.y0, b.y1)) * 1.06]).nice().range([h, 0]);
    gridY(g, y, w, spec.fmt);
    g.selectAll("rect.w").data(bars_).join("rect").attr("x", (d) => x(d.label)).attr("width", x.bandwidth())
      .attr("y", (d) => y(Math.max(d.y0, d.y1))).attr("height", (d) => Math.max(1, Math.abs(y(d.y0) - y(d.y1)))).attr("rx", 1.5)
      .attr("fill", (d) => (d.total ? css("--text") : d.value < 0 ? css("--accent") : css("--good"))).attr("fill-opacity", (d) => (d.total ? 0.85 : 0.9))
      .on("mousemove", (ev, d) => tip(`<div class="tt-head">${R().esc(d.label)}</div><div class="tt-row">${d.total ? "Total" : "Change"}<b>${fmtv(spec.fmt, d.value)}</b></div>`, ev)).on("mouseleave", untip);
    g.selectAll("text.v").data(bars_).join("text").attr("class", "v").attr("x", (d) => x(d.label) + x.bandwidth() / 2).attr("y", (d) => y(Math.max(d.y0, d.y1)) - 5)
      .attr("text-anchor", "middle").attr("fill", css("--text")).attr("font-size", FS).text((d) => fmtv(spec.fmt, d.value));
    g.selectAll("text.l").data(bars_).join("text").attr("class", "l").attr("text-anchor", "middle").attr("fill", css("--text-2")).attr("font-size", FS)
      .each(function (d) {
        const words = String(d.label).split(" "), t = d3.select(this);
        const lines = []; let cur = "";
        words.forEach((wd) => { if (cur.trim() && textW((cur + " " + wd).trim(), FS) > Math.max(60, x.bandwidth() + 14)) { lines.push(cur.trim()); cur = wd; } else cur += " " + wd; });
        lines.push(cur.trim());
        lines.slice(0, 3).forEach((ln, i) => t.append("tspan").attr("x", x(d.label) + x.bandwidth() / 2).attr("y", h + 16 + i * (FS + 2)).text(ln));
      });
  }

  // --- dumbbell ------------------------------------------------------------------------------------------------------
  function dumbbell(el, spec) {
    const rows = spec.rows || [];
    const vt = (r) => `${fmtv(spec.fmt, r.from)} \u2192 ${fmtv(spec.fmt, r.to)}`;
    const two = rows.some((r) => r.note);
    const W = width(el), rh = two ? 40 : 30, m = { t: 30, r: Math.ceil(d3.max(rows, (r) => textW(vt(r), FS, 600)) || 40) + 16, b: 8, l: spec.labelWidth || Math.min(Math.max(160, W * 0.42), 320, Math.ceil(d3.max(rows, (r) => Math.max(textW(r.label, FS), textW(r.note || "", FS - 1))) || 100) + 14) };
    const H = m.t + m.b + rows.length * rh, w = W - m.l - m.r;
    const svg = svgOf(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const all = rows.flatMap((r) => [r.from, r.to]);
    const x = d3.scaleLinear().domain([Math.min(0, d3.min(all)), d3.max(all) * 1.05]).nice().range([0, w]);
    rows.forEach((r, i) => {
      const yy = i * rh + rh / 2;
      const lab = fitText(r.label, m.l - 14, FS);
      const lt = g.append("text").attr("x", -10).attr("y", r.note ? yy - 2 : yy + 4).attr("text-anchor", "end").attr("fill", css("--text")).attr("font-size", FS).text(lab);
      if (lab !== r.label) lt.append("title").text(r.label);
      if (r.note) g.append("text").attr("x", -10).attr("y", yy + 12).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", FS - 1).text(fitText(r.note, m.l - 14, FS - 1));
      g.append("line").attr("x1", x(r.from)).attr("x2", x(r.to)).attr("y1", yy).attr("y2", yy).attr("stroke", css("--border-strong")).attr("stroke-width", 2);
      g.append("circle").attr("cx", x(r.from)).attr("cy", yy).attr("r", 4.5).attr("fill", css("--neutral"));
      g.append("circle").attr("cx", x(r.to)).attr("cy", yy).attr("r", 4.5).attr("fill", css("--accent"));
      const t = g.append("text").attr("x", Math.max(x(r.from), x(r.to)) + 10).attr("y", yy + 4).attr("font-size", FS).attr("font-variant-numeric", "tabular-nums");
      t.append("tspan").attr("fill", css("--text-2")).text(`${fmtv(spec.fmt, r.from)} \u2192 `);
      t.append("tspan").attr("fill", css("--accent-strong")).attr("font-weight", 700).text(fmtv(spec.fmt, r.to));
    });
    // name the two dots on the first row instead of a color key
    if (rows.length) {
      const r0 = rows[0], a = x(r0.from), b = x(r0.to), left = a <= b;
      g.append("text").attr("x", a).attr("y", -6).attr("text-anchor", left ? "end" : "start").attr("dx", left ? 6 : -6).attr("fill", css("--text-2")).attr("font-size", FS).text(spec.fromLabel || "Before");
      g.append("text").attr("x", b).attr("y", -6).attr("text-anchor", left ? "start" : "end").attr("dx", left ? -6 : 6).attr("fill", css("--accent-strong")).attr("font-size", FS).attr("font-weight", 600).text(spec.toLabel || "After");
    }
  }

  // --- funnel --------------------------------------------------------------------------------------------------------
  function funnel(el, spec) {
    const rows = spec.rows || [];
    const mx = d3.max(rows, (r) => r.value) || 1;
    el.innerHTML = `<div class="funnel">${rows.map((r) => `
      <div class="fn-row"><div class="fn-label">${R().esc(r.label)}${r.sub ? `<span>${R().esc(r.sub)}</span>` : ""}</div>
      <div class="fn-bar"><i style="width:${(100 * r.value / mx).toFixed(1)}%;${r.color ? `background:${r.color}` : ""}"></i></div>
      <div class="fn-val">${fmtv(spec.fmt, r.value)}</div></div>`).join("")}</div>`;
  }

  // --- table ---------------------------------------------------------------------------------------------------------
  function table(el, spec) {
    const cols = spec.columns || [], rows = spec.rows || [];
    el.innerHTML = `<div class="table-wrap"><table class="data-table compact"><thead><tr>${cols.map((c) => `<th class="${c.num ? "num" : ""}">${R().esc(c.label)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td class="${c.num ? "num" : ""}">${c.fmt ? fmtv(c.fmt, r[c.key]) : R().esc(r[c.key])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }

  const KINDS = { line, curves, bars, bars_time: barsTime, columns, band, strip, stack, heat, waterfall, dumbbell, funnel, table };
  function render(el, spec) {
    if (!el || !spec) return;
    const fn = KINDS[spec.kind];
    if (!fn) { el.innerHTML = `<p class="fig-note">Unknown chart kind ${R().esc(spec.kind)}</p>`; return; }
    try { fn(el, spec); } catch (e) { console.error(e); el.innerHTML = `<p class="fig-note">This chart could not be drawn.</p>`; }
  }
  window.RCMCharts = { render, palette, KINDS };
})();
