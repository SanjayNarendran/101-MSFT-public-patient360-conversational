/* Present deck for the Briefing (#briefing): fourteen slides on a fixed 1600 x 900 stage, scaled to fit the screen.
   The opening numbers, ten ranked findings (the top three are the Briefing's three decisions), one slide per finding with
   its chart, takeaway, action plan and dated next steps, the decisions for this week and where to go next.
   window.RCMDeck = { open(), close() }. Every number comes from RCM_DATA, the Explore cubes or the action center. */
(function () {
  "use strict";
  const R = window.RCM;
  if (!R) return;
  const D = R.DATA;
  const { esc, usd, pct, num } = R;
  const W = 1600, H = 900;

  let root = null, stage = null, cur = 0, slides = [], fsOn = false, keysBound = false, saved = null, cube = null, themeObs = null;
  const reduce = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const kpi = (id) => (D.kpis || []).find((k) => k.id === id);
  const sum = (arr, f) => arr.reduce((s, x) => s + (Number(f ? f(x) : x) || 0), 0);
  const fyLabel = D.meta.fy || "FY2026";

  // --- dates, counted from the data's as-of date ----------------------------------------------------------------------
  const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const asOf = R.parseDate(D.meta.as_of);
  function day(n) {
    const d = new Date(asOf.getFullYear(), asOf.getMonth(), asOf.getDate() + n);
    while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() + 1);
    return `${DOW[d.getDay()]} ${d.getDate()} ${MON[d.getMonth()]}`;
  }

  // --- the ten findings ---------------------------------------------------------------------------------------------
  // Top three: the Briefing's "Three decisions for this week" (same filter and order as briefing.js).
  function topThree() {
    return (D.findings || []).filter((f) => f.impact > 0 && f.action).sort((a, b) => b.severity - a.severity || b.impact - a.impact).slice(0, 3);
  }
  // Findings that describe the same problem; the deck keeps the higher-ranked one so the ten spread across the cycle.
  const THEME = { "upcoming-auth": "humana-imaging-auth", "denial-prevention": "preventable-denials", "cash-forecast": "ar-benchmark" };
  const STAGE = { "humana-imaging-auth": "Front end", "western-ed-eligibility": "Front end", "upcoming-auth": "Front end",
    "cmc-coding-backlog": "Middle", "cns-missing-charges": "Middle", "cardiology-ncci": "Middle", "cdi-gap": "Middle",
    "uhcma-level-of-care": "Back end", "cigna-underpayments": "Back end", "anthem-slow-pay": "Back end", "preventable-denials": "Back end",
    "denial-prevention": "Back end", "patient-propensity": "Back end", "ma-vs-tm": "Back end", "cash-forecast": "Finance", "ar-benchmark": "Finance" };
  function pickTen() {
    const top = topThree();
    const taken = new Set(top.map((f) => THEME[f.id] || f.id));
    const rest = (D.findings || []).filter((f) => !top.includes(f) && f.action && f.impact > 0)
      .sort((a, b) => b.severity - a.severity || b.impact - a.impact);
    const out = top.slice();
    for (const f of rest) {
      if (out.length >= 10) break;
      const t = THEME[f.id] || f.id;
      if (taken.has(t)) continue;
      taken.add(t); out.push(f);
    }
    for (const f of rest) { if (out.length >= 10) break; if (!out.includes(f)) out.push(f); }
    return out;
  }

  // --- what each finding means and what to do -------------------------------------------------------------------------
  const mv = (f, i) => ((f.metrics || [])[i] || {}).value || "";
  const T = {
    "cmc-coding-backlog": (f) => ({
      take: `${mv(f, 0)} of inpatient care at Contoso Medical Center is waiting for coding and cannot be billed, ${usd(f.impact)} more than before the vacancies. With no change it reaches ${mv(f, 1)} in six weeks; two contract coders bring it down to ${mv(f, 2)}.`,
      plan: [["Approve two contract inpatient coders for eight weeks.", "CFO and HIM director", `by ${day(2)}`],
        ["Sort the DNFB worklist by expected payment and code the highest-dollar accounts first.", "HIM coding", `from ${day(5)}`],
        ["Report CMC's DNFB dollars and days every Monday until they are back at the benchmark.", "Revenue cycle leadership", "weekly"]],
      next: [[day(2), "CFO", "sign the contract coder agreement"], [day(5), "HIM director", "contract coders start on the highest-dollar accounts"], [day(12), "HIM coding", "first weekly DNFB report against the six-week forecast"]],
      decision: "Approve two contract inpatient coders for eight weeks.", acts: null }),
    "uhcma-level-of-care": (f) => ({
      take: `${mv(f, 0)} of inpatient payments has been denied as observation-level care since the change. Medicare Advantage plans must follow the two-midnight rule, so stays that meet it can be defended on appeal and protected before billing.`,
      plan: [["Route one- and two-midnight UHC MA stays to pre-bill utilization review.", "Utilization review", `from ${day(2)}`],
        ["Appeal the denied stays with two-midnight documentation and ask for peer-to-peer reviews inside the payer's window.", "Denials team and physician advisors", `by ${day(9)}`],
        ["Take the denial trend and the contract terms to the UHC joint operating committee.", "Managed care", `by ${day(14)}`]],
      next: [[day(2), "UR director", "pre-bill review starts for UHC MA stays"], [day(5), "Managed care", "escalation letter to the UHC provider representative"], [day(14), "Managed care", "JOC agenda with the denial trend and contract terms"]],
      decision: "Approve pre-bill review of UHC MA stays and the payer escalation.", acts: { types: ["appeal", "escalate"], re: /united|uhc/i } }),
    "cns-missing-charges": (f) => ({
      take: `${mv(f, 0)} CT and MRI studies were read and never billed, ${mv(f, 1)} of expected payment. Every week of delay moves the oldest of them closer to the payers' timely filing limits.`,
      plan: [["Restore the CT and MRI technical charge mapping in the charge description master (CDM).", "Revenue integrity and radiology", `by ${day(2)}`],
        ["Post the missing charges as late charges, oldest service dates first.", "Revenue integrity", `by ${day(9)}`],
        ["Reconcile signed reports against technical charges every day.", "Revenue integrity", `from ${day(12)}`]],
      next: [[day(2), "Revenue integrity", "CDM mapping fixed and tested"], [day(5), "Billing", "late charges posted for the oldest studies"], [day(14), "Revenue integrity", `all ${mv(f, 0)} studies billed or listed with a reason`]],
      decision: "Approve the CDM fix and a late-charge sprint for North Shore imaging.", acts: { types: ["charges"] } }),
    "humana-imaging-auth": (f) => ({
      take: `${mv(f, 1)} scheduled CT, MRI and PET visits have no Humana authorization yet. A scan denied for authorization is hard to recover, and ${mv(f, 0)} has been denied since February.`,
      plan: [["Add Humana MA advanced imaging to the authorization rules in scheduling.", "Patient access", `by ${day(2)}`],
        [`Send 278 authorization requests for the ${mv(f, 1)} upcoming visits, earliest service date first.`, "Authorization team", `by ${day(6)}`],
        ["Request retro-authorization where Humana allows it and appeal the rest.", "Denials team", `by ${day(9)}`]],
      next: [[day(2), "Patient access", "authorization rule live for Humana MA imaging"], [day(6), "Authorization team", "278 requests sent for the 21-day list"]],
      acts: { types: ["auth"], re: /humana/i } }),
    "preventable-denials": (f) => ({
      take: `${mv(f, 0)} denials this fiscal year could have been prevented at registration, authorization, coding or billing, and ${mv(f, 1)} has been written off. The fix sits with the teams that create the denials.`,
      plan: [["Set a denial-prevention target for each owning team.", "Revenue cycle leadership", `by ${day(9)}`],
        ["Review denials by owning team every week, with each team's top three causes.", "Denials team", `weekly from ${day(5)}`],
        ["Turn the top causes into registration edits and claim scrubber rules.", "Patient access and billing", `by ${day(14)}`]],
      next: [[day(5), "VP revenue cycle", "first weekly review by owning team"], [day(9), "Team leads", "targets agreed for registration, authorization, coding and billing"]],
      acts: { types: ["appeal", "corrected"] } }),
    "cdi-gap": (f) => ({
      take: `South Coast and Cape and Islands leave ${mv(f, 0)} inpatient records without a documentation query. That is about ${mv(f, 1)} of CC and MCC capture the two hospitals are not paid for.`,
      plan: [["Extend remote CDI review to South Coast and Cape and Islands.", "CDI", `by ${day(5)}`],
        ["Query attendings on the pre-bill opportunities first, highest value first.", "CDI specialists", `from ${day(5)}`],
        ["Track the query rate and CC/MCC capture for both hospitals against the system.", "CDI manager", "weekly"]],
      next: [[day(5), "CDI manager", "remote review starts at both hospitals"], [day(12), "CDI manager", "first query rate and CC/MCC capture report"]],
      acts: { types: ["cdi"] } }),
    "cardiology-ncci": (f) => ({
      take: `Cardiology coding denials rose from ${mv(f, 0)} to ${mv(f, 1)} a month after the April NCCI update. Coders override ${mv(f, 2)} of the edits, so payers deny what the claim scrubber caught.`,
      plan: [["Stop overrides of NCCI procedure-to-procedure edits in cardiology without a coding review.", "HIM coding (cardiology)", `by ${day(2)}`],
        ["Review modifier 59 and X{EPSU} use with the cardiology coders.", "Coding education", `by ${day(9)}`],
        ["Correct and resubmit the open denials inside the payers' filing limits.", "Billing", `by ${day(14)}`]],
      next: [[day(2), "Coding manager", "override rule changed in the scrubber"], [day(9), "Coding education", "modifier review held with the cardiology coders"]],
      acts: { types: ["corrected"], re: /cardio/i } }),
    "cigna-underpayments": (f) => ({
      take: `Cigna has paid ${mv(f, 1)} outpatient imaging claims below the contract rate, ${mv(f, 0)} since January. The pattern points to a fee schedule loaded wrong on Cigna's side.`,
      plan: [["Send Cigna a fee-schedule load dispute with the claim list and the contract terms.", "Managed care", `by ${day(2)}`],
        ["Track the recoupment claim by claim against the contract variance.", "Underpayment team", `from ${day(12)}`],
        ["Add the variance to the Cigna joint operating committee (JOC) packet.", "Managed care", `by ${day(14)}`]],
      next: [[day(2), "Managed care", "dispute and claim list sent to Cigna"], [day(14), "Managed care", "variance on the JOC agenda"]],
      acts: { types: ["under"], re: /cigna/i } }),
    "western-ed-eligibility": (f) => ({
      take: `Night and weekend ED registrations at Contoso Western check eligibility on ${mv(f, 0)} of visits. ${mv(f, 1)} of eligibility denials has followed since November.`,
      plan: [["Turn on automatic real-time eligibility checks (270/271) at ED arrival.", "Patient access and IT", `by ${day(5)}`],
        ["Cover the night and weekend ED registration shifts at Contoso Western.", "Patient access, Contoso Western", `by ${day(9)}`],
        ["Re-verify open ED visits and rebill them with the right coverage.", "Billing", `by ${day(14)}`]],
      next: [[day(5), "Patient access and IT", "automatic checks live at ED arrival"], [day(9), "Patient access manager", "night and weekend shifts covered"]],
      acts: { types: ["elig"], re: /western/i } }),
    "patient-propensity": (f) => ({
      take: `${mv(f, 0)} of last year's collection placements should have been charity care. That overstates bad debt, and 501(r) requires a financial-assistance check before extraordinary collection actions.`,
      plan: [[`Run presumptive financial-assistance screening on the ${mv(f, 1)} open balances.`, "Patient financial services", `by ${day(9)}`],
        ["Screen every self-pay balance before day 90, ahead of collection agency placement.", "PFS and the collection vendor", `from ${day(12)}`],
        ["Reclassify qualifying balances from bad debt to charity care.", "Finance", `by ${day(14)}`]],
      next: [[day(5), "PFS director", "screening vendor run on the open balances"], [day(12), "PFS director", "day-90 screening rule live before placement"]],
      acts: { types: ["outreach"] } }),
  };
  function generic(f) {
    return {
      take: `${f.title}. ${f.impact > 0 ? `${usd(f.impact)} is at stake.` : ""}`.trim(),
      plan: [[f.action.replace(/\.?$/, "."), f.owner || "Revenue cycle leadership", `by ${day(5)}`],
        ["Name one owner and agree on a target for the next month.", "Revenue cycle leadership", `by ${day(9)}`],
        ["Review progress against the target every week.", f.owner || "Revenue cycle leadership", "weekly"]],
      next: [[day(5), f.owner || "Owner", "first step under way"], [day(12), "Revenue cycle leadership", "first weekly progress review"]],
      decision: f.action, acts: null,
    };
  }
  const plan = (f) => (T[f.id] ? T[f.id](f) : generic(f));

  // what the action center already has prepared for a finding
  const NOUN = { appeal: ["appeal drafted", "appeals drafted"], corrected: ["corrected claim prepared", "corrected claims prepared"],
    elig: ["eligibility check queued", "eligibility checks queued"], auth: ["authorization request prepared", "authorization requests prepared"],
    status: ["claim status check queued", "claim status checks queued"], under: ["claim in a prepared underpayment dispute", "claims in prepared underpayment disputes"],
    charges: ["missing charge ready to post", "missing charges ready to post"], cdi: ["physician query drafted", "physician queries drafted"],
    outreach: ["patient contact prepared", "patient contacts prepared"], refund: ["refund prepared", "refunds prepared"],
    escalate: ["payer escalation drafted", "payer escalations drafted"] };
  function actionInfo(p) {
    if (!p.acts || !window.RCMActions || typeof window.RCMActions.list !== "function") return null;
    let list = [];
    try { list = window.RCMActions.list() || []; } catch (e) { return null; }
    const open = list.filter((a) => p.acts.types.includes(a.type) && a.status !== "done" && a.status !== "dismissed");
    const match = p.acts.re ? open.filter((a) => p.acts.re.test(`${a.title || ""} ${a.subject || ""}`)) : open;
    if (!match.length) return null;
    const t = p.acts.types.find((x) => match.some((a) => a.type === x));
    const these = match.filter((a) => a.type === t);
    const n = sum(these, (a) => a.n || (a.accounts || []).length || 1), ev = sum(these, (a) => a.expected);
    const noun = (NOUN[t] || ["action prepared", "actions prepared"])[n === 1 ? 0 : 1];
    return { n, noun, ev, group: (these[0] && these[0].group) || "" };
  }

  // --- motion -------------------------------------------------------------------------------------------------------
  function countUp(node, text) { node.textContent = text; }

  // --- the charts, drawn large ----------------------------------------------------------------------------------------
  // Charts label at 12 px; drawing them at 1/K of the box and scaling by K makes those labels about 17 px on the stage.
  const K = 1.45;
  const HILITE = { "patient-propensity": /financial assistance/i };
  function drawChart(box, f) {
    const host = box.querySelector(".dk-chart-in");
    const bw = box.clientWidth, bh = box.clientHeight;
    const spec = Object.assign({}, f.visual);
    // monthly bars stop at the data's as-of month
    if (spec.kind === "bars_time" && Array.isArray(spec.points)) spec.points = spec.points.filter((p) => String(p.x) <= D.meta.as_of);
    // bar charts without a highlighted row get the one the finding is about
    if (spec.kind === "bars" && Array.isArray(spec.rows) && HILITE[f.id] && !spec.rows.some((r) => r.highlight)) spec.rows = spec.rows.map((r) => (HILITE[f.id].test(r.label) ? Object.assign({}, r, { highlight: true }) : r));
    let k = K;
    if (spec.kind === "bars" && spec.rows) spec.rowHeight = Math.max(24, Math.min(56, Math.floor((bh / k - 16) / spec.rows.length)));
    else spec.height = Math.floor(bh / k) - 6;
    host.style.width = `${Math.floor(bw / k)}px`;
    window.RCMCharts.render(host, spec);
    const hh = host.scrollHeight;
    if (hh * k > bh) {
      k = bh / hh;
      host.style.width = `${Math.floor(bw / k)}px`;
      window.RCMCharts.render(host, spec);
    }
    host.style.transform = `scale(${k})`;
    if (window.RCMFindings && window.RCMFindings.askCtx) R.bindAsk(box, window.RCMFindings.askCtx(f));
    else R.bindAsk(box, { kind: "Finding", title: f.title, sub: f.owner || "", context: `${f.title}. ${f.body || ""}`, prompts: [f.ask].filter(Boolean) });
  }

  // --- slides ---------------------------------------------------------------------------------------------------------
  function build() {
    const ten = pickTen(), top = new Set(topThree().map((f) => f.id));
    const list = [{ kind: "open" }, { kind: "ten", ten, top }];
    ten.forEach((f, i) => list.push({ kind: "finding", f, rank: i + 1, top: top.has(f.id) }));
    list.push({ kind: "decisions", ds: ten.filter((f) => top.has(f.id)) });
    list.push({ kind: "close" });
    return list;
  }
  const eyebrow = (txt) => `<div class="dk-eyebrow">${esc(txt)}</div>`;
  function shortTitle(t, max) {
    if (t.length <= max) return t;
    for (const cut of [" after ", " since ", ", ", "; "]) { const i = t.lastIndexOf(cut, max); if (i > 40) return t.slice(0, i); }
    return t;
  }

  function slideOpen(el) {
    const nr = kpi("net_revenue"), ca = kpi("cash"), ard = kpi("ar_days"), dr = kpi("denial_rate");
    const ds = topThree();
    const chg = (k) => (k && k.prior ? (k.value - k.prior) / k.prior : 0);
    const head = `Net revenue is ${usd(nr.value)} this fiscal year, and ${ds.length === 3 ? "three" : ds.length} decisions this week carry ${usd(sum(ds, (f) => f.impact))}.`;
    const al = (D.models && D.models.drift && D.models.drift.alerts) || [], fc = (D.models && D.models.cash && D.models.cash.forecast) || [];
    const ledeParts = [];
    if (al.length) {
      const lo = Math.min(...al.map((a) => a.lead_days)), hi = Math.max(...al.map((a) => a.lead_days));
      ledeParts.push(`Weekly checks caught ${al.length} denial changes ${lo === hi ? lo : `${lo} to ${hi}`} days before the monthly report.`);
    }
    if (fc.length) ledeParts.push(`The next 13 weeks should bring ${usd(sum(fc, (r) => r.p50))} in cash.`);
    const lede = ledeParts.join(" ");
    const items = [
      { label: "Net revenue, FYTD", v: usd(nr.value), d: `${chg(nr) >= 0 ? "+" : "−"}${pct(Math.abs(chg(nr)))} on last year`, bad: chg(nr) < 0, note: "Expected payment after contractual allowances" },
      { label: "Cash collected, FYTD", v: usd(ca.value), d: `${chg(ca) >= 0 ? "+" : "−"}${pct(Math.abs(chg(ca)))} on last year`, bad: chg(ca) < 0, note: String(ca.note || "").replace(/\s*\([A-Z]{2}-\d+\)/g, "") },
      { label: "Net days in AR", v: ard.value.toFixed(1), d: `${ard.value - ard.prior >= 0 ? "+" : "−"}${Math.abs(ard.value - ard.prior).toFixed(1)} days on last year`, bad: ard.value > ard.prior, note: ard.target_label ? `Benchmark · ${ard.target_label}` : "" },
      { label: "Initial denial rate, FYTD", v: pct(dr.value), d: `${dr.value - dr.prior >= 0 ? "+" : "−"}${(Math.abs(dr.value - dr.prior) * 100).toFixed(1)} pts on last year`, bad: dr.value > dr.prior, note: dr.target_label ? `Benchmark · ${dr.target_label}` : "" },
      { label: "At risk this week", v: cube ? usd(cube.amt) : "", d: cube ? `${num(cube.items)} work items overdue or due in 7 days` : "Loading the work queues", bad: false, risk: true, note: cube ? `${usd(cube.ev)} expected to be recovered if worked` : "" },
    ];
    el.innerHTML = `<div class="dk-open">
      ${eyebrow(`Senior leadership detail · ${D.meta.system} · ${fyLabel} · data as of ${R.date(D.meta.as_of)}`)}
      <h1 class="dk-head">This week's revenue cycle detail for the senior leadership team</h1>
      <p class="dk-lede dk-lede-1">${esc(head)}</p>
      ${lede ? `<p class="dk-lede">${esc(lede)}</p>` : ""}
      <div class="dk-band">${items.map((it, i) => `<div class="dk-num${it.risk ? " dk-risk" : ""}" data-i="${i}">
        <div class="dk-num-l">${esc(it.label)}</div>
        <div class="dk-num-v" data-v>${esc(it.v)}</div>
        <div class="dk-num-d ${it.bad ? "bad" : it.risk ? "" : "good"}">${esc(it.d)}</div>
        <div class="dk-num-n">${esc(it.note)}</div></div>`).join("")}</div>
      <div class="dk-open-foot">Ten findings follow, ranked by severity and dollars. The first three need a decision this week.</div>
    </div>`;
    return () => el.querySelectorAll(".dk-num [data-v]").forEach((n, i) => { if (n.textContent) countUp(n, n.textContent, i * 90); });
  }
  function fillRisk() {
    const n = root && root.querySelector(".dk-slide:not(.off) .dk-risk");
    if (!n || !cube) return;
    n.querySelector("[data-v]").textContent = usd(cube.amt);
    countUp(n.querySelector("[data-v]"), usd(cube.amt), 0);
    n.querySelector(".dk-num-d").textContent = `${num(cube.items)} work items overdue or due in 7 days`;
    n.querySelector(".dk-num-n").textContent = `${usd(cube.ev)} expected to be recovered if worked`;
  }

  function slideTen(el, s) {
    const row = (f, i) => `<button type="button" class="dk-row${s.top.has(f.id) ? " dk-row-top" : ""}" data-go="${i + 2}">
      <span class="dk-row-n">${i + 1}</span>
      <span class="dk-row-t">${esc(f.title)}</span>
      <span class="dk-row-amt">${esc(usd(f.impact))}</span>
      <span class="dk-row-o">${esc(f.owner || "")}</span>
    </button>`;
    const total = sum(s.ten, (f) => f.impact);
    el.innerHTML = `<div class="dk-ten">
      ${eyebrow("Senior leadership detail · ten findings, ranked by severity and dollars")}
      <h2 class="dk-title">Ten findings carry ${esc(usd(total))}. The top three need a decision this week.</h2>
      <div class="dk-ten-list">
        <div class="dk-ten-hd"><span class="dk-tag">Top 3</span><span>Dollars</span><span>Owner</span></div>
        ${s.ten.slice(0, 3).map(row).join("")}
        <div class="dk-ten-gap"></div>
        ${s.ten.slice(3).map((f, i) => row(f, i + 3)).join("")}
      </div>
    </div>`;
    el.querySelectorAll("[data-go]").forEach((b) => b.addEventListener("click", (ev) => { ev.stopPropagation(); show(+b.dataset.go); }));
  }

  function slideFinding(el, s) {
    const f = s.f, p = plan(f);
    const metrics = (f.metrics || []).slice(0, 3);
    if (metrics.length < 2 && f.impact > 0) metrics.push({ label: "At stake", value: usd(f.impact) });
    const ai = actionInfo(p);
    const stg = STAGE[f.id] ? ` · ${STAGE[f.id]}` : "";
    const cnt = (f.metrics || []).find((m) => /^\d[\d,]*$/.test(String(m.value)));
    const facts = [
      ["Affected", cnt ? cnt.value : ai ? num(ai.n) : metrics[0] ? metrics[0].value : "—", cnt ? cnt.label : ai ? ai.noun : metrics[0] ? metrics[0].label : ""],
      ["Work queue", ai ? ai.group : "None prepared", ai ? `${num(ai.n)} ${ai.noun}` : "Owner team worklist"],
      ["Owner", f.owner || "—", ""],
      [ai && ai.ev > 0 ? "Expected recovery" : "Dollars at risk", ai && ai.ev > 0 ? usd(ai.ev) : usd(f.impact), ai && ai.ev > 0 ? `${usd(f.impact)} at risk` : "From the finding"],
      ["Deadline", (p.plan[0] && p.plan[0][2] || "").replace(/^(by|from) /, ""), s.top ? "Decision due" : "First step due"],
    ];
    el.innerHTML = `<div class="dk-f${s.top ? " dk-f-top" : ""}">
      <div class="dk-f-head">
        <div class="dk-rank">${s.rank}</div>
        <div class="dk-f-ht">
          ${eyebrow(s.top ? "Senior leadership detail · one of this week's top three" : `Senior leadership detail · finding ${s.rank} of 10${stg}`)}
          <h2 class="dk-title">${esc(f.title)}</h2>
        </div>
      </div>
      <div class="dk-facts">${facts.map((x) => `<div class="dk-fact"><div class="dk-fact-l">${esc(x[0])}</div><div class="dk-fact-v${x[2] ? "" : " wrap"}">${esc(x[1])}</div>${x[2] ? `<div class="dk-fact-s">${esc(x[2])}</div>` : ""}</div>`).join("")}</div>
      <div class="dk-f-body">
        <div class="dk-f-left">
          <div class="dk-kn">${metrics.map((m) => `<div class="dk-k"><div class="dk-k-v">${esc(m.value)}</div><div class="dk-k-l">${esc(m.label)}</div></div>`).join("")}</div>
          <div class="dk-cap">${esc((f.visual && f.visual.title) || "")}</div>
          <div class="dk-chart"><div class="dk-chart-in"></div></div>
        </div>
        <div class="dk-f-right">
          <div class="dk-blk"><div class="dk-h">Executive takeaway</div><p class="dk-take">${esc(p.take)}</p></div>
          <div class="dk-blk"><div class="dk-h">Action plan</div>
            <ol class="dk-plan">${p.plan.map((x) => `<li><span class="dk-plan-w">${esc(x[0])}</span> <span class="dk-plan-m">${esc(x[1])} · ${esc(x[2])}</span></li>`).join("")}</ol></div>
          <div class="dk-blk"><div class="dk-h">Next steps</div>
            <ul class="dk-next">${p.next.slice(0, 2).map((x) => `<li><span class="dk-next-d">${esc(x[0])} · ${esc(x[1])}</span> ${esc(x[2])}</li>`).join("")}</ul></div>
        </div>
      </div>
      <div class="dk-foot">${s.top ? `<span class="dk-decide-l">Decision needed</span> ${esc(p.decision || f.action)}` : `<span class="dk-foot-l">Recommended action</span> ${esc(f.action)}`}</div>
    </div>`;
    return (animate) => {
      const box = el.querySelector(".dk-chart");
      drawChart(box, f);
      if (animate && !reduce()) { box.classList.remove("draw"); void box.offsetWidth; box.classList.add("draw"); }
    };
  }

  function slideDecisions(el, s) {
    const total = sum(s.ds, (f) => f.impact);
    el.innerHTML = `<div class="dk-dec">
      ${eyebrow("Senior leadership detail · decisions for this week")}
      <h2 class="dk-title">${s.ds.length === 3 ? "Three" : s.ds.length} decisions this week, with ${esc(usd(total))} at stake.</h2>
      <ol class="dk-dec-list">${s.ds.map((f, i) => { const p = plan(f); return `<li>
        <span class="dk-dec-n">${i + 1}</span>
        <div class="dk-dec-b"><div class="dk-dec-a">${esc(p.decision || f.action)}</div><div class="dk-dec-w">${esc(shortTitle(f.title, 110))}</div></div>
        <div class="dk-dec-m"><div class="dk-dec-amt" data-v>${esc(usd(f.impact))}</div><div class="dk-dec-o">${esc(f.owner || "")}</div><div class="dk-dec-by">Decide by ${esc(day(2))}</div></div>
      </li>`; }).join("")}</ol>
    </div>`;
    return (animate) => { if (animate) el.querySelectorAll(".dk-dec-amt").forEach((n, i) => countUp(n, n.textContent, i * 120)); };
  }

  function slideClose(el) {
    const links = [
      ["#operations", "Operations", "Every open account at each step of the cycle, by hospital."],
      ["#ops-actions", "Agent actions", "Appeals, disputes, requests and patient contacts, prepared for approval."],
      ["#explore", "Explore", "Any number here, by hospital, payer, service line and month."],
      ["#ask", "Ask Copilot", "Questions about any finding, payer or account, answered from the data."],
    ];
    el.innerHTML = `<div class="dk-close">
      ${eyebrow(`Senior leadership detail · ${D.meta.system} · data as of ${R.date(D.meta.as_of)}`)}
      <h2 class="dk-head">The detail behind each slide is one click away in the app.</h2>
      <div class="dk-links">${links.map(([h, t, d]) => `<a class="dk-link" href="${h}" data-leave="${h}"><span class="dk-link-t">${esc(t)}<span aria-hidden="true"> &rarr;</span></span><span class="dk-link-d">${esc(d)}</span></a>`).join("")}</div>
    </div>`;
    el.querySelectorAll("[data-leave]").forEach((a) => a.addEventListener("click", (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      const h = a.dataset.leave;
      close();
      setTimeout(() => { location.hash = h; }, 30);
    }));
  }

  // --- present ----------------------------------------------------------------------------------------------------------
  function fit() {
    if (!root) return;
    const vw = window.innerWidth, vh = window.innerHeight;
    const s = Math.min(vw / W, vh / H);
    stage.style.transform = `translate(${Math.round((vw - W * s) / 2)}px, ${Math.round((vh - H * s) / 2)}px) scale(${s})`;
  }
  function progress() {
    const bar = root.querySelector(".dk-ticks");
    bar.innerHTML = slides.map((s, i) => `<button type="button" class="dk-tick${s.top === true ? " top" : ""}${i === cur ? " on" : ""}${i < cur ? " done" : ""}" data-go="${i}" aria-label="Slide ${i + 1}"></button>`).join("");
    bar.querySelectorAll("[data-go]").forEach((b) => b.addEventListener("click", (ev) => { ev.stopPropagation(); show(+b.dataset.go); }));
    root.querySelector(".dk-count").textContent = `${cur + 1} / ${slides.length}`;
  }
  function draw(el, s, animate) {
    let after = null;
    if (s.kind === "open") after = slideOpen(el, s);
    else if (s.kind === "ten") slideTen(el, s);
    else if (s.kind === "finding") after = slideFinding(el, s);
    else if (s.kind === "decisions") after = slideDecisions(el, s);
    else slideClose(el, s);
    if (after) { try { after(animate); } catch (e) { console.error(e); } }
  }
  function show(i, still) {
    if (!root) return;
    const next = Math.max(0, Math.min(slides.length - 1, i));
    if (next === cur && root.querySelector(".dk-slide.on") && !still) return;
    cur = next;
    R.hideTip();
    const old = Array.from(stage.querySelectorAll(".dk-slide"));
    const el = document.createElement("section");
    el.className = "dk-slide";
    stage.insertBefore(el, root.querySelector(".dk-bar"));
    draw(el, slides[cur], !still);
    if (still || reduce()) { old.forEach((o) => o.remove()); el.classList.add("on"); }
    else {
      old.forEach((o) => { o.classList.remove("on"); o.classList.add("off"); setTimeout(() => o.remove(), 240); });
      requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add("on")));
    }
    progress();
  }

  function onKey(ev) {
    if (!root) return;
    if (ev.target && ev.target.closest && ev.target.closest("input, textarea, [contenteditable='true'], .sc-dock, .ask-dock")) return;
    const k = ev.key;
    let hit = true;
    if (["ArrowRight", "ArrowDown", "PageDown", " "].includes(k)) show(cur + 1);
    else if (["ArrowLeft", "ArrowUp", "PageUp"].includes(k)) show(cur - 1);
    else if (k === "Home") show(0);
    else if (k === "End") show(slides.length - 1);
    else if (k === "Escape") close();
    else hit = false;
    if (hit) { ev.preventDefault(); ev.stopPropagation(); }
  }
  function onClick(ev) {
    if (ev.button !== 0 || ev.target.closest("button, a, .dk-chart")) return;
    const x = ev.clientX, vw = window.innerWidth;
    if (x < vw * 0.08) show(cur - 1);
    else if (x > vw * 0.92) show(cur + 1);
  }
  const onHash = () => close();
  const onFs = () => { if (!document.fullscreenElement && fsOn && root) close(); };
  let resizeT = null;
  const onResize = () => { fit(); clearTimeout(resizeT); resizeT = setTimeout(() => { if (root) show(cur, true); }, 200); };

  function open() {
    if (root) return;
    if (typeof d3 === "undefined" || !window.RCMCharts) return;
    slides = build();
    saved = { x: window.scrollX, y: window.scrollY, ov: document.documentElement.style.overflow };
    R.hideTip();
    root = document.createElement("div");
    root.className = "dk-root";
    root.setAttribute("role", "dialog");
    root.setAttribute("aria-label", "Senior leadership detail");
    root.innerHTML = `<div class="dk-stage">
      <div class="dk-bar"><div class="dk-ticks"></div><span class="dk-count"></span><button type="button" class="dk-leave" data-leave-deck>Leave</button></div>
    </div>`;
    stage = root.querySelector(".dk-stage");
    document.body.appendChild(root);
    document.documentElement.style.overflow = "hidden";
    root.querySelector("[data-leave-deck]").addEventListener("click", (ev) => { ev.stopPropagation(); close(); });
    root.addEventListener("click", onClick);
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("hashchange", onHash);
    window.addEventListener("resize", onResize);
    document.addEventListener("fullscreenchange", onFs);
    themeObs = new MutationObserver(() => { if (root) show(cur, true); });
    themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    fit();
    cur = 0;
    show(0);
    root.focus && root.setAttribute("tabindex", "-1");
    root.focus({ preventScroll: true });
    const el = document.documentElement;
    if (el.requestFullscreen && !document.fullscreenElement) {
      try { el.requestFullscreen().then(() => { fsOn = true; }).catch(() => { fsOn = false; }); } catch (e) { fsOn = false; }
    }
    if (!cube && R.loadExplore) {
      R.loadExplore().then((E) => {
        const work = (E.cubes || []).find((c) => c.id === "work");
        if (!work) return;
        const di = work.dims.findIndex((d) => d.id === "due");
        if (di < 0) return;
        const okDue = new Set(["Overdue", "Due in 0–7 days"].map((l) => work.dims[di].values.indexOf(l)));
        const mi = (id) => work.dims.length + work.measures.findIndex((m) => m.id === id);
        const [ia, ib, ic] = [mi("items"), mi("amount"), mi("expected_value")];
        const c = { items: 0, amt: 0, ev: 0 };
        for (const r of work.rows) if (okDue.has(r[di])) { c.items += r[ia] || 0; c.amt += r[ib] || 0; c.ev += r[ic] || 0; }
        cube = c;
        fillRisk();
      }).catch((e) => console.warn("Deck: the work queues did not load", e));
    }
  }
  function close() {
    if (!root) return;
    const r = root;
    root = null; stage = null;
    document.removeEventListener("keydown", onKey, true);
    window.removeEventListener("hashchange", onHash);
    window.removeEventListener("resize", onResize);
    document.removeEventListener("fullscreenchange", onFs);
    if (themeObs) { themeObs.disconnect(); themeObs = null; }
    R.hideTip();
    r.remove();
    if (saved) document.documentElement.style.overflow = saved.ov || "";
    const wasFs = fsOn; fsOn = false;
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {});
    const s = saved;
    if (s) {
      window.scrollTo(s.x, s.y);
      if (wasFs) setTimeout(() => window.scrollTo(s.x, s.y), 350);
    }
  }

  window.RCMDeck = { open, close };
})();
