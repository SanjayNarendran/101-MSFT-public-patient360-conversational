/* Action center on Operational Intelligence, the Agent actions tab (#opsActions). The operations agent builds candidate actions from the work queues, the
   findings, the underpayment pattern, the charge gaps, the scheduled visits and the chart evidence on Epic-linked
   accounts, and checks each one. A policy gates them by tier: routine actions may run on their own, the rest wait for a
   person. Every decision goes to the activity log, undo stays open for five minutes and Pause stops the agent.
   Submissions are simulated; statuses persist in localStorage. An action that covers several accounts can also be
   approved or rejected for some of them (store.runs), from the account panel or the account list under the tabs.
   window.RCMActions = { renderForAccount(el, account), list(), forAccount(id, filter), accounts(filter), pending(ids, filter),
   decide(ids, filter, verb, opts), types(), describe(filter), redraw() } serves the account drawer and the account list
   (assets/js/worklist.js). A filter is { kind: "any" | "type" | "action", id }. */
(function () {
  "use strict";
  const D = window.RCM_DATA;
  const R = window.RCM;
  if (!D || !R) return;
  const esc = R.esc;
  const KEY = "rcm-actions-v1";
  const UNDO_MS = 5 * 60 * 1000;
  const STEP_MS = 650;
  const ROWS_DEFAULT = 3;
  const ROWS_ALL = 60;
  const OPEN_GROUPS = 3;
  const AGENT = "Operations agent";

  // Manual minutes per item behind the hours-saved estimate (an assumption, stated in "How the agent works").
  const TYPES = {
    appeal: { name: "Appeal denials", short: "Appeal", per: "an appeal", min: 45, prompt: "Improve this appeal letter." },
    corrected: { name: "Send corrected claims", short: "Corrected claim", per: "a corrected claim", min: 15, prompt: "Check this corrected claim before it goes out." },
    elig: { name: "Re-verify eligibility", short: "Eligibility check", per: "an eligibility check", min: 7, prompt: "Which of these visits are most likely to have a coverage problem?" },
    auth: { name: "Request prior authorizations", short: "Prior authorization", per: "an authorization request", min: 25, prompt: "What should the clinical summary for this authorization include?" },
    status: { name: "Check claim status", short: "Claim status check", per: "a claim status check", min: 12, prompt: "Which of these claims should the team work first?" },
    under: { name: "Dispute underpayments", short: "Underpayment dispute", per: "a single-claim dispute", min: 30, prompt: "What else should go in this packet?" },
    charges: { name: "Post missing charges", short: "Post the charge", per: "a missing charge", min: 6, prompt: "How did these charges go missing, and how do we stop it happening again?" },
    cdi: { name: "Query attendings for documentation", short: "Physician query", per: "a physician query", min: 20, prompt: "Is this query compliant and non-leading?" },
    outreach: { name: "Reach out to patients", short: "Patient outreach", per: "a patient contact", min: 10, prompt: "Improve this message to patients." },
    refund: { name: "Refund credit balances", short: "Refund the credit", per: "a refund", min: 0, prompt: "What does the 60-day overpayment rule require for these credits?" },
    escalate: { name: "Escalate to payers", short: "Payer escalation", per: "a payer escalation", min: 120, prompt: "Improve this note to the payer representative." },
  };
  const SHORT = { "outreach-fa": "Financial assistance", "outreach-plans": "Payment plan offer", "refund-cms838": "Return on the CMS-838", "refund-apply": "Apply the credit" };
  const shortOf = (a) => SHORT[a.id] || TYPES[a.type].short;
  const MODES = [
    { id: "suggest", label: "Suggest only" },
    { id: "approve", label: "Act with approval" },
    { id: "auto", label: "Routine actions run on their own" },
  ];
  const REASONS = ["The evidence is incomplete", "Already worked in Epic", "Too small to work", "The contract says otherwise", "Another team owns it", "Other"];

  // --- stored state -------------------------------------------------------------------------------------------------
  function load() {
    const base = { mode: "approve", paused: false, pausedAt: 0, pausedBy: "", st: {}, runs: [], rseq: 0, edits: {}, log: [], seq: 0 };
    try { return Object.assign(base, JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (e) { return base; }
  }
  const store = load();
  if (!Array.isArray(store.runs)) store.runs = [];
  // An approval interrupted by a reload finishes its remaining steps at once.
  Object.values(store.st).concat(store.runs).forEach((st) => {
    if (st && st.s === "running") {
      while (st.steps.length < st.plan.length) st.steps.push({ t: Date.now(), label: st.plan[st.steps.length] });
      st.s = "sent";
    }
  });
  function save() { try { localStorage.setItem(KEY, JSON.stringify(store)); } catch (e) {} }
  const ui = { open: new Set(), more: new Set(), rows: new Set(), closed: new Set(), editing: null, draft: {}, rejecting: null, init: false };

  // --- helpers ------------------------------------------------------------------------------------------------------
  const ACC = () => window.RCM_ACCOUNTS || {};
  const acct = (id) => (id == null ? null : ACC()[String(id)] || null);
  const PAY = {}, PAYN = {};
  (D.meta.payers || []).forEach((p) => { PAY[p.short] = p; PAYN[p.name] = p; });
  const PSTAT = {};
  (D.payers || []).forEach((p) => { PSTAT[p.payer_id] = p; });
  const AS_OF = R.parseDate(D.meta.as_of);
  const plus = (n, from) => { const d = new Date(from ? R.parseDate(from) : AS_OF); d.setDate(d.getDate() + n); return d; };
  const daysTo = (d) => Math.round((R.parseDate(d) - AS_OF) / 864e5);
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const pct0 = (v) => R.pct(v, 0);
  const sum = (arr, f) => arr.reduce((s, x) => s + (+f(x) || 0), 0);
  const clip = (s, n) => { s = String(s || "").replace(/\s+/g, " ").trim(); return s.length > n ? `${s.slice(0, n - 1).replace(/[\s,;.]+\S*$/, "")}…` : s; };
  const lower1 = (s) => (s ? s.charAt(0).toLowerCase() + s.slice(1) : "");
  const doctor = (s) => { const [last, first] = String(s || "").split(","); const cap = (x) => String(x || "").trim().toLowerCase().replace(/\b[a-z]/g, (c) => c.toUpperCase()); return first ? `${cap(first)} ${cap(last)}` : cap(last); };
  const clock = (t, sec) => new Date(t).toLocaleTimeString("en-US", sec ? { hour: "numeric", minute: "2-digit", second: "2-digit" } : { hour: "numeric", minute: "2-digit" });
  const payerFull = (short) => (PAY[short] ? PAY[short].name : short);
  const dtp = (short) => { const p = PAY[short]; const s = p && PSTAT[p.id]; return s && s.days_to_pay ? Math.round(s.days_to_pay) : null; };
  const AVG_DTP = (() => { const v = (D.payers || []).map((p) => p.days_to_pay).filter((x) => x > 0); return v.length ? Math.round(v.reduce((a, b) => a + b, 0) / v.length) : null; })();
  function reason(r) { const m = String(r || "").match(/^(\S+)\s+(.+?)\s+\((.+)\)$/); return m ? { carc: m[1], cat: m[2], stage: m[3] } : { carc: "", cat: String(r || ""), stage: "" }; }
  function carcDesc(carc, cat) {
    const all = (D.denials && D.denials.carc) || [];
    const c = all.find((x) => x.label === carc && x.category === cat) || all.find((x) => x.label === carc);
    return c ? c.desc : "";
  }
  function deniedOn(a) { const t = a && (a.timeline || []).find((e) => /^Denied /.test(e.e)); return t ? t.d : null; }
  function overturn(payer, cat) {
    const p = PAY[payer];
    if (!p) return null;
    const r = ((D.denials && D.denials.appeals) || []).find((x) => x.payer_id === p.id && x.category === cat);
    return r && r.n >= 5 ? r : null;
  }
  const ok = (text) => ({ ok: true, text });
  const todo = (text) => ({ ok: false, text });
  function chart(a) {
    const out = { checks: [], text: [], docs: [] };
    const ev = a && a.ev;
    if (!ev) return out;
    const dx = (ev.diagnoses || []).slice(0, 3);
    if (dx.length) {
      const s = dx.map((d) => `${d.code} ${lower1(d.name)}`).join(", ");
      out.checks.push(`Diagnoses in the chart: ${s}`);
      out.text.push(`The record documents ${s}.`);
    }
    (ev.documents || []).slice(0, 2).forEach((d) => {
      const snip = clip(String(d.snippet || "").replace(/\s*Electronically signed by.*$/i, ""), 170);
      out.checks.push(`${d.type}, ${R.date(d.date)}: “${snip}”`);
      out.text.push(`${d.title} (${R.date(d.date)}, ${d.author}): “${snip}”`);
      out.docs.push(lower1(d.title));
    });
    const labs = (ev.labs || []).slice(0, 4);
    if (labs.length) {
      const s = labs.map((l) => `${l.name} ${l.value} ${l.unit}`).join(", ");
      out.checks.push(`Labs on ${R.date(labs[0].time)}: ${s}`);
      out.text.push(`Laboratory results on ${R.date(labs[0].time)}: ${s}.`);
      out.docs.push("laboratory results");
    }
    if (ev.supplement && ev.supplement.text) out.checks.push(`Clinical indicators: ${ev.supplement.text}`);
    return out;
  }
  function table(cols, rows) {
    return `<div class="ac-tablewrap"><table class="data-table compact ac-table"><thead><tr>${cols.map((c) => `<th class="${c.num ? "num" : ""}">${esc(c.label)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr>${r.map((v, i) => `<td class="${cols[i].num ? "num" : ""}">${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  function itemRows(list, n) {
    return list.slice().sort((a, b) => b.amount - a.amount).slice(0, n || 5)
      .map((x) => [R.dateShort(x.service_date), x.patient_name, x.payer, clip(`${x.service} ${x.service_desc}`, 34), R.usd(x.amount)]);
  }
  const ITEM_COLS = [{ label: "Service" }, { label: "Patient" }, { label: "Payer" }, { label: "What" }, { label: "Amount", num: true }];

  // --- the candidate actions ----------------------------------------------------------------------------------------
  let ACTIONS = null;
  function mk(o) {
    const a = Object.assign({ n: (o.accounts || []).length || 1, unit: "accounts", inTotal: true, tier: "approval", pin: 0, why: [], steps: [] }, o);
    if (a.p == null && a.amount && a.ev != null && !a.owed) a.p = a.ev / a.amount;
    if (a.rank == null) a.rank = a.ev || 0;
    if (a.mins == null) a.mins = TYPES[a.type].min * (a.batch ? a.n : 1);
    a.accSet = new Set((a.accounts || []).map(String));
    return a;
  }
  function batch(id, type, list, o) {
    if (!list.length) return null;
    const open = list.filter((x) => x.days_left >= 0);
    const first = (open.length ? open : list).slice().sort((a, b) => (a.deadline < b.deadline ? -1 : 1))[0];
    return mk(Object.assign({ id, type, batch: true, accounts: list.map((x) => x.account_id), amount: sum(list, (x) => x.amount),
      ev: sum(list, (x) => x.expected_value), deadline: first.deadline, daysLeft: first.days_left, team: list[0].team, items: list }, o));
  }

  // --- credit balances: the AR cube now, the account list from the server when it arrives ------------------------------
  const SMALL = 50;
  let creditRows = null, creditState = 0, creditDone = false;
  const isMcr = (payer) => (PAY[payer] || {}).fin_class === "Medicare";
  function quarterDue() {
    let end = new Date(AS_OF.getFullYear(), Math.floor(AS_OF.getMonth() / 3) * 3, 0);
    let due = new Date(end); due.setDate(due.getDate() + 30);
    if (due < AS_OF) { end = new Date(end.getFullYear(), end.getMonth() + 4, 0); due = new Date(end); due.setDate(due.getDate() + 30); }
    return { end, due };
  }
  function creditSummary() {
    const units = [];
    if (creditRows) {
      creditRows.forEach((r) => units.push({ n: 1, owed: r.owed, payer: r.payer, hosp: r.hosp, old: r.days > 60, small: r.owed < SMALL && r.days <= 60, row: r }));
    } else {
      const E = window.RCM_EXPLORE;
      const ar = E && (E.cubes || []).find((c) => c.id === "ar");
      if (!ar) return null;
      const di = (id) => ar.dims.findIndex((d) => d.id === id);
      const mi = (id) => ar.dims.length + ar.measures.findIndex((m) => m.id === id);
      const si = di("status"), pi = di("payer"), gi = di("aging"), hi = di("hospital"), ni = mi("accounts"), bi = mi("balance");
      if (si < 0 || pi < 0 || gi < 0 || hi < 0) return null;
      const cv = ar.dims[si].values.indexOf("Credit balance");
      ar.rows.forEach((r) => {
        if (r[si] !== cv) return;
        units.push({ n: r[ni], owed: -r[bi], payer: ar.dims[pi].values[r[pi]], hosp: ar.dims[hi].values[r[hi]], old: !/^(0|31)\D/.test(ar.dims[gi].values[r[gi]]), small: false });
      });
    }
    if (!units.length) return null;
    const S = (f) => { const u = units.filter(f); const g = { n: sum(u, (x) => x.n), owed: sum(u, (x) => x.owed), units: u }; if (creditRows && u.length) g.max = u.reduce((m, x) => (x.row.owed > m.owed ? x.row : m), u[0].row); return g; };
    return { exact: !!creditRows, total: S(() => true), mcr: S((u) => isMcr(u.payer)), mcrOld: S((u) => isMcr(u.payer) && u.old),
      other: S((u) => !isMcr(u.payer) && !u.small), otherOld: S((u) => !isMcr(u.payer) && !u.small && u.old), small: creditRows ? S((u) => !isMcr(u.payer) && u.small) : null };
  }
  async function fetchCreditRows() {
    const out = [];
    for (let off = 0; off < 50000; off += 1000) {
      const res = await window.RCM_CHAT.exploreRows({ cube: "ar", filters: { status: ["Credit balance"] }, sort: "balance", dir: "asc", offset: off, limit: 1000 });
      const cols = (res.columns || []).map((c) => c.id), ix = (k) => cols.indexOf(k);
      (res.rows || []).forEach((r) => out.push({ id: r[ix("account_id")], name: r[ix("patient_name")], hosp: r[ix("hospital")], payer: r[ix("payer")],
        days: +r[ix("days_since_service")] || 0, owed: -(+r[ix("balance")] || 0) }));
      if (!res.rows || res.rows.length < 1000 || out.length >= (res.total || 0)) break;
    }
    return out.filter((r) => r.owed > 0);
  }
  function loadCredit() {
    if (creditState) return;
    creditState = 1;
    const rebuild = () => { ACTIONS = null; refresh(true); if (window.RCMWorklist && window.RCMWorklist.actionsChanged) window.RCMWorklist.actionsChanged(); };
    Promise.resolve(window.RCM_EXPLORE || (R.loadExplore ? R.loadExplore() : null)).then(() => {
      if (window.RCM_EXPLORE) rebuild();
      const C = window.RCM_CHAT;
      if (!C || !C.exploreRows || (C.dataMode && C.dataMode() === "file")) { creditDone = true; return null; }
      return fetchCreditRows().then((rows) => { if (rows.length) creditRows = rows; creditDone = true; rebuild(); });
    }).catch(() => { creditDone = true; });
  }

  function build() {
    if (ACTIONS) return ACTIONS;
    const out = [];
    const push = (a) => { if (a) out.push(a); };
    const items = (D.work && D.work.items) || [];
    const queue = (id) => ((D.work && D.work.queues) || []).find((q) => q.wq_id === id);
    const finding = (id) => (D.findings || []).find((f) => f.id === id);
    const sched = {};
    ((D.sched && D.sched.rows) || []).forEach((s) => { sched[s.case_id] = s; });

    // 1. Appeals: clinical and authorization denials not yet worked, inside the appeal window
    items.filter((it) => (it.wq_id === "WQ403" || it.wq_id === "WQ402") && it.next_step !== "Track the payer's response" && it.days_left >= 0)
      .forEach((it) => {
        const r = reason(it.reason), a = acct(it.account_id), pay = PAY[it.payer] || {};
        const loc = r.cat === "Level of care", auth = it.wq_id === "WQ402";
        const ma = pay.fin_class === "Medicare Advantage";
        const den = deniedOn(a), ch = chart(a);
        const why = [ok(`${it.payer} denied the claim ${r.carc}${den ? ` on ${R.date(den)}` : ""} (${lower1(carcDesc(r.carc, r.cat) || r.cat)})`),
          ok(`The appeal window is open until ${R.date(it.deadline)}, ${it.days_left} days from today`)];
        if (a && loc && a.los >= 2) why.push(ok(`Inpatient stay of ${a.los} days, admitted ${R.date(a.admit)} and discharged ${R.date(a.disch)}`));
        if (a && a.auth === "Approved") why.push(ok("Authorization approved before the service and on file in Epic"));
        if (a && a.elig) why.push(ok("Coverage verified for the date of service"));
        ch.checks.forEach((c) => why.push(ok(c)));
        const ot = overturn(it.payer, r.cat);
        if (ot) why.push(ok(`${it.payer} overturned ${pct0(ot.overturn_rate)} of ${R.num(ot.n)} past ${lower1(r.cat)} appeals`));
        if (!ch.checks.length) why.push(todo("Attach the discharge summary and physician notes before sending; this account is outside the Epic-linked chart sample"));
        const basis = auth
          ? (a && a.auth === "Approved" ? "An authorization for this service was approved before it was provided. We enclose the approval." : "We ask for a retro-authorization of this service and enclose the clinical record that supports it.")
          : loc
            ? (ma && a && a.los >= 2
              ? `The stay spanned ${a.los} midnights (admitted ${R.date(a.admit)}, discharged ${R.date(a.disch)}). Medicare Advantage plans must follow the two-midnight benchmark for inpatient admissions (42 CFR 422.101(b)(2)), and this stay meets it.`
              : `The enclosed record documents the acuity that required inpatient care${a && a.los ? ` across ${a.los} midnights (admitted ${R.date(a.admit)}, discharged ${R.date(a.disch)})` : ""}.`)
            : "The enclosed record documents why the service was medically necessary for this patient.";
        const enclosed = ["the remittance advice (835)", ...ch.docs, a && a.auth === "Approved" && auth ? "the authorization approval" : null, "the itemized bill"].filter(Boolean).join(", ");
        const letter = `To ${payerFull(it.payer)}, provider appeals
Re: Appeal of the ${r.carc} denial (${lower1(r.cat)})
Patient ${it.patient_name}, account ${it.account_id}, service date ${R.date(it.service_date)}
Service ${it.service}, ${it.service_desc}; billed ${R.usdFull(it.amount)}

We ask ${it.payer} to reconsider the denial of this claim${den ? `, issued on ${R.date(den)}` : ""}. ${basis}${ch.text.length ? `\n\n${ch.text.join(" ")}` : ""}

Enclosed: ${enclosed}.

Please reprocess the claim for payment. The Contoso Health clinical appeals team can answer any questions.

Contoso Health ${it.team}`;
        const title = auth ? `Request a retro-authorization or appeal the ${r.carc} denial`
          : loc ? `Appeal the ${r.carc} level-of-care denial with the two-midnight record` : `Appeal the ${r.carc} medical-necessity denial with the clinical record`;
        push(mk({ id: `appeal-${it.item_id}`, type: "appeal", title, subject: `${it.patient_name}, ${it.payer}, ${it.service} ${clip(it.service_desc, 48)}`,
          accounts: [it.account_id], amount: it.amount, ev: it.expected_value, p: it.probability, deadline: it.deadline, daysLeft: it.days_left,
          team: it.team, channel: `the ${it.payer} provider portal, with the records as an X12 275 attachment where the payer accepts it`, why, item: it,
          preview: { label: "Appeal letter, drafted", text: letter },
          steps: [`Letter and ${ch.docs.length + 2} records assembled`, `Sent to the ${it.payer} provider portal`, `${it.payer} confirmed receipt`, `Waiting for ${it.payer}; decision expected by ${R.date(plus(60))}`] }));
      });

    // 2. Corrected claims for coding and bundling denials
    items.filter((it) => it.wq_id === "WQ404" && /corrected claim/i.test(it.next_step) && it.days_left >= 0).forEach((it) => {
      const r = reason(it.reason), a = acct(it.account_id), den = deniedOn(a), form = a && a.bill === "PB" ? "837P" : "837I";
      const d = dtp(it.payer);
      push(mk({ id: `corrected-${it.item_id}`, type: "corrected", title: `Send a corrected claim for the ${r.carc} ${lower1(r.cat)} denial`,
        subject: `${it.patient_name}, ${it.payer}, ${it.service} ${clip(it.service_desc, 48)}`, accounts: [it.account_id], amount: it.amount,
        ev: it.expected_value, p: it.probability, deadline: it.deadline, daysLeft: it.days_left, team: it.team, item: it,
        channel: "the clearinghouse as a replacement claim", why: [
          ok(`${it.payer} denied the claim ${r.carc}${den ? ` on ${R.date(den)}` : ""} (${lower1(carcDesc(r.carc, r.cat) || r.cat)})`),
          ok(`The corrected-claim window is open until ${R.date(it.deadline)}, ${it.days_left} days from today`),
          ok("The replacement uses claim frequency code 7 and the original claim number"),
          todo("A coder confirms the code or modifier change against the NCCI edits before release")],
        preview: { label: "Corrected claim, prepared", text: `Corrected claim (${form}), claim frequency code 7, replacing the original claim
Patient ${it.patient_name}, account ${it.account_id}, service date ${R.date(it.service_date)}
Service ${it.service}, ${it.service_desc}
Denial ${r.carc}: ${carcDesc(r.carc, r.cat)}
Change: correct the code pair or modifier the payer bundled or rejected, as the NCCI procedure-to-procedure edits allow
Resubmit to ${payerFull(it.payer)} through the clearinghouse` },
        steps: ["Corrected claim built with frequency code 7", "Submitted to the clearinghouse", "999 accepted", `277CA accepted by ${it.payer}`,
          `Waiting for ${it.payer}; payment expected by ${R.date(plus(d || AVG_DTP || 30))}`] }));
    });

    // 3. Eligibility re-verification, routine tier
    const e1 = items.filter((it) => it.wq_id === "WQ101" && /^Run the eligibility check/.test(it.next_step));
    if (e1.length) {
      const dates = e1.map((x) => x.service_date).sort();
      push(batch("elig-scheduled", "elig", e1, { tier: "routine", unit: "visits", title: `Check eligibility (270/271) for ${R.num(e1.length)} scheduled visits before their service dates`,
        subject: `Service dates ${R.dateShort(dates[0])} to ${R.dateShort(dates[dates.length - 1])}, ${new Set(e1.map((x) => x.payer)).size} payers`,
        channel: "X12 270/271 through the clearinghouse", why: [
          ok(`${R.num(e1.length)} visits scheduled between ${R.date(dates[0])} and ${R.date(dates[dates.length - 1])} have no eligibility check on file`),
          ok(`Expected payment on these visits is ${R.usd(sum(e1, (x) => x.amount))}`),
          todo("Mismatches such as terminated coverage or a different payer go to Patient Access")],
        preview: { label: "Visits in the batch, largest first", table: [ITEM_COLS, itemRows(e1)] },
        steps: [`270 requests sent for ${R.num(e1.length)} visits`, "271 responses received", "Coverage recorded in Epic for the visits that matched", "Mismatches routed to Patient Access (WQ101) with the 271 response"] }));
    }
    const e2 = items.filter((it) => (it.wq_id === "WQ101" && /^Correct the coverage/.test(it.next_step)) || (it.wq_id === "WQ401" && /^Run a new eligibility check/.test(it.next_step)));
    if (e2.length) {
      const den = e2.filter((x) => x.wq_id === "WQ401"), reg = e2.filter((x) => x.wq_id === "WQ101");
      const codes = [...new Set(den.map((x) => reason(x.reason).carc).filter(Boolean))].join(", ");
      push(batch("elig-registration", "elig", e2, { tier: "routine", title: `Re-verify coverage for ${R.num(e2.length)} accounts with registration errors`,
        subject: `${R.num(den.length)} denied claims and ${R.num(reg.length)} upcoming visits`, channel: "X12 270/271 through the clearinghouse", team: "Patient Access", why: [
          ok(`${R.num(den.length)} claims denied for eligibility or registration (${codes}) need a new check and a corrected claim`),
          ok(`${R.num(reg.length)} upcoming visits show terminated coverage, a subscriber ID mismatch, missing secondary coverage or the wrong payer`),
          todo("Any change of payer goes to a person before the corrected claim is sent")],
        preview: { label: "Accounts in the batch, largest first", table: [ITEM_COLS, itemRows(e2)] },
        steps: [`270 requests sent for ${R.num(e2.length)} accounts`, "271 responses received", "Coverage updated where the payer confirmed it", "Changes of payer routed to Patient Access for review"] }));
    }

    // 4. Prior authorization requests for scheduled visits
    items.filter((it) => it.wq_id === "WQ102").forEach((it) => {
      const s = sched[it.account_id], pending = /pending/i.test(it.reason);
      const what = s ? `${s.drg ? `DRG ${s.drg}` : s.proc_code || it.service} ${s.proc_desc || s.drg_name || it.service_desc}` : `${it.service} ${it.service_desc}`;
      const why = [ok(`Service on ${R.date(it.service_date)}, ${it.days_left} days from today; ${it.payer} requires an authorization`),
        ok(`Authorization status today: ${lower1(it.reason.replace(/^Authorization /, ""))}`)];
      if (s) {
        why.push(s.elig_status_today === "Verified" ? ok("Coverage verified") : todo("Coverage is not yet verified; the 270 runs with the request"));
        why.push(ok(`The model puts the chance of a missing authorization at ${pct0(s.p_auth_missing)}, ${R.usd(s.at_risk_amt)} at risk`));
      }
      why.push(todo("The authorization team checks the clinical summary before it goes out"));
      push(mk({ id: `auth-${it.item_id}`, type: "auth", title: pending ? `Follow up the pending authorization with ${it.payer}` : `Submit the prior authorization request to ${it.payer}`,
        subject: `${it.patient_name}, ${R.dateShort(it.service_date)}, ${clip(what, 56)}`, accounts: [it.account_id], unit: "visits", amount: it.amount,
        ev: it.expected_value, p: it.probability, deadline: it.deadline, daysLeft: it.days_left, team: it.team, item: it,
        channel: "X12 278 or the payer portal (payers' FHIR prior authorization APIs are due in January 2027)", why,
        preview: { label: "Authorization request, prepared", text: `Prior authorization request (X12 278)
Patient ${it.patient_name}, scheduled ${R.date(it.service_date)} at ${R.facName(it.facility_code)}
Service ${what}
${s ? `Service line ${s.service_line}; ${lower1(s.patient_class)}\nPayer ${s.payer_name}, ${s.plan_type} plan` : `Payer ${payerFull(it.payer)}`}

Clinical summary
Indication, relevant history and the planned procedure from the ordering physician's note, pulled from the chart at submission.` },
        steps: ["Clinical summary attached", pending ? "Status request sent (X12 278)" : "Request sent (X12 278)", `${it.payer} acknowledged the request`, `Waiting for ${it.payer}; decision expected by ${R.date(plus(7))}`] }));
    });

    // 5. Claim status inquiries, routine tier
    const age = (x) => +((String(x.reason).match(/(\d+) days/) || [])[1] || 0);
    const tf = items.filter((x) => x.wq_id === "WQ502");
    if (tf.length) {
      const ages = tf.map(age).filter(Boolean).sort((a, b) => a - b);
      push(batch("status-filing", "status", tf, { tier: "routine", unit: "claims", title: `Confirm receipt (276/277) for ${R.num(tf.length)} claims near the timely filing limit`,
        subject: `No payer response after ${ages[0]} to ${ages[ages.length - 1]} days`, channel: "X12 276/277 through the clearinghouse", why: [
          ok(`${R.num(tf.length)} claims, ${R.usd(sum(tf, (x) => x.amount))}, have no payer response after ${ages[0]} to ${ages[ages.length - 1]} days`),
          ok("Each claim has a 277CA acceptance on file to prove timely filing"),
          todo("Claims the payer has no record of are resubmitted after a person checks them")],
        preview: { label: "Claims in the batch, largest first", table: [ITEM_COLS, itemRows(tf)] },
        steps: [`276 inquiries sent for ${R.num(tf.length)} claims`, "277 responses received", "Claims on file at the payer updated in Epic", "Claims without a payer record routed to AR follow-up with the 277CA acceptance"] }));
    }
    const nr = items.filter((x) => x.wq_id === "WQ501");
    if (nr.length) {
      const ages = nr.map(age).filter(Boolean).sort((a, b) => a - b);
      const byP = {};
      nr.forEach((x) => { const b = byP[x.payer] = byP[x.payer] || { n: 0, amt: 0, old: 0 }; b.n++; b.amt += x.amount; b.old = Math.max(b.old, age(x)); });
      const prow = Object.entries(byP).sort((a, b) => b[1].amt - a[1].amt);
      const slow = ((D.models && D.models.drift && D.models.drift.slow) || [])[0];
      const why = [ok(`${R.num(nr.length)} claims, ${R.usd(sum(nr, (x) => x.amount))}, have no payer response after ${ages[0]} to ${ages[ages.length - 1]} days`),
        ok(`${prow[0][0]} holds the most, ${R.num(prow[0][1].n)} claims and ${R.usd(prow[0][1].amt)}`)];
      if (slow) why.push(ok(`${slow.payer} now takes ${slow.recent_days} days to pay a clean claim, up from ${slow.baseline_days}`));
      why.push(todo("Denied or missing claims go to AR follow-up"));
      push(batch("status-noresponse", "status", nr, { tier: "routine", unit: "claims", title: `Check claim status (276/277) for ${R.num(nr.length)} claims with no payer response`,
        subject: `${prow.length} payers, oldest ${ages[ages.length - 1]} days`, channel: "X12 276/277 through the clearinghouse", why,
        preview: { label: "Claims by payer", table: [[{ label: "Payer" }, { label: "Claims", num: true }, { label: "Amount", num: true }, { label: "Oldest, days", num: true }],
          prow.slice(0, 6).map(([p, b]) => [p, R.num(b.n), R.usd(b.amt), R.num(b.old)])] },
        steps: [`276 inquiries sent to ${prow.length} payers for ${R.num(nr.length)} claims`, "277 responses received", "Claim statuses recorded in Epic", "Denied or missing claims routed to AR follow-up"] }));
    }

    // 6. Underpayment disputes: the payer pattern first, then the largest single variances
    const pat = ((D.models && D.models.under && D.models.under.patterns) || [])[0];
    const q601 = queue("WQ601");
    if (pat) {
      const payer = R.payerShort(pat.payer_id), cls = lower1(pat.patient_class);
      const months = ((D.models.under.monthly) || []).filter((m) => m.payer_id === pat.payer_id && m.patient_class === pat.patient_class && m.month >= pat.since);
      const p = q601 && q601.amount ? q601.ev / q601.amount : null;
      const yr = String(pat.since).slice(0, 4);
      push(mk({ id: "under-pattern", type: "under", pin: 1, title: `Send ${payer} a dispute packet for ${R.num(pat.claims)} underpaid ${cls} claims`,
        subject: `${payer} ${cls} since ${R.date(pat.since)}, ${R.usdFull(pat.variance)} short`, accounts: [], n: pat.claims, unit: "claims",
        amount: pat.variance, ev: p == null ? null : pat.variance * p, p, deadline: null, team: "Managed care", mins: 240,
        channel: "email to the provider representative with the claim list", why: [
          ok(`${payer} underpaid ${R.pct(pat.recent_rate)} of ${cls} claims since ${R.date(pat.since)}, against ${R.pct(pat.baseline_rate)} before`),
          ok(`The variance is ${R.usdFull(pat.variance)} across ${R.num(pat.claims)} claims in ${months.length} months`),
          ok(`Every month since ${R.date(pat.since)} shows the same short payment, which points to a fee schedule loaded wrong at the payer`),
          ok(`The chance it pays is the underpayment queue's own rate (${p == null ? "—" : pct0(p)})`),
          todo("Managed care confirms the contract term before the packet goes out")],
        preview: { label: "Dispute packet, prepared", table: [[{ label: "Month" }, { label: "Claims", num: true }, { label: "Underpaid", num: true }, { label: "Expected", num: true }, { label: "Short", num: true }],
          months.map((m) => [R.monthLabel(m.month), R.num(m.claims), R.num(m.underpaid), R.usd(m.expected), R.usdFull(m.variance)])],
          text: `To the ${R.payerName(pat.payer_id)} provider representative
Re: Underpayment of ${cls} claims since ${R.date(pat.since)}

Since ${R.date(pat.since)}, ${payer} has paid ${R.pct(pat.recent_rate)} of our ${cls} claims below the contracted rate, against ${R.pct(pat.baseline_rate)} in the months before. The shortfall is ${R.usdFull(pat.variance)} across ${R.num(pat.claims)} claims. The pattern starts on ${R.date(pat.since)}, which suggests the ${yr} fee schedule was loaded incorrectly.

Contract term: the ${cls} fee schedule in our current ${payer} agreement. The attached claim list shows the expected and paid amount for each claim.

Please correct the fee schedule, reprocess the claims and confirm the date of the recoupment.

Contoso Health Managed Care` },
        steps: ["Claim list built with expected and paid amounts", `Packet sent to the ${payer} provider representative`, "Receipt confirmed", `Recoupment tracked; follow-up set for ${R.date(plus(30))}`] }));
    }
    items.filter((it) => it.wq_id === "WQ601" && it.days_left >= 0).forEach((it) => {
      const m = String(it.reason).match(/Paid \$([\d,.]+) against \$([\d,.]+) expected/);
      const paid = m ? +m[1].replace(/,/g, "") : null, exp = m ? +m[2].replace(/,/g, "") : null;
      push(mk({ id: `under-${it.item_id}`, type: "under", title: `Dispute the ${R.usd(it.amount)} underpayment with ${it.payer}`,
        subject: `${it.patient_name}, ${it.service} ${clip(it.service_desc, 48)}`, accounts: [it.account_id], amount: it.amount, ev: it.expected_value,
        p: it.probability, deadline: it.deadline, daysLeft: it.days_left, team: it.team, item: it, channel: "the payer's provider representative", why: [
          ok(paid != null ? `${it.payer} paid ${R.usdFull(paid)} against ${R.usdFull(exp)} expected under the contract` : it.reason),
          ok(`The dispute window is open until ${R.date(it.deadline)}, ${it.days_left} days from today`),
          todo("Managed care confirms the contract term")],
        preview: { label: "Dispute note, drafted", text: `To the ${payerFull(it.payer)} provider representative
Re: Underpayment on account ${it.account_id}, service date ${R.date(it.service_date)}

${it.payer} paid ${paid != null ? R.usdFull(paid) : "less than expected"}${exp != null ? ` against ${R.usdFull(exp)} expected under our contract` : ""} for ${it.service}, ${it.service_desc}. The shortfall is ${R.usdFull(it.amount)}. Please reprocess the claim at the contracted rate.

Contoso Health Managed Care` },
        steps: ["Variance letter built with the contract terms", `Sent to the ${it.payer} provider representative`, "Receipt confirmed", `Follow-up set for ${R.date(plus(30))}`] }));
    });

    // 7. Missing charges: the North Shore CT and MRI studies first, then the largest single gaps
    const fc = finding("cns-missing-charges");
    const q203 = queue("WQ203");
    const p203 = q203 && q203.amount ? q203.ev / q203.amount : null;
    const cns = Object.values(ACC()).filter((a) => a.missing && a.fac === "CNS" && a.sl === "Imaging" && /\b(CT|MRI|PET\/CT)\b/.test(a.svc));
    if (fc) {
      const met = (fc.metrics || []).find((m) => /stud/i.test(m.label));
      const n = met ? +String(met.value).replace(/[^\d]/g, "") : cns.length;
      const hasDoc = (a) => !!(a.ev && (a.ev.documents || []).length);
      const withDoc = cns.filter(hasDoc).length;
      const rows = cns.slice().sort((a, b) => (hasDoc(b) - hasDoc(a)) || (b.exp - a.exp)).slice(0, 5).map((a) => {
        const doc = a.ev && (a.ev.documents || [])[0];
        return [R.dateShort(a.admit), a.name, clip(a.svc, 30), doc ? `${doc.id}, ${doctor(String(doc.author).replace(/,\s*MD$/i, ""))}` : "—", R.usdFull(a.exp)];
      });
      push(mk({ id: "charges-cns", type: "charges", pin: 1, batch: true, title: `Post the missing technical charges for ${R.num(n)} North Shore CT and MRI studies`,
        subject: "Signed radiology reports with no technical charge", accounts: cns.map((a) => a.id), n, unit: "studies", amount: fc.impact,
        ev: p203 == null ? null : fc.impact * p203, p: p203, deadline: null, team: "Revenue integrity", channel: "Epic charge entry, then the clearinghouse", why: [
          ok(fc.title), ok(`Expected payment is ${R.usd(fc.impact)}`),
          withDoc ? ok(`Report text checked in the chart for ${R.num(withDoc)} ${withDoc === 1 ? "study" : "studies"} in the Epic-linked sample`) : null,
          todo("Revenue integrity approves the posting and the restored charge mapping")].filter(Boolean),
        preview: { label: "Studies to charge, from the Epic-linked sample", table: [[{ label: "Service" }, { label: "Patient" }, { label: "Study" }, { label: "Signed report" }, { label: "Expected", num: true }], rows] },
        steps: ["Charge mapping restored for the CT and MRI procedure codes", `Technical charges posted in Epic for ${R.num(n)} studies`, "Claims released to the clearinghouse", "999 accepted",
          `Waiting for the payers; first payments expected by ${R.date(plus(AVG_DTP || 30))}`] }));
    }
    const cnsSet = new Set(cns.map((a) => String(a.id)));
    items.filter((it) => it.wq_id === "WQ203" && it.days_left >= 0 && !cnsSet.has(String(it.account_id))).forEach((it) => {
      const code = (String(it.reason).match(/no (\S+) charge/) || [])[1] || it.service;
      push(mk({ id: `charge-${it.item_id}`, type: "charges", title: `Post the missing ${code} charge and bill the claim`,
        subject: `${it.patient_name}, ${R.facName(it.facility_code)}, ${clip(it.service_desc, 44)}`, accounts: [it.account_id], amount: it.amount,
        ev: it.expected_value, p: it.probability, deadline: it.deadline, daysLeft: it.days_left, team: it.team, item: it, channel: "Epic charge entry, then the clearinghouse", why: [
          ok(`The procedure note is signed and no ${code} charge is posted`), ok(`The filing limit is ${R.date(it.deadline)}, ${it.days_left} days from today`),
          todo("Revenue integrity approves the charge")],
        preview: { label: "Charge, prepared", text: `Charge ${code}, ${it.service_desc}
Patient ${it.patient_name}, account ${it.account_id}, service date ${R.date(it.service_date)}, ${R.facName(it.facility_code)}
Expected payment ${R.usdFull(it.amount)} from ${payerFull(it.payer)}` },
        steps: ["Charge posted in Epic", "Claim released to the clearinghouse", "999 accepted", `Waiting for ${it.payer}`] }));
    });

    // 8. CDI queries for a likely missed CC or MCC
    const opps = (D.models && D.models.cdi && D.models.cdi.opportunities) || [];
    const oppFor = (fac, ind) => opps.find((o) => o.facility_code === fac && o.cdi_indicator.toLowerCase() === String(ind).toLowerCase());
    function cdiAction(id, a, ind, fac, it, post) {
      const o = oppFor(fac, ind);
      const avg = o && o.n ? o.value / o.n : null;
      const sup = a && a.ev && a.ev.supplement;
      const doc = doctor(a && a.att);
      const indText = ind.replace(/\(bmi/i, "(BMI");
      const why = [];
      if (a && a.disch) why.push(ok(`Discharged ${R.date(a.disch)}; ${post ? "the claim is already billed" : "the account waits for coding"}`));
      if (sup && sup.text) why.push(ok(`Clinical indicators in the record: ${sup.text}`));
      else why.push(ok(`The CDI review found indicators of ${lower1(indText)} that the record does not name as a diagnosis`));
      if (sup && sup.suggested_code) why.push(ok(`Code if the attending documents it: ${sup.suggested_code}`));
      if (avg) why.push(ok(`Documenting ${lower1(indText)} adds ${R.usd(avg)} per case on average at ${R.facName(fac)} (${R.num(o.n)} open cases)`));
      why.push(ok("The query is multiple choice and non-leading, as the ACDIS and AHIMA query practice brief describes"));
      if (post) why.push(todo("Post-bill query; coding rebills the claim only if the answer changes the DRG"));
      push(mk({ id, type: "cdi", title: `${post ? "Send a post-bill query to" : "Query"} ${doc ? `Dr. ${doc}` : "the attending"} about ${lower1(indText)}`,
        subject: `${a ? a.name : it.patient_name}, ${R.facName(fac)}, ${clip(a ? a.svc : `${it.service} ${it.service_desc}`, 48)}`,
        accounts: [a ? a.id : it.account_id], amount: it ? it.amount : avg, ev: it ? it.expected_value : null, p: it ? it.probability : null,
        deadline: it ? it.deadline : null, daysLeft: it ? it.days_left : null, team: "CDI", item: it, channel: "the Epic In Basket", why,
        preview: { label: "Physician query, drafted", text: `${doc ? `Dr. ${doc}` : "Doctor"},
The record for ${a ? a.name : it.patient_name} (account ${a ? a.id : it.account_id}${a && a.admit ? `, admitted ${R.date(a.admit)}` : ""}) shows ${sup && sup.text ? lower1(sup.text.replace(/\.$/, "")) : `clinical indicators the CDI review linked to ${lower1(indText)}`}.

Based on your clinical judgment, can you clarify the diagnosis these findings represent?
- ${indText.charAt(0).toUpperCase() + indText.slice(1)}
- Another diagnosis (please specify)
- Clinically undetermined
- No further clarification

Please answer in the query or document it in a progress note or the discharge summary.
Clinical documentation integrity, ${R.facName(fac)}` },
        steps: [`Query sent to ${doc ? `Dr. ${doc}` : "the attending"} in the Epic In Basket`, "Delivered to the attending", `Waiting for the answer; CDI follows up on ${R.date(plus(2))}`]
          .concat(post ? ["Coding reviews the answer and rebills the claim if the DRG changes"] : []) }));
    }
    items.filter((it) => it.wq_id === "WQ202" && /query the attending about /.test(it.next_step)).forEach((it) => {
      cdiAction(`cdi-${it.item_id}`, acct(it.account_id), it.next_step.replace(/^.*query the attending about /, ""), it.facility_code, it);
    });
    Object.values(ACC()).filter((a) => a.cdi && a.ev && a.ev.supplement && a.ev.supplement.text).forEach((a) => {
      if (!out.some((x) => x.accSet.has(String(a.id)) && x.type === "cdi")) cdiAction(`cdi-a${a.id}`, a, a.cdi, a.fac, null, a.status !== "Unbilled (DNFB)");
    });

    // 9. Patient outreach
    const pp = (x) => +((String(x.reason).match(/(\d+)%/) || [])[1] || 0);
    const fa = items.filter((x) => x.wq_id === "WQ701");
    const prop = (D.models && D.models.prop) || {};
    if (fa.length) {
      const ps = fa.map(pp).sort((a, b) => a - b);
      const ff = finding("patient-propensity");
      push(batch("outreach-fa", "outreach", fa, { unit: "patients", title: `Approve presumptive financial assistance for ${R.num(fa.length)} patients before the next statement`,
        subject: `Self-pay balances scored ${ps[0]}% to ${ps[ps.length - 1]}% likely to be paid`, channel: "charity adjustments in Epic and an approval letter", why: [
          ok(`Each balance scored ${ps[0]}% to ${ps[ps.length - 1]}% likely to be paid (propensity model, validation AUC ${prop.card ? prop.card.auc : "—"})`),
          ff ? ok(ff.title) : null,
          todo("Patient financial services approves each adjustment under the financial assistance policy")].filter(Boolean),
        preview: { label: "Patients in the batch, largest first", table: [[{ label: "Patient" }, { label: "Hospital" }, { label: "Balance", num: true }, { label: "Likely to pay", num: true }, { label: "Next statement" }],
          fa.slice().sort((a, b) => b.amount - a.amount).slice(0, 5).map((x) => [x.patient_name, R.facName(x.facility_code).replace(/^Contoso /, ""), R.usd(x.amount), `${pp(x)}%`, R.dateShort(x.deadline)])] },
        steps: ["Presumptive screen recorded on each account", `Charity adjustments posted for ${R.num(fa.length)} accounts`, "Statements and collection referrals held", "Approval letters queued to the patients"] }));
    }
    const pl = items.filter((x) => x.wq_id === "WQ702");
    if (pl.length) {
      const ps = pl.map(pp).sort((a, b) => a - b);
      const seg = (prop.segments || []).find((s) => /payment plan/i.test(s.segment));
      push(batch("outreach-plans", "outreach", pl, { tier: "routine", unit: "patients", title: `Offer payment plans to ${R.num(pl.length)} patients by text and letter`,
        subject: `Balances scored ${ps[0]}% to ${ps[ps.length - 1]}% likely to be paid in full`, channel: "text message, letter and MyChart", why: [
          ok(`${R.num(pl.length)} balances, ${R.usd(sum(pl, (x) => x.amount))}, scored ${ps[0]}% to ${ps[ps.length - 1]}% likely to be paid in full`),
          seg ? ok(`The propensity model puts ${R.num(seg.n)} patients, ${R.usd(seg.bal)}, in the payment-plan segment`) : null,
          todo("Patients who ask for help or dispute the balance go to a person")].filter(Boolean),
        preview: { label: "Message, drafted", text: `Contoso Health: you have a balance of {balance} for your visit on {date}. You can pay it over time with a monthly payment plan. Reply PLAN, call 800-555-0142 or open MyChart to set one up.`,
          table: [[{ label: "Patient" }, { label: "Balance", num: true }, { label: "Likely to pay", num: true }, { label: "Call by" }],
            pl.slice().sort((a, b) => b.amount - a.amount).slice(0, 4).map((x) => [x.patient_name, R.usd(x.amount), `${pp(x)}%`, R.dateShort(x.deadline)])] },
        steps: [`Offers sent to ${R.num(pl.length)} patients by text and letter`, "Delivery confirmed", "Plans set up in MyChart as patients accept them"] }));
    }

    // 10. Credit balances, from the AR cube (the source of the pipeline's "Close and report" step). The money is owed back,
    // a compliance risk, so it stays out of the recovery totals.
    const cs = creditSummary();
    if (!cs || (!cs.exact && !creditDone)) loadCredit();
    if (cs) {
      const owedTable = (units, n) => (cs.exact
        ? [[{ label: "Account" }, { label: "Patient" }, { label: "Payer" }, { label: "Days", num: true }, { label: "Owed back", num: true }],
          units.map((u) => u.row).sort((a, b) => b.owed - a.owed).slice(0, n || 5).map((r) => [String(r.id), r.name, r.payer, R.num(r.days), R.usdFull(r.owed)])]
        : [[{ label: "Hospital" }, { label: "Credit balances", num: true }, { label: "Owed back", num: true }],
          Object.entries(units.reduce((m, u) => { const h = m[u.hosp] = m[u.hosp] || { n: 0, owed: 0 }; h.n += u.n; h.owed += u.owed; return m; }, {}))
            .sort((a, b) => b[1].owed - a[1].owed).slice(0, n || 5).map(([h, v]) => [h, R.num(v.n), R.usdFull(v.owed)])]);
      const tableLabel = (what) => (cs.exact ? `${what}, largest first` : `${what} by hospital (the account list loads from the server)`);
      const base = { type: "refund", batch: true, owed: true, inTotal: false, ev: 0, p: null, rank: 0, mins: 0, unit: "credit balances", tier: "approval" };
      const ids = (g) => (cs.exact ? g.units.map((u) => u.row.id) : []);
      const q = quarterDue();
      if (cs.mcr.n) {
        push(mk(Object.assign({}, base, { id: "refund-cms838", pin: 2, title: `Return ${R.num(cs.mcr.n)} Medicare credit balances on the quarterly CMS-838 report`,
          subject: `${R.usdFull(cs.mcr.owed)} owed back to Medicare for the quarter ended ${R.date(q.end)}`, accounts: ids(cs.mcr), n: cs.mcr.n, amount: cs.mcr.owed,
          deadline: iso(q.due), daysLeft: daysTo(q.due), team: "Business office and compliance", channel: "the CMS-838 to the Medicare administrative contractor", why: [
            ok(`${R.num(cs.mcr.n)} traditional Medicare accounts carry credit balances, ${R.usdFull(cs.mcr.owed)} owed back`),
            ok(`${R.num(cs.mcrOld.n)} of them are more than 60 days from service, ${R.usdFull(cs.mcrOld.owed)}`),
            ok(`The CMS-838 for the quarter ended ${R.date(q.end)} is due by ${R.date(q.due)}, 30 days after the quarter closes`),
            ok("Medicare's overpayment rule requires an identified overpayment to be reported and returned within 60 days"),
            todo("The chief financial officer certifies the report before it goes to the contractor")],
          preview: { label: "CMS-838 report, prepared", table: owedTable(cs.mcr.units), text: `CMS-838 Medicare Credit Balance Report
Provider Contoso Health, ${(D.meta.facilities || []).length} hospitals
Quarter ended ${R.date(q.end)}; due to the Medicare administrative contractor by ${R.date(q.due)}
Credit balances listed ${R.num(cs.mcr.n)}, ${R.usdFull(cs.mcr.owed)}
Repayment by check with the report, or the contractor offsets it against the next payments
Certified by the chief financial officer` },
          steps: ["Credit balances listed claim by claim on the CMS-838 detail page", "Certification signed", "Report and repayment sent to the Medicare administrative contractor",
            "The contractor acknowledged receipt", "Credits cleared on the accounts"] })));
      }
      if (cs.other.n) {
        push(mk(Object.assign({}, base, { id: "refund-other", pin: 1, title: `Refund ${R.num(cs.other.n)} credit balances to other payers and patients, ${R.num(cs.otherOld.n)} of them over 60 days`,
          subject: `${R.usdFull(cs.other.owed)} owed back; Medicare credits go on the CMS-838`, accounts: ids(cs.other), n: cs.other.n, amount: cs.other.owed,
          deadline: null, team: "Business office", channel: "accounts payable, by check or a payer offset", why: [
            ok(`${R.num(cs.other.n)} credit balances with commercial, Medicare Advantage and Medicaid payers or their patients, ${R.usdFull(cs.other.owed)} owed back`),
            ok(`${R.num(cs.otherOld.n)} of them are more than 60 days from service, ${R.usdFull(cs.otherOld.owed)}`),
            cs.exact ? ok(`The largest is ${R.usdFull(cs.other.max.owed)} on account ${cs.other.max.id} (${cs.other.max.payer})`) : null,
            todo("A person confirms who overpaid, the payer or the patient, before each refund goes out")].filter(Boolean),
          preview: { label: tableLabel("Refunds to send"), table: owedTable(cs.other.units) },
          steps: ["Payer or patient confirmed for each credit", "Refund requests sent to accounts payable", "Refunds approved for payment", "Credits cleared on the accounts"] })));
      }
      if (cs.small && cs.small.n) {
        push(mk(Object.assign({}, base, { id: "refund-apply", tier: "routine", title: `Apply ${R.num(cs.small.n)} small credits under $${SMALL} to other open balances on the same guarantor`,
          subject: `${R.usdFull(cs.small.owed)}, all within 60 days of service`, accounts: ids(cs.small), n: cs.small.n, amount: cs.small.owed,
          deadline: null, team: "Business office", channel: "a credit transfer in Epic", why: [
            ok(`${R.num(cs.small.n)} credits under $${SMALL} with payers other than Medicare, ${R.usdFull(cs.small.owed)}, all within 60 days of service`),
            ok("A credit applied to the same guarantor's other open balance clears both accounts without a refund check"),
            todo("Credits that belong to a payer, and guarantors with no other open balance, move to the refund batch")],
          preview: { label: tableLabel("Credits to apply"), table: owedTable(cs.small.units) },
          steps: ["Each credit matched to the guarantor's other open balances in Epic", "Credits transferred and both balances updated", "Unmatched credits moved to the refund batch"] })));
      }
    }

    // 11. Payer escalations for the early warnings
    const alerts = (D.models && D.models.drift && D.models.drift.alerts) || [];
    const al = alerts.find((x) => x.category === "Level of care" && x.payer_id);
    if (al) {
      const payer = R.payerShort(al.payer_id);
      const cl = items.filter((x) => x.wq_id === "WQ403" && x.payer === payer && /Level of care/.test(x.reason));
      const fu = finding("uhcma-level-of-care");
      push(mk({ id: "escalate-loc", type: "escalate", pin: 1, inTotal: false, items: cl, title: `Escalate the ${payer} level-of-care denials to the payer representative`,
        subject: `${R.payerName(al.payer_id)}, inpatient, since ${R.date(al.first_detected)}`, accounts: cl.map((x) => x.account_id), unit: "claims",
        amount: sum(cl, (x) => x.amount), ev: null, p: null, rank: sum(cl, (x) => x.expected_value), team: fu ? fu.owner : "Utilization review and managed care", deadline: null,
        channel: "the payer's provider representative", why: [
          ok(`Denials as observation-level care rose from ${R.pct(al.baseline_rate)} to ${R.pct(al.recent_rate)} of inpatient claims; the weekly test flagged it on ${R.date(al.first_detected)}, ${al.lead_days} days before the monthly report`),
          ok(`${R.usd(al.denied_since)} denied since the change`),
          ok(`${R.num(cl.length)} of these claims, ${R.usd(sum(cl, (x) => x.amount))}, are in the appeal queue`),
          ok("Medicare Advantage plans must follow the two-midnight benchmark for inpatient admissions since 1 January 2024"),
          todo("Utilization review and managed care approve the note")],
        preview: { label: "Note and claim list, drafted", table: [ITEM_COLS, itemRows(cl)], text: `To the ${R.payerName(al.payer_id)} provider representative
Re: Inpatient level-of-care denials since ${R.date(al.first_detected)}

Since ${R.date(al.first_detected)}, ${payer} has denied ${R.pct(al.recent_rate)} of our inpatient claims as observation-level care, against ${R.pct(al.baseline_rate)} before. The denials total ${R.usd(al.denied_since)}. The attached list shows the ${R.num(cl.length)} claims in our appeal queue with their stays and denial dates.

Medicare Advantage plans must follow the two-midnight benchmark for inpatient admissions (42 CFR 422.101(b)(2)). Please review these denials with us and tell us what changed in your level-of-care review.

We propose a call in the next two weeks with your medical director and our physician advisor.

Contoso Health Utilization Review and Managed Care` },
        steps: [`Note and the ${R.num(cl.length)}-claim list sent to the ${payer} provider representative`, "Receipt confirmed", "Meeting requested with the payer's medical director", `Follow-up set for ${R.date(plus(14))}`] }));
    }
    const slow = ((D.models && D.models.drift && D.models.drift.slow) || [])[0];
    if (slow) {
      const cl = items.filter((x) => x.wq_id === "WQ501" && x.payer === slow.payer);
      push(mk({ id: "escalate-slow", type: "escalate", inTotal: false, items: cl, title: `Raise ${slow.payer}'s payment delay with its provider representative`,
        subject: `${slow.payer} days to pay ${slow.baseline_days} to ${slow.recent_days}, since ${R.date(slow.first_detected)}`, accounts: cl.map((x) => x.account_id), unit: "claims",
        amount: sum(cl, (x) => x.amount), ev: null, p: null, rank: sum(cl, (x) => x.expected_value), team: "Managed care and AR follow-up", deadline: null,
        channel: "the payer's provider representative", why: [
          ok(`${slow.payer} now takes ${slow.recent_days} days to pay a clean claim, up from ${slow.baseline_days}; flagged on ${R.date(slow.first_detected)}`),
          ok(`${R.num(cl.length)} ${slow.payer} claims, ${R.usd(sum(cl, (x) => x.amount))}, have no response`),
          todo("Managed care approves the note")],
        preview: { label: "Note, drafted", text: `To the ${payerFull(slow.payer)} provider representative
Re: Payment delays since ${R.date(slow.first_detected)}

Since ${R.date(slow.first_detected)}, ${slow.payer} has taken ${slow.recent_days} days to pay a clean claim, against ${slow.baseline_days} days before. ${R.num(cl.length)} of our claims, ${R.usdFull(sum(cl, (x) => x.amount))}, have no response. Please tell us what changed and when payment times will return to the contracted terms.

Contoso Health Managed Care` },
        steps: ["Note and claim list sent to the provider representative", "Receipt confirmed", `Follow-up set for ${R.date(plus(14))}`] }));
    }

    ACTIONS = out;
    return out;
  }
  const byId = (id) => build().find((a) => a.id === id);

  function groups() {
    const by = {};
    build().forEach((a) => { (by[a.type] = by[a.type] || []).push(a); });
    return Object.keys(by).map((t) => {
      const list = by[t].sort((a, b) => (b.pin - a.pin) || (b.rank - a.rank) || (b.amount - a.amount));
      return { type: t, acts: list, amount: sum(list, (a) => a.amount), ev: sum(list, (a) => a.ev), rank: sum(list, (a) => a.rank) };
    }).sort((a, b) => b.rank - a.rank);
  }

  // --- per-account decisions ----------------------------------------------------------------------------------------
  // An action that covers several accounts can be approved or rejected for some of them. Each such decision is a run
  // over a list of accounts; an account's state is its latest run, else the action's own state.
  const multi = (a) => (a.accounts || []).length > 1;
  let RUNIDX = null;
  function runIdx() {
    if (RUNIDX) return RUNIDX;
    RUNIDX = new Map();
    store.runs.forEach((r) => {
      let m = RUNIDX.get(r.aid);
      if (!m) RUNIDX.set(r.aid, (m = new Map()));
      r.accs.forEach((acc) => m.set(String(acc), r));
    });
    return RUNIDX;
  }
  function runFor(aid, acc) { const m = runIdx().get(aid); return m ? m.get(String(acc)) || null : null; }
  function accState(a, acc) { return (multi(a) && runFor(a.id, acc)) || store.st[a.id] || null; }
  function partOf(a) {
    const m = multi(a) && runIdx().get(a.id);
    if (!m) return null;
    let ok = 0, rej = 0;
    a.accounts.forEach((acc) => { const r = m.get(String(acc)); if (r) { if (r.s === "rejected") rej++; else ok++; } });
    return ok + rej ? { ok, rej } : null;
  }
  const handled = (a) => !!store.st[a.id] || (multi(a) && a.accounts.every((acc) => runFor(a.id, acc)));
  // The batch's steps, retold for the accounts in a run: "for 1,201 visits" becomes "for 3 visits".
  function subPlan(a, k) {
    const n = R.num(a.n).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), unit = a.unit.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp(`\\b(for|to|the) ${n}(?=[\\s-])( ${unit})?`, "g");
    return a.steps.map((s) => s.replace(re, (m, w, u) => `${w} ${R.num(k)}${u ? ` ${k === 1 ? a.unit.replace(/s$/, "") : a.unit}` : ""}`));
  }

  // account id -> the actions that cover it, and the row behind each account for the account list
  let ACCIDX = null, ITEMIDX = null;
  function accIdx() {
    const acts = build();
    if (ACCIDX && ACCIDX.src === acts) return ACCIDX.map;
    const map = new Map();
    acts.forEach((a) => (a.accounts || []).forEach((acc) => { const k = String(acc); let l = map.get(k); if (!l) map.set(k, (l = [])); l.push(a); }));
    ACCIDX = { src: acts, map };
    return map;
  }
  function itemIdx() {
    if (ITEMIDX) return ITEMIDX;
    ITEMIDX = new Map();
    ((D.work && D.work.items) || []).forEach((it) => { const k = String(it.account_id); if (!ITEMIDX.has(k)) ITEMIDX.set(k, it); });
    return ITEMIDX;
  }
  function itemFor(a, acc) {
    const k = String(acc);
    if (a.item && String(a.item.account_id) === k) return a.item;
    return (a.items || []).find((x) => String(x.account_id) === k) || null;
  }
  function matches(a, f) {
    if (!f || f.kind === "any") return true;
    if (f.kind === "type") return a.type === f.id;
    if (f.kind === "action") return a.id === f.id;
    return false;
  }
  function dueOf(a, acc) {
    const it = acc != null ? itemFor(a, acc) : null;
    if (it && it.deadline) return { deadline: it.deadline, daysLeft: it.days_left != null ? it.days_left : daysTo(it.deadline) };
    return a.deadline ? { deadline: a.deadline, daysLeft: a.daysLeft != null ? a.daysLeft : daysTo(a.deadline) } : { deadline: null, daysLeft: null };
  }
  function forAccount(acc, f) {
    const k = String(acc);
    return (accIdx().get(k) || []).slice().sort((x, y) => (matches(y, f) - matches(x, f)) || (y.rank - x.rank)).map((a) => {
      const st = accState(a, k) || {};
      return Object.assign({ id: a.id, type: a.type, short: shortOf(a), group: TYPES[a.type].name, title: a.title, state: st.s || "waiting",
        step: st.s === "running" ? `step ${st.steps.length} of ${st.plan.length}` : "", match: matches(a, f), multi: multi(a), n: a.accounts.length, unit: a.unit }, dueOf(a, k));
    });
  }
  function accountRows(f) {
    const out = new Map(), credit = new Map((creditRows || []).map((r) => [String(r.id), r]));
    build().forEach((a) => {
      if (!matches(a, f)) return;
      (a.accounts || []).forEach((acc) => {
        const k = String(acc);
        if (out.has(k)) return;
        out.set(k, { id: k, item: itemFor(a, k), acct: acct(k), credit: credit.get(k) || null, anyItem: itemIdx().get(k) || null });
      });
    });
    return [...out.values()];
  }
  const waitingFor = (acc, f) => (accIdx().get(String(acc)) || []).filter((a) => matches(a, f) && !accState(a, acc));
  function blocked(verb) { return store.paused ? "paused" : verb !== "reject" && store.mode === "suggest" ? "suggest" : ""; }
  function pending(ids, f) {
    const by = {};
    let accounts = 0, actions = 0;
    ids.forEach((acc) => {
      const w = waitingFor(acc, f);
      if (w.length) accounts++;
      w.forEach((a) => { actions++; const k = shortOf(a); by[k] = (by[k] || 0) + 1; });
    });
    return { accounts, actions, byType: Object.entries(by).sort((x, y) => y[1] - x[1]).map(([label, n]) => ({ label, n })), blocked: blocked("approve"), paused: store.paused };
  }
  // Approve or reject the waiting actions of these accounts. An action on one account is decided whole; an action
  // over several accounts gets a run for the chosen ones.
  function decide(ids, f, verb, opt) {
    if (blocked(verb)) return null;
    const whole = [], subs = new Map(), touched = new Set();
    ids.forEach((acc) => waitingFor(acc, f).forEach((a) => {
      touched.add(String(acc));
      if (multi(a)) { let s = subs.get(a.id); if (!s) subs.set(a.id, (s = [])); s.push(String(acc)); }
      else if (!whole.includes(a.id)) whole.push(a.id);
    }));
    if (!whole.length && !subs.size) return null;
    const ok = verb === "approve", who = me(), now = Date.now(), runs = [];
    const reason = (opt && opt.reason) || "Other", note = (opt && opt.note) || "";
    let i = 0;
    whole.forEach((id) => {
      const a = byId(id);
      store.st[id] = ok ? { s: "running", at: now, by: who, plan: a.steps.slice(), steps: [], next: now + 120 + Math.min(i++, 40) * 90 } : { s: "rejected", at: now, by: who, reason, note };
    });
    subs.forEach((accs, id) => {
      const a = byId(id);
      store.rseq = (store.rseq || 0) + 1;
      const r = { k: store.rseq, aid: id, accs, s: ok ? "running" : "rejected", at: now, by: who };
      if (ok) Object.assign(r, { plan: subPlan(a, accs.length), steps: [], next: now + 120 + Math.min(i++, 40) * 90 });
      else Object.assign(r, { reason, note });
      store.runs.push(r);
      runs.push(r.k);
    });
    RUNIDX = null;
    const verbed = ok ? "Approved" : "Rejected", why = ok ? "" : `. Reason: ${reason}${note ? `. ${note}` : ""}`;
    const acts = whole.map(byId).concat([...subs.keys()].map(byId));
    let text;
    if (acts.length === 1 && multi(acts[0])) {
      const a = acts[0], n = subs.get(a.id).length;
      text = n === 1 ? `${verbed} ${quoted(a)} for account ${subs.get(a.id)[0]}${why}` : `${verbed} ${quoted(a)} for ${R.num(n)} of its ${R.num(a.accounts.length)} ${a.unit}${why}`;
    } else if (acts.length === 1) text = `${verbed} ${quoted(acts[0])}${why}`;
    else {
      const by = {};
      acts.forEach((a) => { const k = shortOf(a).toLowerCase(); by[k] = (by[k] || 0) + (subs.has(a.id) ? subs.get(a.id).length : 1); });
      text = `${verbed} the suggested actions for ${R.num(touched.size)} accounts (${Object.entries(by).map(([k, n]) => `${k} ${R.num(n)}`).join(", ")})${why}`;
    }
    log({ kind: ok ? "approve" : "reject", who, ids: whole, runs, text });
    save();
    if (ok) ensureTicker();
    refresh();
    return { accounts: touched.size, actions: whole.length + runs.length };
  }

  // --- decisions ----------------------------------------------------------------------------------------------------
  function me() {
    const r = (R.ROLES || []).find((x) => x.id === R.STATE.role);
    return `${r ? r.short : "Reviewer"} (you)`;
  }
  function log(entry) {
    store.seq = (store.seq || 0) + 1;
    store.log.unshift(Object.assign({ k: store.seq, t: Date.now() }, entry));
    store.log = store.log.slice(0, 80);
  }
  const quoted = (a) => `“${a.title}”`;
  // An action with accounts already decided one by one is approved for the rest only.
  function approve(ids, auto) {
    if (store.paused) return;
    if (store.mode === "suggest" && !auto) return;
    const acts = ids.map(byId).filter((a) => a && !handled(a));
    if (!acts.length) return;
    const who = auto ? AGENT : me(), now = Date.now(), whole = [], runs = [];
    let rest = 0;
    acts.forEach((a, i) => {
      const next = now + 120 + Math.min(i, 40) * 90;
      const left = partOf(a) ? a.accounts.map(String).filter((x) => !runFor(a.id, x)) : null;
      if (left) {
        store.rseq = (store.rseq || 0) + 1;
        store.runs.push({ k: store.rseq, aid: a.id, accs: left, s: "running", at: now, by: who, plan: subPlan(a, left.length), steps: [], next });
        runs.push(store.rseq);
        rest = left.length;
      } else {
        store.st[a.id] = { s: "running", at: now, by: who, plan: a.steps.slice(), steps: [], next };
        whole.push(a.id);
      }
    });
    RUNIDX = null;
    const one = acts.length === 1 ? acts[0] : null;
    const text = one ? (auto ? `Ran ${quoted(one)} on its own (routine tier)` : runs.length ? `Approved ${quoted(one)} for the other ${R.num(rest)} ${rest === 1 ? one.unit.replace(/s$/, "") : one.unit}` : `Approved ${quoted(one)}`)
      : `Approved all ${R.num(acts.length)} actions in ${TYPES[acts[0].type].name.toLowerCase()}`;
    log({ kind: auto ? "auto" : "approve", who, ids: whole, runs, text });
    save();
    ensureTicker();
    refresh();
  }
  function autoRun() {
    if (store.mode !== "auto" || store.paused) return;
    // an action a person has rejected for some accounts stays with that person
    build().filter((a) => a.tier === "routine" && !handled(a) && !(store.held && store.held[a.id]) && !(partOf(a) || {}).rej).forEach((a) => approve([a.id], true));
  }
  function undo(k) {
    const e = store.log.find((x) => x.k === k);
    if (!e || e.undone || Date.now() - e.t > UNDO_MS) return;
    e.undone = true;
    // An undone action stays with the person; the agent does not run it again on its own.
    store.held = store.held || {};
    const runAccs = sum((e.runs || []).map((k) => store.runs.find((r) => r.k === k)).filter(Boolean), (r) => r.accs.length);
    (e.ids || []).forEach((id) => { delete store.st[id]; store.held[id] = 1; });
    if (e.runs && e.runs.length) { const ks = new Set(e.runs); store.runs = store.runs.filter((r) => !ks.has(r.k)); RUNIDX = null; }
    const one = e.ids && e.ids.length === 1 && !(e.runs && e.runs.length) ? byId(e.ids[0]) : null;
    const n = (e.ids || []).length + (e.runs || []).length;
    const what = runAccs ? `the decision on ${R.num(runAccs + (e.ids || []).length)} accounts` : null;
    log({ kind: "undo", who: me(), ids: e.ids, text: e.kind === "reject" ? `Restored ${one ? quoted(one) : what || "the actions"}` : `Undid ${one ? quoted(one) : what || `${R.num(n)} ${n === 1 ? "action" : "actions"}`}; recalled before the payer acted (simulated)` });
    save();
    refresh();
  }

  let timer = null;
  function ensureTicker() { if (!timer) timer = setInterval(tick, 200); }
  function tick() {
    if (store.paused) return;
    const now = Date.now();
    let changed = false, running = 0;
    Object.values(store.st).concat(store.runs).forEach((st) => {
      if (!st || st.s !== "running") return;
      running++;
      if (now < (st.next || 0)) return;
      st.steps.push({ t: now, label: st.plan[st.steps.length] });
      st.next = now + STEP_MS;
      changed = true;
      if (st.steps.length >= st.plan.length) st.s = "sent";
    });
    if (changed) { save(); refresh(); }
    if (!running) { clearInterval(timer); timer = null; }
  }

  // --- drawing ------------------------------------------------------------------------------------------------------
  const TICK = `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M2.5 7.4 5.6 10.3 11.5 3.8" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>`;
  const OPEN = `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="4.2" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>`;
  const CHEV = `<svg class="ac-chev" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>`;
  const unitText = (a) => (a.n === 1 ? a.unit.replace(/s$/, "") : a.unit);
  const ic = (n) => R.ic(n);
  function dueHtml(a) {
    if (!a.deadline) return `<b>—</b><small>no deadline</small>`;
    const d = a.daysLeft != null ? a.daysLeft : daysTo(a.deadline);
    return `<b>${R.dateShort(a.deadline)}</b><small>${d < 0 ? `${R.num(-d)} days overdue` : d === 0 ? "due today" : d === 1 ? "1 day left" : `${R.num(d)} days left`}</small>`;
  }
  const channelText = (a) => { const c = String(a.channel || "").replace(/^the /, ""); return c.charAt(0).toUpperCase() + c.slice(1); };
  const draftText = (a) => (store.edits[a.id] != null ? store.edits[a.id] : (a.preview && a.preview.text) || "");
  function sideHtml(a, st, acc) {
    if (st.s === "running") return `<span class="ac-chip is-run">Step ${st.steps.length} of ${st.plan.length}</span>`;
    if (st.s === "sent") return `<span class="ac-chip is-sent">${a.tier === "routine" && st.by === AGENT ? "Ran on its own" : "Approved"} ${clock(st.at)}</span>`;
    if (st.s === "rejected") return `<span class="ac-chip is-rej">Rejected</span>`;
    if (st.s === "done") return `<span class="ac-chip is-sent">Decided by account</span>`;
    if (store.mode === "suggest") return `<span class="ac-chip">Suggested</span>`;
    const one = acc != null && multi(a);
    return `<button type="button" class="btn btn-ink ac-approve" data-ac="${one ? "approve-acc" : "approve"}" ${store.paused ? "disabled" : ""}>${ic("approve")}<span>${one ? "Approve for this account" : "Approve"}</span></button>`;
  }
  function partText(a) {
    const p = partOf(a);
    if (!p) return "";
    const n = R.num(a.accounts.length);
    return p.ok ? `${R.num(p.ok)} of ${n} approved${p.rej ? `, ${R.num(p.rej)} rejected` : ""}` : `${R.num(p.rej)} of ${n} rejected`;
  }
  function detailHtml(a, st, acc) {
    const T = TYPES[a.type];
    const one = acc != null && multi(a);
    const key = one ? `${a.id}|${acc}` : a.id;
    const editing = ui.editing === a.id && !st.s;
    const pv = a.preview || {};
    const txt = draftText(a);
    const why = a.why.map((w) => `<li class="${w.ok ? "ok" : "todo"}">${w.ok ? TICK : OPEN}<span>${esc(w.text)}</span></li>`).join("");
    const now = Date.now();
    const steps = st.plan ? `<ol class="ac-steps">${st.plan.map((label, i) => {
      const s = st.steps[i];
      return s ? `<li class="${now - s.t < 500 ? "is-new" : ""}">${TICK}<span>${esc(label)}</span><time>${clock(s.t, true)}</time></li>`
        : `<li class="todo">${OPEN}<span>${esc(label)}</span><time></time></li>`;
    }).join("")}</ol><p class="ac-sim">The submission is simulated in this demo.</p>` : "";
    const rejected = st.s === "rejected" ? `<p class="ac-rejected">Rejected by ${esc(st.by)} at ${clock(st.at)}. Reason: ${esc(st.reason)}${st.note ? `. ${esc(st.note)}` : ""}</p>` : "";
    const rejectForm = ui.rejecting === key && !st.s ? `<div class="ac-reject">
        <label>Reason <select data-ac-reason>${REASONS.map((r) => `<option>${esc(r)}</option>`).join("")}</select></label>
        <input type="text" data-ac-note placeholder="Note for the log (optional)" aria-label="Note for the log">
        <button type="button" class="btn btn-ink" data-ac="reject-ok">${one ? "Reject for this account" : "Reject"}</button><button type="button" class="btn" data-ac="reject-cancel">Cancel</button>
      </div>` : "";
    const acctId = a.accounts && a.accounts.length === 1 ? a.accounts[0] : null;
    const buttons = [];
    if (!st.s) {
      if (store.mode !== "suggest" && one) {
        const left = a.accounts.filter((x) => !runFor(a.id, x)).length;
        buttons.push(`<button type="button" class="btn btn-ink" data-ac="approve-acc" ${store.paused ? "disabled" : ""}>${ic("approve")}<span>Approve for this account</span></button>`);
        if (!store.st[a.id] && left > 1) buttons.push(`<button type="button" class="btn" data-ac="approve" ${store.paused ? "disabled" : ""}>${ic("approve")}<span>${left === a.accounts.length ? `Approve for all ${R.num(left)} ${esc(a.unit)}` : `Approve for the ${R.num(left)} ${esc(a.unit)} still waiting`}</span></button>`);
      } else if (store.mode !== "suggest") buttons.push(`<button type="button" class="btn btn-ink" data-ac="approve" ${store.paused ? "disabled" : ""}>${ic("approve")}<span>${a.tier === "routine" ? "Approve and run" : "Approve and send"}</span></button>`);
      if (pv.text && !editing) buttons.push(`<button type="button" class="btn" data-ac="edit">${ic("edit")}<span>Edit the draft</span></button>`);
      if (editing) buttons.push(`<button type="button" class="btn btn-ink" data-ac="edit-save">${ic("approve")}<span>Save the draft</span></button><button type="button" class="btn" data-ac="edit-cancel">Cancel</button>`);
      if (ui.rejecting !== key) buttons.push(`<button type="button" class="btn" data-ac="${one ? "reject-acc" : "reject"}">${ic("reject")}<span>${one ? "Reject for this account" : "Reject"}</span></button>`);
    }
    if (multi(a) && acc == null) buttons.push(`<button type="button" class="btn" data-ac="show">${ic("table")}<span>Show the ${R.num(a.accounts.length)} ${esc(a.unit)}</span></button>`);
    buttons.push(`<button type="button" class="btn" data-ac="ask">${ic("ask")}<span>Ask Copilot</span></button>`);
    if (acctId) buttons.push(`<button type="button" class="btn" data-ac="open">${ic("open")}<span>Open the account</span></button>`);
    return `<div class="ac-detail">
      <p class="ac-facts">${a.owed ? `Owed back <b>${R.usdFull(a.amount)}</b>, a compliance risk` : `Expected recovery <b>${a.ev == null ? "—" : R.usd(a.ev)}</b>`}<span class="ac-dot">·</span>Owning team <b>${esc(a.team || "")}</b><span class="ac-dot">·</span><b>${a.tier === "routine" ? "Routine tier, may run on its own" : "Waits for a person to approve"}</b><span class="ac-dot">·</span>Channel <b>${esc(channelText(a))}</b>${one ? `<span class="ac-dot">·</span><b>This account is one of ${R.num(a.accounts.length)} ${esc(a.unit)} in the action</b>` : ""}</p>
      <div class="ac-cols">
        <div class="ac-why"><h4>Why the agent prepared it</h4><ul class="ac-checks">${why}</ul></div>
        <div class="ac-prev"><h4>${esc(pv.label || "What it prepared")}${store.edits[a.id] != null ? " (edited)" : ""}</h4>
          ${pv.table ? table(pv.table[0], pv.table[1]) : ""}
          ${pv.text ? (editing ? `<textarea class="ac-edit" data-ac-edit="${esc(a.id)}" aria-label="Edit the draft">${esc(ui.draft[a.id] != null ? ui.draft[a.id] : txt)}</textarea>` : `<pre class="ac-doc">${esc(txt)}</pre>`) : ""}
        </div>
      </div>
      ${steps}${rejected}${rejectForm}
      <div class="ac-acts">${buttons.join("")}</div>
    </div>`;
  }
  function rowHtml(a, num, open, acc) {
    // an action whose every account was decided one by one reads as decided
    const st = (acc != null ? accState(a, acc) : store.st[a.id] || (handled(a) ? { s: "done" } : null)) || {};
    const part = acc == null && (!st.s || st.s === "done") ? partText(a) : "";
    return `<li class="ac-row${st.s ? ` is-${st.s}` : ""}${open ? " is-open" : ""}" data-ac-row="${esc(a.id)}">
      <div class="ac-line">
        <span class="ac-num">${num}</span>
        <button type="button" class="ac-what" data-ac="row" aria-expanded="${open}">
          <span class="ac-title">${esc(a.title)}</span><span class="ac-subj">${part ? `<b class="ac-part">${esc(part)}</b> · ` : ""}${esc(a.subject || "")}</span>
        </button>
        ${a.owed ? `<span class="ac-fig"><b>${R.usd(a.amount)}</b><small>owed back</small></span>
        <span class="ac-fig ac-fig-p"><b>${R.num(a.n)}</b><small>${esc(unitText(a))}</small></span>` : `<span class="ac-fig"><b>${R.usd(a.amount)}</b><small>${R.num(a.n)} ${esc(unitText(a))}</small></span>
        <span class="ac-fig ac-fig-p"><b>${a.p == null ? "—" : pct0(a.p)}</b><small>chance it pays</small></span>`}
        <span class="ac-fig ac-fig-d">${dueHtml(a)}</span>
        <span class="ac-side">${sideHtml(a, st, acc)}</span>
      </div>
      ${open ? detailHtml(a, st, acc) : ""}
    </li>`;
  }
  function groupHtml(g, gi) {
    const T = TYPES[g.type];
    const open = ui.open.has(g.type);
    const waiting = g.acts.filter((a) => !handled(a));
    const nHandled = g.acts.length - waiting.length;
    const shown = ui.more.has(g.type) ? g.acts.slice(0, ROWS_ALL) : g.acts.slice(0, ROWS_DEFAULT);
    const tiers = new Set(g.acts.map((a) => a.tier));
    const tierText = tiers.size > 1 ? "Some routine, some wait for a person" : tiers.has("routine") ? "Routine, may run on its own" : "Waits for a person";
    const all = store.mode !== "suggest" && waiting.length > 1
      ? `<button type="button" class="btn ac-gall" data-ac="approve-group" ${store.paused ? "disabled" : ""}>${ic("approve")}<span>Approve all ${R.num(waiting.length)}</span></button>` : "";
    const wf = window.RCMWorklist && window.RCMWorklist.filter ? window.RCMWorklist.filter() : null;
    const on = !!(wf && wf.kind === "type" && wf.id === g.type);
    const show = g.acts.some((a) => (a.accounts || []).length)
      ? `<button type="button" class="btn ac-gshow${on ? " is-on" : ""}" data-ac="show-group" aria-pressed="${on}">${ic("table")}<span>${on ? "Listed below" : "Show the accounts"}</span></button>` : "";
    const more = g.acts.length > ROWS_DEFAULT
      ? `<button type="button" class="ac-more" data-ac="more">${ui.more.has(g.type) ? "Show the top three" : `Show ${g.acts.length > ROWS_ALL ? `the top ${ROWS_ALL}` : `all ${R.num(g.acts.length)}`}`}</button>` : "";
    return `<section class="ac-group${open ? " is-open" : ""}${on ? " is-listed" : ""}" data-ac-group="${esc(g.type)}">
      <div class="ac-ghead">
        <button type="button" class="ac-gtoggle" data-ac="group" aria-expanded="${open}"><span class="ac-gnum">${gi + 1}</span><span class="ac-gname">${esc(T.name)}</span>${CHEV}</button>
        <span class="ac-gmeta">${R.num(g.acts.length)} ${g.acts.length === 1 ? "action" : "actions"}, ${g.acts.every((a) => a.owed) ? `${R.usd(g.amount)} owed back, a compliance risk` : `${R.usd(g.amount)} at stake${g.acts.some((a) => a.ev != null) ? `, ${R.usd(g.ev)} expected` : ""}`}${nHandled ? `, ${R.num(nHandled)} handled` : ""}<span class="ac-gtier">${tierText}</span></span>
        ${show || all ? `<span class="ac-gbtns">${show}${all}</span>` : ""}
      </div>
      ${open ? `<ol class="ac-list">${shown.map((a, i) => rowHtml(a, `${gi + 1}.${i + 1}`, ui.rows.has(a.id))).join("")}</ol>${more}` : ""}
    </section>`;
  }
  function headHtml() {
    const acts = build();
    const tot = acts.filter((a) => a.inTotal);
    const amount = sum(tot, (a) => a.amount), ev = sum(tot, (a) => a.ev);
    const accounts = sum(tot, (a) => a.n);
    const hours = sum(acts, (a) => a.mins) / 60;
    const cs = creditSummary();
    const owedLine = cs ? `Separately, ${R.num(cs.total.n)} credit balances owe ${R.usd(cs.total.owed)} back to payers and patients. ` : "";
    const modeLine = store.mode === "suggest" ? "In Suggest only, the agent prepares each action and your team sends it from Epic."
      : store.mode === "auto" ? "With Routine actions run on their own, the routine tier runs without approval and sends exceptions to a person; everything else waits for approval."
        : "In Act with approval, every action waits for a person; approve one action or a whole group.";
    const mins = Object.values(TYPES).filter((t) => t.min).map((t) => `${t.per} ${t.min}`).join(", ");
    tabCount(acts);
    return `<div class="ac-top">
        <div class="ac-lead">
          <div class="eyebrow">Prepared overnight by the operations agent</div>
          <h2 class="ac-h">The agent prepared ${R.num(acts.length)} actions worth ${R.usd(ev)} in expected recovery</h2>
        </div>
        <div class="ac-ctl">
          <div class="seg ac-mode" role="group" aria-label="What the agent may do">${MODES.map((m) => `<button type="button" data-ac="mode" data-mode="${m.id}" aria-pressed="${store.mode === m.id}">${esc(m.label)}</button>`).join("")}</div>
          <button type="button" class="btn ac-pause${store.paused ? " btn-ink" : ""}" data-ac="pause" aria-pressed="${store.paused}">${ic(store.paused ? "play" : "pause")}<span>${store.paused ? "Resume the agent" : "Pause the agent"}</span></button>
        </div>
      </div>
      <p class="ac-strip"><b>${R.num(acts.length)} actions</b> on <b>${R.num(accounts)} accounts</b>, built from the work queues, the findings and the chart evidence, with <b>${R.usd(amount)}</b> at stake, <b>${R.usd(ev)}</b> of expected recovery and about <b>${R.num(hours)} staff hours</b> of work by hand. ${owedLine}${modeLine}</p>
      ${store.paused ? `<p class="ac-paused">Paused at ${clock(store.pausedAt)} by ${esc(store.pausedBy)}. Nothing runs or sends until you resume.</p>` : ""}
      ${R.moreInfo("acHowInfo", "How the agent works", [
        { label: "How it works", html: "Each night the agent reads the work queues, the findings, the scheduled visits and the chart evidence on Epic-linked accounts, builds candidate actions and checks that each deadline is still open and that the evidence is on file. It ranks the actions by expected recovery." },
        { label: "Who decides", html: "Routine actions are low risk and quick to undo (eligibility 270/271, claim status 276/277, payment-plan offers); they run on their own when you allow it and send exceptions to a person. Everything that sends a claim, a letter, money or a physician query waits for a person. Pause stops the agent at once, and every decision lands in the activity log with undo for five minutes." },
        { label: "Hours saved", html: `The estimate assumes these manual minutes per item, to be replaced with your own time studies. ${esc(mins.charAt(0).toUpperCase() + mins.slice(1))}, a dispute packet 240.` },
        { label: "Simulated here", html: "Submissions in this demo are simulated. In production they go through the clearinghouse (X12 837, 270/271, 276/277, 278, 275), the payer portals and Epic work queues." },
      ])}`;
  }
  function logHtml() {
    const now = Date.now();
    const rows = store.log.slice(0, 40);
    const res = (e) => {
      if (e.undone || (e.kind !== "approve" && e.kind !== "auto")) return "";
      const all = (e.ids || []).map((id) => store.st[id]).concat((e.runs || []).map((k) => store.runs.find((r) => r.k === k)));
      if (!all.length) return "";
      if (all.length === 1) { const st = all[0]; return st && st.steps && st.steps.length ? st.steps[st.steps.length - 1].label : ""; }
      const done = all.filter((st) => st && st.s === "sent").length;
      return `${R.num(done)} of ${R.num(all.length)} done`;
    };
    return `<h3>Activity log</h3><p class="ac-log-sub">Newest first. Undo stays open for five minutes.</p>
      ${rows.length ? `<ol>${rows.map((e) => {
        const r = res(e);
        const canUndo = (e.kind === "approve" || e.kind === "auto" || e.kind === "reject") && !e.undone && now - e.t < UNDO_MS;
        return `<li class="${e.undone ? "is-undone" : ""}"><div class="ac-log-top"><time>${clock(e.t)}</time><span>${esc(e.who)}</span></div>
          <p>${esc(e.text)}</p>${r ? `<p class="ac-log-res">${esc(r)}</p>` : ""}
          ${canUndo ? `<button type="button" class="ac-undo" data-ac="undo" data-log="${e.k}">Undo</button>` : ""}</li>`;
      }).join("")}</ol>` : `<p class="ac-log-empty">Approvals, edits, rejections and the agent's own runs appear here with who acted and when.</p>`}`;
  }

  // --- the Operations section and the account panels ---------------------------------------------------------------
  let opsRoot = null;
  const panels = [];
  function keepFocus(root, draw) {
    const ae = document.activeElement;
    const keep = ae && root.contains(ae) && ae.matches("textarea[data-ac-edit]") ? { id: ae.dataset.acEdit, s: ae.selectionStart, e: ae.selectionEnd, top: ae.scrollTop } : null;
    // an open reject form keeps its reason, its note and the focus through a redraw
    const n0 = root.querySelector("[data-ac-note]"), r0 = root.querySelector("[data-ac-reason]");
    const form = n0 || r0 ? { note: n0 ? n0.value : "", reason: r0 ? r0.value : null, focus: ae && ae === n0 ? "note" : ae && ae === r0 ? "reason" : "", at: n0 && ae === n0 ? n0.selectionStart : 0 } : null;
    draw();
    if (keep) {
      const t = root.querySelector(`textarea[data-ac-edit="${CSS.escape(keep.id)}"]`);
      if (t) { t.focus(); t.setSelectionRange(keep.s, keep.e); t.scrollTop = keep.top; }
    }
    if (form) {
      const n1 = root.querySelector("[data-ac-note]"), r1 = root.querySelector("[data-ac-reason]");
      if (n1) n1.value = form.note;
      if (r1 && form.reason != null) r1.value = form.reason;
      if (form.focus === "note" && n1) { n1.focus(); n1.setSelectionRange(form.at, form.at); } else if (form.focus === "reason" && r1) r1.focus();
    }
  }
  function bindAsk(root) {
    root.querySelectorAll("[data-ac-row]").forEach((li) => { const a = byId(li.dataset.acRow); if (a) R.bindAsk(li, askCtx(a)); });
  }
  function drawHead() {
    const h = opsRoot.querySelector(".ac-headwrap");
    h.innerHTML = headHtml();
    R.bindInfoToggles(h);
  }
  function drawGroups() {
    const host = opsRoot.querySelector(".ac-groups");
    keepFocus(host, () => { host.innerHTML = groups().map((g, i) => groupHtml(g, i)).join(""); });
    bindAsk(host);
  }
  function drawLog() { opsRoot.querySelector(".ac-log").innerHTML = logHtml(); }
  function renderOps(root) {
    if (!root) return;
    opsRoot = root;
    const gs = groups();
    if (!ui.init) {
      ui.init = true;
      gs.slice(0, OPEN_GROUPS).forEach((g) => ui.open.add(g.type));
      if (gs[0] && gs[0].acts[0]) ui.rows.add(gs[0].acts[0].id);
    }
    root.innerHTML = `<div class="ac-headwrap"></div><div class="ac-body"><div class="ac-groups"></div><aside class="ac-log" aria-label="Activity log"></aside></div>`;
    drawHead();
    drawGroups();
    drawLog();
    bindRoot(root);
    autoRun();
  }
  function drawAccount(el, id) {
    const acc = String(id);
    const acts = (accIdx().get(acc) || []).slice();
    keepFocus(el, () => {
      el.innerHTML = acts.length
        ? `<div class="ac-acct" data-acc="${esc(acc)}"><div class="ac-acct-head">Prepared overnight by the operations agent${acts.length > 1 ? `, ${R.num(acts.length)} actions` : ""}</div><ol class="ac-list">${acts.map((a, i) => rowHtml(a, String(i + 1), ui.rows.has(a.id) || (i === 0 && !ui.closed.has(a.id)), acc)).join("")}</ol></div>`
        : `<p class="ac-acct-none">The operations agent has no suggested action for this account.</p>`;
    });
    bindAsk(el);
  }
  // the count on the Agent actions tab
  function tabCount(acts) {
    const tabN = document.getElementById("opsTabActionsN");
    if (tabN) tabN.textContent = `${R.num((acts || build()).filter((a) => !handled(a)).length)} waiting`;
  }
  function refresh(withHead) {
    if (opsRoot && opsRoot.isConnected) { if (withHead) drawHead(); else tabCount(); drawGroups(); drawLog(); }
    for (let i = panels.length - 1; i >= 0; i--) {
      if (!panels[i].el.isConnected) { panels.splice(i, 1); continue; }
      drawAccount(panels[i].el, panels[i].id);
    }
    if (window.RCMWorklist && window.RCMWorklist.refresh) window.RCMWorklist.refresh();
  }

  function askCtx(a) {
    const T = TYPES[a.type];
    const text = draftText(a);
    return {
      kind: "Agent action", title: a.title, sub: `${T.name}, ${R.usd(a.amount)}, ${R.num(a.n)} ${unitText(a)}`,
      context: `Action prepared by the operations agent (${T.name}). ${a.title}. ${a.subject || ""}. ${R.num(a.n)} ${unitText(a)}; ${R.usdFull(a.amount)}${a.owed ? " owed back (a compliance risk, no recovery)" : `; expected recovery ${a.ev == null ? "not estimated" : R.usdFull(a.ev)}`}; ` +
        `chance it pays ${a.p == null ? "not estimated" : pct0(a.p)}; deadline ${a.deadline ? R.date(a.deadline) : "none"}; owning team ${a.team}; ${a.tier === "routine" ? "routine tier" : "waits for approval"}; sent through ${a.channel}. ` +
        `Evidence: ${a.why.map((w) => (w.ok ? "" : "still to do, ") + w.text).join("; ")}. ${text ? `Draft: ${text}` : ""} Account ids: ${(a.accounts || []).slice(0, 12).join(", ")}. Data as of ${D.meta.as_of}.`,
      prompts: [T.prompt, "What should the agent check before this goes out?", "Why is this action ranked here?"],
      prompt: T.prompt,
    };
  }

  function onClick(ev) {
    const b = ev.target.closest("[data-ac]");
    if (!b) return;
    const act = b.dataset.ac;
    const row = b.closest("[data-ac-row]");
    const id = row ? row.dataset.acRow : null;
    const a = id ? byId(id) : null;
    const g = b.closest("[data-ac-group]");
    const inPanel = !!b.closest(".ac-acct");
    const accEl = b.closest("[data-acc]");
    const acc = accEl ? accEl.dataset.acc : null;
    const WL = window.RCMWorklist;
    switch (act) {
      case "row": {
        const isOpen = row.classList.contains("is-open");
        if (isOpen) { ui.rows.delete(id); ui.closed.add(id); } else { ui.rows.add(id); ui.closed.delete(id); }
        refresh();
        if (!isOpen && !inPanel) { const r = document.querySelector(`#opsActions [data-ac-row="${CSS.escape(id)}"]`); if (r && r.getBoundingClientRect().top < 60) r.scrollIntoView({ block: "start" }); }
        break;
      }
      case "group": { const t = g.dataset.acGroup; if (ui.open.has(t)) ui.open.delete(t); else ui.open.add(t); refresh(); break; }
      case "more": { const t = g.dataset.acGroup; if (ui.more.has(t)) ui.more.delete(t); else ui.more.add(t); refresh(); break; }
      case "approve": if (a) { ui.rows.add(a.id); ui.closed.delete(a.id); approve([a.id]); } break;
      case "approve-acc": if (a && acc != null) { ui.rows.add(a.id); ui.closed.delete(a.id); decide([acc], { kind: "action", id: a.id }, "approve"); } break;
      case "approve-group": {
        const grp = groups().find((x) => x.type === g.dataset.acGroup);
        if (grp) approve(grp.acts.filter((x) => !handled(x)).map((x) => x.id));
        break;
      }
      case "show-group": if (WL) { const f = WL.filter(); WL.show(f && f.kind === "type" && f.id === g.dataset.acGroup ? null : { kind: "type", id: g.dataset.acGroup }); } break;
      case "show": if (a && WL) WL.show({ kind: "action", id: a.id }); break;
      case "edit": if (a) { ui.editing = a.id; ui.draft[a.id] = draftText(a); refresh(); const t = document.querySelector(`textarea[data-ac-edit="${CSS.escape(a.id)}"]`); if (t) t.focus(); } break;
      case "edit-cancel": ui.editing = null; refresh(); break;
      case "edit-save": if (a) {
        const t = row.querySelector("textarea[data-ac-edit]");
        store.edits[a.id] = t ? t.value : ui.draft[a.id];
        ui.editing = null;
        log({ kind: "edit", who: me(), ids: [a.id], text: `Edited the draft for ${quoted(a)}` });
        save(); refresh();
      } break;
      case "reject": if (a) { ui.rejecting = a.id; ui.rows.add(a.id); refresh(); } break;
      case "reject-acc": if (a && acc != null) { ui.rejecting = `${a.id}|${acc}`; ui.rows.add(a.id); refresh(); } break;
      case "reject-cancel": ui.rejecting = null; refresh(); break;
      case "reject-ok": if (a) {
        const sel = row.querySelector("[data-ac-reason]"), note = row.querySelector("[data-ac-note]");
        const r = sel ? sel.value : "Other", n = note ? note.value.trim() : "";
        ui.rejecting = null;
        if (acc != null && multi(a)) { decide([acc], { kind: "action", id: a.id }, "reject", { reason: r, note: n }); break; }
        store.st[a.id] = { s: "rejected", at: Date.now(), by: me(), reason: r, note: n };
        log({ kind: "reject", who: me(), ids: [a.id], text: `Rejected ${quoted(a)}. Reason: ${r}${n ? `. ${n}` : ""}` });
        save(); refresh();
      } break;
      case "ask": if (a && window.RCM_CHAT && window.RCM_CHAT.openWithContext) window.RCM_CHAT.openWithContext(askCtx(a)); break;
      case "open": if (a && window.RCMDrawer) {
        const it = a.item;
        window.RCMDrawer.open(a.accounts[0], acct(a.accounts[0]) || !it ? undefined : { patient_name: it.patient_name, service: it.service, service_desc: it.service_desc, payer: it.payer, service_date: it.service_date, reason: it.reason });
      } break;
      case "mode": {
        const m = b.dataset.mode;
        if (m === store.mode) break;
        store.mode = m;
        log({ kind: "mode", who: me(), text: `Set the agent to ${MODES.find((x) => x.id === m).label}` });
        save(); refresh(true); autoRun();
        break;
      }
      case "pause": {
        store.paused = !store.paused;
        if (store.paused) { store.pausedAt = Date.now(); store.pausedBy = me(); }
        log({ kind: "pause", who: me(), text: store.paused ? "Paused the agent" : "Resumed the agent" });
        save(); refresh(true);
        if (!store.paused) { ensureTicker(); autoRun(); }
        break;
      }
      case "undo": undo(+b.dataset.log); break;
      default: break;
    }
  }
  function onInput(ev) {
    const t = ev.target;
    if (t && t.matches && t.matches("textarea[data-ac-edit]")) ui.draft[t.dataset.acEdit] = t.value;
  }
  function bindRoot(root) {
    if (root.__acBound) return;
    root.__acBound = true;
    root.addEventListener("click", onClick);
    root.addEventListener("input", onInput);
  }

  R.onRender("operations", () => { renderOps(document.getElementById("opsActions")); });
  if (Object.values(store.st).concat(store.runs).some((s) => s && s.s === "running")) ensureTicker();

  window.RCMActions = {
    renderForAccount(el, account) {
      if (!el) return;
      const id = account && typeof account === "object" ? (account.id != null ? account.id : account.account_id) : account;
      if (id == null) { el.innerHTML = ""; return; }
      const p = panels.find((x) => x.el === el);
      if (p) p.id = id; else panels.push({ el, id });
      bindRoot(el);
      drawAccount(el, id);
    },
    list() {
      return build().map((a) => ({ id: a.id, type: a.type, group: TYPES[a.type].name, title: a.title, subject: a.subject, accounts: (a.accounts || []).slice(), n: a.n,
        amount: a.amount, expected: a.ev, probability: a.p, deadline: a.deadline, team: a.team, tier: a.tier, status: (store.st[a.id] || {}).s || (handled(a) ? "decided" : "waiting") }));
    },
    forAccount,
    accounts: accountRows,
    pending,
    decide,
    types() {
      return groups().map((g) => {
        const accs = new Set();
        g.acts.forEach((a) => (a.accounts || []).forEach((x) => accs.add(String(x))));
        return { type: g.type, name: TYPES[g.type].name, short: TYPES[g.type].short, actions: g.acts.length, accounts: accs.size };
      });
    },
    describe(f) {
      if (!f) return null;
      if (f.kind === "any") return { label: "Any suggested action", name: "with a suggested action" };
      if (f.kind === "type") return TYPES[f.id] ? { label: TYPES[f.id].name, name: `in ${TYPES[f.id].name.toLowerCase()}` } : null;
      const a = byId(f.id);
      return a ? { label: clip(a.title, 64), title: a.title, name: `in “${clip(a.title, 64)}”`, n: a.accounts.length, unit: a.unit } : null;
    },
    redraw() { refresh(); },
    reasons: REASONS.slice(),
  };
})();
