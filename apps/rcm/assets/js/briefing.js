/* Briefing (#briefing): one page for executives. A band of headline numbers, then a few large visuals, each with one
   sentence and a link to the tab with the detail: where FY2026's money went, where open accounts wait today, the early
   warnings, the 13-week cash forecast, the seven hospitals and the three decisions for this week. Under each visual sits a
   note with the executive takeaway and two dated next steps. "Present" steps through the same sections full screen, sized
   to fit a laptop screen (arrow keys, Escape); "Appendix" opens the ten-finding deck (deck.js). Every number comes from
   RCM_DATA or the Explore cubes. */
(function () {
  "use strict";
  const R = window.RCM;
  if (!R) return;
  const D = R.DATA;
  const { esc, usd, pct, num } = R;

  let played = false;   // the draw-in and the count-up run once, the first time the tab is shown
  let token = 0;        // a newer render cancels the asynchronous part of an older one
  let presenting = false, step = 0, fsOn = false, keysBound = false;
  let model = null;     // values computed once from the data and the cubes
  const drawers = {};   // slide id -> draw(animate)
  const reduce = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const animOK = (animate) => animate && !reduce();

  const SLIDES = ["br-top", "br-money", "br-cycle", "br-warnings", "br-cash", "br-hospitals", "br-decisions"];

  // Massachusetts outline (US Census state boundary, simplified; US Albers equal-area, km, y up) and the seven cities
  // in the same projection.
  const MA_RINGS = [[[2105.6,714.3],[2121,719.7],[2121.3,728.2],[2127.4,726.1],[2132.2,716.5],[2112.6,709.1],[2105.6,714.3]],[[2059.8,706.7],[2074.3,725.7],[2087.4,721.9],[2090.6,715.2],[2071.2,708.7],[2063.8,696],[2059.8,706.7]],[[1826,731.6],[1827.9,808.1],[1984.3,842.3],[2000.2,865.3],[2016.6,871.2],[2024.8,854.8],[2029.3,851.3],[2039,854.8],[2041,850.4],[2037.8,843.4],[2023.6,835.8],[2026.3,829.6],[2016.6,819.3],[2022.4,802.8],[2028.3,808.2],[2042.7,801.7],[2053.9,789.8],[2055.6,776.2],[2066,773.9],[2069.4,763.1],[2079.2,758.5],[2093.6,758.8],[2111.2,771.3],[2110.8,778.8],[2104.8,780.9],[2099.8,794.3],[2085.5,796.4],[2100.9,800.8],[2117.6,775.7],[2123.6,755.7],[2119.7,745.4],[2116.1,759.3],[2092.3,747.9],[2049,710.3],[2048.7,715.6],[2064.6,731.9],[2063.5,736.8],[2056.8,739.5],[2043.4,720.5],[2032.6,716.1],[2027,733.5],[2007.8,742.7],[1996.9,767.1],[1888.9,741.3],[1883.9,735.7],[1879.9,739.2],[1828.6,728.1],[1826,731.6]]];
  const CITY_XY = { CMC: [2012.5, 810.8], CCH: [1956.6, 784.7], CNS: [1984.4, 834.9], CWH: [1898.6, 751.3], CSC: [2043.5, 735.2], CCI: [2094.4, 751.0], CBH: [1837.2, 776.3] };
  // where each city's label sits relative to its dot (layout only)
  const CITY_LABEL = { CMC: "e", CCH: "s", CNS: "n", CWH: "s", CSC: "w", CCI: "s", CBH: "e" };
  const FAC_WORDS = { CMC: ["Contoso Medical Center"], CCH: ["Contoso Central", "Central Hospital"], CNS: ["North Shore"], CWH: ["Contoso Western", "Western Hospital"],
    CSC: ["South Coast"], CCI: ["Cape and Islands"], CBH: ["Berkshire"] };
  // the early-warning categories and the findings that describe them
  const WARN_FINDING = { "Level of care": "uhcma-level-of-care", "Coding and bundling": "cardiology-ncci", "Eligibility and registration": "western-ed-eligibility", "Prior authorization": "humana-imaging-auth" };

  // --- helpers ---------------------------------------------------------------------------------------------------
  const finding = (id) => (D.findings || []).find((f) => f.id === id);
  const kpi = (id) => (D.kpis || []).find((k) => k.id === id);
  const sum = (arr, f) => arr.reduce((s, x) => s + (Number(f ? f(x) : x) || 0), 0);
  const fyLabel = D.meta.fy || "FY2026";
  function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }

  // A finding can be drawn in more than one tab, so its id can repeat; use the copy in the tab on screen.
  const visibleById = (id) => Array.from(document.querySelectorAll(`[id="${id}"]`)).find((e) => e.offsetParent !== null && !e.closest(".is-off, [inert]")) || null;
  function go(hash, ids) {
    location.hash = hash;
    setTimeout(() => {
      for (const id of ids || []) {
        if (R.reveal) R.reveal(id);
        const t = visibleById(id);
        if (!t) continue;
        t.scrollIntoView({ behavior: reduce() ? "auto" : "smooth", block: "start" });
        // open a finding's card, again after the tab's own later redraws
        const openCard = () => { const c = visibleById(id); if (c && c.classList.contains("finding") && !c.classList.contains("open")) { const row = c.querySelector(".fd-row"); if (row) row.click(); } };
        if (t.classList.contains("finding")) [0, 700, 1600].forEach((ms) => setTimeout(openCard, ms));
        return;
      }
    }, 420);
  }
  function openFinding(f) { if (f) go(`#finding-${f.id}`, [`finding-${f.id}`, f.section]); }
  const openActions = () => go("#ops-actions", ["ops-actions", "opsActions"]);
  const openPipeline = () => go("#ops-pipeline", ["ops-pipeline", "opsPipeline"]);
  function openExplore(cfg) { if (window.RCMExplore && window.RCMExplore.open) window.RCMExplore.open(cfg); else location.hash = "#explore"; }

  // sums over an Explore cube, grouped by one base or derived dimension, with label filters
  function acc(cube, id) {
    const bi = cube.dims.findIndex((d) => d.id === id);
    if (bi >= 0) return { values: cube.dims[bi].values, get: (r) => r[bi] };
    const dd = (cube.derived || []).find((d) => d.id === id);
    if (!dd) return null;
    const fi = cube.dims.findIndex((d) => d.id === dd.from);
    return { values: dd.values, get: (r) => dd.map[r[fi]] };
  }
  function cubeSum(cube, by, measures, where) {
    const a = by ? acc(cube, by) : null;
    const mi = measures.map((m) => cube.dims.length + cube.measures.findIndex((x) => x.id === m));
    const tests = Object.entries(where || {}).map(([id, labels]) => {
      const f = acc(cube, id); const set = new Set(labels.map((l) => f.values.indexOf(l)));
      return (r) => set.has(f.get(r));
    });
    const out = new Map();
    for (const r of cube.rows) {
      if (!tests.every((t) => t(r))) continue;
      const k = a ? a.values[a.get(r)] : "all";
      const cur = out.get(k) || measures.map(() => 0);
      mi.forEach((ix, j) => { cur[j] += r[ix] || 0; });
      out.set(k, cur);
    }
    return out;
  }

  // a number that counts to its value once, in the unit of its final value
  // numbers render at their final value at once
  function counter(node, value, kind) { node.textContent = R.fmt(kind, value); }
  function reveal(svg, W, H, animate, dur) {
    // clips the drawing to a rectangle that opens from left to right once
    const id = `brclip${Math.random().toString(36).slice(2, 8)}`;
    const rect = svg.append("defs").append("clipPath").attr("id", id).append("rect").attr("x", 0).attr("y", -20).attr("height", H + 40)
      .attr("width", animOK(animate) ? 0 : W + 20);
    if (animOK(animate)) rect.transition().duration(dur || 1500).ease(d3.easeCubicInOut).attr("width", W + 20);
    return `url(#${id})`;
  }
  const tipRows = (rows) => `<table>${rows.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table>`;
  const tip = (title, sub, rows) => `<div class="tt-title">${esc(title)}</div>${sub ? `<div class="tt-sub">${esc(sub)}</div>` : ""}${rows ? tipRows(rows) : ""}`;
  function hover(sel, html) {
    sel.on("mouseenter", (ev, d) => R.showTip(ev, html(d))).on("mousemove", (ev) => R.moveTip(ev)).on("mouseleave", () => R.hideTip());
  }

  // --- values -------------------------------------------------------------------------------------------------------
  function syncModel() {
    const fyStart = D.meta.fy_start;
    const fac = (D.meta.facilities || []).map((f) => {
      const rows = (D.fac_month || []).filter((r) => r.facility_code === f.code && r.month >= fyStart);
      return Object.assign({}, f, { net: sum(rows, (r) => r.net_revenue) });
    });
    const fc = (D.models && D.models.cash) || {};
    const fcast = fc.forecast || [];
    const alerts = ((D.models && D.models.drift && D.models.drift.alerts) || []).slice().sort((a, b) => (a.first_detected < b.first_detected ? -1 : 1));
    const decisions = (D.findings || []).filter((f) => f.impact > 0 && f.action).sort((a, b) => b.severity - a.severity || b.impact - a.impact).slice(0, 3);
    return {
      fac, alerts, decisions,
      cash: { actual: fc.actual || [], forecast: fcast, backtest: fc.backtest || [], mape: fc.mape,
        p50: sum(fcast, (r) => r.p50), p10: sum(fcast, (r) => r.p10), p90: sum(fcast, (r) => r.p90) },
    };
  }
  function cubeModel(E) {
    const cube = (id) => (E.cubes || []).find((c) => c.id === id);
    const out = {};
    const rev = cube("revenue"), led = cube("ledger"), ar = cube("ar"), work = cube("work"), den = cube("denials");
    if (rev) {
      const t = cubeSum(rev, null, ["gross_charges", "contractual", "expected_payment"], { fiscal_year: [fyLabel] }).get("all") || [0, 0, 0];
      out.gross = t[0]; out.contractual = t[1]; out.net = t[2];
    }
    if (led) {
      const byFlow = cubeSum(led, "flow", ["amount"], { fiscal_year: [fyLabel] });
      const g = (k) => (byFlow.get(k) || [0])[0];
      const byKind = cubeSum(led, "kind", ["amount"], { fiscal_year: [fyLabel] });
      out.cash = (byKind.get("Cash") || [0])[0];
      out.recovered = g("Denial recovery");
      out.denialWO = g("Denial write-off");
      out.badDebt = g("Bad debt");
      out.charity = g("Charity care");
      out.otherWO = g("Underpayment write-off") + g("Small balance write-off");
      out.open = (out.net || 0) - out.cash - out.denialWO - out.badDebt - out.charity - out.otherWO;
    }
    if (ar) {
      const st = cubeSum(ar, "status", ["accounts", "balance"]);
      const hold = cubeSum(ar, "hold_reason", ["accounts", "balance"], { status: ["Unbilled (DNFB)"] });
      const s = (k) => st.get(k) || [0, 0];
      const h = (k) => hold.get(k) || [0, 0];
      const add = (...xs) => xs.reduce((a, x) => [a[0] + x[0], a[1] + x[1]], [0, 0]);
      out.arTotal = sum([...st.values()].filter((v) => v[1] > 0), (v) => v[1]);
      out.arAccounts = sum([...st.values()].filter((v) => v[1] > 0), (v) => v[0]);
      out.arStages = [
        { phase: "Middle", label: "Within bill hold", v: h("Within bill hold") },
        { phase: "Middle", label: "Coding and CDI", v: add(h("Coding not complete"), h("CDI query open")), finding: "cmc-coding-backlog" },
        { phase: "Middle", label: "Charge review", v: h("Charge review") },
        { phase: "Middle", label: "Claim edits", v: h("Claim edit hold") },
        { phase: "Back end", label: "Billed, with the payer", v: s("Billed, awaiting payer") },
        { phase: "Back end", label: "Denied, in rework", v: s("Denied, in rework or appeal"), finding: "uhcma-level-of-care" },
        { phase: "Back end", label: "Underpaid or secondary", v: add(s("Paid, underpayment open"), s("Secondary pending")) },
        { phase: "Back end", label: "With the patient", v: add(s("Patient share, statement pending"), s("Self-pay, first statement pending"), s("Patient balance"), s("Payment plan")) },
      ].map((x) => ({ phase: x.phase, label: x.label, n: x.v[0], amt: x.v[1], finding: x.finding }));
    }
    if (work) {
      const w = cubeSum(work, null, ["items", "amount", "expected_value"], { due: ["Overdue", "Due in 0–7 days"] }).get("all") || [0, 0, 0];
      out.dueItems = w[0]; out.dueAmt = w[1]; out.dueEV = w[2];
      const q = acc(work, "queue"), label = q && q.values.find((v) => /no payer response/i.test(v));
      if (label) { const nr = cubeSum(work, null, ["items", "amount"], { queue: [label] }).get("all") || [0, 0]; out.noRespItems = nr[0]; out.noRespAmt = nr[1]; }
    }
    if (den) {
      const byFac = {};
      cubeSum(den, "hospital", ["denied"], { fiscal_year: [fyLabel] }).forEach((v, k) => { byFac[k] = { total: v[0] }; });
      (D.meta.facilities || []).forEach((f) => {
        const m = cubeSum(den, "category", ["denied"], { fiscal_year: [fyLabel], hospital: [f.name] });
        let best = null;
        m.forEach((v, k) => { if (!best || v[0] > best[1]) best = [k, v[0]]; });
        if (best) byFac[f.name] = Object.assign(byFac[f.name] || {}, { cat: best[0], catAmt: best[1] });
      });
      out.denByFac = byFac;
    }
    return out;
  }
  // The account pipeline's stages when assets/js/pipeline.js provides them; otherwise the AR cube's.
  function pipelineStages(cm) {
    try {
      const P = window.RCMPipeline;
      const raw = P && typeof P.stages === "function" ? P.stages() : null;
      if (Array.isArray(raw) && raw.length >= 3) {
        const st = raw.map((s) => ({
          id: s.id || "",
          phase: s.phase || s.group || s.section || "",
          label: s.label || s.name || s.stage || "",
          n: Number(s.accounts != null ? s.accounts : s.count != null ? s.count : s.n),
          amt: Number(s.amount != null ? s.amount : s.balance != null ? s.balance : s.amt != null ? s.amt : s.dollars),
          unit: s.unit || "accounts",
          hot: !!(s.bottleneck || s.hot || s.flag),
          reason: typeof s.flag === "string" ? s.flag : "",
          finding: s.finding || null,
        }));
        if (st.every((s) => s.label && isFinite(s.amt) && isFinite(s.n))) return { stages: st, source: "pipeline" };
      }
    } catch (e) { console.warn("Briefing: the pipeline stages were not usable", e); }
    const st = (cm.arStages || []).map((s) => { const f = s.finding && finding(s.finding); return Object.assign({}, s, { unit: "accounts", hot: !!f, reason: f ? f.title : "" }); });
    return { stages: st, source: "ar" };
  }

  // --- layout ---------------------------------------------------------------------------------------------------------
  function section(id, num, kicker, link) {
    return `<section class="br-slide br-sec" id="${id}">
      <div class="br-side">
        <div class="br-kicker"><span class="br-kicker-num">${num}</span><span>${esc(kicker)}</span></div>
        <h2 class="br-title" data-title></h2>
        <p class="br-sub" data-sub></p>
        ${link ? `<button type="button" class="br-link" data-link>${esc(link)}<span aria-hidden="true">&rarr;</span></button>` : ""}
      </div>
      <div class="br-stage" data-stage><div class="br-loading">Loading the data</div></div>
      <div class="br-note" data-note></div>
    </section>`;
  }
  function skeleton(root) {
    root.innerHTML = `
      <section class="br-slide br-top" id="br-top">
        <div class="br-head">
          <div class="br-eyebrow">Briefing · ${esc(D.meta.system)} revenue cycle · data as of ${esc(R.date(D.meta.as_of))}</div>
          <div class="br-present-wrap"><button type="button" class="btn btn-ink" data-present>Present</button><button type="button" class="br-appendix" data-appendix>Appendix: senior leadership detail</button><span class="br-present-hint">Arrow keys step through, Esc leaves</span></div>
        </div>
        <h1 class="br-headline" data-headline></h1>
        <p class="br-lede" data-lede></p>
        <div class="br-band" data-band></div>
        <div class="br-note" data-note></div>
      </section>
      ${section("br-money", "01", "The money", "Open gross to net in Insights")}
      ${section("br-cycle", "02", "The cycle right now", "Open the account pipeline").replace('class="br-slide br-sec"', 'class="br-slide br-sec br-wide"')}
      ${section("br-warnings", "03", "Seen before the monthly report", "Open the early warnings")}
      ${section("br-cash", "04", "The next 13 weeks of cash", "Open the cash forecast")}
      ${section("br-hospitals", "05", "Seven hospitals", "Open hospital denials in Explore")}
      ${section("br-decisions", "06", "Decisions for this week", "Open the action center")}
      <div class="br-present-bar" aria-hidden="true">
        <button type="button" class="btn" data-prev aria-label="Previous">&larr;</button>
        <span class="br-present-count" data-count></span>
        <button type="button" class="btn" data-next aria-label="Next">&rarr;</button>
        <button type="button" class="btn" data-exit>Leave</button>
      </div>`;
    root.querySelector("[data-present]").addEventListener("click", () => enterPresent());
    root.querySelector("[data-appendix]").addEventListener("click", () => { if (window.RCMDeck && typeof window.RCMDeck.open === "function") window.RCMDeck.open(); });
    root.querySelector("[data-prev]").addEventListener("click", () => showStep(step - 1));
    root.querySelector("[data-next]").addEventListener("click", () => showStep(step + 1));
    root.querySelector("[data-exit]").addEventListener("click", () => exitPresent());
    const links = {
      "br-money": () => go("#ins-revenue", ["ins-revenue"]),
      "br-cycle": openPipeline,
      "br-warnings": () => go("#int-warnings", ["int-warnings"]),
      "br-cash": () => go("#int-cash", ["int-cash"]),
      "br-hospitals": () => openExplore({ cube: "denials", rows: ["hospital", "category"], cols: "fiscal_year", measure: "denied" }),
      "br-decisions": openActions,
    };
    Object.entries(links).forEach(([id, fn]) => { const b = root.querySelector(`#${id} [data-link]`); if (b) b.addEventListener("click", fn); });
  }
  const sec = (id) => document.getElementById(id);
  function setText(id, title, sub) {
    const s = sec(id); if (!s) return;
    s.querySelector("[data-title]").textContent = title;
    s.querySelector("[data-sub]").textContent = sub || "";
  }
  const stageOf = (id) => sec(id).querySelector("[data-stage]");

  // --- the note under each visual: the executive takeaway and two next steps, each dated from the as-of date ----------
  const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  // the first given weekday after the as-of date, plus whole weeks
  function due(dow, weeks) {
    const a = R.parseDate(D.meta.as_of);
    const d = new Date(a.getFullYear(), a.getMonth(), a.getDate() + (((dow - a.getDay() + 6) % 7) + 1) + 7 * (weeks || 0));
    return `${DOW[d.getDay()]} ${d.getDate()} ${MON[d.getMonth()]}`;
  }
  function setNote(id, takeaway, steps) {
    const s = sec(id); const n = s && s.querySelector("[data-note]");
    if (!n) return;
    // listed by date, whatever order they were written in
    const when = (w) => { const m = /(\d+) (\w{3})/.exec(w || ""); return m ? MON.indexOf(m[2]) * 40 + Number(m[1]) : 999; };
    const list = (steps || []).filter(Boolean).sort((p, q) => when(p.when) - when(q.when));
    n.innerHTML = !takeaway ? "" : `
      <div class="br-note-col"><div class="br-note-label">Executive takeaway</div><p class="br-note-text">${esc(takeaway)}</p></div>
      <div class="br-note-col"><div class="br-note-label">Next steps</div><ol class="br-note-steps">${list.map((x) => `
        <li><span class="br-note-when">${esc(x.when)} · ${esc(x.owner)}:</span> ${esc(x.text)}</li>`).join("")}</ol></div>`;
  }
  // in Present, the height left for a visual once the slide's padding, the note and (in the wide slide) the heading are taken
  function fitH(id) {
    const s = sec(id); if (!s) return 400;
    if (presenting) { const st = s.querySelector("[data-stage]"); return st ? st.clientHeight : 400; }
    const cs = getComputedStyle(s), rg = parseFloat(cs.rowGap) || 0;
    let h = window.innerHeight - (parseFloat(cs.paddingTop) || 0) - (parseFloat(cs.paddingBottom) || 0);
    const note = s.querySelector("[data-note]"), stage = s.querySelector("[data-stage]");
    if (note && note.offsetHeight && stage && Math.abs(note.getBoundingClientRect().left - stage.getBoundingClientRect().left) < 4) h -= note.offsetHeight + rg;
    if (s.classList.contains("br-wide")) { const side = s.querySelector(".br-side"); if (side) h -= side.offsetHeight + rg; }
    return Math.floor(h - 8);
  }

  // --- (a) the headline and the band of numbers ----------------------------------------------------------------------
  function drawTop(animate) {
    const top = sec("br-top"); if (!top) return;
    const nr = kpi("net_revenue"), ca = kpi("cash"), ard = kpi("ar_days"), dr = kpi("denial_rate");
    const chg = (k) => (k && k.prior ? (k.value - k.prior) / k.prior : null);
    const nrc = chg(nr);
    const head = [];
    if (nr) head.push(`Net revenue is ${usd(nr.value)} this fiscal year, ${nrc >= 0 ? "up" : "down"} ${pct(Math.abs(nrc))} on last year.`);
    if (ard) head.push(`Accounts take ${ard.value.toFixed(1)} days to collect${ard.target ? `, against a benchmark of ${ard.target}` : ""}.`);
    top.querySelector("[data-headline]").textContent = head.join(" ");
    const lede = [];
    const al = model.alerts;
    if (al.length) {
      const lo = d3.min(al, (a) => a.lead_days), hi = d3.max(al, (a) => a.lead_days);
      lede.push(`Weekly checks caught ${al.length} denial changes ${lo === hi ? lo : `${lo} to ${hi}`} days before the monthly report.`);
    }
    if (model.cash.forecast.length) lede.push(`The next 13 weeks should bring ${usd(model.cash.p50)} in cash.`);
    if (model.decisions.length) lede.push(`${model.decisions.length === 3 ? "Three" : model.decisions.length} decisions this week carry ${usd(sum(model.decisions, (f) => f.impact))}.`);
    top.querySelector("[data-lede]").textContent = lede.join(" ");
    if (model.decisions.length) {
      const word = model.decisions.length === 3 ? "three" : String(model.decisions.length);
      setNote("br-top", `${ard && ard.target ? `Net days in AR sit ${(ard.value - ard.target).toFixed(1)} days above the benchmark of ${ard.target}, and ` : ""}${word} decisions this week carry ${usd(sum(model.decisions, (f) => f.impact))}.`,
        [{ when: due(5, 0), owner: "CFO", text: `decide on the ${word} actions under this week's decisions` }, { when: due(3, 0), owner: "Revenue cycle leadership", text: "report progress in next week's briefing" }]);
    }

    const items = [];
    const delta = (k, unit) => {
      if (!k || k.prior == null) return { txt: "", cls: "flat" };
      const d = k.value - k.prior, worse = k.good === "up" ? d < 0 : d > 0;
      const txt = unit === "rel" ? `${d >= 0 ? "+" : "−"}${pct(Math.abs(d / k.prior))} on last year`
        : unit === "pts" ? `${d >= 0 ? "+" : "−"}${(Math.abs(d) * 100).toFixed(1)} pts on last year`
        : `${d >= 0 ? "+" : "−"}${Math.abs(d).toFixed(1)} days on last year`;
      return { txt, cls: worse ? "bad" : "good" };
    };
    const clean = (s) => String(s || "").replace(/\s*\([A-Z]{2}-\d+\)/g, "");
    if (nr) items.push({ id: "net_revenue", label: "Net revenue, FYTD", value: nr.value, kind: "usd", d: delta(nr, "rel"), bench: "Expected payment after contractual allowances", go: () => go("#ins-revenue", ["ins-revenue"]) });
    if (ca) items.push({ id: "cash", label: "Cash collected, FYTD", value: ca.value, kind: "usd", d: delta(ca, "rel"), bench: clean(ca.note), go: () => go("#int-cash", ["int-cash"]) });
    if (ard) items.push({ id: "ar_days", label: "Net days in AR", value: ard.value, kind: "num1", d: delta(ard, "days"), bench: ard.target_label ? `Benchmark · ${ard.target_label}` : "", go: () => go("#ins-benchmarks", ["ins-benchmarks"]) });
    if (dr) items.push({ id: "denial_rate", label: "Initial denial rate, FYTD", value: dr.value, kind: "pct", d: delta(dr, "pts"), bench: dr.target_label ? `Benchmark · ${dr.target_label}` : "", go: () => go("#ins-denials", ["ins-denials"]) });
    items.push({ id: "at_risk", label: "At risk this week", value: model.cube ? model.cube.dueAmt : null, kind: "usd", pending: !model.cube,
      d: { txt: model.cube ? `${num(model.cube.dueItems)} work items overdue or due in 7 days` : "", cls: "flat" },
      bench: model.cube ? `${usd(model.cube.dueEV)} expected to be recovered if worked` : "", go: openActions });

    const band = top.querySelector("[data-band]");
    band.innerHTML = items.map((it) => `<button type="button" class="br-num${it.id === "at_risk" ? " br-num-risk" : ""}" data-k="${it.id}">
        <span class="br-num-label">${esc(it.label)}</span>
        <span class="br-num-value" data-v>${it.pending ? "&nbsp;" : ""}</span>
        <span class="br-num-delta ${it.d.cls}">${esc(it.d.txt)}</span>
        <span class="br-num-bench">${esc(it.bench)}</span>
      </button>`).join("");
    items.forEach((it, i) => {
      const b = band.querySelector(`[data-k="${it.id}"]`);
      if (!it.pending) counter(b.querySelector("[data-v]"), it.value, it.kind, animate, i * 90);
      b.addEventListener("click", it.go);
      R.bindAsk(b, { kind: "Briefing number", title: it.label, sub: `${R.fmt(it.kind, it.value)}${it.d.txt ? ` · ${it.d.txt}` : ""}`,
        context: `Briefing, ${it.label}: ${R.fmt(it.kind, it.value)}. ${it.d.txt}. ${it.bench}. Data as of ${D.meta.as_of}.`,
        prompts: [`What is driving ${it.label.toLowerCase()}?`, `Break ${it.label.toLowerCase()} down by hospital and payer.`, `What would move ${it.label.toLowerCase()} the most in the next quarter?`] });
    });
    R.bindAsk(top.querySelector("[data-headline]"), { kind: "Briefing", title: "The revenue cycle this year", sub: top.querySelector("[data-headline]").textContent,
      context: `${top.querySelector("[data-headline]").textContent} ${top.querySelector("[data-lede]").textContent} Data as of ${D.meta.as_of}.`,
      prompts: ["What should the CFO worry about most this month?", "Which hospital is furthest from the benchmarks?", "Summarize the revenue cycle for the board in five sentences."] });
  }

  // --- (b) the money river ----------------------------------------------------------------------------------------------
  function drawMoney(animate) {
    const c = model.cube; const host = stageOf("br-money");
    if (!c || !c.gross) return;
    setText("br-money", `${fyLabel} charges of ${usd(c.gross)} became ${usd(c.net)} of net revenue; ${usd(c.cash)} in cash has come in.`,
      `Contractual allowances take ${pct(c.contractual / c.gross, 0)} of charges. Of net revenue, ${usd(c.denialWO)} was written off after denials, and ${usd(c.recovered)} was recovered after a denial.`);
    const losses = [["bad debt", c.badDebt], ["charity care", c.charity], ["underpayment and small balance write-offs", c.otherWO]].sort((a, b) => b[1] - a[1]);
    setNote("br-money",
      `Of every dollar of net revenue, ${pct(c.cash / c.net, 0)} has come in as cash so far. ` + (c.denialWO > losses[0][1]
        ? `Denial write-offs of ${usd(c.denialWO)} exceed ${losses[0][0]} of ${usd(losses[0][1])} and are the largest loss we can avoid.`
        : `Denial write-offs of ${usd(c.denialWO)} compare with ${losses[0][0]} of ${usd(losses[0][1])}.`),
      [{ when: due(5, 2), owner: "Revenue cycle leadership", text: "set denial-prevention targets for each owning team" },
        { when: due(3, 0), owner: "CFO", text: `start a weekly review of denial write-offs, ${usd(c.denialWO)} so far in ${fyLabel}` }]);
    host.innerHTML = "";
    const W = Math.max(560, host.clientWidth), H = presenting ? Math.max(300, Math.min(620, fitH("br-money"))) : 400;
    const m = { t: 18, b: 10, l: Math.min(170, W * 0.17), r: presenting ? Math.min(300, W * 0.32) : Math.min(270, W * 0.29) };
    const nodeW = 12, gap = 40;
    const x0 = m.l, x2 = W - m.r - nodeW, x1 = Math.round(x0 + (x2 - x0) * 0.46);
    const k = (H - m.t - m.b - gap) / c.gross;
    const hN = c.net * k, hC = c.contractual * k, hG = c.gross * k;
    const yN = m.t, yC = yN + hN + gap, yG = m.t + (hN + gap + hC - hG) / 2;
    const leaks = [
      { id: "denialWO", label: "Written off after denials", v: c.denialWO, cls: "hot" },
      { id: "badDebt", label: "Bad debt", v: c.badDebt, cls: "grey" },
      { id: "charity", label: "Charity care", v: c.charity, cls: "grey" },
      { id: "otherWO", label: "Underpayments and small balances", v: c.otherWO, cls: "grey" },
      { id: "open", label: "Not yet collected", v: c.open, cls: "open" },
    ].filter((x) => x.v > 0);
    const hCash = c.cash * k;
    let ySrc = yN + hCash, yT = yN + hCash + 30;
    leaks.forEach((l) => { l.h = Math.max(1.5, l.v * k); l.ys = ySrc; ySrc += l.v * k; l.yt = yT; yT += Math.max(l.h, 0) + 36; });
    const Hs = Math.ceil(Math.max(yC + hC + m.b, yT - 8));
    const svg = d3.select(host).append("svg").attr("class", "br-svg br-river").attr("viewBox", `0 0 ${W} ${Hs}`).attr("width", "100%").attr("height", Hs);
    const clip = reveal(svg, W, Hs, animate, 1700);
    const g = svg.append("g").attr("clip-path", clip);
    const link = (xs, ys0, ys1, xt, yt0, yt1) => {
      const xm = (xs + xt) / 2;
      return `M${xs},${ys0}C${xm},${ys0} ${xm},${yt0} ${xt},${yt0}L${xt},${yt1}C${xm},${yt1} ${xm},${ys1} ${xs},${ys1}Z`;
    };
    const flows = [
      { d: link(x0 + nodeW, yG, yG + hN, x1, yN, yN + hN), cls: "ink", t: tip("Net revenue", `${pct(c.net / c.gross)} of gross charges`, [["Net revenue", usd(c.net)]]) },
      { d: link(x0 + nodeW, yG + hN, yG + hG, x1, yC, yC + hC), cls: "grey", t: tip("Contractual allowances", `${pct(c.contractual / c.gross)} of gross charges`, [["Allowances", usd(c.contractual)]]) },
      { d: link(x1 + nodeW, yN, yN + hCash, x2, yN, yN + hCash), cls: "ink", t: tip("Cash collected", `${pct(c.cash / c.net)} of net revenue`, [["Cash", usd(c.cash)], ["Recovered after a denial", usd(c.recovered)]]) },
      ...leaks.map((l) => ({ d: link(x1 + nodeW, l.ys, l.ys + Math.max(l.h, l.v * k), x2, l.yt, l.yt + l.h), cls: l.cls, t: tip(l.label, `${pct(l.v / c.net)} of net revenue`, [[l.label, usd(l.v)]]) })),
    ];
    g.selectAll("path.br-flow").data(flows).enter().append("path").attr("class", (d) => `br-flow ${d.cls}`).attr("d", (d) => d.d)
      .call((s) => hover(s, (d) => d.t));
    const nodes = [
      { x: x0, y: yG, h: hG, cls: "ink" }, { x: x1, y: yN, h: hN, cls: "ink" }, { x: x1, y: yC, h: hC, cls: "grey" }, { x: x2, y: yN, h: hCash, cls: "ink" },
      ...leaks.map((l) => ({ x: x2, y: l.yt, h: l.h, cls: l.cls })),
    ];
    g.selectAll("rect.br-node").data(nodes).enter().append("rect").attr("class", (d) => `br-node ${d.cls}`).attr("x", (d) => d.x).attr("y", (d) => d.y).attr("width", nodeW).attr("height", (d) => d.h);
    const label = (x, y, anchor, name, value, cls, note) => {
      const t = g.append("text").attr("class", `br-lbl ${cls || ""}`).attr("x", x).attr("y", y).attr("text-anchor", anchor);
      t.append("tspan").attr("class", "br-lbl-name").attr("x", x).attr("dy", 0).text(name);
      t.append("tspan").attr("class", value.big ? "br-lbl-val big" : "br-lbl-val").attr("x", x).attr("dy", value.big ? 27 : 18).text(value.text);
      if (note) t.append("tspan").attr("class", "br-lbl-note").attr("x", x).attr("dy", 17).text(note);
    };
    label(x0 - 12, yG + hG / 2 - 10, "end", "Gross charges", { text: usd(c.gross), big: true }, "", fyLabel);
    label(x1 + nodeW + 12, yN + 22, "start", "Net revenue", { text: usd(c.net), big: true }, "", `${pct(c.net / c.gross, 0)} of charges`);
    label(x1 + nodeW + 12, yC + 22, "start", "Contractual allowances", { text: usd(c.contractual), big: true }, "muted");
    label(x2 + nodeW + 12, yN + 20, "start", "Cash collected", { text: usd(c.cash), big: true }, "", `${usd(c.recovered)} recovered after a denial`);
    leaks.forEach((l) => label(x2 + nodeW + 12, l.yt + l.h / 2 - 3, "start", l.label, { text: usd(l.v) }, l.cls === "hot" ? "hot" : ""));
    R.bindAsk(sec("br-money"), { kind: "Briefing · money", title: "Where FY2026's money went", sub: `${usd(c.gross)} charges, ${usd(c.net)} net revenue, ${usd(c.cash)} cash`,
      context: `${fyLabel} to ${D.meta.as_of}: gross charges ${usd(c.gross)}; contractual allowances ${usd(c.contractual)}; net revenue ${usd(c.net)}; cash collected ${usd(c.cash)} (including ${usd(c.recovered)} recovered after denials); written off after denials ${usd(c.denialWO)}; bad debt ${usd(c.badDebt)}; charity care ${usd(c.charity)}; underpayment and small balance write-offs ${usd(c.otherWO)}; net revenue not yet collected or written off ${usd(c.open)}.`,
      prompts: ["Which payers and hospitals account for most of the denial write-offs this year?", "How does our net-to-gross ratio compare with last year?", "Where could we recover the most of the dollars written off?"] });
  }

  // --- (c) the cycle right now --------------------------------------------------------------------------------------------
  // A band whose height at each step is the dollars waiting there: flat across each step, with straight joins, so it reads
  // as a faceted flow rather than a smooth shape
  function drawCycle(animate) {
    const c = model.cube; const host = stageOf("br-cycle");
    if (!c) return;
    const { stages, source } = pipelineStages(c);
    if (!stages.length) return;
    const acct = stages.filter((s) => s.unit !== "visits");
    const total = sum(acct, (s) => s.amt), accounts = sum(acct, (s) => s.n);
    const hot = stages.filter((s) => s.hot);
    const top = stages.reduce((a, s) => (s.amt > a.amt ? s : a), stages[0]);
    const payer = stages.find((s) => s.id === "payer") || stages.find((s) => /payer/i.test(s.label)) || null;
    setText("br-cycle", `${usd(total)} is open in ${num(accounts)} accounts${hot.length ? `; ${hot.length} of the ${stages.length} steps are building up` : ""}.`,
      `The band's height at each step is the dollars waiting there, from visits on the schedule to balances with the patient. Orange marks a step that is building up or above its norm; hover over a step for the reason.`);
    const slow = ((D.models && D.models.drift && D.models.drift.slow) || [])[0];
    setNote("br-cycle",
      payer ? `Most open dollars, ${usd(payer.amt)} or ${pct(payer.amt / (total || 1), 0)}, wait on payer decisions${hot.length ? `, and ${hot.length} of the ${stages.length} steps are building up` : ""}.`
        : `${usd(top.amt)} waits at ${top.label.toLowerCase()}${hot.length ? `, and ${hot.length} of the ${stages.length} steps are building up` : ""}.`,
      [c.noRespItems ? { when: due(5, 0), owner: "AR follow-up", text: `work the ${num(c.noRespItems)} claims with no payer response after 30 days; the claim status checks are prepared in the action center` } : null,
        { when: due(5, 2), owner: "Managed care", text: `take slow payers${slow ? `, starting with ${slow.payer},` : ""} to the joint operating committee` }]);
    host.innerHTML = "";
    const W = Math.max(560, host.clientWidth), n = stages.length, stepW = W / n;
    const cpl = Math.max(9, Math.floor((stepW - 8) / 7.1));
    const wrapped = stages.map((s) => {
      const lines = [];
      String(s.label).split(" ").forEach((w) => { const l = lines[lines.length - 1]; if (l && `${l} ${w}`.length <= cpl) lines[lines.length - 1] = `${l} ${w}`; else lines.push(w); });
      return lines.slice(0, 3);
    });
    const maxLines = d3.max(wrapped, (w) => w.length) || 1;
    // a count line too long for its step goes on two lines
    const twoLine = stages.map((s) => stepW < 108 || `${num(s.n)} ${s.unit}`.length > cpl + 2), split = twoLine.some(Boolean);
    const below = 24 + (maxLines - 1) * 16 + 30 + (split ? 44 : 26);
    const tMax = presenting ? Math.max(90, Math.min(240, fitH("br-cycle") - 44 - below)) : 150, tMin = 6, yC = 44 + tMax / 2;
    const y0 = yC + tMax / 2 + 24, yV = y0 + (maxLines - 1) * 16 + 30, H = yV + (split ? 44 : 26);
    const maxAmt = d3.max(stages, (s) => s.amt) || 1;
    const th = (v) => tMin + (tMax - tMin) * Math.sqrt(Math.max(0, v) / maxAmt);
    const jn = stepW * 0.17;
    const pts = [{ x: 0, t: th(stages[0].amt) }];
    stages.forEach((s, i) => { const t = th(s.amt); pts.push({ x: stepW * i + jn, t }, { x: stepW * (i + 1) - jn, t }); });
    pts.push({ x: W, t: th(stages[n - 1].amt) });
    const svg = d3.select(host).append("svg").attr("class", "br-svg br-cycle").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H);
    const clip = reveal(svg, W, H, animate, 1600);
    const area = d3.area().x((d) => d.x).y0((d) => yC + d.t / 2).y1((d) => yC - d.t / 2).curve(d3.curveLinear);
    const g = svg.append("g").attr("clip-path", clip);
    g.append("path").attr("class", "br-band-fill").attr("d", area(pts));
    const defs = svg.select("defs");
    stages.forEach((s, i) => {
      if (!s.hot) return;
      const id = `brhot${i}${Math.random().toString(36).slice(2, 6)}`;
      defs.append("clipPath").attr("id", id).append("rect").attr("x", stepW * i + 1).attr("y", 0).attr("width", stepW - 2).attr("height", H);
      g.append("path").attr("class", "br-band-hot").attr("clip-path", `url(#${id})`).attr("d", area(pts));
    });
    // a calm stream of dots along the band: accounts moving through the cycle
    g.append("line").attr("class", "br-stream").attr("x1", 0).attr("x2", W).attr("y1", yC).attr("y2", yC);
    // the tallest step's share of the open account dollars, written inside its segment above the stream
    if (top.amt > 0 && total > 0 && top.unit !== "visits") {
      const i = stages.indexOf(top), t = th(top.amt), cx = stepW * (i + 0.5);
      if (t >= 100 && stepW - 2 * jn >= 60) {
        g.append("text").attr("class", "br-band-pct").attr("x", cx).attr("y", yC - t / 2 + 32).attr("text-anchor", "middle").text(pct(top.amt / total, 0));
        g.append("text").attr("class", "br-band-pct-s").attr("x", cx).attr("y", yC - t / 2 + 49).attr("text-anchor", "middle").text("of open AR");
      }
    }
    const phases = [];
    stages.forEach((s, i) => { const last = phases[phases.length - 1]; if (last && last.name === s.phase) last.to = i; else phases.push({ name: s.phase, from: i, to: i }); });
    phases.filter((p) => p.name).forEach((p) => {
      const xa = stepW * p.from + 4, xb = stepW * (p.to + 1) - 8;
      const t = svg.append("text").attr("class", "br-phase").attr("x", xa).attr("y", 14).text(p.name);
      if (t.node().getComputedTextLength && t.node().getComputedTextLength() > xb - xa) t.text(String(p.name).split(":")[0]);
      svg.append("line").attr("class", "br-phase-rule").attr("x1", xa).attr("x2", xb).attr("y1", 22).attr("y2", 22);
    });
    stages.forEach((s, i) => {
      const cx = stepW * (i + 0.5), cls = s.hot ? " hot" : "";
      if (i > 0) svg.append("line").attr("class", "br-divider").attr("x1", stepW * i).attr("x2", stepW * i).attr("y1", 30).attr("y2", H - 4);
      wrapped[i].forEach((l, k) => svg.append("text").attr("class", `br-stage-name${cls}`).attr("x", cx).attr("y", y0 + k * 16).attr("text-anchor", "middle").text(l));
      svg.append("text").attr("class", `br-stage-val${cls}`).attr("x", cx).attr("y", yV).attr("text-anchor", "middle").text(usd(s.amt));
      if (twoLine[i]) {
        svg.append("text").attr("class", "br-stage-n").attr("x", cx).attr("y", yV + 19).attr("text-anchor", "middle").text(num(s.n));
        svg.append("text").attr("class", "br-stage-n").attr("x", cx).attr("y", yV + 35).attr("text-anchor", "middle").text(s.unit);
      } else {
        svg.append("text").attr("class", "br-stage-n").attr("x", cx).attr("y", yV + 19).attr("text-anchor", "middle").text(`${num(s.n)} ${s.unit}`);
      }
      const f = s.finding ? finding(s.finding) : null;
      svg.append("rect").attr("class", "br-hit").attr("x", stepW * i).attr("y", 26).attr("width", stepW).attr("height", H - 26)
        .on("mouseenter", (ev) => R.showTip(ev, tip(s.label, s.phase, [["Dollars", usd(s.amt)], [s.unit.charAt(0).toUpperCase() + s.unit.slice(1), num(s.n)]]) + (s.reason ? `<div class="tt-sub" style="margin-top:6px">${esc(s.reason)}</div>` : "")))
        .on("mousemove", (ev) => R.moveTip(ev)).on("mouseleave", () => R.hideTip())
        .on("click", () => (f ? openFinding(f) : openPipeline()));
    });
    host.dataset.source = source;
    R.bindAsk(sec("br-cycle"), { kind: "Briefing · cycle", title: "Where accounts wait today", sub: `${usd(total)} in ${num(accounts)} accounts`,
      context: `Steps of the revenue cycle on ${D.meta.as_of}: ${stages.map((s) => `${s.label} ${usd(s.amt)} in ${num(s.n)} ${s.unit}${s.hot ? ` (building up: ${s.reason})` : ""}`).join("; ")}.`,
      prompts: ["Why are so many dollars waiting on coding?", "Which payers hold the most billed AR over 90 days?", "What would clear the denial rework queue fastest?"] });
  }

  // --- (d) the early warnings -------------------------------------------------------------------------------------------------
  function drawWarnings(animate) {
    const host = stageOf("br-warnings"); const al = model.alerts;
    if (!al.length) { host.innerHTML = `<p class="br-sub">No early warnings in this data.</p>`; return; }
    const lo = d3.min(al, (a) => a.lead_days), hi = d3.max(al, (a) => a.lead_days);
    setText("br-warnings", `Weekly checks flagged ${al.length} denial changes ${lo === hi ? lo : `${lo} to ${hi}`} days before the monthly report showed them.`,
      `Each line runs from the week the platform flagged a change to the monthly denial report that would have shown it. ${usd(sum(al, (a) => a.denied_since))} has been denied in these patterns since.`);
    const dsum = sum(al, (a) => a.denied_since);
    setNote("br-warnings", `Weekly tests caught ${al.length} denial shifts ${lo === hi ? lo : `${lo} to ${hi}`} days before the monthly report, and ${usd(dsum)} has been denied in those patterns since.`,
      [{ when: due(3, 0), owner: "Revenue cycle leadership", text: "route each alert to the team that owns it within a week" },
        { when: due(1, 0), owner: "Revenue analytics", text: "keep the weekly tests running across payers, service lines and hospitals" }]);
    host.innerHTML = "";
    const W = Math.max(560, host.clientWidth), rowH = presenting ? Math.max(50, Math.min(92, Math.floor((fitH("br-warnings") - 40) / al.length))) : 64;
    const m = { l: Math.round(Math.min(W * 0.42, d3.max(al, (a) => String(a.label).length) * 0.52 * (presenting ? 17 : 15) + 28)), r: 130, t: 30 };
    const H = m.t + rowH * al.length + 8;
    const p = R.parseDate;
    const x = d3.scaleTime().domain([d3.timeDay.offset(p(d3.min(al, (a) => a.first_detected)), -30), d3.timeDay.offset(p(d3.max(al, (a) => a.monthly_report_date)), 22)]).range([m.l, W - m.r]);
    const svg = d3.select(host).append("svg").attr("class", "br-svg br-warn").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H);
    const ticks = x.ticks(d3.timeMonth.every(1));
    const tickFmt = d3.timeFormat(ticks.length > 1 && x(ticks[1]) - x(ticks[0]) < 66 ? "%b" : "%b %Y");
    ticks.forEach((t) => {
      svg.append("line").attr("class", "br-grid").attr("x1", x(t)).attr("x2", x(t)).attr("y1", m.t - 8).attr("y2", H);
      svg.append("text").attr("class", "br-axis").attr("x", x(t) + 4).attr("y", m.t - 14).text(tickFmt(t));
    });
    al.forEach((a, i) => {
      const y = m.t + rowH * i + rowH / 2, xa = x(p(a.first_detected)), xb = x(p(a.monthly_report_date));
      const row = svg.append("g").attr("class", "br-warn-row");
      row.append("text").attr("class", "br-warn-name").attr("x", 0).attr("y", y - 3).text(a.label);
      row.append("text").attr("class", "br-warn-cat").attr("x", 0).attr("y", y + 15).text(a.category);
      const line = row.append("line").attr("class", "br-warn-line").attr("x1", xa).attr("x2", animOK(animate) ? xa : xb).attr("y1", y).attr("y2", y);
      if (animOK(animate)) line.transition().delay(400 + i * 220).duration(900).ease(d3.easeCubicOut).attr("x2", xb);
      row.append("circle").attr("class", "br-warn-report").attr("cx", xb).attr("cy", y).attr("r", 5.5);
      row.append("circle").attr("class", "br-warn-dot").attr("cx", xa).attr("cy", y).attr("r", 6.5);
      row.append("text").attr("class", "br-warn-lead").attr("x", (xa + xb) / 2).attr("y", y - 11).attr("text-anchor", "middle").text(`${a.lead_days} days earlier`);
      row.append("text").attr("class", "br-warn-date").attr("x", xa + 2).attr("y", y + 22).attr("text-anchor", "end").text(`flagged ${R.dateShort(a.first_detected)}`);
      row.append("text").attr("class", "br-warn-date").attr("x", xb - 2).attr("y", y + 22).attr("text-anchor", "start").text(`report ${R.dateShort(a.monthly_report_date)}`);
      row.append("text").attr("class", "br-warn-amt").attr("x", W).attr("y", y - 3).attr("text-anchor", "end").text(usd(a.denied_since));
      row.append("text").attr("class", "br-warn-cat").attr("x", W).attr("y", y + 15).attr("text-anchor", "end").text("denied since");
      const f = finding(WARN_FINDING[a.category]);
      row.append("rect").attr("class", "br-hit").attr("x", 0).attr("y", y - rowH / 2).attr("width", W).attr("height", rowH)
        .on("mouseenter", (ev) => R.showTip(ev, tip(a.label, a.category, [["Flagged", R.date(a.first_detected)], ["Monthly report", R.date(a.monthly_report_date)], ["Earlier by", `${a.lead_days} days`], ["Denial rate before", pct(a.baseline_rate)], ["Denial rate now", pct(a.recent_rate)], ["Denied since", usd(a.denied_since)]])))
        .on("mousemove", (ev) => R.moveTip(ev)).on("mouseleave", () => R.hideTip())
        .on("click", () => (f ? openFinding(f) : go("#int-warnings", ["int-warnings"])));
    });
    R.bindAsk(sec("br-warnings"), { kind: "Briefing · early warnings", title: "Changes caught before the monthly report", sub: `${al.length} warnings, ${lo} to ${hi} days earlier`,
      context: `Early warnings: ${al.map((a) => `${a.label} (${a.category}) flagged ${a.first_detected}, monthly report ${a.monthly_report_date}, ${a.lead_days} days earlier, denial rate ${pct(a.baseline_rate)} to ${pct(a.recent_rate)}, ${usd(a.denied_since)} denied since`).join("; ")}.`,
      prompts: ["How does the weekly check decide that a denial rate has changed?", "What has each early warning cost so far?", "Which of these warnings has the payer already been told about?"] });
  }

  // --- (e) the next 13 weeks of cash ------------------------------------------------------------------------------------------
  function drawCash(animate) {
    const host = stageOf("br-cash"); const c = model.cash;
    if (!c.forecast.length) { host.innerHTML = ""; return; }
    setText("br-cash", `Cash over the next 13 weeks: ${usd(c.p50)} expected, between ${usd(c.p10)} and ${usd(c.p90)}.`,
      c.mape != null ? `The shaded range runs from the P10 to the P90 forecast. Tested on the 13 weeks before ${R.date(D.meta.as_of)}, the forecast was off by ${pct(c.mape)} a week on average.` : "");
    const slow = ((D.models && D.models.drift && D.models.drift.slow) || [])[0];
    setNote("br-cash", `We expect ${usd(c.p50)} in cash over the next 13 weeks, between ${usd(c.p10)} and ${usd(c.p90)}.` + (c.mape != null ? ` Tested on the 13 weeks before ${R.dateShort(D.meta.as_of)}, the forecast was off by ${pct(c.mape)} a week on average.` : ""),
      [{ when: due(5, 1), owner: "Finance", text: `plan liquidity on the P10 line, ${usd(c.p10)}` },
        slow ? { when: due(3, 0), owner: "Managed care", text: `watch ${slow.payer}'s slower payment, now ${slow.recent_days} days to pay a clean claim, up from ${slow.baseline_days}` }
          : { when: due(5, 3), owner: "Finance", text: "compare the forecast with the cash that came in" }]);
    host.innerHTML = "";
    const W = Math.max(560, host.clientWidth), H = presenting ? Math.max(260, Math.min(560, fitH("br-cash"))) : 340;
    const m = { l: 58, r: 150, t: 22, b: 30 };
    const p = R.parseDate;
    const act = c.actual.map((d) => ({ x: p(d.x), y: d.y }));
    const fc = c.forecast.map((d) => ({ x: p(d.week_end), p10: d.p10, p50: d.p50, p90: d.p90 }));
    const bt = c.backtest.map((d) => ({ x: p(d.week_end), y: d.p50 }));
    const x = d3.scaleTime().domain([act.length ? act[0].x : fc[0].x, fc[fc.length - 1].x]).range([m.l, W - m.r]);
    const lo = d3.min([...act.map((d) => d.y), ...fc.map((d) => d.p10), ...bt.map((d) => d.y)]), hi = d3.max([...act.map((d) => d.y), ...fc.map((d) => d.p90), ...bt.map((d) => d.y)]);
    const y = d3.scaleLinear().domain([lo - (hi - lo) * 0.25, hi + (hi - lo) * 0.12]).nice(5).range([H - m.b, m.t]);
    const svg = d3.select(host).append("svg").attr("class", "br-svg br-cashc").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H);
    y.ticks(5).forEach((t) => {
      svg.append("line").attr("class", "br-grid").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y(t)).attr("y2", y(t));
      svg.append("text").attr("class", "br-axis").attr("x", m.l - 8).attr("y", y(t) + 4).attr("text-anchor", "end").text(usd(t));
    });
    x.ticks(d3.timeMonth.every(1)).forEach((t) => svg.append("text").attr("class", "br-axis").attr("x", x(t)).attr("y", H - 8).attr("text-anchor", "middle").text(d3.timeFormat("%b")(t)));
    const today = p(D.meta.as_of);
    svg.append("line").attr("class", "br-today").attr("x1", x(today)).attr("x2", x(today)).attr("y1", m.t - 6).attr("y2", H - m.b);
    svg.append("text").attr("class", "br-axis").attr("x", x(today) + 5).attr("y", m.t + 4).text(`Today, ${R.dateShort(D.meta.as_of)}`);
    const clip = reveal(svg, W, H, animate, 1500);
    const g = svg.append("g").attr("clip-path", clip);
    g.append("path").attr("class", "br-fc-band").attr("d", d3.area().x((d) => x(d.x)).y0((d) => y(d.p10)).y1((d) => y(d.p90)).curve(d3.curveMonotoneX)(fc));
    g.append("path").attr("class", "br-bt-line").attr("d", d3.line().x((d) => x(d.x)).y((d) => y(d.y)).curve(d3.curveMonotoneX)(bt));
    g.append("path").attr("class", "br-act-line").attr("d", d3.line().x((d) => x(d.x)).y((d) => y(d.y)).curve(d3.curveMonotoneX)(act));
    const fl = [act.length ? { x: act[act.length - 1].x, p50: act[act.length - 1].y } : null, ...fc].filter(Boolean);
    g.append("path").attr("class", "br-fc-line").attr("d", d3.line().x((d) => x(d.x)).y((d) => y(d.p50)).curve(d3.curveMonotoneX)(fl));
    // labels at the line ends, kept apart
    const last = fc[fc.length - 1];
    const labs = [
      { y: y(last.p90), text: `P90 ${usd(last.p90)}`, cls: "muted" },
      { y: y(last.p50), text: `Forecast ${usd(last.p50)}`, cls: "hot" },
      { y: y(last.p10), text: `P10 ${usd(last.p10)}`, cls: "muted" },
    ];
    for (let i = 1; i < labs.length; i++) if (labs[i].y - labs[i - 1].y < 17) labs[i].y = labs[i - 1].y + 17;
    labs.forEach((l) => g.append("text").attr("class", `br-end ${l.cls}`).attr("x", W - m.r + 8).attr("y", l.y + 4).text(l.text));
    if (act.length) {
      const a = act[act.length - 1];
      const low = d3.max(act.slice(-6), (d) => y(d.y));
      g.append("text").attr("class", "br-end ink").attr("x", x(a.x) - 10).attr("y", low + 24).attr("text-anchor", "end").text(`Actual ${usd(a.y)}`);
    }
    if (bt.length) {
      const b0 = bt[0];
      g.append("text").attr("class", "br-end muted").attr("x", x(b0.x)).attr("y", y(d3.max(bt, (d) => d.y)) - 12).text("Backtest forecast");
    }
    const bisect = d3.bisector((d) => d.x).center;
    svg.append("rect").attr("class", "br-hit").attr("x", m.l).attr("y", m.t).attr("width", W - m.l - m.r).attr("height", H - m.t - m.b)
      .on("mousemove", (ev) => {
        const [mx] = d3.pointer(ev); const t = x.invert(mx);
        if (t > today) { const d = fc[bisect(fc, t)]; R.showTip(ev, tip(`Week ending ${R.date(d.x)}`, "Forecast", [["P90", usd(d.p90)], ["P50", usd(d.p50)], ["P10", usd(d.p10)]])); }
        else { const d = act[bisect(act, t)]; const b = bt.find((q) => +q.x === +d.x); R.showTip(ev, tip(`Week ending ${R.date(d.x)}`, "Actual", [["Cash", usd(d.y)], ...(b ? [["Backtest forecast", usd(b.y)]] : [])])); }
      })
      .on("mouseleave", () => R.hideTip()).on("click", () => go("#int-cash", ["int-cash"]));
    R.bindAsk(sec("br-cash"), { kind: "Briefing · cash", title: "13-week cash forecast", sub: `${usd(c.p50)} expected (P10 ${usd(c.p10)}, P90 ${usd(c.p90)})`,
      context: `13-week cash forecast from ${D.meta.as_of}: P50 ${usd(c.p50)}, P10 ${usd(c.p10)}, P90 ${usd(c.p90)}; backtest MAPE ${pct(c.mape)}. Weekly P50 ${fc.map((d) => usd(d.p50)).join(", ")}.`,
      prompts: ["What drives the forecast range in the later weeks?", "How much of the next 13 weeks is already billed?", "What would a two-week payer delay do to the forecast?"] });
  }

  // --- (f) seven hospitals --------------------------------------------------------------------------------------------------------
  function facIssue(f) {
    const words = FAC_WORDS[f.code] || [f.name];
    const hits = (D.findings || []).filter((x) => words.some((w) => `${x.title} ${x.body || ""}`.includes(w)));
    hits.sort((a, b) => b.severity - a.severity || b.impact - a.impact);
    if (hits.length) return { finding: hits[0], text: hits[0].title };
    const dn = model.cube && model.cube.denByFac && model.cube.denByFac[f.name];
    if (dn && dn.cat) return { finding: null, text: `Largest denial reason this year: ${dn.cat.toLowerCase()}, ${usd(dn.catAmt)} denied` };
    return { finding: null, text: "" };
  }
  function drawHospitals(animate) {
    const host = stageOf("br-hospitals");
    const fac = model.fac.slice().sort((a, b) => b.net - a.net).map((f, i) => Object.assign({}, f, { rank: i + 1 }, facIssue(f)));
    const flagged = fac.filter((f) => f.finding);
    setText("br-hospitals", `${flagged.length} of the 7 hospitals have an open finding; ${fac[0].name} carries ${pct(fac[0].net / sum(fac, (f) => f.net), 0)} of net revenue.`,
      `Circles grow with ${fyLabel} net revenue. Orange marks a hospital with an open finding; the list gives each hospital's biggest issue.`);
    const totalNet = sum(fac, (f) => f.net) || 1;
    const big = flagged.slice().sort((a, b) => (b.finding.impact || 0) - (a.finding.impact || 0))[0];
    setNote("br-hospitals", `${fac[0].name} carries ${pct(fac[0].net / totalNet, 0)} of net revenue${big && big.code === fac[0].code ? ` and the largest open finding, ${usd(big.finding.impact)}` : ""}. ${flagged.length} of the ${fac.length} hospitals have an open finding.`,
      [{ when: due(5, 2), owner: "Hospital CFOs", text: "review each hospital's open finding with revenue cycle leadership this month" },
        big ? { when: due(3, 0), owner: big.finding.owner, text: `report weekly on ${big.name}'s finding until it closes` } : null]);
    host.innerHTML = "";
    const wrap = el("div", "br-map-wrap");
    host.appendChild(wrap);
    const mapEl = el("div", "br-map"), listEl = el("div", "br-map-list");
    wrap.appendChild(mapEl); wrap.appendChild(listEl);
    const W = Math.max(380, mapEl.clientWidth || 560);
    const all = MA_RINGS.flat(), minX = d3.min(all, (p) => p[0]), maxX = d3.max(all, (p) => p[0]), minY = d3.min(all, (p) => p[1]), maxY = d3.max(all, (p) => p[1]);
    const pad = 28, s = (W - pad * 2) / (maxX - minX), H = Math.round((maxY - minY) * s + pad * 2 + 20);
    const px = (p) => [(p[0] - minX) * s + pad, (maxY - p[1]) * s + pad + 10];
    const svg = d3.select(mapEl).append("svg").attr("class", "br-svg br-mapsvg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", presenting ? Math.min(H, Math.max(220, fitH("br-hospitals"))) : H);
    svg.append("path").attr("class", "br-state").attr("d", MA_RINGS.map((r) => `M${r.map((q) => px(q).join(",")).join("L")}Z`).join(""));
    const rS = d3.scaleSqrt().domain([0, d3.max(fac, (f) => f.net) || 1]).range([0, Math.min(34, W / 18)]);
    fac.slice().sort((a, b) => b.net - a.net).forEach((f, i) => {
      const xy = CITY_XY[f.code]; if (!xy) return;
      const [cx, cy] = px(xy), r = Math.max(7, rS(f.net));
      const gg = svg.append("g").attr("class", `br-fac${f.finding ? " hot" : ""}`);
      const circ = gg.append("circle").attr("cx", cx).attr("cy", cy).attr("r", animOK(animate) ? 0 : r);
      if (animOK(animate)) circ.transition().delay(300 + i * 110).duration(700).ease(d3.easeCubicOut).attr("r", r);
      gg.append("text").attr("class", "br-fac-num").attr("x", cx).attr("y", cy + 4).attr("text-anchor", "middle").text(f.rank);
      const dir = CITY_LABEL[f.code] || "e";
      const lx = dir === "e" ? cx + r + 6 : dir === "w" ? cx - r - 6 : cx, ly = dir === "n" ? cy - r - 8 : dir === "s" ? cy + r + 16 : cy + 4;
      gg.append("text").attr("class", "br-fac-city").attr("x", lx).attr("y", ly).attr("text-anchor", dir === "e" ? "start" : dir === "w" ? "end" : "middle").text(f.city);
      gg.append("circle").attr("class", "br-hit").attr("cx", cx).attr("cy", cy).attr("r", Math.max(r, 14))
        .on("mouseenter", (ev) => R.showTip(ev, tip(f.name, `${f.city} · ${f.kind}`, [[`Net revenue, ${fyLabel}`, usd(f.net)]]) + (f.text ? `<div class="tt-sub" style="margin-top:6px">${esc(f.text)}</div>` : "")))
        .on("mousemove", (ev) => R.moveTip(ev)).on("mouseleave", () => R.hideTip())
        .on("click", () => openFac(f));
    });
    const groups = [["With an open finding", fac.filter((f) => f.finding)], ["Without an open finding", fac.filter((f) => !f.finding)]].filter((g) => g[1].length);
    listEl.innerHTML = groups.map(([name, list]) => `<div class="br-group"><div class="br-group-head">${esc(name)}</div><ol class="br-fac-list">${list.map((f) => `
      <li><button type="button" class="br-fac-item${f.finding ? " hot" : ""}" data-code="${esc(f.code)}"><span class="br-fac-rank">${f.rank}</span><span class="br-fac-body">
        <span class="br-fac-name">${esc(f.name)}<span class="br-fac-net">${esc(usd(f.net))}</span></span>
        <span class="br-fac-issue">${esc(f.text)}</span></span></button></li>`).join("")}</ol></div>`).join("");
    listEl.querySelectorAll("[data-code]").forEach((b) => { const f = fac.find((x) => x.code === b.dataset.code); b.addEventListener("click", () => openFac(f)); });
    R.bindAsk(sec("br-hospitals"), { kind: "Briefing · hospitals", title: "Seven hospitals", sub: `${flagged.length} with an open finding`,
      context: `Hospitals by ${fyLabel} net revenue: ${fac.map((f) => `${f.name} (${f.city}) ${usd(f.net)}${f.text ? `, ${f.text}` : ""}`).join("; ")}.`,
      prompts: ["Which hospital is furthest from the system's denial rate, and why?", "Compare the seven hospitals on net days in AR.", "Where would one more coder or CDI specialist return the most?"] });
  }
  function openFac(f) {
    if (f.finding) openFinding(f.finding);
    else openExplore({ cube: "denials", rows: ["category", "payer"], cols: "fiscal_year", measure: "denied", filters: { hospital: [f.name] } });
  }

  // --- (g) decisions for this week ------------------------------------------------------------------------------------------------
  function drawDecisions() {
    const host = stageOf("br-decisions"); const ds = model.decisions;
    if (!ds.length) { host.innerHTML = ""; return; }
    setText("br-decisions", `${ds.length === 3 ? "Three" : ds.length} decisions for this week, with ${usd(sum(ds, (f) => f.impact))} at stake.`,
      "The open findings with the highest severity and the largest dollar impact, each with its owner and next step.");
    const word = ds.length === 3 ? "three" : String(ds.length), bigD = ds.reduce((a, f) => (f.impact > a.impact ? f : a), ds[0]);
    setNote("br-decisions", `The ${word} decisions carry ${usd(sum(ds, (f) => f.impact))}. The largest is worth ${usd(bigD.impact)}, and its owner is ${bigD.owner}.`,
      [{ when: due(5, 0), owner: "CFO", text: `decide on each of the ${word}` },
        { when: due(3, 0), owner: "Revenue cycle leadership", text: "report progress in next week's briefing" }]);
    host.innerHTML = `<ol class="br-dec">${ds.map((f, i) => `
      <li class="br-dec-item" data-fid="${esc(f.id)}">
        <span class="br-dec-num">${i + 1}</span>
        <div class="br-dec-body">
          <div class="br-dec-action">${esc(f.action)}</div>
          <div class="br-dec-why">${esc(f.title)}</div>
          <div class="br-dec-btns">
            <button type="button" class="btn btn-ink" data-act="finding">Open the finding</button>
            <button type="button" class="btn" data-act="actions">Action center</button>
            <button type="button" class="btn" data-act="pipeline">Account pipeline</button>
          </div>
        </div>
        <div class="br-dec-meta"><span class="br-dec-amt">${esc(usd(f.impact))}</span><span class="br-dec-owner-l">Owner</span><span class="br-dec-owner">${esc(f.owner || "")}</span></div>
      </li>`).join("")}</ol>`;
    host.querySelectorAll(".br-dec-item").forEach((li) => {
      const f = ds.find((x) => x.id === li.dataset.fid);
      li.querySelector('[data-act="finding"]').addEventListener("click", () => openFinding(f));
      li.querySelector('[data-act="actions"]').addEventListener("click", openActions);
      li.querySelector('[data-act="pipeline"]').addEventListener("click", openPipeline);
      if (window.RCMFindings && window.RCMFindings.askCtx) R.bindAsk(li, window.RCMFindings.askCtx(f));
    });
    R.bindAsk(sec("br-decisions").querySelector(".br-side"), { kind: "Briefing · decisions", title: "Decisions for this week", sub: `${usd(sum(ds, (f) => f.impact))} at stake`,
      context: `Decisions for this week: ${ds.map((f, i) => `${i + 1}. ${f.action} (owner ${f.owner}; ${usd(f.impact)}; ${f.title})`).join(" ")}`,
      prompts: ["What happens if we wait a month on each of these decisions?", "Who needs to approve each decision, and by when?", "Draft a note to the owners with the next step for each."] });
  }

  // --- present mode -----------------------------------------------------------------------------------------------------------------
  function enterPresent() {
    const root = document.getElementById("brApp"); if (!root) return;
    presenting = true; step = 0;
    root.classList.add("br-presenting");
    document.documentElement.classList.add("br-lock");
    R.hideTip();
    const fs = document.documentElement.requestFullscreen;
    if (fs && !document.fullscreenElement) {
      document.documentElement.requestFullscreen().then(() => { fsOn = true; }).catch(() => { fsOn = false; });
    }
    bindKeys();
    showStep(0);
  }
  function exitPresent() {
    if (!presenting) return;
    presenting = false;
    const root = document.getElementById("brApp");
    if (root) {
      root.classList.remove("br-presenting"); root.querySelectorAll(".br-slide").forEach((s) => s.classList.remove("on"));
      const bar = root.querySelector(".br-present-bar"); if (bar && bar.parentNode !== root) root.appendChild(bar);
    }
    document.documentElement.classList.remove("br-lock");
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {});
    fsOn = false;
    redrawAll(false);
    const cur = document.getElementById(SLIDES[step]);
    if (cur) cur.scrollIntoView({ block: "start" });
  }
  function showStep(i) {
    if (!presenting) return;
    step = Math.max(0, Math.min(SLIDES.length - 1, i));
    const root = document.getElementById("brApp");
    root.querySelectorAll(".br-slide").forEach((s) => s.classList.toggle("on", s.id === SLIDES[step]));
    setScale();
    const bar = root.querySelector(".br-present-bar"), cur = document.getElementById(SLIDES[step]);
    if (bar && cur && bar.parentNode !== cur) cur.appendChild(bar);
    root.querySelector("[data-count]").textContent = `${step + 1} / ${SLIDES.length}`;
    R.hideTip();
    requestAnimationFrame(() => { const fn = drawers[SLIDES[step]]; if (fn) { try { fn(true); } catch (e) { console.error(e); } } fitSlide(); });
  }
  // the last guard against a slide taller than the screen: shrink its picture by the overflow
  function fitSlide() {
    const s = presenting && document.getElementById(SLIDES[step]);
    const stage = s && s.querySelector("[data-stage]");
    if (!stage) return;
    const over = stage.scrollHeight - stage.clientHeight;
    const svg = over > 1 && !stage.querySelector(".br-map-wrap") && stage.querySelector("svg");
    if (svg) { const h = parseFloat(svg.getAttribute("height")) || svg.clientHeight; svg.setAttribute("height", Math.max(Math.round(h * 0.7), Math.floor(h - over - 2))); }
  }
  // Present draws one 1600 x 900 frame and scales it to the window
  function setScale() {
    const root = document.getElementById("brApp");
    if (root) root.style.setProperty("--br-k", String(Math.min(window.innerWidth / 1600, window.innerHeight / 900)));
  }
  function bindKeys() {
    if (keysBound) return;
    keysBound = true;
    document.addEventListener("keydown", (ev) => {
      if (!presenting) return;
      if (["ArrowRight", "ArrowDown", "PageDown", " "].includes(ev.key)) { ev.preventDefault(); showStep(step + 1); }
      else if (["ArrowLeft", "ArrowUp", "PageUp"].includes(ev.key)) { ev.preventDefault(); showStep(step - 1); }
      else if (ev.key === "Home") { ev.preventDefault(); showStep(0); }
      else if (ev.key === "End") { ev.preventDefault(); showStep(SLIDES.length - 1); }
      else if (ev.key === "Escape") { ev.preventDefault(); exitPresent(); }
    });
    document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement && fsOn && presenting) exitPresent(); });
    window.addEventListener("hashchange", () => { if (presenting) exitPresent(); });
    window.addEventListener("resize", () => { if (presenting) setScale(); });
  }

  // --- render -------------------------------------------------------------------------------------------------------------------------
  function redrawAll(animate) {
    SLIDES.forEach((id) => { const fn = drawers[id]; if (fn) { try { fn(animate); } catch (e) { console.error(e); } } });
  }
  drawers["br-top"] = drawTop;
  drawers["br-money"] = drawMoney;
  drawers["br-cycle"] = drawCycle;
  drawers["br-warnings"] = drawWarnings;
  drawers["br-cash"] = drawCash;
  drawers["br-hospitals"] = drawHospitals;
  drawers["br-decisions"] = drawDecisions;

  // the at-risk number needs the work cube; it fills in (and counts up) once the cubes have loaded
  function fillRisk(animate) {
    const b = document.querySelector('#brApp [data-k="at_risk"]');
    const c = model.cube;
    if (!b || !c) return;
    b.querySelector(".br-num-delta").textContent = `${num(c.dueItems)} work items overdue or due in 7 days`;
    b.querySelector(".br-num-bench").textContent = `${usd(c.dueEV)} expected to be recovered if worked`;
    counter(b.querySelector("[data-v]"), c.dueAmt, "usd", animate, 0);
    R.bindAsk(b, { kind: "Briefing number", title: "At risk this week", sub: `${usd(c.dueAmt)} · ${num(c.dueItems)} work items`,
      context: `Work items overdue or due within 7 days: ${num(c.dueItems)} items, ${usd(c.dueAmt)} of balances, ${usd(c.dueEV)} expected value. Data as of ${D.meta.as_of}.`,
      prompts: ["Which work queues hold most of the dollars due this week?", "Which items are overdue, and who owns them?", "What is the expected value of clearing the overdue items first?"] });
  }

  function render() {
    const root = document.getElementById("brApp");
    if (!root || typeof d3 === "undefined") return;
    const my = ++token;
    const animate = !played;
    played = true;
    if (!model) model = syncModel();
    if (!root.firstElementChild) skeleton(root);
    if (presenting) { showStep(step); return; }
    drawTop(animate);
    drawWarnings(animate);
    drawCash(animate);
    drawDecisions();
    const finish = (a) => { ["br-money", "br-cycle", "br-hospitals"].forEach((id) => { try { drawers[id](a); } catch (e) { console.error(e); } }); };
    if (model.cube) { finish(animate); return; }
    R.loadExplore().then((E) => {
      if (!model.cube) model.cube = cubeModel(E);
      if (my !== token || presenting) return;
      fillRisk(animate);
      finish(animate);
    }).catch((e) => {
      console.warn("Briefing: the Explore cubes did not load", e);
      ["br-money", "br-cycle"].forEach((id) => { const h = stageOf(id); if (h) h.innerHTML = `<p class="br-sub">The detailed data did not load. Reload the page to try again.</p>`; });
      try { drawHospitals(false); } catch (err) { console.error(err); }
    });
  }
  R.onRender("briefing", render);
})();
