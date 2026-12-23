/* Account pipeline (Operations, the Pipeline tab): the twelve steps of the Overview journey drawn as the Briefing's
   band, whose height at each step is the dollars waiting there, with each step's dollars, count and the flag on steps
   that are building up. Selecting steps (one or several) filters the account list under the tabs (assets/js/worklist.js).
   window.RCMPipeline.stages() returns the same numbers for other tabs; defs(), current(), hospital(), setHospital(),
   detailHtml() and markSteps() serve the account list. */
(function () {
  "use strict";
  const R = () => window.RCM;

  const GROUPS = ["Front end: patient access", "Middle: charge, document, code", "Back end: bill, collect, resolve"];
  const Q = {
    elig: "PA - Eligibility exceptions",
    auth: "PA - Authorization needed for scheduled services",
    nocharge: "Charge review - Documented services without charges",
    reject: "HB - Clearinghouse rejections",
    noresp: "AR follow-up - No payer response",
  };
  const STAGES = [
    { id: "schedule", label: "Schedule and pre-register", group: 0, kind: "sched", unit: "visits" },
    { id: "eligibility", label: "Verify eligibility", group: 0, kind: "work", queue: Q.elig, unit: "visits", wq: "WQ101" },
    { id: "authorize", label: "Authorize", group: 0, kind: "work", queue: Q.auth, unit: "visits", wq: "WQ102" },
    { id: "care", label: "Care and documentation", group: 1, kind: "ar", status: ["Charges not yet posted", "No charges posted", "Unbilled (DNFB)"], hold: ["Not on hold", "Within bill hold"] },
    { id: "charges", label: "Capture charges", group: 1, kind: "ar", status: ["Unbilled (DNFB)"], hold: ["Charge review"], extra: { queue: Q.nocharge, wq: "WQ203", text: "services documented with no charge" } },
    { id: "coding", label: "Code and CDI", group: 1, kind: "ar", status: ["Unbilled (DNFB)"], hold: ["Coding not complete", "CDI query open"] },
    { id: "bill", label: "Bill and scrub", group: 2, kind: "ar", status: ["Unbilled (DNFB)"], hold: ["Claim edit hold"], extra: { queue: Q.reject, wq: "WQ302", text: "clearinghouse rejections" } },
    { id: "payer", label: "Payer adjudicates", group: 2, kind: "ar", status: ["Billed, awaiting payer"], extra: { queue: Q.noresp, wq: "WQ501", text: "unanswered after 30 days, 45 for Medicare and Medicaid" } },
    { id: "posting", label: "Post payment", group: 2, kind: "ar", status: ["Paid, underpayment open", "Secondary pending"] },
    { id: "denials", label: "Denials and appeals", group: 2, kind: "ar", status: ["Denied, in rework or appeal"] },
    { id: "patient", label: "Patient balance", group: 2, kind: "ar", status: ["Patient balance", "Patient share, statement pending", "Payment plan", "Self-pay, first statement pending"] },
    { id: "close", label: "Close and report", group: 2, kind: "ar", status: ["Credit balance"], unit: "credit balances" },
  ];
  const S = { hospital: "" };
  const WL = () => window.RCMWorklist;
  const picked = (id) => !!(WL() && WL().steps().includes(id));

  // ---- numbers ------------------------------------------------------------------------------------------------------
  function cube(id) { return window.RCM_EXPLORE ? window.RCM_EXPLORE.cubes.find((c) => c.id === id) : null; }
  function idx(c, dim) { return c.dims.findIndex((d) => d.id === dim); }
  function mIdx(c, m) { return c.dims.length + c.measures.findIndex((x) => x.id === m); }

  function arMatch(st, status, hold) { return st.status.includes(status) && (!st.hold || st.hold.includes(hold)); }

  function workSums(queue, hospital) {
    const c = cube("work");
    const out = { items: 0, amount: 0, age: {}, due: {} };
    if (!c) return out;
    const qi = idx(c, "queue"), hi = idx(c, "hospital"), ai = idx(c, "age"), di = idx(c, "due");
    const qv = c.dims[qi].values.indexOf(queue), hv = hospital ? c.dims[hi].values.indexOf(hospital) : -1;
    const ni = mIdx(c, "items"), am = mIdx(c, "amount");
    c.rows.forEach((r) => {
      if (r[qi] !== qv || (hospital && r[hi] !== hv)) return;
      out.items += r[ni]; out.amount += r[am];
      const a = c.dims[ai].values[r[ai]], d = c.dims[di].values[r[di]];
      out.age[a] = (out.age[a] || 0) + r[ni];
      out.due[d] = (out.due[d] || 0) + r[ni];
    });
    out.ageOrder = c.dims[ai].values; out.dueOrder = c.dims[di].values;
    return out;
  }

  function flowFlag(wqs) {
    const D = R().DATA, fl = (D.work && D.work.flow) || [];
    const weeks = [...new Set(fl.map((f) => f.week))].sort().slice(-4);
    let best = null;
    wqs.forEach((wq) => {
      const inn = d3.sum(fl.filter((f) => f.wq_id === wq && f.kind === "in" && weeks.includes(f.week)), (f) => f.n);
      const out = d3.sum(fl.filter((f) => f.wq_id === wq && f.kind === "out" && weeks.includes(f.week)), (f) => f.n);
      if (out > 0 && inn / out > 1.05 && (!best || inn / out > best.r)) best = { wq, inn, out, r: inn / out };
    });
    return best;
  }

  function compute(hospital) {
    const D = R().DATA, ar = cube("ar");
    const k = Object.fromEntries(D.kpis.map((x) => [x.id, x]));
    const hi = idx(ar, "hospital"), si = idx(ar, "status"), oi = idx(ar, "hold_reason"), gi = idx(ar, "aging");
    const hv = hospital ? ar.dims[hi].values.indexOf(hospital) : -1;
    const ni = mIdx(ar, "accounts"), bi = mIdx(ar, "balance");
    const ages = ar.dims[gi].values;
    const total = { accounts: 0, dollars: 0 }, sysOld = { bal: 0, old: 0 };
    const res = STAGES.map((s) => ({ id: s.id, label: s.label, group: s.group, kind: s.kind, unit: s.unit || "accounts", accounts: 0, dollars: 0, ages: ages.map(() => 0), agesBal: ages.map(() => 0), flag: null }));
    const byId = Object.fromEntries(res.map((r) => [r.id, r]));
    ar.rows.forEach((r) => {
      const status = ar.dims[si].values[r[si]], hold = ar.dims[oi].values[r[oi]];
      if (status === "Billed, awaiting payer") { sysOld.bal += r[bi]; if (r[gi] >= 3) sysOld.old += r[bi]; }
      if (hospital && r[hi] !== hv) return;
      total.accounts += r[ni]; total.dollars += r[bi];
      const st = STAGES.find((x) => x.kind === "ar" && arMatch(x, status, hold));
      if (!st) return;
      const o = byId[st.id];
      o.accounts += r[ni]; o.dollars += r[bi]; o.ages[r[gi]] += r[ni]; o.agesBal[r[gi]] += r[bi];
    });
    res.forEach((o) => {
      if (o.kind !== "ar") return;
      o.ageLabels = ages;
      const n = d3.sum(o.ages), old = d3.sum(o.ages.slice(3));
      o.bandNote = n ? (old / n < 0.005 ? "All within 90 days of service" : `${R().pct(old / n, 0)} over 90 days since service`) : "";
    });

    // front end: the schedule summary and the patient access work queues
    const sched = D.sched || {}, sc = byId.schedule;
    sc.accounts = sched.total || d3.sum(sched.by_status || [], (r) => r.n);
    sc.dollars = d3.sum(sched.by_status || [], (r) => r.amt);
    const asOf = R().parseDate(D.meta.as_of);
    const ahead = (dt) => Math.round((R().parseDate(dt) - asOf) / 864e5);
    const wk = [0, 0, 0];
    (sched.by_day || []).forEach((r) => { const d = ahead(r.service_date); wk[d <= 7 ? 0 : d <= 14 ? 1 : 2] += r.n; });
    sc.ageLabels = ["In 1 to 7 days", "In 8 to 14 days", "In 15 to 21 days"]; sc.ages = wk; sc.agesInv = true;
    sc.bandNote = `${R().num(wk[0])} in the next 7 days`;
    sc.systemOnly = Boolean(hospital);
    ["eligibility", "authorize"].forEach((id) => {
      const st = STAGES.find((x) => x.id === id), o = byId[id], w = workSums(st.queue, hospital);
      o.accounts = w.items; o.dollars = w.amount;
      if (id === "eligibility") {
        o.ageLabels = w.ageOrder || []; o.ages = o.ageLabels.map((l) => w.age[l] || 0);
        const old = d3.sum(o.ages.slice(1));
        o.bandNote = old ? `${R().pct(old / (w.items || 1), 0)} waiting over 30 days` : "All opened in the last 30 days";
      } else {
        o.ageLabels = w.dueOrder || []; o.ages = o.ageLabels.map((l) => w.due[l] || 0); o.agesInv = true;
        const soon = (w.due["Overdue"] || 0) + (w.due["Due in 0–7 days"] || 0);
        o.bandNote = `${R().num(soon)} with service in the next 7 days`;
      }
    });

    // extra work-queue lines
    STAGES.forEach((st) => {
      if (!st.extra) return;
      const w = workSums(st.extra.queue, hospital);
      byId[st.id].extra = { items: w.items, amount: w.amount, text: st.extra.text, wq: st.extra.wq };
    });

    // flags: building up or above the norm, each with its reason
    const fm = (D.fac_month || []), code = hospital ? (Object.values(R().FAC).find((f) => f.name === hospital) || {}).code : null;
    const rowsFor = (from, to) => fm.filter((r) => r.month >= from && r.month < to && (!code || r.facility_code === code));
    const wmean = (rows, f) => { const n = d3.sum(rows, (r) => r.accounts); return n ? d3.sum(rows, (r) => r[f] * r.accounts) / n : null; };
    const recent = wmean(rowsFor("2026-04-01", "2026-07-01"), "ed_elig_verified"), prior = wmean(rowsFor("2025-04-01", "2026-04-01"), "ed_elig_verified");
    if (recent != null && prior != null && prior - recent >= 0.015) {
      byId.eligibility.flag = `ED visits verified ${R().pct(recent, 0)} in the last three months, down from ${R().pct(prior, 0)}`;
      byId.eligibility.tag = `ED verified ${R().pct(recent, 0)} vs ${R().pct(prior, 0)}`;
    }
    const am = ((D.access || {}).auth_monthly || []);
    const rate = (from, to) => { const rs = am.filter((r) => r.month >= from && r.month < to); const n = d3.sum(rs, (r) => r.n); return n ? d3.sum(rs, (r) => r.missing * r.n) / n : null; };
    const aRecent = rate("2026-04-01", "2026-07-01"), aPrior = rate("2025-04-01", "2026-04-01");
    if (aRecent != null && aPrior != null && aRecent - aPrior >= 0.004) {
      byId.authorize.flag = `Missing authorizations ${R().pct(aRecent, 1)} in the last three months, up from ${R().pct(aPrior, 1)}`;
      byId.authorize.tag = `Missing auth ${R().pct(aRecent, 1)} vs ${R().pct(aPrior, 1)}`;
    }
    const bench = k.dnfb_days ? k.dnfb_days.target : 3.2;
    if (!hospital && k.dnfb_days && k.dnfb_days.value > bench) {
      byId.coding.flag = `DNFB ${k.dnfb_days.value.toFixed(1)} days against a ${bench}-day median`;
      byId.coding.tag = `DNFB ${k.dnfb_days.value.toFixed(1)} days vs ${bench}`;
    }
    if (hospital) {
      const jun = fm.find((r) => r.facility_code === code && r.month === "2026-06-01");
      if (jun && jun.dnfb_days > bench) {
        byId.coding.flag = `DNFB ${jun.dnfb_days.toFixed(1)} days in June against a ${bench}-day median`;
        byId.coding.tag = `DNFB ${jun.dnfb_days.toFixed(1)} days vs ${bench}`;
      }
    }
    if (!hospital && k.ar_90 && k.ar_90.value - k.ar_90.prior >= 0.005) {
      byId.payer.flag = `Billed AR over 90 days ${R().pct(k.ar_90.value)}, up from ${R().pct(k.ar_90.prior)}`;
      byId.payer.tag = `Over 90 days ${R().pct(k.ar_90.value)} vs ${R().pct(k.ar_90.prior)}`;
    }
    if (hospital) {
      const o = byId.payer, share = o.dollars ? d3.sum(o.agesBal.slice(3)) / o.dollars : 0, sys = sysOld.bal ? sysOld.old / sysOld.bal : 0;
      if (share - sys >= 0.02) {
        o.flag = `${R().pct(share, 0)} of these dollars are over 90 days old, against ${R().pct(sys, 0)} across the system`;
        o.tag = `Over 90 days ${R().pct(share, 0)} vs ${R().pct(sys, 0)}`;
      }
    }
    const sysNote = hospital ? " across the system" : "";
    const up = flowFlag(["WQ601"]);
    const sysTag = hospital ? ", system" : "";
    if (up) {
      byId.posting.flag = `${R().num(up.inn)} underpayments opened, ${R().num(up.out)} closed in four weeks${sysNote}`;
      byId.posting.tag = `Underpaid ${R().num(up.inn)} in, ${R().num(up.out)} out${sysTag}`;
    }
    const dq = flowFlag(["WQ401", "WQ402", "WQ403", "WQ404"]);
    const DQN = { WQ401: "eligibility denials", WQ402: "authorization denials", WQ403: "clinical denials", WQ404: "coding denials" };
    if (dq) {
      byId.denials.flag = `${R().num(dq.inn)} ${DQN[dq.wq]} arrived, ${R().num(dq.out)} closed in four weeks${sysNote}`;
      byId.denials.tag = `Denials ${R().num(dq.inn)} in, ${R().num(dq.out)} out${sysTag}`;
    }
    if (k.bad_debt && k.bad_debt.target != null && k.bad_debt.value > k.bad_debt.target) {
      byId.patient.flag = `Bad debt ${R().pct(k.bad_debt.value)} of net revenue${sysNote} against a ${R().pct(k.bad_debt.target)} median`;
      byId.patient.tag = `Bad debt ${R().pct(k.bad_debt.value)} vs ${R().pct(k.bad_debt.target)}${sysTag}`;
    }

    const acct = res.filter((o) => o.kind === "ar");
    return { stages: res, total, sum: { accounts: d3.sum(acct, (o) => o.accounts), dollars: d3.sum(acct, (o) => o.dollars) } };
  }

  // ---- board --------------------------------------------------------------------------------------------------------
  // Each tile shows the step, a bar of its dollars against the largest step, the dollars, one count line and one short
  // flag. How long the accounts have waited and the full reason for a flag sit in the tooltip and the drill header.
  const AGE_TITLE = { schedule: "Service date", eligibility: "Time waiting", authorize: "Due date" };
  function ageTitle(o) { return AGE_TITLE[o.id] || "Days since service"; }
  function ageRows(o) {
    const n = d3.sum(o.ages || []);
    if (!n || !o.ageLabels) return [];
    return o.ageLabels.map((l, i) => ({ label: l, n: o.ages[i] || 0, share: (o.ages[i] || 0) / n }));
  }
  function extraText(o) {
    if (!o.extra || !o.extra.items) return "";
    return o.id === "payer" ? `${R().num(o.extra.items)} of them ${o.extra.text}` : `Plus ${R().num(o.extra.items)} ${o.extra.text} (${R().usd(o.extra.amount)})`;
  }
  function countText(o) { return `${R().num(o.accounts)} ${o.unit}${o.systemOnly ? ", all hospitals" : ""}`; }

  function stageHtml(o, i, sel) {
    const more = [o.flag, o.bandNote, extraText(o)].filter(Boolean).map((t) => R().esc(t)).join(". ");
    return `<button type="button" class="pl-stage${o.flag ? " is-flag" : ""}${sel ? " is-on" : ""}" data-stage="${o.id}" aria-pressed="${sel}" aria-controls="opsWorklist">
      <span class="pl-gap" aria-hidden="true"></span>
      <span class="pl-name">${R().esc(o.label).replace(/(\S+-\S+)/g, `<span class="pl-nw">$1</span>`)}</span>
      <span class="pl-usd">${R().usd(o.dollars)}</span>
      <span class="pl-count"><span class="pl-n" data-v="${o.accounts}">${R().num(o.accounts)}</span> ${R().esc(o.unit)}${o.systemOnly ? ", all hospitals" : ""}</span>
      ${o.tag ? `<span class="pl-flag">${R().ic("warning")}<span>${R().esc(o.tag)}</span></span>` : ""}
      ${more ? `<span class="pl-sr">${more}.</span>` : ""}
    </button>`;
  }

  // The band: flat across each step with straight joins, as in the Briefing, its height the square root of the dollars
  function drawBand(svgHost, stages, total, bandH, sysMax) {
    const W = Math.max(600, svgHost.clientWidth || 1000), n = stages.length, stepW = W / n, tMax = bandH - 22, tMin = 6, yC = bandH / 2;
    // the schedule counts every hospital, so with a hospital picked it is measured against the system's largest step
    const maxAmt = d3.max(stages.filter((o) => !o.systemOnly), (o) => Math.max(0, o.dollars)) || 1;
    const ref = (o) => (o.systemOnly ? Math.max(sysMax || 0, maxAmt) : maxAmt);
    const thOf = (o) => tMin + (tMax - tMin) * Math.min(1, Math.sqrt(Math.max(0, o.dollars) / ref(o)));
    const jn = stepW * 0.17;
    const pts = [{ x: 0, t: thOf(stages[0]) }];
    stages.forEach((o, i) => { const t = thOf(o); pts.push({ x: stepW * i + jn, t }, { x: stepW * (i + 1) - jn, t }); });
    pts.push({ x: W, t: thOf(stages[n - 1]) });
    svgHost.innerHTML = "";
    const svg = d3.select(svgHost).append("svg").attr("class", "pl-svg").attr("viewBox", `0 0 ${W} ${bandH}`).attr("width", "100%").attr("height", bandH).attr("aria-hidden", "true");
    const area = d3.area().x((d) => d.x).y0((d) => yC + d.t / 2).y1((d) => yC - d.t / 2).curve(d3.curveLinear);
    svg.append("path").attr("class", "pl-band-fill").attr("d", area(pts));
    const defs = svg.append("defs");
    stages.forEach((o, i) => {
      if (!o.flag) return;
      const id = `plhot${i}${Math.random().toString(36).slice(2, 6)}`;
      defs.append("clipPath").attr("id", id).append("rect").attr("x", stepW * i + 1).attr("y", 0).attr("width", stepW - 2).attr("height", bandH);
      svg.append("path").attr("class", "pl-band-hot").attr("clip-path", `url(#${id})`).attr("d", area(pts));
    });
    svg.append("line").attr("class", "pl-stream").attr("x1", 0).attr("x2", W).attr("y1", yC).attr("y2", yC);
    stages.forEach((o, i) => { if (i > 0) svg.append("line").attr("class", o.group !== stages[i - 1].group ? "pl-phase-div" : "pl-div").attr("x1", stepW * i).attr("x2", stepW * i).attr("y1", 0).attr("y2", bandH); });
    // the largest step's share of the open dollars, inside its segment
    const top = stages.filter((o) => o.kind === "ar").reduce((a, o) => (o.dollars > a.dollars ? o : a), { dollars: -Infinity });
    if (top.id && total > 0) {
      const i = stages.indexOf(top), t = thOf(top), cx = stepW * (i + 0.5);
      if (t >= 90 && stepW - 2 * jn >= 56) {
        // light text on an orange step, ink on a grey one
        const on = top.flag ? " on-hot" : "";
        svg.append("text").attr("class", `pl-band-pct${on}`).attr("x", cx).attr("y", yC - 4).attr("text-anchor", "middle").text(R().pct(top.dollars / total, 0));
        svg.append("text").attr("class", `pl-band-pct-s${on}`).attr("x", cx).attr("y", yC + 13).attr("text-anchor", "middle").text("of open AR");
      }
    }
  }

  function tipHtml(o, i) {
    const rows = ageRows(o), extra = extraText(o);
    return `<div class="tt-title">${i + 1}. ${R().esc(o.label)}</div>
      <div class="pl-tt-sub">${R().esc(countText(o))} · ${R().usd(o.dollars)}</div>
      ${o.flag ? `<div class="pl-tt-flag">${R().esc(o.flag)}</div>` : ""}
      ${rows.length ? `<div class="pl-tt-h">${R().esc(ageTitle(o))}</div><table>${rows.map((r) => `<tr><td>${R().esc(r.label)}</td><td>${R().num(r.n)} (${R().pct(r.share, 0)})</td></tr>`).join("")}</table>` : ""}
      ${o.bandNote ? `<div class="pl-tt-note">${R().esc(o.bandNote)}</div>` : ""}
      ${extra ? `<div class="pl-tt-note">${R().esc(extra)}</div>` : ""}`;
  }

  function detailHtml(o) {
    const rows = ageRows(o).filter((r) => r.n), extra = extraText(o);
    const age = rows.length ? `<div class="pl-age"><span class="pl-age-h">${R().esc(ageTitle(o))}</span>${rows.map((r) => `<span class="pl-age-i"><b>${R().esc(r.label)}</b> ${R().num(r.n)} (${R().pct(r.share, 0)})</span>`).join("")}</div>` : "";
    const notes = [o.bandNote, extra].filter(Boolean).map((t) => R().esc(t)).join(". ");
    return `${o.flag ? `<p class="pl-drill-flag">${R().esc(o.flag)}</p>` : ""}${age}${notes ? `<p class="pl-drill-note">${notes}.</p>` : ""}`;
  }

  let last = null;
  const BAND_H = 150;
  function draw(host) {
    const D = R().DATA;
    const out = compute(S.hospital);
    last = out;
    const payer = out.stages.find((o) => o.id === "payer");
    const where = S.hospital ? R().esc(S.hospital) : D.meta.system ? R().esc(D.meta.system) : "";
    const hosp = cube("ar").dims.find((d) => d.id === "hospital").values;
    const ties = Math.abs(out.sum.dollars - out.total.dollars) < 1 && out.sum.accounts === out.total.accounts;
    const flagged = out.stages.filter((o) => o.flag).length;
    const span = (gi) => out.stages.filter((o) => o.group === gi).length;
    host.innerHTML = `
      <div class="pl-head">
        <div class="pl-head-t">
          <div class="eyebrow">Where every account is today · ${where} · ${R().date(D.meta.as_of)}</div>
          <h2 class="pl-title">${R().num(out.total.accounts)} open accounts worth ${R().usd(out.total.dollars, 1)}; ${R().pct(out.total.dollars ? payer.dollars / out.total.dollars : 0, 0)} of the dollars wait on a payer decision</h2>
          <p class="pl-sub">The band's height is the dollars waiting at each step, from visits on the schedule to credit balances.${flagged ? ` Orange marks the ${flagged} steps that are building up or above their norm.` : ""} Select one or more steps to filter the account list below.</p>
        </div>
        <div class="filter-pick pl-pick${S.hospital ? " has-value" : ""}"><label for="plHosp">${R().ic("filter")}<span>Hospital</span></label>
          <select id="plHosp"><option value="">All hospitals</option>${hosp.map((h) => `<option value="${R().esc(h)}"${h === S.hospital ? " selected" : ""}>${R().esc(h)}</option>`).join("")}</select>
        </div>
      </div>
      <div class="pl-band-wrap"><div class="pl-band" style="--n:${out.stages.length};--band-h:${BAND_H}px">
        <div class="pl-phases">${GROUPS.map((g, gi) => `<span class="pl-phase" style="grid-column: span ${span(gi)}">${R().esc(g)}</span>`).join("")}</div>
        <div class="pl-band-body">
          <div class="pl-band-svg"></div>
          <div class="pl-cols">${out.stages.map((o, i) => stageHtml(o, i, picked(o.id))).join("")}</div>
        </div>
      </div></div>
      <p class="pl-caption">${ties ? `The nine account steps, care and documentation through close, add up to the open AR in Explore for ${S.hospital ? R().esc(S.hospital) : "all hospitals"}, ${R().num(out.total.accounts)} accounts and ${R().usd(out.total.dollars, 1)}.` : `The nine account steps hold ${R().num(out.sum.accounts)} accounts and ${R().usd(out.sum.dollars, 1)} of the ${R().num(out.total.accounts)} accounts and ${R().usd(out.total.dollars, 1)} open.`} The three front-end steps count visits and work items before service, outside that total.</p>`;
    const sysMax = S.hospital ? d3.max(compute("").stages.filter((o) => !o.systemOnly), (o) => o.dollars) || 0 : 0;
    try { drawBand(host.querySelector(".pl-band-svg"), out.stages, out.total.dollars, BAND_H, sysMax); } catch (e) { console.error(e); }
    const tabN = document.getElementById("opsTabPipelineN");
    if (tabN && !S.hospital) tabN.textContent = `${R().num(out.total.accounts)} accounts`;
    host.querySelector("#plHosp").addEventListener("change", (ev) => setHospital(ev.target.value));
    host.querySelectorAll(".pl-stage").forEach((b) => {
      b.addEventListener("click", () => {
        R().hideTip();
        if (WL()) WL().toggleStep(b.dataset.stage);
      });
      const o = out.stages.find((x) => x.id === b.dataset.stage);
      const tip = tipHtml(o, out.stages.indexOf(o));
      b.addEventListener("mouseenter", (ev) => R().showTip(ev, tip));
      b.addEventListener("mousemove", (ev) => R().moveTip(ev));
      b.addEventListener("mouseleave", () => R().hideTip());
      R().bindAsk(b, {
        kind: "Pipeline step", title: o.label, sub: `${R().num(o.accounts)} ${o.unit} · ${R().usd(o.dollars)}`,
        context: `Pipeline step ${o.label}${S.hospital ? ` at ${S.hospital}` : ""}: ${R().num(o.accounts)} ${o.unit}, ${R().usd(o.dollars)}. ${o.bandNote || ""}. ${o.flag || ""} Data as of ${D.meta.as_of}.`,
        prompts: [`Why are accounts waiting at ${o.label.toLowerCase()}?`, `Which accounts at ${o.label.toLowerCase()} should we work first?`, `How has ${o.label.toLowerCase()} changed over the last quarter?`],
      });
    });
  }

  // ---- render hook and API ------------------------------------------------------------------------------------------
  let loadErr = "";
  function render() {
    const host = document.getElementById("opsPipeline");
    if (!host) return;
    if (window.RCM_EXPLORE) { try { draw(host); } catch (e) { console.error(e); host.innerHTML = ""; } return; }
    host.innerHTML = `<div class="pl-head"><div class="pl-head-t"><div class="eyebrow">Where every account is today</div><p class="pl-sub">${loadErr ? R().esc(loadErr) : "Loading the accounts at each step"}</p></div></div>`;
    if (loadErr) return;
    R().loadExplore().then(() => { if (R().STATE.view === "operations") render(); }).catch((e) => { loadErr = e.message || String(e); render(); });
  }
  R().onRender("operations", render);

  // The hospital filters the band and the account list together.
  function setHospital(h) {
    if (h === S.hospital) return;
    S.hospital = h || "";
    const host = document.getElementById("opsPipeline");
    if (host && window.RCM_EXPLORE) draw(host);
    if (WL()) WL().reload();
  }

  window.RCMPipeline = {
    stages(hospital) {
      if (!window.RCM_EXPLORE) return [];
      return compute(hospital || "").stages.map((o) => ({ id: o.id, label: o.label, group: GROUPS[o.group], accounts: o.accounts, dollars: o.dollars, unit: o.unit, flag: o.flag }));
    },
    load() { return R().loadExplore().then(() => window.RCMPipeline.stages()); },
    defs() { return { stages: STAGES, groups: GROUPS }; },
    current() { if (!last && window.RCM_EXPLORE) last = compute(S.hospital); return last; },
    hospital() { return S.hospital; },
    setHospital,
    detailHtml,
    extraText,
    markSteps(ids) {
      document.querySelectorAll("#opsPipeline .pl-stage").forEach((b) => {
        const on = ids.includes(b.dataset.stage);
        b.classList.toggle("is-on", on);
        b.setAttribute("aria-pressed", String(on));
      });
    },
  };
})();
