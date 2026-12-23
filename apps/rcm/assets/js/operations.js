/* Operational Intelligence: what each revenue cycle team should work on today. One ranked list across the work queues takes the
   place of the Epic work queue reports and the Excel logs; the chapters after it cover the queues, the DNFB board,
   authorizations for the next three weeks, denials and appeals, AR follow-up, patient balances, payer escalations
   and team capacity. Rows open the account drawer; rows, charts and tiles can be right-clicked to ask Copilot.
   Charts colour themselves with CSS variables, so they follow the theme even when this tab is not re-drawn. */
(function () {
  "use strict";
  const R = () => window.RCM;
  const VIEW = "oi";
  const DAY = 864e5;
  const PAGE = 25;
  const FIRST = 10;

  // Filters and paging survive re-renders (theme, resize, role).
  const S = {
    wl: { team: "", queue: "", fac: "", payer: "", q: "", due: false, sort: "rank", dir: 1, shown: FIRST },
    auth: { day: "", status: "", shown: 12 },
    den: { cat: "", stage: "", shown: 12 },
    ar: { mode: "", shown: 12 },
    pt: { wq: "", shown: 10 },
  };
  let C = null;
  let figN = 0;

  // --- formatting and small helpers ----------------------------------------------------------------------------
  const esc = (s) => R().esc(s);
  const num = (v, d) => R().num(v, d);
  const usd = (v, d) => R().usd(v, d);
  const p0 = (v) => R().pct(v, 0);
  const p1 = (v) => R().pct(v, 1);
  const usd0 = (v) => (v == null || isNaN(v) ? "—" : `${v < 0 ? "−" : ""}$${Math.round(Math.abs(v)).toLocaleString("en-US")}`);
  const sum = (arr, f) => (arr || []).reduce((s, x) => s + (Number(f(x)) || 0), 0);
  const uniq = (arr) => Array.from(new Set(arr));
  const signed = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${num(Math.abs(v))}`;
  const cap = (s) => String(s || "").charAt(0).toUpperCase() + String(s || "").slice(1);
  const times = (v) => `${Number(v.toFixed(2))} times`;
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const addDays = (s, n) => { const d = R().parseDate(s); d.setDate(d.getDate() + n); return iso(d); };
  const dayDiff = (a, b) => Math.round((R().parseDate(b) - R().parseDate(a)) / DAY);
  const figNo = () => ++figN;
  const usdTick = (v) => R().usd(v, Math.abs(v) >= 1e6 && Math.abs(v) % 1e6 === 0 ? 0 : undefined);
  const facShort = (code) => String(R().facName(code)).replace(/^Contoso\s+/, "").replace(/\s+Hospital$/, "");
  const isVisit = (it) => Number(it.account_id) < 4e9;
  const listJoin = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a[a.length - 1]}`);
  const isNeed = (status) => !/^(approved|not required)$/i.test(String(status || ""));

  // "Denials - Clinical (medical necessity and level of care)" becomes "Clinical denials"; "HB - Claim edits" becomes "Claim edits".
  function shortQueue(name) {
    let s = String(name || "");
    const i = s.indexOf(" - "), prefix = i >= 0 ? s.slice(0, i) : "";
    if (i >= 0) s = s.slice(i + 3);
    s = s.replace(/\s*\([^)]*\)\s*$/, "");
    return cap(/^denials$/i.test(prefix) ? `${s} denials` : s);
  }
  function dueText(d) {
    if (d == null || isNaN(d)) return "";
    if (d < 0) return `${num(-d)} day${d === -1 ? "" : "s"} past`;
    if (d === 0) return "due today";
    return `${num(d)} day${d === 1 ? "" : "s"} left`;
  }
  // Short date, with the year when it differs from the as-of year.
  function dShort(s) {
    if (!s) return "—";
    const d = R().parseDate(s), y = R().parseDate(C.meta.as_of).getFullYear();
    return d.getFullYear() === y ? R().dateShort(s) : R().date(s);
  }
  function patientCell(name, linked, sub) {
    return `<span class="ops-name">${esc(name)}</span>${linked ? ` <span class="badge-linked">Epic chart</span>` : ""}${sub ? `<span class="wl-sub">${esc(sub)}</span>` : ""}`;
  }
  function serviceCell(payer, code, desc) {
    return `${payer ? `${esc(payer)} · ` : ""}<span class="mono" title="${esc(desc || "")}">${esc(code || "")}</span>${desc ? `<span class="wl-sub ops-clip ops-desc" title="${esc(desc)}">${esc(desc)}</span>` : ""}`;
  }
  function stepHtml(next, why, alt) {
    return `<span class="ops-next-k">Next step</span><span class="ops-next">${esc(next)}</span>${why ? `<span class="ops-why"> · ${esc(why)}</span>` : ""}${alt ? `<span class="ops-why ops-alt-i"> · ${esc(alt)}</span>` : ""}`;
  }
  function deadlineKind(it) {
    const q = `${it.queue} ${it.team}`;
    if (isVisit(it)) return "visit date";
    if (/denial|appeal/i.test(q)) return "appeal deadline";
    if (/underpay|variance/i.test(q)) return "dispute deadline";
    if (/self-pay|patient financial/i.test(q)) return "next statement";
    return "filing limit";
  }
  function tip(head, rows, sub) {
    return `<div class="tt-head">${esc(head)}</div>${(rows || []).map(([k, v]) => `<div class="tt-row">${esc(k)}<b>${esc(v)}</b></div>`).join("")}${sub ? `<div class="tt-sub">${esc(sub)}</div>` : ""}`;
  }
  function onTip(sel, fn) {
    return sel.on("mousemove", (ev, d) => R().showTip(ev, fn(d))).on("mouseleave", () => R().hideTip());
  }
  function safe(name, fn) {
    try { fn(); } catch (e) { console.error(`Operations, ${name}:`, e); }
  }
  function askHead(sel, ctx) {
    const el = typeof sel === "string" ? document.querySelector(sel) : sel;
    if (el) R().bindAsk(el.querySelector(".card-head") || el, Object.assign({ kind: "Figure" }, ctx));
  }
  function chapter(id, n, short, title, desc, caveat) {
    return R().chapter({ view: VIEW, id, num: n, short, title, desc, caveat });
  }
  function openItem(it) {
    if (!it || !window.RCMDrawer) return;
    window.RCMDrawer.open(it.account_id, { patient_name: it.patient_name, service: it.service, service_desc: it.service_desc, payer: it.payer,
      service_date: it.service_date, reason: it.reason, queue: it.queue });
  }
  function itemAsk(it) {
    const rank = C.rank.get(it.item_id), n = C.items.length, kind = deadlineKind(it);
    return {
      kind: "Work item",
      title: `${it.patient_name} · ${shortQueue(it.queue)}`,
      sub: `Rank ${num(rank)} of ${num(n)} · ${usd0(it.expected_value)} expected value · ${kind} ${R().dateShort(it.deadline)}`,
      context: `Work item ${it.item_id} in ${it.wq_id} ${it.queue}, team ${it.team}. Patient ${it.patient_name}${it.chart_linked ? " (Epic chart linked)" : ""}, ` +
        `${isVisit(it) ? "scheduled visit" : "account"} ${it.account_id} at ${R().facName(it.facility_code)}, ${it.patient_class}, payer ${it.payer}, ` +
        `${it.service} ${it.service_desc}, service date ${it.service_date}. Amount ${R().usdFull(it.amount)}, chance that working it pays ${p0(it.probability)}, ` +
        `expected value ${R().usdFull(it.expected_value)}, priority score ${num(it.priority)}, rank ${rank} of ${n} ranked items. ` +
        `${cap(kind)} ${it.deadline} (${dueText(it.days_left)}). Reason: ${it.reason}. Next step: ${it.next_step}. Data as of ${C.meta.as_of}.`,
      prompts: [
        "Draft the next step for this account.",
        `Why is this item ranked number ${rank}?`,
        `What happens if nobody works it before the ${kind} on ${R().date(it.deadline)}?`,
        `Which other open items share the payer ${it.payer} and this reason?`,
      ],
    };
  }

  // --- SVG helpers (colours are CSS variables so a theme switch needs no redraw) -----------------------------------
  function width(el, min) {
    return Math.max(min || 260, Math.floor(el.clientWidth || (el.parentNode && el.parentNode.clientWidth) || 640));
  }
  function mkSvg(el, w, h) {
    el.innerHTML = "";
    return d3.select(el).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h)
      .attr("font-size", 12).style("font-family", "var(--font)").style("overflow", "visible");
  }
  function gridY(g, y, w, f, n) {
    const t = y.ticks(n || 4);
    g.append("g").selectAll("line").data(t).join("line").attr("x1", 0).attr("x2", w).attr("y1", (d) => y(d)).attr("y2", (d) => y(d)).style("stroke", "var(--grid)");
    g.append("g").selectAll("text").data(t).join("text").attr("x", -8).attr("y", (d) => y(d) + 3.5).attr("text-anchor", "end").attr("font-size", 12)
      .style("fill", "var(--muted)").text(f);
  }
  function xTime(g, x, h, n, f) {
    const a = g.append("g").attr("transform", `translate(0,${h})`).call(d3.axisBottom(x).ticks(n).tickSize(4).tickFormat(f || ((d) => R().dateShort(d))));
    a.attr("font-family", null).attr("font-size", null);
    a.select(".domain").style("stroke", "var(--border-strong)");
    a.selectAll("line").style("stroke", "var(--border-strong)");
    a.selectAll("text").attr("font-size", 12).style("fill", "var(--muted)");
  }
  function hoverX(g, w, h, x, keys, html) {
    const cross = g.append("line").attr("y1", 0).attr("y2", h).style("stroke", "var(--text-2)").style("stroke-opacity", 0);
    g.append("rect").attr("width", w).attr("height", h).style("fill", "transparent")
      .on("mousemove", (ev) => {
        const t = x.invert(d3.pointer(ev)[0]);
        let best = keys[0], bd = Infinity;
        keys.forEach((k) => { const dd = Math.abs(R().parseDate(k) - t); if (dd < bd) { bd = dd; best = k; } });
        const xp = x(R().parseDate(best));
        cross.attr("x1", xp).attr("x2", xp).style("stroke-opacity", 0.45);
        R().showTip(ev, html(best));
      })
      .on("mouseleave", () => { cross.style("stroke-opacity", 0); R().hideTip(); });
  }

  // Widest rendered width of some labels, for sizing a label column.
  function textWidth(svg, labels, size, weight) {
    const g = svg.append("g").style("visibility", "hidden");
    let mx = 0;
    labels.forEach((t) => { const n = g.append("text").attr("font-size", size).attr("font-weight", weight || 400).text(t).node(); mx = Math.max(mx, n.getComputedTextLength()); });
    g.remove();
    return Math.ceil(mx);
  }
  // Text with a halo in the background colour, so labels stay legible over lines.
  function haloText(g, x, y, text, anchor, fill, weight) {
    return g.append("text").attr("x", x).attr("y", y).attr("text-anchor", anchor || "start").attr("font-size", 12).attr("font-weight", weight || 400)
      .style("fill", fill || "var(--text)").style("stroke", "var(--bg)").style("stroke-width", 3).style("stroke-linejoin", "round").style("paint-order", "stroke").text(text);
  }

  // --- derived data, computed once per render ------------------------------------------------------------------
  function flows(rows, asOf) {
    const end = R().parseDate(asOf);
    const all = uniq(rows.map((r) => r.week)).sort();
    const totals = new Map(all.map((w) => [w, 0]));
    rows.forEach((r) => totals.set(r.week, totals.get(r.week) + (r.n || 0)));
    // Full weeks only: drop a week that ends after the as-of day, and a first week that only partly falls in the window.
    let weeks = all.filter((w) => R().parseDate(w) <= end);
    if (weeks.length > 3) {
      const med = d3.median(weeks.slice(1).map((w) => totals.get(w)));
      if (totals.get(weeks[0]) < 0.7 * med) weeks = weeks.slice(1);
    }
    const by = new Map();
    rows.forEach((r) => {
      if (!by.has(r.wq_id)) by.set(r.wq_id, new Map());
      const m = by.get(r.wq_id), o = m.get(r.week) || { in: 0, out: 0 };
      o[r.kind === "out" ? "out" : "in"] += r.n || 0;
      m.set(r.week, o);
    });
    const out = new Map();
    by.forEach((m, wq) => out.set(wq, weeks.map((w) => ({ week: w, in: (m.get(w) || {}).in || 0, out: (m.get(w) || {}).out || 0 }))));
    return { weeks, by: out };
  }
  const netLast = (series, n) => sum((series || []).slice(-n), (w) => w.in - w.out);

  function dnfbStats(D, meta) {
    const rows = (D.mid || {}).dnfb || [];
    if (!rows.length) return null;
    const byDate = d3.group(rows, (r) => r.date);
    const dates = Array.from(byDate.keys()).sort();
    const last = dates[dates.length - 1];
    const first = dates.find((d) => d >= addDays(meta.as_of || last, -120)) || dates[0];
    const today = byDate.get(last), start = byDate.get(first);
    const top = today.slice().sort((a, b) => b.dnfb_amt - a.dnfb_amt)[0];
    const topStart = start.find((r) => r.facility_code === top.facility_code);
    return {
      last, first, today, total: sum(today, (r) => r.dnfb_amt), startTotal: sum(start, (r) => r.dnfb_amt),
      top: top.facility_code, topToday: top.dnfb_amt, topStart: topStart ? topStart.dnfb_amt : null,
      daily: dates.filter((d) => d >= first).map((d) => ({ m: d, v: sum(byDate.get(d), (r) => r.dnfb_amt) })),
      rows: rows.filter((r) => r.date >= first),
    };
  }
  function authStats(D) {
    const sc = D.sched || {}, st = sc.by_status || [];
    const need = st.filter((s) => isNeed(s.auth_status_today));
    return {
      total: sc.total, st, need, needN: sum(need, (s) => s.n), needAmt: sum(need, (s) => s.amt), needRisk: sum(need, (s) => s.risk),
      days: uniq((sc.by_day || []).map((r) => r.service_date)).sort(),
      notStarted: st.find((s) => /not started/i.test(s.auth_status_today)) || { n: 0, amt: 0, risk: 0 },
      pending: st.find((s) => /pending/i.test(s.auth_status_today)) || { n: 0, amt: 0, risk: 0 },
    };
  }
  function derive() {
    const D = R().DATA || {}, meta = D.meta || {}, work = D.work || {};
    const queues = (work.queues || []).slice().sort((a, b) => String(a.wq_id).localeCompare(String(b.wq_id)));
    const items = (work.items || []).slice().sort((a, b) => (b.priority || 0) - (a.priority || 0));
    return {
      D, meta, queues, items,
      rank: new Map(items.map((it, i) => [it.item_id, i + 1])),
      byId: new Map(items.map((it) => [it.item_id, it])),
      hay: new Map(items.map((it) => [it.item_id, [it.patient_name, it.account_id, it.payer, it.service, it.service_desc, it.reason, it.next_step,
        it.queue, it.team, it.wq_id, R().facName(it.facility_code), it.patient_class].join(" ").toLowerCase()])),
      tot: { items: sum(queues, (q) => q.items), amount: sum(queues, (q) => q.amount), ev: sum(queues, (q) => q.ev), due7: sum(queues, (q) => q.due7) },
      teams: uniq(queues.map((q) => q.team)),
      flow: flows(work.flow || [], meta.as_of),
      maxEv: d3.max(items, (it) => it.expected_value) || 1,
      dnfb: dnfbStats(D, meta),
      auth: authStats(D),
    };
  }

  // --- hero -------------------------------------------------------------------------------------------------------
  function hero() {
    const t = C.tot, top50 = C.items.slice(0, 50), ev50 = sum(top50, (it) => it.expected_value);
    const byTeam = d3.rollups(top50, (v) => v.length, (it) => it.team).sort((a, b) => b[1] - a[1]);
    const h = document.getElementById("opsHeadline"), l = document.getElementById("opsLede");
    if (h) h.textContent = `${num(t.items)} open work items hold ${usd(t.amount)}; ${num(t.due7)} are due this week or overdue`;
    if (l) {
      l.innerHTML = `Every item in the ${C.queues.length} work queues, ranked by expected value. Today's top 50 are worth <b>${esc(usd(ev50))}</b>` +
        `${byTeam.length ? `, and ${esc(byTeam[0][0])} owns ${byTeam[0][1]} of them` : ""}.`;
    }
  }

  // --- KPI strip ----------------------------------------------------------------------------------------------------
  function kpiTile(t) {
    return `<div class="kpi" data-kpi="${esc(t.id)}">
      <div class="kpi-label">${esc(t.label)}</div>
      <div class="kpi-value">${esc(t.value)}</div>
      <div class="kpi-row">${t.delta ? `<span class="delta ${t.cls || "flat"}">${esc(t.delta)}</span>` : ""}<span class="kpi-sub">${esc(t.sub || "")}</span></div>
      <div class="spark" data-spark="${esc(t.id)}" data-h="24" data-tiny="1"></div>
      <div class="kpi-note">${esc(t.note || "")}</div>
    </div>`;
  }
  // the tiles draw these small (data-tiny) and the strip's detail panel draws them tall (data-h)
  function miniBars(el, vals, opts) {
    const tiny = el.dataset.tiny === "1";
    const o = opts || {}, w = width(el, tiny ? 40 : 120), h = +el.dataset.h || 54, m = tiny ? { t: 2, r: 1, b: 1, l: 1 } : { t: 14, r: 2, b: 2, l: 2 };
    const svg = mkSvg(el, w, h);
    if (!vals.length) return;
    const x = d3.scaleBand().domain(d3.range(vals.length)).range([m.l, w - m.r]).padding(o.pad == null ? 0.22 : o.pad);
    const y = d3.scaleLinear().domain([0, d3.max(vals, (d) => d.v) || 1]).range([h - m.b, m.t]);
    onTip(svg.selectAll("rect").data(vals).join("rect").attr("x", (d, i) => x(i)).attr("width", x.bandwidth()).attr("rx", 1)
      .attr("y", (d) => y(d.v)).attr("height", (d) => Math.max(1, y(0) - y(d.v)))
      .style("fill", (d) => (d.hi ? "var(--accent)" : "var(--text)")).style("fill-opacity", (d) => (d.hi ? 1 : d.mute ? 0.2 : 0.5)), (d) => d.tip);
    const hi = vals.findIndex((d) => d.hi);
    if (hi >= 0 && o.label && !tiny) {
      const cx = x(hi) + x.bandwidth() / 2;
      svg.append("text").attr("x", cx).attr("y", y(vals[hi].v) - 4).attr("text-anchor", cx < w * 0.25 ? "start" : cx > w * 0.75 ? "end" : "middle")
        .attr("font-size", 12).attr("font-weight", 600).style("fill", "var(--accent)").text(o.label);
    }
  }
  function miniLine(el, vals, opts) {
    const tiny = el.dataset.tiny === "1";
    const o = opts || {}, w = width(el, tiny ? 40 : 120), h = +el.dataset.h || 54, m = tiny ? { t: 3, r: 3, b: 3, l: 1 } : { t: 14, r: 4, b: 4, l: 2 };
    const svg = mkSvg(el, w, h);
    if (vals.length < 2) return;
    const x = d3.scaleLinear().domain(d3.extent(vals, (d) => d.x)).range([m.l, w - m.r]);
    let lo = d3.min(vals, (d) => d.v), hi = d3.max(vals, (d) => d.v);
    if (o.zero) { lo = Math.min(0, lo); hi = Math.max(0, hi); }
    if (hi === lo) hi = lo + 1;
    const y = d3.scaleLinear().domain([lo, hi]).range([h - m.b, m.t]);
    const col = o.color || "var(--text)";
    if (o.zero) svg.append("line").attr("x1", m.l).attr("x2", w - m.r).attr("y1", y(0)).attr("y2", y(0)).style("stroke", "var(--border-strong)").style("stroke-dasharray", "2,2");
    svg.append("path").datum(vals).attr("d", d3.area().x((d) => x(d.x)).y0(y(o.zero ? 0 : lo)).y1((d) => y(d.v)).curve(d3.curveMonotoneX)).style("fill", col).style("fill-opacity", 0.09);
    svg.append("path").datum(vals).attr("d", d3.line().x((d) => x(d.x)).y((d) => y(d.v)).curve(d3.curveMonotoneX)).style("fill", "none").style("stroke", col).style("stroke-width", 1.7);
    if (o.mark && !tiny) {
      const mx = x(o.mark.x), my = y(o.mark.v);
      svg.append("line").attr("x1", mx).attr("x2", mx).attr("y1", m.t - 2).attr("y2", h - m.b).style("stroke", "var(--accent)").style("stroke-dasharray", "3,2");
      svg.append("circle").attr("cx", mx).attr("cy", my).attr("r", 2.8).style("fill", "var(--accent)");
      svg.append("text").attr("x", mx + 5).attr("y", m.t - 3).attr("font-size", 12).attr("font-weight", 600).style("fill", "var(--accent)").text(o.mark.label);
    }
    const last = vals[vals.length - 1];
    svg.append("circle").attr("cx", x(last.x)).attr("cy", y(last.v)).attr("r", 2.6).style("fill", col);
    if (o.end && !tiny) svg.append("text").attr("x", w - m.r).attr("y", Math.max(9, y(last.v) - 6)).attr("text-anchor", "end").attr("font-size", 12).attr("font-weight", 600).style("fill", col).text(o.end);
    if (vals[0].tip && !tiny) {
      svg.append("rect").attr("width", w).attr("height", h).style("fill", "transparent")
        .on("mousemove", (ev) => { const xv = x.invert(d3.pointer(ev)[0]); const d = vals.reduce((a, b) => (Math.abs(b.x - xv) < Math.abs(a.x - xv) ? b : a)); R().showTip(ev, d.tip); })
        .on("mouseleave", () => R().hideTip());
    }
  }

  function kpis() {
    const el = document.getElementById("opsKpis");
    if (!el) return;
    const t = C.tot, nq = C.queues.length, asOf = C.meta.as_of, tiles = [];

    // 1. Open items, with the backlog change in the queues that have weekly counts
    const flowQ = Array.from(C.flow.by.keys()), weeks = C.flow.weeks;
    let run = 0;
    const weekly = weeks.map((wk, i) => {
      const inn = sum(flowQ, (q) => C.flow.by.get(q)[i].in), out = sum(flowQ, (q) => C.flow.by.get(q)[i].out);
      run += inn - out;
      return { x: i, v: run, net: inn - out, tip: tip(`Week ending ${R().date(wk)}`, [["Items in", num(inn)], ["Items out", num(out)], [`Change since ${R().dateShort(weeks[0])}`, signed(run)]]) };
    });
    const net4 = sum(weekly.slice(-4), (w) => w.net);
    tiles.push({
      id: "ops-open", label: "Open work items", value: num(t.items),
      delta: flowQ.length ? signed(net4) : "", cls: net4 > 0 ? "bad" : net4 < 0 ? "good" : "flat",
      sub: flowQ.length ? `net in 4 weeks, ${flowQ.length} queues with weekly counts` : "",
      note: `In ${nq} work queues owned by ${C.teams.length} teams`,
      draw: (sp) => miniLine(sp, weekly, { zero: true, color: run > 0 ? "var(--accent)" : "var(--text)", end: weeks.length ? `${signed(run)} since ${R().dateShort(weeks[0])}` : "" }),
      concern: net4 > 0 ? 0.8 : -0.3, section: "ops-queues",
      why: flowQ.length ? `The queues with weekly counts took in <b>${signed(net4)}</b> more items than they closed in the last four weeks.` : "",
      caption: flowQ.length ? `Items added minus items closed each week, in the ${flowQ.length} queues with weekly counts. Orange bars above the line are weeks the backlog grew; gray bars below it, weeks it shrank.` : "",
      spec: () => ({ kind: "columns", fmt: "num", height: 200, valueLabel: "Added minus closed", ylabel: `Change in open items each week, ${flowQ.length} queues with weekly counts`,
        rows: weekly.map((wk, i) => { const inn = sum(flowQ, (q) => C.flow.by.get(q)[i].in), out = sum(flowQ, (q) => C.flow.by.get(q)[i].out);
          return { label: R().dateShort(weeks[i]), value: wk.net, highlight: wk.net > 0, sub: `Week ending ${R().date(weeks[i])}: ${num(inn)} added, ${num(out)} closed` }; }) }),
      ask: { kind: "KPI", title: "Open work items", sub: `${num(t.items)} items · ${usd(t.amount)}`,
        context: `Open work items: ${num(t.items)} in ${nq} work queues, worth ${usd(t.amount)}; ${num(t.due7)} due within 7 days or overdue. In the ${flowQ.length} queues with weekly counts, items in minus items out over the last 4 full weeks: ${signed(net4)}; since ${weeks[0] || "the start"}: ${signed(run)}. Data as of ${asOf}.`,
        prompts: ["Which work queues are growing faster than the teams clear them?", "How many items did each team close last week?", "Where would one more person bring the backlog down fastest?"] },
    });

    // 2. Dollars in the queues
    const byAmt = C.queues.slice().sort((a, b) => b.amount - a.amount);
    const topQ = byAmt[0] || {};
    tiles.push({
      id: "ops-dollars", label: "Dollars in work queues", value: usd(t.amount), sub: `${usd(t.ev)} expected value`,
      note: topQ.queue ? `${shortQueue(topQ.queue)} holds ${p0(topQ.amount / (t.amount || 1))}` : "",
      draw: (sp) => miniBars(sp, byAmt.map((q, i) => ({ v: q.amount, hi: i === 0, tip: tip(shortQueue(q.queue), [["Queue", q.wq_id], ["Dollars", usd(q.amount)], ["Expected value", usd(q.ev)], ["Items", num(q.items)]]) })), { label: usd(topQ.amount) }),
      concern: 0.2, section: "ops-queues",
      why: topQ.queue ? `The size of the work, not a problem on its own. <b>${esc(shortQueue(topQ.queue))}</b> holds the most.` : "",
      caption: "Dollars in each work queue, largest first. Hover a bar for its items, expected value and owner.",
      spec: () => [{ title: "Dollars waiting in each work queue", spec: { kind: "bars", fmt: "usd", valueLabel: "Dollars",
        rows: byAmt.map((q, i) => ({ label: shortQueue(q.queue), value: q.amount, highlight: i === 0, sub: `${num(q.items)} items, ${usd(q.ev)} expected value; ${q.team}` })) } }],
      ask: { kind: "KPI", title: "Dollars in work queues", sub: `${usd(t.amount)} · ${usd(t.ev)} expected value`,
        context: `The ${nq} work queues hold ${usd(t.amount)} with ${usd(t.ev)} expected value. Largest: ${byAmt.slice(0, 3).map((q) => `${q.queue} ${usd(q.amount)}`).join("; ")}. Data as of ${asOf}.`,
        prompts: ["Which queues hold the most dollars we can still recover?", "How much of the queue dollars could we lose to missed deadlines this month?", "Break the queue dollars down by payer."] },
    });

    // 3. Expected value of the top 100
    const evAll = sum(C.items, (it) => it.expected_value);
    let acc = 0;
    const cum = C.items.map((it, i) => ({ x: i + 1, v: (acc += it.expected_value || 0) / (evAll || 1) }));
    const ev100 = sum(C.items.slice(0, 100), (it) => it.expected_value);
    const step = Math.max(1, Math.floor(cum.length / 120));
    const cumPts = cum.filter((d, i) => i % step === 0 || i === cum.length - 1);
    tiles.push({
      id: "ops-ev100", label: "Expected value of the top 100", value: usd(ev100), sub: `${p0(ev100 / (evAll || 1))} of the ranked list's value`,
      note: `Amount times the chance it pays, top 100 of ${num(C.items.length)} ranked items`,
      draw: (sp) => miniLine(sp, cumPts, { color: "var(--text)", mark: cum.length >= 100 ? { x: 100, v: cum[99].v, label: `Top 100 · ${p0(cum[99].v)}` } : null }),
      concern: -0.2, section: "ops-today",
      why: `What working the top of the list is worth: the first 100 items carry <b>${p0(ev100 / (evAll || 1))}</b> of the ranked list's expected value.`,
      caption: `Share of the ranked list's expected value held by the items at the top, of ${num(C.items.length)} ranked items. Expected value is the amount times the chance it pays.`,
      spec: () => {
        const cuts = Array.from(new Set([50, 100, 250, 500, 1000, C.items.length].filter((n) => n <= C.items.length)));
        return [{ title: "Share of the expected value in the items at the top of the list", spec: { kind: "bars", fmt: "pct", valueLabel: "Share of expected value",
          rows: cuts.map((n) => ({ label: n === C.items.length ? `All ${num(n)} items` : `Top ${num(n)} items`, value: cum[n - 1].v, highlight: n === 100,
            sub: `${usd(sum(C.items.slice(0, n), (it) => it.expected_value))} of expected value` })) } }];
      },
      ask: { kind: "KPI", title: "Expected value of the top 100", sub: `${usd(ev100)} · ${p0(ev100 / (evAll || 1))} of the ranked list`,
        context: `The 100 highest-priority work items carry ${usd(ev100)} of expected value, ${p0(ev100 / (evAll || 1))} of the ${num(C.items.length)} ranked items' ${usd(evAll)}. Data as of ${asOf}.`,
        prompts: ["Why are these 100 items at the top of the list?", "Which teams own the top 100, and can they finish them this week?", "What is the expected value of the next 100 items?"] },
    });

    // 4. Items due within 7 days, by team
    const dueTeam = d3.rollups(C.queues, (v) => sum(v, (q) => q.due7), (q) => q.team).sort((a, b) => b[1] - a[1]);
    tiles.push({
      id: "ops-due", label: "Items due within 7 days", value: num(t.due7), sub: `${p0(t.due7 / (t.items || 1))} of open items, overdue included`,
      note: dueTeam.length ? `${dueTeam[0][0]} has ${num(dueTeam[0][1])} of them` : "",
      draw: (sp) => miniBars(sp, dueTeam.map(([team, n], i) => ({ v: n, hi: i === 0, tip: tip(team, [["Due within 7 days", num(n)]]) })), { label: dueTeam.length ? num(dueTeam[0][1]) : "" }),
      concern: t.due7 ? 1.2 : -0.3, section: "ops-today",
      why: t.due7 ? `<b>${num(t.due7)}</b> items reach a filing limit, an appeal deadline or a visit within a week, overdue ones included.` : "",
      caption: "Items with a filing limit, an appeal deadline or a visit within 7 days, overdue ones included, by the team that owns them. Teams with none due are left out.",
      spec: () => [{ title: "Items due within 7 days or overdue, by team", spec: { kind: "bars", fmt: "num", valueLabel: "Items due",
        rows: dueTeam.filter(([, n]) => n > 0).map(([team, n], i) => ({ label: team, value: n, highlight: i === 0 })) } }],
      ask: { kind: "KPI", title: "Items due within 7 days", sub: `${num(t.due7)} items`,
        context: `${num(t.due7)} of ${num(t.items)} open work items have a deadline within 7 days or already past. By team: ${dueTeam.map(([k, v]) => `${k} ${num(v)}`).join("; ")}. Data as of ${asOf}.`,
        prompts: ["Which items due this week are worth the most?", "Which teams have more items due this week than they can work?", "What did we lose last month to missed deadlines?"] },
    });

    // 5. DNFB dollars today
    const dn = C.dnfb;
    if (dn) {
      const ch = dn.total - dn.startTotal;
      tiles.push({
        id: "ops-dnfb", label: "DNFB dollars today", value: usd(dn.total), delta: `${ch >= 0 ? "+" : "−"}${usd(Math.abs(ch))}`, cls: ch > 0 ? "bad" : "good",
        sub: `since ${R().dateShort(dn.first)}`, note: `${R().facName(dn.top)} holds ${usd(dn.topToday)}`,
        draw: (sp) => R().drawSpark(sp, dn.daily, { color: R().css("--accent"), fmt: "usd", tiny: sp.dataset.tiny === "1", height: +sp.dataset.h || undefined }),
        concern: ch > 0 ? 1.5 : 0, section: "ops-dnfb",
        why: `Unbilled dollars ${ch > 0 ? "rose" : "fell"} by <b>${usd(Math.abs(ch))}</b> since ${R().date(dn.first)}; ${esc(R().facName(dn.top))} holds the most.`,
        caption: `Discharged, not final billed dollars each day since ${R().date(dn.first)}: ${R().facName(dn.top)} in orange, all hospitals together in ink.`,
        spec: () => ({ kind: "line", fmt: "usd", height: 210, ylabel: "Discharged, not final billed dollars, each day",
          series: [{ name: R().facName(dn.top), points: dn.rows.filter((r) => r.facility_code === dn.top).map((r) => ({ x: r.date, y: r.dnfb_amt })) },
            { name: "All hospitals", points: dn.daily.map((d) => ({ x: d.m, y: d.v })) }] }),
        ask: { kind: "KPI", title: "DNFB dollars today", sub: `${usd(dn.total)} · ${R().facName(dn.top)} ${usd(dn.topToday)}`,
          context: `Discharged, not final billed: ${usd(dn.total)} on ${dn.last}, against ${usd(dn.startTotal)} on ${dn.first}. ${R().facName(dn.top)} holds ${usd(dn.topToday)}${dn.topStart ? `, up from ${usd(dn.topStart)}` : ""}. Data as of ${asOf}.`,
          prompts: [`Why is DNFB rising at ${R().facName(dn.top)}?`, "What do one or two contract coders change?", "Which unbilled accounts should coding finish first?"] },
      });
    }

    // 6. Scheduled visits without an approved authorization
    const a = C.auth, byDay = (C.D.sched || {}).by_day || [];
    const needDay = a.days.map((d) => {
      const rows = byDay.filter((r) => r.service_date === d && isNeed(r.auth_status_today));
      const wd = R().parseDate(d).getDay();
      return { v: sum(rows, (r) => r.n), mute: wd === 0 || wd === 6, tip: tip(R().date(d), rows.map((r) => [r.auth_status_today, num(r.n)])) };
    });
    tiles.push({
      id: "ops-auth", label: "Visits without approved authorization", value: num(a.needN), sub: `${usd(a.needAmt)} expected payment`,
      note: `${num(a.notStarted.n)} not started, ${num(a.pending.n)} pending, next ${a.days.length} days`,
      draw: (sp) => {
        const mx = d3.max(needDay, (d) => d.v), i = needDay.findIndex((d) => d.v === mx);
        miniBars(sp, needDay.map((d, j) => Object.assign(d, { hi: j === i })), { pad: 0.3, label: i >= 0 ? `${num(mx)} on ${R().dateShort(a.days[i])}` : "" });
      },
      concern: a.needN ? 1.3 : -0.2, section: "ops-auth",
      why: a.needN ? `<b>${num(a.needN)}</b> scheduled visits have no approved authorization, with <b>${usd(a.needRisk)}</b> at risk if they go ahead without one.` : "",
      caption: `Scheduled visits that still need an approved authorization, by day of service over the next ${a.days.length} days: requests not started in orange, submitted and pending in ink.`,
      spec: () => ({ kind: "stack", fmt: "num", height: 210, xfmt: "day", ylabel: "Scheduled visits without an approved authorization",
        keys: ["Not started", "Pending"], colors: [R().css("--accent"), R().css("--text")],
        rows: a.days.map((d) => {
          const rs = byDay.filter((r) => r.service_date === d);
          return { x: d, "Not started": sum(rs.filter((r) => /not started/i.test(r.auth_status_today)), (r) => r.n), Pending: sum(rs.filter((r) => /pending/i.test(r.auth_status_today)), (r) => r.n) };
        }) }),
      ask: { kind: "KPI", title: "Visits without approved authorization", sub: `${num(a.needN)} visits · ${usd(a.needRisk)} at risk`,
        context: `${num(a.needN)} scheduled visits in the next ${a.days.length} days need an authorization that is not yet approved (${num(a.notStarted.n)} not started, ${num(a.pending.n)} submitted and pending), ${usd(a.needAmt)} of expected payment with ${usd(a.needRisk)} at risk. Data as of ${asOf}.`,
        prompts: ["Which visits this week still have no authorization request?", "Which payers and services have the most missing authorizations?", "How much would we lose if these visits go ahead without approval?"] },
    });

    el.innerHTML = tiles.map(kpiTile).join("");
    tiles.forEach((tl) => {
      const tileEl = el.querySelector(`[data-kpi="${tl.id}"]`);
      safe(`KPI ${tl.id}`, () => tl.draw(tileEl.querySelector(".spark")));
      R().bindAsk(tileEl, tl.ask);
      tileEl.__strip = { concern: tl.concern, why: tl.why, about: tl.note, section: tl.section, caption: tl.caption, draw: (c) => tl.draw(c), spec: tl.spec || null };
    });
  }

  // --- 01 Today's work: one ranked list across every queue -----------------------------------------------------------
  function urgency(items) {
    const r = (v) => d3.median(v.filter((it) => it.expected_value > 0).map((it) => it.priority / it.expected_value));
    return { soon: r(items.filter((it) => it.days_left < 7)), mid: r(items.filter((it) => it.days_left >= 7 && it.days_left < 21)) };
  }
  function chToday() {
    const items = C.items, top50 = items.slice(0, 50), nq = C.queues.length;
    const ev50 = sum(top50, (it) => it.expected_value), due50 = top50.filter((it) => it.days_left != null && it.days_left <= 7).length;
    const perQ = d3.rollups(items, (v) => v.length, (it) => it.wq_id).map((d) => d[1]);
    const w = urgency(items);
    const inner = chapter("ops-today", "01", "Today's work",
      `Today's top 50 items are worth ${usd(ev50)} in expected value; ${due50} of them are due within seven days`,
      `The list ranks the items of all ${nq} work queues by expected value and moves an item up when its deadline is near. Filter by team or queue, search for a patient, payer or service, and click a row to open the account.`,
      `The list holds the ${num(items.length)} highest-priority items, about ${num(d3.median(perQ) || 0)} from each queue. The queue totals under Work queues count every open item.`);
    const more = R().moreInfo("opsTodayInfo", "More info · how the list is ranked", [
      { label: "What it is", html: `This list puts every item a person has to touch, from all ${nq} Epic work queues, in one ranked order. Each team still works its own queue in Epic; here the queues are ranked against each other, so the morning huddle starts from the same list.` },
      { label: "How it is ranked", html: `Expected value is the amount at stake times the chance that working the item pays. For denials the chance comes from the appeal model, for claims waiting on a payer it is one minus the denial risk, and for scheduled visits it is the chance that the authorization is missing.${w.soon ? ` The priority score counts it ${times(w.soon)} when the deadline is within seven days${w.mid ? ` and ${times(w.mid)} within three weeks` : ""}.` : ""}` },
      { label: "Deadlines", html: "Each item carries the deadline that matters for its queue. Denials have the appeal deadline, unbilled and unpaid claims the payer's filing limit, authorizations the visit date, underpayments the dispute window and patient balances the next statement. Orange means seven days or less, or already past." },
      { label: "Why it matters", html: "Working each queue oldest first spends the day on small balances while large, winnable items run out of time. A single ranked list puts staff time where the dollars and the deadlines are, and the same list shows a manager what is left at the end of the day." },
    ]);
    inner.innerHTML = `<div class="fig ops-wl-fig" id="opsWlFig">
      <div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Work list across ${nq} queues, ${esc(R().date(C.meta.as_of))}</div>
        <h3>${esc(`${num(items.length)} items ranked by expected value and deadline; number 1 is worth ${usd0(items[0] ? items[0].expected_value : 0)}`)}</h3>
        <p class="sub">Click a row to open the account. Right-click it to have Copilot draft the next step or explain the rank.</p>
      </div>
      <div class="legend-inline"><span><i class="sw bad"></i>Deadline within 7 days or past</span><span><span class="badge-linked">Epic chart</span>notes and reports linked</span></div></div>
      ${more}
      <div class="ops-tools" data-wl-tools></div>
      <div class="ops-sum" data-wl-sum></div>
      <div class="ops-tw"><div class="table-wrap"><table class="wl ops-wl ops-2l">
        <thead><tr>
          <th class="num" data-sort="rank" title="Priority rank across all queues">Rank</th>
          <th class="num" data-sort="expected_value">Expected value</th>
          <th data-sort="days_left">Deadline</th>
          <th>Patient</th>
          <th class="ops-p3">Queue</th>
          <th>Payer and service</th>
          <th class="num ops-p3" data-sort="amount">Amount</th>
          <th class="num ops-p3" data-sort="probability" title="Chance that working the item pays">Chance</th>
        </tr></thead>
      </table></div></div>
      <div class="ops-pager" data-wl-pager></div>
    </div>`;
    const fig = inner.querySelector("#opsWlFig");
    R().bindAsk(fig.querySelector(".card-head"), {
      kind: "Work list", title: "Today's work list", sub: `${num(items.length)} ranked items · top 50 worth ${usd(ev50)}`,
      context: `Ranked work list on ${C.meta.as_of}: ${num(items.length)} items from ${nq} queues. The top 50 carry ${usd(ev50)} of expected value and ${due50} of them are due within 7 days. Top 5: ${items.slice(0, 5).map((it) => `${it.patient_name} (${it.queue}, ${usd0(it.expected_value)} expected, ${dueText(it.days_left)})`).join("; ")}.`,
      prompts: ["What should each team work first this morning?", "Which items at the top of the list are at risk of missing their deadline?", "How is the priority score calculated?", "Assign the top 50 items to teams with a reason for each."],
    });
    const tools = fig.querySelector("[data-wl-tools]");
    tools.addEventListener("click", (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      const f = S.wl;
      if (b.dataset.team != null) { f.team = b.dataset.team; f.queue = ""; }
      else if (b.dataset.queue != null) {
        f.queue = b.dataset.queue;
        const q = C.queues.find((x) => x.wq_id === f.queue);
        if (q) f.team = q.team;
      } else if (b.hasAttribute("data-wl-due")) f.due = !f.due;
      else return;
      f.shown = FIRST;
      wlTools();
      wlDraw();
    });
    let timer = null;
    tools.addEventListener("input", (ev) => {
      if (!ev.target.matches("[data-wl-q]")) return;
      clearTimeout(timer);
      timer = setTimeout(() => { S.wl.q = ev.target.value; S.wl.shown = FIRST; wlDraw(); }, 140);
    });
    tools.addEventListener("change", (ev) => {
      const k = ev.target.dataset.wlSel;
      if (!k) return;
      S.wl[k] = ev.target.value;
      S.wl.shown = FIRST;
      wlTools();
      wlDraw();
    });
    fig.querySelector("[data-wl-sum]").addEventListener("click", (ev) => {
      if (!ev.target.closest("[data-wl-reset]")) return;
      Object.assign(S.wl, { team: "", queue: "", fac: "", payer: "", q: "", due: false, shown: FIRST });
      wlTools();
      wlDraw();
    });
    fig.querySelector("[data-wl-pager]").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-more]");
      if (!b) return;
      const n = Number(b.dataset.more);
      S.wl.shown = n ? S.wl.shown + n : FIRST;
      wlDraw();
    });
    const table = fig.querySelector("table.ops-wl");
    table.addEventListener("click", (ev) => {
      const th = ev.target.closest("th[data-sort]");
      if (th) {
        const k = th.dataset.sort;
        if (S.wl.sort === k) S.wl.dir = -S.wl.dir;
        else { S.wl.sort = k; S.wl.dir = k === "rank" || k === "days_left" ? 1 : -1; }
        wlDraw();
        return;
      }
      const tb = ev.target.closest("tbody[data-id]");
      if (tb) openItem(C.byId.get(Number(tb.dataset.id)));
    });
    table.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      const tb = ev.target.closest("tbody[data-id]");
      if (tb) { ev.preventDefault(); openItem(C.byId.get(Number(tb.dataset.id))); }
    });
    wlTools();
    wlDraw();
  }

  function wlTools() {
    const host = document.querySelector("#opsWlFig [data-wl-tools]");
    if (!host) return;
    const f = S.wl;
    const tq = f.team ? C.queues.filter((q) => q.team === f.team) : C.queues;
    const facs = uniq(C.items.map((it) => it.facility_code)).sort((a, b) => facShort(a).localeCompare(facShort(b)));
    const payers = uniq(C.items.map((it) => it.payer)).filter(Boolean).sort();
    const teamTitle = (t) => {
      const qs = C.queues.filter((q) => q.team === t);
      return `${t}: ${num(sum(qs, (q) => q.items))} open items in ${qs.length} ${qs.length === 1 ? "queue" : "queues"}`;
    };
    host.innerHTML = `
      <div class="ops-chipline"><span class="ops-chiplabel">Team</span><div class="chips-row">
        <button type="button" class="chip-btn${!f.team ? " on" : ""}" data-team="">All teams</button>
        ${C.teams.map((t) => `<button type="button" class="chip-btn${f.team === t ? " on" : ""}" data-team="${esc(t)}" title="${esc(teamTitle(t))}">${esc(t)}</button>`).join("")}
      </div></div>
      <div class="ops-toolrow">
        <input type="search" class="ops-search" data-wl-q placeholder="Search patient, account, payer, service or reason" value="${esc(f.q)}" aria-label="Search the work list" />
        <div class="filter-pick${f.queue ? " has-value" : ""}"><label for="opsWlQueue">Queue</label><select id="opsWlQueue" data-wl-sel="queue"><option value="">${f.team ? `All ${esc(f.team)} queues` : `All ${tq.length} queues`}</option>${tq.map((q) => `<option value="${esc(q.wq_id)}"${f.queue === q.wq_id ? " selected" : ""}>${esc(q.wq_id)} · ${esc(shortQueue(q.queue))} (${num(q.items)})</option>`).join("")}</select></div>
        <div class="filter-pick${f.fac ? " has-value" : ""}"><label for="opsWlFac">Hospital</label><select id="opsWlFac" data-wl-sel="fac"><option value="">All hospitals</option>${facs.map((c) => `<option value="${esc(c)}"${f.fac === c ? " selected" : ""}>${esc(facShort(c))}</option>`).join("")}</select></div>
        <div class="filter-pick${f.payer ? " has-value" : ""}"><label for="opsWlPayer">Payer</label><select id="opsWlPayer" data-wl-sel="payer"><option value="">All payers</option>${payers.map((p) => `<option value="${esc(p)}"${f.payer === p ? " selected" : ""}>${esc(p)}</option>`).join("")}</select></div>
        <button type="button" class="chip-btn${f.due ? " on" : ""}" data-wl-due aria-pressed="${f.due}">Due within 7 days</button>
      </div>`;
  }

  function wlRows() {
    const f = S.wl, terms = f.q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let rows = C.items.filter((it) => (!f.team || it.team === f.team) && (!f.queue || it.wq_id === f.queue) && (!f.fac || it.facility_code === f.fac) &&
      (!f.payer || it.payer === f.payer) && (!f.due || (it.days_left != null && it.days_left <= 7)) &&
      (!terms.length || terms.every((tm) => C.hay.get(it.item_id).includes(tm))));
    if (f.sort !== "rank") {
      const k = f.sort;
      rows = rows.slice().sort((a, b) => ((a[k] == null ? 0 : a[k]) - (b[k] == null ? 0 : b[k])) * f.dir || C.rank.get(a.item_id) - C.rank.get(b.item_id));
    } else if (f.dir < 0) rows = rows.slice().reverse();
    return rows;
  }

  function wlRow(it) {
    const rank = C.rank.get(it.item_id), soon = it.days_left != null && it.days_left <= 7;
    const w = Math.max(2, (100 * (it.expected_value || 0)) / C.maxEv);
    return `<tbody class="ops-item" tabindex="0" data-id="${it.item_id}">
      <tr class="ops-r1">
        <td class="num" rowspan="2"><span class="ops-rank${rank <= 50 ? " top" : ""}">${num(rank)}</span></td>
        <td class="num ops-evc"><span class="ops-ev">${usd0(it.expected_value)}</span><span class="ops-bar"><i style="width:${w.toFixed(1)}%"></i></span><span class="wl-sub ops-alt-b">of ${usd0(it.amount)} at ${p0(it.probability)}</span></td>
        <td class="ops-due${soon ? " soon" : ""}">${esc(dShort(it.deadline))}<span class="wl-sub">${esc(dueText(it.days_left))}</span></td>
        <td>${patientCell(it.patient_name, it.chart_linked, `${facShort(it.facility_code)} · ${it.patient_class}`)}</td>
        <td class="ops-p3">${esc(shortQueue(it.queue))}<span class="wl-sub">${esc(it.team)} · <span class="mono">${esc(it.wq_id)}</span></span></td>
        <td>${serviceCell(it.payer, it.service, it.service_desc)}</td>
        <td class="num ops-p3">${usd0(it.amount)}</td>
        <td class="num ops-p3">${p0(it.probability)}</td>
      </tr>
      <tr class="ops-r2" data-no-gloss><td colspan="7">${stepHtml(it.next_step, it.reason, `${it.wq_id} ${shortQueue(it.queue)}`)}</td></tr>
    </tbody>`;
  }

  function wlDraw() {
    const fig = document.getElementById("opsWlFig");
    if (!fig) return;
    const f = S.wl, rows = wlRows(), shown = rows.slice(0, f.shown);
    const table = fig.querySelector("table.ops-wl");
    table.querySelectorAll("tbody").forEach((tb) => tb.remove());
    table.insertAdjacentHTML("beforeend", shown.length ? shown.map(wlRow).join("") : `<tbody><tr><td colspan="8" class="ops-empty">No open items match these filters.</td></tr></tbody>`);
    table.querySelectorAll("tbody[data-id]").forEach((tb) => R().bindAsk(tb, itemAsk(C.byId.get(Number(tb.dataset.id)))));
    const due = rows.filter((it) => it.days_left != null && it.days_left <= 7).length;
    const filtered = f.team || f.queue || f.fac || f.payer || f.q || f.due;
    fig.querySelector("[data-wl-sum]").innerHTML = `<span><b>${num(rows.length)}</b> ${rows.length === 1 ? "item" : "items"}</span>` +
      `<span><b>${usd(sum(rows, (it) => it.amount))}</b> at stake</span><span><b>${usd(sum(rows, (it) => it.expected_value))}</b> expected value</span>` +
      `<span><b class="${due ? "ops-hotnum" : ""}">${num(due)}</b> due within 7 days</span>` +
      `${filtered ? `<button type="button" class="ops-link" data-wl-reset>Clear filters</button>` : ""}`;
    const left = rows.length - shown.length;
    fig.querySelector("[data-wl-pager]").innerHTML = `<span>Showing ${num(shown.length)} of ${num(rows.length)}</span>` +
      `${left > 0 ? `<button type="button" class="btn" data-more="${PAGE}">Show ${num(Math.min(PAGE, left))} more</button>` : ""}` +
      `${left > PAGE ? `<button type="button" class="btn" data-more="${Math.min(left, 100)}">Show ${num(Math.min(left, 100))} more</button>` : ""}` +
      `${f.shown > FIRST ? `<button type="button" class="btn" data-more="0">Back to the first ${FIRST}</button>` : ""}`;
    fig.querySelectorAll("th[data-sort]").forEach((th) => {
      const on = th.dataset.sort === f.sort;
      if (on) th.setAttribute("aria-sort", f.dir > 0 ? "ascending" : "descending");
      else th.removeAttribute("aria-sort");
    });
  }
  function filterWorkList(patch) {
    Object.assign(S.wl, { team: "", queue: "", fac: "", payer: "", q: "", due: false }, patch, { shown: FIRST });
    wlTools();
    wlDraw();
    if (R().goTo) R().goTo("ops-today");
    else { const el = document.getElementById("ops-today"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); }
  }

  // --- shared: a paged table of rows that open the drawer (chapters 04 to 07) and a row of filter chips ---------------
  function pagedTable(host, o) {
    const li = o.cols.findIndex((c) => c.lead);
    if (li > 1) { o = Object.assign({}, o, { cols: o.cols.slice() }); o.cols.splice(1, 0, o.cols.splice(li, 1)[0]); }
    const page = o.page || 12, shown = o.rows.slice(0, o.st.shown), n = o.cols.length;
    host._map = new Map(shown.map((r) => [String(o.key(r)), r]));
    host._o = o;
    const body = shown.map((r) => `<tbody class="ops-item${o.hot && o.hot(r) ? " ops-hot" : ""}" tabindex="0" data-k="${esc(String(o.key(r)))}">
        <tr class="ops-r1">${o.cols.map((c, i) => `<td class="${c.cls || ""}"${i === 0 ? ' rowspan="2"' : ""}>${c.html(r)}</td>`).join("")}</tr>
        <tr class="ops-r2" data-no-gloss><td colspan="${n - 1}">${o.sub(r)}</td></tr>
      </tbody>`).join("") || `<tbody><tr><td colspan="${n}" class="ops-empty">${esc(o.empty || "Nothing to show.")}</td></tr></tbody>`;
    host.innerHTML = `<div class="ops-tw"><div class="table-wrap"><table class="wl ops-it ops-2l ${esc(o.cls || "")}"><thead><tr>${o.cols.map((c) => `<th class="${c.cls || ""}">${esc(c.label)}</th>`).join("")}</tr></thead>${body}</table></div></div>
      <div class="ops-pager"><span>Showing ${num(shown.length)} of ${num(o.rows.length)}</span>${o.rows.length > shown.length ? `<button type="button" class="btn" data-more>Show ${num(Math.min(page, o.rows.length - shown.length))} more</button>` : ""}${o.st.shown > page ? `<button type="button" class="btn" data-less>Show fewer</button>` : ""}</div>`;
    host.querySelectorAll("tbody[data-k]").forEach((tb) => R().bindAsk(tb, o.ask(host._map.get(tb.dataset.k))));
    if (host._bound) return;
    host._bound = true;
    host.addEventListener("click", (ev) => {
      const oo = host._o, pg = oo.page || 12;
      if (ev.target.closest("[data-more]")) { oo.st.shown += pg; oo.redraw(); return; }
      if (ev.target.closest("[data-less]")) { oo.st.shown = pg; oo.redraw(); return; }
      const tb = ev.target.closest("tbody[data-k]");
      if (tb) oo.open(host._map.get(tb.dataset.k));
    });
    host.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      const tb = ev.target.closest("tbody[data-k]");
      if (tb) { ev.preventDefault(); host._o.open(host._map.get(tb.dataset.k)); }
    });
  }
  function chipRow(label, opts, cur, attr) {
    return `<div class="ops-chipline"><span class="ops-chiplabel">${esc(label)}</span><div class="chips-row">${opts.map((o) =>
      `<button type="button" class="chip-btn${o.v === cur ? " on" : ""}" ${attr}="${esc(o.v)}"${o.title ? ` title="${esc(o.title)}"` : ""}>${esc(o.label)}${o.n != null ? `<span class="ops-chip-n">${esc(o.n)}</span>` : ""}</button>`).join("")}</div></div>`;
  }

  // --- 02 Work queues -----------------------------------------------------------------------------------------------
  function netBars(el, series) {
    const w = 112, h = 28;
    const svg = mkSvg(el, w, h).attr("width", w);
    const mx = d3.max(series, (s) => Math.abs(s.in - s.out)) || 1;
    const x = d3.scaleBand().domain(d3.range(series.length)).range([0, w]).padding(0.2);
    const y = d3.scaleLinear().domain([-mx, mx]).range([h - 1, 1]);
    svg.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(0)).attr("y2", y(0)).style("stroke", "var(--border-strong)");
    onTip(svg.selectAll("rect").data(series).join("rect").attr("x", (d, i) => x(i)).attr("width", x.bandwidth())
      .attr("y", (d) => y(Math.max(0, d.in - d.out))).attr("height", (d) => Math.max(1, Math.abs(y(d.in - d.out) - y(0))))
      .style("fill", (d) => (d.in > d.out ? "var(--accent)" : "var(--text)")).style("fill-opacity", (d) => (d.in > d.out ? 0.95 : 0.4)),
    (d) => tip(`Week ending ${R().date(d.week)}`, [["Items in", num(d.in)], ["Items out", num(d.out)], ["Net", signed(d.in - d.out)]]));
  }
  function queueHeading(qs, t) {
    const most = qs.slice().sort((a, b) => b.items - a.items)[0], old = qs.slice().sort((a, b) => b.oldest - a.oldest)[0];
    const share = p0(most.items / (t.items || 1));
    return most === old ? `${shortQueue(most.queue)} holds ${share} of the items and the oldest, at ${num(old.oldest)} days`
      : `${shortQueue(most.queue)} holds ${share} of the items; the oldest, at ${num(old.oldest)} days, is in ${shortQueue(old.queue).toLowerCase()}`;
  }
  function chQueues() {
    const qs = C.queues, t = C.tot;
    if (!qs.length) return;
    const top = qs.slice().sort((a, b) => b.amount - a.amount)[0];
    const flowQs = qs.filter((q) => C.flow.by.has(q.wq_id));
    const inner = chapter("ops-queues", "02", "Work queues",
      `${qs.length} queues hold ${num(t.items)} items and ${usd(t.amount)}; ${top.team}'s ${shortQueue(top.queue).toLowerCase()} queue alone holds ${p0(top.amount / (t.amount || 1))} of the dollars`,
      "Items, dollars, expected value, the oldest item and the items due within seven days in each queue, with weekly inflow against outflow where the queue has weekly counts. Click a queue to filter today's list.");
    const maxAmt = d3.max(qs, (q) => q.amount) || 1;
    const n8All = sum(flowQs, (q) => netLast(C.flow.by.get(q.wq_id), 8));
    const more = R().moreInfo("opsQueuesInfo", "More info · reading the queue table", [
      { label: "What the columns mean", html: "Items and dollars count every open item in the queue. Expected value is the part of those dollars the team can expect to bring in by working the items. Oldest is the age of the oldest item, counted from its service date; authorization items are for visits that have not happened yet." },
      { label: "Weekly in and out", html: `Epic's work queue history gives the items that entered and left ${flowQs.length ? listJoin(flowQs.map((q) => shortQueue(q.queue).toLowerCase())) : "the queues"} each week. An orange bar is a week when more came in than went out. Net, 8 weeks is items in minus items out over the last eight full weeks.` },
      { label: "Orange numbers", html: "A due count is orange when a quarter or more of the queue is due within seven days or past due. A net figure is orange when the queue grew." },
      { label: "Why it matters", html: "Queue counts drive staffing. A queue whose inflow stays above its outflow needs people or a fix upstream, and a queue with old items loses money to deadlines." },
    ]);
    const rowsHtml = qs.map((q) => {
      const fl = C.flow.by.get(q.wq_id), n8 = fl ? netLast(fl, 8) : null, dueShare = q.items ? q.due7 / q.items : 0;
      return `<tr class="clickable${S.wl.queue === q.wq_id ? " on" : ""}" tabindex="0" data-wq="${esc(q.wq_id)}">
        <td><span class="ops-name">${esc(shortQueue(q.queue))}</span><span class="wl-sub"><span class="mono">${esc(q.wq_id)}</span> · ${esc(q.team)}</span></td>
        <td class="num">${num(q.items)}</td>
        <td class="num">${usd(q.amount)}<span class="ops-bar"><i style="width:${(100 * q.amount / maxAmt).toFixed(1)}%"></i></span></td>
        <td class="num ops-p3">${usd(q.ev)}<span class="wl-sub">${p0(q.amount ? q.ev / q.amount : 0)} of the dollars</span></td>
        <td class="num ops-p3">${q.oldest > 0 ? `${num(q.oldest)} days` : `<span class="ops-muted">Visits ahead</span>`}</td>
        <td class="num"><span class="${dueShare >= 0.25 ? "ops-hotnum" : ""}">${num(q.due7)}</span><span class="wl-sub">${p0(dueShare)}</span></td>
        <td class="ops-spark-cell">${fl ? `<div class="ops-qflow"><div class="ops-qspark" data-wq="${esc(q.wq_id)}"></div><span class="ops-qnet${n8 > 0 ? " ops-hotnum" : ""}">${signed(n8)}</span></div>` : `<span class="ops-muted">No weekly counts</span>`}</td>
      </tr>`;
    }).join("");
    inner.innerHTML = `<div class="fig" id="opsQueueFig">
      <div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Open items by work queue, ${esc(R().date(C.meta.as_of))}</div>
        <h3>${esc(queueHeading(qs, t))}</h3>
        <p class="sub">Click a queue to list its items in today's work list. Hover the weekly bars for the counts.</p>
      </div>
      <div class="legend-inline"><span><i class="sw bad"></i>Week with more in than out</span><span><i class="sw ink" style="opacity:.4"></i>More out than in</span></div></div>
      ${more}
      <div class="ops-tw"><div class="table-wrap"><table class="wl ops-qt">
        <thead><tr><th>Queue</th><th class="num">Items</th><th class="num">Dollars</th><th class="num ops-p3">Expected value</th><th class="num ops-p3">Oldest</th><th class="num">Due in 7 days</th><th>Weekly in minus out <span class="ops-th-r">Net, 8 weeks</span></th></tr></thead>
        <tbody>${rowsHtml}</tbody>
        <tfoot><tr class="ops-total"><td>All queues</td><td class="num">${num(t.items)}</td><td class="num">${usd(t.amount)}</td><td class="num ops-p3">${usd(t.ev)}</td>
          <td class="num ops-p3">${num(d3.max(qs, (q) => q.oldest))} days</td><td class="num">${num(t.due7)}</td><td class="ops-spark-cell"><div class="ops-qflow"><span></span><span class="ops-qnet">${flowQs.length ? signed(n8All) : "—"}</span></div></td></tr></tfoot>
      </table></div></div>
      <p class="fig-note">${flowQs.length ? `The ${flowQs.length} queues with weekly counts ${n8All > 0 ? "grew" : "shrank"} by ${num(Math.abs(n8All))} items over the last eight full weeks.` : ""} Weeks end on Saturday; a week still in progress is left out.</p>
    </div>`;
    const fig = inner.querySelector("#opsQueueFig");
    fig.querySelectorAll(".ops-qspark").forEach((el) => netBars(el, C.flow.by.get(el.dataset.wq)));
    fig.querySelectorAll("tbody tr[data-wq]").forEach((tr) => {
      const q = qs.find((x) => x.wq_id === tr.dataset.wq), fl = C.flow.by.get(q.wq_id);
      R().bindAsk(tr, {
        kind: "Work queue", title: `${q.wq_id} ${q.queue}`, sub: `${num(q.items)} items · ${usd(q.amount)} · ${num(q.due7)} due within 7 days`,
        context: `Work queue ${q.wq_id} ${q.queue}, owned by ${q.team}: ${num(q.items)} open items, ${usd(q.amount)}, expected value ${usd(q.ev)}, oldest item ${q.oldest} days, ${num(q.due7)} due within 7 days or past due.${fl ? ` Items in minus out over the last 8 full weeks: ${signed(netLast(fl, 8))}.` : ""} Data as of ${C.meta.as_of}.`,
        prompts: ["What is driving the inflow to this queue?", "Which items in this queue should be worked first today?", "How many staff hours would it take to clear the items due this week?", "Which payers and hospitals make up this queue?"],
      });
    });
    const pick = (tr) => { const q = qs.find((x) => x.wq_id === tr.dataset.wq); if (q) filterWorkList({ team: q.team, queue: q.wq_id }); };
    fig.querySelector("tbody").addEventListener("click", (ev) => { const tr = ev.target.closest("tr[data-wq]"); if (tr) pick(tr); });
    fig.querySelector("tbody").addEventListener("keydown", (ev) => { if (ev.key !== "Enter") return; const tr = ev.target.closest("tr[data-wq]"); if (tr) { ev.preventDefault(); pick(tr); } });
    R().bindAsk(fig.querySelector(".card-head"), {
      kind: "Figure", title: "Open items by work queue", sub: `${qs.length} queues · ${num(t.items)} items · ${usd(t.amount)}`,
      context: `Work queues on ${C.meta.as_of}: ${qs.map((q) => `${q.wq_id} ${q.queue} ${num(q.items)} items ${usd(q.amount)} (${num(q.due7)} due within 7 days)`).join("; ")}.`,
      prompts: ["Which queues are growing faster than we clear them?", "Where is the oldest work, and what is it worth?", "Which queue would one more person help most?"],
    });
  }

  // --- 03 DNFB board ----------------------------------------------------------------------------------------------------
  const REASON_QUEUE = [[/coding not complete/i, /inpatient coding/i], [/cdi query/i, /cdi|physician quer/i], [/claim edit/i, /claim edits/i]];
  function queueForReason(reason) {
    const m = REASON_QUEUE.find(([rx]) => rx.test(reason));
    return m ? C.queues.find((q) => m[1].test(q.queue)) : null;
  }
  function chDnfb() {
    const dn = C.dnfb, reasons = (C.D.mid || {}).reasons || [];
    if (!dn) return;
    const bl = (C.D.models || {}).backlog || null;
    const mxHeading = (() => {
      const byR = d3.rollups(reasons, (v) => sum(v, (r) => r.amt), (r) => r.reason).sort((a, b) => b[1] - a[1]);
      const cell = reasons.slice().sort((a, b) => b.amt - a.amt)[0];
      return byR.length ? `${byR[0][0]} holds ${usd(byR[0][1])} of the ${usd(sum(reasons, (r) => r.amt))}; ${R().facName(cell.facility_code)} alone accounts for ${usd(cell.amt)} of it` : "Unbilled dollars";
    })();
    const others = dn.today.filter((r) => r.facility_code !== dn.top), otherNow = sum(others, (r) => r.dnfb_amt);
    const otherStart = sum(dn.rows.filter((r) => r.date === dn.first && r.facility_code !== dn.top), (r) => r.dnfb_amt);
    const blFac = bl ? dn.today.slice().sort((a, b) => Math.abs(a.dnfb_amt - bl.current_dnfb) - Math.abs(b.dnfb_amt - bl.current_dnfb))[0].facility_code : dn.top;
    const inner = chapter("ops-dnfb", "03", "DNFB board",
      `${usd(dn.total)} is discharged and not final billed; ${R().facName(dn.top)} holds ${usd(dn.topToday)}${dn.topStart ? `, up from ${usd(dn.topStart)} on ${R().dateShort(dn.first)}` : ""}`,
      `Unbilled dollars by hold reason and hospital, the daily trend at each hospital over the last 120 days and the coding backlog forecast for ${R().facName(blFac)}. Click a coding, CDI or claim edit cell to list its accounts.`);
    const more = R().moreInfo("opsDnfbInfo", "More info · DNFB and the hold reasons", [
      { label: "What it is", html: "Discharged, not final billed: care that has been delivered and charged but not yet billed to the payer. Every day an account sits here is a day added to AR." },
      { label: "Hold reasons", html: "Within bill hold is the normal wait after discharge for late charges. Coding not complete and CDI query open are HIM work; claim edit hold is billing work; charge review is revenue integrity checking charges before the bill drops." },
      { label: "How the forecast works", html: "A queue model takes the inpatient discharges a day and the charts coded a day over recent weeks, then adds contract coders at full productivity. It stops falling at the normal working level of a few days of discharges." },
      { label: "Why it matters", html: "No unbilled dollar can be collected until the claim goes out. A coding backlog also pushes claims toward payers' filing limits and delays the cash the forecast expects." },
    ]);
    inner.innerHTML = `<div class="bento">
      <div class="fig span-12" id="opsDnfbMx"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Unbilled dollars by hold reason and hospital, ${esc(R().date(dn.last))}</div>
        <h3>${esc(mxHeading)}</h3>
        <p class="sub">Darker cells hold more dollars. Hover a cell for the accounts and the oldest one; click a coding, CDI or claim edit cell to list its accounts in today's work list.</p>
      </div></div>${more}<div class="chart" data-chart="mx"></div></div>
      <div class="fig span-7" id="opsDnfbTrend"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · DNFB by hospital, daily, ${esc(R().dateShort(dn.first))} to ${esc(R().date(dn.last))}</div>
        <h3>${esc(R().facName(dn.top))} rose ${esc(p0(dn.topStart ? dn.topToday / dn.topStart - 1 : 0))} since ${esc(R().dateShort(dn.first))}; the other hospitals together ${otherNow >= otherStart ? "rose" : "fell"} ${esc(p0(Math.abs(otherNow / (otherStart || 1) - 1)))}</h3>
      </div></div>
      <div class="chart" data-chart="trend"></div></div>
      <div class="fig span-5" id="opsDnfbFc"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Coding backlog forecast, ${esc(R().facName(blFac))}</div>
        <h3 data-fc-title>What contract coders do to the backlog</h3>
      </div></div>
      <div class="chart" data-chart="fc"></div><div data-fc-table></div></div>
    </div>`;
    safe("DNFB matrix", () => drawDnfbMatrix(inner.querySelector('[data-chart="mx"]'), reasons));
    safe("DNFB trend", () => drawDnfbTrend(inner.querySelector('[data-chart="trend"]')));
    if (bl && (bl.forecast || []).length) safe("DNFB forecast", () => drawBacklog(inner.querySelector("#opsDnfbFc"), bl, blFac));
    else inner.querySelector("#opsDnfbFc").remove();
    R().bindAsk(inner.querySelector("#opsDnfbMx .card-head"), {
      kind: "Figure", title: "Unbilled dollars by hold reason and hospital", sub: `${usd(dn.total)} unbilled`,
      context: `DNFB on ${dn.last} by reason and hospital: ${reasons.map((r) => `${r.reason} at ${r.facility_code} ${usd(r.amt)} on ${r.n} accounts (oldest ${r.oldest} days)`).join("; ")}.`,
      prompts: ["Which hold reasons are growing, and at which hospitals?", "Which unbilled accounts are oldest and worth the most?", "How much of the DNFB is the normal bill hold?"],
    });
  }

  function drawDnfbMatrix(el, reasons) {
    if (!reasons.length) { el.innerHTML = `<p class="fig-note">No unbilled accounts.</p>`; return; }
    const facs = d3.rollups(reasons, (v) => sum(v, (r) => r.amt), (r) => r.facility_code).sort((a, b) => b[1] - a[1]);
    const rs = d3.rollups(reasons, (v) => ({ amt: sum(v, (r) => r.amt), n: sum(v, (r) => r.n), oldest: d3.max(v, (r) => r.oldest) }), (r) => r.reason).sort((a, b) => b[1].amt - a[1].amt);
    const cell = new Map(reasons.map((r) => [`${r.reason}|${r.facility_code}`, r]));
    const mx = d3.max(reasons, (r) => r.amt) || 1, total = sum(reasons, (r) => r.amt);
    el.innerHTML = `<div class="table-wrap"><table class="ops-mx">
      <thead><tr><th>Hold reason</th>${facs.map(([f]) => `<th class="num" title="${esc(R().facName(f))}">${esc(facShort(f))}</th>`).join("")}<th class="num">All hospitals</th></tr></thead>
      <tbody>${rs.map(([reason, o]) => {
        const q = queueForReason(reason);
        return `<tr><th scope="row">${esc(reason)}<span class="wl-sub">${num(o.n)} accounts · oldest ${num(o.oldest)} days${q ? ` · ${esc(q.wq_id)}` : ""}</span></th>${facs.map(([f]) => {
          const r = cell.get(`${reason}|${f}`);
          if (!r) return `<td class="ops-mx-c empty">—</td>`;
          const k = Math.sqrt(r.amt / mx), p = Math.round(6 + 82 * k), lvl = p > 72 ? " h" : p > 48 ? " m" : "";
          return `<td class="ops-mx-c${lvl}${q ? " is-link" : ""}" data-r="${esc(reason)}" data-f="${esc(f)}" style="background:color-mix(in srgb, var(--accent) ${p}%, transparent)">${esc(usd(r.amt))}</td>`;
        }).join("")}<td class="num ops-mx-tot">${esc(usd(o.amt))}</td></tr>`;
      }).join("")}</tbody>
      <tfoot><tr><th>All reasons</th>${facs.map(([, v]) => `<td class="num">${esc(usd(v))}</td>`).join("")}<td class="num">${esc(usd(total))}</td></tr></tfoot>
    </table></div>`;
    el.querySelectorAll("td[data-r]").forEach((td) => {
      const r = cell.get(`${td.dataset.r}|${td.dataset.f}`), q = queueForReason(r.reason);
      td.addEventListener("mousemove", (ev) => R().showTip(ev, tip(`${r.reason} · ${facShort(r.facility_code)}`, [["Unbilled", usd(r.amt)], ["Accounts", num(r.n)], ["Oldest", `${num(r.oldest)} days`]], q ? `Click to list ${q.wq_id} items at ${facShort(r.facility_code)}` : "")));
      td.addEventListener("mouseleave", () => R().hideTip());
      if (q) td.addEventListener("click", () => { R().hideTip(); filterWorkList({ team: q.team, queue: q.wq_id, fac: r.facility_code }); });
      R().bindAsk(td, {
        kind: "DNFB cell", title: `${r.reason} at ${R().facName(r.facility_code)}`, sub: `${usd(r.amt)} · ${num(r.n)} accounts · oldest ${r.oldest} days`,
        context: `Unbilled (DNFB) on ${C.dnfb.last}: ${r.reason} at ${R().facName(r.facility_code)} holds ${usd(r.amt)} on ${r.n} accounts; the oldest was discharged ${r.oldest} days ago.`,
        prompts: [`Why are accounts waiting on ${r.reason.toLowerCase()} at ${facShort(r.facility_code)}?`, "Which of these accounts should be finished first?", "How long have these accounts been waiting compared with last quarter?"],
      });
    });
  }

  function drawDnfbTrend(el) {
    const dn = C.dnfb, rows = dn.rows;
    const series = d3.groups(rows, (r) => r.facility_code).map(([f, v]) => ({ f, pts: v.slice().sort((a, b) => (a.date < b.date ? -1 : 1)) }));
    const W = width(el), H = 262, m = { t: 18, r: 14, b: 26, l: 52 }, w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleTime().domain(d3.extent(rows, (r) => R().parseDate(r.date))).range([0, w]);
    const y = d3.scaleLinear().domain([0, (d3.max(rows, (r) => r.dnfb_amt) || 1) * 1.08]).nice().range([h, 0]);
    gridY(g, y, w, usdTick);
    xTime(g, x, h, Math.max(3, Math.floor(w / 90)), (d) => R().monthLabel(d).split(" ")[0]);
    const line = d3.line().x((r) => x(R().parseDate(r.date))).y((r) => y(r.dnfb_amt)).curve(d3.curveMonotoneX);
    series.filter((s) => s.f !== dn.top).forEach((s) => g.append("path").datum(s.pts).attr("d", line).style("fill", "none").style("stroke", "var(--text)").style("stroke-opacity", 0.32).style("stroke-width", 1.1));
    const top = series.find((s) => s.f === dn.top);
    if (top) {
      g.append("path").datum(top.pts).attr("d", line).style("fill", "none").style("stroke", "var(--accent)").style("stroke-width", 2.2);
      const a = top.pts[0], b = top.pts[top.pts.length - 1];
      [[a, "start"], [b, "end"]].forEach(([p, anchor]) => {
        g.append("circle").attr("cx", x(R().parseDate(p.date))).attr("cy", y(p.dnfb_amt)).attr("r", 3.2).style("fill", "var(--accent)");
        // Above the highest point nearby, so the label never sits on the line.
        const near = anchor === "start" ? top.pts.slice(0, 12) : top.pts.slice(-12);
        haloText(g, x(R().parseDate(p.date)) + (anchor === "start" ? 2 : 0), d3.min(near, (q) => y(q.dnfb_amt)) - 9,
          `${anchor === "end" ? `${R().facName(dn.top)} ` : ""}${usd(p.dnfb_amt)}`, anchor, "var(--accent)", 700);
      });
    }
    const others = dn.today.filter((r) => r.facility_code !== dn.top);
    if (others.length) {
      const hiO = d3.max(others, (r) => r.dnfb_amt), loO = d3.min(others, (r) => r.dnfb_amt);
      g.append("text").attr("x", w).attr("y", y(hiO) - 8).attr("text-anchor", "end").attr("font-size", 12).style("fill", "var(--muted)")
        .text(`${others.length} other hospitals, ${usd(loO)} to ${usd(hiO)} each`);
    }
    const byDate = d3.group(rows, (r) => r.date);
    hoverX(g, w, h, x, Array.from(byDate.keys()).sort(), (d) => tip(R().date(d), byDate.get(d).slice().sort((a, b) => b.dnfb_amt - a.dnfb_amt).map((r) => [facShort(r.facility_code), usd(r.dnfb_amt)])));
    R().bindAsk(el.closest(".fig"), {
      kind: "Figure", title: "DNFB by hospital, last 120 days", sub: `${R().facName(dn.top)} ${usd(dn.topStart)} to ${usd(dn.topToday)}`,
      context: `Daily DNFB by hospital from ${dn.first} to ${dn.last}. ${R().facName(dn.top)} went from ${usd(dn.topStart)} to ${usd(dn.topToday)}; system total from ${usd(dn.startTotal)} to ${usd(dn.total)}. Today: ${dn.today.map((r) => `${r.facility_code} ${usd(r.dnfb_amt)}`).join(", ")}.`,
      prompts: [`When did DNFB at ${facShort(dn.top)} start to rise, and why?`, "Which hold reason accounts for the rise?", "What will DNFB be at month-end if nothing changes?"],
    });
  }

  function drawBacklog(fig, bl, fac) {
    const el = fig.querySelector('[data-chart="fc"]');
    const fc = bl.forecast || [];
    const floor = d3.min(fc, (d) => d.dnfb_amt);
    const start = { date: C.meta.as_of, dnfb_amt: bl.current_dnfb };
    const scen = d3.groups(fc, (d) => d.added_coders).sort((a, b) => a[0] - b[0]).map(([k, v]) => {
      const pts = [start, ...v.slice().sort((a, b) => (a.date < b.date ? -1 : 1))];
      const peak = pts.reduce((a, b) => (b.dnfb_amt > a.dnfb_amt ? b : a));
      const low = pts.find((p) => p.dnfb_amt <= floor * 1.001);
      return { k, pts, end: pts[pts.length - 1], peak, low };
    });
    const W = width(el), H = 230, m = { t: 22, r: 14, b: 26, l: 52 }, w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleTime().domain([R().parseDate(start.date), R().parseDate(fc[fc.length - 1].date)]).range([0, w]);
    const y = d3.scaleLinear().domain([0, d3.max(fc, (d) => d.dnfb_amt) * 1.1]).nice().range([h, 0]);
    gridY(g, y, w, usdTick);
    xTime(g, x, h, Math.max(3, Math.floor(w / 80)));
    const floorDays = bl.daily_discharges && bl.avg_charges ? floor / (bl.daily_discharges * bl.avg_charges) : null;
    g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(floor)).attr("y2", y(floor)).style("stroke", "var(--text-2)").style("stroke-dasharray", "3,3").style("stroke-opacity", 0.7);
    g.append("text").attr("x", w).attr("y", y(floor) + 13).attr("text-anchor", "end").attr("font-size", 12).style("fill", "var(--muted)")
      .text(`Working level ${usd(floor)}${floorDays ? `, ${num(floorDays)} days of discharges` : ""}`);
    const line = d3.line().x((p) => x(R().parseDate(p.date))).y((p) => y(p.dnfb_amt)).curve(d3.curveMonotoneX);
    const drawn = scen.filter((s) => s.k <= 2);
    const words = ["No added coders", "One contract coder", "Two contract coders"];
    drawn.slice().reverse().forEach((s) => {
      const zero = s.k === 0;
      g.append("path").datum(s.pts).attr("d", line).style("fill", "none").style("stroke", zero ? "var(--accent)" : "var(--text)")
        .style("stroke-width", zero ? 2.2 : 1.5).style("stroke-opacity", zero ? 1 : s.k === 1 ? 0.85 : 0.5).style("stroke-dasharray", s.k === 2 ? "4,3" : null);
    });
    drawn.forEach((s) => {
      if (s.k === 0) {
        haloText(g, w, y(s.peak.dnfb_amt) - 8, `${words[0]}, ${usd(s.end.dnfb_amt)}`, "end", "var(--accent)", 600);
      } else if (s.low) {
        // Where each staffing level reaches the working level, with the date: a dot on the line, the label above it.
        const lx = x(R().parseDate(s.low.date));
        g.append("circle").attr("cx", lx).attr("cy", y(floor)).attr("r", 3.2).style("fill", "var(--text)");
        const lab = `${words[s.k].replace(" contract", "")} · ${R().dateShort(s.low.date)}`, tw = textWidth(svg, [lab], 12, 600);
        haloText(g, Math.max(tw / 2, Math.min(w + m.r - tw / 2 - 2, lx)), y(floor) - 9 - (s.k === 2 ? 16 : 0), lab, "middle", "var(--text)", 600);
      }
    });
    hoverX(g, w, h, x, scen[0].pts.map((p) => p.date), (d) => tip(R().date(d), scen.map((s) => {
      const p = s.pts.find((q) => q.date === d);
      return [s.k === 0 ? "No added coders" : `${s.k} added coder${s.k > 1 ? "s" : ""}`, p ? usd(p.dnfb_amt) : "—"];
    })));
    const s0 = scen[0], s1 = scen.find((s) => s.k === 1), s2 = scen.find((s) => s.k === 2);
    const ttl = fig.querySelector("[data-fc-title]");
    if (ttl && s1 && s1.low) ttl.textContent = `One contract coder clears the backlog by ${R().dateShort(s1.low.date)}; without help it reaches ${usd((s0.end || s0.peak).dnfb_amt)} by ${R().dateShort((s0.end || s0.peak).date)}`;
    const gap = (bl.daily_discharges - bl.coded_per_day) * (bl.avg_charges || 0);
    const wks = Math.round(fc.filter((d) => d.added_coders === s0.k).length / 7);
    fig.querySelector("[data-fc-table]").innerHTML = `<table class="wl ops-fc"><thead><tr><th>Added coders</th><th class="num">Unbilled in ${wks} weeks</th><th class="num">At working level by</th></tr></thead>
      <tbody>${scen.map((s) => `<tr${s.k === 0 ? ` class="ops-hot"` : ""}><td>${s.k === 0 ? "None" : num(s.k)}</td><td class="num">${usd(s.end.dnfb_amt)}</td><td class="num">${s.low ? esc(R().dateShort(s.low.date)) : `<span class="ops-hotnum">Not in ${wks} weeks</span>`}</td></tr>`).join("")}</tbody></table>
      <p class="fig-note">Discharges arrive at ${num(bl.daily_discharges, 1)} a day and coding closes ${num(bl.coded_per_day, 1)}, so unbilled dollars at ${esc(R().facName(fac))} grow by about ${esc(usd(gap))} a day.${s1 && s1.low ? ` One contract coder brings them to the working level by ${esc(R().dateShort(s1.low.date))}${s2 && s2.low ? `, two by ${esc(R().dateShort(s2.low.date))}` : ""}.` : ""}</p>`;
    R().bindAsk(fig, {
      kind: "Forecast", title: `Coding backlog forecast, ${R().facName(fac)}`, sub: `${usd(bl.current_dnfb)} today · ${usd(s0.end.dnfb_amt)} in ${wks} weeks with no change`,
      context: `Backlog model for ${R().facName(fac)}: ${bl.daily_discharges} inpatient discharges a day, ${bl.coded_per_day} coded a day, average charges ${usd(bl.avg_charges)}, DNFB today ${usd(bl.current_dnfb)}. In ${wks} weeks: ${scen.map((s) => `${s.k} added coders ${usd(s.end.dnfb_amt)}${s.low ? ` (working level by ${s.low.date})` : ""}`).join("; ")}.`,
      prompts: ["How many contract coders should we approve, and for how long?", "What does the backlog cost us in delayed cash each week?", "Which accounts should the contract coders take first?"],
    });
  }

  // --- 04 Authorizations for the next 21 days ----------------------------------------------------------------------------
  const AUTH_ORDER = ["Not started", "Submitted, pending", "Approved", "Not required"];
  const authRank = (s) => { const i = AUTH_ORDER.indexOf(s); return i < 0 ? 99 : i; };
  function authColor(s) {
    if (/not started/i.test(s)) return { fill: "var(--accent)", dark: true, accent: true };
    if (/pending/i.test(s)) return { fill: "var(--text)", dark: true };
    if (/^approved/i.test(s)) return { fill: "var(--text-2)", dark: true };
    return { fill: "var(--neutral)", dark: false };
  }
  function visitAsk(r) {
    const svc = r.drg ? `DRG ${r.drg} ${r.drg_name || ""}` : `${r.proc_code || ""} ${r.proc_desc || ""}`;
    return {
      kind: "Scheduled visit", title: `${r.patient_name} · ${R().dateShort(r.service_date)}`, sub: `${r.auth_status_today} · ${p0(r.p_auth_missing)} chance it is missing · ${usd0(r.at_risk_amt)} at risk`,
      context: `Scheduled visit ${r.case_id} on ${r.service_date} at ${R().facName(r.facility_code)}: ${r.patient_name}, ${r.patient_class}, ${r.service_line}, ${svc}. Payer ${r.payer_name} (${r.plan_type}). Authorization ${r.auth_status_today}; eligibility ${r.elig_status_today}; estimate ${r.estimate_given ? "given" : "not given"}. Expected payment ${R().usdFull(r.expected_allowed)}, patient share ${R().usdFull(r.patient_resp)}. Predicted chance the authorization is missing on the day of service ${p0(r.p_auth_missing)}; ${R().usdFull(r.at_risk_amt)} at risk. Data as of ${C.meta.as_of}.`,
      prompts: ["Draft the authorization request for this visit.", `What does ${r.payer_name} require to authorize this service?`, "Should this visit be rescheduled if the authorization is not approved in time?", "Why is the chance of a missing authorization this high?"],
    };
  }
  function openVisit(r) {
    if (!r || !window.RCMDrawer) return;
    window.RCMDrawer.open(r.case_id, {
      patient_name: r.patient_name, service: r.drg ? `DRG ${r.drg}` : r.proc_code || "", service_desc: r.drg ? r.drg_name : r.proc_desc, payer: r.payer_name,
      service_date: r.service_date, reason: `Authorization ${String(r.auth_status_today).toLowerCase()}, ${p0(r.p_auth_missing)} chance it is missing on the day of service, ${usd0(r.at_risk_amt)} at risk`,
      queue: "Authorization needed for scheduled services",
    });
  }
  function chAuth() {
    const a = C.auth, sc = C.D.sched || {};
    if (!a.st.length) return;
    const nd = a.days.length;
    const byDay = (sc.by_day || []).filter((r) => isNeed(r.auth_status_today));
    const needOn = (d) => sum(byDay.filter((r) => r.service_date === d), (r) => r.n);
    const peakDay = a.days.reduce((x, d) => (needOn(d) > needOn(x) ? d : x), a.days[0]);
    const calHeading = nd ? `Visits still waiting on approval rise from ${num(needOn(a.days[0]))} on ${R().dateShort(a.days[0])} to ${num(needOn(peakDay))} on ${R().dateShort(peakDay)}` : "Scheduled visits";
    const inner = chapter("ops-auth", "04", "Authorizations",
      `${num(a.needN)} visits in the next ${nd} days still need an approved authorization; ${usd(a.needRisk)} of expected payment is at risk`,
      "Every scheduled visit by day and authorization status, the visits most likely to arrive without one and the dollars each status puts at risk. Click a day to list its visits.");
    const more = R().moreInfo("opsAuthInfo", "More info · authorization risk", [
      { label: "What it is", html: `Every visit on the schedule for the next ${nd} days, with the authorization status in Epic today. A visit that goes ahead without a required approval is usually denied.` },
      { label: "How the risk is computed", html: "A model trained on past visits gives the chance that the authorization is still missing on the day of service, from the payer, the service, the status today and the days left. Dollars at risk are the expected payment times that chance." },
      { label: "Why it matters", html: "Authorization denials are among the most preventable. Getting the approval before the visit costs a phone call or a portal request; appealing afterwards costs far more and often fails." },
      { label: "What to do", html: "Work not-started requests for the next week first, then chase pending requests that are close to the visit date, and reschedule elective visits that cannot be approved in time." },
    ]);
    inner.innerHTML = `<div class="bento">
      <div class="fig span-12" id="opsAuthCal"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Scheduled visits by day and authorization status, ${esc(R().dateShort(a.days[0]))} to ${esc(R().date(a.days[nd - 1]))}</div>
        <h3>${esc(calHeading)}</h3>
        <p class="sub">Bars count the visits still waiting on an authorization. Darker cells hold more visits in that row. Weekends are shaded.</p>
      </div><div class="legend-inline"><span><i class="sw bad"></i>Not started</span><span><i class="sw ink" style="opacity:.5"></i>Submitted, pending</span></div></div>
      ${more}<div class="chart" data-chart="cal"></div></div>
      <div class="fig span-5" id="opsAuthStatus"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Visits, expected payment and dollars at risk by status</div>
        <h3>Not-started requests carry ${esc(usd(a.notStarted.risk))} of the ${esc(usd(a.needRisk))} at risk on visits still waiting for approval</h3>
      </div></div><div class="chart" data-chart="status"></div></div>
      <div class="fig span-7" id="opsAuthPayer"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Dollars at risk by payer, ${num((sc.rows || []).length)} riskiest visits</div>
        <h3 data-payer-title>Dollars at risk by payer</h3>
      </div></div><div class="chart" data-chart="payer"></div></div>
      <div class="fig span-12" id="opsAuthList"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Visits most likely to arrive without an authorization</div>
        <h3 data-auth-title></h3>
        <p class="sub">Ranked by dollars at risk. Click a visit to open it; right-click to have Copilot draft the request.</p>
      </div></div>
      <div class="ops-tools" data-auth-tools></div><div data-auth-table></div></div>
    </div>`;
    safe("auth calendar", () => drawAuthCal(inner.querySelector('[data-chart="cal"]')));
    safe("auth status", () => drawAuthStatus(inner.querySelector('[data-chart="status"]')));
    safe("auth payer", () => drawAuthPayer(inner.querySelector('[data-chart="payer"]')));
    const tools = inner.querySelector("[data-auth-tools]");
    tools.addEventListener("click", (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.dataset.authStatus != null) S.auth.status = b.dataset.authStatus;
      else if (b.dataset.authDay != null) S.auth.day = b.dataset.authDay;
      else return;
      S.auth.shown = 12;
      authList();
      markAuthDay();
    });
    authList();
    const visits = sc.rows || [];
    askHead("#opsAuthStatus", { title: "Scheduled visits by authorization status", sub: `${num(a.needN)} need an authorization · ${usd(a.needRisk)} at risk`,
      context: `Scheduled visits in the next ${nd} days by authorization status: ${a.st.map((x) => `${x.auth_status_today} ${num(x.n)} visits, ${usd(x.amt)} expected, ${usd(x.risk)} at risk`).join("; ")}.`,
      prompts: ["Why do approved visits still carry some risk?", "How many requests would the team need to send each day to clear the backlog?", "Which payers take longest to approve?"] });
    askHead("#opsAuthList", { title: "Visits most likely to arrive without an authorization", sub: `${num(visits.length)} visits · ${usd(sum(visits, (r) => r.at_risk_amt))} at risk`,
      context: `The ${visits.length} scheduled visits with the most dollars at risk of a missing authorization. Top 5: ${visits.slice().sort((x, y) => y.at_risk_amt - x.at_risk_amt).slice(0, 5).map((r) => `${r.patient_name} ${r.service_date} ${r.payer_name} ${r.auth_status_today} ${p0(r.p_auth_missing)} missing, ${usd0(r.at_risk_amt)} at risk`).join("; ")}.`,
      prompts: ["Build tomorrow's call list for the authorization team.", "Which of these visits should be rescheduled?", "Draft the authorization requests for the top five visits."] });
    R().bindAsk(inner.querySelector("#opsAuthCal .card-head"), {
      kind: "Figure", title: "Scheduled visits by day and authorization status", sub: `${num(a.total)} visits · ${num(a.needN)} need an authorization`,
      context: `Scheduled visits ${a.days[0]} to ${a.days[nd - 1]}: ${a.st.map((s) => `${s.auth_status_today} ${num(s.n)} visits, ${usd(s.amt)} expected, ${usd(s.risk)} at risk`).join("; ")}.`,
      prompts: ["Which days next week have the most visits without an approved authorization?", "How many authorization requests must go out today to stay ahead?", "Which services need authorization most often?"],
    });
  }
  function authRows() {
    const rows = ((C.D.sched || {}).rows || []).slice().sort((a, b) => b.at_risk_amt - a.at_risk_amt);
    return rows.filter((r) => (!S.auth.day || r.service_date === S.auth.day) && (!S.auth.status || r.auth_status_today === S.auth.status));
  }
  function authList() {
    const fig = document.getElementById("opsAuthList");
    if (!fig) return;
    const all = (C.D.sched || {}).rows || [], rows = authRows();
    const statuses = uniq(all.map((r) => r.auth_status_today)).sort((x, y) => authRank(x) - authRank(y));
    fig.querySelector("[data-auth-tools]").innerHTML = chipRow("Status", [{ v: "", label: "All statuses" }, ...statuses.map((s) => ({ v: s, label: s, n: num(all.filter((r) => r.auth_status_today === s).length) }))], S.auth.status, "data-auth-status") +
      (S.auth.day ? chipRow("Day", [{ v: "", label: "All days" }, { v: S.auth.day, label: R().date(S.auth.day) }], S.auth.day, "data-auth-day") : "");
    fig.querySelector("[data-auth-title]").textContent = !S.auth.day && !S.auth.status
      ? `The ${num(rows.length)} riskiest visits hold ${usd(sum(rows, (r) => r.at_risk_amt))} of the ${usd(C.auth.needRisk)} at risk`
      : `${num(rows.length)} visits${S.auth.day ? ` on ${R().date(S.auth.day)}` : ""} with ${usd(sum(rows, (r) => r.at_risk_amt))} at risk`;
    const today = C.meta.as_of;
    const authStep = (r) => {
      const ns = /not started/i.test(r.auth_status_today), payer = R().payerShort(r.payer_id);
      const extra = [/not yet/i.test(r.elig_status_today) ? "run the eligibility check" : "", r.estimate_given ? "" : "give the patient an estimate"].filter(Boolean);
      return stepHtml(`${ns ? `Submit the authorization request to ${payer}` : `Follow up the pending request with ${payer}`}${extra.length ? `; ${extra.join(" and ")}` : ""}`,
        "", `${r.auth_status_today}, eligibility ${String(r.elig_status_today).toLowerCase()}`);
    };
    pagedTable(fig.querySelector("[data-auth-table]"), {
      rows, st: S.auth, page: 12, key: (r) => r.case_id, ask: visitAsk, open: openVisit, redraw: authList, sub: authStep,
      hot: (r) => dayDiff(today, r.service_date) <= 7 && /not started/i.test(r.auth_status_today),
      empty: "No visits match these filters.",
      cols: [
        { label: "Visit", cls: "ops-due", html: (r) => { const d = dayDiff(today, r.service_date); return `<span class="${d <= 7 ? "ops-hotnum" : ""}">${esc(dShort(r.service_date))}</span><span class="wl-sub">in ${num(d)} day${d === 1 ? "" : "s"}</span>`; } },
        { label: "Patient", html: (r) => patientCell(r.patient_name, false, `${facShort(r.facility_code)} · ${r.patient_class}`) },
        { label: "Service", html: (r) => serviceCell("", r.drg ? `DRG ${r.drg}` : r.proc_code, `${r.service_line ? `${r.service_line}: ` : ""}${r.drg ? r.drg_name : r.proc_desc}`) },
        { label: "Payer", cls: "ops-nw", html: (r) => `${esc(R().payerShort(r.payer_id))}<span class="wl-sub">${esc(r.plan_type || r.fin_class || "")}</span>` },
        { label: "Status today", cls: "ops-p3", html: (r) => `${esc(r.auth_status_today)}<span class="wl-sub${/not yet/i.test(r.elig_status_today) ? " ops-hotnum" : ""}">Eligibility ${esc(String(r.elig_status_today).toLowerCase())}</span>` },
        { label: "Chance missing", cls: "num ops-p3", html: (r) => `<span class="${r.p_auth_missing >= 0.5 ? "ops-hotnum" : ""}">${p0(r.p_auth_missing)}</span>` },
        { label: "At risk", cls: "num", lead: true, html: (r) => `<span class="ops-ev">${usd0(r.at_risk_amt)}</span><span class="wl-sub">of ${usd0(r.expected_allowed)}<span class="ops-alt-i"> at ${p0(r.p_auth_missing)}</span></span>` },
      ],
    });
  }
  function markAuthDay() {
    d3.selectAll("#opsAuthCal .ops-cal-sel").style("stroke-opacity", function () { return this.dataset.day === S.auth.day ? 1 : 0; });
  }
  function drawAuthCal(el) {
    const rows = (C.D.sched || {}).by_day || [], days = C.auth.days;
    if (!days.length) { el.innerHTML = `<p class="fig-note">No scheduled visits.</p>`; return; }
    const statuses = uniq(rows.map((r) => r.auth_status_today)).sort((x, y) => authRank(x) - authRank(y));
    const needS = statuses.filter(isNeed);
    const get = new Map(rows.map((r) => [`${r.service_date}|${r.auth_status_today}`, r.n]));
    const W = width(el), lw = W < 760 ? 118 : 142, cw = Math.max(16, (W - lw - 2) / days.length);
    const barH = 82, headH = 34, rh = 27, hy = barH + 12, gy = hy + headH, H = gy + statuses.length * rh + 4;
    const svg = mkSvg(el, W, H), gx = (i) => lw + i * cw;
    days.forEach((d, i) => {
      const wd = R().parseDate(d).getDay();
      if (wd === 0 || wd === 6) svg.append("rect").attr("x", gx(i)).attr("y", 0).attr("width", cw).attr("height", H).style("fill", "var(--surface-2)");
    });
    const need = days.map((d) => needS.map((s) => get.get(`${d}|${s}`) || 0));
    const y = d3.scaleLinear().domain([0, d3.max(need, (v) => d3.sum(v)) || 1]).range([barH, 14]);
    svg.append("line").attr("x1", lw).attr("x2", W).attr("y1", barH).attr("y2", barH).style("stroke", "var(--border-strong)");
    days.forEach((d, i) => {
      let acc = 0;
      needS.forEach((s, j) => {
        const v = need[i][j];
        if (!v) return;
        svg.append("rect").attr("x", gx(i) + cw * 0.2).attr("width", cw * 0.6).attr("y", y(acc + v)).attr("height", Math.max(0.5, y(acc) - y(acc + v)))
          .style("fill", authColor(s).fill).style("fill-opacity", j === 0 ? 1 : 0.5);
        acc += v;
      });
      if (acc) svg.append("text").attr("x", gx(i) + cw / 2).attr("y", y(acc) - 3).attr("text-anchor", "middle").attr("font-size", cw < 30 ? 11 : 12).style("fill", "var(--text-2)").text(acc);
    });
    svg.append("text").attr("x", 0).attr("y", 30).attr("font-size", 12.5).attr("font-weight", 600).style("fill", "var(--text)").text("Still need approval");
    svg.append("text").attr("x", 0).attr("y", 45).attr("font-size", 12).style("fill", "var(--muted)").text(`${num(C.auth.needN)} visits in ${days.length} days`);
    let prevMonth = null;
    days.forEach((d, i) => {
      const dt = R().parseDate(d), mo = dt.getMonth();
      const head = prevMonth !== null && mo !== prevMonth ? R().monthLabel(d).split(" ")[0] : "SMTWTFS"[dt.getDay()];
      if (prevMonth !== null && mo !== prevMonth) svg.append("line").attr("x1", gx(i)).attr("x2", gx(i)).attr("y1", hy - 2).attr("y2", H).style("stroke", "var(--border-strong)");
      prevMonth = mo;
      svg.append("text").attr("x", gx(i) + cw / 2).attr("y", hy + 12).attr("text-anchor", "middle").attr("font-size", 12).style("fill", "var(--muted)").text(head);
      svg.append("text").attr("x", gx(i) + cw / 2).attr("y", hy + 26).attr("text-anchor", "middle").attr("font-size", 12).style("fill", "var(--text-2)").text(dt.getDate());
    });
    svg.append("text").attr("x", 0).attr("y", hy + 26).attr("font-size", 12).style("fill", "var(--muted)").text(R().parseDate(days[0]).toLocaleString("en-US", { month: "long", year: "numeric" }));
    statuses.forEach((s, ri) => {
      const vals = days.map((d) => get.get(`${d}|${s}`) || 0), rmx = d3.max(vals) || 1, col = authColor(s), yy = gy + ri * rh;
      svg.append("text").attr("x", 0).attr("y", yy + rh / 2 + 4).attr("font-size", 12.5).style("fill", "var(--text-2)").text(s);
      days.forEach((d, i) => {
        const v = vals[i], k = v / rmx;
        svg.append("rect").attr("x", gx(i) + 1).attr("y", yy + 1).attr("width", cw - 2).attr("height", rh - 2).attr("rx", 1.5)
          .style("fill", col.fill).style("fill-opacity", v ? 0.1 + 0.72 * k : 0.035);
        // Text colour comes from CSS classes so it stays legible in both themes.
        const cls = `ops-cal-t${col.dark && k > 0.55 ? " inv" : ""}${col.accent ? " a" : ""}${k > 0.55 && k <= 0.8 ? " m" : ""}`;
        if (v) svg.append("text").attr("class", cls).attr("x", gx(i) + cw / 2).attr("y", yy + rh / 2 + 3.5).attr("text-anchor", "middle").attr("font-size", cw < 30 ? 11 : 12).text(v);
      });
    });
    days.forEach((d, i) => {
      svg.append("rect").attr("class", "ops-cal-sel").attr("data-day", d).attr("x", gx(i) + 0.5).attr("y", 0.5).attr("width", cw - 1).attr("height", H - 1)
        .style("fill", "none").style("stroke", "var(--accent)").style("stroke-width", 1.5).style("stroke-opacity", S.auth.day === d ? 1 : 0).style("pointer-events", "none");
      svg.append("rect").attr("x", gx(i)).attr("y", 0).attr("width", cw).attr("height", H).style("fill", "transparent").style("cursor", "pointer")
        .on("mousemove", (ev) => R().showTip(ev, tip(R().date(d), statuses.map((s) => [s, num(get.get(`${d}|${s}`) || 0)]), "Click to list this day's riskiest visits")))
        .on("mouseleave", () => R().hideTip())
        .on("click", () => { S.auth.day = S.auth.day === d ? "" : d; S.auth.shown = 12; authList(); markAuthDay(); });
    });
  }
  function drawAuthStatus(el) {
    const st = C.auth.st.slice().sort((x, y) => authRank(x.auth_status_today) - authRank(y.auth_status_today));
    const mxR = d3.max(st, (s) => s.risk) || 1;
    el.innerHTML = `<table class="wl ops-st"><thead><tr><th>Status</th><th class="num">Visits</th><th class="num">Expected payment</th><th class="num">At risk</th></tr></thead>
      <tbody>${st.map((s) => `<tr data-s="${esc(s.auth_status_today)}"><td><i class="ops-key" style="background:${authColor(s.auth_status_today).fill}"></i>${esc(s.auth_status_today)}</td><td class="num">${num(s.n)}</td><td class="num">${usd(s.amt)}</td>
        <td class="num"><span class="${isNeed(s.auth_status_today) && s.risk === mxR ? "ops-hotnum" : ""}">${s.risk ? usd(s.risk) : "—"}</span><span class="ops-bar"><i style="width:${(100 * s.risk / mxR).toFixed(1)}%"></i></span></td></tr>`).join("")}</tbody>
      <tfoot><tr class="ops-total"><td>All scheduled visits</td><td class="num">${num(C.auth.total || sum(st, (s) => s.n))}</td><td class="num">${usd(sum(st, (s) => s.amt))}</td><td class="num">${usd(sum(st, (s) => s.risk))}</td></tr></tfoot></table>
      <p class="fig-note">${p0(C.auth.needRisk / (sum(st, (s) => s.risk) || 1))} of the dollars at risk sit with visits whose request is not started or still pending. Approved visits keep a small risk where the approval may not cover the service billed.</p>`;
    el.querySelectorAll("tr[data-s]").forEach((tr) => {
      const s = st.find((x) => x.auth_status_today === tr.dataset.s);
      R().bindAsk(tr, {
        kind: "Authorization status", title: `${s.auth_status_today}: ${num(s.n)} visits`, sub: `${usd(s.amt)} expected · ${usd(s.risk)} at risk`,
        context: `Scheduled visits in the next ${C.auth.days.length} days with authorization status ${s.auth_status_today}: ${num(s.n)} visits, ${usd(s.amt)} expected payment, ${usd(s.risk)} at risk.`,
        prompts: [`Which ${s.auth_status_today.toLowerCase()} visits are coming up first?`, "Which payers are slowest to approve?", "How many requests can the team send today?"],
      });
    });
  }
  function drawAuthPayer(el) {
    const rows = (C.D.sched || {}).rows || [];
    const by = d3.rollups(rows, (v) => ({ risk: sum(v, (r) => r.at_risk_amt), n: v.length, ns: v.filter((r) => /not started/i.test(r.auth_status_today)).length }), (r) => r.payer_id)
      .map(([pid, o]) => ({ pid, ...o })).sort((a, b) => b.risk - a.risk).slice(0, 9);
    const ttl = el.closest(".fig").querySelector("[data-payer-title]");
    if (ttl && by.length) ttl.textContent = `${R().payerShort(by[0].pid)} visits carry ${usd(by[0].risk)} of the risk, the most of any payer`;
    window.RCMCharts.render(el, {
      kind: "bars", fmt: "usd", valueLabel: "At risk", rowHeight: 27, labelWidth: d3.max(by, (b) => R().payerShort(b.pid).length) * 7.2 + 16,
      rows: by.map((b, i) => ({ label: R().payerShort(b.pid), value: b.risk, highlight: i === 0, sub: `${num(b.n)} visits, ${num(b.ns)} not started` })),
    });
    R().bindAsk(el.closest(".fig"), {
      kind: "Figure", title: "Dollars at risk by payer", sub: `${num(rows.length)} riskiest visits`,
      context: `Among the ${rows.length} scheduled visits most likely to arrive without an authorization: ${by.map((b) => `${R().payerName(b.pid)} ${usd(b.risk)} at risk on ${b.n} visits (${b.ns} not started)`).join("; ")}.`,
      prompts: ["Which of these payers changed their authorization rules this year?", "Which services drive the risk for the top payer?", "Draft a call list for the authorization team for tomorrow."],
    });
  }

  // --- 05 Denials and appeals --------------------------------------------------------------------------------------------
  const STAGE_ORDER = ["In rework", "Not started", "Corrected claim sent", "Appeal submitted"];
  const stageRank = (s) => { const i = STAGE_ORDER.indexOf(s); return i < 0 ? 99 : i; };
  const stageStyle = (s) => (/rework|not started/i.test(s) ? { fill: "var(--accent)", op: 1 } : /appeal/i.test(s) ? { fill: "var(--text)", op: 0.72 } : { fill: "var(--text)", op: 0.32 });
  function parseDenial(it) {
    const m = /^(\S+)\s+(.+?)\s+\(([^)]+)\)\s*$/.exec(it.reason || "");
    return m ? { carc: m[1], cat: m[2], stage: m[3] } : { carc: "", cat: it.reason || "", stage: "" };
  }
  const isDenialItem = (it) => /denial|appeal/i.test(`${it.queue} ${it.team}`);
  function chDenials() {
    const os = (C.D.denials || {}).open_stage || [];
    const items = C.items.filter(isDenialItem);
    const dq = C.queues.filter((q) => /denial/i.test(q.queue));
    const openN = sum(os, (r) => r.n), openAmt = sum(os, (r) => r.amt);
    const rework = os.filter((r) => /rework|not started/i.test(r.stage));
    const reworkAmt = sum(rework, (r) => r.amt);
    const soon = items.filter((it) => it.days_left >= 0 && it.days_left <= 14), pastN = items.filter((it) => it.days_left < 0).length;
    const inner = chapter("ops-denials", "05", "Denials and appeals",
      `${num(openN)} open denials hold ${usd(openAmt)}; ${usd(reworkAmt)} of it is still in rework and has not gone back to the payer`,
      `Open denials by category and stage, the appeal deadlines of the ranked denial items, and the ${num(soon.length)} items whose deadline falls within 14 days.`);
    const more = R().moreInfo("opsDenInfo", "More info · stages and deadlines", [
      { label: "Stages", html: "In rework means the denial is open and nothing has gone back to the payer yet. Corrected claim sent and appeal submitted mean the team has acted and the payer has not answered. Only the first needs a person today." },
      { label: "Deadlines", html: "The appeal deadline is the payer's limit for a first-level appeal, counted from the denial. Items past the deadline whose appeal was already sent are waiting on the payer; items past it with nothing sent are at risk of write-off." },
      { label: "Expected recovery", html: "The appeal model gives each open denial a chance of recovery from the payer, the denial reason, the service, the amount and the history of similar appeals. Expected recovery is the denied amount times that chance." },
      { label: "Why it matters", html: "A denial worked in the first two weeks is recovered far more often than one worked near the deadline, and a missed appeal window turns the whole amount into a write-off." },
    ]);
    inner.innerHTML = `<div class="bento">
      <div class="fig span-7" id="opsDenStage"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Open denials by category and stage, ${esc(R().date(C.meta.as_of))}</div>
        <h3>${esc(usd(reworkAmt))} of open denials still sits with the team</h3>
        <p class="sub">Click a category to list its items below.</p>
      </div><div class="legend-inline"><span><i class="sw bad"></i>In rework</span><span><i class="sw ink" style="opacity:.32"></i>Corrected claim sent</span><span><i class="sw ink" style="opacity:.72"></i>Appeal submitted</span></div></div>
      ${more}<div class="chart" data-chart="stage"></div></div>
      <div class="fig span-5" id="opsDenDue"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Appeal deadlines of the ${num(items.length)} ranked denial items, by week</div>
        <h3>${pastN ? `${num(pastN)} appeals are past their deadline; ${num(soon.length)} more fall in the next 14 days` : `${num(soon.length)} deadlines fall in the next 14 days`}</h3>
      </div></div>
      <div class="chart" data-chart="due"></div></div>
      <div class="fig span-12" id="opsDenList"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Denial work items from ${esc(dq.map((q) => q.wq_id).join(", "))}, soonest deadline first</div>
        <h3 data-den-title></h3>
        <p class="sub">An orange rule marks an appeal deadline within 7 days or past. Click a row to open the account and its denial history.</p>
      </div></div>
      <div class="ops-tools" data-den-tools></div><div data-den-table></div></div>
    </div>`;
    safe("denial stages", () => drawDenialStages(inner.querySelector('[data-chart="stage"]'), os));
    askHead("#opsDenStage", { title: "Open denials by category and stage", sub: `${num(openN)} open · ${usd(openAmt)} · ${usd(reworkAmt)} in rework`,
      context: `Open denials on ${C.meta.as_of} by category and stage: ${os.map((r) => `${r.category} ${r.stage} ${num(r.n)} (${usd(r.amt)})`).join("; ")}.`,
      prompts: ["Which categories have the most dollars still in rework?", "How long have the in-rework denials been open?", "Which categories do we win most often on appeal?"] });
    safe("denial deadlines", () => drawDeadlines(inner.querySelector('[data-chart="due"]'), items));
    inner.querySelector("[data-den-tools]").addEventListener("click", (ev) => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.dataset.denCat != null) S.den.cat = b.dataset.denCat;
      else if (b.dataset.denStage != null) S.den.stage = b.dataset.denStage;
      else return;
      S.den.shown = 12;
      denList();
    });
    denList();
    askHead("#opsDenList", { title: "Denial work items, soonest deadline first", sub: `${num(items.length)} items · ${num(soon.length)} due within 14 days`,
      context: `Ranked denial work items from ${dq.map((q) => q.wq_id).join(", ")}: ${items.length} items, ${usd(sum(items, (it) => it.amount))} denied, ${usd(sum(items, (it) => it.expected_value))} expected recovery; ${soon.length} have an appeal deadline within 14 days.`,
      prompts: ["Which appeals should go out this week, in order?", "Draft an appeal letter for the highest-value medical necessity denial on an Epic patient.", "Which denials are past the deadline with nothing sent?"] });
  }
  function denList() {
    const fig = document.getElementById("opsDenList");
    if (!fig) return;
    const all = C.items.filter(isDenialItem).map((it) => Object.assign({ it }, parseDenial(it)));
    const cats = d3.rollups(all, (v) => v.length, (d) => d.cat).sort((a, b) => b[1] - a[1]);
    const stages = d3.rollups(all, (v) => v.length, (d) => d.stage).sort((a, b) => stageRank(a[0]) - stageRank(b[0]));
    const rows = all.filter((d) => (!S.den.cat || d.cat === S.den.cat) && (!S.den.stage || d.stage === S.den.stage))
      .sort((a, b) => { const x = a.it.days_left, y = b.it.days_left; if ((x < 0) !== (y < 0)) return x < 0 ? 1 : -1; return x < 0 ? y - x : x - y; });
    fig.querySelector("[data-den-tools]").innerHTML =
      chipRow("Category", [{ v: "", label: "All categories" }, ...cats.map(([c, n]) => ({ v: c, label: c, n: num(n) }))], S.den.cat, "data-den-cat") +
      chipRow("Stage", [{ v: "", label: "All stages" }, ...stages.map(([s, n]) => ({ v: s, label: s, n: num(n) }))], S.den.stage, "data-den-stage");
    const soon = rows.filter((d) => d.it.days_left >= 0 && d.it.days_left <= 14);
    const past = rows.filter((d) => d.it.days_left < 0);
    fig.querySelector("[data-den-title]").textContent = `${num(rows.length)} denial items, ${usd(sum(rows, (d) => d.it.amount))} denied; ${past.length ? `${num(past.length)} past the deadline and ` : ""}${num(soon.length)} due within 14 days`;
    pagedTable(fig.querySelector("[data-den-table]"), {
      rows, st: S.den, page: 12, key: (d) => d.it.item_id, redraw: denList,
      ask: (d) => itemAsk(d.it), open: (d) => openItem(d.it), sub: (d) => stepHtml(d.it.next_step, ""),
      hot: (d) => d.it.days_left != null && d.it.days_left <= 7,
      empty: "No denial items match these filters.",
      cols: [
        { label: "Appeal deadline", cls: "ops-due", html: (d) => `<span class="${d.it.days_left <= 14 && d.it.days_left >= 0 ? "ops-hotnum" : ""}">${esc(dShort(d.it.deadline))}</span><span class="wl-sub">${esc(dueText(d.it.days_left))}</span>` },
        { label: "Patient", html: (d) => patientCell(d.it.patient_name, d.it.chart_linked, `${facShort(d.it.facility_code)} · ${d.it.patient_class}`) },
        { label: "Denial", html: (d) => `<span class="mono">${esc(d.carc)}</span> ${esc(d.cat)}<span class="wl-sub">${esc(d.stage)}</span>` },
        { label: "Payer and service", html: (d) => serviceCell(d.it.payer, d.it.service, d.it.service_desc) },
        { label: "Denied", cls: "num ops-p3", html: (d) => usd0(d.it.amount) },
        { label: "Chance", cls: "num ops-p3", html: (d) => p0(d.it.probability) },
        { label: "Expected recovery", cls: "num", lead: true, html: (d) => `<span class="ops-ev">${usd0(d.it.expected_value)}</span><span class="wl-sub ops-alt-b">of ${usd0(d.it.amount)} at ${p0(d.it.probability)}</span>` },
      ],
    });
  }
  function drawDenialStages(el, os) {
    if (!os.length) { el.innerHTML = `<p class="fig-note">No open denials.</p>`; return; }
    const stages = uniq(os.map((r) => r.stage)).sort((a, b) => stageRank(a) - stageRank(b));
    const cats = d3.rollups(os, (v) => ({ n: sum(v, (r) => r.n), amt: sum(v, (r) => r.amt), by: new Map(v.map((r) => [r.stage, r])) }), (r) => r.category)
      .map(([category, o]) => ({ category, ...o })).sort((a, b) => b.amt - a.amt);
    const W = width(el), rh = 27, rw = 112;
    const svg = mkSvg(el, W, cats.length * rh + 4);
    const lw = Math.min(W * 0.45, textWidth(svg, cats.map((c) => c.category), 12, 600) + 12);
    const x = d3.scaleLinear().domain([0, d3.max(cats, (c) => c.amt) || 1]).range([0, Math.max(60, W - lw - rw)]);
    cats.forEach((c, i) => {
      const g = svg.append("g").attr("transform", `translate(${lw},${i * rh})`).style("cursor", "pointer");
      const on = S.den.cat === c.category;
      g.append("text").attr("x", -10).attr("y", rh / 2 + 4).attr("text-anchor", "end").attr("font-size", 12).attr("font-weight", on ? 600 : 400).style("fill", on ? "var(--text)" : "var(--text-2)").text(c.category);
      let acc = 0;
      stages.forEach((s) => {
        const r = c.by.get(s);
        if (!r) return;
        const st = stageStyle(s);
        onTip(g.append("rect").datum(r).attr("x", x(acc)).attr("y", 5).attr("width", Math.max(1, x(r.amt))).attr("height", rh - 10).attr("rx", 1)
          .style("fill", st.fill).style("fill-opacity", st.op), (d) => tip(`${c.category} · ${s}`, [["Denials", num(d.n)], ["Denied", usd(d.amt)]]));
        // The dollars still in rework, printed on the orange segment when it is wide enough.
        if (/rework/i.test(s) && x(r.amt) >= 48) g.append("text").attr("x", x(acc) + 6).attr("y", rh / 2 + 4.5).attr("font-size", 12).attr("font-weight", 700)
          .style("fill", "var(--bg)").style("pointer-events", "none").text(usd(r.amt));
        acc += r.amt;
      });
      g.append("text").attr("x", x(acc) + 7).attr("y", rh / 2 + 4).attr("font-size", 12.5).style("fill", "var(--text)").text(`${usd(c.amt)}`)
        .append("tspan").style("fill", "var(--muted)").attr("font-size", 12).text(` · ${num(c.n)}`);
      g.insert("rect", ":first-child").attr("x", -lw).attr("width", W).attr("height", rh).style("fill", on ? "var(--surface-2)" : "transparent");
      g.on("click", () => { R().hideTip(); S.den.cat = S.den.cat === c.category ? "" : c.category; S.den.shown = 12; denList(); drawDenialStages(el, os); });
      R().bindAsk(g.node(), {
        kind: "Denial category", title: `${c.category}: ${num(c.n)} open denials`, sub: `${usd(c.amt)} · ${stages.map((s) => (c.by.get(s) ? `${s} ${usd(c.by.get(s).amt)}` : "")).filter(Boolean).join(" · ")}`,
        context: `Open ${c.category} denials on ${C.meta.as_of}: ${num(c.n)} worth ${usd(c.amt)}. By stage: ${stages.map((s) => (c.by.get(s) ? `${s} ${num(c.by.get(s).n)} (${usd(c.by.get(s).amt)})` : "")).filter(Boolean).join("; ")}.`,
        prompts: [`Which ${c.category.toLowerCase()} denials should be worked first?`, "Which payers and CARC codes drive this category?", "How often do we win these appeals, and what does it cost to work them?"],
      });
    });
  }
  function drawDeadlines(el, items) {
    const nw = 10;
    const bins = [{ label: "Past", lo: -Infinity, hi: -1, past: true }];
    for (let k = 0; k < nw; k++) bins.push({ lo: 7 * k, hi: 7 * k + 6, label: R().dateShort(addDays(C.meta.as_of, 7 * k)) });
    bins.forEach((b) => {
      b.items = items.filter((it) => it.days_left >= b.lo && it.days_left <= b.hi);
      b.n = b.items.length;
      b.amt = sum(b.items, (it) => it.amount);
      b.soon = !b.past && b.lo <= 13;
    });
    const later = items.filter((it) => it.days_left >= 7 * nw);
    const W = width(el), H = 220, m = { t: 18, r: 6, b: 34, l: 30 }, w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleBand().domain(bins.map((b, i) => i)).range([0, w]).padding(0.22);
    const y = d3.scaleLinear().domain([0, d3.max(bins, (b) => b.n) || 1]).nice().range([h, 0]);
    gridY(g, y, w, (v) => num(v), 3);
    onTip(g.selectAll("rect.b").data(bins).join("rect").attr("class", "b").attr("x", (b, i) => x(i)).attr("width", x.bandwidth()).attr("rx", 1)
      .attr("y", (b) => y(b.n)).attr("height", (b) => h - y(b.n))
      .style("fill", (b) => (b.past ? "var(--accent-strong)" : b.soon ? "var(--accent)" : "var(--text)")).style("fill-opacity", (b) => (b.soon || b.past ? 1 : 0.45)),
    (b) => {
      const st = d3.rollups(b.items, (v) => v.length, (it) => parseDenial(it).stage).sort((p, q) => stageRank(p[0]) - stageRank(q[0]));
      return tip(b.past ? "Deadline already past" : `Week of ${b.label}`, [["Items", num(b.n)], ["Denied", usd(b.amt)], ...st.map(([s, n]) => [s, num(n)])]);
    });
    g.selectAll("text.v").data(bins).join("text").attr("class", "v").attr("x", (b, i) => x(i) + x.bandwidth() / 2).attr("y", (b) => y(b.n) - 4).attr("text-anchor", "middle")
      .attr("font-size", 12.5).style("fill", (b) => (b.past ? "var(--accent-strong)" : b.soon ? "var(--accent)" : "var(--text-2)")).attr("font-weight", (b) => (b.soon || b.past ? 700 : 400)).text((b) => (b.n ? b.n : ""));
    const every = x.step() < 44 ? 2 : 1;
    g.selectAll("text.l").data(bins).join("text").attr("class", "l").attr("x", (b, i) => x(i) + x.bandwidth() / 2).attr("y", h + 14).attr("text-anchor", "middle")
      .attr("font-size", 12).style("fill", "var(--muted)").text((b, i) => (i === 0 || (i - 1) % every === 0 ? b.label : ""));
    g.append("text").attr("x", x(1)).attr("y", h + 29).attr("font-size", 12).style("fill", "var(--muted)").text("Week starting");
    if (later.length) {
      el.insertAdjacentHTML("beforeend", `<p class="fig-note">${num(later.length)} more items have deadlines after ${esc(R().dateShort(addDays(C.meta.as_of, 7 * nw - 1)))}, ${esc(usd(sum(later, (it) => it.amount)))} denied.</p>`);
    }
    R().bindAsk(el.closest(".fig"), {
      kind: "Figure", title: "Appeal deadlines by week", sub: `${num(items.length)} ranked denial items`,
      context: `Appeal deadlines of ${items.length} ranked denial items: ${bins.map((b) => `${b.past ? "past" : `week of ${b.label}`} ${b.n} items (${usd(b.amt)})`).join("; ")}; ${later.length} later.`,
      prompts: ["Which appeals due in the next 14 days are worth the most?", "How many appeals can the team send this week?", "Which items past the deadline still have nothing sent?"],
    });
  }

  // --- 06 AR follow-up ------------------------------------------------------------------------------------------------
  const isArItem = (it) => /ar follow-up|no payer response|timely filing/i.test(`${it.queue} ${it.team}`);
  const waitingDays = (it) => { const m = /(\d+)\s+days/.exec(it.reason || ""); return m ? Number(m[1]) : null; };
  function chAr() {
    const arq = C.queues.filter((q) => /ar follow-up/i.test(`${q.queue} ${q.team}`));
    const nr = arq.find((q) => /no payer response/i.test(q.queue)) || arq[0];
    const tfq = arq.find((q) => /timely filing/i.test(q.queue));
    const items = C.items.filter(isArItem);
    const st = (C.D.ar || {}).by_status || [];
    const nearTf = items.filter((it) => it.days_left != null && it.days_left <= 30);
    const inner = chapter("ops-ar", "06", "AR follow-up",
      nr ? `${num(nr.items)} claims worth ${usd(nr.amount)} are waiting on a payer response; ${num(nr.due7)} are within a week of the filing limit or past it` : "Claims waiting on a payer",
      "Claims with no payer response by payer and days waiting, the claims near or past the payer's filing limit, and AR by status.");
    const more = R().moreInfo("opsArInfo", "More info · follow-up rules", [
      { label: "What it is", html: "A claim enters no-response follow-up when the payer has not paid, denied or acknowledged it within the follow-up window for its financial class. The next step is a claim status check (X12 276/277) or a call." },
      { label: "Filing limit", html: "Each payer sets a timely filing limit from the date of service. A claim already accepted by the payer has met it, but if the payer says it has no record, the clearinghouse acceptance report (277CA) is the proof. Past the limit without that proof, the claim is denied with CARC 29." },
      { label: "Timely filing queue", html: tfq ? `${esc(tfq.wq_id)} holds ${num(tfq.items)} unbilled or rejected claims within 30 days of a filing limit.` : "The timely filing queue is empty today: no unbilled or rejected claim is within 30 days of its payer's filing limit." },
      { label: "Why it matters", html: "No-response claims are the largest pool of open dollars in the work queues. Most will pay; the ones that never arrived at the payer are found only by asking." },
    ]);
    inner.innerHTML = `<div class="bento">
      <div class="fig span-7" id="opsArSwarm"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · ${num(items.length)} ranked follow-up claims by payer and days waiting</div>
        <h3>${num(nearTf.length)} of the ${num(items.length)} are within 30 days of the filing limit or past it</h3>
        <p class="sub">Each dot is a claim, sized by amount. Click a dot to open the account.</p>
      </div><div class="legend-inline"><span><i class="sw bad"></i>Filing limit within 30 days or past</span><span><i class="sw ink" style="opacity:.35"></i>More time</span></div></div>
      ${more}<div class="chart" data-chart="swarm"></div></div>
      <div class="fig span-5" id="opsArStatus"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Accounts receivable by status, ${esc(R().date(C.meta.as_of))}</div>
        <h3>${esc(usd(sum(st, (s) => s.balance)))} open; ${esc(p0(sum(st.filter((s) => /awaiting payer/i.test(s.status)), (s) => s.balance) / (sum(st, (s) => s.balance) || 1)))} is billed and waiting on payers</h3>
      </div></div><div class="chart" data-chart="status"></div></div>
      <div class="fig span-12" id="opsArList"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Follow-up claims from ${esc(arq.map((q) => q.wq_id).join(" and ") || "the AR queues")}, ranked</div>
        <h3 data-ar-title></h3>
        <p class="sub">An orange rule marks a claim within 7 days of the payer's filing limit or past it.${tfq ? "" : " The timely filing queue is empty today."}</p>
      </div></div>
      <div class="ops-tools" data-ar-tools></div><div data-ar-table></div></div>
    </div>`;
    safe("AR swarm", () => drawArSwarm(inner.querySelector('[data-chart="swarm"]'), items));
    askHead("#opsArSwarm", { title: "Follow-up claims by payer and days waiting", sub: `${num(items.length)} ranked claims · ${num(nearTf.length)} near or past the filing limit`,
      context: `Ranked no-response claims by payer: ${d3.rollups(items, (v) => v.length, (it) => it.payer).sort((x, y) => y[1] - x[1]).map(([k, v]) => `${k} ${v}`).join(", ")}. ${nearTf.length} are within 30 days of the filing limit or past it.`,
      prompts: ["Which payers have the most claims with no response, and why?", "Which claims should get a status check today?", "Is any payer slower than its contract allows?"] });
    safe("AR status", () => {
      const el = inner.querySelector('[data-chart="status"]'), rows = st.slice().sort((a, b) => b.balance - a.balance);
      window.RCMCharts.render(el, { kind: "bars", fmt: "usd", valueLabel: "Balance", rowHeight: 25, labelWidth: 190,
        rows: rows.map((s) => ({ label: s.status, value: s.balance, highlight: /awaiting payer/i.test(s.status), sub: `${num(s.accounts)} accounts` })) });
      R().bindAsk(el.closest(".fig"), {
        kind: "Figure", title: "Accounts receivable by status", sub: usd(sum(st, (s) => s.balance)),
        context: `AR by status on ${C.meta.as_of}: ${rows.map((s) => `${s.status} ${usd(s.balance)} on ${num(s.accounts)} accounts`).join("; ")}.`,
        prompts: ["How much of the billed AR is past the payer's normal time to pay?", "Which payers hold the oldest billed AR?", "What moved between statuses since last month?"],
      });
    });
    inner.querySelector("[data-ar-tools]").addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-ar-mode]");
      if (!b) return;
      S.ar.mode = b.dataset.arMode;
      S.ar.shown = 12;
      arList();
    });
    arList();
    askHead("#opsArList", { title: "Claims waiting on a payer response", sub: `${num(items.length)} ranked claims · ${num(nearTf.length)} near or past the filing limit`,
      context: `Ranked follow-up claims: ${items.length}, ${usd(sum(items, (it) => it.amount))} waiting, ${usd(sum(items, (it) => it.expected_value))} expected; ${nearTf.length} within 30 days of the payer's filing limit or past it.${nr ? ` Queue ${nr.wq_id}: ${num(nr.items)} claims, ${usd(nr.amount)}.` : ""}`,
      prompts: ["Which claims should get a status check today?", "Which payers have the oldest unanswered claims?", "How many of these claims might the payer never have received?"] });
  }
  function arList() {
    const fig = document.getElementById("opsArList");
    if (!fig) return;
    const all = C.items.filter(isArItem);
    const modes = [
      { v: "", label: "All", f: () => true },
      { v: "tf", label: "Filing limit within 30 days or past", f: (it) => it.days_left != null && it.days_left <= 30 },
      { v: "old", label: "Waiting 90 days or more", f: (it) => (waitingDays(it) || 0) >= 90 },
    ];
    const mode = modes.find((m) => m.v === S.ar.mode) || modes[0];
    const rows = all.filter(mode.f);
    fig.querySelector("[data-ar-tools]").innerHTML = chipRow("Show", modes.map((m) => ({ v: m.v, label: m.label, n: num(all.filter(m.f).length) })), S.ar.mode, "data-ar-mode");
    fig.querySelector("[data-ar-title]").textContent = `${num(rows.length)} claims, ${usd(sum(rows, (it) => it.amount))} waiting; ${usd(sum(rows, (it) => it.expected_value))} expected`;
    pagedTable(fig.querySelector("[data-ar-table]"), {
      rows, st: S.ar, page: 12, key: (it) => it.item_id, ask: itemAsk, open: openItem, redraw: arList,
      sub: (it) => stepHtml(it.days_left < 0 ? `${it.next_step}; keep the 277CA acceptance as proof of timely filing` : it.next_step, it.reason),
      hot: (it) => it.days_left != null && it.days_left <= 7, empty: "No follow-up claims match.",
      cols: [
        { label: "Filing limit", cls: "ops-due", html: (it) => `<span class="${it.days_left <= 30 ? "ops-hotnum" : ""}">${esc(dShort(it.deadline))}</span><span class="wl-sub">${esc(dueText(it.days_left))}</span>` },
        { label: "Patient", html: (it) => patientCell(it.patient_name, it.chart_linked, `${facShort(it.facility_code)} · ${it.patient_class}`) },
        { label: "Payer and service", html: (it) => serviceCell(it.payer, it.service, it.service_desc) },
        { label: "Waiting", cls: "num ops-nw", html: (it) => { const d = waitingDays(it); return d == null ? "—" : `${num(d)} days<span class="wl-sub">since sent</span>`; } },
        { label: "Amount", cls: "num ops-p3", html: (it) => usd0(it.amount) },
        { label: "Chance paid", cls: "num ops-p3", html: (it) => p0(it.probability) },
        { label: "Expected", cls: "num", lead: true, html: (it) => `<span class="ops-ev">${usd0(it.expected_value)}</span><span class="wl-sub ops-alt-b">of ${usd0(it.amount)} at ${p0(it.probability)}</span>` },
      ],
    });
  }
  function drawArSwarm(el, items) {
    const rows = items.map((it) => ({ it, days: waitingDays(it) })).filter((d) => d.days != null);
    if (!rows.length) { el.innerHTML = `<p class="fig-note">No claims waiting on a payer.</p>`; return; }
    const payers = d3.rollups(rows, (v) => v.length, (d) => d.it.payer).sort((a, b) => b[1] - a[1]);
    const W = width(el), rh = 25, m = { t: 6, b: 34 }, H = m.t + payers.length * rh + m.b;
    const svg = mkSvg(el, W, H);
    const lw = Math.min(W * 0.35, textWidth(svg, payers.map(([p, n]) => `${p} ${n}`), 12.5) + 24);
    const x = d3.scaleLinear().domain([0, (d3.max(rows, (d) => d.days) || 1) * 1.03]).nice().range([lw, W - 10]);
    const r = d3.scaleSqrt().domain([0, d3.max(rows, (d) => d.it.amount) || 1]).range([2, 8.5]);
    const yOf = new Map(payers.map(([p], i) => [p, m.t + i * rh + rh / 2]));
    x.ticks(6).forEach((t) => {
      svg.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", m.t).attr("y2", H - m.b).style("stroke", "var(--grid)");
      svg.append("text").attr("x", x(t)).attr("y", H - m.b + 14).attr("text-anchor", "middle").attr("font-size", 12).style("fill", "var(--muted)").text(num(t));
    });
    svg.append("text").attr("x", W - 10).attr("y", H - 6).attr("text-anchor", "end").attr("font-size", 12).style("fill", "var(--muted)").text("Days since the claim was sent");
    payers.forEach(([p, n]) => {
      svg.append("line").attr("x1", lw).attr("x2", W - 10).attr("y1", yOf.get(p) + rh / 2).attr("y2", yOf.get(p) + rh / 2).style("stroke", "var(--border)").style("stroke-opacity", 0.6);
      svg.append("text").attr("x", lw - 12).attr("y", yOf.get(p) + 4).attr("text-anchor", "end").attr("font-size", 12.5).style("fill", "var(--text-2)").text(p)
        .append("tspan").attr("font-size", 12).style("fill", "var(--muted)").text(` ${n}`);
    });
    const jit = (id) => (((Number(id) * 9301 + 49297) % 233280) / 233280 - 0.5) * (rh - 9);
    rows.sort((a, b) => b.it.amount - a.it.amount);
    const dots = svg.append("g").selectAll("circle").data(rows).join("circle")
      .attr("cx", (d) => x(d.days)).attr("cy", (d) => yOf.get(d.it.payer) + jit(d.it.item_id)).attr("r", (d) => r(d.it.amount))
      .style("fill", (d) => (d.it.days_left <= 30 ? "var(--accent)" : "var(--text)")).style("fill-opacity", (d) => (d.it.days_left <= 30 ? 0.8 : 0.3))
      .style("stroke", "var(--bg)").style("stroke-width", 0.6).style("cursor", "pointer")
      .on("click", (ev, d) => { R().hideTip(); openItem(d.it); });
    onTip(dots, (d) => tip(d.it.patient_name, [["Payer", d.it.payer], ["Waiting", `${num(d.days)} days`], ["Amount", usd0(d.it.amount)], ["Filing limit", `${R().dateShort(d.it.deadline)}, ${dueText(d.it.days_left)}`]], "Click to open the account"));
    dots.each(function (d) { R().bindAsk(this, itemAsk(d.it)); });
    R().bindAsk(svg.node(), {
      kind: "Figure", title: "Claims waiting on a payer response", sub: `${num(rows.length)} ranked claims`,
      context: `Ranked no-response claims by payer: ${payers.map(([p, n]) => `${p} ${n}`).join(", ")}. ${rows.filter((d) => d.it.days_left <= 30).length} are within 30 days of the filing limit or past it. Longest wait ${d3.max(rows, (d) => d.days)} days.`,
      prompts: ["Which payers have the most claims with no response, and why?", "Which claims should get a status check today?", "How many of these claims might the payer have never received?"],
    });
  }

  // --- 07 Patient balances --------------------------------------------------------------------------------------------
  const isPatientItem = (it) => /self-pay|patient financial/i.test(`${it.queue} ${it.team}`);
  const payPct = (it) => { const m = /(\d+)%/.exec(it.reason || ""); return m ? Number(m[1]) / 100 : null; };
  function chPatient() {
    const pt = C.D.patient || {}, st = (C.D.ar || {}).by_status || [], prop = (C.D.models || {}).prop || {};
    const pq = C.queues.filter((q) => /self-pay|patient financial/i.test(`${q.queue} ${q.team}`));
    const fa = pq.find((q) => /financial assistance/i.test(q.queue)), plan = pq.find((q) => /payment plan/i.test(q.queue));
    const plansBal = st.find((s) => /payment plan/i.test(s.status)), pend = st.find((s) => /statement pending/i.test(s.status));
    const segs0 = prop.segments || [], segTot = sum(segs0, (x) => x.bal), online = segs0.find((x) => /online/i.test(x.segment));
    const segHeading = online ? `${p0(online.bal / (segTot || 1))} of balance dollars will likely be paid online; ${usd(segTot - online.bal)} needs a person` : "Open patient balances by likelihood of payment";
    const inner = chapter("ops-patient", "07", "Patient balances",
      `Patients owe ${usd(pt.open_balance)} on ${num(pt.open_accounts)} accounts${fa ? `; ${num(fa.items)} balances worth ${usd(fa.amount)} should be screened for financial assistance before the next statement` : ""}`,
      "Patient balances by the likelihood of payment, payment plans, patient cash against bad debt and charity, and the two self-pay work queues.");
    const facts = [
      ["Open patient balances", usd(pt.open_balance), `${num(pt.open_accounts)} accounts`],
      ["Payment plans", num(pt.plans), plansBal ? `${usd(plansBal.balance)} still owed on plans` : ""],
      ["Statements pending", pend ? usd(pend.balance) : "—", pend ? `${num(pend.accounts)} accounts, first statement not sent` : ""],
      ["Days to pay", pt.days_to_pay != null ? num(pt.days_to_pay) : "—", "from the first statement to payment"],
      ["Likely charity sent to collections", prop.presumptive ? usd(prop.presumptive.amt) : "—", prop.presumptive ? `${num(prop.presumptive.n)} accounts, last 12 months` : ""],
    ];
    inner.innerHTML = `<div class="ops-facts" id="opsPtFacts">${facts.map(([k, v, n]) => `<div class="ops-fact"><div class="ops-fact-k">${esc(k)}</div><div class="ops-fact-v">${esc(v)}</div><div class="ops-fact-n">${esc(n)}</div></div>`).join("")}</div>
      <div class="bento">
      <div class="fig span-5" id="opsPtSeg"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Open patient balances by likelihood of payment</div>
        <h3>${esc(segHeading)}</h3>
        <p class="sub">Segments from the propensity-to-pay model. Click a segment to list its work queue.</p>
      </div></div><div class="chart" data-chart="seg"></div></div>
      <div class="fig span-7" id="opsPtCash"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Patient cash against bad debt and charity, monthly</div>
        <h3 data-pt-cash-title>Patient cash and write-offs</h3>
      </div></div>
      <div class="chart" data-chart="cash"></div></div>
      <div class="fig span-12" id="opsPtList"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Self-pay work items from ${esc(pq.map((q) => q.wq_id).join(" and ") || "the self-pay queues")}, ranked</div>
        <h3 data-pt-title></h3>
        <p class="sub">Offer financial assistance before the next statement goes out; call the high-risk balances to set up a plan. For an assistance screen, expected value uses the 60% chance that screening resolves the balance through assistance or coverage, so it can far exceed the patient's own chance to pay.</p>
      </div></div>
      <div class="ops-tools" data-pt-tools></div><div data-pt-table></div></div>
    </div>`;
    inner.querySelectorAll(".ops-fact").forEach((el, i) => R().bindAsk(el, {
      kind: "Patient balances", title: facts[i][0], sub: `${facts[i][1]} · ${facts[i][2]}`,
      context: `Patient financial services on ${C.meta.as_of}: ${facts.map(([k, v, n]) => `${k} ${v} (${n})`).join("; ")}.`,
      prompts: ["Which patient balances should we call this week?", "How many open balances look eligible for financial assistance?", "How has patient cash changed since high-deductible plans grew?"],
    }));
    safe("patient segments", () => {
      const segs = (prop.segments || []).slice().sort((a, b) => b.bal - a.bal);
      const el = inner.querySelector('[data-chart="seg"]');
      const qFor = (seg) => (/financial assistance/i.test(seg) ? fa : /bad debt|plan/i.test(seg) ? plan : null);
      window.RCMCharts.render(el, { kind: "bars", fmt: "usd", valueLabel: "Balance", rowHeight: 28, labelWidth: 230,
        rows: segs.map((s) => ({ label: s.segment, value: s.bal, highlight: /financial assistance/i.test(s.segment), sub: `${num(s.n)} accounts${qFor(s.segment) ? ` · ${qFor(s.segment).wq_id}` : ""}` })),
        onClick: (d) => { const q = qFor(d.label); if (q) { S.pt.wq = q.wq_id; S.pt.shown = 10; ptList(); document.getElementById("opsPtList").scrollIntoView({ behavior: "smooth", block: "start" }); } } });
      R().bindAsk(el.closest(".fig"), {
        kind: "Figure", title: "Patient balances by likelihood of payment", sub: segs.map((s) => `${s.segment} ${usd(s.bal)}`).join(" · "),
        context: `Propensity-to-pay segments of open patient balances: ${segs.map((s) => `${s.segment} ${num(s.n)} accounts, ${usd(s.bal)}`).join("; ")}. Presumptive charity sent to collections in the last 12 months: ${prop.presumptive ? usd(prop.presumptive.amt) : "n/a"}.`,
        prompts: ["Which patients should be screened for financial assistance first?", "What would offering payment plans to the next segment bring in?", "How accurate is the propensity model?"],
      });
    });
    safe("patient cash", () => drawPatientCash(inner.querySelector("#opsPtCash"), pt.cash || []));
    inner.querySelector("[data-pt-tools]").addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-pt-wq]");
      if (!b) return;
      S.pt.wq = b.dataset.ptWq;
      S.pt.shown = 10;
      ptList();
    });
    ptList();
    askHead("#opsPtList", { title: "Self-pay work items", sub: `${num(sum(pq, (q) => q.items))} balances · ${usd(sum(pq, (q) => q.amount))}`,
      context: `Self-pay queues: ${pq.map((q) => `${q.wq_id} ${q.queue} ${num(q.items)} items, ${usd(q.amount)}`).join("; ")}. Patient balances open: ${usd(pt.open_balance)} on ${num(pt.open_accounts)} accounts; ${num(pt.plans)} payment plans.`,
      prompts: ["Which balances should be screened for financial assistance first?", "Draft a payment plan offer for the largest high-risk balance.", "How much bad debt would screening these balances prevent?"] });
  }
  function drawPatientCash(fig, rows) {
    const el = fig.querySelector('[data-chart="cash"]');
    const asOf = R().parseDate(C.meta.as_of);
    const lastDay = new Date(asOf.getFullYear(), asOf.getMonth() + 1, 0).getDate();
    const months = uniq(rows.map((r) => r.month)).sort().filter((m) => {
      const d = R().parseDate(m);
      return !(d.getFullYear() === asOf.getFullYear() && d.getMonth() === asOf.getMonth() && asOf.getDate() < lastDay);
    }).slice(-13);
    const val = (m, rx) => sum(rows.filter((r) => r.month === m && rx.test(r.flow)), (r) => r.amount);
    const cash = months.map((m) => ({ x: m, y: val(m, /patient payment|point-of-service/i) }));
    const wo = months.map((m) => ({ x: m, y: val(m, /bad debt|charity/i) }));
    window.RCMCharts.render(el, { kind: "line", fmt: "usd", height: 230, series: [
      { name: "Patient cash", points: cash, color: R().css("--text") }, { name: "Bad debt and charity", points: wo, color: R().css("--accent") }] });
    if (months.length) {
      const c0 = sum(cash, (p) => p.y), w0 = sum(wo, (p) => p.y);
      fig.querySelector("[data-pt-cash-title]").textContent = `For every dollar patients paid in the last ${months.length} months, ${Math.round((100 * w0) / (c0 || 1))} cents went to bad debt or charity`;
    }
    R().bindAsk(fig, {
      kind: "Figure", title: "Patient cash against bad debt and charity", sub: months.length ? `${R().monthLabel(months[0])} to ${R().monthLabel(months[months.length - 1])}` : "",
      context: `Monthly patient cash (payments and point-of-service) and write-offs (bad debt and charity): ${months.map((m, i) => `${m} cash ${usd(cash[i].y)}, written off ${usd(wo[i].y)}`).join("; ")}.`,
      prompts: ["Why do write-offs move with the deductible season?", "How much bad debt could financial assistance screening have prevented?", "Which hospitals collect the least at the point of service?"],
    });
  }
  function ptList() {
    const fig = document.getElementById("opsPtList");
    if (!fig) return;
    const all = C.items.filter(isPatientItem);
    const pq = C.queues.filter((q) => all.some((it) => it.wq_id === q.wq_id));
    const rows = all.filter((it) => !S.pt.wq || it.wq_id === S.pt.wq);
    fig.querySelector("[data-pt-tools]").innerHTML = chipRow("Queue", [{ v: "", label: "Both queues", n: num(all.length) }, ...pq.map((q) => ({ v: q.wq_id, label: shortQueue(q.queue), title: `${q.wq_id} ${q.queue}: ${num(q.items)} open items`, n: num(all.filter((it) => it.wq_id === q.wq_id).length) }))], S.pt.wq, "data-pt-wq");
    fig.querySelector("[data-pt-title]").textContent = `${num(rows.length)} balances, ${usd(sum(rows, (it) => it.amount))} owed; ${num(rows.filter((it) => it.chart_linked).length)} link to an Epic chart`;
    pagedTable(fig.querySelector("[data-pt-table]"), {
      rows, st: S.pt, page: 10, key: (it) => it.item_id, ask: itemAsk, open: openItem, redraw: ptList, sub: (it) => stepHtml(it.next_step, `${it.wq_id} ${shortQueue(it.queue)}`),
      hot: (it) => it.days_left != null && it.days_left <= 7, empty: "No balances in this queue.",
      cols: [
        { label: "Next statement", cls: "ops-due", html: (it) => `${esc(dShort(it.deadline))}<span class="wl-sub">${esc(dueText(it.days_left))}</span>` },
        { label: "Patient", html: (it) => patientCell(it.patient_name, it.chart_linked, `${facShort(it.facility_code)} · ${it.patient_class}`) },
        { label: "Service", html: (it) => serviceCell("", it.service, it.service_desc) },
        { label: "Balance", cls: "num", lead: true, html: (it) => `<span class="ops-ev">${usd0(it.amount)}</span>` },
        { label: "Likely to pay", cls: "num", html: (it) => { const p = payPct(it); return p == null ? "—" : `<span class="${p < 0.1 ? "ops-hotnum" : ""}">${p0(p)}</span>`; } },
        { label: "Expected value", cls: "num ops-p3", html: (it) => usd0(it.expected_value) },
      ],
    });
  }

  // --- 08 Payer escalations ---------------------------------------------------------------------------------------------
  const OWNER = {
    "Level of care": "Clinical appeals", "Medical necessity": "Clinical appeals", "Prior authorization": "Authorization",
    "Eligibility and registration": "Patient access", "Coding and bundling": "Coding and revenue integrity", "Missing information and documentation": "Billing",
  };
  function escalations() {
    const dr = (C.D.models || {}).drift || {}, series = dr.series || [];
    const out = (dr.alerts || []).map((a) => {
      const s = series.find((x) => x.label === a.label && x.category === a.category);
      let claims = null;
      if (s && s.weeks) {
        claims = 0;
        s.weeks.forEach((wk, i) => { if (wk >= a.first_detected) claims += (s.n[i] || 0) * Math.max(0, (s.rate[i] || 0) - a.baseline_rate); });
      }
      const payer = a.slice === "payer", team = OWNER[a.category] || "Denials";
      return {
        kind: "rate", label: a.label, category: a.category, payer, first: a.first_detected,
        subject: payer && a.payer_id ? `${R().payerShort(Number(a.payer_id))} ${String(a.patient_class || a.key2 || "").toLowerCase()} claims`.replace(/\s+claims$/, " claims") : a.label, opened: addDays(a.first_detected, 2), monthly: a.monthly_report_date,
        lead: a.lead_days, base: a.baseline_rate, recent: a.recent_rate, ratio: a.ratio, dollars: a.excess_denied, deniedSince: a.denied_since,
        claims: claims == null ? null : Math.round(claims), owner: payer ? `Managed care, with ${team.toLowerCase()}` : team,
        status: payer ? "Open with payer representative" : `Open with ${team.toLowerCase()}`,
        pts: s ? s.weeks.map((wk, i) => ({ x: wk, y: s.rate[i], n: s.n[i] })) : [],
      };
    });
    (dr.slow || []).forEach((sp) => {
      const pay = (C.D.payers || []).find((p) => p.payer_id === sp.payer_id);
      const fyDays = Math.max(1, dayDiff(C.meta.fy_start, C.meta.as_of) + 1), since = Math.max(0, dayDiff(sp.first_detected, C.meta.as_of));
      out.push({
        kind: "days", label: `${sp.payer}, all claims`, subject: `${sp.payer} claims`, category: "Days to pay", payer: true, first: sp.first_detected, opened: addDays(sp.first_detected, 2),
        monthly: null, lead: null, base: sp.baseline_days, recent: sp.recent_days, dollars: pay ? (pay.net_revenue / fyDays) * (sp.recent_days - sp.baseline_days) : null,
        claims: pay && pay.claims ? Math.round((pay.claims / fyDays) * since) : null, owner: "Managed care", status: "Open with payer representative",
        pts: (dr.dtp || []).filter((r) => r.payer_id === sp.payer_id).map((r) => ({ x: r.week, y: r.dtp })),
      });
    });
    return out.sort((a, b) => (b.dollars || 0) - (a.dollars || 0));
  }
  function chEscalations() {
    const esc8 = escalations();
    if (!esc8.length) return;
    const rateOnes = esc8.filter((e) => e.kind === "rate"), top = rateOnes[0] || esc8[0];
    const inner = chapter("ops-payer-issues", "08", "Payer escalations",
      `${esc8.length} escalations are open; the largest covers ${top.subject}, with ${usd(top.dollars)} of ${top.kind === "rate" ? "excess denials" : "delayed cash"} since ${R().dateShort(top.first)}`,
      "Each early warning opens an escalation two days after the weekly test flags the change. Each one shows the owner, the claims and dollars affected and the rate before and after.");
    const more = R().moreInfo("opsEscInfo", "More info · how escalations are opened", [
      { label: "Where they come from", html: "The weekly test under Early warnings on Insights compares each payer, service line and hospital with its own recent baseline. When a denial rate or the days to pay moves far enough that chance is an unlikely explanation, an escalation opens two days later with an owner." },
      { label: "Claims and dollars affected", html: "Excess denials are the denials above the baseline rate since the change was flagged, counted from the weekly claims; dollars are the denied amount above the baseline. For a slower payer, the dollars are the cash that now arrives later: a day of that payer's net revenue for each extra day to pay." },
      { label: "Who owns them", html: "A payer's change goes to managed care, who raise it with the payer's provider representative together with the team that works the denials. A change inside the health system, such as a hospital's registration or a coding rule, goes to the team that can fix it." },
      { label: "Why it matters", html: "A monthly denial report shows a payer's change weeks after it starts. Raising it while the claims are still arriving limits the number of claims that need an appeal." },
    ]);
    // Changes at a payer go to the payer; changes inside the health system are fixed at home. Numbered across both groups.
    const escGroups = [["Raised with the payer", esc8.filter((e) => e.payer)], ["Fixed inside the health system", esc8.filter((e) => !e.payer)]].filter((g) => g[1].length);
    const escNo = new Map(escGroups.flatMap((g) => g[1]).map((e, k) => [e, k + 1]));
    inner.innerHTML = `<div class="fig" id="opsEscFig"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Escalation log, ${esc(R().date(C.meta.as_of))}</div>
        <h3>${esc8.length} open escalations, ${esc(usd(sum(rateOnes, (e) => e.dollars)))} of excess denials and ${esc(usd(sum(esc8.filter((e) => e.kind !== "rate"), (e) => e.dollars)))} of cash arriving later</h3>
        <p class="sub">Each chart shows the weekly rate with the baseline dashed, when the test flagged it and when the monthly report would have.</p>
      </div></div>
      ${more}
      <div class="ops-esc-list">${escGroups.map(([head, list]) => `<div class="ops-grp"><h4 class="ops-grp-h">${esc(head)}</h4>${list.map((e) => { const i = esc8.indexOf(e); return `<div class="ops-esc" data-i="${i}">
        <span class="ops-num" aria-hidden="true">${escNo.get(e)}</span>
        <div class="ops-esc-main">
          <div class="ops-esc-top"><span>Opened ${esc(R().date(e.opened))}</span><span class="ops-esc-status">${esc(e.status)}</span></div>
          <h4>${esc(e.label)} · ${esc(e.category.toLowerCase())}</h4>
          <p>${e.kind === "rate"
            ? `The denial rate went from ${esc(p1(e.base))} to ${esc(p1(e.recent))}${e.ratio ? `, ${esc(Number(e.ratio).toFixed(1))} times the baseline` : ""}. The weekly test flagged it on ${esc(R().date(e.first))}${e.lead ? `, ${num(e.lead)} days before the monthly report on ${esc(R().dateShort(e.monthly))}` : ""}.`
            : `Days to pay went from ${num(e.base)} to ${num(e.recent)}. The weekly test flagged it on ${esc(R().date(e.first))}.`}</p>
          <dl class="ops-esc-facts">
            <div><dt>Owner</dt><dd>${esc(e.owner)}</dd></div>
            <div><dt>${e.kind === "rate" ? "Excess denied claims" : "Claims since flagged"}</dt><dd>${e.claims == null ? "—" : `${e.kind === "rate" ? "" : "about "}${num(e.claims)}`}</dd></div>
            <div><dt>${e.kind === "rate" ? "Excess denied dollars" : "Cash arriving later"}</dt><dd class="ops-hotnum">${e.dollars == null ? "—" : esc(usd(e.dollars))}</dd></div>
          </dl>
        </div>
        <div class="ops-esc-chart" data-esc-chart="${i}"></div>
      </div>`; }).join("")}</div>`).join("")}</div></div>`;
    const fig = inner.querySelector("#opsEscFig");
    askHead(fig, { title: "Payer escalation log", sub: `${esc8.length} open escalations`,
      context: `Open escalations: ${esc8.map((e) => `${e.label} (${e.category}), opened ${e.opened}, ${e.status}, ${e.dollars == null ? "" : usd(e.dollars)}`).join("; ")}.`,
      prompts: ["Which escalation should managed care raise first, and with whom?", "Draft the agenda for the next payer joint operating committee meeting.", "How much have these changes cost so far, and what will they cost by quarter-end?"] });
    esc8.forEach((e, i) => {
      const row = fig.querySelector(`.ops-esc[data-i="${i}"]`);
      safe(`escalation ${i}`, () => drawEscTimeline(row.querySelector("[data-esc-chart]"), e));
      R().bindAsk(row, {
        kind: "Payer escalation", title: `${e.label} · ${e.category}`, sub: `${e.status} · ${e.dollars == null ? "" : usd(e.dollars)}`,
        context: `Escalation opened ${e.opened} (weekly test flagged ${e.first}${e.monthly ? `, monthly report date ${e.monthly}` : ""}): ${e.label}, ${e.category}. ${e.kind === "rate" ? `Denial rate ${p1(e.base)} baseline, ${p1(e.recent)} recent; excess denied claims ${e.claims == null ? "n/a" : num(e.claims)}, excess denied dollars ${usd(e.dollars)}, denied since flagged ${usd(e.deniedSince)}.` : `Days to pay ${e.base} baseline, ${e.recent} recent; about ${usd(e.dollars)} of cash arriving later.`} Owner ${e.owner}. Status: ${e.status}.`,
        prompts: e.payer
          ? ["Draft the escalation email to the payer's provider representative.", "Which claims are affected, and which should we appeal first?", "What does our contract say about this, and what should we ask the payer for?"]
          : ["What changed inside the health system to cause this?", "Which claims are affected, and can any still be corrected?", "Who should own the fix, and how will we know it worked?"],
      });
    });
  }
  function drawEscTimeline(el, e) {
    const pts = (e.pts || []).filter((p) => p.y != null);
    if (pts.length < 2) { el.innerHTML = `<p class="fig-note">No weekly series.</p>`; return; }
    const W = width(el, 240), H = 140, m = { t: 24, r: 112, b: 22, l: 40 }, w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const ends = [...pts.map((p) => R().parseDate(p.x)), R().parseDate(e.first), R().parseDate(C.meta.as_of)].concat(e.monthly ? [R().parseDate(e.monthly)] : []);
    const x = d3.scaleTime().domain(d3.extent(ends)).range([0, w]);
    const isRate = e.kind === "rate";
    const y = d3.scaleLinear().domain([isRate ? 0 : Math.min(d3.min(pts, (p) => p.y), e.base) * 0.85, Math.max(d3.max(pts, (p) => p.y), e.recent) * 1.12]).nice().range([h, 0]);
    const f = isRate ? (v) => `${Math.round(v * 100)}%` : (v) => `${Math.round(v)}d`;
    gridY(g, y, w, f, 3);
    xTime(g, x, h, Math.max(2, Math.floor(w / 85)), (d) => R().monthLabel(d).split(" ")[0]);
    const fx = R().parseDate(e.first);
    g.append("rect").attr("x", x(fx)).attr("y", 0).attr("width", Math.max(0, w - x(fx))).attr("height", h).style("fill", "var(--accent)").style("fill-opacity", 0.06);
    g.append("line").attr("x1", 0).attr("x2", w).attr("y1", y(e.base)).attr("y2", y(e.base)).style("stroke", "var(--text-2)").style("stroke-dasharray", "4,3").style("stroke-opacity", 0.8);
    g.append("path").datum(pts).attr("d", d3.line().x((p) => x(R().parseDate(p.x))).y((p) => y(p.y)).curve(d3.curveMonotoneX)).style("fill", "none").style("stroke", "var(--text)").style("stroke-width", 1.5);
    g.append("line").attr("x1", x(fx)).attr("x2", w).attr("y1", y(e.recent)).attr("y2", y(e.recent)).style("stroke", "var(--accent)").style("stroke-width", 2);
    // "Now" and "Baseline" sit at the right edge, level with their lines, clear of the weekly series.
    const yNow = y(e.recent) + 4;
    let yBase = y(e.base) + 4;
    if (Math.abs(yBase - yNow) < 15) yBase = yBase >= yNow ? yNow + 15 : yNow - 15;
    haloText(g, w + 6, yNow, `Now ${isRate ? p1(e.recent) : `${num(e.recent)} days`}`, "start", "var(--accent)", 700);
    haloText(g, w + 6, yBase, `Baseline ${isRate ? p1(e.base) : `${num(e.base)} days`}`, "start", "var(--text-2)", 400);
    g.append("line").attr("x1", x(fx)).attr("x2", x(fx)).attr("y1", -8).attr("y2", h).style("stroke", "var(--accent)").style("stroke-width", 1.3);
    g.append("text").attr("x", x(fx) - 4).attr("y", -10).attr("text-anchor", "end").attr("font-size", 12).attr("font-weight", 600).style("fill", "var(--accent)").text(`Flagged ${R().dateShort(e.first)}`);
    if (e.monthly) {
      const mxp = x(R().parseDate(e.monthly));
      if (mxp <= w) {
        g.append("line").attr("x1", mxp).attr("x2", mxp).attr("y1", -8).attr("y2", h).style("stroke", "var(--text-2)").style("stroke-dasharray", "2,3");
        const lw = textWidth(svg, ["Monthly report"], 12);
        g.append("text").attr("x", Math.min(mxp + 4, w + m.r - lw)).attr("y", -10).attr("font-size", 12).style("fill", "var(--muted)").text("Monthly report");
      }
    }
    hoverX(g, w, h, x, pts.map((p) => p.x), (k) => {
      const p = pts.find((q) => q.x === k);
      return tip(`Week ending ${R().date(k)}`, [[isRate ? "Denial rate" : "Days to pay", isRate ? p1(p.y) : `${num(p.y, 1)} days`], ...(p.n != null ? [["Claims", num(p.n)]] : [])]);
    });
  }

  // --- 09 Team capacity ------------------------------------------------------------------------------------------------
  function chCapacity() {
    const fq = C.queues.filter((q) => C.flow.by.has(q.wq_id));
    const nw = C.flow.weeks.length;
    const growth = fq.map((q) => ({ q, n8: netLast(C.flow.by.get(q.wq_id), 8), nAll: netLast(C.flow.by.get(q.wq_id), nw) })).sort((a, b) => b.n8 - a.n8);
    const growing = growth.filter((g) => g.n8 > 0), worst = growth[0], best = growth[growth.length - 1];
    const growthHeading = worst && best && worst !== best ? `${shortQueue(worst.q.queue)} ${worst.n8 >= 0 ? "grew" : "shrank"} by ${num(Math.abs(worst.n8))} items; ${shortQueue(best.q.queue).toLowerCase()} ${best.n8 >= 0 ? "grew" : "shrank"} by ${num(Math.abs(best.n8))}` : "Net change by queue";
    const teams = d3.rollups(C.queues, (v) => ({ queues: v, items: sum(v, (q) => q.items), amount: sum(v, (q) => q.amount), ev: sum(v, (q) => q.ev), due7: sum(v, (q) => q.due7), oldest: d3.max(v, (q) => q.oldest) }), (q) => q.team)
      .map(([team, o]) => ({ team, ...o })).sort((a, b) => b.items - a.items);
    const inner = chapter("ops-capacity", "09", "Team capacity",
      fq.length ? `Inflow outran outflow in ${growing.length} of ${fq.length} queues over the last eight weeks${worst && worst.n8 > 0 ? `; the ${shortQueue(worst.q.queue).toLowerCase()} queue added ${num(worst.n8)} items` : ""}` : `${C.teams.length} teams hold ${num(C.tot.items)} open items`,
      `Weekly items in and out of the queues with weekly counts over the last ${nw} full weeks, the backlog each team holds today and the queues that are growing.`);
    const more = R().moreInfo("opsCapInfo", "More info · reading the capacity charts", [
      { label: "In and out", html: "Items in are the accounts, claims or denials that entered the queue that week; items out are the ones resolved or moved on. When the orange line sits above the ink line, the queue grew that week." },
      { label: "Backlog per team", html: "The team table adds up the queues each team owns today. Items due within seven days include items already past their deadline." },
      { label: "Why it matters", html: "A queue that grows for several weeks in a row needs more hands or a fix upstream, such as an eligibility check that stops registration errors before they become denials." },
    ]);
    const capGroups = [[`Taking in more than they close · ${growing.length}`, growing], [`Holding level or shrinking · ${growth.length - growing.length}`, growth.filter((g) => g.n8 <= 0)]].filter((g) => g[1].length);
    inner.innerHTML = `<div class="bento">
      <div class="fig span-12" id="opsCapSm"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Weekly items in and out by queue, ${esc(C.flow.weeks.length ? `weeks ending ${R().dateShort(C.flow.weeks[0])} to ${R().date(C.flow.weeks[nw - 1])}` : "")}</div>
        <h3>${esc(growing.length === 1 ? `${shortQueue(growing[0].q.queue)} is the only queue taking in more than it closes` : growing.length ? `${growing.length} queues are taking in more than they close` : "Every queue with weekly counts closes as much as it takes in")}</h3>
        <p class="sub">Shaded orange where more came in than went out, grey where the team closed more than it received. Hover for the weekly counts.</p>
      </div></div>
      ${more}${capGroups.map(([head, list]) => `<div class="ops-grp"><h4 class="ops-grp-h">${esc(head)}</h4><div class="ops-sm">${list.map((g) => `<div class="ops-sm-cell" data-wq="${esc(g.q.wq_id)}">
        <div class="ops-sm-h"><span><span class="ops-num-i">${growth.indexOf(g) + 1}</span>${esc(shortQueue(g.q.queue))}</span><span class="mono">${esc(g.q.wq_id)}</span></div>
        <div class="ops-sm-sub">${esc(g.q.team)} · net <b class="${g.n8 > 0 ? "up" : g.n8 < 0 ? "down" : "flat"}">${signed(g.n8)}</b> in 8 weeks, ${signed(g.nAll)} in ${nw}</div>
        <div class="ops-sm-chart"></div></div>`).join("")}</div></div>`).join("")}</div>
      <div class="fig span-7" id="opsCapTeams"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Backlog by team, ${esc(R().date(C.meta.as_of))}</div>
        <h3>${esc(teams[0] ? `${teams[0].team} carries ${p0(teams[0].items / (C.tot.items || 1))} of all open items` : "Backlog by team")}</h3>
        <p class="sub">Click a team to list its items in today's work list.</p>
      </div></div><div class="chart" data-chart="teams"></div></div>
      <div class="fig span-5" id="opsCapNet"><div class="card-head"><div>
        <div class="eyebrow">Fig ${figNo()} · Items in minus items out, last 8 full weeks</div>
        <h3>${esc(growthHeading)}</h3>
      </div></div><div class="chart" data-chart="net"></div></div>
    </div>`;
    inner.querySelectorAll(".ops-sm-cell").forEach((cell) => {
      const g = growth.find((x) => x.q.wq_id === cell.dataset.wq);
      safe(`capacity ${g.q.wq_id}`, () => drawInOut(cell.querySelector(".ops-sm-chart"), C.flow.by.get(g.q.wq_id), g.q.wq_id));
      R().bindAsk(cell, {
        kind: "Queue flow", title: `${g.q.wq_id} ${g.q.queue}`, sub: `Net ${signed(g.n8)} in 8 weeks · ${num(g.q.items)} open`,
        context: `Weekly flow for ${g.q.wq_id} ${g.q.queue} (${g.q.team}): ${C.flow.by.get(g.q.wq_id).map((w) => `${w.week} in ${w.in} out ${w.out}`).join("; ")}. Net over the last 8 weeks ${signed(g.n8)}; ${num(g.q.items)} open today.`,
        prompts: ["Why is this queue's inflow changing?", "How many more staff hours a week would keep this queue level?", "What upstream fix would cut the inflow?"],
      });
    });
    askHead("#opsCapSm", { title: "Weekly items in and out by queue", sub: `${growing.length} of ${fq.length} queues growing`,
      context: `Items in minus items out over the last 8 full weeks: ${growth.map((g) => `${g.q.queue} ${signed(g.n8)}`).join("; ")}.`,
      prompts: ["Which queues need more staff, and how many hours a week?", "What changed upstream to grow the inpatient coding queue?", "Which queues will be back to normal by month-end at this pace?"] });
    askHead("#opsCapTeams", { title: "Backlog by team", sub: `${C.teams.length} teams · ${num(C.tot.items)} items`,
      context: `Open items by team: ${teams.map((t) => `${t.team} ${num(t.items)} items, ${usd(t.amount)}, ${num(t.due7)} due within 7 days`).join("; ")}.`,
      prompts: ["Which team is furthest behind relative to its size?", "Where could staff be moved between teams this week?", "Which team's items are worth the most per hour of work?"] });
    askHead("#opsCapNet", { title: "Which queues are growing", sub: growthHeading,
      context: `Net change in items (in minus out) over the last 8 full weeks: ${growth.map((g) => `${g.q.queue} ${signed(g.n8)}`).join("; ")}.`,
      prompts: ["Why is the growing queue growing?", "How long until the growing queue causes missed deadlines?", "Which shrinking queue could lend staff?"] });
    safe("team backlog", () => drawTeams(inner.querySelector('[data-chart="teams"]'), teams));
    safe("queue growth", () => drawGrowth(inner.querySelector('[data-chart="net"]'), growth));
  }
  function drawInOut(el, series, id) {
    if (!series || series.length < 2) return;
    const W = width(el, 220), H = 146, m = { t: 16, r: 62, b: 22, l: 40 }, w = W - m.l - m.r, h = H - m.t - m.b;
    const svg = mkSvg(el, W, H), g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleTime().domain(d3.extent(series, (s) => R().parseDate(s.week))).range([0, w]);
    const lo = d3.min(series, (s) => Math.min(s.in, s.out)), hi = d3.max(series, (s) => Math.max(s.in, s.out)), pad = (hi - lo) * 0.18 || hi * 0.1 || 1;
    const y = d3.scaleLinear().domain([Math.max(0, lo - pad), hi + pad]).nice().range([h, 0]);
    gridY(g, y, w, (v) => d3.format("~s")(v), 3);
    xTime(g, x, h, 3, (d) => R().monthLabel(d).split(" ")[0]);
    const X = (s) => x(R().parseDate(s.week)), cid = `opsclip-${id}-${Math.random().toString(36).slice(2, 7)}`;
    const defs = svg.append("defs");
    defs.append("clipPath").attr("id", `${cid}-a`).append("path").attr("d", d3.area().x(X).y0(0).y1((s) => y(s.out)).curve(d3.curveMonotoneX)(series));
    defs.append("clipPath").attr("id", `${cid}-b`).append("path").attr("d", d3.area().x(X).y0(h).y1((s) => y(s.out)).curve(d3.curveMonotoneX)(series));
    if (series.length > 8) {
      const x8 = X(series[series.length - 8]);
      g.append("rect").attr("x", x8).attr("y", 0).attr("width", Math.max(0, w - x8)).attr("height", h).style("fill", "var(--text)").style("fill-opacity", 0.045);
      g.append("text").attr("x", x8 + 3).attr("y", -1).attr("font-size", 11.5).style("fill", "var(--muted)").text("Last 8 weeks");
    }
    const between = d3.area().x(X).y0((s) => y(s.out)).y1((s) => y(s.in)).curve(d3.curveMonotoneX);
    g.append("path").datum(series).attr("d", between).attr("clip-path", `url(#${cid}-a)`).style("fill", "var(--accent)").style("fill-opacity", 0.22);
    g.append("path").datum(series).attr("d", between).attr("clip-path", `url(#${cid}-b)`).style("fill", "var(--text)").style("fill-opacity", 0.12);
    const ln = (k) => d3.line().x(X).y((s) => y(s[k])).curve(d3.curveMonotoneX);
    g.append("path").datum(series).attr("d", ln("out")).style("fill", "none").style("stroke", "var(--text)").style("stroke-width", 1.4);
    g.append("path").datum(series).attr("d", ln("in")).style("fill", "none").style("stroke", "var(--accent)").style("stroke-width", 1.6);
    // Each line ends with its name and last week's count, so the panel reads without the legend.
    const lastW = series[series.length - 1];
    const labs = [{ name: "In", v: lastW.in, col: "var(--accent)" }, { name: "Out", v: lastW.out, col: "var(--text)" }].map((d) => Object.assign(d, { y: y(d.v) })).sort((p, q) => p.y - q.y);
    if (labs[1].y - labs[0].y < 15) { const mid = (labs[0].y + labs[1].y) / 2; labs[0].y = mid - 7.5; labs[1].y = mid + 7.5; }
    labs.forEach((d) => haloText(g, w + 6, d.y + 4, `${d.name} ${num(d.v)}`, "start", d.col, 600));
    hoverX(g, w, h, x, series.map((s) => s.week), (k) => {
      const s = series.find((q) => q.week === k);
      return tip(`Week ending ${R().date(k)}`, [["In", num(s.in)], ["Out", num(s.out)], ["Net", signed(s.in - s.out)]]);
    });
  }
  function drawTeams(el, teams) {
    const mx = d3.max(teams, (t) => t.items) || 1;
    el.innerHTML = `<table class="wl ops-teams"><thead><tr><th>Team</th><th class="num">Queues</th><th class="num">Items</th><th class="num">Dollars</th><th class="num">Due in 7 days</th><th class="num">Oldest</th></tr></thead>
      <tbody>${teams.map((t) => `<tr class="clickable" tabindex="0" data-team="${esc(t.team)}"><td><span class="ops-name">${esc(t.team)}</span><span class="wl-sub">${esc(t.queues.map((q) => q.wq_id).join(", "))}</span></td>
        <td class="num">${t.queues.length}</td><td class="num">${num(t.items)}<span class="ops-bar"><i style="width:${(100 * t.items / mx).toFixed(1)}%"></i></span></td>
        <td class="num">${usd(t.amount)}</td><td class="num"><span class="${t.items && t.due7 / t.items >= 0.25 ? "ops-hotnum" : ""}">${num(t.due7)}</span></td>
        <td class="num">${t.oldest > 0 ? `${num(t.oldest)} days` : `<span class="ops-muted">Visits ahead</span>`}</td></tr>`).join("")}</tbody></table>`;
    el.querySelectorAll("tr[data-team]").forEach((tr) => {
      const t = teams.find((x) => x.team === tr.dataset.team);
      R().bindAsk(tr, {
        kind: "Team backlog", title: t.team, sub: `${num(t.items)} items · ${usd(t.amount)} · ${num(t.due7)} due within 7 days`,
        context: `${t.team} owns ${t.queues.map((q) => `${q.wq_id} ${q.queue} (${num(q.items)} items, ${usd(q.amount)})`).join("; ")}. Total ${num(t.items)} items, ${usd(t.amount)}, ${num(t.due7)} due within 7 days, oldest ${t.oldest} days.`,
        prompts: [`What should ${t.team} work first today?`, `Is ${t.team} keeping up with its inflow?`, `How many people would ${t.team} need to clear the items due this week?`],
      });
    });
    const pick = (tr) => filterWorkList({ team: tr.dataset.team });
    el.addEventListener("click", (ev) => { const tr = ev.target.closest("tr[data-team]"); if (tr) pick(tr); });
    el.addEventListener("keydown", (ev) => { if (ev.key !== "Enter") return; const tr = ev.target.closest("tr[data-team]"); if (tr) { ev.preventDefault(); pick(tr); } });
  }
  function drawGrowth(el, growth) {
    if (!growth.length) { el.innerHTML = `<p class="fig-note">No queue has weekly counts.</p>`; return; }
    const W = width(el), rh = 30, H = growth.length * rh + 26;
    const svg = mkSvg(el, W, H);
    const lw = Math.min(W * 0.5, textWidth(svg, growth.map((g) => shortQueue(g.q.queue)), 12.5) + 4);
    const mx = d3.max(growth, (g) => Math.abs(g.n8)) || 1;
    const x = d3.scaleLinear().domain([-mx, mx]).range([lw + 34, W - 40]);
    svg.append("line").attr("x1", x(0)).attr("x2", x(0)).attr("y1", 0).attr("y2", growth.length * rh).style("stroke", "var(--border-strong)");
    growth.forEach((gr, i) => {
      const yy = i * rh, v = gr.n8;
      const row = svg.append("g");
      row.append("text").attr("x", lw).attr("y", yy + rh / 2 + 4).attr("text-anchor", "end").attr("font-size", 12.5).style("fill", "var(--text-2)").text(shortQueue(gr.q.queue));
      onTip(row.append("rect").attr("x", Math.min(x(0), x(v))).attr("y", yy + 7).attr("width", Math.max(1, Math.abs(x(v) - x(0)))).attr("height", rh - 14).attr("rx", 1)
        .style("fill", v > 0 ? "var(--accent)" : "var(--text-2)").style("fill-opacity", v > 0 ? 0.9 : 0.55), () => tip(gr.q.queue, [["Net, last 8 weeks", signed(v)], [`Net, last ${C.flow.weeks.length} weeks`, signed(gr.nAll)], ["Open today", num(gr.q.items)]]));
      row.append("text").attr("x", v >= 0 ? x(v) + 5 : x(v) - 5).attr("y", yy + rh / 2 + 4).attr("text-anchor", v >= 0 ? "start" : "end").attr("font-size", 12).attr("font-weight", 600)
        .style("fill", v > 0 ? "var(--accent)" : "var(--text-2)").text(signed(v));
      R().bindAsk(row.node(), {
        kind: "Queue growth", title: `${gr.q.wq_id} ${gr.q.queue}`, sub: `Net ${signed(v)} in 8 weeks`,
        context: `${gr.q.queue}: items in minus items out over the last 8 full weeks ${signed(v)}, over ${C.flow.weeks.length} weeks ${signed(gr.nAll)}; ${num(gr.q.items)} open today.`,
        prompts: ["What is behind the change in this queue?", "When will this queue's backlog hurt cash if the trend continues?", "Which team could absorb some of this work?"],
      });
    });
    svg.append("text").attr("x", x(0)).attr("y", H - 6).attr("text-anchor", "middle").attr("font-size", 12).style("fill", "var(--muted)").text("Shrinking · growing");
  }

  // ----- chapters -----

  // --- render ---------------------------------------------------------------------------------------------------------
  function render() {
    if (!window.d3 || !R().DATA) return;
    C = derive();
    figN = 0;
    safe("hero", hero);
    safe("findings", () => window.RCMFindings && window.RCMFindings.render(document.getElementById("opsFindings"), "Operations"));
    safe("KPIs", kpis);
    R().clearChapters(VIEW);
    [["01", chToday], ["02", chQueues], ["03", chDnfb], ["04", chAuth], ["05", chDenials], ["06", chAr], ["07", chPatient],
      ["08", chEscalations], ["09", chCapacity]].forEach(([n, fn]) => safe(`chapter ${n}`, fn));
  }
  R().onRender(VIEW, render);
})();
