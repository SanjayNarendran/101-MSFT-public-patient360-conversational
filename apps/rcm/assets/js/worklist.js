/* Account list on Operations (#opsWorklist), under the Pipeline and Agent actions tabs and shared by both. It lists every
   open account, or the accounts at the pipeline steps selected on the band (none, one or several), and narrows to the
   accounts with a suggested action, one action group or one action from Agent actions. Rows load 50 at a time into a
   scrolling table and Load the rest stops at 2,000; several steps merge into one list in the chosen order. Each row
   shows the operations agent's suggested actions for the account. Selected rows can be approved or rejected together,
   and a row opens the account panel, where each action can be approved for that account alone.
   window.RCMWorklist = { steps(), toggleStep(id), show(filter), filter(), reload(), refresh() } */
(function () {
  "use strict";
  const R = () => window.RCM;
  const A = () => window.RCMActions;
  const P = () => window.RCMPipeline;
  const FIRST = 50, MORE = 50, CAP = 2000, CHUNK = 250;
  // the pipeline step each work queue's items sit at, as the queue lines on the band count them
  const WQ_STEP = { WQ101: "eligibility", WQ102: "authorize", WQ201: "coding", WQ202: "coding", WQ203: "charges", WQ301: "bill", WQ302: "bill",
    WQ401: "denials", WQ402: "denials", WQ403: "denials", WQ404: "denials", WQ501: "payer", WQ502: "payer", WQ601: "posting", WQ701: "patient", WQ702: "patient" };
  const SORTCOL = {
    id: { ar: "account_id", work: "account_id" }, patient: { ar: "patient_name", work: "patient_name" }, hospital: { ar: "hospital", work: "hospital" },
    payer: { ar: "payer", work: "payer" }, service: { ar: "service", work: "service" }, where: { ar: "status", work: "reason" },
    date: { ar: "service_date", work: "service_date" }, days: { ar: "days_since_service", work: "age_days" }, amount: { ar: "balance", work: "amount" },
    step: { ar: "balance", work: "amount" },
  };

  const W = { steps: [], act: null, list: "main", sort: "amount", dir: "desc", feed: null, token: 0, loading: false, error: "", sample: false,
    sel: new Set(), rejecting: false, msg: "", popOpen: false, keepScroll: false, idsBusy: false };
  // account id -> { mrn, csn, claim, claims } from the server, kept across loads
  const IDS = new Map();

  const esc = (s) => R().esc(s == null ? "" : String(s));
  const ic = (n) => R().ic(n);
  const num = (n) => R().num(n);
  const lower1 = (s) => (s ? s.charAt(0).toLowerCase() + s.slice(1) : "");
  const chat = () => window.RCM_CHAT;
  const offline = () => !chat() || !chat().exploreRows || (chat().dataMode && chat().dataMode() === "file");
  const defs = () => P().defs();
  const stageOf = (id) => defs().stages.find((s) => s.id === id);
  const hospital = () => (P() ? P().hospital() : "");
  const facCode = (name) => (Object.values(R().FAC).find((f) => f.name === name) || {}).code;
  const shortHosp = (h) => String(h || "").replace(/^Contoso /, "");
  function daysSince(d) {
    if (!d) return null;
    return Math.round((R().parseDate(R().DATA.meta.as_of) - R().parseDate(String(d).slice(0, 10))) / 864e5);
  }

  // ---- rows: one shape for accounts, work items, scheduled visits and credit balances ---------------------------------
  function stepOfAr(status, hold) {
    const st = defs().stages.filter((s) => s.kind === "ar");
    const hit = st.find((s) => s.status.includes(status) && (!s.hold || (hold != null && s.hold.includes(hold)))) || st.find((s) => s.status.includes(status));
    return hit ? hit.id : null;
  }
  function rowAr(r) {
    const hold = r.hold_reason && r.hold_reason !== "Not on hold" ? r.hold_reason : "";
    return { id: String(r.account_id), kind: "ar", step: stepOfAr(r.status, r.hold_reason), patient: r.patient_name, hospital: r.hospital, payer: r.payer,
      service: r.service, where: r.status === "Unbilled (DNFB)" && hold ? `Unbilled, ${lower1(hold)}` : r.status, date: r.service_date,
      days: r.days_since_service, amount: r.balance, hold };
  }
  function rowWork(r, step) {
    return { id: String(r.account_id), kind: "work", step: step || WQ_STEP[r.wq_id] || null, patient: r.patient_name, hospital: r.hospital || R().facName(r.facility_code),
      payer: r.payer, service: [r.service, r.service_desc].filter(Boolean).join(" "), where: r.reason, date: r.service_date,
      days: r.age_days != null ? r.age_days : daysSince(r.service_date), amount: r.amount, queue: r.queue || "" };
  }
  function rowSched(r) {
    return { id: String(r.case_id), kind: "sched", step: "schedule", patient: r.patient_name, hospital: R().facName(r.facility_code), payer: r.payer_name,
      service: [r.drg ? `DRG ${r.drg}` : r.proc_code || "", r.proc_desc || r.drg_name || ""].filter(Boolean).join(" "),
      where: `Authorization ${lower1(r.auth_status_today || "")}, eligibility ${lower1(r.elig_status_today || "")}`, date: r.service_date,
      days: daysSince(r.service_date), amount: r.expected_allowed };
  }
  function rowAcct(a) {
    let step = stepOfAr(a.status, null);
    if (a.missing && (a.status === "Unbilled (DNFB)" || /charges/i.test(a.status))) step = "charges";
    else if (a.cdi && a.status === "Unbilled (DNFB)") step = "coding";
    return { id: String(a.id), kind: "ar", step, mrn: a.mrn || null, patient: a.name, hospital: R().facName(a.fac), payer: a.payer, service: a.svc, where: a.status,
      date: String(a.admit || "").slice(0, 10), days: daysSince(a.admit), amount: a.bal || (a.missing ? a.exp : 0) };
  }
  function rowCredit(c) {
    return { id: String(c.id), kind: "ar", step: "close", patient: c.name, hospital: c.hosp, payer: c.payer, service: "", where: "Credit balance", date: null, days: c.days, amount: -c.owed };
  }

  // ---- sources: the server's rows for each selected step, or rows held in the page --------------------------------
  const arStatuses = () => new Set(defs().stages.filter((s) => s.kind === "ar").flatMap((s) => s.status));
  function sampleAr(st, code) {
    const ok = arStatuses();
    return Object.values(R().accounts()).filter((a) => (st ? st.status.includes(a.status) : ok.has(a.status)) && (!code || a.fac === code))
      .map((a) => Object.assign(rowAcct(a), st ? { step: st.id } : {}));
  }
  function sampleWork(queue, stepId, code) {
    const D = R().DATA, wq = (((D.work || {}).queues || []).find((q) => q.queue === queue) || {}).wq_id;
    return ((D.work || {}).items || []).filter((i) => i.wq_id === wq && (!code || i.facility_code === code)).map((i) => rowWork(i, stepId));
  }
  function schedRows(code) { return (((R().DATA.sched || {}).rows) || []).filter((r) => !code || r.facility_code === code).map(rowSched); }
  function actionRows() {
    const h = hospital(), steps = W.steps;
    return (A() ? A().accounts(W.act) : []).map((x) => (x.item ? rowWork(x.item) : x.acct ? rowAcct(x.acct) : x.credit ? rowCredit(x.credit) : x.anyItem ? rowWork(x.anyItem)
      : { id: x.id, kind: "ar", step: null, patient: "", hospital: "", payer: "", service: "", where: "", date: null, days: null, amount: null }))
      .filter((r) => (!steps.length || steps.includes(r.step)) && (!h || r.hospital === h));
  }
  function sources(local) {
    if (W.act) return [{ local: actionRows() }];
    const h = hospital(), code = h ? facCode(h) : null;
    const hf = (f) => (h ? Object.assign(f, { hospital: [h] }) : f);
    const steps = W.steps.map(stageOf).filter(Boolean);
    if (!steps.length) return [local ? { local: sampleAr(null, code) } : { cube: "ar", filters: hf({}) }];
    return steps.map((st) => {
      if (st.kind === "sched") return { local: schedRows(code) };
      const q = st.kind === "work" ? st.queue : steps.length === 1 && W.list === "extra" && st.extra ? st.extra.queue : null;
      if (q) return local ? { local: sampleWork(q, st.id, code) } : { cube: "work", filters: hf({ queue: [q] }), step: st.id };
      const f = { status: st.status.slice() };
      if (st.hold) f.hold_reason = st.hold.slice();
      return local ? { local: sampleAr(st, code) } : { cube: "ar", filters: hf(f), step: st.id };
    });
  }

  // ---- the feed: merges the sources, each already in order, into one list in the same order ------------------------
  function cmpDir(x, y, sign) {
    const nx = x == null || x === "", ny = y == null || y === "";
    if (nx || ny) return nx && ny ? 0 : nx ? 1 : -1; // empty last either way, as the server sorts NULLS LAST
    const c = typeof x === "number" && typeof y === "number" ? x - y : String(x) < String(y) ? -1 : String(x) > String(y) ? 1 : 0;
    return sign * c;
  }
  function comparator() {
    const s = W.sort, sign = W.dir === "asc" ? 1 : -1;
    if (s === "step") {
      const order = Object.fromEntries(defs().stages.map((st, i) => [st.id, i]));
      return (a, b) => sign * ((order[a.step] != null ? order[a.step] : 99) - (order[b.step] != null ? order[b.step] : 99)) || cmpDir(a.amount, b.amount, -1);
    }
    const key = (r) => (s === "id" && isFinite(+r.id) ? +r.id : r[s]);
    return (a, b) => cmpDir(key(a), key(b), sign);
  }
  async function fetchServer(src, offset, limit) {
    const col = (SORTCOL[W.sort] || SORTCOL.amount)[src.cube];
    const r = await chat().exploreRows({ cube: src.cube, filters: src.filters, sort: col, dir: W.sort === "step" ? "desc" : W.dir, offset, limit, extra: src.cube === "work" });
    const ids = r.columns.map((c) => c.id);
    const rows = r.rows.map((x) => { const o = {}; ids.forEach((c, i) => { o[c] = x[i]; }); return src.cube === "ar" ? rowAr(o) : rowWork(o, src.step); });
    return { rows, total: r.total, sum: r.sums ? (src.cube === "ar" ? r.sums.balance : r.sums.amount) : null };
  }
  function makeFeed(srcs) {
    const cmp = comparator();
    srcs.forEach((s) => {
      Object.assign(s, { buf: [], off: 0, total: null, sum: null, done: false });
      if (s.local) { s.local.sort(cmp); s.total = s.local.length; s.sum = d3.sum(s.local, (r) => r.amount || 0); }
    });
    return { sources: srcs, cmp, out: [], total: 0, sum: 0 };
  }
  async function fill(s, want) {
    if (s.done || s.buf.length >= want) return;
    const limit = Math.min(1000, Math.max(want - s.buf.length, FIRST));
    const got = s.local ? { rows: s.local.slice(s.off, s.off + limit), total: s.local.length, sum: s.sum } : await fetchServer(s, s.off, limit);
    s.off += got.rows.length; s.total = got.total; s.sum = got.sum;
    for (const r of got.rows) s.buf.push(r);
    if (got.rows.length < limit || s.off >= s.total) s.done = true;
  }
  // Every source keeps at least as many rows ready as the round takes, so the merge never runs ahead of a source.
  async function pull(feed, n) {
    let need = n;
    while (need > 0) {
      const step = Math.min(need, CHUNK);
      await Promise.all(feed.sources.map((s) => fill(s, step)));
      let took = 0;
      while (took < step) {
        let best = null;
        for (const s of feed.sources) if (s.buf.length && (!best || feed.cmp(s.buf[0], best.buf[0]) < 0)) best = s;
        if (!best) break;
        feed.out.push(best.buf.shift());
        took++;
      }
      need -= took;
      if (took < step) break;
    }
    feed.total = d3.sum(feed.sources, (s) => s.total || 0);
    feed.sum = d3.sum(feed.sources, (s) => s.sum || 0);
  }

  async function reload(opt) {
    if (!(opt && opt.keepSel)) W.sel.clear();
    if (!(opt && opt.keepMsg)) W.msg = "";
    W.rejecting = false; W.keepScroll = false;
    const token = ++W.token;
    W.loading = true; W.error = ""; W.feed = null;
    render();
    let feed = null, sample = !W.act && offline();
    try {
      feed = makeFeed(sources(sample));
      await pull(feed, FIRST);
    } catch (e) {
      if (token !== W.token) return;
      // the server is out of reach: list the rows that ship with the app
      try { sample = true; feed = makeFeed(sources(true)); await pull(feed, FIRST); } catch (e2) { feed = null; W.error = `The accounts did not load (${e.message || e}).`; }
    }
    if (token !== W.token) return;
    W.feed = feed; W.sample = !!feed && sample && !W.act; W.loading = false;
    render();
    enrich(token);
  }
  // the MRN, encounter and claim of the rows on screen, looked up once per account
  async function enrich(token) {
    const feed = W.feed;
    if (!feed || offline() || !chat().exploreIds) return;
    const need = [...new Set(feed.out.filter((r) => r.kind !== "sched" && /^\d+$/.test(r.id) && !IDS.has(r.id)).map((r) => r.id))];
    if (!need.length) return;
    W.idsBusy = true;
    try {
      for (let i = 0; i < need.length; i += 1000) {
        const part = need.slice(i, i + 1000), res = await chat().exploreIds(part);
        part.forEach((id) => IDS.set(id, (res.rows || {})[id] || null));
      }
    } catch (e) { need.forEach((id) => { if (!IDS.has(id)) IDS.set(id, null); }); }
    W.idsBusy = false;
    if (token !== W.token || W.feed !== feed) return;
    W.keepScroll = true;
    render();
  }
  async function more(n) {
    const feed = W.feed;
    if (!feed || W.loading || n <= 0) return;
    const token = W.token;
    W.loading = true; renderFoot();
    try { await pull(feed, n); } catch (e) { W.error = `More rows did not load (${e.message || e}).`; }
    if (token !== W.token) return;
    W.loading = false; W.keepScroll = true;
    render();
    enrich(token);
  }

  // ---- filters ------------------------------------------------------------------------------------------------------
  function toggleStep(id) {
    const i = W.steps.indexOf(id);
    if (i >= 0) W.steps.splice(i, 1); else W.steps.push(id);
    const order = defs().stages.map((s) => s.id);
    W.steps.sort((a, b) => order.indexOf(a) - order.indexOf(b));
    W.list = "main";
    if (W.sort === "step" && W.steps.length === 1) { W.sort = "amount"; W.dir = "desc"; }
    if (P()) P().markSteps(W.steps);
    reload();
  }
  function setSteps(ids) { W.steps = ids.slice(); W.list = "main"; if (P()) P().markSteps(W.steps); }
  function setAct(f) { W.act = f; reload(); if (A()) A().redraw(); }
  function show(f) {
    setAct(f || null);
    const band = document.getElementById("opsWorklistBand");
    if (f && band) band.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function parseAct(v) {
    if (!v) return null;
    if (v === "any") return { kind: "any" };
    const [k, ...rest] = v.split(":");
    return { kind: k, id: rest.join(":") };
  }
  const actValue = (f) => (!f ? "" : f.kind === "any" ? "any" : `${f.kind}:${f.id}`);

  // ---- drawing ------------------------------------------------------------------------------------------------------
  function unitText() {
    if (W.act) return "accounts";
    const kinds = new Set(W.steps.map(stageOf).filter(Boolean).map((s) => (s.kind === "ar" && W.list === "extra" && s.extra && W.steps.length === 1 ? "work" : s.kind)));
    if (!kinds.size || (kinds.size === 1 && kinds.has("ar"))) return "accounts";
    if (kinds.size === 1 && kinds.has("sched")) return "visits";
    return "items";
  }
  const SORT_LABEL = { id: "account", patient: "patient", hospital: "hospital", payer: "payer", service: "service", step: "step", where: "where it sits", days: "days since service", amount: "amount" };
  function scopeText() {
    const names = W.steps.map((id) => stageOf(id).label);
    let s = names.length ? (names.length <= 2 ? `At ${names.join(" and ")}` : `At ${names.length} steps`) : W.act ? "At every step" : "Every open account across the nine account steps";
    if (W.act && A()) { const d = A().describe(W.act); if (d) s += `, ${d.name}`; }
    if (hospital()) s += `, at ${hospital()}`;
    return `${s}; sorted by ${SORT_LABEL[W.sort] || "amount"}, ${W.dir === "asc" ? "ascending" : "descending"}.`;
  }
  function stepsPop() {
    const cur = P().current(), G = defs().groups;
    const cnt = (id) => { const o = cur && cur.stages.find((x) => x.id === id); return o ? `${num(o.accounts)}` : ""; };
    return `<details class="wl-pop" data-wl-pop${W.popOpen ? " open" : ""}>
      <summary class="btn${W.steps.length ? " has-value" : ""}">${ic("pipeline")}<span>Steps${W.steps.length ? ` (${W.steps.length})` : ""}</span>${ic("chevron-down")}</summary>
      <div class="wl-pop-body" role="group" aria-label="Pipeline steps">
        ${G.map((g, gi) => `<div class="wl-pop-h">${esc(g)}</div>${defs().stages.filter((s) => s.group === gi).map((s) => `<label class="wl-pop-i"><input type="checkbox" data-wl-step="${s.id}"${W.steps.includes(s.id) ? " checked" : ""}><span>${esc(s.label)}</span><small>${cnt(s.id)}</small></label>`).join("")}`).join("")}
        <div class="wl-pop-foot"><button type="button" class="ac-more" data-wl-nosteps${W.steps.length ? "" : " disabled"}>Clear the steps</button></div>
      </div>
    </details>`;
  }
  function actPick() {
    if (!A()) return "";
    const types = A().types(), any = A().accounts({ kind: "any" }).length, f = W.act;
    const one = f && f.kind === "action" ? A().describe(f) : null;
    return `<div class="filter-pick wl-pick${f ? " has-value" : ""}"><label for="wlAct">${ic("agent")}<span>Suggested action</span></label>
      <select id="wlAct" data-wl-act>
        <option value="">Every account</option>
        <option value="any"${f && f.kind === "any" ? " selected" : ""}>With a suggested action (${num(any)})</option>
        <optgroup label="Action group">${types.filter((t) => t.accounts).map((t) => `<option value="type:${esc(t.type)}"${f && f.kind === "type" && f.id === t.type ? " selected" : ""}>${esc(t.name)} (${num(t.accounts)})</option>`).join("")}</optgroup>
        ${one ? `<optgroup label="One action"><option value="${esc(actValue(f))}" selected>${esc(one.label)}</option></optgroup>` : ""}
      </select></div>`;
  }
  function hospPick() {
    const ar = (window.RCM_EXPLORE.cubes || []).find((c) => c.id === "ar"), hd = ar && ar.dims.find((d) => d.id === "hospital");
    const h = hospital();
    return `<div class="filter-pick wl-pick${h ? " has-value" : ""}"><label for="wlHosp">${ic("filter")}<span>Hospital</span></label>
      <select id="wlHosp" data-wl-hosp><option value="">All hospitals</option>${(hd ? hd.values : []).map((v) => `<option value="${esc(v)}"${v === h ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>`;
  }
  function canExplore() {
    if (W.act || W.steps.length > 1 || !window.RCMExplore) return false;
    return !W.steps.length || stageOf(W.steps[0]).kind !== "sched";
  }
  function headHtml() {
    const f = W.feed, u = unitText();
    const title = f ? `${num(f.total)} ${u} · ${R().usd(f.sum, 1)}` : W.error ? "The accounts did not load" : "Loading the accounts";
    return `<div class="wl-head">
      <div class="wl-head-t"><h3 class="wl-title">${esc(title)}</h3><p class="wl-sub">${esc(scopeText())}</p></div>
      <div class="wl-tools">${stepsPop()}${actPick()}${hospPick()}${canExplore() ? `<button type="button" class="btn" data-wl-explore>${ic("explore")}<span>Open in Explore</span></button>` : ""}</div>
    </div>`;
  }
  function chipsHtml() {
    const chips = [];
    W.steps.forEach((id) => chips.push(`<button type="button" class="wl-chip" data-wl-unstep="${id}" aria-label="Remove the step ${esc(stageOf(id).label)}">${ic("pipeline")}<span>${esc(stageOf(id).label)}</span>${ic("close")}</button>`));
    const d = W.act && A() ? A().describe(W.act) : null;
    if (d) chips.push(`<button type="button" class="wl-chip is-act" data-wl-unact aria-label="Remove the action filter"${d.title ? ` title="${esc(d.title)}"` : ""}>${ic("agent")}<span>${esc(d.label)}</span>${ic("close")}</button>`);
    if (hospital()) chips.push(`<button type="button" class="wl-chip" data-wl-unhosp aria-label="Show all hospitals">${ic("filter")}<span>${esc(hospital())}</span>${ic("close")}</button>`);
    if (!chips.length) return `<div class="wl-chips is-empty"><span>No filter. Select steps on the band, or a group in Agent actions.</span></div>`;
    return `<div class="wl-chips">${chips.join("")}${chips.length > 1 ? `<button type="button" class="wl-clear" data-wl-clear>Clear all</button>` : ""}</div>`;
  }
  function stepDetailHtml() {
    if (W.steps.length !== 1 || W.act) return "";
    const st = stageOf(W.steps[0]), cur = P().current(), o = cur && cur.stages.find((x) => x.id === st.id);
    if (!o) return "";
    const lists = st.extra && o.extra && o.extra.items ? `<div class="wl-lists" role="group" aria-label="Which list">
        <button type="button" class="q-chip${W.list === "main" ? " on" : ""}" aria-pressed="${W.list === "main"}" data-wl-list="main">${num(o.accounts)} ${st.id === "payer" ? "billed accounts" : `accounts on ${esc(st.hold[0].toLowerCase().replace(/ hold$/, ""))} hold`}</button>
        <button type="button" class="q-chip${W.list === "extra" ? " on" : ""}" aria-pressed="${W.list === "extra"}" data-wl-list="extra">${num(o.extra.items)} ${esc(o.extra.text.split(",")[0])} (${esc(o.extra.wq)})</button>
      </div>` : "";
    const body = P().detailHtml(o);
    return body || lists ? `<div class="wl-step">${body}${lists}</div>` : "";
  }
  function selbarHtml() {
    if (!W.sel.size) return `<div class="wl-selwrap">${W.msg ? `<p class="wl-msg" role="status">${ic("approve")}<span>${esc(W.msg)}</span></p>` : ""}</div>`;
    const ids = [...W.sel], p = A() ? A().pending(ids, W.act) : { accounts: 0, actions: 0, byType: [], blocked: "", paused: false };
    const what = p.accounts
      ? `${num(p.accounts)} of them ${p.accounts === 1 ? "has" : "have"} a suggested action waiting${p.byType.length ? ` (${p.byType.map((t) => `${lower1(t.label)} ${num(t.n)}`).join(", ")})` : ""}`
      : "None of them has a suggested action waiting";
    const block = p.blocked === "paused" ? "The agent is paused; resume it in Agent actions to approve or reject." : p.blocked === "suggest" ? "The agent is set to Suggest only, so approving is off." : "";
    const n = p.accounts ? ` for ${num(p.accounts)} ${p.accounts === 1 ? "account" : "accounts"}` : "";
    const reasons = (A() && A().reasons) || ["Other"];
    return `<div class="wl-selwrap"><div class="wl-selbar" role="region" aria-label="Selected rows">
        <span class="wl-sel-n"><b>${num(W.sel.size)}</b> selected</span>
        <span class="wl-sel-what">${esc(what)}.${block ? ` ${esc(block)}` : ""}</span>
        <span class="wl-sel-acts">
          <button type="button" class="btn btn-ink" data-wl="approve"${!p.accounts || p.blocked ? " disabled" : ""}>${ic("approve")}<span>Approve${n}</span></button>
          <button type="button" class="btn" data-wl="reject"${!p.accounts || p.paused || W.rejecting ? " disabled" : ""}>${ic("reject")}<span>Reject${n}</span></button>
          <button type="button" class="btn" data-wl="clear-sel">${ic("close")}<span>Clear the selection</span></button>
        </span>
      </div>
      ${W.rejecting ? `<div class="ac-reject wl-reject">
        <label>Reason <select data-wl-reason>${reasons.map((r) => `<option>${esc(r)}</option>`).join("")}</select></label>
        <input type="text" data-wl-note placeholder="Note for the log (optional)" aria-label="Note for the log">
        <button type="button" class="btn btn-ink" data-wl="reject-ok">Reject${n}</button><button type="button" class="btn" data-wl="reject-cancel">Cancel</button>
      </div>` : ""}</div>`;
  }
  function cols() {
    return [
      { id: "id", label: "Account", cls: "mono", go: "account", title: "The hospital account (HAR): one per encounter, an inpatient stay or a visit. A scheduled visit shows its case number." },
      { id: "mrn", label: "MRN", cls: "mono", go: "patient", nosort: true, title: "The patient's medical record number" },
      { id: "patient", label: "Patient" },
      { id: "csn", label: "Encounter", cls: "mono", go: "encounter", nosort: true, title: "The Epic encounter (CSN). Accounts outside the Epic chart data were generated without one." },
      { id: "claim", label: "Claim", cls: "mono", go: "claim", nosort: true, title: "The account's latest claim. Unbilled accounts have no claim yet." },
      hospital() ? null : { id: "hospital", label: "Hospital" },
      { id: "payer", label: "Payer" }, { id: "service", label: "Service", wide: true },
      { id: "where", label: "Where it sits", wide: true, title: "The pipeline step, then the account's status, the work item's reason or the visit's authorization" },
      { id: "days", label: "Days", type: "int", title: "Days since the service; visits still to come show the days until it. Hover a row's days for the service date." },
      { id: "amount", label: "Amount", type: "usd2", title: "The balance on an account, the dollars at stake on a work item, the expected payment on a scheduled visit" },
      { id: "act", label: "Suggested action", nosort: true },
    ].filter(Boolean);
  }
  function dueText(d) { return d == null ? "" : d < 0 ? `${num(-d)} days overdue` : d === 0 ? "due today" : d === 1 ? "1 day left" : `${num(d)} days left`; }
  function actCell(id) {
    const acts = A() ? A().forAccount(id, W.act) : [];
    if (!acts.length) return `<span class="wl-none">No suggested action</span>`;
    return `<div class="wl-acts">${acts.map((a) => {
      const label = a.state === "running" ? `${a.short}, ${a.step || "sending"}` : a.state === "sent" ? `${a.short}, approved` : a.state === "rejected" ? `${a.short}, rejected` : a.short;
      const due = a.state === "waiting" ? dueText(a.daysLeft) : "";
      return `<div class="wl-act-line"><span class="wl-act is-${a.state}" title="${esc(a.title)}">${ic(a.state === "sent" ? "approve" : a.state === "rejected" ? "reject" : "agent")}<span>${esc(label)}</span></span>${due ? `<small class="wl-due${a.daysLeft != null && a.daysLeft <= 7 ? " is-soon" : ""}">${esc(due)}</small>` : ""}</div>`;
    }).join("")}</div>`;
  }
  // the identifiers of a row: the account or case, and what the server knows of its patient, encounter and claim
  function idOf(r, col) {
    if (col === "id") return r.id;
    const x = IDS.get(r.id);
    if (col === "mrn") return (x && x.mrn) || r.mrn || null;
    if (col === "csn") return x && x.csn;
    if (col === "claim") return x && x.claim;
    return null;
  }
  function idCell(c, r, i) {
    const v = idOf(r, c.id), cls = `mono wl-c-${c.id}`;
    if (c.id === "id" && r.kind === "sched") return `<td class="${cls}" title="Scheduled case ${esc(r.id)}: no account until the visit"><a href="#" class="wl-link" data-wl-go="account" data-wl-k="${i}">${esc(r.id)}</a><small class="wl-dim">case</small></td>`;
    if (!v) {
      const why = r.kind === "sched" ? "A scheduled visit has no account, encounter or claim yet" : W.idsBusy && !IDS.has(r.id) ? "Looking it up" : c.id === "claim" ? "No claim yet" : c.id === "csn" ? "No Epic encounter; this account is part of the generated volume" : "";
      return `<td class="${cls} wl-none"${why ? ` title="${esc(why)}"` : ""}>${W.idsBusy && !IDS.has(r.id) && r.kind !== "sched" ? "…" : "—"}</td>`;
    }
    const x = IDS.get(r.id), more = c.id === "claim" && x && x.claims > 1 ? `<small class="wl-dim">${num(x.claims)} claims</small>` : "";
    return `<td class="${cls}"><a href="#" class="wl-link" data-wl-go="${c.go}" data-wl-k="${i}">${esc(v)}</a>${more}</td>`;
  }
  function cellHtml(c, r, i) {
    if (c.id === "act") return `<td class="wl-c-act" data-wl-cell="${esc(r.id)}">${actCell(r.id)}</td>`;
    if (c.go) return idCell(c, r, i);
    if (c.id === "where") {
      const st = r.step && stageOf(r.step) ? stageOf(r.step).label : "";
      const lead = st && !(W.steps.length === 1 && !W.act) ? `<span class="wl-stepname">${esc(st)}</span>` : "";
      return `<td class="wl-wide" title="${esc([st, r.where].filter(Boolean).join(" · "))}">${lead}${esc(r.where || "")}</td>`;
    }
    let v = r[c.id], title = "";
    if (c.id === "hospital") { title = v || ""; v = shortHosp(v); }
    else if (c.id === "days") { title = r.date ? `Service date ${R().date(r.date)}` : ""; v = v == null ? "" : v < 0 ? `in ${num(-v)}` : num(v); }
    else if (v == null || v === "") v = "";
    else if (c.type === "usd2") v = R().usdFull(v);
    else if (c.type === "date") v = R().date(v);
    if (c.wide && r[c.id]) title = r[c.id];
    const cls = [c.type === "usd2" || c.type === "int" ? "num" : "", c.wide ? "wl-wide" : "", c.cls || "", `wl-c-${c.id}`].filter(Boolean).join(" ");
    return `<td${cls ? ` class="${cls}"` : ""}${title ? ` title="${esc(title)}"` : ""}>${esc(v)}</td>`;
  }
  function tableHtml() {
    const cs = cols(), f = W.feed;
    const head = cs.map((c) => {
      if (c.nosort) return `<th data-col="${c.id}"${c.title ? ` title="${esc(c.title)}"` : ""}>${esc(c.label)}</th>`;
      const on = W.sort === c.id;
      return `<th data-col="${c.id}" class="${c.type === "usd2" || c.type === "int" ? "num" : ""}"${c.title ? ` title="${esc(c.title)}"` : ""}><button type="button" class="pl-sort${on ? " on" : ""}" data-wl-sort="${c.id}" aria-sort="${on ? (W.dir === "asc" ? "ascending" : "descending") : "none"}">${esc(c.label)}${on ? (W.dir === "asc" ? " ↑" : " ↓") : ""}</button></th>`;
    }).join("");
    const empty = W.loading ? "Loading the accounts" : W.error || (W.act ? "No account at these steps has this suggested action" : "Nothing at this step");
    const body = f && f.out.length ? f.out.map((r, i) => `<tr data-k="${i}" tabindex="0"${W.sel.has(r.id) ? ` class="is-sel"` : ""}><td class="wl-c-sel"><label><input type="checkbox" data-wl-sel="${esc(r.id)}"${W.sel.has(r.id) ? " checked" : ""} aria-label="Select ${esc(r.patient || r.id)}"></label></td>${cs.map((c) => cellHtml(c, r, i)).join("")}</tr>`).join("")
      : `<tr><td colspan="${cs.length + 1}" class="pl-empty">${esc(empty)}</td></tr>`;
    return `<div class="wl-scroll"><table class="data-table compact pl-table wl-table"><thead><tr><th class="wl-c-sel"><label><input type="checkbox" data-wl-all aria-label="Select every loaded row"${f && f.out.length ? "" : " disabled"}></label></th>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }
  function footHtml() {
    const f = W.feed;
    if (!f) return `<div class="wl-foot"></div>`;
    const shown = f.out.length, total = f.total, left = Math.min(total, CAP) - shown;
    return `<div class="wl-foot">
      <span class="wl-count">${shown ? `Showing ${num(shown)} of ${num(total)}` : ""}${W.loading ? " · loading" : ""}</span>
      ${left > 0 ? `<button type="button" class="btn" data-wl-more${W.loading ? " disabled" : ""}>Load ${num(Math.min(MORE, left))} more</button>
        <button type="button" class="btn" data-wl-rest${W.loading ? " disabled" : ""}>${total <= CAP ? `Load the rest (${num(left)})` : `Load up to ${num(CAP)}`}</button>` : ""}
      ${shown >= CAP && total > CAP ? `<span class="wl-cap">The list stops at ${num(CAP)} rows. Narrow the filters${canExplore() ? ", or open it in Explore for all of them" : ""}.</span>` : ""}
    </div>`;
  }
  function noteHtml() {
    if (!W.feed) return "";
    if (W.sample) {
      const hold = W.steps.some((id) => { const s = stageOf(id); return s.kind === "ar" && s.hold; });
      return `<p class="pl-note">${chat() && chat().dataMode && chat().dataMode() === "file" ? "Opened from a file" : "The server did not answer"}, so this lists the sample accounts that ship with the app${hold ? "; the sample has no hold reason, so every unbilled account in it appears at the unbilled steps" : ""}. The server lists every account.</p>`;
    }
    if (W.steps.includes("schedule") && !W.act) return `<p class="pl-note">The schedule summary counts every visit in the next 21 days; the list holds the visits whose authorization is not started or still pending.</p>`;
    if (W.act && W.act.kind !== "action" && A()) {
      const hidden = A().list().filter((a) => !a.accounts.length && (W.act.kind === "any" || a.type === W.act.id));
      if (hidden.length) return `<p class="pl-note">${hidden.length === 1 ? `“${esc(hidden[0].title)}” lists its claims in its packet` : `${num(hidden.length)} actions list their claims in their packets`}, so ${hidden.length === 1 ? "they are" : "those claims are"} not in this list.</p>`;
    }
    return "";
  }

  function render() {
    const host = document.getElementById("opsWorklist");
    if (!host) return;
    if (!P() || !window.RCM_EXPLORE) { host.innerHTML = `<p class="wl-wait">Loading the accounts</p>`; return; }
    const sc = host.querySelector(".wl-scroll");
    const pos = sc && W.keepScroll ? { t: sc.scrollTop, l: sc.scrollLeft } : null;
    const sb = selbarHtml();
    W.selHtml = sb;
    host.innerHTML = headHtml() + chipsHtml() + stepDetailHtml() + sb + tableHtml() + footHtml() + noteHtml();
    W.keepScroll = false;
    const sc2 = host.querySelector(".wl-scroll");
    if (pos && sc2) { sc2.scrollTop = pos.t; sc2.scrollLeft = pos.l; }
    bind(host);
    syncAll(host);
  }
  function renderFoot() {
    const host = document.getElementById("opsWorklist"), el = host && host.querySelector(".wl-foot");
    if (el) el.outerHTML = footHtml();
  }
  function syncAll(host) {
    const all = host.querySelector("input[data-wl-all]");
    if (!all || !W.feed) return;
    const n = W.feed.out.reduce((k, r) => k + (W.sel.has(r.id) ? 1 : 0), 0);
    all.checked = n > 0 && n === W.feed.out.length;
    all.indeterminate = n > 0 && n < W.feed.out.length;
  }
  // soft: a redraw from a running action, which leaves an open reject form and an unchanged bar alone
  function redrawSel(host, soft) {
    const w = host.querySelector(".wl-selwrap");
    if (w && !(soft && W.rejecting)) {
      const h = selbarHtml();
      if (!soft || h !== W.selHtml) w.outerHTML = h;
      W.selHtml = h;
    }
    host.querySelectorAll("tbody tr[data-k]").forEach((tr) => {
      const r = W.feed && W.feed.out[+tr.dataset.k];
      if (!r) return;
      const on = W.sel.has(r.id);
      tr.classList.toggle("is-sel", on);
      const cb = tr.querySelector("input[data-wl-sel]");
      if (cb) cb.checked = on;
    });
    syncAll(host);
  }
  // after an approval or a step of a running action: redraw the action cells and the selection bar in place
  let rq = 0;
  function refresh() {
    if (rq) return;
    rq = requestAnimationFrame(() => {
      rq = 0;
      const host = document.getElementById("opsWorklist");
      if (!host || !W.feed) return;
      host.querySelectorAll("td[data-wl-cell]").forEach((td) => { const h = actCell(td.dataset.wlCell); if (td.__h !== h) { td.innerHTML = h; td.__h = h; } });
      if (W.sel.size) redrawSel(host, true);
    });
  }

  // ---- events -------------------------------------------------------------------------------------------------------
  function openRow(r, focus) {
    if (!r || !window.RCMDrawer) return;
    const x = IDS.get(r.id);
    window.RCMDrawer.open(r.id, { patient_name: r.patient, service: r.service || "", service_desc: "", payer: r.payer, service_date: r.date, reason: r.where || "",
      queue: r.queue || (r.step && stageOf(r.step) ? stageOf(r.step).label : ""), hold_reason: r.hold || "" }, focus ? { focus, claim: x && x.claim } : null);
  }
  function openExplore() {
    const h = hospital(), f = h ? { hospital: [h] } : {};
    const st = W.steps.length ? stageOf(W.steps[0]) : null;
    if (!st) { window.RCMExplore.open({ cube: "ar", rows: ["status"], cols: "aging", measure: "balance", filters: f, title: "Every open account" }); return; }
    const q = st.kind === "work" ? st.queue : W.list === "extra" && st.extra ? st.extra.queue : null;
    if (q) { window.RCMExplore.open({ cube: "work", rows: ["queue", "hospital"], cols: "age", measure: "amount", filters: Object.assign({ queue: [q] }, f), title: st.label }); return; }
    const af = Object.assign({ status: st.status.slice() }, f);
    if (st.hold) af.hold_reason = st.hold.slice();
    window.RCMExplore.open({ cube: "ar", rows: ["status", "hold_reason"], cols: "aging", measure: "balance", filters: af, title: st.label });
  }
  function onClick(ev) {
    const host = ev.currentTarget, t = ev.target;
    if (t.closest(".wl-c-sel") || t.closest("label.wl-pop-i") || t.closest("select")) return;
    const link = t.closest("a[data-wl-go]");
    if (link) { ev.preventDefault(); if (W.feed) openRow(W.feed.out[+link.dataset.wlK], link.dataset.wlGo); return; }
    const b = t.closest("button");
    if (b && host.contains(b)) {
      const d = b.dataset;
      if (d.wlUnstep) toggleStep(d.wlUnstep);
      else if (b.hasAttribute("data-wl-unact")) setAct(null);
      else if (b.hasAttribute("data-wl-unhosp")) P().setHospital("");
      else if (b.hasAttribute("data-wl-clear")) { setSteps([]); W.act = null; if (hospital()) P().setHospital(""); else reload(); if (A()) A().redraw(); }
      else if (b.hasAttribute("data-wl-nosteps")) { setSteps([]); W.popOpen = false; reload(); }
      else if (d.wlList) { if (W.list !== d.wlList) { W.list = d.wlList; reload(); } }
      else if (d.wlSort) {
        if (W.sort === d.wlSort) W.dir = W.dir === "asc" ? "desc" : "asc";
        else { W.sort = d.wlSort; W.dir = ["amount", "days"].includes(d.wlSort) ? "desc" : "asc"; }
        reload({ keepSel: true });
      } else if (b.hasAttribute("data-wl-more")) more(MORE);
      else if (b.hasAttribute("data-wl-rest")) { const f = W.feed; if (f) more(Math.min(f.total, CAP) - f.out.length); }
      else if (b.hasAttribute("data-wl-explore")) openExplore();
      else if (d.wl) decideClick(host, d.wl);
      return;
    }
    const tr = t.closest("tbody tr[data-k]");
    if (tr && W.feed) openRow(W.feed.out[+tr.dataset.k]);
  }
  function decideClick(host, what) {
    const ids = [...W.sel];
    if (what === "clear-sel") { W.sel.clear(); W.rejecting = false; redrawSel(host); return; }
    if (what === "reject") { W.rejecting = true; redrawSel(host); const s = host.querySelector("[data-wl-reason]"); if (s) s.focus(); return; }
    if (what === "reject-cancel") { W.rejecting = false; redrawSel(host); return; }
    if (!A()) return;
    if (what === "approve" || what === "reject-ok") {
      const verb = what === "approve" ? "approve" : "reject";
      const reason = host.querySelector("[data-wl-reason]"), note = host.querySelector("[data-wl-note]");
      const res = A().decide(ids, W.act, verb, verb === "reject" ? { reason: reason ? reason.value : "Other", note: note ? note.value.trim() : "" } : null);
      if (!res) return;
      W.msg = `${verb === "approve" ? "Approved" : "Rejected"} the suggested ${res.actions === 1 ? "action" : "actions"} for ${num(res.accounts)} ${res.accounts === 1 ? "account" : "accounts"}. The activity log in Agent actions can undo it for five minutes.`;
      W.sel.clear(); W.rejecting = false;
      redrawSel(host);
    }
  }
  function onChange(ev) {
    const host = ev.currentTarget, t = ev.target;
    if (t.matches("input[data-wl-sel]")) {
      if (t.checked) W.sel.add(t.dataset.wlSel); else W.sel.delete(t.dataset.wlSel);
      W.msg = ""; if (!W.sel.size) W.rejecting = false;
      redrawSel(host);
    } else if (t.matches("input[data-wl-all]")) {
      if (W.feed) W.feed.out.forEach((r) => { if (t.checked) W.sel.add(r.id); else W.sel.delete(r.id); });
      W.msg = ""; if (!W.sel.size) W.rejecting = false;
      redrawSel(host);
    } else if (t.matches("input[data-wl-step]")) toggleStep(t.dataset.wlStep);
    else if (t.matches("select[data-wl-act]")) setAct(parseAct(t.value));
    else if (t.matches("select[data-wl-hosp]")) P().setHospital(t.value);
  }
  function onKey(ev) {
    const tr = ev.target.closest && ev.target.closest("tbody tr[data-k]");
    if (!tr || ev.target !== tr || !W.feed) return;
    const r = W.feed.out[+tr.dataset.k];
    if (ev.key === "Enter") { ev.preventDefault(); openRow(r); }
    else if (ev.key === " ") {
      ev.preventDefault();
      if (W.sel.has(r.id)) W.sel.delete(r.id); else W.sel.add(r.id);
      W.msg = ""; redrawSel(ev.currentTarget);
    }
  }
  function bind(host) {
    if (host.__wl) return;
    host.__wl = true;
    host.addEventListener("click", onClick);
    host.addEventListener("change", onChange);
    host.addEventListener("keydown", onKey);
    host.addEventListener("toggle", (ev) => { if (ev.target.matches && ev.target.matches("details[data-wl-pop]")) W.popOpen = ev.target.open; }, true);
    document.addEventListener("click", (ev) => {
      if (!W.popOpen) return;
      const pop = host.querySelector("details[data-wl-pop]");
      if (pop && !pop.contains(ev.target)) { pop.open = false; W.popOpen = false; }
    });
  }

  function onShow() {
    if (!window.RCM_EXPLORE) {
      render();
      R().loadExplore().then(() => { if (R().STATE.view === "operations") onShow(); }).catch(() => {});
      return;
    }
    if (!W.feed && !W.loading && !W.error) reload({ keepMsg: true }); else render();
  }
  R().onRender("operations", onShow);

  window.RCMWorklist = {
    steps: () => W.steps.slice(),
    toggleStep,
    show,
    filter: () => (W.act ? Object.assign({}, W.act) : null),
    reload: () => reload(),
    refresh,
    // the agent's actions were rebuilt (the credit balances arrived): a list filtered by action takes the new accounts
    actionsChanged() { if (W.act || W.feed) { if (W.act) reload({ keepSel: true, keepMsg: true }); else render(); } },
  };
})();
