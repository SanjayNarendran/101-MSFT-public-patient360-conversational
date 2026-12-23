/* Overview: the platform in six pieces, what revenue cycle management is, the journey with this system's numbers, who
   uses it, where it hurts, predicting instead of reporting, the data and the Fabric architecture. */
(function () {
  "use strict";
  const R = () => window.RCM;

  const ROLE_ROWS = [
    ["Chief financial officer", "Is booked revenue turning into cash? Are reserves right? What will payer and policy changes cost?",
      [["Briefing", "briefing"], ["Revenue to cash", "ins-revenue"], ["Receivables", "ins-ar"], ["Cash forecast", "int-cash"]]],
    ["VP revenue cycle", "Which KPIs moved, why, and which team owns the fix? Is the work getting done?",
      [["Briefing", "briefing"], ["Insights findings", "insights"], ["Work queues", "ops-queues"], ["Team capacity", "ops-capacity"]]],
    ["Patient access director", "Is every visit cleared before it happens: coverage, authorization, estimate, deposit?",
      [["Authorizations", "ops-auth"], ["Registration and authorization", "ins-access"]]],
    ["HIM, coding and CDI leaders", "Is DNFB under control? Is documentation specific enough for the right DRG?",
      [["DNFB board", "ops-dnfb"], ["Charge integrity", "int-integrity"], ["Coding backlog forecast", "int-backlog"]]],
    ["Business office and denials", "Which denials and claims to work today, by deadline and value? Which payers changed behavior?",
      [["Today's work", "ops-today"], ["Denials and appeals", "ops-denials"], ["Early warnings", "int-warnings"], ["Denial prevention", "int-prevent"]]],
    ["Managed care and contracting", "Is each payer paying the contract? How do payers compare on denials and speed?",
      [["Underpayments", "int-underpay"], ["Payer scorecard", "ins-payers"]]],
    ["Front-line work queue staff", "What should I work next, and what is the next step?", [["Today's work", "ops-today"], ["Work queues", "ops-queues"]]],
    ["IT and analytics", "One definition per KPI, lineage, freshness, model monitoring",
      [["Model registry", "int-models"], ["Where the data comes from", "ov-data"], ["How it runs on Fabric", "ov-fabric"]]],
  ];
  const PAIN_LEAD = ["10.63%", "US hospitals reported a 10.63% initial denial rate in the first half of 2026. Final denial write-offs held at 3.07% of net revenue.", "Kodiak, Unyielding denials, 2026"];
  const PAIN_GROUPS = [
    ["Denials and what they cost", [
      ["$48.4B", "Revenue lost to final denials and bad debt in 2025, up 25% across about 2,300 hospitals.", "Kodiak via Business Wire, March 2026"],
      ["$57.23", "Average cost to fight one denial; $80.16 for Medicare Advantage claims.", "Premier survey, 2025"],
      ["4.54%", "Medicare Advantage inpatient final denials as a share of net revenue, against 1.24% for traditional Medicare.", "Kodiak, first half 2026"],
      ["78%", "Of providers say payer policies change more often; 75% say denials are rising.", "Experian, State of Claims 2026"]]],
    ["Prior authorization and patient balances", [
      ["40", "Prior authorizations per physician per week, about 13 hours of physician and staff time.", "AMA survey, 2025"],
      ["42.4%", "Of what patients owed was collected in 2025, down from 45.1%.", "Kodiak, March 2026"]]],
    ["Analytics and data", [
      ["66%", "Of providers say their revenue cycle analytics fall short for CFO-level predictability.", "Black Book, 2026"],
      ["38%", "Of revenue cycle leaders lack real-time data on payer performance.", "Adonis survey via Fierce Healthcare, 2026"],
      ["9%", "Of providers use AI for claims; 63% say they are not proactive about revenue risk.", "Experian 2026; HFMA and Becker's survey"]]],
  ];
  const WEB = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.25"/><path d="M3.75 12h16.5"/><path d="M12 3.75c2.4 2.3 3.6 5 3.6 8.25s-1.2 5.95-3.6 8.25c-2.4-2.3-3.6-5-3.6-8.25s1.2-5.95 3.6-8.25z"/></svg>';
  const fic = (n) => (R().ic ? R().ic(n, "ovf-fic") : "");

  function pieces() {
    const D = R().DATA, c = D.meta.counts, esc = R().esc;
    const queues = (D.work && D.work.queues) || [];
    const openN = queues.reduce((s, q) => s + (q.items || 0), 0), openAmt = queues.reduce((s, q) => s + (q.amount || 0), 0);
    const fc = (((D.models || {}).cash || {}).forecast || []).slice(0, 13);
    const cash = fc.length ? d3.sum(fc, (r) => r.p50) : null;
    let nRep = null, acts = [];
    try { nRep = window.RCMReports ? window.RCMReports.list().length : null; } catch (e) { nRep = null; }
    try { acts = window.RCMActions ? window.RCMActions.list() : []; } catch (e) { acts = []; }
    const actEv = acts.reduce((s, a) => s + (a.expected || 0), 0);
    const tic = D.meta.tic || {};
    const nTerms = window.RCMGlossary && Array.isArray(window.RCMGlossary.terms) ? window.RCMGlossary.terms.length : 0;
    const eb = document.getElementById("ovEyebrow");
    if (eb) eb.textContent = `${D.meta.system} · seven hospitals · synthetic data through ${R().date(D.meta.as_of)}`;
    const num = (v) => (v == null ? "—" : R().num(v)), usd1 = (v) => (v == null ? "—" : R().usd(v, 1));
    // the same three decisions the Briefing leads with
    const dec = (D.findings || []).filter((f) => f.impact > 0 && f.action).sort((a, b) => b.severity - a.severity || b.impact - a.impact).slice(0, 3);
    const decAmt = dec.reduce((s, f) => s + f.impact, 0);
    const cell = (v, ic, t, d, n, cap, cls) => `<a class="ovf-cell ${cls || ""}" href="#${v}">
        ${ic}<span class="ovf-name">${esc(t)}</span><span class="ovf-tag">${esc(d)}</span>
        <span class="ovf-num"><b>${esc(n)}</b> ${esc(cap)}</span>
      </a>`;
    const bar = (ic, t, d, cls) => `<div class="ovf-bar ${cls}">${fic(ic)}<span class="ovf-bar-text"><span class="ovf-name">${esc(t)}</span><span class="ovf-tag">${esc(d)}</span></span></div>`;
    const src = [
      [fic("table"), "Epic Clarity-style records", `${num(c.patients_epic)} synthetic patients with billable encounters`, "Stage 1"],
      [fic("midcycle"), "Clinical documents", `${num(c.documents)} synthetic notes and reports linked to visits`, "Stage 2"],
      [fic("claims"), "Revenue cycle simulation", `${num(c.accounts)} accounts and ${num(c.claims)} claims`, "Python"],
      [`<span class="ovf-web">${WEB}</span>`, "Public CMS data", `Optional cost reports and DRG weights${tic.issuers ? `; denial rates for ${num(tic.issuers)} issuers` : ""}`, "Download"],
    ];
    const el = document.getElementById("ovPieces");
    el.innerHTML = `<div class="ovf">
      <figure class="ovf-fig" aria-label="Revenue Cycle Briefing, Insights, Operations, Operational Intelligence, Reports, Explore and Ask Copilot, built from four sources">
        <div class="ovf-frame">
          <a class="ovf-brand" href="#briefing"><span class="ovf-mark" aria-hidden="true"></span><span class="ovf-brand-name">Revenue Cycle Briefing</span></a>
          <p class="ovf-lead">The leaders' one page, built on everything in this frame${dec.length ? `, with <b>${esc(usd1(decAmt))}</b> at stake in this week's ${dec.length === 3 ? "three" : esc(num(dec.length))} decisions` : ""}. It also plays as a presentation. <a href="#briefing">Open the Briefing</a></p>
          <div class="ovf-row ovf-row-3" role="group" aria-label="Insights, Operations and Operational Intelligence">
            ${cell("insights", fic("insights"), "Insights", "What happened and why, where things stand today, and the forecasts and early warnings for the next 13 weeks", usd1(cash), "cash expected in the next 13 weeks")}
            ${cell("operations", fic("pipeline"), "Operations", "Where every open account sits along the cycle today, and the actions the agent prepared for a person to approve", acts.length ? usd1(actEv) : "—", "expected recovery from the actions the agent prepared")}
            ${cell("oi", fic("operations"), "Operational Intelligence", "The work for each team today, ranked by expected value, with the work at each stage and the queues and teams", num(openN), `open work items worth ${usd1(openAmt)}`)}
          </div>
          <div class="ovf-row ovf-row-3" role="group" aria-label="Three ways into the same data">
            ${cell("reports", fic("reports"), "Reports", "Paginated documents to print or send, as PDF and Excel", num(nRep), "standard reports", "is-small")}
            ${cell("explore", fic("explore"), "Explore", "Pivot any measure, then drill to the account", num(c.accounts), "accounts to drill into", "is-small")}
            ${cell("ask", fic("ask"), "Ask Copilot", "Questions answered with the app's own charts", num(c.chart_linked), "accounts linked to Epic charts", "is-small")}
          </div>
          <div class="ovf-plat">
            <span class="ovf-plat-label">${fic("pipeline")}<span>Local or Microsoft Fabric</span></span>
            ${bar("measures", "Dashboard and DuckDB", "A generated snapshot and a read-only database for account detail and chat", "is-sem")}
            ${bar("chart", "OneLake and local files", "Local build inputs correspond to the Bronze Delta tables in OneLake", "is-lake")}
          </div>
        </div>
        <div class="ovf-flow" aria-hidden="true">${src.map(([, , , via]) => `<span class="ovf-arrow"><i></i><span class="ovf-via">${esc(via)}</span></span>`).join("")}</div>
        <ul class="ovf-src" aria-label="Sources">${src.map(([ic, t, d, via]) => `<li class="ovf-source"><span class="ovf-sic">${ic}</span><span class="ovf-name">${esc(t)}</span><span class="ovf-tag">${esc(d)}</span><span class="ovf-via-sr">${esc(via)}</span></li>`).join("")}</ul>
      </figure>
      <p class="ovp-note"><span>Hospital finance guide and glossary, at the end of this page</span><a href="#ov-gl-stay">Follow a hospital stay</a><a href="#ov-gl-read">How to read this app</a><a href="#ov-gl-terms">${nTerms ? `Search ${R().num(nTerms)} terms` : "Search the glossary"}</a></p>
    </div>`;
    // the counts in "What the platform does"
    document.querySelectorAll("#ov-pillars [data-ov]").forEach((s) => {
      const v = s.dataset.ov === "queues" ? queues.length : nRep;
      if (v) s.textContent = R().num(v);
    });
  }

  function roles() {
    document.getElementById("ovRoles").innerHTML = ROLE_ROWS.map(([r, q, links]) =>
      `<tr><td>${R().esc(r)}</td><td>${R().esc(q)}</td><td class="ov-starts">${links.map(([t, a]) => `<a href="#${a}">${R().esc(t)}</a>`).join("")}</td></tr>`).join("");
  }

  function pain() {
    const item = ([n, t, s]) => `<div class="pain-item"><div class="pain-num">${R().esc(n)}</div><div class="pain-text">${R().esc(t)}<span class="pain-src">${R().esc(s)}</span></div></div>`;
    document.getElementById("ovPain").innerHTML = `<div class="ov-pain-lead">${item(PAIN_LEAD)}</div>
      <h3 class="ov-h3">More benchmarks and surveys</h3>
      ${PAIN_GROUPS.map(([g, rows]) => `<h4 class="ov-pgroup">${R().esc(g)}</h4><div class="pain-ledger">${rows.map(item).join("")}</div>`).join("")}`;
  }



  function dataTable() {
    const D = R().DATA, c = D.meta.counts, pub = D.meta.public || {};
    const rows = [
      ["Epic Clarity-style tables (synthetic)", `${R().num(c.patients_epic)} patients with billable visits, diagnoses, orders and results at seven hospitals`, "The chart-linked accounts and their clinical evidence"],
      ["Clinical documents and PACS", `${R().num(c.documents)} notes and reports (radiology, pathology, progress notes, scanned PDFs) and the imaging index`, "Charge capture checks and documentation evidence"],
      ["Synthea Coherent payers (CC BY 4.0)", pub.synthea_payers ? "Payers matched to the synthetic visits" : "Not downloaded; simulated assignments used", "Payer of each chart-linked account"],
      ["CMS FY2026 IPPS Table 5", pub.table5 ? "MS-DRG relative weights and mean length of stay (downloaded)" : "Not downloaded; approximate weights used", "Inpatient expected payment and case mix index"],
      ["CMS Medicare Inpatient by Provider and Service, 2024", pub.mup_inpatient_ma ? "Massachusetts discharges, charges and payments by DRG (downloaded)" : "Not downloaded", "Charge-to-payment benchmark by DRG"],
      ["CMS Hospital Provider Cost Report, 2024", pub.cost_report_ma ? "Massachusetts acute hospitals: net revenue, receivables, bad debt, charity (downloaded)" : "Not downloaded", "Peer benchmarks for AR days, bad debt and charity"],
      ["CMS Transparency in Coverage PUF, 2025 data", pub.tic_puf ? `Marketplace claims denied in network: ${R().pct(D.meta.tic && D.meta.tic.in_network_denial_rate)} across ${D.meta.tic ? D.meta.tic.issuers : "—"} issuers` : "Not downloaded", "Commercial denial benchmark"],
      ["Simulated revenue cycle", `${R().num(c.accounts)} accounts, ${R().num(c.claims)} claims, ${R().num(c.denials)} denials, payments, work queues and scheduled visits, written as Epic Clarity-style tables`, "Every KPI, list and model in the app"],
    ];
    document.getElementById("ovData").innerHTML = rows.map((r) => `<tr><td><b>${R().esc(r[0])}</b></td><td>${R().esc(r[1])}</td><td>${R().esc(r[2])}</td></tr>`).join("");
  }

  // Fig 2: the journey, with this year's result under each step
  function journey() {
    const el = document.getElementById("ovJourney");
    const D = R().DATA, k = Object.fromEntries(D.kpis.map((x) => [x.id, x])), fy0 = D.meta.fy_start;
    const fm = (D.fac_month || []).filter((r) => r.month >= fy0);
    const edElig = fm.length ? d3.mean(fm, (r) => r.ed_elig_verified) : null;
    const authRows = ((D.access || {}).auth_monthly || []).filter((r) => r.month >= fy0);
    const authMiss = authRows.length ? d3.sum(authRows, (r) => r.missing * r.n) / d3.sum(authRows, (r) => r.n) : null;
    const late = ((D.mid || {}).late || []);
    const lateRate = late.length ? d3.mean(late, (r) => r.late_charge_rate) : null;
    const payers = D.payers || [];
    const dtp = payers.length ? d3.median(payers, (p) => p.days_to_pay) : null;
    const v = (id) => (k[id] ? k[id].value : null);
    const steps = [
      { band: 0, name: "Schedule and pre-register", kpi: `${R().pct(d3.mean(((D.access || {}).estimates || []), (r) => r.estimate_rate), 0)} given an estimate`, pred: false },
      { band: 0, name: "Verify eligibility", kpi: `${R().pct(edElig, 0)} of ED visits verified`, pred: true },
      { band: 0, name: "Authorize", kpi: `${R().pct(authMiss, 1)} missing authorization`, pred: true },
      { band: 1, name: "Care and documentation", kpi: `${R().num(D.meta.counts.documents)} notes and reports in the collection`, pred: false },
      { band: 1, name: "Capture charges", kpi: `${R().pct(lateRate, 1)} late charges`, pred: true },
      { band: 1, name: "Code and CDI", kpi: `Case mix ${v("cmi") != null ? v("cmi").toFixed(2) : "—"}`, pred: true },
      { band: 2, name: "Bill and scrub", kpi: `${R().pct(v("clean_claim"), 0)} clean claims`, pred: true },
      { band: 2, name: "Payer adjudicates", kpi: `${R().pct(v("denial_rate"), 1)} denied first time`, pred: true },
      { band: 2, name: "Post payment", kpi: `${dtp != null ? dtp.toFixed(0) : "—"} days median to pay`, pred: true },
      { band: 2, name: "Denials and appeals", kpi: `${R().pct(v("denial_wo"), 1)} of revenue written off`, pred: true },
      { band: 2, name: "Patient balance", kpi: `${R().pct(v("bad_debt"), 1)} bad debt`, pred: true },
      { band: 2, name: "Close and report", kpi: `${v("ar_days") != null ? v("ar_days").toFixed(1) : "—"} net days in AR`, pred: false },
    ];
    const bands = ["Patient access", "Care and coding", "Billing and payment"];
    const W = Math.max(720, el.clientWidth || 1100);
    const cols = W >= 1050 ? 12 : 6, rows = 12 / cols;
    const cw = W / cols, rowH = 170, top = 34, H = top + rows * rowH;
    el.innerHTML = "";
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H).attr("font-family", "var(--font)");
    const css = R().css;
    // the one key, above the steps
    svg.append("circle").attr("cx", 10).attr("cy", 11).attr("r", 5).attr("fill", css("--accent"));
    svg.append("text").attr("x", 22).attr("y", 15.5).attr("fill", css("--text-2")).attr("font-size", 13).text("The platform predicts a problem at this step before it happens");
    steps.forEach((s, i) => {
      const r = Math.floor(i / cols), c = i % cols;
      const x = c * cw + cw / 2, y0 = top + r * rowH, y = y0 + 62;
      // the band heading where the band starts in this row
      if (i === 0 || steps[i - 1].band !== s.band || c === 0) {
        const span = steps.slice(i).findIndex((t, j) => t.band !== s.band || (c + j) >= cols);
        const n = span === -1 ? Math.min(cols - c, steps.length - i) : span;
        svg.append("line").attr("x1", c * cw + 6).attr("x2", (c + n) * cw - 6).attr("y1", y0 + 26).attr("y2", y0 + 26).attr("stroke", css("--border-strong")).attr("stroke-width", 1.5);
        svg.append("text").attr("x", c * cw + 6).attr("y", y0 + 18).attr("fill", css("--accent-strong")).attr("font-size", 14).attr("font-weight", 600).text(bands[s.band]);
      }
      if (c < cols - 1 && i < steps.length - 1) {
        svg.append("line").attr("x1", x + 17).attr("x2", x + cw - 17).attr("y1", y - 4).attr("y2", y - 4).attr("stroke", css("--border-strong"));
      }
      svg.append("text").attr("x", x).attr("y", y).attr("text-anchor", "middle").attr("fill", css("--text")).attr("font-family", "var(--font-mono)").attr("font-size", 13).attr("font-weight", 500).text(String(i + 1).padStart(2, "0"));
      if (s.pred) svg.append("circle").attr("cx", x + 19).attr("cy", y - 14).attr("r", 4.5).attr("fill", css("--accent"));
      const name = svg.append("text").attr("x", x).attr("y", y + 26).attr("text-anchor", "middle").attr("fill", css("--text")).attr("font-size", 13.5).attr("font-weight", 500);
      wrap(name, s.name, cw - 12, x, 16);
      const kpi = svg.append("text").attr("x", x).attr("y", y + 66).attr("text-anchor", "middle").attr("fill", css("--text-2")).attr("font-size", 13);
      wrap(kpi, s.kpi, cw - 14, x, 16);
    });
  }
  function wrap(t, text, width, x, lh) {
    const words = String(text).split(" ");
    let line = [], tspan = t.append("tspan").attr("x", x).attr("dy", 0), n = 0;
    words.forEach((w) => {
      line.push(w);
      tspan.text(line.join(" "));
      if (tspan.node().getComputedTextLength() > width && line.length > 1) {
        line.pop(); tspan.text(line.join(" ")); line = [w]; n += 1;
        tspan = t.append("tspan").attr("x", x).attr("dy", lh).text(w);
      }
    });
  }

  // Fig 1: when each method would have shown the UHC MA change
  function predict() {
    const D = R().DATA, drift = (D.models || {}).drift || {};
    const s = (drift.series || []).find((x) => x.slice === "payer" && /UHC MA/.test(x.label) && x.category === "Level of care") || (drift.series || [])[0];
    const a = (drift.alerts || []).find((x) => s && x.label === s.label && x.category === s.category);
    const el = document.getElementById("ovPredict");
    if (!s || !a) { el.innerHTML = `<p class="fig-note">No payer shift was detected in this build.</p>`; return; }
    const pts = s.weeks.map((w, i) => ({ x: w, y: s.rate[i] }));
    // first week of a sustained rise: the three-week average is at least three times the old rate
    const start = pts.find((p, i) => i >= 2 && p.x < a.first_detected && d3.mean(pts.slice(i, i + 3), (q) => q.y) > 3 * Math.max(s.baseline, 0.002)
      && pts.slice(i, i + 3).every((q) => q.y > 1.5 * s.baseline));
    const last = pts[pts.length - 1];
    document.getElementById("ovPredictTitle").textContent = `Weekly checks flagged the rise in inpatient denials ${a.lead_days} days before the monthly report`;
    document.getElementById("ovPredictSub").textContent = `Share of ${s.label} claims denied for ${s.category.toLowerCase()}, by week of remittance. The rate averaged ${R().pct(a.baseline_rate)} before the change and ${R().pct(a.recent_rate)} after it, ${R().pct(last.y)} in the week of ${R().dateShort(last.x)}. ${R().usd(a.excess_denied)} more was denied than the old rate would have produced.`;
    window.RCMCharts.render(el, {
      kind: "line", fmt: "pct", height: 250, series: [{ name: "Weekly denial rate", points: pts }],
      ref: { y: s.baseline, label: `Rate before the change ${R().pct(s.baseline)}` },
      markers: [start ? { x: start.x, label: "Rate starts rising" } : null, { x: a.first_detected, label: `Alert ${R().dateShort(a.first_detected)}` }, { x: a.monthly_report_date, label: `Monthly report ${R().dateShort(a.monthly_report_date)}` }].filter(Boolean),
    });
    R().bindAsk(el.closest(".fig"), {
      kind: "Early warning", title: `${s.label}: ${s.category}`, sub: `Detected ${R().date(a.first_detected)}, ${a.lead_days} days before the monthly report`,
      context: `Early warning: ${s.label}, ${s.category} denials rose from ${R().pct(a.baseline_rate)} to ${R().pct(a.recent_rate)}; detected ${a.first_detected}; monthly report ${a.monthly_report_date}; excess denied ${R().usd(a.excess_denied)}.`,
      prompts: ["Which claims are affected and which are still open?", "What should we send the payer, and who should own the escalation?", "How does the weekly test decide a change is real?"],
    });
  }

  // How much earlier the platform sees a problem than a monthly report, one bar per kind of problem
  function lead() {
    const el = document.getElementById("ovLead");
    if (!el) return;
    const D = R().DATA || {}, M = D.models || {}, drift = M.drift || {};
    const leads = (drift.alerts || []).map((a) => a.lead_days).filter((v) => v != null);
    const avgLead = leads.length ? Math.round(leads.reduce((t, v) => t + v, 0) / leads.length) : null;
    const lo = leads.length ? Math.min(...leads) : null, hi = leads.length ? Math.max(...leads) : null;
    const cashWeeks = ((M.cash || {}).forecast || []).length || 13;
    const MAX = 120;
    const rows = [
      { name: "A payer starts denying a category of claims", report: "mid-month after the first full month of the change", here: "when the weekly test fires",
        days: avgLead, range: lo != null && hi > lo ? [lo, hi] : null, value: avgLead != null ? `${avgLead} days` : "Weeks",
        unit: lo != null ? `earlier, ${lo} to ${hi} measured` : "earlier", hot: true },
      { name: "A claim will be denied", report: "after the 835 arrives, two to six weeks after submission", here: "before submission, with the fix",
        days: 14, range: [14, 42], value: "14 to 42 days", unit: "earlier, in time to fix it" },
      { name: "Cash will dip", report: "when the dip happens", here: `up to ${cashWeeks} weeks ahead, with a P10 to P90 range`,
        days: cashWeeks * 7, value: `${cashWeeks} weeks`, unit: "earlier" },
      { name: "Charges stop posting for a service", report: "at an audit, if ever", here: "within days, from signed reports with no charge",
        days: MAX, open: true, value: "Months", unit: "earlier, or found at all" },
      { name: "Unbilled dollars will breach target", report: "at month-end close", here: "six weeks ahead, with the coders that prevent it",
        days: 42, value: "6 weeks", unit: "earlier" },
      { name: "A patient balance will go to bad debt", report: "at day 120", here: "at the first statement, with a plan or assistance offered",
        days: 120, value: "120 days", unit: "earlier" },
    ];
    const esc = R().esc || ((t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])));
    const w = (d) => `${Math.max(1.5, Math.min(100, (100 * d) / MAX)).toFixed(2)}%`;
    const ticks = [0, 30, 60, 90, 120];
    el.innerHTML = rows.map((r, i) => `<li class="ovl-row">
        <div class="ovl-l"><span class="ovl-n">${i + 1}</span><div><div class="ovl-name">${esc(r.name)}</div>
          <div class="ovl-how"><span>Report</span> ${esc(r.report)} <span class="ovl-sep">·</span> <span>Platform</span> ${esc(r.here)}</div></div></div>
        <div class="ovl-track" aria-hidden="true">${ticks.map((t) => `<i class="ovl-grid" style="left:${(100 * t) / MAX}%"></i>`).join("")}
          ${r.range ? `<b class="ovl-bar ovl-range" style="width:${w(r.range[1])}"></b>` : ""}
          <b class="ovl-bar${r.open ? " ovl-open" : ""}" style="width:${w(r.days || 0)}"></b></div>
        <div class="ovl-v"><div class="ovl-val">${esc(r.value)}</div><div class="ovl-unit">${esc(r.unit)}</div></div>
      </li>`).join("") +
      `<li class="ovl-axis" aria-hidden="true"><div></div><div class="ovl-ticks">${ticks.map((t) => `<span style="left:${(100 * t) / MAX}%">${t === MAX ? `${t} days` : t}</span>`).join("")}</div><div></div></li>`;
    const note = document.getElementById("ovLeadNote");
    if (note) note.textContent = leads.length
      ? `The first row is measured in this build: the weekly test fired on ${leads.length} denial changes ${lo} to ${hi} days before the monthly denial report would have shown them. The other rows compare when each method shows the problem.`
      : "Each row compares when a monthly report and this platform show the problem.";
    R().bindAsk(el, {
      kind: "Overview", title: "How much earlier the platform sees a problem", sub: "Days of warning over a monthly report",
      context: rows.map((r) => `${r.name}: monthly report ${r.report}; platform ${r.here}; ${r.value} ${r.unit}`).join(". "),
      prompts: ["Which of these early warnings is open right now, and what is it worth?", "How does the weekly denial test decide a change is real?", "What would a 13-week cash forecast have shown last quarter?"],
    });
  }

  // Fig 3: architecture
  function arch() {
    const el = document.getElementById("ovArch");
    const css = R().css;
    const W = Math.max(760, el.clientWidth || 1100), H = 420;
    el.innerHTML = "";
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("height", H).attr("font-family", "var(--font)");
    const colW = W / 5;
    const cols = [
      { title: "Sources", items: ["Epic Clarity and Caboodle", "Claims and remittances (837, 835, 277CA)", "Payer portals and policies", "Contracts and fee schedules", "Notes, reports and PACS", "Public CMS benchmarks"] },
      { title: "OneLake", items: ["Bronze: Epic-style tables in Delta", "Silver: accounts, claims, remittances, denials", "Gold: star schema and MAP Key measures"] },
      { title: "Fabric workloads", items: ["Semantic model (Direct Lake)", "Data Science models, scored with PREDICT", "Real-Time Intelligence and Activator", "Fabric data agent"] },
      { title: "Where the work happens", items: ["This app (Fabric app, Rayfin)", "GitHub Copilot over the same data", "Power BI and Excel for finance", "Teams and Power Automate tasks"] },
      { title: "People", items: ["Finance", "Revenue cycle leaders", "Patient access", "HIM and CDI", "Business office", "Managed care"] },
    ];
    const boxH = 46, gap = 8;
    const pos = [];
    cols.forEach((c, i) => {
      const x = i * colW + 8, w = colW - 30;
      svg.append("text").attr("x", x).attr("y", 18).attr("fill", css("--accent-strong")).attr("font-size", 14).attr("font-weight", 600).text(c.title);
      const total = c.items.length * boxH + (c.items.length - 1) * gap;
      const y0 = 34 + (H - 34 - total) / 2;
      pos.push({ x, w, y0, total });
      c.items.forEach((it, j) => {
        const y = y0 + j * (boxH + gap);
        svg.append("rect").attr("x", x).attr("y", y).attr("width", w).attr("height", boxH).attr("rx", 3)
          .attr("fill", i === 1 ? css("--surface-2") : css("--bg")).attr("stroke", i === 1 || i === 2 ? css("--text-2") : css("--border-strong"));
        const t = svg.append("text").attr("x", x + 10).attr("y", y + 19).attr("fill", css("--text")).attr("font-size", 12.5);
        wrap(t, it, w - 18, x + 10, 15);
        if (t.selectAll("tspan").size() === 1) t.attr("y", y + 27);
      });
    });
    for (let i = 0; i < cols.length - 1; i++) {
      const a = pos[i], b = pos[i + 1];
      const y = H / 2 + 14;
      svg.append("line").attr("x1", a.x + a.w + 3).attr("x2", b.x - 4).attr("y1", y).attr("y2", y).attr("stroke", css("--text-2")).attr("stroke-width", 1.4);
      svg.append("path").attr("d", `M${b.x - 4},${y} l-6,-4 l0,8 z`).attr("fill", css("--text-2"));
    }
  }

  let once = false;
  R().onRender("overview", () => {
    pieces();
    if (!once) { roles(); pain(); dataTable(); once = true; }
    journey();
    predict();
    lead();
    arch();
  });
})();
