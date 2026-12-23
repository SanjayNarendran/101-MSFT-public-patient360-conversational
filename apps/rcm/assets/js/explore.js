/* Explore: pivot any measure of the subject areas in assets/explore.js by up to three row fields and one column field,
   list the rows behind any number, and take the view to Excel with its layout and filters. Each cube is a GROUP BY of
   the DuckDB view the server lists rows from (copilot/explore_api.py), so a grand total, the rows behind it and the
   dashboard tile share one definition. Other code calls window.RCMExplore.open(config), RCMExplore.renderMini(el, config)
   and RCMExplore.href(config) with config = { cube, rows, cols, measure, filters, preset, title }. */
(function () {
  "use strict";
  const R = () => window.RCM;
  const VIEW = "explore";
  const MAX_ROWS = 3;
  const PAGE = 100;
  const CAPS = [50, 25, 25];
  const BUDGET = 20000;
  const VIRTUAL = 200;   // longer pivots keep only the rows in view in the page
  const BIG_DOWNLOAD = 20000;
  const CSV_LIMIT = 100000;
  const STORE = "rcm-explore-views";
  const ORDINAL = new Set(["month", "quarter", "fiscal_year", "aging", "due", "age", "balance_band"]);
  const TIME = new Set(["month", "quarter"]);
  const PERIODS = new Set(["month", "quarter", "fiscal_year"]);
  const COUNTS = ["accounts", "denials", "claims", "items"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"];
  const PLURAL = {
    hospital: "hospitals", payer: "payers", patient_class: "patient classes", status: "statuses", aging: "aging buckets", month: "months",
    quarter: "quarters", fiscal_year: "fiscal years", reason: "reason codes", category: "categories", owner: "teams", preventable: "groups",
    fin_class: "financial classes", service_line: "service lines", form: "claim forms", flow: "transaction types", kind: "kinds", queue: "queues",
    team: "teams", due: "deadline groups", age: "age bands", plan_type: "plan types", segment: "segments", balance_band: "balance bands",
    payment_plan: "groups", portal: "groups", hold_reason: "hold reasons",
  };
  // Starting layout when a person picks a subject area instead of a saved view
  const DEFAULTS = {
    ar: { rows: ["payer"], cols: "aging", measure: "balance" },
    denials: { rows: ["payer"], cols: "fiscal_year", measure: "denied" },
    revenue: { rows: ["payer"], cols: "fiscal_year", measure: "expected_payment" },
    service: { rows: ["service_line"], cols: "fiscal_year", measure: "expected_payment" },
    claims: { rows: ["payer"], cols: "fiscal_year", measure: "claims" },
    ledger: { rows: ["kind", "flow"], cols: "fiscal_year", measure: "amount" },
    work: { rows: ["queue"], cols: "due", measure: "amount" },
    patient: { rows: ["segment"], cols: "balance_band", measure: "patient_balance" },
  };
  // The counting unit of each subject area: what one row behind a number is, and when it is counted
  const UNIT = {
    ar: { n: "open accounts", one: "open account", when: "on the as-of day" },
    denials: { n: "denials", one: "denial", when: "in the month the payer denied it" },
    revenue: { n: "accounts", one: "account", when: "in the month of discharge or visit" },
    service: { n: "accounts", one: "account", when: "in the fiscal quarter of discharge or visit" },
    claims: { n: "original claims", one: "original claim", when: "in the month it was submitted", extra: "Corrected and replacement claims are left out." },
    ledger: { n: "posted dollars", one: "day of postings for one hospital, payer and transaction type", when: "in the month posted", dollars: true },
    work: { n: "open work items", one: "open work queue item", when: "on the as-of day" },
    patient: { n: "accounts with a patient balance", one: "account with a patient balance", when: "on the as-of day" },
  };
  const FLAG_MANY = { open_n: "still open", ip_cases: "that are inpatient cases (normal newborns are left out)", clean: "that were clean on first pass",
    denied_n: "that the payer denied", rejected_n: "that the clearinghouse rejected", edited_n: "held for a claim edit" };
  const FLAG_ONE = { open_n: "still open", ip_cases: "that is an inpatient case", clean: "that was clean on first pass", denied_n: "that the payer denied",
    rejected_n: "that the clearinghouse rejected", edited_n: "held for a claim edit" };
  const SUM_TXT = {
    "ar.balance": "the open balance", "ar.insurance_balance": "the part a payer owes", "ar.patient_balance": "the part the patient owes",
    denied: "the denied dollars", recovered: "the dollars recovered", written_off: "the dollars written off", to_patient: "the dollars moved to the patient",
    open_amt: "the denied dollars", gross_charges: "the gross charges", expected_payment: "the expected payment after contractual allowances",
    contractual: "the contractual allowance", patient_resp: "the patient's share", drg_weight_sum: "the DRG relative weight", los_days: "the days in hospital",
    billed_amt: "the billed amount", expected_amt: "the expected payment", "ledger.amount": "the posted dollars", "work.amount": "the dollars at stake",
    expected_value: "the expected value", "patient.patient_balance": "the patient balance", expected: "the amount expected to be collected",
  };
  // detail columns that add up to a measure with a different id
  const DETAIL_SUM = { open_amt: "denied" };
  // Views whose total is a number on the dashboard. "fy" is the current fiscal year; neutral filters leave the number unchanged.
  const TIES = [
    { cube: "revenue", measure: "expected_payment", filters: { fiscal_year: "fy" }, kpi: "net_revenue" },
    { cube: "service", measure: "expected_payment", filters: { fiscal_year: "fy" }, kpi: "net_revenue" },
    { cube: "ledger", measure: "amount", filters: { fiscal_year: "fy", kind: "Revenue" }, kpi: "net_revenue" },
    { cube: "ledger", measure: "amount", filters: { fiscal_year: "fy", kind: "Cash" }, kpi: "cash" },
    { cube: "claims", measure: "clean_rate", filters: { fiscal_year: "fy" }, kpi: "clean_claim" },
    { cube: "revenue", measure: "cmi", filters: { fiscal_year: "fy" }, neutral: { patient_class: "Inpatient" }, kpi: "cmi" },
    { cube: "service", measure: "cmi", filters: { fiscal_year: "fy" }, neutral: { patient_class: "Inpatient" }, kpi: "cmi" },
    { cube: "ar", measure: "balance", filters: {}, ar: true },
  ];
  const PROMPTS = {
    ar: (w) => [`Which accounts in ${w} should AR follow-up work first?`, `How much of ${w} is denied, and how much is waiting on the payer?`, `What would turn ${w} into cash fastest?`],
    denials: (w) => [`What is driving the denials in ${w}?`, `Which denials in ${w} can still be appealed, and what would they recover?`, `How would we prevent the denials in ${w} before the claim goes out?`],
    revenue: (w) => [`What explains the charges and net revenue in ${w}?`, `How does ${w} compare with the same period last year?`, `Which services and payers drive ${w}?`],
    service: (w) => [`What drives the case mix and revenue in ${w}?`, `How does ${w} compare with last fiscal year?`, `Where could CDI or coding lift the numbers in ${w}?`],
    claims: (w) => [`What is holding back the clean claim rate in ${w}?`, `Which edits, rejections and denials hit ${w} most often?`, `What would fix the most claims in ${w} before submission?`],
    ledger: (w) => [`What drove the postings in ${w}?`, `How do the postings in ${w} compare with the same period last year?`, `Do the postings in ${w} reconcile to net revenue and cash on the dashboard?`],
    work: (w) => [`Which items in ${w} should the team work first today?`, `Which deadlines in ${w} are at risk?`, `Can the team clear ${w} this week, and if not, what should move?`],
    patient: (w) => [`Which accounts in ${w} should get a payment plan or a financial assistance screening?`, `How much of ${w} is likely to be collected?`, `What would cut bad debt in ${w}?`],
  };
  const SHOW_TXT = { total: "a share of the grand total", col: "a share of each column", row: "a share of each row" };
  const SWAP_SVG = '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><path d="M2.5 5.5h11M10.5 2.5l3 3-3 3M13.5 10.5h-11M5.5 7.5l-3 3 3 3"/></svg>';

  // ---------- small helpers ----------
  const esc = (s) => R().esc(s);
  const num = (v, d) => R().num(v, d);
  const lc = (s) => (/^[A-Z][a-z]/.test(String(s)) ? String(s).charAt(0).toLowerCase() + String(s).slice(1) : String(s));
  const cap = (s) => String(s).charAt(0).toUpperCase() + String(s).slice(1);
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const listJoin = (a, w) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} ${w || "and"} ${a[a.length - 1]}`);
  const $ = (sel) => document.querySelector(`#exApp ${sel}`);
  const isNumType = (t) => ["int", "usd", "usd2", "pct", "number"].includes(t);
  function usdX(v) {
    if (v == null || !isFinite(v)) return "—";
    const a = Math.abs(v);
    if (a >= 1e9) return R().usd(v, 3);
    if (a >= 1e6) return R().usd(v, 1);
    return R().usd(v);
  }
  const usd0 = (v) => (v == null || !isFinite(v) ? "—" : `${v < 0 ? "-" : ""}$${Math.round(Math.abs(v)).toLocaleString("en-US")}`);
  const usd2 = (v) => (v == null || !isFinite(v) ? "—" : `${v < 0 ? "-" : ""}$${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
  function fmtM(fmt, v) {
    if (v == null || !isFinite(v)) return "—";
    switch (fmt) {
      case "usd": return usdX(v);
      case "int": return num(v);
      case "pct": return R().pct(v, 1);
      case "num3": return num(v, 3);
      case "num1": case "number": return num(v, 1);
      default: return num(v);
    }
  }
  function exactM(fmt, v) {
    if (v == null || !isFinite(v)) return "—";
    switch (fmt) {
      case "usd": return usd0(v);
      case "int": return num(v);
      case "pct": return R().pct(v, 2);
      case "num3": return num(v, 4);
      case "num1": return num(v, 2);
      case "number": return num(v, 3);
      default: return num(v);
    }
  }
  function closeEnough(fmt, a, b) {
    if (a == null || b == null) return false;
    if (fmt === "usd") return Math.abs(a - b) <= Math.max(1000, Math.abs(b) * 1e-6);
    if (fmt === "pct" || fmt === "num3" || fmt === "num1") return Math.abs(a - b) < 0.0005;
    return Math.abs(a - b) <= Math.max(0.5, Math.abs(b) * 1e-6);
  }
  function monthName(v) { const m = /^(\d{4})-(\d{2})$/.exec(String(v)); return m ? `${MONTHS[+m[2] - 1]} ${m[1]}` : String(v); }
  const valLabel = (d, v) => (d && d.id === "month" ? monthName(v) : String(v));
  function shortVal(d, v) {
    if (d.id === "month") return monthName(v);
    if (d.id === "reason") { const m = /^([A-Z]{2}-\w+)\s/.exec(v); if (m) return m[1]; }
    return v.length > 34 ? `${v.slice(0, 32)}…` : v;
  }
  const plural = (d) => PLURAL[d.id] || `${lc(d.label)} values`;
  const unitOf = (P) => UNIT[P.id] || { n: "rows", one: "row", when: "" };
  function runAt() {
    const d = new Date();
    return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}, ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  }
  const asOf = () => R().date(X.meta.as_of);
  function b64e(str) {
    const bytes = new TextEncoder().encode(str);
    let bin = "";
    bytes.forEach((b) => { bin += String.fromCharCode(b); });
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function b64d(s) {
    let t = String(s).replace(/-/g, "+").replace(/_/g, "/");
    while (t.length % 4) t += "=";
    const bin = atob(t), bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder().decode(bytes);
  }
  function saveBlob(blob, filename) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  }
  const fileName = (s) => String(s).replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 120);
  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
    } catch (e) { /* fall back to a hidden text area */ }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "0";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    ta.remove();
    return ok;
  }

  // ---------- state ----------
  let X = null;              // window.RCM_EXPLORE once loaded
  const CUBES = {};          // prepared cubes by id
  let pending = null;        // a view waiting to be applied: { cfg, opts }
  let detailSeq = 0;
  let ticker = null;
  let statusTimer = null;
  const S = {
    cfg: null, title: "", titleShape: null, base: { filters: {}, saved: null },
    steps: [], expanded: new Set(), more: {}, sort: null, topN: 0, show: "value", heat: true,
    detail: null, A: null, Akey: "", flat: [],
    ui: { pick: null, edit: null, q: "", sel: null, save: false },
    scroll: { top: 0, left: 0 }, focus: null,
  };

  // ---------- cubes: typed columns built once per cube ----------
  function prep(raw) {
    if (CUBES[raw.id]) return CUBES[raw.id];
    const n = raw.rows.length, nd = raw.dims.length, dims = [];
    raw.dims.forEach((d, j) => {
      const col = new Uint16Array(n);
      for (let i = 0; i < n; i++) col[i] = raw.rows[i][j];
      dims.push({ id: d.id, label: d.label, values: d.values, col, base: true, ordinal: ORDINAL.has(d.id) });
    });
    (raw.derived || []).forEach((d) => {
      const b = dims.find((x) => x.id === d.from);
      if (!b) return;
      const col = new Uint16Array(n), map = d.map;
      for (let i = 0; i < n; i++) col[i] = map[b.col[i]];
      dims.push({ id: d.id, label: d.label, values: d.values, col, base: false, from: d.from, fromLabel: b.label, ordinal: ORDINAL.has(d.id) });
    });
    dims.forEach((d) => { d.index = new Map(d.values.map((v, i) => [v, i])); });
    const meas = {};
    raw.measures.forEach((m, k) => {
      const a = new Float64Array(n);
      for (let i = 0; i < n; i++) a[i] = raw.rows[i][nd + k];
      meas[m.id] = a;
    });
    const P = { id: raw.id, raw, n, dims, dim: {}, meas, measures: raw.measures, ratios: raw.ratios || [], detail: raw.detail || [] };
    dims.forEach((d) => { P.dim[d.id] = d; });
    P.countM = raw.measures.find((m) => COUNTS.includes(m.id)) || null;
    CUBES[raw.id] = P;
    return P;
  }
  const cubeRaw = (id) => (X ? X.cubes.find((c) => c.id === id) || null : null);
  const cube = (id) => { const raw = cubeRaw(id); return raw ? prep(raw) : null; };
  const curP = () => cube(S.cfg.cube);

  // a quick total straight from the cube rows (headline and the subject area list)
  const sumCache = new Map();
  function rawSum(id, mid, fdim, fval) {
    const key = [id, mid, fdim || "", fval || ""].join("|");
    if (sumCache.has(key)) return sumCache.get(key);
    const raw = cubeRaw(id);
    if (!raw) return null;
    const nd = raw.dims.length, mi = raw.measures.findIndex((m) => m.id === mid);
    if (mi < 0) return null;
    let test = null;
    if (fdim) {
      const bi = raw.dims.findIndex((d) => d.id === fdim);
      if (bi >= 0) { const vi = raw.dims[bi].values.indexOf(fval); test = (r) => r[bi] === vi; }
      else {
        const dd = (raw.derived || []).find((d) => d.id === fdim);
        if (dd) { const fi = raw.dims.findIndex((d) => d.id === dd.from), vi = dd.values.indexOf(fval); test = (r) => dd.map[r[fi]] === vi; }
      }
    }
    let s = 0;
    for (const r of raw.rows) if (!test || test(r)) s += r[nd + mi];
    sumCache.set(key, s);
    return s;
  }

  function metric(P, id) {
    const m = P.measures.find((x) => x.id === id);
    if (m) return { id: m.id, label: m.label, fmt: m.fmt, ratio: false, num: P.meas[m.id], den: null, flag: m.flag || null, m };
    const r = P.ratios.find((x) => x.id === id);
    if (!r) return null;
    const numM = P.measures.find((x) => x.id === r.num), denM = P.measures.find((x) => x.id === r.den);
    if (!numM || !denM) return null;
    return { id: r.id, label: r.label, fmt: r.fmt, ratio: true, num: P.meas[numM.id], den: P.meas[denM.id], flag: denM.flag || null, numM, denM };
  }

  // indexes of the cube rows that pass the filters (null means every row)
  function rowIndex(P, filters, skip) {
    const tests = [];
    Object.keys(filters || {}).forEach((id) => {
      const d = P.dim[id], vals = filters[id];
      if (id === skip || !d || !vals || !vals.length) return;
      const ok = new Uint8Array(d.values.length);
      vals.forEach((v) => { const i = d.index.get(v); if (i != null) ok[i] = 1; });
      tests.push([d.col, ok]);
    });
    if (!tests.length) return null;
    const out = new Int32Array(P.n), T = tests.length;
    let k = 0;
    for (let i = 0; i < P.n; i++) {
      let pass = true;
      for (let t = 0; t < T; t++) if (!tests[t][1][tests[t][0][i]]) { pass = false; break; }
      if (pass) out[k++] = i;
    }
    return out.subarray(0, k);
  }

  /* Group the filtered rows by the row fields (dense arrays, one per level) and the column field. Level 0 is the grand
     total; level k holds every combination of the first k row fields. Ratios keep numerator and denominator apart. */
  function compute(P, cfg) {
    const t0 = performance.now();
    const M = metric(P, cfg.measure);
    const rd = cfg.rows.map((id) => P.dim[id]), cd = cfg.cols ? P.dim[cfg.cols] : null;
    const C = cd ? cd.values.length : 1, sizes = rd.map((d) => d.values.length), RN = rd.length;
    const leafN = sizes.reduce((a, b) => a * b, 1);
    const uArr = M.flag ? P.meas[M.flag] : P.countM ? P.meas[P.countM.id] : null;
    const L = { size: leafN, num: new Float64Array(leafN * C), den: M.ratio ? new Float64Array(leafN * C) : null,
      units: uArr ? new Float64Array(leafN * C) : null, cnt: new Uint32Array(leafN * C) };
    const idx = rowIndex(P, cfg.filters);
    const n = idx ? idx.length : P.n;
    const c0 = RN > 0 ? rd[0].col : null, c1 = RN > 1 ? rd[1].col : null, c2 = RN > 2 ? rd[2].col : null;
    const s1 = sizes[1] || 1, s2 = sizes[2] || 1, cc = cd ? cd.col : null, mn = M.num, md = M.den;
    for (let q = 0; q < n; q++) {
      const i = idx ? idx[q] : q;
      let leaf = 0;
      if (c0) { leaf = c0[i]; if (c1) { leaf = leaf * s1 + c1[i]; if (c2) leaf = leaf * s2 + c2[i]; } }
      const cell = leaf * C + (cc ? cc[i] : 0);
      L.num[cell] += mn[i];
      if (md) L.den[cell] += md[i];
      if (uArr) L.units[cell] += uArr[i];
      L.cnt[cell] += 1;
    }
    const lv = new Array(RN + 1);
    lv[RN] = L;
    for (let k = RN - 1; k >= 0; k--) {
      const ch = lv[k + 1], s = sizes[k], size = ch.size / s;
      const o = { size, num: new Float64Array(size * C), den: ch.den ? new Float64Array(size * C) : null,
        units: ch.units ? new Float64Array(size * C) : null, cnt: new Uint32Array(size * C) };
      for (let j = 0; j < ch.size; j++) {
        const p = ((j / s) | 0) * C, b = j * C;
        for (let c = 0; c < C; c++) {
          o.num[p + c] += ch.num[b + c];
          if (o.den) o.den[p + c] += ch.den[b + c];
          if (o.units) o.units[p + c] += ch.units[b + c];
          o.cnt[p + c] += ch.cnt[b + c];
        }
      }
      lv[k] = o;
    }
    lv.forEach((o) => {
      o.tn = new Float64Array(o.size); o.td = o.den ? new Float64Array(o.size) : null;
      o.tu = o.units ? new Float64Array(o.size) : null; o.tc = new Uint32Array(o.size);
      for (let j = 0; j < o.size; j++) {
        let a = 0, b = 0, u = 0, t = 0;
        for (let c = 0, base = j * C; c < C; c++) {
          a += o.num[base + c];
          if (o.den) b += o.den[base + c];
          if (o.units) u += o.units[base + c];
          t += o.cnt[base + c];
        }
        o.tn[j] = a; if (o.td) o.td[j] = b; if (o.tu) o.tu[j] = u; o.tc[j] = t;
      }
    });
    const colVis = [];
    if (cd) for (let c = 0; c < C; c++) if (lv[0].cnt[c] > 0) colVis.push(c);
    const A = { P, M, cfg, rd, cd, C, sizes, RN, lv, colVis, n, hasU: !!uArr, bags: lv.map(() => new Map()) };
    A.grand = bagOf(A, 0, 0);
    A.ms = performance.now() - t0;
    return A;
  }
  // the sums of one node: views into the level arrays
  function bagOf(A, k, j) {
    const m = A.bags[k];
    let b = m.get(j);
    if (b) return b;
    const o = A.lv[k], C = A.C, s = j * C, e = s + C;
    b = { num: o.num.subarray(s, e), den: o.den ? o.den.subarray(s, e) : null, units: o.units ? o.units.subarray(s, e) : null,
      cnt: o.cnt.subarray(s, e), tn: o.tn[j], td: o.td ? o.td[j] : 0, tu: o.tu ? o.tu[j] : 0, tc: o.tc[j] };
    m.set(j, b);
    return b;
  }
  function sumBags(A, bags) {
    const C = A.C;
    const b = { num: new Float64Array(C), den: A.M.ratio ? new Float64Array(C) : null, units: A.hasU ? new Float64Array(C) : null,
      cnt: new Uint32Array(C), tn: 0, td: 0, tu: 0, tc: 0 };
    bags.forEach((x) => {
      for (let c = 0; c < C; c++) {
        b.num[c] += x.num[c];
        if (b.den) b.den[c] += x.den[c];
        if (b.units) b.units[c] += x.units[c];
        b.cnt[c] += x.cnt[c];
      }
      b.tn += x.tn; b.td += x.td; b.tu += x.tu; b.tc += x.tc;
    });
    return b;
  }
  // value in column c (-1 is the row total); null when no rows fall in it
  function bval(A, b, c) {
    if (c < 0) { if (!b.tc) return null; return A.M.ratio ? (b.td ? b.tn / b.td : null) : b.tn; }
    if (!b.cnt[c]) return null;
    return A.M.ratio ? (b.den[c] ? b.num[c] / b.den[c] : null) : b.num[c];
  }
  // the number on screen: the value, or its share of the grand total, the column or the row
  function dval(A, b, c, show) {
    const v = bval(A, b, c);
    if (v == null || A.M.ratio || !show || show === "value") return v;
    if (show === "total") { const g = bval(A, A.grand, -1); return g ? v / g : null; }
    if (show === "col") { const g = bval(A, A.grand, c); return g ? v / g : null; }
    if (show === "row") { const t = bval(A, b, -1); return t ? v / t : null; }
    return v;
  }
  const effShow = (A) => (A.M.ratio ? "value" : !A.cd && (S.show === "col" || S.show === "row") ? "total" : S.show);

  function kidsOf(A, k, parentJ) {
    const s = A.sizes[k - 1], o = A.lv[k], out = [];
    for (let v = 0; v < s; v++) { const j = parentJ * s + v; if (o.tc[j] > 0) out.push(j); }
    return out;
  }
  function activeSort(A) {
    const s = S.sort;
    if (!s) return null;
    if (s.by === "col" && (!A.cd || !A.colVis.includes(s.c))) return null;
    return s;
  }
  // default order: time and banded fields in their own order, others by size; ratios by their denominator
  function sortKids(A, k, kids, sort, show) {
    const d = A.rd[k - 1], s = A.sizes[k - 1];
    const nat = (a, b) => (a % s) - (b % s);
    if (!sort) {
      if (d.ordinal) return kids;
      const key = (j) => { const b = bagOf(A, k, j); return A.M.ratio ? b.td : b.tn; };
      return kids.slice().sort((a, b) => key(b) - key(a) || nat(a, b));
    }
    if (sort.by === "label") {
      const f = d.ordinal ? nat : (a, b) => d.values[a % s].localeCompare(d.values[b % s], "en", { numeric: true, sensitivity: "base" });
      return kids.slice().sort((a, b) => sort.dir * f(a, b));
    }
    const c = sort.by === "total" ? -1 : sort.c;
    const key = (j) => dval(A, bagOf(A, k, j), c, show);
    return kids.slice().sort((a, b) => {
      const x = key(a), y = key(b);
      if (x == null || y == null) return x == null && y == null ? nat(a, b) : x == null ? 1 : -1;
      return sort.dir * (x - y) || nat(a, b);
    });
  }
  function rankKids(A, k, kids, sort, show) {
    const val = (j) => {
      const b = bagOf(A, k, j);
      if (sort && sort.by !== "label") { const v = dval(A, b, sort.by === "total" ? -1 : sort.c, show); return v == null ? -Infinity : v; }
      return A.M.ratio ? b.td : Math.abs(b.tn);
    };
    return kids.slice().sort((a, b) => val(b) - val(a));
  }
  /* The rows on screen, in order: expanded nodes show their children, each level shows CAPS rows before "Show more",
     top N folds the rest of a level into Other. all=true ignores the caps and the budget (exports). */
  function flatten(A, all) {
    const out = [], sort = activeSort(A), show = effShow(A);
    A.cut = false;
    if (!A.RN) return out;
    const walk = (k, parentJ, parentKey, path) => {
      const d = A.rd[k - 1], s = A.sizes[k - 1];
      let kids = sortKids(A, k, kidsOf(A, k, parentJ), sort, show);
      let other = null;
      if (S.topN && kids.length > S.topN + 1) {
        const keep = new Set(rankKids(A, k, kids, sort, show).slice(0, S.topN));
        other = kids.filter((j) => !keep.has(j));
        kids = kids.filter((j) => keep.has(j));
      }
      const capN = all ? Infinity : S.more[`${parentKey}|${k}`] || CAPS[k - 1] || 25;
      const shown = kids.length > capN + 5 ? kids.slice(0, capN) : kids;
      for (const j of shown) {
        if (!all && out.length >= BUDGET) { A.cut = true; return; }
        const v = j % s, key = parentKey === "" ? String(v) : `${parentKey}.${v}`;
        const p = path.concat([{ d, v }]);
        const open = k < A.RN && S.expanded.has(key);
        out.push({ t: "row", k, j, v, d, key, path: p, open, leaf: k === A.RN, b: bagOf(A, k, j) });
        if (open) walk(k + 1, j, key, p);
      }
      if (shown.length < kids.length) out.push({ t: "more", k, d, pk: parentKey, cap: capN, left: kids.length - shown.length, of: kids.length });
      if (other && other.length) {
        out.push({ t: "other", k, d, path, members: other, key: `${parentKey}|o${k}`, b: sumBags(A, other.map((j) => bagOf(A, k, j))) });
      }
    };
    walk(1, 0, "", []);
    return out;
  }
  function allParentKeys(A) {
    const keys = [];
    const walk = (k, parentJ, parentKey) => {
      if (k >= A.RN) return;
      const s = A.sizes[k - 1];
      kidsOf(A, k, parentJ).forEach((j) => {
        const key = parentKey === "" ? String(j % s) : `${parentKey}.${j % s}`;
        keys.push(key);
        walk(k + 1, j, key);
      });
    };
    walk(1, 0, "");
    return keys;
  }
  const grandRow = (A) => ({ t: "grand", k: 0, key: "g", path: [], b: A.grand });

  // ---------- configurations, links and saved views ----------
  const presetById = (id) => (X && id ? X.presets.find((p) => p.id === id) || null : null);
  function defaultCfg(P) {
    const d = DEFAULTS[P.id] || {};
    const rows = (d.rows || []).filter((id) => P.dim[id]);
    if (!rows.length) rows.push((P.dims.find((x) => !x.ordinal) || P.dims[0]).id);
    const cols = d.cols && P.dim[d.cols] && !rows.includes(d.cols) ? d.cols : null;
    const measure = d.measure && metric(P, d.measure) ? d.measure : (P.measures.find((m) => m.fmt === "usd") || P.measures[0]).id;
    return { rows, cols, measure, filters: {} };
  }
  // A complete, valid configuration from a partial one (unknown fields and values are dropped)
  function normalize(c) {
    c = c || {};
    const has = (k) => Object.prototype.hasOwnProperty.call(c, k) && c[k] !== undefined;
    let pr = presetById(c.preset);
    const P = cube(c.cube || (pr && pr.cube) || (S.cfg && S.cfg.cube) || "ar") || cube(X.cubes[0].id);
    if (pr && pr.cube !== P.id) pr = null;
    const def = pr ? { rows: pr.rows, cols: pr.cols || null, measure: pr.measure, filters: pr.filters || {} } : defaultCfg(P);
    let rows = has("rows") ? c.rows : def.rows;
    rows = (Array.isArray(rows) ? rows : [rows]).map(String);
    rows = rows.filter((r, i) => P.dim[r] && rows.indexOf(r) === i).slice(0, MAX_ROWS);
    let cols = has("cols") ? c.cols : def.cols;
    if (!cols || !P.dim[cols] || rows.includes(cols)) cols = null;
    let measure = has("measure") ? c.measure : def.measure;
    if (!metric(P, measure)) measure = metric(P, def.measure) ? def.measure : defaultCfg(P).measure;
    const filters = {}, fin = has("filters") ? c.filters : def.filters;
    Object.keys(fin || {}).forEach((fid) => {
      const d = P.dim[fid];
      if (!d) return;
      const list = (Array.isArray(fin[fid]) ? fin[fid] : [fin[fid]]).map(String);
      const vals = list.filter((v, i) => d.index.has(v) && list.indexOf(v) === i);
      if (vals.length && vals.length < d.values.length) filters[fid] = vals;
    });
    return { cube: P.id, rows, cols, measure, filters, preset: pr ? pr.id : null, title: c.title ? String(c.title).slice(0, 120) : "" };
  }
  function codeOf(cfg, opts) {
    const o = {};
    if (cfg.cube) o.c = cfg.cube;
    if (cfg.rows !== undefined) o.r = cfg.rows;
    if (cfg.cols !== undefined) o.k = cfg.cols || null;
    if (cfg.measure) o.m = cfg.measure;
    if (cfg.filters !== undefined) o.f = cfg.filters || {};
    if (cfg.preset) o.p = cfg.preset;
    if (cfg.title) o.n = cfg.title;
    if (opts) {
      if (opts.topN) o.t = opts.topN;
      if (opts.show && opts.show !== "value") o.s = opts.show;
      if (opts.heat === false) o.h = 0;
      if (opts.sort) o.o = opts.sort;
    }
    return b64e(JSON.stringify(o));
  }
  // "#ex-<base64 JSON>" carries a whole view; "#ex-atb" opens a saved view by its id
  function parseCode(code) {
    if (!code) return null;
    if (!/^eyJ/.test(code)) return { cfg: { preset: decodeURIComponent(code) }, opts: null };
    try {
      const o = JSON.parse(b64d(code));
      const cfg = { cube: o.c, rows: o.r, cols: o.k, measure: o.m, filters: o.f, preset: o.p, title: o.n };
      Object.keys(cfg).forEach((k) => { if (cfg[k] === undefined) delete cfg[k]; });
      return { cfg, opts: { topN: o.t || 0, show: o.s || "value", heat: o.h !== 0, sort: o.o || null } };
    } catch (e) {
      return null;
    }
  }
  const viewOpts = () => ({ topN: S.topN, show: S.show, heat: S.heat, sort: S.sort });
  const stateCode = () => codeOf(Object.assign({}, S.cfg, { title: S.title && S.titleShape && sameShape(S.titleShape, S.cfg) ? S.title : "" }), viewOpts());
  function syncHash() {
    if (!S.cfg || R().STATE.view !== VIEW) return;
    const h = `#ex-${stateCode()}`;
    if (location.hash !== h) { try { history.replaceState(null, "", h); } catch (e) { /* file:// in some browsers */ } }
  }
  function savedViews() {
    try {
      const v = JSON.parse(localStorage.getItem(STORE) || "[]");
      return Array.isArray(v) ? v.filter((x) => x && x.id && x.cfg && x.name) : [];
    } catch (e) {
      return [];
    }
  }
  function storeViews(list) {
    try { localStorage.setItem(STORE, JSON.stringify(list.slice(0, 30))); return true; } catch (e) { return false; }
  }
  const sameShape = (a, b) => !!a && !!b && (a.rows || []).join() === (b.rows || []).join() && (a.cols || null) === (b.cols || null) && a.measure === b.measure;
  function viewName() {
    const c = S.cfg;
    if (S.base.saved) {
      const sv = savedViews().find((v) => v.id === S.base.saved);
      if (sv && sv.cfg.cube === c.cube && sameShape(sv.cfg, c)) return sv.name;
    }
    if (S.title && sameShape(S.titleShape, c)) return S.title;
    const pr = presetById(c.preset);
    if (pr && sameShape({ rows: pr.rows, cols: pr.cols || null, measure: pr.measure }, c)) return pr.label;
    return "Custom view";
  }

  function applyCfg(cfg, o) {
    o = o || {};
    S.cfg = cfg;
    S.title = cfg.title || "";
    S.titleShape = cfg.title ? { rows: cfg.rows.slice(), cols: cfg.cols, measure: cfg.measure } : null;
    S.expanded = new Set();
    S.more = {};
    S.focus = null;
    closeDetail();
    S.steps = Object.keys(cfg.filters).map((dim) => ({ type: "filter", dim, base: true }));
    S.base = { filters: clone(cfg.filters), saved: o.saved || null };
    const op = o.opts || {};
    S.topN = [5, 10, 20].includes(op.topN) ? op.topN : 0;
    S.show = ["total", "col", "row"].includes(op.show) ? op.show : "value";
    if (op.heat != null) S.heat = !!op.heat;
    const so = op.sort;
    S.sort = so && ["label", "total", "col"].includes(so.by) ? { by: so.by, c: so.c | 0, dir: so.dir === 1 ? 1 : -1 } : null;
    S.ui.pick = null;
    S.ui.edit = null;
    S.ui.save = false;
    S.A = null;
    S.Akey = "";
  }

  // ---------- the drill path: filters, expanded rows and the open detail, in the order they were added ----------
  const filterIds = () => S.steps.filter((s) => s.type === "filter").map((s) => s.dim).filter((id) => S.cfg.filters[id]);
  function setFilter(dim, vals, base) {
    const d = curP().dim[dim];
    if (!d) return;
    const v = (vals || []).filter((x) => d.index.has(x));
    if (!v.length || v.length >= d.values.length) { removeFilter(dim); return; }
    v.sort((a, b) => d.index.get(a) - d.index.get(b));
    S.cfg.filters[dim] = v;
    if (!S.steps.some((s) => s.type === "filter" && s.dim === dim)) S.steps.push({ type: "filter", dim, base: !!base });
  }
  function removeFilter(dim) {
    delete S.cfg.filters[dim];
    S.steps = S.steps.filter((s) => !(s.type === "filter" && s.dim === dim));
  }
  function expandKey(key, label) {
    if (S.expanded.has(key)) return;
    S.expanded.add(key);
    S.steps.push({ type: "expand", key, label });
  }
  function collapseKey(key) {
    const pre = `${key}.`;
    Array.from(S.expanded).forEach((k) => { if (k === key || k.startsWith(pre)) S.expanded.delete(k); });
    S.steps = S.steps.filter((s) => !(s.type === "expand" && (s.key === key || s.key.startsWith(pre))));
    if (!S.expanded.size) S.steps = S.steps.filter((s) => s.type !== "all");
  }
  function expandAll(A) {
    allParentKeys(A).forEach((k) => S.expanded.add(k));
    S.steps = S.steps.filter((s) => s.type !== "expand" && s.type !== "all");
    S.steps.push({ type: "all" });
  }
  function collapseAll() {
    S.expanded.clear();
    S.more = {};
    S.steps = S.steps.filter((s) => s.type !== "expand" && s.type !== "all");
  }
  function closeDetail() {
    S.detail = null;
    detailSeq += 1;
    stopTicker();
    S.steps = S.steps.filter((s) => s.type !== "detail");
    markPicked();
  }
  function removeStep(s) {
    if (!s || S.steps.indexOf(s) < 0) return;
    if (s.type === "filter") { removeFilter(s.dim); closeDetail(); }
    else if (s.type === "expand") collapseKey(s.key);
    else if (s.type === "all") collapseAll();
    else if (s.type === "detail") closeDetail();
  }
  function backTo(i) { S.steps.slice(i + 1).reverse().forEach(removeStep); }
  function resetView() {
    collapseAll();
    closeDetail();
    Object.keys(S.cfg.filters).forEach(removeFilter);
    Object.keys(S.base.filters).forEach((d) => setFilter(d, S.base.filters[d], true));
  }
  // rows or columns changed: expanded rows and the open detail belong to the old layout
  function layoutChanged(colsChanged) {
    collapseAll();
    closeDetail();
    if (colsChanged && S.sort && S.sort.by === "col") S.sort = null;
    S.ui.pick = null;
  }

  // ---------- words: units, filters and ties ----------
  function measureText(P, M) {
    const U = unitOf(P), q = (id) => SUM_TXT[`${P.id}.${id}`] || SUM_TXT[id] || `the ${lc((P.measures.find((m) => m.id === id) || {}).label || id)}`;
    if (M.ratio) return `${M.label} is ${lc(M.numM.label)} divided by ${lc(M.denM.label)}, both summed for each cell`;
    const m = M.m;
    if (m.fmt === "int" && (COUNTS.includes(m.id) || m.flag === m.id)) return m.flag ? `${m.label} counts the ${U.n} ${FLAG_MANY[m.flag] || ""}`.trim() : `${m.label} counts ${U.n}`;
    if (U.dollars) return `${m.label} adds up ${q(m.id)}`;
    const tail = P.id === "ar" && m.id === "balance" ? "; credit balances count as negative" : "";
    return `${m.label} adds up ${q(m.id)} of each ${U.one}${m.flag ? ` ${FLAG_ONE[m.flag] || ""}` : ""}${tail}`;
  }
  function unitText(P, M) {
    const U = unitOf(P);
    return `Each row behind a number is one ${U.one}, counted ${U.when}. ${U.extra ? `${U.extra} ` : ""}${measureText(P, M)}.`;
  }
  function filterText(P, filters, order) {
    const ids = (order || []).filter((id) => filters[id]).concat(Object.keys(filters).filter((id) => !(order || []).includes(id)));
    return ids.map((id) => {
      const d = P.dim[id], v = filters[id].map((x) => valLabel(d, x));
      const shown = v.length > 8 ? `${v.slice(0, 8).join(", ")} or ${v.length - 8} more` : listJoin(v, "or");
      return `${d.label} is ${shown}`;
    }).join("; ");
  }
  // The heading over the table leads with the measure and the view's total, then says how it is broken down.
  function pivotHeadline(A) {
    const g = bval(A, A.grand, -1);
    if (g == null) return pivotTitle(A);
    const by = A.rd.length ? ` by ${listJoin(A.rd.map((d) => lc(d.label)))}` : "";
    return `${A.M.label}: ${fmtM(A.M.fmt, g)}${by}${A.cd ? `${by ? "," : ""} across ${lc(A.cd.label)}` : ""}`;
  }
  function pivotTitle(A) {
    const rows = A.rd.map((d) => lc(d.label));
    if (!rows.length) return A.cd ? `${A.M.label} by ${lc(A.cd.label)}` : A.M.label;
    return `${A.M.label} by ${listJoin(rows)}${A.cd ? `, across ${lc(A.cd.label)}` : ""}`;
  }
  // Periods the data covers only in part: the month, quarter and fiscal year of the as-of date, and the first fiscal year
  let partCache = null;
  function partialPeriods() {
    if (partCache) return partCache;
    const D = R().DATA, asof = R().parseDate(X.meta.as_of), y = asof.getFullYear(), m = asof.getMonth() + 1, day = asof.getDate();
    const last = new Date(y, m, 0).getDate(), out = {}, fyOf = (yy, mm) => `FY${mm >= 10 ? yy + 1 : yy}`;
    const q = Math.floor(((m + 2) % 12) / 3) + 1, qEnd = [12, 3, 6, 9][q - 1], to = `runs to ${R().date(X.meta.as_of)}`;
    if (day < last) out[`month|${y}-${String(m).padStart(2, "0")}`] = to;
    if (!(m === qEnd && day === last)) out[`quarter|${fyOf(y, m)} Q${q}`] = to;
    if (!(m === 9 && day === 30)) out[`fiscal_year|${fyOf(y, m)}`] = to;
    const st = D.meta.display_start ? R().parseDate(D.meta.display_start) : null;
    if (st && !(st.getMonth() === 9 && st.getDate() === 1)) {
      out[`fiscal_year|${fyOf(st.getFullYear(), st.getMonth() + 1)}`] = `starts in ${st.toLocaleString("en-US", { month: "long" })} ${st.getFullYear()}, where the data begins`;
    }
    partCache = out;
    return out;
  }
  const partOf = (d, v) => (d && PERIODS.has(d.id) ? partialPeriods()[`${d.id}|${v}`] || "" : "");
  function periodNote(A) {
    const seen = new Set(), notes = [];
    const add = (d, v) => { const p = partOf(d, v), k = `${d.id}|${v}`; if (p && !seen.has(k)) { seen.add(k); notes.push(`${valLabel(d, v)} ${p}`); } };
    if (A.cd) A.colVis.forEach((c) => add(A.cd, A.cd.values[c]));
    A.rd.forEach((d, k) => {
      if (!PERIODS.has(d.id)) return;
      const o = A.lv[k + 1], s = A.sizes[k];
      for (let j = 0; j < o.size; j++) if (o.tc[j]) add(d, d.values[j % s]);
    });
    Object.keys(A.cfg.filters).forEach((id) => { const d = A.P.dim[id]; if (d) A.cfg.filters[id].forEach((v) => add(d, v)); });
    return notes.length ? `${cap(listJoin(notes))}.` : "";
  }

  // Is this view's total a number on the dashboard? Returns where it sits in the pivot and its value.
  function tieFor(A) {
    const D = R().DATA, fy = D.meta.fy, cfg = A.cfg;
    for (const t of TIES) {
      if (t.cube !== A.P.id || t.measure !== A.M.id) continue;
      const want = {};
      Object.keys(t.filters).forEach((k) => { want[k] = t.filters[k] === "fy" ? fy : t.filters[k]; });
      const neutral = t.neutral || {};
      let ok = Object.entries(cfg.filters).every(([dim, vals]) => vals.length === 1 && (want[dim] === vals[0] || neutral[dim] === vals[0]));
      const pos = { row: null, col: null };
      if (ok) {
        for (const [dim, val] of Object.entries(want)) {
          if (cfg.filters[dim]) continue;
          if (A.cd && A.cd.id === dim && pos.col == null) {
            const i = A.cd.index.get(val);
            if (i == null || !A.colVis.includes(i)) { ok = false; break; }
            pos.col = i;
          } else if (A.rd[0] && A.rd[0].id === dim && pos.row == null) {
            const i = A.rd[0].index.get(val);
            if (i == null || !A.lv[1].tc[i]) { ok = false; break; }
            pos.row = i;
          } else { ok = false; break; }
        }
      }
      if (!ok) continue;
      const b = pos.row != null ? bagOf(A, 1, pos.row) : A.grand;
      const v = bval(A, b, pos.col != null ? pos.col : -1);
      if (v != null) return { t, v, pos };
    }
    return null;
  }
  function tieSentence(A) {
    const T = tieFor(A);
    if (!T) return "";
    const D = R().DATA, { t, v, pos } = T;
    const rl = pos.row != null ? valLabel(A.rd[0], A.rd[0].values[pos.row]) : "", cl = pos.col != null ? valLabel(A.cd, A.cd.values[pos.col]) : "";
    const where = rl && cl ? `The ${rl} row in the ${cl} column` : rl ? `The ${rl} row total` : cl ? `The ${cl} column total` : "The grand total";
    if (t.ar) {
      const ar = D.ar || {}, keep = new Set((ar.by_status || []).map((s) => s.status));
      if (!ar.total || !A.P.dim.status) return "";
      const B = compute(A.P, { rows: ["status"], cols: null, measure: "balance", filters: {} });
      let pos2 = 0, other = 0;
      kidsOf(B, 1, 0).forEach((j) => { const b = bagOf(B, 1, j); if (keep.has(A.P.dim.status.values[j])) pos2 += b.tn; else other += b.tn; });
      const same = closeEnough("usd", pos2, ar.total);
      return `${where}, ${usdX(v)}, nets ${usdX(Math.abs(other))} of credit balances and accounts whose charges have not posted. Leaving them out gives ${usdX(pos2)}, ${same ? "the receivables total in Insights 02" : `against the receivables total of ${usdX(ar.total)} in Insights 02`}.`;
    }
    const k = (D.kpis || []).find((x) => x.id === t.kpi);
    if (!k) return "";
    const same = closeEnough(A.M.fmt, v, k.value);
    return `${where}, ${fmtM(A.M.fmt, v)}, ${same ? "equals" : "differs from"} ${k.label} on the Insights tab (${fmtM(A.M.fmt, k.value)})${same ? "" : `; the gap is ${fmtM(A.M.fmt, Math.abs(v - k.value))}`}.`;
  }

  // ---------- hero and page shell ----------
  function hero() {
    const h = document.getElementById("exHeadline"), l = document.getElementById("exLede");
    if (!h || !l) return;
    if (!X) {
      if (!h.textContent) h.textContent = "Pivot any measure by any field and list the rows behind any number";
      if (!l.textContent) l.textContent = "Loading the subject areas.";
      return;
    }
    const D = R().DATA, fy = D.meta.fy;
    const arBal = rawSum("ar", "balance"), arN = rawSum("ar", "accounts"), dn = rawSum("denials", "denials");
    const nr = rawSum("revenue", "expected_payment", "fiscal_year", fy);
    const start = D.meta.display_start ? R().parseDate(D.meta.display_start) : null;
    const since = start ? ` since ${start.toLocaleString("en-US", { month: "long" })} ${start.getFullYear()}` : "";
    const n = X.cubes.length, words = WORDS[n] || num(n);
    h.textContent = `${usdX(arBal)} of open receivables and ${num(dn)} denials break down by any field, to the account`;
    l.innerHTML = `${esc(words)} subject areas hold <b>${num(arN)}</b> open accounts and <b>${num(dn)}</b> denials${esc(since)}, plus claims, charges, ` +
      `postings, work queues and patient balances. Totals match the other tabs (${esc(fy)} net revenue is <b>${esc(usdX(nr))}</b> in both). ` +
      `Any number opens the rows behind it; the Excel download keeps the layout and filters.`;
  }
  function infoCols() {
    return [
      { label: "Where the numbers come from", html: "Each subject area is a summary that the build writes from the same Epic Clarity tables the dashboard reads, with one definition per measure. The line under the table says when a view ties to a dashboard number. The rows behind a number come from the same database view, so their count and sum match the cell." },
      { label: "Derived fields", html: "A derived field follows from another field. Financial class comes from the payer and fiscal year from the month; the denial category, owning team and preventable flag come from the CARC reason code. They work like any other field in rows, columns and filters, and the totals stay the same whichever order the row fields are in." },
      { label: "Reading the pivot", html: "Rows nest up to three fields deep. A parent row shows its subtotal, and the last row and column are the totals. Ratios such as the clean claim rate divide the summed numerator by the summed denominator in every cell, so each subtotal weights its rows by volume. Hover a number for its exact value. Patient names and account numbers appear only in the rows behind a number." },
      { label: "Taking a view to Excel", html: "Download to Excel writes two sheets. The first is the pivot as shown, with the subject, filters, measure, as-of date and a totals check above it and the subtotals in bold. The second, Data, has one row per combination of the fields with every measure, ready for an Excel PivotTable. Copy puts the same table on the clipboard. Share link and Save view keep the layout and the filters for later." },
    ];
  }
  function shell() {
    return `<div class="xp">
      <aside class="xp-side" aria-label="Subject areas and saved views"></aside>
      <div class="xp-main">
        <div class="xp-intro">${R().moreInfo("exInfo", "How Explore works", infoCols())}</div>
        <div class="xp-builder" role="group" aria-label="Pivot layout"></div>
        <div class="xp-picker"></div>
        <div class="xp-trail"></div>
        <section class="xp-pivot" aria-label="Pivot table">
          <div class="xp-phead"></div>
          <div class="xp-opts"></div>
          <div class="xp-scroll" data-no-gloss><table class="xp-table"></table></div>
          <div class="xp-pfoot"></div>
        </section>
        <section class="xp-detail" aria-label="Rows behind the number" hidden></section>
        <section class="fig xp-chart" aria-label="Chart of the pivot" hidden></section>
      </div>
    </div>`;
  }

  // ---------- subject areas and saved views ----------
  function drawSide() {
    const el = $(".xp-side");
    if (!el) return;
    const c = S.cfg, name = viewName(), views = savedViews();
    const cubes = X.cubes.map((raw) => {
      const on = raw.id === c.cube, cm = raw.measures.find((m) => COUNTS.includes(m.id));
      const n = cm ? rawSum(raw.id, cm.id) : null;
      return `<button type="button" class="xp-item is-cube${on ? " on" : ""}" data-a="cube" data-v="${esc(raw.id)}" aria-pressed="${on}">
        <span class="xp-item-t">${esc(raw.label)}</span>${n != null ? `<span class="xp-item-n" title="${num(n)} ${esc(unitOf(raw).n)}">${num(n)}</span>` : ""}<span class="xp-item-s">${esc(raw.grain)}</span></button>`;
    }).join("");
    const presets = X.presets.map((p) => {
      const on = c.preset === p.id && name === p.label && !S.base.saved;
      return `<button type="button" class="xp-item${on ? " on" : ""}" data-a="preset" data-v="${esc(p.id)}" aria-pressed="${on}">
        <span class="xp-item-t">${esc(p.label)}</span><span class="xp-item-s">${esc(p.who)}</span></button>`;
    }).join("");
    const mine = views.length ? views.map((v) => {
      const on = S.base.saved === v.id && name === v.name, raw = cubeRaw(v.cfg.cube);
      return `<div class="xp-saved"><button type="button" class="xp-item${on ? " on" : ""}" data-a="saved" data-v="${esc(v.id)}" aria-pressed="${on}">
        <span class="xp-item-t">${esc(v.name)}</span><span class="xp-item-s">${esc(raw ? raw.label : v.cfg.cube)}, saved ${esc(R().date(v.at))}</span></button>
        <button type="button" class="xp-x" data-a="saved-x" data-v="${esc(v.id)}" aria-label="Delete the saved view ${esc(v.name)}" title="Delete this view">×</button></div>`;
    }).join("") : `<p class="xp-empty">Views you save appear here, in this browser.</p>`;
    const raw = cubeRaw(c.cube), pr = presetById(c.preset);
    el.innerHTML = `
      <div class="xp-sec"><div class="xp-sec-h">Saved views</div><div class="xp-list">${presets}</div></div>
      <div class="xp-sec"><div class="xp-sec-h">Your views</div><div class="xp-list">${mine}</div></div>
      <div class="xp-sec"><div class="xp-sec-h">Subject areas</div><div class="xp-list">${cubes}</div></div>
      <p class="xp-side-note">${esc(raw.grain)}.${pr && name === pr.label ? ` ${esc(pr.label)} is used by ${esc(lc(pr.who))}.` : ""}</p>`;
  }

  // ---------- builder: rows, columns and the value ----------
  function tokHtml(d, slot, rm, i) {
    const lab = `${esc(d.label)}${d.base ? "" : `<span class="xp-tok-d">from ${esc(lc(d.fromLabel))}</span>`}`;
    return `<span class="xp-tok${d.base ? "" : " is-derived"}"><button type="button" class="xp-tok-l" data-a="replace" data-v="${slot}" title="Replace ${esc(d.label)} with another field">${lab}</button><button type="button" class="xp-tok-x" data-a="${rm}" data-v="${i == null ? "" : i}" aria-label="Remove ${esc(d.label)}" title="Remove">×</button></span>`;
  }
  function drawBuilder() {
    const el = $(".xp-builder");
    if (!el) return;
    const P = curP(), c = S.cfg, pick = S.ui.pick;
    const rows = c.rows.map((id, i) => {
      const d = P.dim[id];
      const swap = i ? `<button type="button" class="xp-swap" data-a="swap" data-v="${i - 1}" aria-label="Swap ${esc(P.dim[c.rows[i - 1]].label)} and ${esc(d.label)}" title="Swap the order; the totals stay the same">${SWAP_SVG}</button>` : "";
      return swap + tokHtml(d, `r${i}`, "rm-row", i);
    }).join("");
    const addRow = c.rows.length < MAX_ROWS
      ? `<button type="button" class="xp-add" data-a="add" data-v="rows" aria-expanded="${!!(pick && pick.type === "rows")}">+ Add a row field</button>`
      : `<span class="xp-hint">Three row fields at most</span>`;
    const last = c.rows.length ? P.dim[c.rows[c.rows.length - 1]] : null;
    const col = c.cols
      ? tokHtml(P.dim[c.cols], "c", "rm-col") + (last ? `<button type="button" class="xp-add" data-a="col-swap" title="Move ${esc(P.dim[c.cols].label)} to the rows and ${esc(last.label)} to the columns">Swap with ${esc(lc(last.label))}</button>` : "")
      : `<button type="button" class="xp-add" data-a="add" data-v="cols" aria-expanded="${!!(pick && pick.type === "cols")}">+ Add a column field</button>`;
    const opt = (id, label) => `<option value="${esc(id)}"${id === c.measure ? " selected" : ""}>${esc(label)}</option>`;
    const opts = `<optgroup label="Sums and counts">${P.measures.map((m) => opt(m.id, m.label)).join("")}</optgroup>` +
      (P.ratios.length ? `<optgroup label="Ratios">${P.ratios.map((r) => opt(r.id, r.label)).join("")}</optgroup>` : "");
    el.innerHTML = `
      <div class="xp-line"><span class="xp-lk">Rows</span><div class="xp-toks">${rows || '<span class="xp-hint">No row fields, so the table shows the total</span>'}${addRow}</div></div>
      <div class="xp-line"><span class="xp-lk">Columns</span><div class="xp-toks">${col}</div></div>
      <div class="xp-line"><label class="xp-lk" for="xpMeasure">Value</label><div class="xp-toks"><div class="filter-pick has-value xp-mpick"><select id="xpMeasure" data-a="measure">${opts}</select></div></div></div>`;
  }

  // ---------- field picker and filter editor ----------
  function drawPicker() {
    const el = $(".xp-picker");
    if (!el) return;
    if (S.ui.edit) { el.innerHTML = editorHtml(); drawVals(); return; }
    const p = S.ui.pick;
    if (!p) { el.innerHTML = ""; return; }
    const P = curP(), c = S.cfg;
    const used = new Set(c.rows.concat(c.cols ? [c.cols] : []));
    const cur = p.type === "replace" ? (p.slot === "c" ? c.cols : c.rows[+p.slot.slice(1)]) : null;
    const title = p.type === "rows" ? "Add a row field" : p.type === "cols" ? "Choose the column field" : p.type === "filter" ? "Filter by"
      : `Replace ${P.dim[cur].label}`;
    const list = P.dims.filter((d) => p.type === "filter" || !used.has(d.id));
    const btn = (d) => {
      const f = c.filters[d.id];
      return `<button type="button" class="chip-btn xp-pick-b" data-a="pick" data-v="${esc(d.id)}">${esc(d.label)}${d.base ? "" : `<span class="xp-tok-d">from ${esc(lc(d.fromLabel))}</span>`}<span class="xp-pick-n">${f ? `${num(f.length)} of ${num(d.values.length)}` : num(d.values.length)}</span></button>`;
    };
    const base = list.filter((d) => d.base), der = list.filter((d) => !d.base);
    el.innerHTML = `<div class="xp-pick" role="group" aria-label="${esc(title)}">
      <div class="xp-pick-h"><span>${esc(title)}</span><button type="button" class="xp-x" data-a="pick-close" aria-label="Close">×</button></div>
      ${base.length ? `<div class="xp-pick-g"><span class="xp-lk2">Fields</span><div class="xp-pick-list">${base.map(btn).join("")}</div></div>` : ""}
      ${der.length ? `<div class="xp-pick-g"><span class="xp-lk2">Derived</span><div class="xp-pick-list">${der.map(btn).join("")}</div></div>` : ""}
      ${!list.length ? '<p class="xp-hint">Every field is already in the layout.</p>' : ""}
      <p class="xp-pick-note">${p.type === "filter" ? "The number on each field is how many values it has, or how many are selected." : "Derived fields follow from another field and group the same rows another way. The number is how many values the field has."}</p>
    </div>`;
    const first = el.querySelector("[data-a=pick]");
    if (first) first.focus();
  }
  // totals of the current measure for each value of a field, under the other filters
  function valueTotals(P, d) {
    const M = metric(P, S.cfg.measure), idx = rowIndex(P, S.cfg.filters, d.id), n = idx ? idx.length : P.n;
    const a = new Float64Array(d.values.length), b = new Float64Array(d.values.length), cnt = new Uint32Array(d.values.length);
    for (let q = 0; q < n; q++) {
      const i = idx ? idx[q] : q, v = d.col[i];
      a[v] += M.num[i];
      if (M.den) b[v] += M.den[i];
      cnt[v] += 1;
    }
    return d.values.map((_, v) => (cnt[v] ? (M.ratio ? (b[v] ? a[v] / b[v] : null) : a[v]) : null));
  }
  function editorHtml() {
    const P = curP(), d = P.dim[S.ui.edit];
    const hint = d.base ? "" : `<span class="xp-tok-d">derived from ${esc(lc(d.fromLabel))}</span>`;
    return `<div class="xp-pick xp-edit" role="group" aria-label="Filter ${esc(d.label)}">
      <div class="xp-pick-h"><span>Filter by ${esc(lc(d.label))}${hint}</span><button type="button" class="xp-x" data-a="f-cancel" aria-label="Close">×</button></div>
      <div class="xp-edit-tools">
        <input type="search" class="xp-input" data-a="f-q" placeholder="Search ${esc(plural(d))}" value="${esc(S.ui.q)}" aria-label="Search the ${esc(plural(d))}" />
        <button type="button" class="btn" data-a="f-all">Select all</button>
        <button type="button" class="btn" data-a="f-none">Clear</button>
        <span class="xp-edit-n" aria-live="polite"></span>
      </div>
      <div class="xp-vals" role="group" aria-label="${esc(d.label)} values" data-no-gloss></div>
      <div class="xp-edit-foot">
        <span class="xp-hint">Totals show ${esc(lc(metric(P, S.cfg.measure).label))} for each value under the other filters.</span>
        <button type="button" class="btn btn-ink" data-a="f-apply">Apply</button>
        <button type="button" class="btn" data-a="f-cancel">Cancel</button>
      </div>
    </div>`;
  }
  function drawVals() {
    const box = $(".xp-vals");
    if (!box) return;
    const P = curP(), d = P.dim[S.ui.edit], M = metric(P, S.cfg.measure);
    if (!S.ui.tot || S.ui.totFor !== `${d.id}|${S.Akey}`) { S.ui.tot = valueTotals(P, d); S.ui.totFor = `${d.id}|${S.Akey}`; }
    const tot = S.ui.tot, q = S.ui.q.trim().toLowerCase();
    let order = d.values.map((_, i) => i);
    if (!d.ordinal) order.sort((a, b) => (tot[b] == null ? -Infinity : M.ratio ? tot[b] : Math.abs(tot[b])) - (tot[a] == null ? -Infinity : M.ratio ? tot[a] : Math.abs(tot[a])));
    if (q) order = order.filter((i) => d.values[i].toLowerCase().includes(q) || valLabel(d, d.values[i]).toLowerCase().includes(q));
    box.innerHTML = order.length ? order.map((i) => {
      const v = d.values[i], on = S.ui.sel.has(v), id = `xpv-${d.id}-${i}`;
      return `<div class="xp-val${tot[i] == null ? " is-empty" : ""}"><input type="checkbox" class="check" id="${id}" data-a="f-chk" data-v="${esc(v)}"${on ? " checked" : ""} />
        <label for="${id}" class="xp-val-l" title="${esc(v)}">${esc(valLabel(d, v))}</label>
        <span class="xp-val-n">${tot[i] == null ? "none" : esc(fmtM(M.fmt, tot[i]))}</span>
        <button type="button" class="xp-only" data-a="f-only" data-v="${esc(v)}" aria-label="Only ${esc(valLabel(d, v))}">Only</button></div>`;
    }).join("") : `<p class="xp-hint">No ${esc(plural(d))} match “${esc(S.ui.q)}”.</p>`;
    editCount();
  }
  function editCount() {
    const n = $(".xp-edit-n"), d = curP().dim[S.ui.edit];
    if (n) n.textContent = `${num(S.ui.sel.size)} of ${num(d.values.length)} selected`;
    const ap = $("[data-a=f-apply]");
    if (ap) ap.disabled = !S.ui.sel.size;
  }

  // ---------- the drill path ----------
  function stepHtml(s, i) {
    const P = curP(), x = (label) => `<button type="button" class="xp-crumb-x" data-a="step-x" data-v="${i}" aria-label="${esc(label)}" title="${esc(label)}">×</button>`;
    if (s.type === "filter") {
      const d = P.dim[s.dim], vals = S.cfg.filters[s.dim] || [];
      const text = vals.length === 1 ? shortVal(d, vals[0]) : vals.length === 2 ? `${shortVal(d, vals[0])}, ${shortVal(d, vals[1])}` : `${num(vals.length)} ${plural(d)}`;
      const full = `${d.label} is ${listJoin(vals.map((v) => valLabel(d, v)), "or")}`;
      return `<span class="xp-crumb is-filter"><button type="button" class="xp-crumb-go" data-a="step" data-v="${i}" title="${esc(full)}. Go back to this step."><span class="xp-crumb-k">${esc(d.label)}</span>${esc(text)}</button>${x(`Remove the filter on ${d.label}`)}</span>`;
    }
    if (s.type === "expand") return `<span class="xp-crumb is-drill"><button type="button" class="xp-crumb-go" data-a="step" data-v="${i}" title="Go back to this step">${esc(s.label)} expanded</button>${x(`Collapse ${s.label}`)}</span>`;
    if (s.type === "expand-group") return `<span class="xp-crumb is-drill"><button type="button" class="xp-crumb-go" data-a="step" data-v="${i}" title="Go back to this step">${num(s.n)} rows expanded</button><button type="button" class="xp-crumb-x" data-a="collapse-all" aria-label="Collapse every row" title="Collapse every row">×</button></span>`;
    if (s.type === "all") return `<span class="xp-crumb is-drill"><button type="button" class="xp-crumb-go" data-a="step" data-v="${i}" title="Go back to this step">Every row expanded</button>${x("Collapse every row")}</span>`;
    if (s.type === "detail") return `<span class="xp-crumb is-detail"><button type="button" class="xp-crumb-go" data-a="detail-go" title="Show the rows">${esc(s.label)}</button>${x("Close the rows")}</span>`;
    return "";
  }
  function drawTrail() {
    const el = $(".xp-trail");
    if (!el) return;
    const name = viewName(), U = unitOf(curP());
    const exp = S.steps.filter((s) => s.type === "expand"), group = exp.length > 3;
    const parts = [];
    let grouped = false;
    S.steps.forEach((s, i) => {
      if (s.type === "expand" && group) {
        if (grouped) return;
        grouped = true;
        parts.push(stepHtml({ type: "expand-group", n: exp.length }, S.steps.indexOf(exp[exp.length - 1])));
        return;
      }
      parts.push(stepHtml(s, i));
    });
    const sep = '<span class="xp-sep" aria-hidden="true">›</span>';
    const none = !filterIds().length ? `<span class="xp-hint">No filters, so every ${esc(U.one)} is counted</span>` : "";
    el.innerHTML = `<span class="xp-lk">Drill path</span>
      <nav class="xp-crumbs" aria-label="Drill path">
        <button type="button" class="btn xp-back" data-a="back"${S.steps.length ? "" : " disabled"}>Back</button>
        <button type="button" class="xp-root" data-a="root" title="Go back to ${esc(name)} as it opened">${esc(name)}</button>
        ${parts.map((p) => sep + p).join("")}
        <button type="button" class="xp-add" data-a="add" data-v="filter" aria-expanded="${!!(S.ui.pick && S.ui.pick.type === "filter") || !!S.ui.edit}">+ Filter</button>
        ${none}
      </nav>`;
  }

  // ---------- the pivot ----------
  function toolsHtml() {
    if (S.ui.save) {
      return `<span class="xp-saveform"><input type="text" class="xp-input" data-a="save-name" maxlength="80" aria-label="Name of the view" value="${esc(S.ui.saveName || "")}" />
        <button type="button" class="btn btn-ink" data-a="save-ok">Save</button><button type="button" class="btn" data-a="save-cancel">Cancel</button></span><span class="xp-status" role="status" aria-live="polite"></span>`;
    }
    const ic = (k) => (R().ic ? R().ic(k) : "");
    return `<button type="button" class="btn btn-ink" data-a="xlsx">${ic("export")}<span>Download to Excel</span></button>
      <button type="button" class="btn" data-a="copy">${ic("copy")}<span>Copy</span></button>
      <button type="button" class="btn" data-a="share">${ic("link")}<span>Share link</span></button>
      <button type="button" class="btn" data-a="save">${ic("save")}<span>Save view</span></button>
      <span class="xp-status" role="status" aria-live="polite"></span>`;
  }
  function drawHead(A) {
    const el = $(".xp-phead");
    if (!el) return;
    el.innerHTML = `<div class="xp-ptitle">
        <div class="eyebrow">${esc(A.P.raw.label)} · data as of ${esc(asOf())}</div>
        <h3 data-no-gloss>${esc(pivotHeadline(A))}</h3>
        <p class="xp-unit"><span class="xp-k">Counting unit</span>${esc(unitText(A.P, A.M))}</p>
      </div>
      <div class="xp-tools">${toolsHtml()}</div>`;
  }
  function drawOpts(A) {
    const el = $(".xp-opts");
    if (!el) return;
    const show = effShow(A), ratio = A.M.ratio;
    const shows = [["value", "Values"], ["total", "% of total"]].concat(A.cd ? [["col", "% of column"], ["row", "% of row"]] : []);
    const seg = (label, aria, items, cur, act) => `<div class="xp-opt"><span class="xp-lk2">${label}</span><div class="seg" role="group" aria-label="${aria}">${items.map(([v, l, dis]) =>
      `<button type="button" data-a="${act}" data-v="${v}" aria-pressed="${String(cur) === String(v)}"${dis ? ` disabled title="${esc(dis)}"` : ""}>${l}</button>`).join("")}</div></div>`;
    el.innerHTML = (ratio ? "" : seg("Show", "Show the numbers as", shows.map(([v, l]) => [v, l, ""]), show, "show")) +
      seg("Rows per level", "Rows per level", [[0, "All"], [5, "Top 5"], [10, "Top 10"], [20, "Top 20"]], S.topN, "top") +
      `<button type="button" class="chip-btn xp-heat${S.heat ? " on" : ""}" data-a="heat" aria-pressed="${S.heat}" title="Shade each number by its size within its level">Shading</button>` +
      (A.RN > 1 ? `<span class="xp-opt-gap"></span><button type="button" class="btn" data-a="expand-all">Expand all</button><button type="button" class="btn" data-a="collapse-all"${S.expanded.size ? "" : " disabled"}>Collapse all</button>` : "");
  }
  function heatScale(A, flat, show) {
    if (!S.heat) return null;
    const cells = A.cd ? A.colVis : [-1], ext = new Map();
    flat.forEach((r) => {
      if (r.t === "more") return;
      let e = ext.get(r.k);
      if (!e) { e = [Infinity, -Infinity, 0]; ext.set(r.k, e); }
      cells.forEach((c) => {
        const v = dval(A, r.b, c, show);
        if (v == null) return;
        const x = A.M.ratio ? v : Math.abs(v);
        if (x < e[0]) e[0] = x;
        if (x > e[1]) e[1] = x;
        e[2] += 1;
      });
    });
    return (k, v) => {
      const e = ext.get(k);
      if (!e || e[2] < 2 || v == null) return null;
      if (A.M.ratio) { const span = e[1] - e[0]; return span > 0 ? (v - e[0]) / span : null; }
      return e[1] > 0 ? Math.abs(v) / e[1] : null;
    };
  }
  const cellText = (A, v, show) => (v == null ? "" : show !== "value" && !A.M.ratio ? R().pct(v, 1) : fmtM(A.M.fmt, v));
  let widths = null;   // longest text in each column while a table is built
  function cellsHtml(A, r, cells, show, hs) {
    let out = "";
    for (let i = 0; i < cells.length; i++) {
      const c = cells[i], v = dval(A, r.b, c, show), tot = c < 0 && A.cd ? " xp-t" : "";
      if (v == null) { out += `<td class="xp-c xp-e${tot}" tabindex="-1" data-c="${c}"></td>`; continue; }
      const h = hs && r.t !== "grand" && (c >= 0 || !A.cd) ? hs(r.k, v) : null, text = cellText(A, v, show);
      if (widths && text.length > widths.cols[i]) widths.cols[i] = text.length;
      out += `<td class="xp-c${tot}${v < 0 ? " xp-neg" : ""}" tabindex="-1" data-c="${c}"${h != null ? ` style="--h:${Math.max(0, Math.min(1, h)).toFixed(3)}"` : ""}>${esc(text)}</td>`;
    }
    return out;
  }
  const labPx = (k, n, bold) => 8 + (k - 1) * 20 + 24 + n * (bold ? 7.1 : 6.7) + 14;
  const shortHead = (d, v) => (d.id === "hospital" ? String(v).replace(/^Contoso\s+/, "").replace(/\s+Hospital$/, "") : valLabel(d, v));
  function rowHtml(A, r, i, cells, show, hs) {
    if (r.t === "more") {
      const step = CAPS[r.k - 1] || 25;
      const text = `Show ${num(Math.min(step, r.left))} more of ${num(r.of)} ${plural(r.d)}`;
      if (widths) widths.lab = Math.max(widths.lab, labPx(r.k, text.length, false) + 10);
      return `<tr class="xp-more"><th class="xp-lab" scope="row" style="--d:${r.k - 1}"><button type="button" class="xp-morebtn" data-a="more" data-v="${i}">${esc(text)}</button></th><td colspan="${cells.length}"></td></tr>`;
    }
    const other = r.t === "other";
    const lab = other ? `Other ${plural(r.d)} (${num(r.members.length)})` : valLabel(r.d, r.d.values[r.v]);
    const tog = !other && !r.leaf
      ? `<button type="button" class="xp-tog" tabindex="-1" data-a="tog" data-v="${i}" aria-expanded="${r.open}" aria-label="${r.open ? "Collapse" : "Expand"} ${esc(lab)}">${r.open ? "−" : "+"}</button>`
      : '<span class="xp-tog-sp" aria-hidden="true"></span>';
    const keep = other ? "" : `<button type="button" class="xp-keep" tabindex="-1" data-a="keep" data-v="${i}" title="Filter the view to ${esc(lab)}">Keep only</button>`;
    if (widths) widths.lab = Math.max(widths.lab, labPx(r.k, lab.length, r.k === 1));
    return `<tr class="xp-r l${r.k}${r.open ? " is-open" : ""}${other ? " is-other" : ""}" data-i="${i}" data-key="${esc(r.key)}" aria-level="${r.k}">` +
      `<th class="xp-lab" scope="row" tabindex="-1" style="--d:${r.k - 1}">${tog}<span class="xp-name" data-a="lab" data-v="${i}" title="${esc(lab)}">${esc(lab)}</span>${keep}</th>${cellsHtml(A, r, cells, show, hs)}</tr>`;
  }
  function drawTable(A, flat) {
    const table = $(".xp-table");
    if (!table) return;
    const t0 = performance.now(), had = table.contains(document.activeElement);
    const show = effShow(A), hs = heatScale(A, flat, show), cells = A.cd ? A.colVis.concat([-1]) : [-1], sort = activeSort(A);
    const aria = (by, c) => (sort && sort.by === by && (by !== "col" || sort.c === c) ? ` aria-sort="${sort.dir > 0 ? "ascending" : "descending"}"` : "");
    const sb = (v, label, title) => `<button type="button" class="xp-sort" data-a="sort" data-v="${v}" title="${esc(title)}">${label}</button>`;
    const corner = A.rd.length ? A.rd.map((d) => esc(d.label)).join('<span class="xp-sep" aria-hidden="true">›</span>') : esc(cap(unitOf(A.P).n));
    const valHead = show !== "value" && !A.M.ratio ? `${A.M.label}, ${show === "total" ? "% of total" : show === "col" ? "% of column" : "% of row"}` : A.M.label;
    let head;
    if (A.cd) {
      head = `<thead><tr class="xp-h1"><th class="xp-lab xp-corner" rowspan="2" scope="col"${aria("label")}>${sb("label", corner, "Sort by label")}</th>` +
        `<th class="xp-coldim" colspan="${A.colVis.length}" scope="colgroup">${esc(A.cd.label)}${show !== "value" && !A.M.ratio ? `<span class="xp-coldim-m">${esc(valHead)}</span>` : ""}</th>` +
        `<th class="xp-tot" rowspan="2" scope="col"${aria("total")}>${sb("total", "Total", "Sort by the total")}</th></tr>` +
        `<tr class="xp-h2">${A.colVis.map((c) => {
          const v = A.cd.values[c], part = partOf(A.cd, v);
          return `<th scope="col"${aria("col", c)}${part ? ' class="is-part"' : ""}>${sb(`c${c}`, esc(shortHead(A.cd, v)), part ? `${valLabel(A.cd, v)} ${part}. Sort by this column.` : `Sort by ${valLabel(A.cd, v)}`)}</th>`;
        }).join("")}</tr></thead>`;
    } else {
      head = `<thead><tr class="xp-h1"><th class="xp-lab xp-corner" scope="col"${aria("label")}>${sb("label", corner, "Sort by label")}</th>` +
        `<th class="xp-tot xp-one" scope="col"${aria("total")}>${sb("total", esc(valHead), "Sort by value")}</th></tr></thead>`;
    }
    const heads = cells.map((c) => (c < 0 ? (A.cd ? "Total" : valHead) : shortHead(A.cd, A.cd.values[c])));
    const cornerText = A.rd.length ? A.rd.map((d) => d.label).join(" › ") : cap(unitOf(A.P).n);
    widths = { lab: labPx(1, Math.max(cornerText.length, 11), false), cols: cells.map(() => 0) };
    const html = new Array(flat.length);
    for (let i = 0; i < flat.length; i++) html[i] = rowHtml(A, flat[i], i, cells, show, hs);
    const virtual = flat.length > VIRTUAL;
    S.virt = virtual ? { html, cols: cells.length + 1, start: 0, end: 0 } : null;
    let body = virtual ? "" : html.join("");
    if (!A.grand.tc) body = `<tr class="xp-none"><td colspan="${cells.length + 1}">No ${esc(unitOf(A.P).n)} match these filters. Remove a filter in the drill path to widen the view.</td></tr>`;
    const g = grandRow(A);
    const foot = `<tfoot><tr class="xp-grand" data-i="g" data-key="g"><th class="xp-lab" scope="row" tabindex="-1"><span class="xp-tog-sp" aria-hidden="true"></span><span class="xp-name" data-a="lab" data-v="g">Grand total</span></th>${cellsHtml(A, g, cells, show, null)}</tr></tfoot>`;
    const labW = Math.round(Math.min(440, Math.max(210, widths.lab)));
    const colW = widths.cols.map((n, i) => Math.round(Math.max(70, n * (cells[i] < 0 ? 7.6 : 7.2) + 26, Math.min(150, heads[i].length * 6.3 + 34))));
    widths = null;
    const colgroup = `<colgroup><col style="width:${labW}px">${colW.map((w) => `<col style="width:${w}px">`).join("")}</colgroup>`;
    table.style.width = `${labW + colW.reduce((a, b) => a + b, 0)}px`;
    const t1 = performance.now();
    table.innerHTML = colgroup + head + `<tbody>${body}</tbody>` + foot;
    const t2 = performance.now();
    table.classList.toggle("has-heat", !!hs);
    if (virtual) renderWindow(true);
    const h1 = table.querySelector("thead tr.xp-h1"), r1 = table.querySelector("tbody tr.xp-r");
    if (h1) table.style.setProperty("--h1", `${h1.getBoundingClientRect().height}px`);
    if (r1) { const h = r1.getBoundingClientRect().height; if (h && Math.abs(h - (S.rowH || 0)) > 0.5) { S.rowH = h; if (virtual) renderWindow(true); } }
    const t3 = performance.now();
    bindAskTable(A, virtual ? (table.tFoot ? table.tFoot.rows : []) : table.rows);
    const t4 = performance.now();
    rove(table, had);
    markPicked();
    Object.assign(table.dataset, { htmlMs: (t1 - t0).toFixed(1), parseMs: (t2 - t1).toFixed(1), layoutMs: (t3 - t2).toFixed(1), askMs: (t4 - t3).toFixed(1) });
  }
  // the number whose rows are listed below the table keeps an outline until the rows close
  function markPicked() {
    const t = $(".xp-table");
    if (!t) return;
    t.querySelectorAll("td.is-picked").forEach((x) => x.classList.remove("is-picked"));
    const p = S.detail && S.detail.cell;
    if (!p) return;
    const tr = p.key === "g" ? t.querySelector("tfoot tr") : Array.from(t.querySelectorAll("tbody tr[data-key]")).find((x) => x.dataset.key === p.key);
    const td = tr && tr.querySelector(`td[data-c="${p.c}"]`);
    if (td) td.classList.add("is-picked");
  }
  // one cell of the table is in the tab order; arrow keys move between cells
  // the rows in view of a long pivot, with spacer rows standing in for the rest
  function renderWindow(force) {
    const v = S.virt, sc = $(".xp-scroll"), table = $(".xp-table");
    if (!v || !sc || !table || !table.tBodies[0]) return;
    const rowH = S.rowH || 31, n = v.html.length, head = table.tHead ? table.tHead.offsetHeight : 60;
    const first = Math.max(0, Math.floor((sc.scrollTop - head) / rowH)), seen = Math.ceil(sc.clientHeight / rowH) + 1;
    if (!force && (v.start === 0 || first >= v.start + 8) && (v.end >= n || first + seen <= v.end - 8)) return;
    const start = Math.max(0, first - 30), end = Math.min(n, first + seen + 30);
    if (!force && start === v.start && end === v.end) return;
    v.start = start;
    v.end = end;
    const tbody = table.tBodies[0], had = tbody.contains(document.activeElement);
    const pad = (h) => (h > 0 ? `<tr class="xp-pad" aria-hidden="true"><td colspan="${v.cols}" style="height:${h}px"></td></tr>` : "");
    tbody.innerHTML = pad(start * rowH) + v.html.slice(start, end).join("") + pad((n - end) * rowH);
    bindAskTable(S.A, tbody.rows);
    if (!force) rove(table, had);
    markPicked();
  }
  let winQueued = false;
  function onPivotScroll() {
    if (!S.virt || winQueued) return;
    winQueued = true;
    requestAnimationFrame(() => { winQueued = false; renderWindow(false); });
  }
  // move the keyboard focus to row i of the flat list, drawing it first when it is outside the rows in view
  function focusFlat(i, ci) {
    const table = $(".xp-table"), sc = $(".xp-scroll");
    if (!table || !sc) return;
    let tr = table.querySelector(`tbody tr[data-i="${i}"]`);
    if (!tr && S.virt) {
      const rowH = S.rowH || 31, head = table.tHead ? table.tHead.offsetHeight : 60, top = head + i * rowH;
      sc.scrollTop = top < sc.scrollTop + head ? Math.max(0, top - head) : top - sc.clientHeight + rowH * 3;
      renderWindow(true);
      tr = table.querySelector(`tbody tr[data-i="${i}"]`);
    }
    if (!tr) return;
    const cell = tr.cells[Math.min(ci, tr.cells.length - 1)];
    table.querySelectorAll("[tabindex='0']").forEach((x) => { x.tabIndex = -1; });
    cell.tabIndex = 0;
    cell.focus();
  }
  function rove(table, focusIt) {
    const f = S.focus;
    let cell = null;
    if (f) {
      const tr = table.querySelector(`tr[data-key="${CSS.escape(f.key)}"]`);
      if (tr) cell = f.c === "lab" ? tr.querySelector("th.xp-lab") : tr.querySelector(`td[data-c="${f.c}"]`) || tr.querySelector("th.xp-lab");
    }
    if (!cell) cell = table.querySelector("tbody th.xp-lab[tabindex], tfoot th.xp-lab");
    if (!cell) return;
    cell.tabIndex = 0;
    if (focusIt) cell.focus({ preventScroll: false });
  }
  function rowOf(tr) {
    if (!tr || tr.dataset.i == null) return null;
    return tr.dataset.i === "g" ? grandRow(S.A) : S.flat[+tr.dataset.i] || null;
  }
  function drawFoot(A, flat) {
    const el = $(".xp-pfoot");
    if (!el) return;
    const U = unitOf(A.P), shown = flat.filter((r) => r.t !== "more").length, tie = tieSentence(A), part = periodNote(A);
    const units = A.hasU ? A.grand.tu : null;
    el.innerHTML = `${tie ? `<p class="xp-tie"><span class="xp-k">Ties to the dashboard</span>${esc(tie)}</p>` : ""}
      <p class="xp-note">${part ? `${esc(part)} ` : ""}${A.cut ? `The table shows the first ${num(BUDGET)} rows; collapse rows or add a filter to see the rest. The Excel download has every row. ` : ""}${num(shown)} ${shown === 1 ? "row" : "rows"} shown${units != null && A.grand.tc ? `, covering ${num(units)} ${esc(U.n)}` : ""}. Click a number to list the rows behind it and right-click it to ask Copilot. In the table, arrow keys move between cells, Enter lists the rows, Right and Left expand and collapse, and K keeps only that row.</p>`;
  }
  function pivotKey() { const c = S.cfg; return JSON.stringify([c.cube, c.rows, c.cols, c.measure, c.filters]); }
  function drawPivot() {
    const key = pivotKey();
    if (!S.A || S.Akey !== key) { S.A = compute(curP(), S.cfg); S.Akey = key; }
    const A = S.A, t0 = performance.now();
    S.flat = flatten(A, false);
    const t1 = performance.now();
    drawHead(A);
    drawOpts(A);
    drawTable(A, S.flat);
    drawFoot(A, S.flat);
    const t2 = performance.now(), table = $(".xp-table");
    if (table) Object.assign(table.dataset, { aggMs: A.ms.toFixed(1), flatMs: (t1 - t0).toFixed(1), drawMs: (t2 - t1).toFixed(1), rows: String(A.n) });
    drawChart(A);
  }

  // ---------- hover and right-click ----------
  function pathParts(A, r, c) {
    const out = [];
    if (r && r.path) r.path.forEach((p) => out.push({ d: p.d, v: p.d.values[p.v] }));
    if (r && r.t === "other") out.push({ d: r.d, v: null, text: `Other ${plural(r.d)}` });
    if (c != null && c >= 0 && A.cd) out.push({ d: A.cd, v: A.cd.values[c] });
    return out.map((p) => Object.assign(p, { text: p.text || valLabel(p.d, p.v) }));
  }
  function tipHtml(A, r, c) {
    const b = r.b, v = bval(A, b, c), U = unitOf(A.P);
    const head = pathParts(A, r, c).map((p) => p.text).join(" · ") || (c >= 0 ? "" : "Grand total");
    const rows = [[A.M.label, exactM(A.M.fmt, v)]];
    if (A.M.ratio) {
      rows.push([A.M.numM.label, exactM(A.M.numM.fmt, c < 0 ? b.tn : b.num[c])], [A.M.denM.label, exactM(A.M.denM.fmt, c < 0 ? b.td : b.den[c])]);
    } else if (v != null) {
      const g = bval(A, A.grand, -1), gc = c >= 0 ? bval(A, A.grand, c) : null, rt = bval(A, b, -1);
      if (g && r.t !== "grand") rows.push(["Share of the grand total", R().pct(v / g, 1)]);
      if (A.cd && c >= 0 && gc && r.t !== "grand") rows.push(["Share of the column", R().pct(v / gc, 1)]);
      if (A.cd && c >= 0 && rt) rows.push(["Share of the row", R().pct(v / rt, 1)]);
    }
    if (A.hasU) rows.push([cap(U.n), num(c < 0 ? b.tu : b.units[c])]);
    return `<div class="tt-head">${esc(head || A.M.label)}</div>${rows.map(([k, x]) => `<div class="tt-row">${esc(k)}<b>${esc(x)}</b></div>`).join("")}<div class="tt-sub">Click to list the rows behind it. Right-click to ask Copilot.</div>`;
  }
  function askCtx(A, r, c) {
    const parts = pathParts(A, r, c == null ? -1 : c), P = A.P, U = unitOf(P);
    const where = parts.map((p) => p.text).join(", ");
    const title = c == null ? (r.t === "grand" ? `All ${U.n}` : where) : `${where || "Grand total"}${c < 0 && A.cd ? ", total" : ""}`;
    const what = r.t === "grand" && (c == null || c < 0) ? "the whole view" : c == null ? `the ${where} row` : `the ${where} cell`;
    return {
      kind: c == null ? "Pivot row" : "Pivot cell",
      title: title || A.M.label,
      get sub() {
        const v = bval(A, r.b, c == null ? -1 : c), g = bval(A, A.grand, -1);
        return `${A.M.label} ${fmtM(A.M.fmt, v)}${!A.M.ratio && g && v != null && r.t !== "grand" ? ` · ${R().pct(v / g, 1)} of the total` : ""}`;
      },
      get context() {
        const cc = c == null ? -1 : c, v = bval(A, r.b, cc), g = bval(A, A.grand, -1);
        const fl = filterText(P, A.cfg.filters, filterIds());
        const dims = parts.filter((p) => p.v != null).map((p) => `${p.d.label} = ${p.text}`).join("; ");
        const u = A.hasU ? ` It covers ${num(cc < 0 ? r.b.tu : r.b.units[cc])} ${U.n}.` : "";
        const ratio = A.M.ratio ? ` ${A.M.numM.label} ${exactM(A.M.numM.fmt, cc < 0 ? r.b.tn : r.b.num[cc])}, ${A.M.denM.label} ${exactM(A.M.denM.fmt, cc < 0 ? r.b.td : r.b.den[cc])}.` : "";
        return `Explore pivot in the ${P.raw.label} subject area (${P.raw.grain}), data as of ${X.meta.as_of}. Value: ${A.M.label}. ${unitText(P, A.M)} ` +
          `Rows: ${A.rd.map((d) => d.label).join(" > ") || "none"}. Columns: ${A.cd ? A.cd.label : "none"}. Filters: ${fl || "none"}. ` +
          `${dims ? `This ${c == null ? "row" : "cell"} is ${dims}` : "This is the grand total"}: ${exactM(A.M.fmt, v)}${!A.M.ratio && g && r.t !== "grand" && v != null ? ` (${R().pct(v / g, 1)} of the grand total ${exactM(A.M.fmt, g)})` : ""}.${ratio}${u}`;
      },
      get prompts() { return (PROMPTS[P.id] || ((w) => [`What is driving ${w}?`, `How has ${w} changed over the last year?`, `What should the team do about ${w}?`]))(what); },
    };
  }
  function bindAskTable(A, rows) {
    for (const tr of rows) {
      const r = rowOf(tr);
      if (!r || r.t === "more") continue;
      const th = tr.cells[0];
      if (th) R().bindAsk(th, askCtx(A, r, null));
      for (let k = 1; k < tr.cells.length; k++) {
        const td = tr.cells[k];
        if (td.dataset.c != null && !td.classList.contains("xp-e")) R().bindAsk(td, askCtx(A, r, +td.dataset.c));
      }
    }
  }

  // ---------- rows behind a number ----------
  const SAMPLE_COLS = [
    { id: "account_id", label: "Account", type: "id" }, { id: "patient_name", label: "Patient", type: "text" }, { id: "hospital", label: "Hospital", type: "text" },
    { id: "payer", label: "Payer", type: "text" }, { id: "patient_class", label: "Class", type: "text" }, { id: "service", label: "Service", type: "text" },
    { id: "status", label: "Status", type: "text" }, { id: "service_date", label: "Service date", type: "date" }, { id: "gross_charges", label: "Charges", type: "usd2" },
    { id: "balance", label: "Balance", type: "usd2" }, { id: "patient_balance", label: "Patient balance", type: "usd2" },
  ];
  // what the number in the cell says the rows should add up to
  function expectFor(A, b, c) {
    const M = A.M, cols = new Set(A.P.detail.map((d) => d.id));
    const val = (arr, tot) => (c < 0 ? tot : arr[c]);
    const isCount = (m) => m.fmt === "int" && (COUNTS.includes(m.id) || m.flag === m.id);
    const sumOf = (m, v) => { const col = DETAIL_SUM[m.id] || m.id; return cols.has(col) && m.fmt !== "int" ? { col, label: m.label, value: v } : null; };
    const out = { rows: A.hasU ? val(b.units, b.tu) : null, sum: null };
    if (!M.ratio) {
      if (isCount(M.m)) out.rows = val(b.num, b.tn); else out.sum = sumOf(M.m, val(b.num, b.tn));
      return out;
    }
    if (isCount(M.denM)) out.rows = val(b.den, b.td); else out.sum = sumOf(M.denM, val(b.den, b.td));
    if (!out.sum) out.sum = sumOf(M.numM, val(b.num, b.tn));
    return out;
  }
  function openDetail(A, r, c) {
    if (!r || r.t === "more") return;
    const P = A.P, f = clone(A.cfg.filters), chips = [];
    filterIds().forEach((id) => chips.push({ dim: id, vals: f[id] }));
    const put = (d, vals) => {
      f[d.id] = vals;
      const ch = chips.find((x) => x.dim === d.id);
      if (ch) ch.vals = vals; else chips.push({ dim: d.id, vals });
    };
    (r.path || []).forEach((p) => put(p.d, [p.d.values[p.v]]));
    if (r.t === "other") { const s = A.sizes[r.k - 1]; put(r.d, r.members.map((j) => r.d.values[j % s])); }
    if (c >= 0 && A.cd) put(A.cd, [A.cd.values[c]]);
    const parts = pathParts(A, r, c), short = parts.map((p) => (p.v != null ? shortVal(p.d, p.v) : p.text)).join(", ");
    closeDetail();
    S.detail = {
      cube: P.id, measure: A.M.id, flag: A.M.flag, filters: f, chips, short: short || "the whole view",
      value: bval(A, r.b, c), expect: expectFor(A, r.b, c), cubeRows: c < 0 ? r.b.tc : r.b.cnt[c],
      sort: null, dir: "desc", offset: 0, data: null, sample: null, loading: false, error: null, cancelled: false, confirm: null, csvBusy: false,
    };
    S.detail.cell = { key: r.t === "grand" ? "g" : r.key, c };
    S.steps.push({ type: "detail", label: `Rows behind ${S.detail.short}` });
    drawTrail();
    markPicked();
    loadDetail();
    const el = $(".xp-detail");
    if (el) requestAnimationFrame(() => el.scrollIntoView({ behavior: "smooth", block: "nearest" }));
  }
  function stopTicker() { if (ticker) { clearInterval(ticker); ticker = null; } }
  async function loadDetail() {
    const d = S.detail;
    if (!d) return;
    const token = ++detailSeq, chat = window.RCM_CHAT, mode = chat && chat.dataMode ? chat.dataMode() : "file";
    Object.assign(d, { loading: true, error: null, cancelled: false, t0: Date.now() });
    drawDetail();
    stopTicker();
    ticker = setInterval(() => { const w = $(".xp-d-wait span"); if (w && S.detail === d) w.textContent = waitText(d); }, 1000);
    try {
      if (mode === "file" || !chat || !chat.exploreRows) throw Object.assign(new Error("offline"), { code: "offline" });
      const res = await chat.exploreRows({ cube: d.cube, filters: d.filters, flag: d.flag || undefined, sort: d.sort || undefined, dir: d.dir, offset: d.offset, limit: PAGE });
      if (token !== detailSeq || S.detail !== d) return;
      d.data = res;
      d.sample = null;
    } catch (e) {
      if (token !== detailSeq || S.detail !== d) return;
      if (e && (e.code === "offline" || mode === "file")) { d.sample = sampleRows(d); d.data = null; } else d.error = (e && e.message) || "The server could not list the rows.";
    }
    d.loading = false;
    stopTicker();
    drawDetail();
  }
  function waitText(d) {
    const s = Math.round((Date.now() - (d.t0 || Date.now())) / 1000);
    const fabric = window.RCM_CHAT && window.RCM_CHAT.dataMode && window.RCM_CHAT.dataMode() === "fabric";
    return `Listing the rows from the server${s >= 2 ? `, ${s} s` : ""}.${fabric && s >= 3 ? " The first request after the relay has been idle can take 20 to 40 seconds." : ""}`;
  }

  // Opened from a file there is no server: list matching accounts from the sample in assets/accounts.js
  function payerShortOf(name) {
    const p = (R().DATA.meta.payers || []).find((x) => x.name === name || x.short === name);
    return p ? p.short : name;
  }
  // fields the sample accounts carry; a derived field works when the field it comes from does
  const SAMPLE_BASE = new Set(["hospital", "payer", "fin_class", "patient_class", "status", "service_line", "plan_type", "month", "quarter", "segment", "aging", "reason"]);
  function sampleSupported(P, id) {
    const d = P.dim[id];
    if (!d) return false;
    return d.base ? SAMPLE_BASE.has(id) && !(id === "reason" && P.id !== "denials") : sampleSupported(P, d.from);
  }
  // the date a row is counted on: the first denial for denials, the first claim for claims, otherwise the discharge or visit
  function sampleDate(P, a) {
    const tl = a.timeline || [];
    const ev = P.id === "denials" ? tl.find((t) => /^Denied /.test(t.e)) : P.id === "claims" ? tl.find((t) => / claim to /.test(t.e)) : null;
    return String((ev && ev.d) || a.disch || a.admit || "").slice(0, 10);
  }
  function sampleField(id, a, P) {
    const d = P.dim[id];
    if (!d) return null;
    if (!d.base) {
      const from = P.dim[d.from], fv = sampleField(d.from, a, P), i = fv == null ? null : from.index.get(fv);
      const raw = (P.raw.derived || []).find((x) => x.id === id);
      return i == null || !raw ? null : d.values[raw.map[i]];
    }
    const day = sampleDate(P, a), m = day.slice(0, 7), y = +m.slice(0, 4), mo = +m.slice(5, 7);
    switch (id) {
      case "hospital": return R().facName(a.fac);
      case "payer": return payerShortOf(a.payer);
      case "fin_class": { const p = (R().DATA.meta.payers || []).find((x) => x.name === a.payer || x.short === a.payer); return p ? p.fin_class : null; }
      case "patient_class": return a.cls;
      case "status": return a.status;
      case "service_line": return a.sl || "Other";
      case "plan_type": return a.plan || "None";
      case "month": return m;
      case "quarter": return `FY${mo >= 10 ? y + 1 : y} Q${Math.floor(((mo + 2) % 12) / 3) + 1}`;
      case "segment": return (a.prop && a.prop.seg) || "Not scored";
      case "reason": {
        const ev = (a.timeline || []).find((t) => /^Denied /.test(t.e)), code = ev ? ev.e.split(" ")[1] : null;
        return code ? d.values.find((v) => v.split(" ")[0] === code) || null : null;
      }
      case "aging": {
        const svc = String(a.disch || a.admit || "").slice(0, 10), days = Math.round((R().parseDate(X.meta.as_of) - R().parseDate(svc)) / 864e5);
        const i = [30, 60, 90, 120, 180, 365].findIndex((e) => days <= e);
        return d.values[i < 0 ? d.values.length - 1 : i];
      }
      default: return null;
    }
  }
  function sampleBase(cubeId, a) {
    const tl = a.timeline || [], denied = !!a.appeal || /denied/i.test(a.status || "") || tl.some((t) => /^Denied/.test(t.e));
    switch (cubeId) {
      case "ar": return a.status !== "Closed";
      case "denials": return denied;
      case "claims": return tl.some((t) => / claim to /.test(t.e));
      case "patient": return (a.ptbal || 0) > 0 && a.status !== "Closed";
      default: return true;
    }
  }
  function sampleRows(d) {
    const P = CUBES[d.cube], acc = R().accounts(), used = [], skipped = [];
    Object.keys(d.filters).forEach((id) => { (sampleSupported(P, id) ? used : skipped).push(id); });
    const flagOk = (a) => {
      if (d.flag === "ip_cases") return a.cls === "Inpatient";
      if (d.flag === "open_n") return !!a.appeal || /denied/i.test(a.status || "");
      if (d.flag === "denied_n") return (a.timeline || []).some((t) => /^Denied/.test(t.e));
      return true;
    };
    const rows = [];
    Object.keys(acc).forEach((k) => {
      const a = acc[k];
      if (!sampleBase(d.cube, a) || !flagOk(a)) return;
      if (!used.every((id) => d.filters[id].includes(sampleField(id, a, P)))) return;
      rows.push([a.id, a.name, R().facName(a.fac), payerShortOf(a.payer), a.cls, a.svc, a.status, sampleDate(P, a), a.gross, a.bal, a.ptbal]);
    });
    return { rows, used, skipped, of: Object.keys(acc).length, sort: "balance", dir: "desc" };
  }
  // the date column is the denial or claim date in those subject areas
  const sampleCols = (cubeId) => SAMPLE_COLS.map((c) => (c.id === "service_date" && (cubeId === "denials" || cubeId === "claims") ? Object.assign({}, c, { label: cubeId === "denials" ? "Denied" : "Submitted" }) : c));
  function sortedSample(d) {
    const sm = d.sample, i = SAMPLE_COLS.findIndex((c) => c.id === sm.sort), dir = sm.dir === "asc" ? 1 : -1;
    const t = SAMPLE_COLS[i] ? SAMPLE_COLS[i].type : "text";
    return sm.rows.slice().sort((a, b) => {
      const x = a[i], y = b[i];
      if (x == null || y == null) return x == null ? 1 : -1;
      return dir * (isNumType(t) || t === "id" ? x - y : String(x).localeCompare(String(y)));
    });
  }

  function detailCell(col, v) {
    if (v == null || v === "") return `<td class="${isNumType(col.type) ? "num" : ""}"></td>`;
    switch (col.type) {
      case "id": return `<td class="mono xp-nw">${esc(v)}</td>`;
      case "date": return `<td class="xp-nw">${esc(R().date(v))}</td>`;
      case "int": return `<td class="num">${esc(num(v))}</td>`;
      case "usd": case "usd2": return `<td class="num xp-nw">${esc(usd2(v))}</td>`;
      case "pct": return `<td class="num">${esc(R().pct(v, 0))}</td>`;
      default: return `<td class="xp-clip" title="${esc(v)}">${esc(v)}</td>`;
    }
  }
  function detailView(d) {
    if (d.data) return { columns: d.data.columns, rows: d.data.rows, total: d.data.total, offset: d.data.offset || 0, sort: d.data.sort, dir: d.data.dir };
    const all = sortedSample(d);
    return { columns: sampleCols(d.cube), rows: all.slice(d.offset, d.offset + PAGE), total: all.length, offset: d.offset, sort: d.sample.sort, dir: d.sample.dir, all };
  }
  const hasPhi = (cols) => cols.some((c) => c.id === "account_id" || c.id === "patient_name");
  const colLabel = (c) => (c.id === "patient_balance" && c.label === "Patient" ? "Patient balance" : c.id === "insurance_balance" && c.label === "Insurance" ? "Insurance balance" : c.label);
  // the patient first, then the identifiers and the dollars, then the rest in the server's order
  function detailOrder(cols) {
    const idx = cols.map((_, i) => i);
    if (!cols.some((c) => c.id === "patient_name" || c.type === "id")) return idx;
    const rank = (c) => (c.id === "patient_name" ? 0 : c.type === "id" ? 1 : c.type === "usd2" || c.type === "usd" ? 2 : 3);
    return idx.sort((a, b) => rank(cols[a]) - rank(cols[b]) || a - b);
  }
  function checkLine(d) {
    if (!d.data || !d.expect) return null;
    const e = d.expect, res = d.data, out = [];
    let ok = true, gap = 0;
    if (e.rows != null) { const same = Math.abs(res.total - e.rows) < 0.5; ok = ok && same; out.push(`${num(res.total)} rows${same ? "" : ` against ${num(e.rows)} in the cell`}`); }
    if (e.sum && res.sums && res.sums[e.sum.col] != null) {
      const s = res.sums[e.sum.col], tol = Math.max(1, 0.5 * (d.cubeRows || 1)), same = Math.abs(s - e.sum.value) <= tol;
      ok = ok && same;
      if (same) gap = Math.abs(s - e.sum.value);
      out.push(`${usd2(s)} of ${e.sum.label}${same ? "" : ` against ${usd0(e.sum.value)} in the cell`}`);
    }
    if (!out.length) return null;
    // the summary adds whole-dollar subtotals, so a cell can differ from the exact rows by a few dollars
    const round = ok && gap >= 0.5 ? ` to within ${usd0(gap)} of rounding` : "";
    return { ok, text: `${listJoin(out)}, ${ok ? `the same as the cell${round}` : "which differs from the cell"}` };
  }
  function drawDetail() {
    const host = $(".xp-detail");
    if (!host) return;
    const d = S.detail;
    if (!d) { host.hidden = true; host.innerHTML = ""; return; }
    host.hidden = false;
    const P = CUBES[d.cube], M = metric(P, d.measure), U = unitOf(P);
    const path = d.chips.map((ch) => {
      const dm = P.dim[ch.dim], text = ch.vals.length === 1 ? shortVal(dm, ch.vals[0]) : ch.vals.length === 2 ? `${shortVal(dm, ch.vals[0])}, ${shortVal(dm, ch.vals[1])}` : `${num(ch.vals.length)} ${plural(dm)}`;
      return `<span class="xp-dchip" title="${esc(dm.label)} is ${esc(listJoin(ch.vals.map((v) => valLabel(dm, v)), "or"))}"><span class="xp-crumb-k">${esc(dm.label)}</span>${esc(text)}</span>`;
    }).join('<span class="xp-sep" aria-hidden="true">›</span>') || `<span class="xp-hint">No filters; every ${esc(U.one)} in the subject area</span>`;
    const isCount = !M.ratio && M.m.fmt === "int" && (COUNTS.includes(M.m.id) || M.m.flag === M.m.id);
    const phrase = d.value == null ? "" : isCount ? `${num(d.value)} ${U.n}` : M.ratio ? `${M.label} ${fmtM(M.fmt, d.value)}` : `${fmtM(M.fmt, d.value)} of ${M.label}`;
    const val = !phrase || isCount ? "" : M.ratio ? ` · ${phrase}` : ` behind ${phrase}`;
    const v = d.data || d.sample ? detailView(d) : null;
    const title = !v ? `Rows${val || (phrase ? ` behind ${phrase}` : "")}` : d.sample
      ? `${num(v.total)} ${v.total === 1 ? "account" : "accounts"} in the sample match this cell${phrase ? `, which holds ${phrase}` : ""}` : `${num(v.total)} ${U.n}${val}`;
    // while a new page or sort loads, the rows already on screen stay, dimmed
    let state = "";
    if (d.loading) state = `<div class="xp-d-wait" role="status"><span>${esc(waitText(d))}</span><button type="button" class="btn" data-a="d-cancel">Cancel</button></div>`;
    else if (d.error) state = `<p class="xp-d-err">${esc(d.error)} <button type="button" class="btn" data-a="d-retry">Try again</button></p>`;
    else if (d.cancelled) state = `<p class="xp-d-err">Stopped waiting for the server. <button type="button" class="btn" data-a="d-retry">List the rows</button></p>`;
    const rows = v ? detailBody(d, v, P, U) : "";
    const body = state + (rows && (d.loading || d.error || d.cancelled) ? `<div class="xp-d-busy"${d.loading ? ' aria-busy="true"' : ""}>${rows}</div>` : rows);
    const csvLabel = d.sample ? "Download the sample rows (CSV)" : "Download every row (CSV)";
    host.innerHTML = `<div class="xp-d-head">
        <div class="xp-d-title"><div class="eyebrow">Rows behind the number · ${esc(P.raw.label)}</div><h3>${esc(title)}</h3><div class="xp-d-path">${path}</div></div>
        <div class="xp-d-actions">
          <button type="button" class="btn" data-a="d-xlsx"${v && v.rows.length ? "" : " disabled"}>Download these rows</button>
          <button type="button" class="btn" data-a="d-csv"${v && v.total && !d.csvBusy ? "" : " disabled"}>${d.csvBusy ? "Preparing the CSV" : csvLabel}</button>
          <button type="button" class="btn" data-a="d-close">Close</button>
        </div>
      </div>${confirmHtml(d, v)}${body}`;
  }
  function confirmHtml(d, v) {
    if (!d.confirm || !v) return "";
    const mb = Math.max(1, Math.round((Math.min(v.total, CSV_LIMIT) * 190) / 1e6));
    const text = d.confirm === "cap"
      ? `${num(v.total)} rows match. A CSV holds the first ${num(CSV_LIMIT)} in the current sort order, about ${mb} MB; add a filter to get the rest.`
      : `This writes ${num(v.total)} rows as CSV, about ${mb} MB.`;
    return `<div class="xp-confirm" role="alert"><span>${esc(text)}</span><button type="button" class="btn btn-ink" data-a="d-csv-go">${d.confirm === "cap" ? `Download the first ${num(CSV_LIMIT)}` : "Download"}</button><button type="button" class="btn" data-a="d-csv-no">Cancel</button></div>`;
  }
  function detailBody(d, v, P, U) {
    const cols = v.columns, phi = hasPhi(cols);
    const order = detailOrder(cols), ai = cols.findIndex((c) => c.id === "account_id");
    const sortCol = d.sample ? d.sample.sort : v.sort, dir = d.sample ? d.sample.dir : v.dir;
    const th = order.map((i) => {
      const c = cols[i], on = sortCol === c.id;
      return `<th class="${isNumType(c.type) ? "num" : ""}"${on ? ` aria-sort="${dir === "asc" ? "ascending" : "descending"}"` : ""}><button type="button" class="xp-sort" data-a="d-sort" data-v="${esc(c.id)}">${esc(colLabel(c))}</button></th>`;
    }).join("");
    const body = v.rows.map((row, k) => `<tr${ai >= 0 ? ` class="clickable" tabindex="0" data-a="d-row" data-v="${k}" title="Open the account"` : ""}>${order.map((i) => detailCell(cols[i], row[i])).join("")}</tr>`).join("");
    const sums = d.data && d.data.sums ? cols.filter((c) => c.type === "usd2" && d.data.sums[c.id] != null).map((c) => `<span><b>${esc(usd2(d.data.sums[c.id]))}</b> ${esc(colLabel(c).toLowerCase())}</span>`).join("") : "";
    const chk = checkLine(d);
    const note = d.sample
      ? `<p class="xp-sample-note"><b>Sample.</b> Opened from a file, the app has no server to ask, so these are the matching accounts among the ${num(d.sample.of)} that ship with the page. ${d.sample.skipped.length ? `The sample has no ${esc(listJoin(d.sample.skipped.map((id) => lc(P.dim[id].label))))} field, so that filter is left out. ` : ""}Open the app through its server to list every row.</p>`
      : "";
    const phiNote = phi
      ? `<p class="xp-phi"><span class="xp-phi-tag">Synthetic identifiers</span>Account numbers, patient names and service dates are simulated. The pivot above holds totals only.</p>`
      : `<p class="xp-phi is-clear"><span class="xp-phi-tag">Totals only</span>These rows are daily posting totals by hospital, payer and transaction type, with no patient identifiers.</p>`;
    const from = v.total ? v.offset + 1 : 0, to = v.offset + v.rows.length;
    return `${note}${phiNote}
      <div class="xp-d-sum"><span><b>${num(v.total)}</b> ${esc(d.sample ? "sample accounts" : U.n)}</span>${sums}${chk ? `<span class="xp-check ${chk.ok ? "ok" : "off"}"><span class="xp-k">Totals check</span>${esc(chk.text)}</span>` : ""}</div>
      ${v.rows.length ? `<div class="table-wrap xp-dwrap" data-no-gloss><table class="wl xp-dt"><thead><tr>${th}</tr></thead><tbody>${body}</tbody></table></div>` : `<p class="xp-hint">${d.sample ? "None of the sample accounts match this cell." : "No rows match."}</p>`}
      <div class="xp-pager"><span>Rows ${num(from)} to ${num(to)} of ${num(v.total)}</span>
        <button type="button" class="btn" data-a="d-prev"${v.offset > 0 ? "" : " disabled"}>Previous ${PAGE}</button>
        <button type="button" class="btn" data-a="d-next"${to < v.total ? "" : " disabled"}>Next ${PAGE}</button></div>`;
  }
  function detailSort(id) {
    const d = S.detail;
    if (!d) return;
    const cols = d.data ? d.data.columns : SAMPLE_COLS, col = cols.find((c) => c.id === id);
    const first = col && (isNumType(col.type) || col.type === "date") ? "desc" : "asc";
    if (d.sample) {
      d.sample.dir = d.sample.sort === id ? (d.sample.dir === "asc" ? "desc" : "asc") : first;
      d.sample.sort = id;
      d.offset = 0;
      drawDetail();
      return;
    }
    const cur = d.sort || (d.data && d.data.sort);
    d.dir = cur === id ? (d.dir === "asc" ? "desc" : "asc") : first;
    d.sort = id;
    d.offset = 0;
    loadDetail();
  }
  function openAccount(k) {
    const d = S.detail;
    if (!d || !window.RCMDrawer) return;
    const v = detailView(d), row = v.rows[k];
    if (!row) return;
    const o = {};
    v.columns.forEach((c, i) => { o[c.id] = row[i]; });
    if (o.account_id == null) return;
    window.RCMDrawer.open(o.account_id, Object.assign({}, o, {
      patient_name: o.patient_name, service: o.code || o.service || "", service_desc: o.service_desc || o.service || "", payer: o.payer,
      service_date: o.service_date || o.denial_date || o.submit_date || o.deadline, reason: o.reason || o.denial_category || o.category || o.status || "", queue: o.queue,
    }));
  }

  // ---------- exports: every file carries the filters, the as-of date, the run time, the row count and a totals check ----------
  // RCMXlsx column types: case mix index keeps three decimals (num3), lengths of stay one (num1)
  function valueType(A, show) {
    if (show !== "value" && !A.M.ratio) return "pct";
    if (A.M.ratio) return ["pct", "num1", "num3"].includes(A.M.fmt) ? A.M.fmt : "number";
    return A.M.fmt === "usd" ? "usd" : A.M.fmt === "int" ? "int" : "number";
  }
  function pasteVal(type, v) {
    if (v == null || !isFinite(v)) return "";
    if (type === "usd") return usd0(v);
    if (type === "int") return Math.round(v).toLocaleString("en-US");
    if (type === "pct") return `${(v * 100).toFixed(2)}%`;
    if (type === "num3") return v.toFixed(3);
    if (type === "num1") return v.toFixed(1);
    return v.toFixed(2);
  }
  // the totals check under a pivot: the top-level rows add up to the grand total
  function pivotCheck(A) {
    const g = A.grand;
    if (!A.RN) return `The grand total is ${exactM(A.M.fmt, bval(A, g, -1))}.`;
    const kids = kidsOf(A, 1, 0).map((j) => bagOf(A, 1, j));
    const n = kids.reduce((s, b) => s + b.tn, 0), dd = kids.reduce((s, b) => s + b.td, 0);
    const same = Math.abs(n - g.tn) <= Math.max(0.5, Math.abs(g.tn) * 1e-9) && (!A.M.ratio || Math.abs(dd - g.td) <= Math.max(0.5, Math.abs(g.td) * 1e-9));
    const what = `the ${num(kids.length)} ${plural(A.rd[0])}`;
    if (A.M.ratio) {
      return `${cap(what)} add up to ${exactM(A.M.numM.fmt, n)} of ${lc(A.M.numM.label)} and ${exactM(A.M.denM.fmt, dd)} of ${lc(A.M.denM.label)}, ${same ? "the grand total's" : "which differs from the grand total"}, so ${A.M.label} overall is ${exactM(A.M.fmt, bval(A, g, -1))}.`;
    }
    return `${cap(what)} add up to ${exactM(A.M.fmt, n)}, ${same ? "the grand total" : `against a grand total of ${exactM(A.M.fmt, g.tn)}`}.`;
  }
  function headerLines(A, kind, rowsN) {
    const P = A.P, show = effShow(A), fl = filterText(P, A.cfg.filters, filterIds()), tie = tieSentence(A), pn = periodNote(A);
    const lines = [
      `${kind === "data" ? "Data behind the pivot" : viewName()} · ${P.raw.label} · ${pivotTitle(A)}`,
      `Value: ${A.M.label}${show !== "value" && !A.M.ratio && kind !== "data" ? `, shown as ${SHOW_TXT[show]}` : ""}. Rows: ${A.rd.map((d) => d.label).join(" › ") || "none"}. Columns: ${A.cd ? A.cd.label : "none"}.${S.topN && kind !== "data" ? ` Top ${S.topN} rows per level, with the rest in Other.` : ""}`,
      `Filters: ${fl || "none"}.`,
      `Counting unit: ${unitText(P, A.M)}`,
      `Data as of ${asOf()} (${X.meta.system}). Run at ${runAt()}.${pn ? ` ${pn}` : ""}`,
      `Rows: ${num(rowsN)} in this sheet${A.hasU ? `, covering ${num(A.grand.tu)} ${unitOf(P).n}` : ""}. Totals check: ${pivotCheck(A)}${tie ? ` ${tie}` : ""}`,
    ];
    if (kind === "data" && A.M.ratio) lines.push(`To rebuild ${A.M.label} in a PivotTable, divide the summed ${A.M.numM.label} by the summed ${A.M.denM.label} with a calculated field.`);
    return lines;
  }
  function pivotTable(A) {
    const flat = flatten(A, true), show = effShow(A), cells = A.cd ? A.colVis.concat([-1]) : [-1], T = valueType(A, show);
    const columns = A.rd.map((d, i) => ({ key: `r${i}`, label: d.label, type: "text" }));
    if (!A.RN) columns.push({ key: "r0", label: "Rows", type: "text" });
    cells.forEach((c) => columns.push({ key: c < 0 ? "tot" : `c${c}`, label: c < 0 ? (A.cd ? "Total" : A.M.label) : valLabel(A.cd, A.cd.values[c]), type: T, width: 14 }));
    const rows = [];
    flat.forEach((r) => {
      if (r.t === "more") return;
      const o = {};
      r.path.forEach((p, i) => { o[`r${i}`] = valLabel(p.d, p.d.values[p.v]); });
      if (r.t === "other") o[`r${r.k - 1}`] = `Other ${plural(r.d)} (${r.members.length})`;
      else if (r.open) { o[`r${r.k}`] = "Subtotal"; o.__total = true; }
      cells.forEach((c) => { o[c < 0 ? "tot" : `c${c}`] = dval(A, r.b, c, show); });
      rows.push(o);
    });
    const g = { r0: "Grand total", __total: true };
    cells.forEach((c) => { g[c < 0 ? "tot" : `c${c}`] = dval(A, A.grand, c, show); });
    rows.push(g);
    return { columns, rows, T };
  }
  // one row per combination of the view's fields, with every measure of the subject area
  function dataTable(A) {
    const P = A.P, dims = A.rd.concat(A.cd ? [A.cd] : []), sizes = dims.map((d) => d.values.length);
    const total = sizes.reduce((a, b) => a * b, 1), ms = P.measures, nm = ms.length;
    const acc = new Float64Array(total * nm), cnt = new Uint32Array(total), idx = rowIndex(P, A.cfg.filters), n = idx ? idx.length : P.n;
    const cols = dims.map((d) => d.col), arrs = ms.map((m) => P.meas[m.id]);
    for (let q = 0; q < n; q++) {
      const i = idx ? idx[q] : q;
      let key = 0;
      for (let k = 0; k < cols.length; k++) key = key * sizes[k] + cols[k][i];
      cnt[key] += 1;
      for (let m = 0; m < nm; m++) acc[key * nm + m] += arrs[m][i];
    }
    const rows = [];
    for (let key = 0; key < total; key++) {
      if (!cnt[key]) continue;
      const o = {};
      let rest = key;
      // months go out as dates (the first of the month) so an Excel PivotTable sorts and groups them by time
      for (let k = dims.length - 1; k >= 0; k--) { const v = rest % sizes[k]; rest = (rest - v) / sizes[k]; o[`d${k}`] = dims[k].id === "month" ? `${dims[k].values[v]}-01` : valLabel(dims[k], dims[k].values[v]); }
      ms.forEach((m, j) => { o[m.id] = acc[key * nm + j]; });
      rows.push(o);
    }
    const columns = dims.map((d, k) => ({ key: `d${k}`, label: d.label, type: d.id === "month" ? "date" : "text" }))
      .concat(ms.map((m) => ({ key: m.id, label: m.label, type: m.fmt === "usd" ? "usd" : m.fmt === "int" ? "int" : "number" })));
    return { columns, rows };
  }
  function exportPivot() {
    const A = S.A;
    if (!A || !window.RCMXlsx) return;
    const pv = pivotTable(A), data = dataTable(A), name = viewName();
    const fname = fileName(`${name === "Custom view" ? pivotTitle(A) : name} - ${A.P.raw.label} - ${X.meta.as_of}`);
    const sheets = [{ name: "Pivot", title: headerLines(A, "pivot", pv.rows.length), columns: pv.columns, rows: pv.rows,
      notes: ["Subtotal rows and the grand total are in bold.",
        "Summaries only; patient identifiers appear only in the rows behind a number."] }];
    if (data.rows.length > CSV_LIMIT) {
      const text = `${csvBlock(headerLines(A, "data", data.rows.length))}\r\n\r\n${window.RCMXlsx.csv(data.columns, data.rows).replace(/^\ufeff/, "")}`;
      saveBlob(new Blob([`\ufeff${text}`], { type: "text/csv;charset=utf-8" }), `${fname} - data.csv`);
      sheets[0].notes.push(`The data behind the pivot has ${num(data.rows.length)} rows, more than a sheet here holds, so it is in a separate CSV file.`);
    } else {
      sheets.push({ name: "Data", title: headerLines(A, "data", data.rows.length), columns: data.columns, rows: data.rows });
    }
    window.RCMXlsx.download(`${fname}.xlsx`, sheets);
    setStatus(`Downloaded ${fname}.xlsx`);
  }
  async function copyPivot() {
    const A = S.A;
    if (!A) return;
    const pv = pivotTable(A), lines = headerLines(A, "pivot", pv.rows.length);
    const out = lines.concat([""], [pv.columns.map((c) => c.label).join("\t")],
      pv.rows.map((r) => pv.columns.map((c) => (c.type === "text" ? String(r[c.key] == null ? "" : r[c.key]) : pasteVal(c.type, r[c.key]))).join("\t")));
    const ok = await copyText(out.join("\n"));
    setStatus(ok ? `Copied ${num(pv.rows.length)} rows; paste them into Excel` : "The browser blocked the clipboard; use Download to Excel instead");
  }
  function rowsHeader(d, v, from, to) {
    const P = CUBES[d.cube], M = metric(P, d.measure), U = unitOf(P), phi = hasPhi(v.columns), chk = checkLine(d);
    const sortId = d.sample ? d.sample.sort : v.sort, col = v.columns.find((c) => c.id === sortId);
    const asc = (d.sample ? d.sample.dir : v.dir) === "asc", t = col ? col.type : "usd2";
    const dir = t === "text" ? (asc ? "A to Z" : "Z to A") : t === "date" ? (asc ? "earliest first" : "latest first") : asc ? "smallest first" : "largest first";
    return [
      `Rows behind ${d.short} · ${P.raw.label} · ${M.label}${d.value != null ? ` ${exactM(M.fmt, d.value)}` : ""}`,
      `Filters: ${filterText(P, d.filters, d.chips.map((c) => c.dim)) || "none"}${d.flag ? `; only the ${U.n} counted in ${M.label}` : ""}.`,
      `Each row is one ${d.sample ? "account from the sample that ships with the page" : U.one}. ${phi ? "Contains synthetic account numbers, patient names and service dates." : "No patient identifiers."}`,
      `Data as of ${asOf()} (${X.meta.system}). Run at ${runAt()}.`,
      `Rows: ${from === 1 && to === v.total ? `all ${num(v.total)}` : `${num(from)} to ${num(to)} of ${num(v.total)}`}${col ? `, sorted by ${col.label.toLowerCase()}, ${dir}` : ""}.`,
      d.sample ? "Totals check: this is a sample; open the app through its server to list and total every row." : `Totals check: ${chk ? `${chk.text}.` : `${num(v.total)} rows.`}`,
    ];
  }
  const xlType = (t) => (t === "id" ? "text" : t === "usd" ? "usd2" : t);
  const xlVal = (t, x) => (x == null ? null : t === "id" ? String(x) : x);
  function detailXlsx() {
    const d = S.detail;
    if (!d || !window.RCMXlsx) return;
    const v = detailView(d), from = v.total ? v.offset + 1 : 0, to = v.offset + v.rows.length;
    const columns = detailOrder(v.columns).map((i) => v.columns[i]).map((c) => ({ key: c.id, label: colLabel(c), type: xlType(c.type) }));
    const rows = v.rows.map((r) => { const o = {}; v.columns.forEach((c, i) => { o[c.id] = xlVal(c.type, r[i]); }); return o; });
    const tot = { __total: true };
    tot[columns[0].key] = `Total of these ${num(rows.length)} rows`;
    v.columns.forEach((c, i) => { if (c.type === "usd2" || c.type === "usd") tot[c.id] = v.rows.reduce((s, r) => s + (Number(r[i]) || 0), 0); });
    const fname = fileName(`Rows behind ${d.short} - ${CUBES[d.cube].raw.label} - ${X.meta.as_of}`);
    window.RCMXlsx.download(`${fname}.xlsx`, [{ name: "Rows", title: rowsHeader(d, v, from, to), columns, rows: rows.concat([tot]) }]);
    setStatus(`Downloaded ${fname}.xlsx`);
  }
  function csvBlock(lines) { return lines.map((l) => (/[",\r\n]/.test(l) ? `"${l.replace(/"/g, '""')}"` : l)).join("\r\n"); }
  function detailCsv(confirmed) {
    const d = S.detail;
    if (!d) return;
    const v = detailView(d);
    if (!confirmed && v.total > BIG_DOWNLOAD) { d.confirm = v.total > CSV_LIMIT ? "cap" : "big"; drawDetail(); return; }
    d.confirm = null;
    const fname = fileName(`Rows behind ${d.short} - ${CUBES[d.cube].raw.label} - ${X.meta.as_of}`);
    if (d.sample) {
      const all = v.all || [];
      const text = csvBlock(rowsHeader(d, Object.assign({}, v, { rows: all }), 1, all.length)) + "\r\n\r\n" + window.RCMXlsx.csv(sampleCols(d.cube), all).replace(/^\ufeff/, "");
      saveBlob(new Blob(["\ufeff" + text], { type: "text/csv;charset=utf-8" }), `${fname} (sample).csv`);
      drawDetail();
      setStatus(`Downloaded ${num(all.length)} sample rows`);
      return;
    }
    d.csvBusy = true;
    drawDetail();
    window.RCM_CHAT.exploreRows({ cube: d.cube, filters: d.filters, flag: d.flag || undefined, sort: d.sort || v.sort, dir: d.dir || v.dir, format: "csv" })
      .then((text) => {
        if (S.detail !== d) return;
        const n = Math.min(v.total, CSV_LIMIT);
        const head = csvBlock(rowsHeader(d, v, 1, n));
        saveBlob(new Blob(["\ufeff" + head + "\r\n\r\n" + String(text).replace(/^\ufeff/, "")], { type: "text/csv;charset=utf-8" }), `${fname}.csv`);
        setStatus(`Downloaded ${num(n)} rows as CSV`);
      })
      .catch((e) => { if (S.detail === d) d.error = (e && e.message) || "The server could not write the CSV."; })
      .finally(() => { if (S.detail === d) { d.csvBusy = false; drawDetail(); } });
  }
  function setStatus(msg) {
    const el = $(".xp-status");
    if (!el) return;
    el.textContent = msg;
    clearTimeout(statusTimer);
    statusTimer = setTimeout(() => { const e2 = $(".xp-status"); if (e2) e2.textContent = ""; }, 6000);
  }
  async function shareLink() {
    syncHash();
    const url = `${location.href.split("#")[0]}#ex-${stateCode()}`;
    const ok = await copyText(url);
    setStatus(ok ? "Link copied; it opens this view with its filters" : url);
  }
  function saveView(name) {
    const nm = String(name || "").trim().slice(0, 80);
    if (!nm) return false;
    const list = savedViews().filter((v) => v.name.toLowerCase() !== nm.toLowerCase());
    const id = `v${Date.now().toString(36)}`;
    const cfg = { cube: S.cfg.cube, rows: S.cfg.rows.slice(), cols: S.cfg.cols, measure: S.cfg.measure, filters: clone(S.cfg.filters), preset: S.cfg.preset };
    list.unshift({ id, name: nm, cfg, opts: viewOpts(), at: new Date().toISOString().slice(0, 10) });
    if (!storeViews(list)) { setStatus("This browser would not save the view"); return false; }
    S.base = { filters: clone(S.cfg.filters), saved: id };
    S.steps.forEach((s) => { if (s.type === "filter") s.base = true; });
    return true;
  }

  // ---------- chart under the pivot: bars of the top rows, or lines over months or quarters ----------
  function drawChart(A) {
    const host = $(".xp-chart");
    if (!host || !window.d3) return;
    const time = A.cd && TIME.has(A.cd.id) && A.colVis.length > 2;
    const P = A.P, M = A.M, d0 = A.rd[0];
    let title = "", sub = "", draw = null;
    if (time) {
      let rows = [];
      if (d0) {
        const kids = kidsOf(A, 1, 0).map((j) => ({ j, b: bagOf(A, 1, j) }));
        kids.sort((a, b) => (M.ratio ? b.b.td - a.b.td : Math.abs(b.b.tn) - Math.abs(a.b.tn)));
        rows = kids.slice(0, 6).map((x) => ({ label: valLabel(d0, d0.values[x.j % A.sizes[0]]), r: { t: "row", k: 1, j: x.j, d: d0, v: x.j % A.sizes[0], path: [{ d: d0, v: x.j % A.sizes[0] }], b: x.b } }));
      }
      const lastV = A.cd.values[A.colVis[A.colVis.length - 1]], part = partOf(A.cd, lastV);
      // A month the data covers only in part is left off the chart, so each line ends on a full month; the table keeps it.
      const dropLast = !!part && A.cd.id === "month" && A.colVis.length > 3, cols = dropLast ? A.colVis.slice(0, -1) : A.colVis;
      const series = rows.map((x) => ({ label: x.label, r: x.r, vals: cols.map((c) => bval(A, x.r.b, c)) }));
      if (!d0 || M.ratio) series.push({ label: d0 ? "All" : M.label, r: grandRow(A), vals: cols.map((c) => bval(A, A.grand, c)), all: true });
      if (!series.some((s) => s.vals.some((v) => v != null))) { host.hidden = true; host.innerHTML = ""; return; }
      title = d0 ? `${M.label} by ${lc(A.cd.label)} for the ${rows.length < 6 ? "" : "six "}largest ${plural(d0)}` : `${M.label} by ${lc(A.cd.label)}`;
      // the number in the title is the lead line's value in the last full period
      const nC = cols.length, kC = part && !dropLast && nC > 2 ? nC - 2 : nC - 1, lead = series[0], lv = lead ? lead.vals[kC] : null;
      if (lv != null) title += `: ${lead.all ? "" : `${lead.label} `}${fmtM(M.fmt, lv)} in ${valLabel(A.cd, A.cd.values[cols[kC]])}`;
      sub = `${M.ratio && series.length > 1 ? "The dashed line is the whole view. " : ""}${dropLast ? `${valLabel(A.cd, lastV)} ${part}, so it appears in the table and the chart ends with ${valLabel(A.cd, A.cd.values[cols[nC - 1]])}. ` : part ? `${valLabel(A.cd, lastV)} ${part}, so the last step is dotted. ` : ""}Hover for the values; click a point to list the rows behind it.`;
      draw = (el) => drawLines(el, A, series, cols);
    } else {
      let items = [];
      if (d0) {
        const kids = kidsOf(A, 1, 0).map((j) => ({ j, b: bagOf(A, 1, j) }));
        kids.sort((a, b) => (M.ratio ? b.b.td - a.b.td : Math.abs(b.b.tn) - Math.abs(a.b.tn)));
        items = kids.slice(0, 12).map((x) => {
          const v = x.j % A.sizes[0];
          return { label: valLabel(d0, d0.values[v]), val: bval(A, x.b, -1), r: { t: "row", k: 1, j: x.j, d: d0, v, path: [{ d: d0, v }], b: x.b }, c: -1 };
        }).filter((x) => x.val != null);
        if (M.ratio || !d0.ordinal) items.sort((a, b) => b.val - a.val);
        else items.sort((a, b) => a.r.v - b.r.v);
        const many = kidsOf(A, 1, 0).length > items.length;
        title = M.ratio ? `${M.label} for the ${many ? `${items.length} largest ` : ""}${plural(d0)}` : many ? `Top ${items.length} ${plural(d0)} by ${lc(M.label)}` : `${M.label} by ${lc(d0.label)}`;
      } else if (A.cd) {
        items = A.colVis.map((c) => ({ label: valLabel(A.cd, A.cd.values[c]), val: bval(A, A.grand, c), r: grandRow(A), c })).filter((x) => x.val != null);
        title = `${M.label} by ${lc(A.cd.label)}`;
      }
      if (items.length < 2) { host.hidden = true; host.innerHTML = ""; return; }
      const gv = bval(A, A.grand, -1);
      if (M.ratio) {
        // a rate has no single winner to colour; the title gives the range and the whole view is the ink reference line
        const lo = items.reduce((a, b) => (b.val < a.val ? b : a), items[0]), hi = items.reduce((a, b) => (b.val > a.val ? b : a), items[0]);
        title += `: ${lo.label} ${fmtM(M.fmt, lo.val)} to ${hi.label} ${fmtM(M.fmt, hi.val)}${gv != null ? `, whole view ${fmtM(M.fmt, gv)}` : ""}`;
      } else {
        const top = items.reduce((a, b) => (Math.abs(b.val) > Math.abs(a.val) ? b : a), items[0]);
        top.top = true;
        title += `: ${top.label} leads with ${fmtM(M.fmt, top.val)}${gv != null && A.rd[0] ? ` of ${fmtM(M.fmt, gv)}` : ""}`;
      }
      sub = `${M.ratio ? `The dashed line is the whole view, ${fmtM(M.fmt, bval(A, A.grand, -1))}. ` : ""}Click a bar to list the rows behind it.`;
      draw = (el) => drawBars(el, A, items);
    }
    host.hidden = false;
    host.innerHTML = `<div class="card-head"><div><div class="eyebrow">Fig 1 · ${esc(P.raw.label)}${Object.keys(A.cfg.filters).length ? `, ${esc(filterText(P, A.cfg.filters, filterIds()))}` : ""}</div>
      <h3 data-no-gloss>${esc(title)}</h3><p class="sub">${esc(sub)}</p></div></div><div class="chart xp-chart-c"></div>`;
    draw(host.querySelector(".xp-chart-c"));
    R().bindAsk(host.querySelector(".card-head"), {
      kind: "Figure", title, sub: `${P.raw.label} · ${M.label}`,
      context: `Chart under the Explore pivot: ${title}. ${unitText(P, M)} Filters: ${filterText(P, A.cfg.filters, filterIds()) || "none"}. Grand total ${exactM(M.fmt, bval(A, A.grand, -1))}. Data as of ${X.meta.as_of}.`,
      prompts: [`What stands out in ${lc(title)}?`, "Which of these should the team look at first, and why?", "How does this compare with the same period last year?"],
    });
  }
  function svgIn(el, w, h) {
    el.innerHTML = "";
    return d3.select(el).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h)
      .attr("font-size", 11).style("font-family", "var(--font)").style("overflow", "visible");
  }
  const clip = (s, n) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);
  function drawBars(el, A, items) {
    const M = A.M, w = Math.max(320, Math.floor(el.clientWidth || 700)), rowH = 30;
    const maxLab = d3.max(items, (d) => d.label.length) || 10, lw = Math.min(280, Math.max(96, 16 + maxLab * 7));
    const m = { t: M.ratio ? 20 : 4, r: 84, b: 6, l: lw }, h = m.t + m.b + rowH * items.length;
    const svg = svgIn(el, w, h);
    const lo = Math.min(0, d3.min(items, (d) => d.val)), hi = Math.max(0, d3.max(items, (d) => d.val));
    const x = d3.scaleLinear().domain([lo, hi || 1]).range([m.l, w - m.r]);
    const refG = svg.append("g");
    const g = svg.selectAll("g.xp-bar").data(items).join("g").attr("class", (d) => `xp-bar${d.top ? " is-top" : ""}`).attr("transform", (d, i) => `translate(0,${m.t + i * rowH})`)
      .attr("tabindex", 0).attr("role", "button").attr("aria-label", (d) => `${d.label}, ${fmtM(M.fmt, d.val)}. List the rows behind it.`);
    g.append("rect").attr("class", "xp-bar-hit").attr("x", 0).attr("y", 0).attr("width", w).attr("height", rowH);
    g.append("text").attr("class", "xp-bar-l").attr("x", m.l - 8).attr("y", rowH / 2 + 4.5).attr("text-anchor", "end").text((d) => clip(d.label, Math.floor((lw - 16) / 7)));
    g.append("rect").attr("class", "xp-bar-r").attr("x", (d) => Math.min(x(0), x(d.val))).attr("y", 7).attr("height", rowH - 14).attr("rx", 1)
      .attr("width", (d) => Math.max(1, Math.abs(x(d.val) - x(0))));
    // a value that would sit on the whole-view line moves just past it
    const refV = M.ratio ? bval(A, A.grand, -1) : null, vx = (d) => {
      const e = x(d.val);
      if (d.val < 0) return e - 6;
      if (refV == null) return e + 6;
      const rx = x(refV);
      return e < rx + 2 && rx - e < 48 ? rx + 6 : e + 6;
    };
    g.append("text").attr("class", "xp-bar-v").attr("x", vx).attr("y", rowH / 2 + 4.5)
      .attr("text-anchor", (d) => (d.val >= 0 ? "start" : "end")).text((d) => fmtM(M.fmt, d.val));
    svg.append("line").attr("x1", x(0)).attr("x2", x(0)).attr("y1", m.t).attr("y2", h - m.b).attr("class", "xp-axis0");
    if (M.ratio) {
      const ref = bval(A, A.grand, -1);
      if (ref != null) {
        refG.append("line").attr("class", "xp-ref").attr("x1", x(ref)).attr("x2", x(ref)).attr("y1", m.t - 4).attr("y2", h - m.b);
        svg.append("text").attr("class", "xp-ref-l").attr("x", x(ref)).attr("y", m.t - 8).attr("text-anchor", "middle").text(`Whole view ${fmtM(M.fmt, ref)}`);
      }
    }
    g.on("mousemove", (ev, d) => R().showTip(ev, tipHtml(A, d.r, d.c))).on("mouseleave", () => R().hideTip())
      .on("click", (ev, d) => { R().hideTip(); openDetail(A, d.r, d.c); })
      .on("keydown", (ev, d) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); openDetail(A, d.r, d.c); } });
  }
  function drawLines(el, A, series, cols) {
    const M = A.M, w = Math.max(360, Math.floor(el.clientWidth || 700)), h = 250;
    const lastOf = (s) => { let k = s.vals.length - 1; while (k >= 0 && s.vals[k] == null) k -= 1; return k; };
    const labN = w >= 860 ? 42 : 26;
    const labTxt = (s) => { const k = lastOf(s); return `${clip(s.label, labN)} ${k >= 0 ? fmtM(M.fmt, s.vals[k]) : ""}`; };
    const maxLab = d3.max(series, (s) => labTxt(s).length) || 6;
    const m = { t: 12, r: Math.min(w >= 860 ? 310 : 250, 20 + maxLab * 6.9), b: 30, l: 66 };
    const svg = svgIn(el, w, h), xs = cols.map((c) => A.cd.values[c]);
    const x = d3.scalePoint().domain(xs).range([m.l, w - m.r]);
    const vals = series.flatMap((s) => s.vals.filter((v) => v != null));
    let lo = d3.min(vals), hi = d3.max(vals);
    if (!M.ratio) { lo = Math.min(0, lo); hi = Math.max(0, hi); }
    if (hi === lo) hi = lo + 1;
    const y = d3.scaleLinear().domain([lo, hi]).nice(4).range([h - m.b, m.t]);
    const ticks = y.ticks(4);
    svg.append("g").selectAll("line").data(ticks).join("line").attr("class", "xp-grid").attr("x1", m.l).attr("x2", w - m.r).attr("y1", (d) => y(d)).attr("y2", (d) => y(d));
    svg.append("g").selectAll("text").data(ticks).join("text").attr("class", "xp-tick").attr("x", m.l - 8).attr("y", (d) => y(d) + 4).attr("text-anchor", "end").text((d) => fmtM(M.fmt, d));
    const every = Math.max(1, Math.ceil(xs.length / Math.max(2, Math.floor((w - m.l - m.r) / 64))));
    svg.append("g").selectAll("text").data(xs.filter((_, i) => (i % every === 0 && xs.length - 1 - i >= Math.ceil(every * 0.6)) || i === xs.length - 1)).join("text").attr("class", "xp-tick")
      .attr("x", (d) => x(d)).attr("y", h - m.b + 18).attr("text-anchor", "middle").text((d) => (A.cd.id === "month" ? R().monthLabel(`${d}-01`) : d));
    const line = d3.line().defined((v) => v != null).x((v, i) => x(xs[i])).y((v) => y(v)).curve(d3.curveMonotoneX);
    // a period the data covers only in part (the month of the as-of date) is drawn dotted
    const n = xs.length, partLast = n > 2 && !!partOf(A.cd, xs[n - 1]);
    const one = series.length === 1;
    const cls = (s, i) => `xp-ln${s.all && !one ? " is-all" : i === 0 ? " is-top" : ""}`;
    const paths = svg.append("g").selectAll("path").data(series).join("path")
      .attr("class", cls).attr("d", (s) => line(partLast ? s.vals.map((v, i) => (i === n - 1 ? null : v)) : s.vals));
    const tails = svg.append("g").selectAll("path").data(partLast ? series : []).join("path")
      .attr("class", (s, i) => `${cls(s, i)} is-part`).attr("d", (s) => (s.vals[n - 2] != null && s.vals[n - 1] != null ? line(s.vals.map((v, i) => (i >= n - 2 ? v : null))) : null));
    // labels at the end of each line, pushed apart so they do not overlap
    const ends = series.map((s, i) => {
      const k = lastOf(s);
      return { i, s, y: k >= 0 ? y(s.vals[k]) : null, x: k >= 0 ? x(xs[k]) : null };
    }).filter((e) => e.y != null).sort((a, b) => a.y - b.y);
    for (let k = 1; k < ends.length; k++) if (ends[k].y - ends[k - 1].y < 16) ends[k].y = ends[k - 1].y + 16;
    const over = ends.length ? ends[ends.length - 1].y - (h - m.b) : 0;
    if (over > 0) ends.forEach((e) => { e.y -= over; });
    const labs = svg.append("g").selectAll("text").data(ends).join("text").attr("class", (e) => `xp-lnl${e.s.all && !one ? " is-all" : e.i === 0 ? " is-top" : ""}`)
      .attr("x", w - m.r + 8).attr("y", (e) => e.y + 4).text((e) => labTxt(e.s));
    const guide = svg.append("line").attr("class", "xp-guide").attr("y1", m.t).attr("y2", h - m.b).style("opacity", 0);
    const dot = svg.append("circle").attr("class", "xp-dot").attr("r", 3.5).style("opacity", 0);
    let hot = null;
    const pick = (ev) => {
      const [mx, my] = d3.pointer(ev, svg.node());
      let ci = 0, best = Infinity;
      xs.forEach((v, i) => { const dd = Math.abs(x(v) - mx); if (dd < best) { best = dd; ci = i; } });
      let si = 0, bd = Infinity;
      series.forEach((s, i) => { const v = s.vals[ci]; if (v == null) return; const dd = Math.abs(y(v) - my); if (dd < bd) { bd = dd; si = i; } });
      return { ci, si };
    };
    svg.append("rect").attr("class", "xp-hit").attr("x", m.l - 10).attr("y", m.t).attr("width", w - m.l - m.r + 20).attr("height", h - m.t - m.b)
      .on("mousemove", (ev) => {
        const p = pick(ev), s = series[p.si], v = s.vals[p.ci];
        hot = p;
        guide.attr("x1", x(xs[p.ci])).attr("x2", x(xs[p.ci])).style("opacity", 1);
        dot.attr("cx", x(xs[p.ci])).attr("cy", v == null ? -10 : y(v)).style("opacity", v == null ? 0 : 1);
        paths.classed("is-hot", (_, i) => i === p.si);
        tails.classed("is-hot", (_, i) => i === p.si);
        labs.classed("is-hot", (e) => e.i === p.si);
        R().showTip(ev, tipHtml(A, s.r, cols[p.ci]));
      })
      .on("mouseleave", () => { hot = null; guide.style("opacity", 0); dot.style("opacity", 0); paths.classed("is-hot", false); tails.classed("is-hot", false); labs.classed("is-hot", false); R().hideTip(); })
      .on("click", () => { if (!hot) return; R().hideTip(); openDetail(A, series[hot.si].r, cols[hot.ci]); });
  }

  // ---------- interaction ----------
  function update() {
    drawSide();
    drawBuilder();
    drawPicker();
    drawTrail();
    drawPivot();
    drawDetail();
    syncHash();
  }
  function setRows(rows, cols) {
    const colsChanged = cols !== undefined && cols !== S.cfg.cols;
    S.cfg.rows = rows;
    if (cols !== undefined) S.cfg.cols = cols;
    layoutChanged(colsChanged);
    update();
  }
  function pickDim(id) {
    const p = S.ui.pick, c = S.cfg;
    if (!p) return;
    if (p.type === "filter") {
      S.ui.pick = null;
      S.ui.edit = id;
      S.ui.q = "";
      S.ui.tot = null;
      const d = curP().dim[id];
      S.ui.sel = new Set(c.filters[id] || d.values);
      drawPicker();
      drawTrail();
      const q = $("[data-a=f-q]");
      if (q) q.focus();
      return;
    }
    S.ui.pick = null;
    const rows = c.rows.slice();
    if (p.type === "rows") { rows.push(id); setRows(rows, c.cols === id ? null : undefined); return; }
    if (p.type === "cols") { setRows(rows.filter((r) => r !== id), id); return; }
    if (p.type === "replace") {
      if (p.slot === "c") { setRows(rows.filter((r) => r !== id), id); return; }
      rows[+p.slot.slice(1)] = id;
      setRows(rows, c.cols === id ? null : undefined);
    }
  }
  function nodeLabel(r) { return r.path.map((p) => shortVal(p.d, p.d.values[p.v])).join(" › "); }
  function toggleRow(r) {
    if (!r || r.t !== "row" || r.leaf) return;
    if (r.open) collapseKey(r.key); else expandKey(r.key, nodeLabel(r));
    S.focus = { key: r.key, c: "lab" };
    drawPivot();
    drawTrail();
    drawDetail();
  }
  function keepRow(r) {
    if (!r || r.t !== "row") return;
    r.path.forEach((p) => setFilter(p.d.id, [p.d.values[p.v]]));
    if (!r.leaf) S.expanded.add(r.key);
    closeDetail();
    S.focus = { key: r.key, c: "lab" };
    update();
  }
  function setSort(v) {
    let by = "col", c = 0;
    if (v === "label" || v === "total") by = v; else c = +String(v).slice(1);
    const cur = S.sort, first = by === "label" ? 1 : -1;
    if (cur && cur.by === by && (by !== "col" || cur.c === c)) S.sort = cur.dir === first ? { by, c, dir: -first } : null;
    else S.sort = { by, c, dir: first };
    drawPivot();
    syncHash();
  }
  function onClick(ev) {
    const app = document.getElementById("exApp");
    const td = ev.target.closest(".xp-table td.xp-c");
    if (td && app.contains(td) && !ev.target.closest("[data-a]")) {
      if (td.classList.contains("xp-e")) return;
      const r = rowOf(td.parentElement);
      if (r) { S.focus = { key: r.key, c: td.dataset.c }; R().hideTip(); openDetail(S.A, r, +td.dataset.c); }
      return;
    }
    const t = ev.target.closest("[data-a]");
    if (!t || !app.contains(t) || t.tagName === "SELECT" || t.tagName === "INPUT") return;
    const a = t.dataset.a, v = t.dataset.v, c = S.cfg;
    switch (a) {
      case "cube": applyCfg(normalize({ cube: v })); update(); break;
      case "preset": applyCfg(normalize({ preset: v })); update(); break;
      case "saved": { const sv = savedViews().find((x) => x.id === v); if (sv) { applyCfg(normalize(sv.cfg), { saved: sv.id, opts: sv.opts }); update(); } break; }
      case "saved-x": storeViews(savedViews().filter((x) => x.id !== v)); if (S.base.saved === v) S.base.saved = null; drawSide(); drawTrail(); break;
      case "add": S.ui.edit = null; S.ui.pick = S.ui.pick && S.ui.pick.type === v ? null : { type: v }; drawBuilder(); drawPicker(); drawTrail(); break;
      case "replace": S.ui.edit = null; S.ui.pick = { type: "replace", slot: v }; drawPicker(); break;
      case "pick": pickDim(v); break;
      case "pick-close": S.ui.pick = null; drawPicker(); drawBuilder(); drawTrail(); break;
      case "rm-row": setRows(c.rows.filter((_, i) => i !== +v)); break;
      case "swap": { const rows = c.rows.slice(), i = +v; [rows[i], rows[i + 1]] = [rows[i + 1], rows[i]]; setRows(rows); break; }
      case "rm-col": setRows(c.rows.slice(), null); break;
      case "col-swap": { const rows = c.rows.slice(), last = rows[rows.length - 1]; rows[rows.length - 1] = c.cols; setRows(rows, last); break; }
      case "show": if (!t.disabled) { S.show = v; drawPivot(); syncHash(); } break;
      case "top": S.topN = +v || 0; drawPivot(); syncHash(); break;
      case "heat": S.heat = !S.heat; drawPivot(); syncHash(); break;
      case "expand-all": expandAll(S.A); drawPivot(); drawTrail(); break;
      case "collapse-all": collapseAll(); drawPivot(); drawTrail(); break;
      case "sort": setSort(v); break;
      case "tog": toggleRow(S.flat[+v]); break;
      case "keep": keepRow(S.flat[+v]); break;
      case "lab": { const r = v === "g" ? grandRow(S.A) : S.flat[+v]; if (r) { S.focus = { key: r.key, c: "lab" }; openDetail(S.A, r, -1); } break; }
      case "more": { const r = S.flat[+v]; if (r) { S.more[`${r.pk}|${r.k}`] = r.cap + (CAPS[r.k - 1] || 25); drawPivot(); } break; }
      case "back": if (S.steps.length) { removeStep(S.steps[S.steps.length - 1]); update(); } break;
      case "root": resetView(); update(); break;
      case "step": backTo(+v); update(); break;
      case "step-x": removeStep(S.steps[+v]); update(); break;
      case "detail-go": { const el = $(".xp-detail"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); break; }
      case "f-all": S.ui.sel = new Set(curP().dim[S.ui.edit].values); drawVals(); break;
      case "f-none": S.ui.sel = new Set(); drawVals(); break;
      case "f-only": S.ui.sel = new Set([v]); drawVals(); break;
      case "f-apply": if (S.ui.sel.size) { setFilter(S.ui.edit, Array.from(S.ui.sel)); closeDetail(); S.ui.edit = null; update(); } break;
      case "f-cancel": S.ui.edit = null; drawPicker(); drawTrail(); break;
      case "xlsx": exportPivot(); break;
      case "copy": copyPivot(); break;
      case "share": shareLink(); break;
      case "save": S.ui.save = true; S.ui.saveName = viewName() === "Custom view" ? pivotTitle(S.A) : `${viewName()} (copy)`; drawHead(S.A); { const i = $("[data-a=save-name]"); if (i) { i.focus(); i.select(); } } break;
      case "save-ok": { const i = $("[data-a=save-name]"); if (i && saveView(i.value)) { S.ui.save = false; drawSide(); drawTrail(); drawHead(S.A); setStatus(`Saved “${i.value.trim()}” in this browser`); } break; }
      case "save-cancel": S.ui.save = false; drawHead(S.A); break;
      case "d-close": closeDetail(); drawDetail(); drawTrail(); break;
      case "d-cancel": if (S.detail) { detailSeq += 1; stopTicker(); Object.assign(S.detail, { loading: false, cancelled: true }); drawDetail(); } break;
      case "d-retry": loadDetail(); break;
      case "d-prev": if (S.detail) { S.detail.offset = Math.max(0, S.detail.offset - PAGE); if (S.detail.sample) drawDetail(); else loadDetail(); } break;
      case "d-next": if (S.detail) { S.detail.offset += PAGE; if (S.detail.sample) drawDetail(); else loadDetail(); } break;
      case "d-sort": detailSort(v); break;
      case "d-row": openAccount(+v); break;
      case "d-xlsx": detailXlsx(); break;
      case "d-csv": detailCsv(false); break;
      case "d-csv-go": detailCsv(true); break;
      case "d-csv-no": if (S.detail) { S.detail.confirm = null; drawDetail(); } break;
      default: break;
    }
  }
  function onChange(ev) {
    const t = ev.target;
    if (t.dataset.a === "measure") {
      S.cfg.measure = t.value;
      closeDetail();
      if (metric(curP(), t.value).ratio) S.show = "value";
      update();
      const sel = $("#xpMeasure");
      if (sel) sel.focus();
    } else if (t.dataset.a === "f-chk") {
      if (t.checked) S.ui.sel.add(t.dataset.v); else S.ui.sel.delete(t.dataset.v);
      editCount();
    }
  }
  function onInput(ev) {
    if (ev.target.dataset.a === "f-q") { S.ui.q = ev.target.value; drawVals(); }
  }
  function onKey(ev) {
    const t = ev.target;
    if (t.dataset && t.dataset.a === "save-name") {
      if (ev.key === "Enter") { ev.preventDefault(); const b = $("[data-a=save-ok]"); if (b) b.click(); }
      if (ev.key === "Escape") { S.ui.save = false; drawHead(S.A); }
      return;
    }
    if (ev.key === "Escape" && (S.ui.pick || S.ui.edit) && t.closest(".xp-picker")) { S.ui.pick = null; S.ui.edit = null; drawPicker(); drawBuilder(); drawTrail(); return; }
    if (t.matches && t.matches("tr[data-a=d-row]") && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); openAccount(+t.dataset.v); return; }
    const cell = t.closest && t.closest(".xp-table th.xp-lab, .xp-table td.xp-c");
    if (!cell || !cell.closest("tbody, tfoot")) return;
    if (t.tagName === "BUTTON" && (ev.key === "Enter" || ev.key === " ")) return;
    const table = cell.closest("table"), tr = cell.parentElement, ci = Array.prototype.indexOf.call(tr.cells, cell);
    const r = rowOf(tr);
    const at = (row, i) => (row && row.cells[Math.min(i, row.cells.length - 1)]) || null;
    const go = (to) => { if (!to) return; ev.preventDefault(); table.querySelectorAll("[tabindex='0']").forEach((x) => { x.tabIndex = -1; }); to.tabIndex = 0; to.focus(); };
    const step = (dir) => {
      ev.preventDefault();
      const flat = S.flat, isG = tr.dataset.i === "g";
      let i = isG ? flat.length : +tr.dataset.i;
      do { i += dir; } while (i >= 0 && i < flat.length && flat[i].t === "more");
      if (i >= flat.length) { if (!isG) go(at(table.querySelector("tfoot tr[data-i]"), ci)); return; }
      if (i >= 0) focusFlat(i, ci);
    };
    switch (ev.key) {
      case "ArrowDown": step(1); break;
      case "ArrowUp": step(-1); break;
      case "ArrowRight": if (ci === 0 && r && r.t === "row" && !r.leaf && !r.open) { ev.preventDefault(); toggleRow(r); } else go(at(tr, ci + 1)); break;
      case "ArrowLeft": if (ci === 0 && r && r.t === "row" && r.open) { ev.preventDefault(); toggleRow(r); } else if (ci > 0) go(at(tr, ci - 1)); break;
      case "Home": go(at(tr, 0)); break;
      case "End": go(at(tr, tr.cells.length - 1)); break;
      case "Enter": case " ":
        ev.preventDefault();
        if (!r) break;
        S.focus = { key: r.key, c: ci === 0 ? "lab" : cell.dataset.c };
        if (ci === 0) openDetail(S.A, r, -1); else if (!cell.classList.contains("xp-e")) openDetail(S.A, r, +cell.dataset.c);
        break;
      case "k": case "K": if (ci === 0 && r && r.t === "row") { ev.preventDefault(); keepRow(r); } break;
      default: break;
    }
  }
  function onFocusIn(ev) {
    const cell = ev.target.closest && ev.target.closest(".xp-table th.xp-lab, .xp-table td.xp-c");
    if (!cell || !cell.closest("tbody, tfoot")) return;
    const tr = cell.parentElement;
    if (tr.dataset.key) S.focus = { key: tr.dataset.key, c: cell.tagName === "TH" ? "lab" : cell.dataset.c };
  }
  let tipCell = null;
  function onOver(ev) {
    const cell = ev.target.closest && ev.target.closest(".xp-table td.xp-c:not(.xp-e)");
    if (!cell) { if (tipCell) { tipCell = null; R().hideTip(); } return; }
    const r = rowOf(cell.parentElement);
    if (!r || !S.A) return;
    if (cell !== tipCell) { tipCell = cell; R().showTip(ev, tipHtml(S.A, r, +cell.dataset.c)); } else R().moveTip(ev);
  }
  function bind(app) {
    if (app.dataset.xpBound) return;
    app.dataset.xpBound = "1";
    app.addEventListener("click", onClick);
    app.addEventListener("change", onChange);
    app.addEventListener("input", onInput);
    app.addEventListener("keydown", onKey);
    app.addEventListener("focusin", onFocusIn);
    app.addEventListener("mousemove", onOver);
    app.addEventListener("mouseleave", () => { tipCell = null; R().hideTip(); });
    app.addEventListener("scroll", (ev) => {
      if (ev.target.classList && ev.target.classList.contains("xp-scroll")) {
        S.scroll = { top: ev.target.scrollTop, left: ev.target.scrollLeft };
        if (tipCell) { tipCell = null; R().hideTip(); }
        onPivotScroll();
      }
    }, true);
  }

  // ---------- render, links and the public API ----------
  function ensure() { return X ? Promise.resolve(X) : R().loadExplore().then((x) => { X = x; return x; }); }
  function takePending() {
    if (!pending || !X) return false;
    const p = pending;
    pending = null;
    applyCfg(normalize(p.cfg || {}), { opts: p.opts });
    return true;
  }
  function render() {
    const app = document.getElementById("exApp");
    if (!app || !window.d3) return;
    bind(app);
    if (!X) {
      hero();
      if (!app.querySelector(".xp-loading")) app.innerHTML = '<p class="xp-loading" role="status">Loading the subject areas, about 5 MB the first time.</p>';
      ensure().then(() => { if (R().STATE.view === VIEW) render(); else hero(); })
        .catch((e) => { app.innerHTML = `<p class="xp-loading">${esc((e && e.message) || "The Explore data could not be loaded.")}</p>`; });
      return;
    }
    takePending();
    if (!S.cfg) {
      const p = location.hash.startsWith("#ex-") ? parseCode(location.hash.slice(4)) : null;
      applyCfg(normalize(p ? p.cfg : { preset: "atb" }), { opts: p && p.opts });
    }
    hero();
    const keep = Object.assign({}, S.scroll);
    app.innerHTML = shell();
    R().bindInfoToggles(app);
    update();
    const sc = $(".xp-scroll");
    if (sc) { sc.scrollTop = keep.top; sc.scrollLeft = keep.left; }
  }
  window.addEventListener("hashchange", () => {
    const h = location.hash;
    if (!h.startsWith("#ex-")) return;
    if (X && S.cfg && h.slice(4) === stateCode()) return;
    const p = parseCode(h.slice(4));
    if (!p) return;
    pending = p;
    if (X && $(".xp")) { takePending(); update(); }
  });
  // the known fields of a configuration from other code, with their types checked; unknown fields and dimensions are
  // left for normalize() to drop once the cubes are loaded, so new dimensions need no change here
  function cleanCfg(config) {
    const c = config && typeof config === "object" ? config : {}, out = {};
    if (c.cube) out.cube = String(c.cube);
    if (c.rows !== undefined && c.rows !== null) out.rows = (Array.isArray(c.rows) ? c.rows : [c.rows]).filter((r) => r != null && r !== "").map(String);
    if (c.cols !== undefined) out.cols = c.cols ? String(c.cols) : null;
    if (c.measure) out.measure = String(c.measure);
    if (c.filters && typeof c.filters === "object") {
      out.filters = {};
      Object.keys(c.filters).forEach((k) => { const v = c.filters[k]; if (v != null) out.filters[k] = (Array.isArray(v) ? v : [v]).map(String); });
    }
    if (c.preset) out.preset = String(c.preset);
    if (c.title) out.title = String(c.title).slice(0, 120);
    return out;
  }
  // RCMExplore.href(config): the "#ex-..." hash that opens config, encoded the same way as the Share link button.
  function href(config) { return `#ex-${codeOf(cleanCfg(config))}`; }
  function open(config) {
    const c = cleanCfg(config), opts = (config && config.opts) || null;
    pending = { cfg: c, opts };
    const h = `#ex-${codeOf(c, opts)}`;
    if (location.hash !== h) location.hash = h;
    else if (R().STATE.view !== VIEW) R().showView(VIEW, h.slice(1));
    ensure().then(() => {
      if (!pending) return;
      if ($(".xp")) { takePending(); update(); } else if (R().STATE.view === VIEW) render();
    });
    requestAnimationFrame(() => window.scrollTo({ top: 0, behavior: "instant" }));
  }

  // a compact pivot for Copilot answers: top 8 rows by the measure, totals, and the column field when it has 6 values or fewer
  function renderMini(el, config) {
    if (!el) return;
    el.classList.add("xp-mini");
    el.innerHTML = '<p class="xp-mini-wait">Loading the data</p>';
    ensure().then(() => miniDraw(el, config || {})).catch((e) => { el.innerHTML = `<p class="xp-mini-wait">${esc((e && e.message) || "The data could not be loaded.")}</p>`; });
  }
  function miniDraw(el, config) {
    const cfg = normalize(config), P = cube(cfg.cube), row = cfg.rows[0] || null;
    let A = compute(P, { rows: row ? [row] : [], cols: cfg.cols, measure: cfg.measure, filters: cfg.filters });
    if (A.cd && A.colVis.length > 6) A = compute(P, { rows: row ? [row] : [], cols: null, measure: cfg.measure, filters: cfg.filters });
    const M = A.M, U = unitOf(P), cells = A.cd ? A.colVis.concat([-1]) : [-1];
    const d0 = A.rd[0];
    let kids = d0 ? kidsOf(A, 1, 0) : [];
    kids.sort((a, b) => { const x = bagOf(A, 1, a), y = bagOf(A, 1, b); return M.ratio ? y.td - x.td : Math.abs(y.tn) - Math.abs(x.tn); });
    const top = kids.slice(0, 8), rest = kids.slice(8);
    if (M.ratio) top.sort((a, b) => (bval(A, bagOf(A, 1, b), -1) || 0) - (bval(A, bagOf(A, 1, a), -1) || 0));
    const td = (b) => cells.map((c) => `<td class="num${c < 0 && A.cd ? " xp-mini-tc" : ""}">${esc(fmtM(M.fmt, bval(A, b, c)))}</td>`).join("");
    const body = top.map((j) => `<tr><th scope="row">${esc(valLabel(d0, d0.values[j % A.sizes[0]]))}</th>${td(bagOf(A, 1, j))}</tr>`).join("") +
      (rest.length ? `<tr class="xp-mini-other"><th scope="row">Other ${esc(plural(d0))} (${num(rest.length)})</th>${td(sumBags(A, rest.map((j) => bagOf(A, 1, j))))}</tr>` : "");
    const head = `<tr><th scope="col">${esc(d0 ? d0.label : "")}</th>${cells.map((c) => `<th scope="col" class="num">${esc(c < 0 ? (A.cd ? "Total" : M.label) : valLabel(A.cd, A.cd.values[c]))}</th>`).join("")}</tr>`;
    const fl = filterText(P, cfg.filters, Object.keys(cfg.filters));
    const title = cfg.title || (row ? `${M.label} by ${lc(d0.label)}${A.cd ? ` and ${lc(A.cd.label)}` : ""}` : M.label);
    el.innerHTML = `<div class="xp-mini-head"><div class="xp-mini-t">${esc(title)}</div>
        <div class="xp-mini-s">${esc(P.raw.label)}${fl ? ` · ${esc(fl)}` : ""} · data as of ${esc(asOf())}</div></div>
      <div class="xp-mini-wrap" data-no-gloss><table class="xp-mini-table"><thead>${head}</thead><tbody>${body}</tbody>
        <tfoot><tr><th scope="row">Total</th>${td(A.grand)}</tr></tfoot></table></div>
      <div class="xp-mini-foot"><button type="button" class="btn" data-mini-open>Open in Explore</button>
        <span>${A.hasU ? `${num(A.grand.tu)} ${esc(U.n)}` : esc(unitText(P, M).split(". ")[0])}${cfg.rows.length > 1 || (cfg.cols && !A.cd) ? ". The full view has more detail." : ""}</span></div>`;
    el.querySelector("[data-mini-open]").addEventListener("click", () => open(config));
    R().bindAsk(el.querySelector(".xp-mini-head"), {
      kind: "Pivot", title, sub: `${P.raw.label} · ${M.label} ${fmtM(M.fmt, bval(A, A.grand, -1))}`,
      context: `Explore pivot ${title} in ${P.raw.label}. ${unitText(P, M)} Filters: ${fl || "none"}. Grand total ${exactM(M.fmt, bval(A, A.grand, -1))}. Top rows: ${top.map((j) => `${d0.values[j % A.sizes[0]]} ${exactM(M.fmt, bval(A, bagOf(A, 1, j), -1))}`).join("; ")}.`,
      prompts: ["What stands out in this table?", "Which row should the team look at first, and why?", "Break the largest row down one level further."],
    });
  }

  window.RCMExplore = { open, renderMini, href };
  R().onRender(VIEW, render);
})();
