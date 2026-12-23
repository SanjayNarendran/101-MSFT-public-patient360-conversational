/* Account drawer: the account's journey across the teams, its facts, the model's view of it, its timeline from service
   to today, and for the Epic patients the chart evidence (diagnoses, notes and reports, labs). Opened with
   RCMDrawer.open(accountId, fallback, { focus: "patient" | "encounter" | "claim", claim }) opens it at the patient, the
   encounter or one claim. About 2,500 accounts ship with the app (assets/accounts.js); any other account comes from the
   server in the same shape, and the server adds the encounter and the claims to the ones that ship. */
(function () {
  "use strict";
  const R = () => window.RCM;
  const el = () => document.getElementById("acctDrawer");
  const isOpen = () => el().classList.contains("on");

  function row(k, v) { return v == null || v === "" ? "" : `<div><dt>${R().esc(k)}</dt><dd>${v}</dd></div>`; }

  const fetched = {};
  const lookup = (id) => R().accounts()[String(id)] || fetched[String(id)];

  function open(id, fallback, opts) {
    const a = lookup(id);
    const chat = window.RCM_CHAT;
    if (!a && /^[45]\d{9}$/.test(String(id)) && chat && chat.exploreAccount && chat.dataMode() !== "file") {
      document.getElementById("acctTitle").innerHTML = `<span class="acct-eyebrow">Account ${R().esc(String(id))}</span><span class="acct-name">${R().esc((fallback && fallback.patient_name) || "Loading the account")}</span>`;
      document.getElementById("acctBody").innerHTML = `<p class="acct-empty">Loading the account from the server.</p>`;
      show();
      const want = String(id);
      chat.exploreAccount(id).then((acc) => {
        fetched[want] = acc;
        if (isOpen()) render(want, fallback, opts);
      }).catch(() => { if (isOpen()) render(want, fallback, opts); });
      return;
    }
    render(id, fallback, opts);
    // the accounts that ship with the app have no claims or encounter: the server adds them
    if (a && !a.claims && !a.claimsAsked && chat && chat.exploreAccount && chat.dataMode() !== "file") {
      a.claimsAsked = true;
      const want = String(id);
      chat.exploreAccount(id).then((acc) => {
        a.claims = acc.claims || [];
        a.csn = acc.csn;
        if (isOpen() && shown === want) render(want, fallback, opts);
      }).catch(() => {});
    }
  }

  let shown = null;
  function claimsHtml(a) {
    const e = R().esc;
    if (!a.claims) return "";
    if (!a.claims.length) return `<h4 data-acct-claims>Claims</h4><p class="acct-empty">No claim has gone out on this account yet.</p>`;
    return `<h4 data-acct-claims>Claims</h4>
      <table class="data-table compact acct-claims"><thead><tr><th>Claim</th><th>Sent</th><th>Status</th><th class="num">Billed</th><th class="num">Paid</th></tr></thead>
      <tbody>${a.claims.map((c) => `<tr data-claim="${e(String(c.id))}"><td><span class="mono">${e(String(c.id))}</span><small>${e(c.kind)} · ${e(c.form || "")}</small></td>
        <td>${R().date(c.submitted)}</td><td>${e(c.status || "")}${c.denied && c.carc ? `<small>${e(c.carc)}${c.category ? `, ${e(c.category.toLowerCase())}` : ""}</small>` : ""}</td>
        <td class="num">${R().usdFull(c.billed)}</td><td class="num">${R().usdFull(c.paid)}</td></tr>`).join("")}</tbody></table>`;
  }
  // a link from the account list lands on its part of the panel: the patient, the encounter or the claim
  function focusOn(body, opts) {
    if (!opts || !opts.focus) return;
    let el = null;
    if (opts.focus === "claim") {
      el = (opts.claim != null && body.querySelector(`[data-claim="${CSS.escape(String(opts.claim))}"]`)) || body.querySelector("[data-acct-claims]");
      if (el && el.matches("tr")) { el.classList.add("is-focus"); el = el.closest("table").previousElementSibling || el; }
    } else if (opts.focus === "encounter") el = body.querySelector("[data-acct-facts]");
    const scroller = body.closest(".acct-drawer-body, .drawer-body") || body;
    if (el) requestAnimationFrame(() => el.scrollIntoView({ block: "start", behavior: "smooth" }));
    else if (scroller.scrollTo) scroller.scrollTo({ top: 0 });
  }

  function render(id, fallback, opts) {
    const a = lookup(id);
    shown = String(id);
    const e = R().esc;
    document.getElementById("acctTitle").innerHTML = a
      ? `<span class="acct-eyebrow">${e(a.bill === "PB" ? "Professional visit" : "Hospital account")} ${e(String(a.id))}${a.linked ? ` · <span class="badge-linked">Epic chart</span>` : ""}</span><span class="acct-name">${e(a.name)}</span><span class="acct-sub">MRN ${e(a.mrn)}${a.csn ? ` · Encounter ${e(String(a.csn))}` : ""} · ${e(a.age)} ${e(a.sex)} · ${e(R().facName(a.fac))}</span>`
      : `<span class="acct-eyebrow">Item ${e(String(id))}</span><span class="acct-name">${e((fallback && fallback.patient_name) || "Scheduled visit")}</span>`;
    const body = document.getElementById("acctBody");
    const acts = window.RCMActions && typeof window.RCMActions.renderForAccount === "function";
    const actSlot = acts ? `<div class="acct-act-wrap"><h4 class="acct-act-h">Suggested actions</h4><div class="acct-act-slot" data-acct-act></div></div>` : "";
    if (!a) {
      body.innerHTML = `${actSlot}<p class="acct-empty">${fallback ? `${e(fallback.service || "")} ${e(fallback.service_desc || "")} for ${e(fallback.payer || "")} on ${R().date(fallback.service_date)}. ${e(fallback.reason || "")}.` : ""}</p>
        <p class="acct-empty">Copilot can look this up in the full data.</p>
        <div class="fd-actions"><button type="button" class="btn btn-ink" data-acct-ask>Ask Copilot about this item</button></div>`;
      body.querySelector("[data-acct-ask]").addEventListener("click", () => askAbout(id, fallback));
      const s0 = body.querySelector("[data-acct-act]");
      if (s0) { try { window.RCMActions.renderForAccount(s0, id); } catch (err) { s0.innerHTML = ""; } }
      show();
      return;
    }
    const risk = a.risk ? `<div class="acct-pred">
        <div class="acct-pred-k">Denial risk</div><div class="acct-pred-v ${a.risk.p >= 0.35 ? "bad" : ""}">${R().pct(a.risk.p, 0)}</div>
        <div class="acct-pred-n">${a.risk.cat ? `Most likely ${e(a.risk.cat.toLowerCase())}. ` : ""}${a.risk.fix ? `${e(a.risk.fix)} brings it to ${R().pct(a.risk.after, 0)}.` : ""} ${e(a.risk.stage || "")}</div></div>` : "";
    const ap = a.appeal ? `<div class="acct-pred"><div class="acct-pred-k">Chance of recovery</div><div class="acct-pred-v">${R().pct(a.appeal.p, 0)}</div>
        <div class="acct-pred-n">Expected ${R().usd(a.appeal.exp)}; ${a.appeal.days >= 0 ? `${a.appeal.days} days left to appeal` : "appeal window passed"}.</div></div>` : "";
    const pr = a.prop ? `<div class="acct-pred"><div class="acct-pred-k">Patient pays</div><div class="acct-pred-v">${R().pct(a.prop.p, 0)}</div><div class="acct-pred-n">${e(a.prop.seg)}.</div></div>` : "";
    const flags = [a.cdi ? `Possible ${e(a.cdi.toLowerCase())} not documented or not coded` : "", a.missing ? "Service documented, no charge posted" : ""].filter(Boolean);
    const ev = a.ev || null;
    const evid = ev ? `
      <h4>Chart evidence</h4>
      ${ev.diagnoses && ev.diagnoses.length ? `<div class="acct-sub-h">Diagnoses on the visit</div><ul class="acct-dx">${ev.diagnoses.map((d) => `<li><span class="mono">${e(d.code)}</span> ${e(d.name)}${d.primary ? " <i>principal</i>" : ""}</li>`).join("")}</ul>` : ""}
      ${ev.supplement ? `<div class="acct-supp"><div class="acct-sub-h">${e(ev.supplement.source)}</div><p>${e(ev.supplement.text)}</p><p class="acct-code">Suggested query: ${e(ev.supplement.suggested_code)}</p></div>` : ""}
      ${ev.documents && ev.documents.length ? `<div class="acct-sub-h">Notes and reports</div>${ev.documents.map((d) => `<div class="acct-doc"><div class="acct-doc-h"><b>${e(d.title)}</b><span>${e(d.type)} · ${R().date(d.date)} · ${e(d.author || "")}${d.scanned ? " · scanned" : ""}</span></div>${d.snippet ? `<p>${e(d.snippet)}</p>` : ""}</div>`).join("")}` : ""}
      ${ev.labs && ev.labs.length ? `<div class="acct-sub-h">Results during the visit</div><ul class="acct-labs">${ev.labs.map((l) => `<li>${e(l.name)} <b>${e(l.value)}</b> ${e(l.unit || "")}</li>`).join("")}</ul>` : ""}` : (a.linked ? "" : `<p class="acct-note">This account is part of the system-scale volume and has no chart in the Epic data. Accounts marked Epic chart link to the patient's notes, reports and results.</p>`);
    body.innerHTML = `
      ${flags.length ? `<div class="acct-flags">${flags.map((f) => `<span>${f}</span>`).join("")}</div>` : ""}
      ${actSlot}
      <h4 class="aj-h">The account's journey</h4>
      <div class="aj" data-aj></div>
      <h4 data-acct-facts>Facts</h4>
      <dl class="acct-facts">
        ${row("Encounter (CSN)", a.csn ? `<span class="mono">${e(String(a.csn))}</span>` : a.claims ? `<span class="acct-muted">None in the Epic data; this account is part of the generated volume</span>` : "")}
        ${row("Service", e(a.svc))}
        ${row("Class", `${e(a.cls)} · ${e(a.sl)}`)}
        ${row(a.cls === "Inpatient" ? "Stay" : "Date", a.cls === "Inpatient" ? `${R().date(a.admit)} to ${R().date(a.disch)} (${a.los} days)` : R().date(a.admit))}
        ${row("Attending", e(a.att || ""))}
        ${row("Payer", `${e(a.payer)} · ${e(a.plan)}`)}
        ${row("Authorization", e(a.auth))}
        ${row("Eligibility", a.elig ? "Verified" : `<span class="bad">Not verified</span>${a.reg ? `; ${e(a.reg.toLowerCase())}` : ""}`)}
        ${row("Charges", R().usdFull(a.gross))}
        ${row("Expected payment", R().usdFull(a.exp))}
        ${row("Patient share", R().usdFull(a.pr))}
        ${row("Status today", e(a.status))}
        ${row("Balance", `${R().usdFull(a.bal)}${a.ptbal ? ` (patient ${R().usdFull(a.ptbal)})` : ""}`)}
      </dl>
      ${claimsHtml(a)}
      ${risk || ap || pr ? `<h4>What the models say</h4><div class="acct-preds">${risk}${ap}${pr}</div>` : ""}
      <h4>Timeline</h4>
      <ol class="acct-tl">${(a.timeline || []).map((t) => `<li><span class="acct-tl-d">${R().date(t.d)}</span><span class="acct-tl-e">${e(t.e)}</span></li>`).join("")}</ol>
      ${evid}
      <div class="fd-actions acct-actions">
        <button type="button" class="btn btn-ink" data-acct-ask>Ask Copilot about this account</button>
        ${/Denied/.test(a.status) || (a.timeline || []).some((t) => /^Denied/.test(t.e)) ? `<button type="button" class="btn" data-acct-appeal>Draft an appeal letter</button>` : ""}
      </div>`;
    body.querySelector("[data-acct-ask]").addEventListener("click", () => askAbout(a.id));
    const aj = body.querySelector("[data-aj]");
    try { drawJourney(aj, a, fallback && (fallback.hold_reason || fallback.hold)); } catch (err) { console.error(err); aj.previousElementSibling.remove(); aj.remove(); }
    const slot = body.querySelector("[data-acct-act]");
    if (slot) {
      try { window.RCMActions.renderForAccount(slot, a); } catch (err) { slot.innerHTML = ""; }
    }
    const apb = body.querySelector("[data-acct-appeal]");
    if (apb) apb.addEventListener("click", () => askAbout(a.id, null, `Draft an appeal letter for account ${a.id} using the chart evidence. Keep it as a draft for review.`));
    show();
    focusOn(body, opts);
  }

  // ---- the account's journey: a swim lane per player, the steps so far on a date axis, today and the next step -------
  const LANES = ["Patient", "Patient access", "Clinical team and CDI", "HIM coding", "Billing and clearinghouse", "Payer", "Denials and appeals", "Patient financial services"];
  const LN = { pt: 0, pa: 1, cl: 2, him: 3, bill: 4, payer: 5, den: 6, pfs: 7 };
  const CARE = /^(Admitted|Service|Discharged)/;

  function laneFor(e) {
    if (CARE.test(e) || /^CDI query/.test(e)) return LN.cl;
    if (/^Appeal/.test(e)) return LN.den;
    if (/^(Paid|Denied|Corrected claim paid|Duplicate|Overturned|Upheld)/.test(e)) return LN.payer;
    if (/statement|^Bill patient|^Transferred to|Payment plan|write-off|Write-off/i.test(e)) return LN.pfs;
    return LN.bill;
  }
  const money = (m) => R().usd(Number(String(m).replace(/[$,]/g, "")));
  function shortLabel(e) {
    let m;
    if (/^Admitted/.test(e)) return "Admitted";
    if ((m = e.match(/^Discharged after (\d+) days?/))) return "Discharged";
    if (/^Service$/.test(e)) return "Service";
    if ((m = e.match(/^CDI query: (.*)/))) return `CDI query, ${m[1].toLowerCase()}`;
    if (/rejected by clearinghouse/.test(e)) return "Claim rejected";
    if (/\(edit hold\)/.test(e)) return "Claim after edit hold";
    if (/^Original claim/.test(e)) return "Claim sent";
    if (/^Corrected claim paid/.test(e)) return "Corrected claim paid";
    if (/^Corrected claim/.test(e)) return "Corrected claim";
    if (/^Secondary claim/.test(e)) return "Secondary claim";
    if ((m = e.match(/^Paid (\$[\d,.]+)/))) return `Paid ${money(m[1])}`;
    if ((m = e.match(/^Denied (CO-\w+)/))) return `Denied ${m[1]}`;
    if (/^Denied/.test(e)) return "Denied";
    if (/^Appeal window missed/.test(e)) return "Appeal window missed";
    if (/^Appeal/.test(e)) return "Appeal sent";
    if (/^Overturned/.test(e)) return "Overturned";
    if (/^Upheld/.test(e)) return "Upheld";
    if ((m = e.match(/statement (\$[\d,.]+)/i))) return `Statement ${money(m[1])}`;
    if (/^Bill patient|^Transferred to/.test(e)) return "Billed to patient";
    if (/write-off/i.test(e)) return "Written off";
    if (/^Duplicate/.test(e)) return "Duplicate";
    if (/^Void/.test(e)) return "Void sent";
    return e.length > 24 ? `${e.slice(0, 23)}…` : e;
  }
  const isBad = (e) => /^Denied|rejected|^Upheld|window missed/.test(e);
  const DAY = 864e5;
  const dayOf = (s) => R().parseDate(String(s).slice(0, 10));

  function journeyModel(a, hold) {
    const D = R().DATA, asOf = R().parseDate(D.meta.as_of);
    const steps = [];
    (a.timeline || []).forEach((t) => {
      const lane = laneFor(t.e), label = shortLabel(t.e), d = dayOf(t.d), prev = steps[steps.length - 1];
      if (prev && +prev.d === +d && prev.lane === lane && prev.label === label) { prev.full += `; ${t.e}`; return; }
      steps.push({ d, lane, label, full: t.e, bad: isBad(t.e), kind: "done" });
    });
    const start = steps.find((s) => CARE.test(s.full)) ? steps.find((s) => CARE.test(s.full)).d : a.admit ? dayOf(a.admit) : (steps[0] || {}).d;
    const out = [];
    const inferredNotes = [];
    if (start) {
      const authOk = !a.auth || /approved|not required/i.test(a.auth);
      const parts = ["Registered", a.elig ? "" : "eligibility not verified", a.auth && /approved/i.test(a.auth) ? "authorized" : authOk ? "" : `authorization ${String(a.auth).toLowerCase()}`].filter(Boolean);
      out.push({ d: start, lane: LN.pa, label: parts.join(", "), full: `Registration and eligibility check before service${a.elig ? "" : `; eligibility not verified${a.reg ? `, ${a.reg.toLowerCase()}` : ""}`}${a.auth ? `; authorization ${String(a.auth).toLowerCase()}` : ""}`, kind: "inf", bad: !a.elig || !authOk });
      inferredNotes.push("registration");
    }
    const firstClaim = steps.findIndex((s) => s.lane === LN.bill);
    const careIdx = steps.map((s, i) => (CARE.test(s.full) && (firstClaim < 0 || i < firstClaim) ? i : -1)).filter((i) => i >= 0);
    const careEnd = careIdx.length ? careIdx[careIdx.length - 1] : -1;
    const charged = !/No charges posted|Charges not yet posted/.test(a.status || "") && a.gross > 0;
    steps.forEach((s, i) => {
      if (i === firstClaim) { out.push({ d: s.d, lane: LN.him, label: "Coded", full: "Coding finished before the claim", kind: "inf" }); inferredNotes.push("coding"); }
      out.push(s);
      if (i === careEnd && charged) { out.push({ d: s.d, lane: LN.cl, label: "Charges posted", full: "Charges posted after the service", kind: "inf" }); inferredNotes.push("charges"); }
    });
    if (careEnd < 0 && charged && start) { out.splice(1, 0, { d: start, lane: LN.cl, label: "Charges posted", full: "Charges posted after the service", kind: "inf" }); inferredNotes.push("charges"); }

    // where the account sits today and what comes next
    const st = a.status || "", lastDone = [...out].reverse().find((s) => s.kind === "done") || out[out.length - 1];
    const since = lastDone ? Math.max(0, Math.round((asOf - lastDone.d) / DAY)) : null;
    const payer = (D.payers || []).find((p) => p.payer === a.payer || p.short === a.payer || p.short === a.plan);
    const lastOf = (re) => [...out].reverse().find((s) => s.kind === "done" && re.test(s.full));
    let holder = null, next = null, basis = "";
    if (/Billed, awaiting payer/.test(st)) {
      holder = { lane: LN.payer, who: a.payer || "the payer" };
      const claim = lastOf(/claim/i);
      if (payer && claim) {
        const due = new Date(+claim.d + payer.days_to_pay * DAY);
        next = due > asOf ? { lane: LN.payer, label: "Payer decision", say: "the payer's decision", d: due, full: `Expected by ${R().date(due)}, ${payer.days_to_pay} days after the claim (this payer's median)` }
          : { lane: LN.payer, label: "Payer decision", say: "the payer's decision, already later than usual", full: `This payer's median is ${payer.days_to_pay} days; the claim went out ${Math.round((asOf - claim.d) / DAY)} days ago` };
        basis = "payer";
      } else next = { lane: LN.payer, label: "Payer decision", say: "the payer's decision", full: "The payer's decision on the claim" };
    } else if (/Denied/.test(st)) {
      holder = { lane: LN.den, who: "the denials and appeals team" };
      const lastE = lastDone ? lastDone.full : "";
      if (/^Appeal sent|^Corrected claim|^Secondary claim/.test(lastE)) next = { lane: LN.payer, label: /^Appeal/.test(lastE) ? "Appeal decision" : "Payer answer", say: /^Appeal/.test(lastE) ? "the payer's decision on the appeal" : "the payer's answer to the corrected claim", full: "The payer's answer" };
      else if (a.appeal && a.appeal.days >= 0) next = { lane: LN.den, label: "Appeal deadline", say: "the appeal deadline", d: new Date(+asOf + a.appeal.days * DAY), full: `${a.appeal.days} days left to appeal` };
      else next = { lane: LN.den, label: "Rework or write off", say: "a rework or a write-off, since the appeal window has passed", full: "The appeal window has passed" };
    } else if (/^Patient balance|^Payment plan/.test(st)) {
      holder = { lane: LN.pt, who: "the patient" };
      const stmt = lastOf(/statement/i);
      if (stmt) {
        let due = new Date(+stmt.d + 30 * DAY);
        while (due <= asOf) due = new Date(+due + 30 * DAY);
        next = { lane: LN.pfs, label: /^Payment plan/.test(st) ? "Plan payment" : "Next statement", say: /^Payment plan/.test(st) ? "another plan payment" : "another statement", d: due, full: `About ${R().date(due)}, on a 30-day statement cycle` };
        basis = basis || "cycle";
      } else next = { lane: LN.pfs, label: "Next statement", say: "another statement", full: "The next statement to the patient" };
    } else if (/statement pending/.test(st)) {
      holder = { lane: LN.pfs, who: "patient financial services" };
      next = { lane: LN.pt, label: "First statement", say: "the first statement to the patient", full: "The first statement to the patient" };
    } else if (/underpayment/i.test(st)) {
      holder = { lane: LN.den, who: "the underpayment team" };
      next = { lane: LN.payer, label: "Variance paid", say: "the payer paying the contract variance, or an appeal", full: "The payer pays the contract variance, or it is appealed" };
    } else if (/Secondary pending/.test(st)) {
      holder = { lane: LN.payer, who: "the secondary payer" };
      next = { lane: LN.payer, label: "Secondary decision", say: "the secondary payer's decision", full: "The secondary payer's decision" };
    } else if (/Credit balance/.test(st)) {
      holder = { lane: LN.pfs, who: "patient financial services" };
      next = { lane: LN.pt, label: "Refund", say: "the refund", full: "Refund of the credit balance" };
    } else if (/Unbilled/.test(st)) {
      const h = a.hold || hold || "";
      const lane = /CDI|Charge review/i.test(h) || (!h && a.cdi) ? LN.cl : /Claim edit|Within bill hold/i.test(h) ? LN.bill : LN.him;
      holder = { lane, who: lane === LN.cl ? "the clinical team and CDI" : lane === LN.bill ? "billing" : "HIM coding", hold: h, unknown: !h && !a.cdi };
      next = { lane: LN.bill, label: "Claim", say: `the claim to ${a.payer || "the payer"}`, full: `Claim to ${a.payer || "the payer"} once the hold clears` };
    } else if (/No charges posted|Charges not yet posted/.test(st)) {
      holder = { lane: LN.cl, who: "the clinical department" };
      next = { lane: LN.cl, label: "Charge posted", say: "posting the charge", full: "The documented service gets its charge" };
    }
    return { out, holder, next, since, asOf, inferredNotes, basis, payer };
  }

  function drawJourney(host, a, hold) {
    const m = journeyModel(a, hold);
    if (!m.out.length) { host.innerHTML = `<p class="aj-note">The account has no recorded steps yet.</p>`; return; }
    const W = 576, labW = 166, laneH = 32, top = 34, plotL = labW + 14, plotR = W - (m.next ? 96 : 60);
    const H = top + LANES.length * laneH + 36;
    // x: one slot per step, spaced by the log of the days between them, then today and the next step
    const slots = m.out.map((s) => ({ s, d: s.d }));
    const nowSlot = { now: true, d: m.asOf };
    slots.push(nowSlot);
    if (m.next) slots.push({ next: true, d: m.next.d || null });
    const raw = [0];
    for (let i = 1; i < slots.length; i++) {
      const a0 = slots[i - 1].d, a1 = slots[i].d;
      const days = a0 && a1 ? Math.max(0, (a1 - a0) / DAY) : 20;
      raw.push(raw[i - 1] + 22 + 12 * Math.log2(1 + days));
    }
    const span = raw[raw.length - 1] || 1;
    const xs = raw.map((v) => plotL + 6 + (v / span) * (plotR - plotL - 6));
    const y = (lane) => top + lane * laneH + laneH / 2 + 5;
    const e = R().esc;
    const used = new Set(m.out.map((s) => s.lane));
    if (m.holder) used.add(m.holder.lane);
    if (m.next) used.add(m.next.lane);
    let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="The account's journey across the teams">
      <defs><marker id="ajArr" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path class="arrow" d="M0,0 L8,4 L0,8 z"/></marker>
      <marker id="ajArrN" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path class="arrow next" d="M0,0 L8,4 L0,8 z"/></marker></defs>`;
    LANES.forEach((l, i) => {
      svg += `<rect class="lane-bg${i % 2 ? " alt" : ""}" x="0" y="${top + i * laneH}" width="${W}" height="${laneH}"/>`;
      svg += `<text class="lane-l${m.holder && m.holder.lane === i ? " on" : ""}" x="4" y="${top + i * laneH + laneH / 2 + 4}"${used.has(i) ? "" : ` opacity="0.6"`}>${e(l)}</text>`;
    });
    const axisY = top + LANES.length * laneH;
    svg += `<line class="ax" x1="${plotL}" x2="${W - 4}" y1="${axisY}" y2="${axisY}"/>`;
    const holderLane = m.holder ? m.holder.lane : (m.out[m.out.length - 1] || {}).lane || 0;
    const pts = slots.map((sl, i) => ({ x: xs[i], y: sl.now ? y(holderLane) : sl.next ? y(m.next.lane) : y(sl.s.lane), lane: sl.now ? holderLane : sl.next ? m.next.lane : sl.s.lane, sl }));
    // handoff arrows between consecutive steps
    const path = (p, q) => (Math.abs(p.y - q.y) < 1 ? `M${p.x},${p.y} L${q.x},${q.y}` : `M${p.x},${p.y} C${(p.x + q.x) / 2},${p.y} ${(p.x + q.x) / 2},${q.y} ${q.x},${q.y}`);
    for (let i = 1; i < pts.length; i++) {
      const p = pts[i - 1], q = pts[i];
      if ((q.sl.now && !m.holder) || (p.sl.now && !m.holder)) continue;
      const cls = q.sl.next ? "edge next" : (p.sl.s && p.sl.s.kind === "inf") || (q.sl.s && q.sl.s.kind === "inf") ? "edge inf" : "edge";
      const dx = q.x - p.x, r0 = Math.min(5, dx / 3), r1 = Math.min(q.sl.now ? 11 : 7, dx / 3);
      const arrow = Math.hypot(dx, q.y - p.y) > 26 ? ` marker-end="url(#${q.sl.next ? "ajArrN" : "ajArr"})"` : "";
      svg += `<path class="${cls}" d="${path({ x: p.x + r0, y: p.y }, { x: q.x - (arrow ? r1 : 5), y: q.y })}"${arrow}/>`;
    }
    // today: a line across the lanes and who holds the account
    const nowI = slots.indexOf(nowSlot), nx = xs[nowI];
    const nowTxt = m.holder && m.holder.unknown ? `Today, ${m.since != null ? `${R().num(m.since)} days ` : ""}unbilled` : m.holder ? `Today, ${m.since != null ? `${R().num(m.since)} days ` : ""}with ${m.holder.who}` : `Today, ${R().dateShort(m.asOf)}`;
    svg += `<line class="now-line" x1="${nx}" x2="${nx}" y1="${top - 8}" y2="${axisY}"/>`;
    const nowW = nowTxt.length * 6.3;
    svg += `<text class="now-l" x="${nx + 4 + (nx + nowW > W ? -nowW - 8 : 0)}" y="${top - 13}">${e(nowTxt)}</text>`;
    // labels sit above their node; a label is skipped when it would run into another label or node in its lane
    const taken = {};
    pts.forEach((p) => { (taken[p.lane] = taken[p.lane] || []).push([p.x - 6, p.x + 6]); });
    const fits = (lane, x0, x1) => x0 >= plotL - 4 && x1 <= W - 2 && !(taken[lane] || []).some(([a0, a1]) => x0 < a1 && x1 > a0);
    const label = (p, text, cls) => {
      const w = text.length * 6.2 + 2;
      const ly = p.y - 9;
      const lane = `${p.lane}l`;
      if (fits(lane, p.x - 4, p.x - 4 + w)) { (taken[lane] = taken[lane] || []).push([p.x - 4, p.x - 4 + w + 6]); return `<text class="node-l ${cls}" x="${p.x - 4}" y="${ly}">${e(text)}</text>`; }
      if (fits(lane, p.x + 4 - w, p.x + 4)) { (taken[lane] = taken[lane] || []).push([p.x + 4 - w - 6, p.x + 4]); return `<text class="node-l ${cls}" x="${p.x + 4}" y="${ly}" text-anchor="end">${e(text)}</text>`; }
      return "";
    };
    // the next step and today first, so their labels win the space
    let nodes = "", labels = "";
    const rank = (p) => (p.sl.next ? 3 : p.sl.s && p.sl.s.bad && p.sl.s.kind !== "inf" ? 2 : p.sl.s && p.sl.s.kind === "done" ? 1 : 0);
    const order = pts.map((p, i) => i).sort((i, j) => rank(pts[j]) - rank(pts[i]) || pts[j].x - pts[i].x);
    order.forEach((i) => {
      const p = pts[i], sl = p.sl;
      if (sl.now) {
        if (m.holder) nodes += `<circle class="now-ring" cx="${p.x}" cy="${p.y}" r="9.5"/><circle class="node now" cx="${p.x}" cy="${p.y}" r="5.5"><title>${e(nowTxt)}</title></circle>`;
        return;
      }
      if (sl.next) {
        nodes += `<circle class="node next" cx="${p.x}" cy="${p.y}" r="5.5"><title>${e(m.next.full || m.next.label)}</title></circle>`;
        labels += label(p, m.next.label, "next");
        return;
      }
      const s = sl.s;
      nodes += `<circle class="node${s.kind === "inf" ? " inf" : ""}${s.bad && s.kind !== "inf" ? " bad" : ""}" cx="${p.x}" cy="${p.y}" r="${s.kind === "inf" ? 4.5 : 5}"><title>${e(R().date(s.d))}, ${e(s.full)}${s.kind === "inf" ? " (inferred)" : ""}</title></circle>`;
      labels += label(p, s.label, s.kind === "inf" ? "inf" : s.bad ? "bad" : "");
    });
    svg += nodes + labels;
    // date axis: a label under each dated step when there is room
    let lastX = -1e9, lastYear = null;
    slots.forEach((sl, i) => {
      if (!sl.d || sl.now) return;
      const x = xs[i];
      if (x - lastX < 46) return;
      const yr = sl.d.getFullYear();
      svg += `<line class="ax" x1="${x}" x2="${x}" y1="${axisY}" y2="${axisY + 4}"/>`;
      svg += `<text class="ax-l" x="${x}" y="${axisY + 16}" text-anchor="middle">${e(R().dateShort(sl.d))}</text>`;
      if (yr !== lastYear) svg += `<text class="ax-l" x="${x}" y="${axisY + 30}" text-anchor="middle">${yr}</text>`;
      lastX = x; lastYear = yr;
    });
    svg += `</svg>`;
    const h = m.holder, lastDone = [...m.out].reverse().find((s) => s.kind === "done");
    const nowText = h && h.unknown ? `Today the account is unbilled${m.since != null && lastDone ? `, ${R().num(m.since)} days after the last recorded step, ${e(lastDone.label.toLowerCase())} on ${e(R().date(lastDone.d))}` : ""}. This record has no hold reason, so the marker sits with coding, where most unbilled dollars wait.` : h ? `Today the account sits with <b>${e(h.who)}</b>${h.hold ? ` (${e(h.hold.toLowerCase())})` : ""}${m.since != null && lastDone ? `, ${R().num(m.since)} days after the last recorded step, ${e(lastDone.label.charAt(0).toLowerCase() + lastDone.label.slice(1))} on ${e(R().date(lastDone.d))}` : ""}.` : `The account is closed${lastDone ? `; the last recorded step was ${e(lastDone.label.charAt(0).toLowerCase() + lastDone.label.slice(1))} on ${e(R().date(lastDone.d))}` : ""}.`;
    const nextText = m.next ? ` Next comes ${e(m.next.say || m.next.label.toLowerCase())}${m.next.d ? `, around ${e(R().date(m.next.d))}` : ""}.` : "";
    const infN = [m.inferredNotes.includes("registration") ? "registration" : "", m.inferredNotes.includes("charges") ? "charge posting" : "", m.inferredNotes.includes("coding") ? "coding" : ""].filter(Boolean);
    const infL = infN.length > 1 ? `${infN.slice(0, -1).join(", ")} and ${infN[infN.length - 1]}` : infN[0] || "";
    const inf = infL ? `${infL.charAt(0).toUpperCase()}${infL.slice(1)} ${infN.length > 1 ? "are" : "is"} inferred from the account; the timeline records the other steps.` : "";
    const basis = m.basis === "payer" && m.payer ? ` The expected decision uses ${e(m.payer.short)}'s median of ${m.payer.days_to_pay} days to pay.` : m.basis === "cycle" ? " The next statement assumes a 30-day statement cycle." : "";
    host.innerHTML = `<p class="aj-now">${nowText}${nextText}</p>${svg}
      <p class="aj-note"><span class="aj-key"><i class="k-done"></i>Recorded</span><span class="aj-key"><i class="k-inf"></i>Inferred</span><span class="aj-key"><i class="k-next"></i>Expected next</span><br>${inf}${basis}</p>`;
  }

  function askAbout(id, fallback, prompt) {
    const a = lookup(id);
    const ctx = {
      kind: "Account", title: a ? `${a.name} · account ${a.id}` : `Item ${id}`,
      sub: a ? `${a.svc} · ${a.payer} · ${a.status}` : (fallback ? `${fallback.queue || ""}` : ""),
      context: a ? `Account ${a.id} (${a.bill}), patient ${a.name}, MRN ${a.mrn}, ${a.cls}, ${a.svc}, ${a.payer} ${a.plan}, charges ${a.gross}, expected ${a.exp}, status ${a.status}, balance ${a.bal}.` : `Work item ${id}: ${JSON.stringify(fallback || {})}`,
      prompt: prompt || (a ? `Explain account ${a.id}: what happened, what is owed, what the models predict and the next step.` : `Explain work item ${id} and the next step.`),
    };
    close();
    if (window.RCM_CHAT) window.RCM_CHAT.openWithContext(ctx);
  }

  // docked like Quick chat: the panel slides in and the page moves left to make room (html.has-acct)
  function show() { el().classList.add("on"); document.documentElement.classList.add("has-acct"); }
  function close() { el().classList.remove("on"); document.documentElement.classList.remove("has-acct"); }

  window.addEventListener("DOMContentLoaded", () => {
    document.getElementById("acctClose").addEventListener("click", close);
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && isOpen()) close(); });
  });
  window.RCMDrawer = { open, close };
})();
