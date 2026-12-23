/* Reports: the revenue cycle's standard paginated reports, computed from the same Explore cubes (RCM.loadExplore) and
   dashboard data (RCM_DATA) as the other tabs, so every total ties to the dashboard.

   Each report builds a document: numbered sections of headings, key figures, tables, charts and notes. The layout
   engine renders every block and table row once in a hidden US Letter sheet, measures it, and places the pieces on
   pages: column headings and open group headings repeat on each page, subtotals stay with the rows above them, a group
   heading never ends a page, and groups start a new page where the report calls for it (a page per financial class in
   the aged trial balance, a page per payer in the denials report). The same document writes the Excel workbook (a
   sheet per section, a sheet per paged group and a flat Data sheet). Numbers open Explore with the matching filters;
   account listings come from the server (RCM_CHAT.exploreRows) or, opened from a file, from the sample accounts.

   Public: window.RCMReports = { open(reportId, params), list(), card(el, reportId, params) }. */
(function () {
  "use strict";
  const R = () => window.RCM;
  const VIEW = "reports";
  const SUBS_KEY = "rcm-report-subs";
  const SIZE = { tall: [816, 1056], wide: [1056, 816] }; // US Letter at 96 CSS pixels per inch, upright or turned sideways
  const LIST_N = 200;
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MONL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

  const AUD = [
    { id: "fin", label: "Finance and month-end close", who: "Controller, revenue accounting and the CFO's office" },
    { id: "bo", label: "Business office and denials", who: "Billing, follow-up and denials managers" },
    { id: "him", label: "HIM, coding and CDI", who: "HIM director, coding and CDI managers" },
    { id: "pa", label: "Patient access", who: "Scheduling, registration and authorization teams" },
    { id: "mc", label: "Managed care", who: "Payer contracting and payer relations" },
    { id: "pfs", label: "Patient financial services", who: "Self-pay, financial counseling and refunds" },
    { id: "lead", label: "Leadership", who: "CFO, VP revenue cycle and the finance committee" },
  ];
  const CADENCES = ["Daily", "Weekly", "Monthly", "Quarterly"];
  const FC_ORDER = ["Medicare", "Medicare Advantage", "Medicaid", "Managed Medicaid", "Commercial", "Workers' comp", "Self-pay"];
  const STATUS_GROUPS = [
    ["Not yet billed", ["Charges not yet posted", "No charges posted", "Unbilled (DNFB)"]],
    ["With the payer", ["Billed, awaiting payer", "Secondary pending", "Denied, in rework or appeal", "Paid, underpayment open"]],
    ["With the patient", ["Self-pay, first statement pending", "Patient share, statement pending", "Patient balance", "Payment plan"]],
    ["Credit balances", ["Credit balance"]],
  ];
  const DENIAL_QUEUES = ["Denials - Eligibility and registration", "Denials - Authorization", "Denials - Clinical (medical necessity and level of care)", "Denials - Coding and technical"];
  const AUTH_QUEUE = "PA - Authorization needed for scheduled services";
  const FRONT_OWNERS = ["Patient Access", "Patient Access (authorization)", "Patient Access (financial clearance)"];
  const WO_FLOWS = ["Bad debt", "Charity care", "Denial write-off", "Underpayment write-off", "Small balance write-off"];
  const CASH_TYPES = [
    ["", "All cash", null],
    ["ins", "Insurance payments", ["Insurance payment", "Secondary payment"]],
    ["pat", "Patient payments", ["Patient payment", "Point-of-service collection"]],
    ["rec", "Denial and underpayment recoveries", ["Denial recovery", "Underpayment recovery"]],
    ["ref", "Refunds", ["Refund"]],
  ];

  // Module state survives re-renders (theme, role and width changes).
  const S = {
    mode: "library", rid: null, params: {}, aud: "", cad: "",
    built: null, token: 0, listings: new Map(), subOpen: false, subsListOpen: false, err: null, lastScroll: null,
  };
  let X = null; // data context, built once the cubes have loaded

  // --- formatting ---------------------------------------------------------------------------------------------------
  const esc = (s) => R().esc(s);
  const isNum = (v) => typeof v === "number" && isFinite(v);
  const grp = (v, d) => Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 });
  const num = (v, d) => (isNum(v) ? Number(v).toLocaleString("en-US", { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }) : "—");
  const pct = (v, d) => (isNum(v) ? `${(v * 100).toFixed(d == null ? 1 : d)}%` : "—");
  const ratio = (a, b) => (b ? a / b : null);
  const sumBy = (arr, f) => (arr || []).reduce((s, x) => s + (Number(f(x)) || 0), 0);
  const cap = (s) => String(s || "").charAt(0).toUpperCase() + String(s || "").slice(1);
  const lcFirst = (s) => (/^[A-Z][a-z]/.test(String(s || "")) ? String(s).charAt(0).toLowerCase() + String(s).slice(1) : String(s || ""));
  const subLc = (n) => `Total ${lcFirst(n.label)}`;
  const listJoin = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a[a.length - 1]}`);
  // $540.0M, $1.662B, $590.5K, $512
  function money(v) {
    if (!isNum(v)) return "—";
    const a = Math.abs(v), s = v < 0 ? "−" : "";
    if (a >= 1e9) return `${s}$${(a / 1e9).toFixed(3)}B`;
    if (a >= 1e6) return `${s}$${(a / 1e6).toFixed(1)}M`;
    if (a >= 1e4) return `${s}$${(a / 1e3).toFixed(1)}K`;
    return `${s}$${Math.round(a).toLocaleString("en-US")}`;
  }
  // Cell text in the document: accounting style, negatives in parentheses, zero as a dash.
  function cellText(type, v) {
    if (v == null || v === "") return "";
    if (typeof v === "string") return type === "date" ? R().date(v) : v;
    if (!isNum(v)) return "";
    switch (type) {
      case "usd": case "usdk": {
        const x = type === "usdk" ? v / 1000 : v, r = Math.round(x);
        if (r === 0) return v === 0 ? "–" : "0";
        return x < 0 ? `(${grp(r)})` : grp(r);
      }
      case "usd2": return v === 0 ? "–" : v < 0 ? `(${grp(v, 2)})` : grp(v, 2);
      case "int": return v === 0 ? "–" : `${v < 0 ? "−" : ""}${grp(Math.round(v))}`;
      case "days": return `${v < 0 ? "−" : ""}${grp(Math.round(v))}`;
      case "pct": return `${(v * 100).toFixed(1).replace(/^-(0\.0)$/, "$1")}%`;
      case "pct0": return `${(v * 100).toFixed(0).replace(/^-0$/, "0")}%`;
      case "num1": return v.toFixed(1);
      case "num2": return v.toFixed(2);
      case "num3": return v.toFixed(3);
      default: return String(v);
    }
  }
  // Plain values for Copilot context and tooltips.
  function plain(type, v) {
    if (v == null || v === "") return "";
    if (typeof v === "string") return type === "date" ? R().date(v) : v;
    if (type === "usd" || type === "usdk" || type === "usd2") return money(v);
    return cellText(type, v);
  }
  const NUMERIC = new Set(["usd", "usdk", "usd2", "int", "days", "pct", "pct0", "num1", "num2", "num3"]);
  const XL_TYPE = { usd: "usd", usdk: "usd", usd2: "usd2", int: "int", days: "int", pct: "pct", pct0: "pct", num1: "number", num2: "number", num3: "number", date: "date" };

  // --- months and fiscal years (fiscal years start in October) -----------------------------------------------------
  function addM(m, n) {
    let [y, mm] = m.split("-").map(Number);
    mm += n;
    while (mm > 12) { mm -= 12; y += 1; }
    while (mm < 1) { mm += 12; y -= 1; }
    return `${y}-${String(mm).padStart(2, "0")}`;
  }
  const fyOf = (m) => { const [y, mm] = m.split("-").map(Number); return `FY${mm >= 10 ? y + 1 : y}`; };
  const fyMonths = (fy) => { const y = Number(fy.slice(2)); return Array.from({ length: 12 }, (_, i) => addM(`${y - 1}-10`, i)); };
  const mParts = (m) => m.split("-").map(Number);
  const mLabel = (m) => { const [y, mm] = mParts(m); return `${MON[mm - 1]} ${y}`; };
  const mLong = (m) => { const [y, mm] = mParts(m); return `${MONL[mm - 1]} ${y}`; };
  const mCol = (m) => { const [y, mm] = mParts(m); return `${MON[mm - 1]} ${String(y).slice(2)}`; };
  const fyAvail = (fy) => fyMonths(fy).filter((m) => X.months.includes(m));
  function fyShort(fy) {
    const ms = fyAvail(fy);
    if (!ms.length) return fy;
    if (ms.includes(X.asOfM)) return `${fy} to date`;
    return ms.length === 12 ? fy : `${fy}, ${MON[mParts(ms[0])[1] - 1]} to ${mLabel(ms[ms.length - 1])} only`;
  }
  function fyPeriod(fy, ms) {
    ms = ms || fyAvail(fy);
    if (!ms.length) return fy;
    const to = ms.includes(X.asOfM) ? R().date(X.asOf) : `${mLabel(ms[ms.length - 1])}`;
    return `${fy}${ms.includes(X.asOfM) ? " to date" : ""}, ${mLabel(ms[0])} to ${to}`;
  }
  function dayLabel(iso) { const d = R().parseDate(iso); return `${DOW[d.getDay()]} ${d.getDate()} ${MON[d.getMonth()]}`; }
  function weekOf(iso) {
    const d = R().parseDate(iso), back = (d.getDay() + 6) % 7;
    d.setDate(d.getDate() - back);
    return `Week of ${d.getDate()} ${MON[d.getMonth()]}`;
  }
  const daysBetween = (a, b) => Math.round((R().parseDate(b) - R().parseDate(a)) / 864e5);
  function runText(d) {
    const h = d.getHours(), mi = String(d.getMinutes()).padStart(2, "0");
    return `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear()}, ${((h + 11) % 12) + 1}:${mi} ${h < 12 ? "AM" : "PM"}`;
  }

  // --- data context -------------------------------------------------------------------------------------------------
  function prepCube(c) {
    const dims = {};
    c.dims.forEach((d, i) => { dims[d.id] = { id: d.id, label: d.label, values: d.values, base: i, map: null }; });
    (c.derived || []).forEach((d) => {
      dims[d.id] = { id: d.id, label: d.label, values: d.values, base: c.dims.findIndex((x) => x.id === d.from), map: d.map };
    });
    const mi = {};
    c.measures.forEach((m, j) => { mi[m.id] = c.dims.length + j; });
    return { c, id: c.id, dims, mi, rows: c.rows || [], measures: c.measures, ratios: c.ratios || [] };
  }
  function ctx() {
    const E = window.RCM_EXPLORE, D = R().DATA;
    if (X && X.E === E) return X;
    const cubes = {};
    (E.cubes || []).forEach((c) => { cubes[c.id] = prepCube(c); });
    const asOf = D.meta.as_of, asOfM = asOf.slice(0, 7);
    const months = cubes.revenue ? cubes.revenue.dims.month.values.slice() : [];
    const payers = D.meta.payers || [];
    X = {
      E, D, cubes, asOf, asOfM, months, lastClosed: addM(asOfM, -1),
      fys: Array.from(new Set(months.map(fyOf))).sort().reverse(), curFY: fyOf(asOfM),
      hospitals: (D.meta.facilities || []).map((f) => f.name),
      payers, shortFc: Object.fromEntries(payers.map((p) => [p.short, p.fin_class])),
      byName: Object.fromEntries(payers.map((p) => [p.name, p])),
      kpi: Object.fromEntries((D.kpis || []).map((k) => [k.id, k])),
    };
    return X;
  }
  const dimValues = (cid, dim) => ((X.cubes[cid] || {}).dims || {})[dim] ? X.cubes[cid].dims[dim].values : [];
  const hospShort = (h) => String(h || "").replace(/^Contoso\s+/, "").replace(/\s+Hospital$/, "");

  // Sums of measures grouped by dimensions; where = { dimId: [labels] } (base or derived dimensions).
  function query(cid, by, where, measures) {
    const q = X.cubes[cid];
    if (!q) return [];
    const tests = [];
    Object.entries(where || {}).forEach(([d, vals]) => {
      if (vals == null || vals === "" || (Array.isArray(vals) && !vals.length)) return;
      const dm = q.dims[d];
      if (!dm) return;
      const want = new Set((Array.isArray(vals) ? vals : [vals]).map((v) => dm.values.indexOf(v)).filter((i) => i >= 0));
      const n = q.c.dims[dm.base].values.length, ok = new Uint8Array(n);
      for (let i = 0; i < n; i++) ok[i] = want.has(dm.map ? dm.map[i] : i) ? 1 : 0;
      tests.push([dm.base, ok]);
    });
    const gets = by.map((d) => q.dims[d]).filter(Boolean);
    const ms = (measures || Object.keys(q.mi)).filter((m) => q.mi[m] != null).map((m) => [m, q.mi[m]]);
    const out = new Map(), rows = q.rows, nt = tests.length, ng = gets.length, nm = ms.length;
    const idx = new Array(ng);
    outer: for (let r = 0; r < rows.length; r++) {
      const row = rows[r];
      for (let t = 0; t < nt; t++) if (!tests[t][1][row[tests[t][0]]]) continue outer;
      let key = "";
      for (let g = 0; g < ng; g++) { const dm = gets[g], bi = row[dm.base]; idx[g] = dm.map ? dm.map[bi] : bi; key += `${idx[g]}|`; }
      let o = out.get(key);
      if (!o) {
        o = { d: {}, m: {} };
        for (let g = 0; g < ng; g++) o.d[gets[g].id] = gets[g].values[idx[g]];
        for (let j = 0; j < nm; j++) o.m[ms[j][0]] = 0;
        out.set(key, o);
      }
      for (let j = 0; j < nm; j++) o.m[ms[j][0]] += row[ms[j][1]];
    }
    return Array.from(out.values());
  }
  const total = (cid, where, measures) => { const r = query(cid, [], where, measures)[0]; return r ? r.m : Object.fromEntries((measures || []).map((m) => [m, 0])); };

  // --- trees of sums: root → groups → leaves, each node with sums overall and per value of a column dimension --------
  function node(label, level, dim, path) { return { label, level, dim, path, kids: new Map(), m: {}, c: new Map() }; }
  function addInto(t, m) {
    for (const k in m) {
      const v = Number(m[k]) || 0;
      if (k.startsWith("max_")) t[k] = Math.max(t[k] == null ? -Infinity : t[k], v);
      else t[k] = (t[k] || 0) + v;
    }
  }
  function tree(recs, levels, col) {
    const root = node("", -1, null, []);
    const acc = (n, r) => {
      addInto(n.m, r.m);
      if (col) { const cv = r.d[col]; let t = n.c.get(cv); if (!t) n.c.set(cv, (t = {})); addInto(t, r.m); }
    };
    recs.forEach((r) => {
      let n = root;
      acc(n, r);
      levels.forEach((dim, li) => {
        const lab = r.d[dim];
        let ch = n.kids.get(lab);
        if (!ch) { ch = node(lab, li, dim, n.path.concat([[dim, lab]])); n.kids.set(lab, ch); }
        n = ch;
        acc(n, r);
      });
    });
    return root;
  }
  const cs = (n, cv, m) => { const t = n.c.get(cv); return t ? t[m] || 0 : 0; };
  const csum = (n, cvs, m) => cvs.reduce((s, cv) => s + cs(n, cv, m), 0);
  function sortKids(n, how) {
    const kids = Array.from(n.kids.values());
    if (!how) return kids;
    if (Array.isArray(how)) {
      const ix = (l) => { const i = how.indexOf(l); return i < 0 ? 1e6 : i; };
      return kids.sort((a, b) => ix(a.label) - ix(b.label) || String(a.label).localeCompare(String(b.label)));
    }
    if (typeof how === "function") return kids.sort(how);
    if (how === "alpha") return kids.sort((a, b) => String(a.label).localeCompare(String(b.label)));
    if (typeof how === "string" && how.startsWith("-")) { const m = how.slice(1); return kids.sort((a, b) => (b.m[m] || 0) - (a.m[m] || 0)); }
    return kids;
  }

  /* A grouped table from a tree. spec: { levels, head, labelW, cols: [{ key, label, type, w, get(node), measure, colVal,
     colVals, where, drill: false, hg }], order: [per level], keep(node), show(node) (display label), sub(node), total,
     memo: [rows], drill: { cube, rows, cols, measure, where, preset }, drillWhere(node), breakPerGroup, groupName, unit } */
  function fromTree(root, spec) {
    const L = spec.levels.length, rows = [];
    const cols = [{ key: "label", label: spec.head || "", type: "text", w: spec.labelW || 22 }].concat(spec.cols);
    const show = (n) => (spec.show ? spec.show(n) : n.label);
    const cells = (n, label) => cols.map((c, i) => (i === 0 ? label : c.get(n)));
    const drills = (n) => cols.map((c, i) => (i === 0 || c.drill === false || !spec.drill ? null : drillCfg(spec, n, c)));
    // same: the only child of a group with the same name (Medicare under Medicare) gets no second heading
    function walk(n, same) {
      let kids = sortKids(n, spec.order && spec.order[n.level + 1]);
      if (spec.keep) kids = kids.filter((k) => spec.keep(k));
      if (n.level === L - 1) { rows.push({ k: "d", d: L - 1, label: show(n), node: n, cells: cells(n, show(n)), dr: drills(n) }); return; }
      if (n.level >= 0 && !kids.length) return;
      if (n.level >= 0 && !same) rows.push({ k: `g${n.level}`, d: n.level, label: show(n), node: n });
      kids.forEach((k) => walk(k, n.level >= 0 && kids.length === 1 && k.level < L - 1 && show(k) === show(n)));
      if (n.level >= 0 && (kids.length > 1 || spec.single === false)) {
        const lab = spec.sub ? spec.sub(n) : `Total ${show(n)}`;
        rows.push({ k: `s${n.level}`, d: n.level, label: lab, node: n, cells: cells(n, lab), dr: drills(n) });
      }
    }
    walk(root);
    if (spec.total !== false) {
      const lab = spec.total || "Total";
      rows.push({ k: "t", d: 0, label: lab, node: root, cells: cells(root, lab), dr: drills(root) });
    }
    (spec.memo || []).forEach((m) => rows.push(Object.assign({ k: "x", d: 0 }, m, { cells: [m.label].concat(m.cells || []) })));
    return { cols, rows, levels: spec.levels, levelLabels: spec.levelLabels, breakPerGroup: !!spec.breakPerGroup, groupName: spec.groupName, unit: spec.unit, sheet: spec.sheet, flat: spec.flat };
  }
  function drillCfg(spec, n, c) {
    const base = spec.drill, f = {};
    Object.entries(base.where || {}).forEach(([k, v]) => { if (v != null && v !== "" && !(Array.isArray(v) && !v.length)) f[k] = Array.isArray(v) ? v.slice() : [v]; });
    (n.path || []).forEach(([dim, lab]) => { if (dim && dim[0] !== "_") f[dim] = [lab]; });
    if (spec.drillWhere) Object.assign(f, spec.drillWhere(n) || {});
    if (c.colVals) f[c.colDim || base.cols] = c.colVals.slice();
    else if (c.colVal != null) f[c.colDim || base.cols] = [c.colVal];
    if (c.where) Object.assign(f, c.where);
    return { cube: c.cube || base.cube, rows: base.rows, cols: base.cols || null, measure: c.measure || base.measure, filters: f, preset: base.preset };
  }
  // A drill to Explore for one figure (key figures and memo cells).
  function dr(cube, rows, cols, measure, filters, preset) {
    const f = {};
    Object.entries(filters || {}).forEach(([k, v]) => { if (v != null && v !== "" && !(Array.isArray(v) && !v.length)) f[k] = Array.isArray(v) ? v.slice() : [v]; });
    return { cube, rows, cols: cols || null, measure, filters: f, preset };
  }

  /* An account listing (rows that name patients). spec: { cols, rows, group(row), groupOrder, groupLabel, sum: [keys],
     span (label columns a subtotal label covers), acct(row) → { id, fallback }, breakPerGroup, groupName, total } */
  function listTable(spec) {
    const cols = spec.cols, rows = [], groups = new Map();
    spec.rows.forEach((r) => { const g = spec.group ? spec.group(r) : ""; if (!groups.has(g)) groups.set(g, []); groups.get(g).push(r); });
    let order = Array.from(groups.keys());
    if (spec.groupOrder) { const ix = (g) => { const i = spec.groupOrder.indexOf(g); return i < 0 ? 1e6 : i; }; order = order.sort((a, b) => ix(a) - ix(b)); }
    const span = spec.span || 1;
    const sums = (rs, label) => cols.map((c, i) => (i === 0 ? label : spec.sum && spec.sum.includes(c.key) ? sumBy(rs, (r) => r[c.key]) : null));
    order.forEach((g) => {
      const rs = groups.get(g);
      if (spec.group) rows.push({ k: "g0", d: 0, label: spec.groupLabel ? spec.groupLabel(g, rs) : g, glabel: g });
      rs.forEach((r) => rows.push({ k: "d", d: spec.group ? 1 : 0, cells: cols.map((c) => r[c.key]), raw: r, acct: spec.acct ? spec.acct(r) : null, path: spec.group ? [g] : [] }));
      if (spec.group && spec.sum && rs.length > 1) { const lab = `Total ${g}, ${num(rs.length)} ${rs.length === 1 ? "row" : "rows"}`; rows.push({ k: "s0", d: 0, label: lab, cells: sums(rs, lab), span }); }
    });
    if (spec.sum && spec.rows.length) { const lab = spec.total || `Total, ${num(spec.rows.length)} listed`; rows.push({ k: "t", d: 0, label: lab, cells: sums(spec.rows, lab), span }); }
    return { cols, rows, breakPerGroup: !!spec.breakPerGroup, groupName: spec.groupName, listing: true, unit: spec.unit, sheet: spec.sheet };
  }
  // Rows of an exploreRows response as objects keyed by column id.
  const rowObjs = (res) => (res.rows || []).map((r) => Object.fromEntries((res.columns || []).map((c, i) => [c.id, r[i]])));

  // --- document pieces ----------------------------------------------------------------------------------------------
  const facts = (items) => ({ t: "facts", items: items.filter(Boolean) });
  const notes = (items) => ({ t: "notes", items: items.filter(Boolean) });
  const para = (html) => ({ t: "p", html });
  const tableB = (tbl, o) => Object.assign({ t: "table", tbl }, o || {});
  const chartB = (h, draw, title) => ({ t: "chart", h, draw, title });
  const sec = (title, blocks, o) => Object.assign({ title, blocks: blocks.filter(Boolean) }, o || {});
  function W(p, extra) {
    const w = {};
    if (p.hospital) w.hospital = [p.hospital];
    if (p.fc) w.fin_class = [p.fc];
    return Object.assign(w, extra || {});
  }
  const kpi = (id) => X.kpi[id] || {};
  const allHosp = (p) => !p.hospital;

  // --- parameters ----------------------------------------------------------------------------------------------------
  const P = {
    hospital: () => ({ id: "hospital", label: "Hospital", def: "", opts: [["", "All hospitals"]].concat(X.hospitals.map((h) => [h, h])) }),
    fc: (label) => ({ id: "fc", label: label || "Financial class", def: "", opts: [["", "All financial classes"]].concat(FC_ORDER.map((f) => [f, f])) }),
    fy: () => ({ id: "fy", label: "Fiscal year", def: X.curFY, opts: X.fys.map((f) => [f, fyShort(f)]) }),
    payer: (all, noSelf) => ({
      id: "payer", label: "Payer", def: all === false ? "BCBS" : "",
      opts: (all === false ? [] : [["", all || "All payers"]]).concat(payerList(noSelf).map((s) => [s, s])),
    }),
  };
  const payerList = (noSelf) => FC_ORDER.flatMap((fc) => X.payers.filter((p) => p.fin_class === fc && !(noSelf && fc === "Self-pay")).map((p) => p.short));
  const monthOpts = (list) => list.slice().reverse().map((m) => [m, m === X.asOfM ? `${mLong(m)}, to ${R().dateShort(X.asOf)}` : mLong(m)]);
  const C = (key, label, type, w, get, o) => Object.assign({ key, label, type, w, get }, o || {});
  const M = (key, label, type, w, o) => C(key, label, type, w, (n) => n.m[key], Object.assign({ measure: key }, o || {}));
  // A table with rows built by hand: rows are { k, label, cells (after the label), dr, types }.
  function handTable(o) {
    const cols = [{ key: "label", label: o.head || "", type: "text", w: o.labelW || 30 }].concat(o.cols);
    const rows = o.rows.map((r) => Object.assign({ d: r.d || 0 }, r, { cells: r.k && r.k[0] === "g" ? undefined : [r.label].concat(r.cells || []), dr: r.dr ? [null].concat(r.dr) : null }));
    return { cols, rows, breakPerGroup: !!o.breakPerGroup, unit: o.unit, sheet: o.sheet };
  }

  // Account listings: what the document shows while the rows load, when they arrive, or from the sample.
  function listingBlocks(L, o) {
    if (!L || L.state === "loading") return [para(`<span class="sx-wait">Loading the ${esc(o.what)} from the server. The rest of the report is ready.</span>`)];
    if (L.state === "cancelled") return [para(`The listing was cancelled. Choose Load the listing above the pages to fetch it again.`)];
    const rows = o.filter ? (L.rows || []).filter(o.filter) : L.rows || [];
    const out = [];
    if (L.sample) out.push(para(`<span class="sx-flag">${esc(L.reason || "This listing uses the sample accounts.")}</span>`));
    out.push(rows.length ? tableB(o.table(rows), { phi: true }) : para(`No ${esc(o.what)} match these parameters.`));
    const more = L.total != null && L.total > (L.rows || []).length;
    out.push(notes([
      L.sample ? `This sample lists ${num(rows.length)} ${o.what} from the ${num(Object.keys(R().accounts()).length)} sample accounts in the app.`
        : `${L.total != null && more ? `The first ${num(rows.length)} of ${num(L.total)} ${o.what}` : `All ${num(rows.length)} ${o.what}`}, ${o.order}.${more ? " The Reports tab downloads every row as a CSV file." : ""}`,
      o.note,
      "Account numbers, names and service dates are synthetic. In a clinical system, share this listing as a protected link.",
    ]));
    return out;
  }
  // Fallback rows from the sample accounts (assets/accounts.js), shaped like the server's ar columns.
  function sampleAr(filter) {
    const A = R().accounts();
    return Object.values(A).filter((a) => a && filter(a)).map((a) => {
      const pay = X.byName[a.payer] || {};
      const sd = String(a.disch || a.admit || "").slice(0, 10);
      return {
        account_id: a.id, patient_name: a.name, hospital: R().facName(a.fac), payer: pay.short || a.payer, fin_class: pay.fin_class || "",
        patient_class: a.cls, service: String(a.svc || "").replace(/^\S+\s/, ""), status: a.status, service_date: sd,
        days_since_service: sd ? daysBetween(sd, X.asOf) : null, balance: a.bal, insurance_balance: (a.bal || 0) - (a.ptbal || 0), patient_balance: a.ptbal,
        denial_category: "",
      };
    });
  }
  const acctOf = (r) => ({ id: r.account_id, fb: { patient_name: r.patient_name, service: r.code || "", service_desc: r.service || r.service_desc || "", payer: r.payer, service_date: r.service_date, reason: r.reason || r.status || "" } });

  const REPORTS = [];

  // ===== Finance and month-end close =====================================================================================
  const KM_ROWS = [
    // label, format, month value(row), fytd(rows) or null, kpi id for the benchmark
    ["Net revenue", "usd", (r) => r.net_revenue, (rs) => sumBy(rs, (r) => r.net_revenue), null],
    ["Gross charges", "usd", (r) => r.gross_charges, (rs) => sumBy(rs, (r) => r.gross_charges), null],
    ["Cash collected", "usd", (r) => r.cash, (rs) => sumBy(rs, (r) => r.cash), null],
    ["Cash as % of net revenue (FM-2)", "pct", (r) => ratio(r.cash, r.net_revenue), (rs) => ratio(sumBy(rs, (r) => r.cash), sumBy(rs, (r) => r.net_revenue)), null],
    ["Net days in AR (FM-1)", "num1", (r) => r.net_days_in_ar, null, "ar_days"],
    ["Billed AR over 90 days", "pct", (r) => r.ar_over_90_pct, null, "ar_90"],
    ["DNFB days (PB-1)", "num1", (r) => r.dnfb_days, null, "dnfb_days"],
    ["Initial denial rate", "pct", (r) => r.initial_denial_rate, null, "denial_rate"],
    ["Clean claim rate (CL-1)", "pct", (r) => r.clean_claim_rate, null, "clean_claim"],
    ["Denial write-offs, % of net revenue (AR-6)", "pct", (r) => ratio(r.denial_writeoff, r.net_revenue), (rs) => ratio(sumBy(rs, (r) => r.denial_writeoff), sumBy(rs, (r) => r.net_revenue)), "denial_wo"],
    ["Bad debt, % of net revenue (AR-7)", "pct", (r) => ratio(r.bad_debt, r.net_revenue), (rs) => ratio(sumBy(rs, (r) => r.bad_debt), sumBy(rs, (r) => r.net_revenue)), "bad_debt"],
    ["Charity care, % of net revenue (AR-8)", "pct", (r) => ratio(r.charity, r.net_revenue), (rs) => ratio(sumBy(rs, (r) => r.charity), sumBy(rs, (r) => r.net_revenue)), null],
    ["Point-of-service cash (PA-7)", "pct", (r) => r.pos_cash_pct, null, "pos"],
    ["Case mix index (FM-5)", "num3", (r) => r.cmi, null, "cmi"],
  ];
  const kmSorted = () => (X.D.kpi_month || []).slice().sort((a, b) => (a.month < b.month ? -1 : 1));
  const kmAt = (m) => kmSorted().find((r) => String(r.month).slice(0, 7) === m);
  // Two periods side by side: records with measures prefixed a_ (the month) and b_ (fiscal year to date).
  function twoPeriods(cid, by, where, ms, monthsA, monthsB, mdim) {
    const dim = mdim || "month", recs = [];
    const add = (pre, months) => query(cid, by, Object.assign({}, where, { [dim]: months }), ms).forEach((r) => {
      recs.push({ d: r.d, m: Object.fromEntries(Object.entries(r.m).map(([k, v]) => [pre + k, v])) });
    });
    add("a_", monthsA);
    add("b_", monthsB);
    return recs;
  }

  REPORTS.push({
    id: "close", code: "RCM-CLS-01", title: "Month-end close package", aud: "fin", cad: "Monthly", orient: "tall",
    purpose: "The close book in one document, with a cover page and contents, covering key measures, receivables, gross to net, cash, write-offs and unbilled accounts.",
    params: () => [{ id: "month", label: "Close month", def: X.lastClosed, opts: monthOpts(X.months.filter((m) => m >= "2024-10")) }, P.hospital()],
    paramText: (p) => `${mLong(p.month)}${p.hospital ? `, ${hospShort(p.hospital)}` : ""}`,
    build(p) {
      const m = p.month, fy = fyOf(m), fyms = fyAvail(fy).filter((x) => x <= m), w = W(p), mtd = m === X.asOfM;
      const monthTxt = mtd ? `${mLong(m)}, to ${R().dateShort(X.asOf)}` : mLong(m);
      const rowsFy = kmSorted().filter((r) => fyms.includes(String(r.month).slice(0, 7)));
      const cur = kmAt(m) || {}, prev = kmAt(addM(m, -1)), ly = kmAt(addM(m, -12));
      const kmTbl = handTable({
        head: "Measure", labelW: 34, unit: "All seven hospitals", sheet: "Key measures",
        cols: [C("m", mLabel(m), "", 13), C("pm", mLabel(addM(m, -1)), "", 13), C("ly", mLabel(addM(m, -12)), "", 13), C("fy", `${fy} to ${MON[mParts(m)[1] - 1]}`, "", 13), C("bm", "Benchmark", "", 13)],
        rows: KM_ROWS.map(([label, f, get, fget, kid]) => {
          const k = kid ? kpi(kid) : {};
          const types = [f, f, f, f, f];
          const cells = [cur.month ? get(cur) : null, prev ? get(prev) : null, ly ? get(ly) : null, fget ? fget(rowsFy) : null, k.target != null ? k.target : null];
          const drm = label === "Net revenue" ? dr("revenue", ["hospital"], "month", "expected_payment", { month: [m] })
            : label === "Gross charges" ? dr("revenue", ["hospital"], "month", "gross_charges", { month: [m] })
              : label === "Cash collected" ? dr("ledger", ["fin_class", "payer"], "month", "amount", { kind: ["Cash"], month: [m] }, "cash-month") : null;
          return { k: "d", label, cells, types, dr: drm ? [drm, null, null, null, null] : null };
        }),
      });
      const benchNotes = KM_ROWS.filter((r) => r[4] && kpi(r[4]).target != null).map((r) => `${r[0].replace(/\s*\(.*\)$/, "")}: ${kpi(r[4]).target_label}`);

      // Receivables
      const B = dimValues("ar", "aging"), over = B.slice(3);
      const arRoot = tree(query("ar", ["fin_class", "aging"], w, ["accounts", "balance"]), ["fin_class"], "aging");
      const arTbl = fromTree(arRoot, {
        levels: ["fin_class"], head: "Financial class", labelW: 17, order: [FC_ORDER], unit: "Thousands of dollars",
        cols: B.map((b) => C(b, b, "usdk", 7.4, (n) => cs(n, b, "balance"), { colVal: b }))
          .concat([C("tot", "Total", "usdk", 9, (n) => n.m.balance), C("o90", "Over 90", "pct", 7.2, (n) => ratio(csum(n, over, "balance"), n.m.balance), { colVals: over })]),
        total: "Total receivables", drill: { cube: "ar", rows: ["fin_class", "payer"], cols: "aging", measure: "balance", where: w, preset: "atb" },
      });
      const led = (months, kinds, flows) => total("ledger", Object.assign({}, w, { month: months }, kinds ? { kind: kinds } : {}, flows ? { flow: flows } : {}), ["amount"]).amount;
      const act = (months) => {
        const ch = led(months, ["Charges"]), ca = led(months, null, ["Contractual adjustment"]), wo = led(months, null, WO_FLOWS), cash = led(months, ["Cash"]);
        return { ch, ca, wo, cash, net: ch - ca - wo - cash };
      };
      const am = act([m]), af = act(fyms);
      const ldr = (months, extra) => dr("ledger", ["flow"], "month", "amount", Object.assign({}, w, { month: months }, extra), "writeoffs");
      const actTbl = handTable({
        head: "Posted to patient accounts", labelW: 40, unit: "Thousands of dollars", sheet: "Receivables activity",
        cols: [C("a", monthTxt, "usdk", 15), C("b", `${fy} to date`, "usdk", 15)],
        rows: [
          { k: "d", label: "Gross charges posted", cells: [am.ch, af.ch], dr: [ldr([m], { kind: ["Charges"] }), ldr(fyms, { kind: ["Charges"] })] },
          { k: "d", label: "Less contractual adjustments", cells: [-am.ca, -af.ca], dr: [ldr([m], { flow: ["Contractual adjustment"] }), ldr(fyms, { flow: ["Contractual adjustment"] })] },
          { k: "d", label: "Less write-offs", cells: [-am.wo, -af.wo], dr: [ldr([m], { flow: WO_FLOWS }), ldr(fyms, { flow: WO_FLOWS })] },
          { k: "d", label: "Less cash collected, net of refunds", cells: [-am.cash, -af.cash], dr: [ldr([m], { kind: ["Cash"] }), ldr(fyms, { kind: ["Cash"] })] },
          { k: "t", label: "Change in receivables from postings", cells: [am.net, af.net] },
        ],
      });

      // Gross to net by hospital
      const g2nRecs = twoPeriods("revenue", ["hospital"], w, ["gross_charges", "expected_payment"], [m], fyms);
      const g2nTbl = fromTree(tree(g2nRecs, ["hospital"], null), {
        levels: ["hospital"], head: "Hospital", labelW: 22, order: [X.hospitals], show: (n) => hospShort(n.label), unit: "Thousands of dollars",
        cols: [
          C("ag", "Gross charges", "usdk", 11, (n) => n.m.a_gross_charges, { hg: monthTxt, measure: "gross_charges", where: { month: [m] } }),
          C("an", "Net revenue", "usdk", 11, (n) => n.m.a_expected_payment, { hg: monthTxt, measure: "expected_payment", where: { month: [m] } }),
          C("ar", "Net to gross", "pct", 9, (n) => ratio(n.m.a_expected_payment, n.m.a_gross_charges), { hg: monthTxt, measure: "net_to_gross", where: { month: [m] } }),
          C("bg", "Gross charges", "usdk", 11, (n) => n.m.b_gross_charges, { hg: `${fy} to date`, measure: "gross_charges", where: { month: fyms } }),
          C("bn", "Net revenue", "usdk", 11, (n) => n.m.b_expected_payment, { hg: `${fy} to date`, measure: "expected_payment", where: { month: fyms } }),
          C("br", "Net to gross", "pct", 9, (n) => ratio(n.m.b_expected_payment, n.m.b_gross_charges), { hg: `${fy} to date`, measure: "net_to_gross", where: { month: fyms } }),
        ],
        total: "All hospitals", drill: { cube: "revenue", rows: ["hospital", "patient_class"], cols: "fiscal_year", measure: "expected_payment", where: w, preset: "gross-to-net" },
      });

      // Cash against net revenue by financial class
      const cashRecs = twoPeriods("ledger", ["fin_class"], Object.assign({}, w, { kind: ["Cash"] }), ["amount"], [m], fyms)
        .concat(twoPeriods("revenue", ["fin_class"], w, ["expected_payment"], [m], fyms));
      const cashTbl = fromTree(tree(cashRecs, ["fin_class"], null), {
        levels: ["fin_class"], head: "Financial class", labelW: 22, order: [FC_ORDER], unit: "Thousands of dollars",
        cols: [
          C("ac", "Cash", "usdk", 11, (n) => n.m.a_amount, { hg: monthTxt, cube: "ledger", measure: "amount", where: { kind: ["Cash"], month: [m] } }),
          C("an", "Net revenue", "usdk", 11, (n) => n.m.a_expected_payment, { hg: monthTxt, cube: "revenue", measure: "expected_payment", where: { month: [m] } }),
          C("ap", "Cash %", "pct", 9, (n) => ratio(n.m.a_amount, n.m.a_expected_payment), { hg: monthTxt, drill: false }),
          C("bc", "Cash", "usdk", 11, (n) => n.m.b_amount, { hg: `${fy} to date`, cube: "ledger", measure: "amount", where: { kind: ["Cash"], month: fyms } }),
          C("bn", "Net revenue", "usdk", 11, (n) => n.m.b_expected_payment, { hg: `${fy} to date`, cube: "revenue", measure: "expected_payment", where: { month: fyms } }),
          C("bp", "Cash %", "pct", 9, (n) => ratio(n.m.b_amount, n.m.b_expected_payment), { hg: `${fy} to date`, drill: false }),
        ],
        total: "All financial classes", drill: { cube: "ledger", rows: ["fin_class", "payer"], cols: "month", measure: "amount", where: w },
      });

      // Write-offs and adjustments by type
      const woRecs = twoPeriods("ledger", ["flow"], Object.assign({}, w, { kind: ["Adjustment"] }), ["amount"], [m], fyms).map((r) => (r.d._grp = r.d.flow === "Contractual adjustment" ? "Contractual adjustments" : "Write-offs", r));
      const nrA = total("revenue", Object.assign({}, w, { month: [m] }), ["expected_payment"]).expected_payment;
      const nrB = total("revenue", Object.assign({}, w, { month: fyms }), ["expected_payment"]).expected_payment;
      const woTbl = fromTree(tree(woRecs, ["_grp", "flow"], null), {
        levels: ["_grp", "flow"], head: "Adjustment", labelW: 30, order: [["Write-offs", "Contractual adjustments"], WO_FLOWS.concat(["Contractual adjustment"])], unit: "Thousands of dollars", sub: subLc,
        cols: [
          C("a", monthTxt, "usdk", 13, (n) => n.m.a_amount, { where: { month: [m] } }),
          C("ap", "% of net revenue", "pct", 11, (n) => ratio(n.m.a_amount, nrA), { drill: false }),
          C("b", `${fy} to date`, "usdk", 13, (n) => n.m.b_amount, { where: { month: fyms } }),
          C("bp", "% of net revenue", "pct", 11, (n) => ratio(n.m.b_amount, nrB), { drill: false }),
        ],
        total: "Total adjustments", drill: { cube: "ledger", rows: ["flow", "hospital"], cols: "month", measure: "amount", where: Object.assign({}, w, { kind: ["Adjustment"] }), preset: "writeoffs" },
      });

      // Unbilled: the month-end snapshot from the hospital series, and today's hold reasons
      const fm = (X.D.fac_month || []).filter((r) => String(r.month).slice(0, 7) === m);
      const reasons = X.D.mid.reasons || [];
      const facCode = Object.fromEntries((X.D.meta.facilities || []).map((f) => [f.name, f.code]));
      const today = query("ar", ["hospital"], Object.assign({}, w, { status: ["Unbilled (DNFB)"] }), ["accounts", "balance"]);
      const dnfbRecs = X.hospitals.filter((h) => !p.hospital || h === p.hospital).map((h) => {
        const code = facCode[h], f = fm.find((r) => r.facility_code === code) || {}, rs = reasons.filter((r) => r.facility_code === code), t = (today.find((r) => r.d.hospital === h) || { m: {} }).m;
        return { d: { hospital: h }, m: { me_amt: f.dnfb_amt || 0, me_gross_day: f.dnfb_days ? (f.dnfb_amt || 0) / f.dnfb_days : 0, now_n: t.accounts || 0, now_amt: t.balance || 0, max_oldest: rs.length ? Math.max(...rs.map((r) => r.oldest)) : 0 } };
      });
      const dnfbTbl = fromTree(tree(dnfbRecs, ["hospital"], null), {
        levels: ["hospital"], head: "Hospital", labelW: 26, order: [X.hospitals], show: (n) => hospShort(n.label), unit: "Dollars",
        cols: [
          C("me", "Unbilled at month end", "usd", 15, (n) => n.m.me_amt, { hg: `End of ${mLabel(m)}`, drill: false }),
          C("md", "DNFB days", "num1", 10, (n) => ratio(n.m.me_amt, n.m.me_gross_day), { hg: `End of ${mLabel(m)}`, drill: false }),
          C("nn", "Accounts", "int", 10, (n) => n.m.now_n, { hg: `Today, ${R().dateShort(X.asOf)}`, measure: "accounts" }),
          C("na", "Unbilled", "usd", 15, (n) => n.m.now_amt, { hg: `Today, ${R().dateShort(X.asOf)}`, measure: "balance" }),
          C("no", "Oldest, days", "int", 10, (n) => n.m.max_oldest, { hg: `Today, ${R().dateShort(X.asOf)}`, drill: false }),
        ],
        total: "All hospitals", drill: { cube: "ar", rows: ["hospital", "patient_class"], cols: "aging", measure: "balance", where: Object.assign({}, w, { status: ["Unbilled (DNFB)"] }) },
      });

      const nrK = rowsFy.length ? sumBy(rowsFy, (r) => r.net_revenue) : null;
      return {
        period: `${monthTxt}, ${fy} month ${fyms.length}`,
        cover: {
          kicker: "Month-end close package", title: monthTxt, sub: `${p.hospital || "Contoso Health, all seven hospitals"} · ${fy}, month ${fyms.length} of 12`,
          meta: [["Report", "RCM-CLS-01 v1"], ["Close month", monthTxt], ["Entity", p.hospital || "All hospitals"], ["Data as of", `${R().date(X.asOf)}, the last discharge in the Epic data`],
            ["Ties to", `${fy} net revenue through ${mLabel(m)} of ${money(nrK)} and receivables today of ${money(arRoot.m.balance)}, as in Insights and Explore`]],
          sign: ["Prepared by, revenue accounting", "Reviewed by, controller", "Approved by, VP revenue cycle"],
        },
        toc: true,
        sections: [
          sec("Key measures", [
            facts([
              { k: `Net revenue, ${mLabel(m)}`, v: money(cur.net_revenue), n: `${fy} to date ${money(nrK)}`, dr: dr("revenue", ["hospital"], "month", "expected_payment", { month: [m] }) },
              { k: `Cash collected, ${mLabel(m)}`, v: money(cur.cash), n: `${pct(ratio(cur.cash, cur.net_revenue))} of net revenue`, dr: dr("ledger", ["fin_class", "payer"], "month", "amount", { kind: ["Cash"], month: [m] }, "cash-month") },
              { k: "Net days in AR", v: num(cur.net_days_in_ar, 1), n: prev ? `${num(prev.net_days_in_ar, 1)} a month earlier` : "" },
              { k: "DNFB days", v: num(cur.dnfb_days, 1), n: kpi("dnfb_days").target_label || "" },
            ]),
            tableB(kmTbl),
            notes([p.hospital ? "Key measures cover all seven hospitals; the sections after this one cover the hospital chosen." : null,
              "FM-1, PB-1 and the rates without a fiscal-year figure are month-end values.", `Benchmarks: ${benchNotes.join("; ")}.`]),
          ], { brk: true, short: "Key measures" }),
          sec("Receivables", [
            para(`Open receivables by financial class and days since service on ${R().date(X.asOf)}, the latest snapshot in the data. The demo keeps today's balances only, so the activity table lists what was posted; a full roll-forward also needs the opening and closing balances from the general ledger.`),
            tableB(arTbl),
            tableB(actTbl),
          ], { brk: true, short: "Receivables" }),
          sec("Gross to net by hospital", [tableB(g2nTbl), notes(["Net revenue is expected reimbursement after contractual allowances, by month of discharge or visit; it ties to the net revenue on Insights."])], { brk: true, short: "Gross to net" }),
          sec("Cash against net revenue", [tableB(cashTbl), notes(["Cash is payments posted in the month, net of refunds. Cash as a share of net revenue follows HFMA FM-2."])], { brk: true, short: "Cash" }),
          sec("Write-offs and adjustments", [tableB(woTbl), notes(["Write-offs are amounts posted to accounts. HFMA's AR-7 and AR-8 use income-statement amounts, which the general ledger close supplies."])], { brk: true, short: "Write-offs" }),
          sec("Unbilled accounts (DNFB)", [tableB(dnfbTbl), notes(["Month-end values come from the daily DNFB series for each hospital. Today's accounts and dollars are the unbilled receivables in Explore, and the oldest account comes from the DNFB snapshot. The DNFB report lists the oldest accounts by hold reason."])], { brk: true, short: "DNFB" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "atb", code: "RCM-ATB-01", title: "Aged trial balance", aud: "fin", cad: "Monthly", also: "daily working copy", orient: "wide",
    purpose: "Open receivables by financial class and payer in aging buckets from the date of service, with the share more than 90 days old.",
    params: () => [P.hospital(),
      { id: "bal", label: "Balance", def: "balance", opts: [["balance", "Insurance and patient"], ["insurance_balance", "Insurance only"], ["patient_balance", "Patient only"]] },
      { id: "credit", label: "Credit balance accounts", def: "in", opts: [["in", "Included"], ["out", "Left out"]] },
      { id: "pages", label: "New page for each", list: "page breaks", def: "fin_class", opts: [["fin_class", "Financial class"], ["hospital", "Hospital"], ["none", "No page breaks"]] }],
    build(p) {
      const q = X.cubes.ar, B = q.dims.aging.values, over = B.slice(3), m = p.bal, ms = ["accounts", m];
      const where = W(p);
      if (p.credit === "out") where.status = q.dims.status.values.filter((s) => s !== "Credit balance");
      const cols = () => B.map((b) => C(b, b, "usd", 7.2, (n) => cs(n, b, m), { colVal: b }))
        .concat([C("tot", "Total", "usd", 8.4, (n) => n.m[m]), C("o90", "Over 90 days", "pct", 5.8, (n) => ratio(csum(n, over, m), n.m[m]), { colVals: over }),
          M("accounts", "Accounts", "int", 5.8)]);
      const drill = { cube: "ar", rows: ["fin_class", "payer"], cols: "aging", measure: m, where, preset: "atb" };
      const sumRoot = tree(query("ar", ["fin_class", "aging"], where, ms), ["fin_class"], "aging");
      const grand = sumRoot.m[m] || 0, o90 = csum(sumRoot, over, m);
      const sumTbl = fromTree(sumRoot, {
        levels: ["fin_class"], head: "Financial class", labelW: 14, order: [FC_ORDER], cols: cols(), total: "Total receivables", drill, unit: "Dollars", sheet: "Summary",
        memo: [{ label: "Share of the total", cells: B.map((b) => ratio(cs(sumRoot, b, m), grand)).concat([1, ratio(o90, grand), null]), types: B.map(() => "pct").concat(["pct", "pct", "int"]) }],
      });
      const leaf = p.hospital ? "patient_class" : "hospital";
      const byHosp = p.pages === "hospital" && !p.hospital;
      const levels = byHosp ? ["hospital", "fin_class", "payer"] : ["fin_class", "payer", leaf];
      const order = byHosp ? [X.hospitals, FC_ORDER, `-${m}`] : [FC_ORDER, `-${m}`, leaf === "hospital" ? X.hospitals : dimValues("ar", "patient_class")];
      const detRoot = tree(query("ar", levels.concat(["aging"]), where, ms), levels, "aging");
      const det = fromTree(detRoot, {
        levels, order, cols: cols(), total: "Total receivables", drill: Object.assign({}, drill, { rows: levels.slice(0, 2) }),
        head: byHosp ? "Hospital, financial class and payer" : `Financial class, payer and ${leaf === "hospital" ? "hospital" : "patient class"}`,
        labelW: 14, show: (n) => (n.dim === "hospital" && n.level > 0 ? hospShort(n.label) : n.label),
        breakPerGroup: p.pages !== "none", groupName: byHosp ? "Hospital" : "Financial class", unit: "Dollars", flat: true,
        levelLabels: byHosp ? ["Hospital", "Financial class", "Payer"] : ["Financial class", "Payer", leaf === "hospital" ? "Hospital" : "Patient class"],
      });
      const credit = total("ar", Object.assign({}, W(p), { status: ["Credit balance"] }), ["accounts", "balance"]);
      const top = sortKids(sumRoot, `-${m}`)[0];
      const balName = { balance: "receivables", insurance_balance: "insurance receivables", patient_balance: "patient receivables" }[m];
      return {
        subtitle: `Open ${balName} by days since service`, period: `As of ${R().date(X.asOf)}`,
        sections: [
          sec("Summary by financial class", [
            facts([
              { k: `Total ${balName}`, v: money(grand), n: `${num(sumRoot.m.accounts)} accounts`, dr: dr("ar", ["fin_class", "payer"], "aging", m, where, "atb") },
              { k: "More than 90 days from service", v: money(o90), n: `${pct(ratio(o90, grand))} of the total`, dr: dr("ar", ["fin_class", "payer"], "aging", m, Object.assign({}, where, { aging: over }), "atb") },
              top ? { k: "Largest financial class", v: money(top.m[m]), n: `${top.label}, ${pct(ratio(top.m[m], grand), 0)} of the total`, dr: dr("ar", ["payer"], "aging", m, Object.assign({}, where, { fin_class: [top.label] }), "atb") } : null,
              p.credit === "in" ? { k: "Credit balance accounts", v: money(credit.balance), n: `${num(credit.accounts)} accounts, in the totals`, dr: dr("ar", ["payer"], "aging", "balance", Object.assign({}, W(p), { status: ["Credit balance"] })) } : null,
              allHosp(p) && m === "balance" && p.credit === "in" ? { k: "Billed AR over 90 days", v: pct(kpi("ar_90").value), n: "The dashboard KPI, billed accounts only" } : null,
            ]),
            tableB(sumTbl),
          ], { short: "Summary" }),
          sec(`Detail by ${byHosp ? "hospital, financial class and payer" : `financial class, payer and ${leaf === "hospital" ? "hospital" : "patient class"}`}`, [
            tableB(det),
            notes([
              "Aging counts days from discharge for inpatients and from the date of service for everyone else. HFMA's buckets run 0–30, 31–60, 61–90, 91–120 and over 120; this report splits over 120 into 121–180, 181–365 and over 365.",
              p.credit === "in" ? "Credit balance accounts carry negative balances and reduce the totals. Billed AR for HFMA's aging measures leaves out credit balances and unbilled accounts." : "Credit balance accounts are left out.",
              `The total ties to the receivables in Explore and on Insights (${money(grand)} on these parameters).`,
            ]),
          ], { brk: p.pages !== "none", short: "Detail" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "g2n", code: "RCM-G2N-01", title: "Gross to net", aud: "fin", cad: "Monthly", orient: "wide",
    purpose: "Gross charges, contractual allowances and net revenue by hospital, patient class and financial class, with write-offs posted in the same months.",
    params: (p) => [P.fy(), { id: "period", label: "Months", def: "", opts: [["", "Fiscal year to date"]].concat(monthOpts(fyAvail(p.fy || X.curFY))) }, P.hospital(), P.fc()],
    build(p) {
      const months = p.period ? [p.period] : fyAvail(p.fy), w = W(p, { month: months });
      const period = p.period ? (p.period === X.asOfM ? `${mLong(p.period)}, to ${R().dateShort(X.asOf)}` : mLong(p.period)) : fyPeriod(p.fy);
      const ms = ["accounts", "gross_charges", "contractual", "expected_payment", "patient_resp"];
      const cols = () => [M("accounts", "Accounts", "int", 7), M("gross_charges", "Gross charges", "usd", 11), M("contractual", "Contractual allowance", "usd", 11),
        M("expected_payment", "Net revenue", "usd", 11), C("ntg", "Net to gross", "pct", 7, (n) => ratio(n.m.expected_payment, n.m.gross_charges), { measure: "net_to_gross" }),
        M("patient_resp", "Patient share", "usd", 10)];
      const drill = { cube: "revenue", rows: ["hospital", "patient_class"], cols: "fiscal_year", measure: "expected_payment", where: w, preset: "gross-to-net" };
      const hRoot = tree(query("revenue", ["hospital", "patient_class"], w, ms), ["hospital", "patient_class"], null);
      const hTbl = fromTree(hRoot, { levels: ["hospital", "patient_class"], head: "Hospital and patient class", labelW: 22, order: [X.hospitals, dimValues("revenue", "patient_class")], cols: cols(), total: "All hospitals", drill, unit: "Dollars", flat: true, levelLabels: ["Hospital", "Patient class"], sheet: "By hospital" });
      const fRoot = tree(query("revenue", ["fin_class", "payer"], w, ms), ["fin_class", "payer"], null);
      const fTbl = fromTree(fRoot, { levels: ["fin_class", "payer"], head: "Financial class and payer", labelW: 22, order: [FC_ORDER, "-expected_payment"], cols: cols(), total: "All financial classes", drill: Object.assign({}, drill, { rows: ["fin_class", "payer"] }), unit: "Dollars", sheet: "By payer" });
      const woRoot = tree(query("ledger", ["flow"], Object.assign({}, W(p), { month: months, flow: WO_FLOWS }), ["amount"]), ["flow"], null);
      const nr = hRoot.m.expected_payment || 0;
      const woTbl = fromTree(woRoot, {
        levels: ["flow"], head: "Write-off", labelW: 30, order: [WO_FLOWS], unit: "Dollars", sheet: "Write-offs",
        cols: [M("amount", "Posted", "usd", 14), C("p", "% of net revenue", "pct", 10, (n) => ratio(n.m.amount, nr), { drill: false })],
        total: "Total write-offs", drill: { cube: "ledger", rows: ["flow", "hospital"], cols: "month", measure: "amount", where: Object.assign({}, W(p), { month: months }), preset: "writeoffs" },
        memo: [{ label: "Net revenue less write-offs", cells: [nr - (woRoot.m.amount || 0), ratio(nr - (woRoot.m.amount || 0), nr)], types: ["usd", "pct"] }],
      });
      const r = hRoot.m;
      return {
        subtitle: "Charges to net revenue, by month of discharge or visit", period,
        sections: [
          sec("By hospital and patient class", [
            facts([
              { k: "Gross charges", v: money(r.gross_charges), n: `${num(r.accounts)} accounts`, dr: dr("revenue", ["hospital"], "fiscal_year", "gross_charges", w, "gross-to-net") },
              { k: "Contractual allowance", v: money(r.contractual), n: `${pct(ratio(r.contractual, r.gross_charges))} of charges`, dr: dr("revenue", ["hospital"], "fiscal_year", "contractual", w, "gross-to-net") },
              { k: "Net revenue", v: money(r.expected_payment), n: `${pct(ratio(r.expected_payment, r.gross_charges))} of charges`, dr: dr("revenue", ["hospital"], "fiscal_year", "expected_payment", w, "gross-to-net") },
              { k: "Patient share", v: money(r.patient_resp), n: `${pct(ratio(r.patient_resp, r.expected_payment))} of net revenue`, dr: dr("revenue", ["hospital"], "fiscal_year", "patient_resp", w) },
            ]),
            tableB(hTbl),
          ], { short: "By hospital" }),
          sec("By financial class and payer", [tableB(fTbl)], { brk: true, short: "By payer" }),
          sec("Write-offs posted in the same months", [
            tableB(woTbl),
            notes([
              "Net revenue is expected reimbursement after contractual allowances (gross charges less contractual allowance), counted by the month of discharge or visit. HFMA's net patient service revenue also deducts charity care and the provision for bad debt; the write-offs above are posted amounts by posting month.",
              allHosp(p) && !p.fc && !p.period ? `The net revenue total ties to the dashboard's ${p.fy} figure on Insights (${money(r.expected_payment)}).` : null,
            ]),
          ], { short: "Write-offs" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "cash", code: "RCM-CSH-01", title: "Cash collections by payer and month", aud: "fin", cad: "Monthly", also: "daily posting check", orient: "wide",
    purpose: "Cash posted by financial class, payer and month for the fiscal year, against net revenue (HFMA FM-2).",
    params: () => [P.fy(), P.hospital(), P.fc(), { id: "type", label: "Cash", def: "", opts: CASH_TYPES.map((c) => [c[0], c[1]]) }],
    build(p) {
      const months = fyAvail(p.fy), type = CASH_TYPES.find((c) => c[0] === p.type) || CASH_TYPES[0];
      const w = W(p, { kind: ["Cash"], month: months });
      if (type[2]) w.flow = type[2];
      const root = tree(query("ledger", ["fin_class", "payer", "month"], w, ["amount"]), ["fin_class", "payer"], "month");
      const nrRoot = tree(query("revenue", ["month"], W(p, { month: months }), ["expected_payment"]), [], "month");
      const tot = root.m.amount || 0, nr = nrRoot.m.expected_payment || 0;
      const cols = months.map((mm) => C(mm, mCol(mm), "usdk", 6.4, (n) => cs(n, mm, "amount"), { colVal: mm })).concat([C("fy", `${p.fy} total`, "usdk", 7.6, (n) => n.m.amount)]);
      const tbl = fromTree(root, {
        levels: ["fin_class", "payer"], head: "Financial class and payer", labelW: 13.5, order: [FC_ORDER, "-amount"], cols, total: `Total ${type[1].toLowerCase()}`, unit: "Thousands of dollars",
        drill: { cube: "ledger", rows: ["fin_class", "payer"], cols: "month", measure: "amount", where: w, preset: "cash-month" }, flat: true, levelLabels: ["Financial class", "Payer"], sheet: "Cash by payer",
        memo: type[0] === "" ? [
          { label: "Net revenue", cells: months.map((mm) => cs(nrRoot, mm, "expected_payment")).concat([nr]), types: months.map(() => "usdk").concat(["usdk"]) },
          { label: "Cash as % of net revenue", cells: months.map((mm) => ratio(cs(root, mm, "amount"), cs(nrRoot, mm, "expected_payment"))).concat([ratio(tot, nr)]), types: months.map(() => "pct").concat(["pct"]) },
        ] : [],
      });
      const full = months.filter((mm) => mm !== X.asOfM), last = full[full.length - 1];
      const topP = sortKids(root, "-amount")[0];
      return {
        subtitle: `${type[1]} posted, by posting month`, period: fyPeriod(p.fy),
        sections: [
          sec("Cash by financial class, payer and month", [
            facts([
              { k: `${type[1]}, ${p.fy} to date`, v: money(tot), n: allHosp(p) && !p.fc && !type[2] && p.fy === X.curFY ? "Ties to the cash KPI on Insights" : `${months.length} months`, dr: dr("ledger", ["fin_class", "payer"], "month", "amount", w, "cash-month") },
              last ? { k: `${mLong(last)}`, v: money(cs(root, last, "amount")), n: "The last full month", dr: dr("ledger", ["fin_class", "payer"], "month", "amount", Object.assign({}, w, { month: [last] }), "cash-month") } : null,
              !type[2] ? { k: "Cash as % of net revenue", v: pct(ratio(tot, nr)), n: `Net revenue ${money(nr)}` } : null,
              topP ? { k: "Largest financial class", v: money(topP.m.amount), n: `${topP.label}, ${pct(ratio(topP.m.amount, tot), 0)}` } : null,
            ]),
            tableB(tbl),
            notes([
              "Cash is payments posted to patient accounts by posting date, including insurance, secondary, patient and point-of-service payments and denial and underpayment recoveries, less refunds.",
              "Net revenue is by month of discharge or visit, so a month's cash pays for services from earlier months. HFMA's FM-2 compares the two over the same period.",
              months.includes(X.asOfM) ? `${mLong(X.asOfM)} runs to ${R().date(X.asOf)}.` : null,
            ]),
          ], { short: "Cash" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "writeoffs", code: "RCM-WO-01", title: "Write-offs and adjustments by month", aud: "fin", cad: "Monthly", orient: "wide",
    purpose: "Bad debt, charity care, denial, small balance and underpayment write-offs and contractual adjustments by month, as a share of net revenue.",
    params: () => [P.fy(), P.hospital(), P.fc()],
    build(p) {
      const months = fyAvail(p.fy), w = W(p, { kind: ["Adjustment"], month: months });
      const recs = query("ledger", ["flow", "month"], w, ["amount"]).map((r) => (r.d._grp = r.d.flow === "Contractual adjustment" ? "Contractual adjustments" : "Write-offs", r));
      const root = tree(recs, ["_grp", "flow"], "month");
      const nrRoot = tree(query("revenue", ["month"], W(p, { month: months }), ["expected_payment"]), [], "month");
      const nr = nrRoot.m.expected_payment || 0;
      const grpNode = root.kids.get("Write-offs") || node("", 0, "_grp", []);
      const flowNode = (f) => { const n = grpNode.kids.get(f) || node(f, 1, "flow", []); n.m.amount = n.m.amount || 0; return n; };
      const mm = (n, k) => months.map((x) => (k === "nr" ? cs(nrRoot, x, "expected_payment") : ratio(cs(n, x, "amount"), cs(nrRoot, x, "expected_payment"))));
      const memoPct = (label, f) => ({ label, cells: mm(flowNode(f)).concat([ratio(flowNode(f).m.amount || 0, nr)]), types: months.map(() => "pct").concat(["pct"]) });
      const tbl = fromTree(root, {
        levels: ["_grp", "flow"], head: "Adjustment", labelW: 15, order: [["Write-offs", "Contractual adjustments"], WO_FLOWS.concat(["Contractual adjustment"])], sub: subLc,
        cols: months.map((x) => C(x, mCol(x), "usdk", 6.3, (n) => cs(n, x, "amount"), { colVal: x })).concat([C("fy", `${p.fy} total`, "usdk", 7.6, (n) => n.m.amount)]),
        total: "Total adjustments", unit: "Thousands of dollars", flat: true, levelLabels: ["Group", "Adjustment"], sheet: "Adjustments",
        drill: { cube: "ledger", rows: ["flow", "hospital"], cols: "month", measure: "amount", where: w, preset: "writeoffs" },
        memo: [
          { label: "Net revenue", cells: mm(null, "nr").concat([nr]), types: months.map(() => "usdk").concat(["usdk"]) },
          memoPct("Denial write-offs, % of net revenue (AR-6)", "Denial write-off"),
          memoPct("Bad debt, % of net revenue (AR-7)", "Bad debt"),
          memoPct("Charity care, % of net revenue (AR-8)", "Charity care"),
        ],
      });
      const wo = grpNode.m.amount || 0;
      return {
        subtitle: "Adjustments posted to patient accounts, by posting month", period: fyPeriod(p.fy),
        sections: [
          sec("Write-offs and adjustments by month", [
            facts([
              { k: `Write-offs, ${p.fy} to date`, v: money(wo), n: `${pct(ratio(wo, nr))} of net revenue`, dr: dr("ledger", ["flow", "hospital"], "month", "amount", Object.assign({}, w, { flow: WO_FLOWS }), "writeoffs") },
              { k: "Denial write-offs", v: money(flowNode("Denial write-off").m.amount), n: `${pct(ratio(flowNode("Denial write-off").m.amount, nr))} of net revenue; dashboard KPI ${pct(kpi("denial_wo").value)}` },
              { k: "Bad debt", v: money(flowNode("Bad debt").m.amount), n: `${pct(ratio(flowNode("Bad debt").m.amount, nr))} of net revenue` },
              { k: "Charity care", v: money(flowNode("Charity care").m.amount), n: `${pct(ratio(flowNode("Charity care").m.amount, nr))} of net revenue` },
            ]),
            tableB(tbl),
            notes([
              "Amounts are adjustments posted to patient accounts in each month. HFMA's AR-7 (bad debt) and AR-8 (charity care) use income-statement amounts, which come from the general ledger close.",
              "Net revenue is by month of discharge or visit and ties to Insights.",
            ]),
          ], { short: "Adjustments" }),
        ],
      };
    },
  });

  // ===== Business office and denials =====================================================================================
  REPORTS.push({
    id: "ar-status", code: "RCM-ARS-01", title: "Receivables by status", aud: "bo", cad: "Weekly", orient: "wide",
    purpose: "Where every open dollar sits today, from not yet billed to with the payer, with the patient or in credit, by age.",
    params: () => [P.hospital(), P.fc()],
    build(p) {
      const B = dimValues("ar", "aging"), w = W(p), groupOf = (s) => (STATUS_GROUPS.find((g) => g[1].includes(s)) || ["Other"])[0];
      const recs = query("ar", ["status", "aging"], w, ["accounts", "balance"]).map((r) => (r.d._grp = groupOf(r.d.status), r));
      const root = tree(recs, ["_grp", "status"], "aging"), grand = root.m.balance || 0;
      const tbl = fromTree(root, {
        levels: ["_grp", "status"], head: "Where the account sits", labelW: 17, order: [STATUS_GROUPS.map((g) => g[0]), STATUS_GROUPS.flatMap((g) => g[1])], sub: subLc,
        cols: [M("accounts", "Accounts", "int", 6.5)].concat(B.map((b) => C(b, b, "usd", 7.3, (n) => cs(n, b, "balance"), { colVal: b })))
          .concat([C("tot", "Total", "usd", 8.4, (n) => n.m.balance), C("sh", "% of total", "pct", 5.6, (n) => ratio(n.m.balance, grand), { drill: false })]),
        total: "Total receivables", unit: "Dollars", flat: true, levelLabels: ["Group", "Status"], sheet: "By status",
        drill: { cube: "ar", rows: ["status", "hospital"], cols: "aging", measure: "balance", where: w, preset: "ar-status" },
        drillWhere: (n) => (n.dim === "_grp" ? { status: (STATUS_GROUPS.find((g) => g[0] === n.label) || [0, []])[1].slice() } : null),
      });
      const g = (name) => (root.kids.get(name) || { m: {} }).m.balance || 0;
      const st = (name) => total("ar", Object.assign({}, w, { status: (STATUS_GROUPS.find((x) => x[0] === name) || [0, []])[1] }), ["balance"]);
      return {
        subtitle: "Open receivables by status and days since service", period: `As of ${R().date(X.asOf)}`,
        sections: [
          sec("Receivables by status and age", [
            facts([
              { k: "Total receivables", v: money(grand), n: `${num(root.m.accounts)} accounts`, dr: dr("ar", ["status"], "aging", "balance", w, "ar-status") },
              { k: "With the payer", v: money(g("With the payer")), n: `${pct(ratio(g("With the payer"), grand), 0)} of the total`, dr: dr("ar", ["status", "payer"], "aging", "balance", Object.assign({}, w, { status: STATUS_GROUPS[1][1] })) },
              { k: "With the patient", v: money(g("With the patient")), n: `${pct(ratio(g("With the patient"), grand), 0)} of the total`, dr: dr("ar", ["status"], "aging", "balance", Object.assign({}, w, { status: STATUS_GROUPS[2][1] })) },
              { k: "Not yet billed", v: money(st("Not yet billed").balance), n: "Charges not posted, DNFB", dr: dr("ar", ["status", "hospital"], "aging", "balance", Object.assign({}, w, { status: STATUS_GROUPS[0][1] })) },
            ]),
            tableB(tbl),
            notes(["Status is where each open account sits on the as-of day. Aging counts days from discharge or the date of service. The total ties to the aged trial balance."]),
          ], { short: "By status" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "denials", code: "RCM-DEN-01", title: "Denials by payer and reason code", aud: "bo", cad: "Monthly", also: "weekly working copy", orient: "wide",
    purpose: "Denied, recovered, written-off and still-open dollars by payer, denial category and CARC, with a page for each payer.",
    params: () => [P.fy(), P.hospital(), P.fc(), { id: "pages", label: "New page for each payer", list: "page breaks", def: "yes", opts: [["yes", "Yes"], ["no", "No"]] }],
    build(p) {
      const w = W(p, { fiscal_year: [p.fy] }), ms = ["denials", "denied", "recovered", "written_off", "to_patient", "open_amt"];
      const cols = () => [M("denials", "Denials", "int", 6.5), M("denied", "Denied", "usd", 9.5), M("recovered", "Recovered", "usd", 9), M("written_off", "Written off", "usd", 9),
        M("to_patient", "To patient", "usd", 8), M("open_amt", "Still open", "usd", 9),
        C("rr", "Recovered %", "pct", 6.6, (n) => ratio(n.m.recovered, n.m.denied), { measure: "recovery_rate" }),
        C("wr", "Written off %", "pct", 6.6, (n) => ratio(n.m.written_off, n.m.denied), { measure: "writeoff_rate" })];
      const drill = { cube: "denials", rows: ["payer", "reason"], cols: "fiscal_year", measure: "denied", where: w, preset: "denials-payer-reason" };
      const sRoot = tree(query("denials", ["fin_class", "payer"], w, ms), ["fin_class", "payer"], null);
      const sTbl = fromTree(sRoot, { levels: ["fin_class", "payer"], head: "Financial class and payer", labelW: 20, order: [FC_ORDER, "-denied"], cols: cols(), total: "All payers", drill, unit: "Dollars", sheet: "Summary" });
      const levels = ["payer", "category", "reason"];
      const dRoot = tree(query("denials", levels, w, ms), levels, null);
      const dTbl = fromTree(dRoot, {
        levels, head: "Payer, category and reason code (CARC)", labelW: 26, order: ["-denied", "-denied", "-denied"], cols: cols(), total: "All payers", drill, sub: (n) => (n.level === 1 ? subLc(n) : `Total ${n.label}`),
        breakPerGroup: p.pages === "yes", groupName: "Payer", unit: "Dollars", flat: true, levelLabels: ["Payer", "Denial category", "Reason code (CARC)"],
      });
      const t = sRoot.m;
      const topPayer = sortKids(dRoot, "-denied")[0];
      const topReason = sortKids(tree(query("denials", ["reason"], w, ["denied", "denials"]), ["reason"], null), "-denied")[0];
      return {
        subtitle: "Payer denials by category and claim adjustment reason code", period: fyPeriod(p.fy),
        sections: [
          sec("Summary by payer", [
            facts([
              { k: "Denials", v: num(t.denials), n: `${money(t.denied)} denied`, dr: dr("denials", ["payer"], "fiscal_year", "denials", w, "denials-payer-reason") },
              { k: "Recovered", v: money(t.recovered), n: `${pct(ratio(t.recovered, t.denied))} of denied dollars`, dr: dr("denials", ["payer"], "fiscal_year", "recovered", w) },
              { k: "Written off", v: money(t.written_off), n: `${pct(ratio(t.written_off, t.denied))} of denied dollars`, dr: dr("denials", ["payer"], "fiscal_year", "written_off", w) },
              { k: "Still open", v: money(t.open_amt), n: topPayer ? `Most denied: ${topPayer.label}, ${money(topPayer.m.denied)}` : "", dr: dr("denials", ["payer"], "fiscal_year", "open_amt", w) },
            ]),
            tableB(sTbl),
            topReason ? notes([`The largest reason code is ${topReason.label}, with ${money(topReason.m.denied)} denied on ${num(topReason.m.denials)} denials.`]) : null,
          ], { short: "Summary" }),
          sec("Detail by payer, category and reason code", [
            tableB(dTbl),
            notes([
              "Denials are counted in the month the payer denied the claim, one row per denial. Recovered dollars were paid after a corrected claim or an appeal; written-off dollars were adjusted off; still-open dollars are in rework or awaiting the payer.",
              "Reason codes are the claim adjustment reason codes (CARC) on the 835 remittance, shown with their group code.",
            ]),
          ], { brk: true, short: "Detail" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "appeals", code: "RCM-APL-01", title: "Open denials near the appeal deadline", aud: "bo", cad: "Daily", orient: "wide", phi: true,
    purpose: "Every open denial whose appeal or corrected-claim deadline falls in the window, soonest first, with the next step and the dollars at stake.",
    params: () => [P.hospital(), P.payer(), { id: "win", label: "Deadline", def: "21", opts: [["7", "Within 7 days"], ["21", "Within 21 days"], ["od", "Overdue and within 21 days"]] }],
    windowDue: (p) => (p.win === "7" ? ["Due in 0–7 days"] : p.win === "od" ? ["Overdue", "Due in 0–7 days", "Due in 8–21 days"] : ["Due in 0–7 days", "Due in 8–21 days"]),
    listing(p) {
      const due = this.windowDue(p), f = { queue: DENIAL_QUEUES, due };
      if (p.hospital) f.hospital = [p.hospital];
      if (p.payer) f.payer = [p.payer];
      const maxDays = p.win === "7" ? 7 : 21, minDays = p.win === "od" ? -9999 : 0;
      return {
        what: "denials", req: { cube: "work", filters: f, sort: "deadline", dir: "asc", limit: LIST_N },
        map: (res) => rowObjs(res),
        sample: () => (X.D.work.items || []).filter((it) => DENIAL_QUEUES.includes(it.queue) && it.days_left <= maxDays && it.days_left >= minDays
          && (!p.hospital || R().facName(it.facility_code) === p.hospital) && (!p.payer || it.payer === p.payer))
          .sort((a, b) => (a.deadline < b.deadline ? -1 : 1)).slice(0, LIST_N)
          .map((it) => ({ item_id: it.item_id, account_id: it.account_id, patient_name: it.patient_name, queue: it.queue, hospital: R().facName(it.facility_code), payer: it.payer,
            service_desc: it.service_desc, reason: it.reason, next_step: it.next_step, deadline: it.deadline, days_left: it.days_left, amount: it.amount, expected_value: it.expected_value })),
        sampleReason: "Opened from a file, this listing uses the ranked work items in the dashboard data (the highest-priority items from each queue).",
      };
    },
    build(p, L) {
      const due = this.windowDue(p), w = { queue: DENIAL_QUEUES };
      if (p.hospital) w.hospital = [p.hospital];
      if (p.payer) w.payer = [p.payer];
      const D2 = dimValues("work", "due");
      const root = tree(query("work", ["queue", "due"], w, ["items", "amount", "expected_value"]), ["queue"], "due");
      const tbl = fromTree(root, {
        levels: ["queue"], head: "Denial work queue", labelW: 24, order: [DENIAL_QUEUES], show: (n) => n.label.replace(/^Denials - /, ""),
        cols: D2.map((d) => C(d, d.replace("Due in ", "").replace(" days", ""), "int", 6.5, (n) => cs(n, d, "items"), { colVal: d, hg: "Items by deadline" }))
          .concat([M("items", "Items", "int", 6.5), M("amount", "At stake", "usd", 9.5), M("expected_value", "Expected value", "usd", 9.5)]),
        total: "All denial queues", unit: "Dollars", sheet: "By queue",
        drill: { cube: "work", rows: ["team", "queue"], cols: "due", measure: "items", where: w, preset: "work-aging" },
      });
      const inWin = csum(root, due, "items"), atWin = csum(root, due, "amount");
      const short = (q) => String(q || "").replace(/^Denials - /, "").replace(/\s*\(.*\)$/, "");
      return {
        subtitle: "Open denials in the work queues by appeal or corrected-claim deadline", period: `Deadlines from ${R().date(X.asOf)}`,
        sections: [
          sec("Denial queues by deadline", [
            facts([
              { k: "Open denials in the queues", v: num(root.m.items), n: `${money(root.m.amount)} at stake`, dr: dr("work", ["team", "queue"], "due", "items", w, "work-aging") },
              { k: "Due in the window", v: num(inWin), n: `${money(atWin)} at stake`, dr: dr("work", ["queue"], "due", "items", Object.assign({}, w, { due }), "work-aging") },
              { k: "Already overdue", v: num(cs(root, "Overdue", "items")), n: `${money(cs(root, "Overdue", "amount"))} at stake`, dr: dr("work", ["queue"], "due", "items", Object.assign({}, w, { due: ["Overdue"] })) },
            ]),
            tableB(tbl),
          ], { short: "Summary" }),
          sec("Denials due in the window, soonest first", listingBlocks(L, {
            what: "denials", order: "soonest deadline first",
            note: "Deadlines are the payer's appeal or corrected-claim limit counted from the denial date.",
            table: (rows) => listTable({
              rows, group: (r) => (r.days_left < 0 ? "Overdue" : r.days_left <= 7 ? "Due in 0–7 days" : r.days_left <= 21 ? "Due in 8–21 days" : "Due later"),
              groupOrder: ["Overdue", "Due in 0–7 days", "Due in 8–21 days", "Due later"], groupName: "Deadline", sheet: "Denials due",
              cols: [{ key: "deadline", label: "Appeal by", type: "date", w: 7.5 }, { key: "days_left", label: "Days left", type: "days", w: 4.6 }, { key: "patient_name", label: "Patient", type: "text", w: 10 },
                { key: "account_id", label: "Account", type: "id", w: 8 }, { key: "payer", label: "Payer", type: "text", w: 7.5 }, { key: "hospital", label: "Hospital", type: "text", w: 9, fmt: hospShort },
                { key: "queue", label: "Queue", type: "text", w: 9, fmt: short }, { key: "reason", label: "Reason", type: "text", w: 13 }, { key: "next_step", label: "Next step", type: "text", w: 13 },
                { key: "amount", label: "At stake", type: "usd2", w: 7.5 }, { key: "expected_value", label: "Expected value", type: "usd2", w: 7.5 }],
              sum: ["amount", "expected_value"], span: 9, acct: acctOf,
            }),
          }), { phi: true, brk: true, short: "Listing" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "claims", code: "RCM-CLM-01", title: "Clean claim, rejection and denial rates by payer", aud: "bo", cad: "Monthly", orient: "wide",
    purpose: "First-pass results of original claims by payer and month, counting claims clean on first pass, rejected by the clearinghouse, denied by the payer and held for edits.",
    params: () => [P.fy(), P.hospital(), { id: "form", label: "Claim form", def: "", opts: [["", "837I and 837P"], ["837I", "837I, institutional"], ["837P", "837P, professional"]] }],
    build(p) {
      const w = W(p, { fiscal_year: [p.fy] });
      if (p.form) w.form = [p.form];
      const ms = ["claims", "clean", "rejected_n", "denied_n", "edited_n"];
      const cols = () => [M("claims", "Claims", "int", 8), M("clean", "Clean", "int", 7.5), C("cr", "Clean claim rate", "pct", 7, (n) => ratio(n.m.clean, n.m.claims), { measure: "clean_rate" }),
        M("rejected_n", "Rejected", "int", 7), C("rr", "Rejection rate", "pct", 7, (n) => ratio(n.m.rejected_n, n.m.claims), { measure: "rejection_rate" }),
        M("denied_n", "Denied", "int", 7), C("dr", "Denial rate", "pct", 7, (n) => ratio(n.m.denied_n, n.m.claims), { measure: "denial_rate" }),
        M("edited_n", "Held for edits", "int", 7), C("er", "Edit rate", "pct", 6.5, (n) => ratio(n.m.edited_n, n.m.claims), { drill: false })];
      const drill = { cube: "claims", rows: ["payer"], cols: "fiscal_year", measure: "clean_rate", where: w, preset: "clean-claims" };
      const pRoot = tree(query("claims", ["fin_class", "payer"], w, ms), ["fin_class", "payer"], null);
      const pTbl = fromTree(pRoot, { levels: ["fin_class", "payer"], head: "Financial class and payer", labelW: 18, order: [FC_ORDER, "-claims"], cols: cols(), total: "All payers", drill, unit: "Claims", flat: true, levelLabels: ["Financial class", "Payer"], sheet: "By payer" });
      const mRoot = tree(query("claims", ["month"], w, ms), ["month"], null);
      const mTbl = fromTree(mRoot, { levels: ["month"], head: "Month submitted", labelW: 18, order: ["alpha"], show: (n) => mLong(n.label), cols: cols(), total: `${p.fy} to date`, drill: Object.assign({}, drill, { rows: ["month"], cols: "payer" }), unit: "Claims", sheet: "By month" });
      const t = pRoot.m;
      const worst = sortKids(pRoot, "alpha").flatMap((g) => Array.from(g.kids.values())).filter((n) => n.m.claims > 1000).sort((a, b) => ratio(b.m.denied_n, b.m.claims) - ratio(a.m.denied_n, a.m.claims))[0];
      return {
        subtitle: "First-pass outcomes of original claims, by month submitted", period: fyPeriod(p.fy),
        sections: [
          sec("By payer", [
            facts([
              { k: "Original claims submitted", v: num(t.claims), dr: dr("claims", ["payer"], "fiscal_year", "claims", w, "clean-claims") },
              { k: "Clean claim rate", v: pct(ratio(t.clean, t.claims)), n: allHosp(p) && !p.form && p.fy === X.curFY ? `Dashboard KPI ${pct(kpi("clean_claim").value)}` : "", dr: dr("claims", ["payer"], "fiscal_year", "clean_rate", w, "clean-claims") },
              { k: "Rejection rate", v: pct(ratio(t.rejected_n, t.claims)), n: `${num(t.rejected_n)} rejected`, dr: dr("claims", ["payer"], "fiscal_year", "rejection_rate", w) },
              { k: "Denied on first pass", v: pct(ratio(t.denied_n, t.claims)), n: worst ? `Highest: ${worst.label}, ${pct(ratio(worst.m.denied_n, worst.m.claims))}` : "", dr: dr("claims", ["payer"], "fiscal_year", "denial_rate", w) },
            ]),
            tableB(pTbl),
          ], { short: "By payer" }),
          sec("By month", [
            tableB(mTbl),
            notes([
              "Clean means the claim passed the edits with no manual touch and was accepted and paid on first submission (HFMA CL-1). Rejected claims failed the clearinghouse or payer front-end edits; denied claims were adjudicated and denied in full or in part.",
              "Rates here are shares of original claims submitted. The dashboard's initial denial rate divides by claims adjudicated, so the two differ.",
            ]),
          ], { short: "By month" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "work", code: "RCM-WQ-01", title: "Work queue aging by team and queue", aud: "bo", cad: "Weekly", also: "daily inventory", orient: "wide",
    purpose: "Open work queue items by team and queue, by deadline and by age, with the dollars at stake and their expected value.",
    params: () => [P.hospital(), { id: "measure", label: "Count", def: "items", opts: [["items", "Items"], ["amount", "Dollars at stake"]] }],
    build(p) {
      const w = W(p), m = p.measure, t = m === "items" ? "int" : "usd";
      const due = dimValues("work", "due"), age = dimValues("work", "age");
      const ms = ["items", "amount", "expected_value"];
      const r1 = tree(query("work", ["team", "queue", "due"], w, ms), ["team", "queue"], "due");
      const r2 = tree(query("work", ["team", "queue", "age"], w, ms), ["team", "queue"], "age");
      const show = (n) => (n.level === 1 ? n.label : n.label);
      const t1 = fromTree(r1, {
        levels: ["team", "queue"], head: "Team and work queue", labelW: 26, order: ["-items", "-items"], show,
        cols: due.map((d) => C(d, d.replace("Due in ", "").replace(" days", ""), t, 6.6, (n) => cs(n, d, m), { colVal: d, hg: m === "items" ? "Items by deadline" : "Dollars by deadline", measure: m }))
          .concat([C("tot", "Total", t, 7, (n) => n.m[m], { measure: m })]).concat(m === "items" ? [M("amount", "At stake", "usd", 9), M("expected_value", "Expected value", "usd", 9)] : [M("items", "Items", "int", 6.5), M("expected_value", "Expected value", "usd", 9)]),
        total: "All queues", unit: m === "items" ? "Items; dollars" : "Dollars", flat: true, levelLabels: ["Team", "Work queue"], sheet: "By deadline",
        drill: { cube: "work", rows: ["team", "queue"], cols: "due", measure: m, where: w, preset: "work-aging" },
      });
      const t2 = fromTree(r2, {
        levels: ["team", "queue"], head: "Team and work queue", labelW: 26, order: ["-items", "-items"], show,
        cols: age.map((a) => C(a, a.replace(" days", ""), t, 8, (n) => cs(n, a, m), { colVal: a, hg: m === "items" ? "Items by age" : "Dollars by age", measure: m }))
          .concat([C("tot", "Total", t, 8, (n) => n.m[m], { measure: m }), C("old", "Over 90 days", "pct", 7, (n) => ratio(cs(n, age[age.length - 1], m), n.m[m]), { colVal: age[age.length - 1] })]),
        total: "All queues", unit: m === "items" ? "Items" : "Dollars", sheet: "By age",
        drill: { cube: "work", rows: ["team", "queue"], cols: "age", measure: m, where: w, preset: "work-aging" },
      });
      const od = cs(r1, "Overdue", "items"), d7 = cs(r1, "Due in 0–7 days", "items");
      const big = sortKids(r1, "-items")[0];
      return {
        subtitle: "Open items in the Epic work queues", period: `As of ${R().date(X.asOf)}`,
        sections: [
          sec("By team, queue and deadline", [
            facts([
              { k: "Open work items", v: num(r1.m.items), n: `${money(r1.m.amount)} at stake`, dr: dr("work", ["team", "queue"], "due", "items", w, "work-aging") },
              { k: "Overdue", v: num(od), n: `${pct(ratio(od, r1.m.items))} of items`, dr: dr("work", ["team", "queue"], "due", "items", Object.assign({}, w, { due: ["Overdue"] })) },
              { k: "Due in the next 7 days", v: num(d7), dr: dr("work", ["team", "queue"], "due", "items", Object.assign({}, w, { due: ["Due in 0–7 days"] })) },
              big ? { k: "Largest team inventory", v: num(big.m.items), n: big.label } : null,
            ]),
            tableB(t1),
          ], { short: "By deadline" }),
          sec("By team, queue and age", [
            tableB(t2),
            notes(["Each queue's deadline is the limit that matters for it, such as the payer's filing or appeal limit, the visit date for authorizations, the dispute window for underpayments or the next statement for patient balances. Age counts days since the item entered the queue.",
              "Expected value is the dollars at stake times the chance that working the item pays, the same figure Operational Intelligence ranks by."]),
          ], { short: "By age" }),
        ],
      };
    },
  });

  // ===== HIM, coding and CDI ==============================================================================================
  // DNFB hold reasons in the AR cube, largest first (the snapshot's list when the cubes have not loaded yet)
  const dnfbReasons = () => {
    const v = dimValues("ar", "hold_reason").filter((x) => x !== "Not on hold");
    return v.length ? v : Array.from(new Set((X.D.mid.reasons || []).map((r) => r.reason)));
  };
  REPORTS.push({
    id: "dnfb", code: "RCM-DNFB-01", title: "Discharged not final billed (DNFB)", aud: "him", cad: "Daily", also: "month-end snapshot", orient: "tall", phi: true,
    purpose: "Unbilled accounts by hold reason and hospital, the daily trend, and the oldest unbilled accounts on each hold for the coding and billing huddle.",
    params: () => [P.hospital(), { id: "reason", label: "Hold reason", def: "", opts: [["", "All hold reasons"]].concat(dnfbReasons().map((r) => [r, r])) }],
    listing(p) {
      const f = { status: ["Unbilled (DNFB)"] };
      if (p.hospital) f.hospital = [p.hospital];
      if (p.reason) f.hold_reason = [p.reason];
      return {
        what: "unbilled accounts", req: { cube: "ar", filters: f, sort: "days_since_service", dir: "desc", limit: LIST_N }, map: rowObjs,
        sample: () => sampleAr((a) => a.status === "Unbilled (DNFB)" && (!p.hospital || R().facName(a.fac) === p.hospital)).sort((a, b) => (b.days_since_service || 0) - (a.days_since_service || 0)).slice(0, LIST_N),
        sampleReason: `Opened from a file, this listing uses the sample accounts in the app${p.reason ? ", which carry no hold reason, so it covers every hold reason" : ""}. Open the app through its server to list every account.`,
      };
    },
    build(p, L) {
      const w = W(p, { status: ["Unbilled (DNFB)"] });
      if (p.reason) w.hold_reason = [p.reason];
      const facCode = Object.fromEntries((X.D.meta.facilities || []).map((f) => [f.name, f.code]));
      const oldest = {};
      (X.D.mid.reasons || []).forEach((r) => { oldest[`${r.reason}|${R().facName(r.facility_code)}`] = r.oldest; });
      const recs = query("ar", ["hold_reason", "hospital"], w, ["accounts", "balance"]).map((r) => { r.m.max_oldest = oldest[`${r.d.hold_reason}|${r.d.hospital}`] || 0; return r; });
      const root = tree(recs, ["hold_reason", "hospital"], null), grand = root.m.balance || 0;
      const order = sortKids(root, "-balance").map((n) => n.label);
      const tbl = fromTree(root, {
        levels: ["hold_reason", "hospital"], head: "Hold reason and hospital", labelW: 30, order: [order, X.hospitals], show: (n) => (n.level === 1 ? hospShort(n.label) : n.label), sub: subLc,
        cols: [M("accounts", "Accounts", "int", 10), M("balance", "Unbilled", "usd", 14),
          C("sh", "Share", "pct", 9, (n) => ratio(n.m.balance, grand), { drill: false }), C("old", "Oldest, days", "int", 10, (n) => n.m.max_oldest, { drill: false })],
        total: p.reason ? false : "All hold reasons", unit: "Dollars", flat: true, levelLabels: ["Hold reason", "Hospital"], sheet: "By hold reason",
        drill: { cube: "ar", rows: ["hold_reason", "hospital"], cols: "aging", measure: "balance", where: w },
      });
      const series = d3.rollups((X.D.mid.dnfb || []).filter((r) => !p.hospital || r.facility_code === facCode[p.hospital]), (v) => sumBy(v, (r) => r.dnfb_amt), (r) => r.date)
        .sort((a, b) => (a[0] < b[0] ? -1 : 1)).slice(-61);
      const fm = (X.D.fac_month || []).filter((r) => String(r.month).slice(0, 7) === X.asOfM && (!p.hospital || r.facility_code === facCode[p.hospital]));
      const days = p.hospital ? (fm[0] || {}).dnfb_days : kpi("dnfb_days").value;
      const topR = sortKids(root, "-balance")[0];
      return {
        subtitle: p.reason ? `Discharged accounts not yet final billed, on ${lcFirst(p.reason)}` : "Discharged accounts not yet final billed, by hold reason", period: `As of ${R().date(X.asOf)}`,
        sections: [
          sec("Unbilled by hold reason and hospital", [
            facts([
              { k: "Unbilled dollars", v: money(grand), n: `${num(root.m.accounts)} accounts`, dr: dr("ar", ["hold_reason", "hospital"], "aging", "balance", w) },
              { k: p.reason ? "DNFB days, all hold reasons" : "DNFB days", v: num(days, 1), n: kpi("dnfb_days").target_label || "" },
              !p.reason && topR ? { k: "Largest hold reason", v: money(topR.m.balance), n: `${topR.label}, ${pct(ratio(topR.m.balance, grand), 0)}`, dr: dr("ar", ["hospital"], "aging", "balance", Object.assign({}, w, { hold_reason: [topR.label] })) } : null,
              { k: "Oldest unbilled account", v: `${num(root.m.max_oldest)} days`, n: "Since discharge" },
            ]),
            tableB(tbl),
            notes(["Unbilled dollars are the open balances of accounts discharged and not yet final billed, from the receivables in Explore. The oldest account in each line comes from the daily DNFB snapshot."]),
          ], { short: "By hold reason" }),
          sec(`Unbilled dollars by day, last 60 days${p.reason ? ", all hold reasons" : ""}`, [
            chartB(170, (wd) => svgLine([{ name: p.hospital ? hospShort(p.hospital) : "All hospitals", pts: series.map(([d, v]) => ({ x: d, y: v })) }], { w: wd, h: 170, fmt: (v) => money(v), xfmt: (d) => R().dateShort(d) }), series.length > 1 ? `Unbilled dollars by day: ${money(series[series.length - 1][1])} on ${R().dateShort(series[series.length - 1][0])}, ${series[series.length - 1][1] >= series[0][1] ? "up" : "down"} from ${money(series[0][1])} on ${R().dateShort(series[0][0])}` : "Unbilled dollars by day"),
          ], { short: "Trend" }),
          sec("Oldest unbilled accounts by hold reason", listingBlocks(L, {
            what: "unbilled accounts", order: "oldest discharge first",
            note: "Each hold reason starts a new page; the coding, CDI and billing teams each take their own pages to the huddle.",
            table: (rows) => listTable({
              rows, group: (r) => r.hold_reason || "Hold reason not recorded", groupOrder: order, groupName: "Hold reason", breakPerGroup: true, sheet: "Oldest accounts",
              cols: [{ key: "account_id", label: "Account", type: "id", w: 10 }, { key: "patient_name", label: "Patient", type: "text", w: 13 }, { key: "hospital", label: "Hospital", type: "text", w: 10, fmt: hospShort },
                { key: "payer", label: "Payer", type: "text", w: 8 }, { key: "patient_class", label: "Class", type: "text", w: 9 }, { key: "service", label: "Service", type: "text", w: 20 },
                { key: "service_date", label: "Discharged", type: "date", w: 9.5 }, { key: "days_since_service", label: "Days", type: "days", w: 5 }, { key: "balance", label: "Unbilled", type: "usd2", w: 10.5 }],
              sum: ["balance"], span: 8, acct: acctOf,
            }),
          }), { phi: true, brk: true, short: "Oldest accounts" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "cmi", code: "RCM-CMI-01", title: "Case mix index and length of stay by service line", aud: "him", cad: "Monthly", orient: "tall",
    purpose: "Inpatient cases, case mix index, average length of stay and inpatient revenue by service line and hospital.",
    params: () => [P.fy(), P.hospital(), P.fc()],
    build(p) {
      const w = W(p, { fiscal_year: [p.fy], patient_class: ["Inpatient"] });
      const ms = ["ip_cases", "drg_weight_sum", "los_days", "gross_charges", "expected_payment"];
      const cols = () => [M("ip_cases", "Inpatient cases", "int", 9), C("cmi", "Case mix index", "num3", 8.5, (n) => ratio(n.m.drg_weight_sum, n.m.ip_cases), { measure: "cmi" }),
        C("alos", "Average stay, days", "num1", 8.5, (n) => ratio(n.m.los_days, n.m.ip_cases), { measure: "alos" }), M("los_days", "Inpatient days", "int", 9),
        M("gross_charges", "Gross charges", "usdk", 10), M("expected_payment", "Net revenue", "usdk", 10)];
      const drill = { cube: "service", rows: ["service_line"], cols: "hospital", measure: "cmi", where: w, preset: "cmi" };
      const sRoot = tree(query("service", ["service_line"], w, ms), ["service_line"], null);
      const sTbl = fromTree(sRoot, { levels: ["service_line"], head: "Service line", labelW: 22, order: ["-ip_cases"], keep: (n) => n.m.ip_cases > 0, cols: cols(), total: "All service lines", drill, unit: "Thousands of dollars for charges and revenue", flat: true, levelLabels: ["Service line"], sheet: "By service line" });
      const hRoot = tree(query("service", ["hospital"], w, ms), ["hospital"], null);
      const hTbl = fromTree(hRoot, { levels: ["hospital"], head: "Hospital", labelW: 22, order: [X.hospitals], show: (n) => hospShort(n.label), cols: cols(), total: "All hospitals", drill: Object.assign({}, drill, { rows: ["hospital"], cols: "service_line" }), unit: "Thousands of dollars for charges and revenue", sheet: "By hospital" });
      const t = sRoot.m, cmi = ratio(t.drg_weight_sum, t.ip_cases);
      const hi = sortKids(sRoot, "-ip_cases").filter((n) => n.m.ip_cases >= 200).sort((a, b) => ratio(b.m.drg_weight_sum, b.m.ip_cases) - ratio(a.m.drg_weight_sum, a.m.ip_cases))[0];
      return {
        subtitle: "Inpatient discharges, MS-DRG weights and days", period: fyPeriod(p.fy),
        sections: [
          sec("By service line", [
            facts([
              { k: "Case mix index", v: num(cmi, 3), n: allHosp(p) && !p.fc && p.fy === X.curFY ? `Dashboard KPI ${num(kpi("cmi").value, 3)}` : "", dr: dr("service", ["service_line"], "hospital", "cmi", w, "cmi") },
              { k: "Inpatient cases", v: num(t.ip_cases), dr: dr("service", ["service_line"], "hospital", "ip_cases", w) },
              { k: "Average length of stay", v: `${num(ratio(t.los_days, t.ip_cases), 2)} days`, dr: dr("service", ["service_line"], "hospital", "alos", w) },
              hi ? { k: "Highest case mix, 200 cases or more", v: num(ratio(hi.m.drg_weight_sum, hi.m.ip_cases), 3), n: hi.label } : null,
            ]),
            tableB(sTbl),
          ], { short: "Service lines" }),
          sec("By hospital", [
            tableB(hTbl),
            notes(["Case mix index is the sum of MS-DRG relative weights divided by inpatient discharges, excluding normal newborns (DRG 795), as in HFMA FM-5. Average length of stay is inpatient days over discharges. Charges and net revenue are for inpatient accounts only."]),
          ], { short: "Hospitals" }),
        ],
      };
    },
  });

  // ===== Patient access ===================================================================================================
  REPORTS.push({
    id: "auth", code: "RCM-AUTH-01", title: "Authorizations needed in the next 21 days", aud: "pa", cad: "Daily", orient: "wide", phi: true,
    purpose: "Scheduled visits for the next three weeks by authorization status, and every visit that still needs an authorization, by visit date.",
    params: () => [P.hospital(), { id: "status", label: "Authorization", def: "", opts: [["", "Not started or pending"], ["Authorization not started", "Not started"], ["Authorization submitted, pending", "Submitted, pending"]] }],
    listing(p) {
      const f = { queue: [AUTH_QUEUE] };
      if (p.hospital) f.hospital = [p.hospital];
      const st = { "Authorization not started": "Not started", "Authorization submitted, pending": "Submitted, pending" };
      return {
        what: "visits", req: { cube: "work", filters: f, sort: "deadline", dir: "asc", limit: LIST_N }, map: rowObjs,
        sample: () => (X.D.sched.rows || []).filter((r) => /not started|pending/i.test(r.auth_status_today) && (!p.hospital || R().facName(r.facility_code) === p.hospital))
          .sort((a, b) => (a.service_date < b.service_date ? -1 : 1)).map((r) => ({
            account_id: r.case_id, patient_name: r.patient_name, hospital: R().facName(r.facility_code), payer: (X.payers.find((x) => x.id === r.payer_id) || {}).short || r.payer_name,
            service_desc: r.proc_desc || r.drg_name, reason: r.auth_status_today === "Not started" ? "Authorization not started" : "Authorization submitted, pending",
            next_step: r.auth_status_today === "Not started" ? "Submit the authorization request" : "Follow up the pending request", deadline: r.service_date,
            days_left: daysBetween(X.asOf, r.service_date), amount: r.expected_allowed, expected_value: r.at_risk_amt })).slice(0, LIST_N),
        sampleReason: "Opened from a file, this listing uses the 250 highest-risk scheduled visits in the dashboard data.",
        statusMap: st,
      };
    },
    build(p, L) {
      const rows = X.D.sched.by_day || [], st = ["Approved", "Not required", "Not started", "Submitted, pending"];
      const recs = rows.map((r) => ({ d: { _week: weekOf(r.service_date), _day: r.service_date }, m: { [r.auth_status_today]: r.n, visits: r.n } }));
      const root = tree(recs, ["_week", "_day"], null);
      const weeks = Array.from(new Set(rows.slice().sort((a, b) => (a.service_date < b.service_date ? -1 : 1)).map((r) => weekOf(r.service_date))));
      const tbl = fromTree(root, {
        levels: ["_week", "_day"], head: "Visit date", labelW: 18, order: [weeks, "alpha"], show: (n) => (n.level === 1 ? dayLabel(n.label) : n.label), sub: (n) => `Total, ${lcFirst(n.label)}`,
        cols: st.map((s) => C(s, s, "int", 9, (n) => n.m[s] || 0, { hg: "Visits by authorization status today" }))
          .concat([C("v", "Visits", "int", 8, (n) => n.m.visits), C("need", "Need an authorization", "int", 10, (n) => (n.m["Not started"] || 0) + (n.m["Submitted, pending"] || 0))]),
        total: "Next 21 days", unit: "Visits, all hospitals", sheet: "By day",
      });
      const bs = X.D.sched.by_status || [], need = bs.filter((b) => /not started|pending/i.test(b.auth_status_today));
      const wq = query("work", [], { queue: [AUTH_QUEUE] }, ["items", "amount", "expected_value"])[0] || { m: {} };
      return {
        subtitle: "Scheduled services that need payer authorization", period: `Visits from ${R().date(addDay(X.asOf, 1))} to ${R().date(addDay(X.asOf, 21))}`,
        sections: [
          sec("Scheduled visits by day and authorization status", [
            facts([
              { k: "Visits scheduled", v: num(sumBy(bs, (b) => b.n)), n: "Next 21 days, all hospitals" },
              { k: "Need an authorization", v: num(sumBy(need, (b) => b.n)), n: `${num(sumBy(need.filter((b) => /not started/i.test(b.auth_status_today)), (b) => b.n))} not started`, dr: dr("work", ["hospital", "payer"], "due", "items", { queue: [AUTH_QUEUE] }) },
              { k: "Expected payment at risk", v: money(sumBy(need, (b) => b.risk)), n: "Expected payment times the chance the authorization is missing" },
              { k: "In the authorization queue", v: num(wq.m.items), n: `${money(wq.m.amount)} expected payment`, dr: dr("work", ["hospital", "payer"], "due", "amount", { queue: [AUTH_QUEUE] }) },
            ]),
            tableB(tbl),
            notes(["Counts come from the scheduling system for all seven hospitals; the hospital parameter applies to the listing that follows."]),
          ], { short: "By day" }),
          sec("Visits that still need an authorization", listingBlocks(L, {
            what: "visits", order: "soonest visit first",
            filter: (r) => !p.status || r.reason === p.status,
            note: "At stake is the expected payment for the visit; expected loss is that amount times the chance the authorization is missing.",
            table: (rs) => listTable({
              rows: rs, group: (r) => dayLabel(r.deadline), groupName: "Visit date", sheet: "Visits",
              cols: [{ key: "patient_name", label: "Patient", type: "text", w: 11 }, { key: "account_id", label: "Visit", type: "id", w: 7.5 }, { key: "hospital", label: "Hospital", type: "text", w: 10, fmt: hospShort },
                { key: "payer", label: "Payer", type: "text", w: 8 }, { key: "service_desc", label: "Service", type: "text", w: 20 }, { key: "reason", label: "Status", type: "text", w: 12, fmt: (s) => String(s || "").replace(/^Authorization /, "") },
                { key: "next_step", label: "Next step", type: "text", w: 14 }, { key: "amount", label: "At stake", type: "usd2", w: 8 }, { key: "expected_value", label: "Expected loss", type: "usd2", w: 8 }],
              sum: ["amount", "expected_value"], span: 7, acct: (r) => ({ id: r.account_id, fb: { patient_name: r.patient_name, service_desc: r.service_desc, payer: r.payer, service_date: r.deadline, reason: r.reason } }),
            }),
          }), { phi: true, brk: true, short: "Visits" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "front-end", code: "RCM-FED-01", title: "Front-end denials by hospital and reason", aud: "pa", cad: "Monthly", orient: "tall",
    purpose: "Denials owned by patient access (registration, eligibility, authorization and financial clearance) by reason, hospital and month.",
    params: () => [P.fy(), P.hospital()],
    build(p) {
      const w = W(p, { fiscal_year: [p.fy], owner: FRONT_OWNERS }), ms = ["denials", "denied", "recovered", "written_off"];
      const cols = () => [M("denials", "Denials", "int", 8), M("denied", "Denied", "usd", 11), M("recovered", "Recovered", "usd", 11), M("written_off", "Written off", "usd", 11),
        C("wr", "Written off %", "pct", 8, (n) => ratio(n.m.written_off, n.m.denied), { measure: "writeoff_rate" })];
      const drill = { cube: "denials", rows: ["owner", "reason"], cols: "fiscal_year", measure: "denied", where: w };
      const oRoot = tree(query("denials", ["owner", "reason"], w, ms), ["owner", "reason"], null);
      const oTbl = fromTree(oRoot, { levels: ["owner", "reason"], head: "Owning team and reason code", labelW: 30, order: [FRONT_OWNERS, "-denied"], cols: cols(), total: "All front-end denials", drill, unit: "Dollars", flat: true, levelLabels: ["Owning team", "Reason code"], sheet: "By reason" });
      const hRoot = tree(query("denials", ["hospital"], w, ms), ["hospital"], null);
      const hTbl = fromTree(hRoot, { levels: ["hospital"], head: "Hospital", labelW: 30, order: [X.hospitals], show: (n) => hospShort(n.label), cols: cols(), total: "All hospitals", drill: Object.assign({}, drill, { rows: ["hospital", "reason"] }), unit: "Dollars", sheet: "By hospital" });
      const mRoot = tree(query("denials", ["month"], w, ms), ["month"], null);
      const mTbl = fromTree(mRoot, { levels: ["month"], head: "Month denied", labelW: 30, order: ["alpha"], show: (n) => mLong(n.label), cols: cols(), total: `${p.fy} to date`, drill: Object.assign({}, drill, { rows: ["month"], cols: "owner" }), unit: "Dollars", sheet: "By month" });
      const all = total("denials", W(p, { fiscal_year: [p.fy] }), ["denied"]).denied, t = oRoot.m;
      return {
        subtitle: "Denials for registration, eligibility, authorization and financial clearance", period: fyPeriod(p.fy),
        sections: [
          sec("By owning team and reason", [
            facts([
              { k: "Front-end denials", v: num(t.denials), n: `${money(t.denied)} denied`, dr: dr("denials", ["owner", "reason"], "fiscal_year", "denials", w) },
              { k: "Share of all denied dollars", v: pct(ratio(t.denied, all)), n: `of ${money(all)}` },
              { k: "Written off", v: money(t.written_off), n: `${pct(ratio(t.written_off, t.denied))} of front-end denied dollars`, dr: dr("denials", ["owner", "reason"], "fiscal_year", "written_off", w) },
            ]),
            tableB(oTbl),
          ], { short: "By reason" }),
          sec("By hospital", [tableB(hTbl)], { short: "Hospitals" }),
          sec("By month", [tableB(mTbl), notes([
            "The owning team follows from the reason code, and eligibility and registration, prior authorization and financial clearance denials belong to patient access.",
            `${pct(ratio(total("denials", Object.assign({}, w, { preventable: ["Preventable"] }), ["denied"]).denied, t.denied), 0)} of these denied dollars carry a reason code marked preventable.`,
          ])], { short: "Months" }),
        ],
      };
    },
  });

  // ===== Managed care =====================================================================================================
  function payerRecs(fc) {
    return (X.D.payers || []).filter((r) => !fc || r.fin_class === fc).map((r) => ({
      d: { fin_class: r.fin_class, payer: r.short },
      m: { claims: r.claims, nr: r.net_revenue, dcl: r.denial_rate * r.claims, damt: r.denied_amt, dtp: r.days_to_pay * r.claims, ucl: r.underpaid_rate * r.claims, uamt: r.underpaid_amt,
        aow: r.appeal_overturn * r.claims, bar: r.billed_ar, ar90: r.ar_over_90 * r.billed_ar, ncr: r.net_collection_rate * r.claims, tf: r.timely_filing_days },
    }));
  }
  REPORTS.push({
    id: "scorecard", code: "RCM-PSC-01", title: "Payer scorecard", aud: "mc", cad: "Quarterly", also: "monthly", orient: "wide",
    purpose: "Each payer's claims, net revenue, denials, days to pay, underpayments, appeals won, aged AR and collection rate, with thirteen months of denial rates.",
    params: () => [P.fc()],
    build(p) {
      const root = tree(payerRecs(p.fc), ["fin_class", "payer"], null);
      const fyw = { fiscal_year: [X.curFY] };
      const tbl = fromTree(root, {
        levels: ["fin_class", "payer"], head: "Financial class and payer", labelW: 15, order: [FC_ORDER, "-nr"],
        cols: [
          C("claims", "Claims", "int", 6.6, (n) => n.m.claims, { cube: "claims", measure: "claims" }), C("nr", "Net revenue", "usd", 9, (n) => n.m.nr, { cube: "revenue", measure: "expected_payment" }),
          C("dr", "Denial rate", "pct", 6, (n) => ratio(n.m.dcl, n.m.claims), { cube: "claims", measure: "denial_rate" }), C("damt", "Denied", "usd", 8.4, (n) => n.m.damt, { cube: "denials", measure: "denied" }),
          C("dtp", "Days to pay", "num1", 5.4, (n) => ratio(n.m.dtp, n.m.claims), { drill: false }), C("ur", "Underpaid", "pct", 5.6, (n) => ratio(n.m.ucl, n.m.claims), { drill: false }),
          C("uamt", "Underpaid dollars", "usd", 7.6, (n) => n.m.uamt, { cube: "work", measure: "amount", where: { queue: ["Underpayments - Contract variance"] } }),
          C("ao", "Appeals won", "pct", 5.6, (n) => ratio(n.m.aow, n.m.claims), { drill: false }), C("bar", "Billed AR", "usd", 8.4, (n) => n.m.bar, { cube: "ar", measure: "balance" }),
          C("a90", "AR over 90", "pct", 5.6, (n) => ratio(n.m.ar90, n.m.bar), { drill: false }), C("ncr", "Net collection", "pct", 6, (n) => ratio(n.m.ncr, n.m.claims), { drill: false }),
          C("tf", "Filing limit, days", "int", 5.6, (n) => (n.level === 1 ? n.m.tf : null), { drill: false }),
        ],
        total: "All payers", unit: "Fiscal year to date; rates for groups are weighted by claims", flat: true, levelLabels: ["Financial class", "Payer"], sheet: "Scorecard",
        drill: { cube: "claims", rows: ["payer"], cols: "fiscal_year", measure: "claims", where: fyw, preset: "clean-claims" },
      });
      // Twelve months of initial denial rates (payer series on the dashboard)
      const km = kmSorted(), ms13 = km.slice(-13).map((r) => String(r.month).slice(0, 7));
      const recs = (X.D.payers || []).filter((r) => !p.fc || r.fin_class === p.fc).map((r) => ({ d: { fin_class: r.fin_class, payer: r.short }, m: Object.fromEntries((r.spark || []).map((s) => [String(s.m).slice(0, 7), s.v])) }));
      const tRoot = tree(recs, ["fin_class", "payer"], null);
      const tTbl = fromTree(tRoot, {
        levels: ["fin_class", "payer"], head: "Financial class and payer", labelW: 14, order: [FC_ORDER, "alpha"], single: false, sub: () => "", total: false,
        cols: ms13.map((m) => C(m, mCol(m), "pct", 6.2, (n) => (n.level === 1 ? n.m[m] : null), { drill: false })), unit: "Initial denial rate", sheet: "Denial rate trend",
        memo: [{ label: "All payers", cells: ms13.map((m) => (kmAt(m) || {}).initial_denial_rate), types: ms13.map(() => "pct") }],
      });
      tTbl.rows = tTbl.rows.filter((r) => r.k !== "s0");
      const t = root.m;
      const worst = Array.from(root.kids.values()).flatMap((g) => Array.from(g.kids.values())).filter((n) => n.m.claims > 5000).sort((a, b) => ratio(b.m.dcl, b.m.claims) - ratio(a.m.dcl, a.m.claims))[0];
      return {
        subtitle: "Payer performance this fiscal year", period: `${X.curFY} to date, through ${R().date(X.asOf)}`,
        sections: [
          sec("Scorecard", [
            facts([
              { k: "Net revenue", v: money(t.nr), n: `${num(t.claims)} claims`, dr: dr("revenue", ["fin_class", "payer"], "hospital", "expected_payment", fyw, "payer-mix") },
              { k: "Denial rate, all payers", v: pct(ratio(t.dcl, t.claims)), n: worst ? `Highest: ${worst.label}, ${pct(ratio(worst.m.dcl, worst.m.claims))}` : "", dr: dr("claims", ["payer"], "fiscal_year", "denial_rate", fyw, "clean-claims") },
              { k: "Days to pay", v: num(ratio(t.dtp, t.claims), 1), n: "Weighted by claims" },
              { k: "Billed AR over 90 days", v: pct(ratio(t.ar90, t.bar)), n: `of ${money(t.bar)} billed AR`, dr: dr("ar", ["payer"], "aging", "balance", {}, "atb") },
            ]),
            tableB(tbl),
            notes(["Denial rate is denied claims over claims adjudicated; days to pay is the median from submission to payment; underpaid is the share of paid claims paid below the contract; appeals won is the share of appealed denials overturned; net collection is payments over expected payment."]),
          ], { short: "Scorecard" }),
          sec("Initial denial rate by month", [tableB(tTbl), notes(["Monthly initial denial rate for each payer, the series behind the payer charts on Insights."])], { brk: true, short: "Trend" }),
        ],
      };
    },
  });

  const QUARTERS = () => {
    const out = [];
    X.fys.slice().reverse().forEach((fy) => [1, 2, 3, 4].forEach((q) => {
      const ms = fyMonths(fy).slice((q - 1) * 3, q * 3).filter((m) => X.months.includes(m));
      if (ms.length === 3 || ms.includes(X.asOfM)) out.push({ id: `${fy}-Q${q}`, fy, q, ms, label: `${fy} Q${q}${ms.includes(X.asOfM) ? ", to date" : ""} (${ms.length > 1 ? `${MON[mParts(ms[0])[1] - 1]} to ` : ""}${mLabel(ms[ms.length - 1])})` });
    }));
    return out.reverse();
  };
  REPORTS.push({
    id: "joc", code: "RCM-JOC-01", title: "Payer joint operating committee packet", aud: "mc", cad: "Quarterly", orient: "tall", phi: true, phiScope: "appendix",
    purpose: "The packet for the quarterly meeting with one payer, with its scorecard, thirteen-month trends, top denial reasons, open issues and an appendix of claim examples.",
    params: () => {
      const qs = QUARTERS(), lastFull = qs.find((q) => !q.ms.includes(X.asOfM)) || qs[0];
      return [P.payer(false, true), { id: "qtr", label: "Quarter", def: lastFull ? lastFull.id : "", opts: qs.map((q) => [q.id, q.label]) }];
    },
    topReasons(p) {
      const q = QUARTERS().find((x) => x.id === p.qtr) || QUARTERS()[0];
      const r = tree(query("denials", ["reason"], { payer: [p.payer], month: q.ms }, ["denied", "denials"]), ["reason"], null);
      return { q, top: sortKids(r, "-denied").slice(0, 3).map((n) => n.label) };
    },
    listing(p) {
      const { q, top } = this.topReasons(p);
      return {
        what: "claim examples", req: { cube: "denials", filters: { payer: [p.payer], month: q.ms, reason: top }, sort: "denied", dir: "desc", limit: 30 }, map: rowObjs,
        sample: () => {
          const name = (X.payers.find((x) => x.short === p.payer) || {}).name;
          return sampleAr((a) => a.payer === name && /denied/i.test(a.status)).slice(0, 30).map((r) => Object.assign(r, { denial_id: "", denial_date: "", category: "", reason: top[0] || "", status: r.status, denied: r.balance, recovered: 0 }));
        },
      };
    },
    build(p, L) {
      const { q, top } = this.topReasons(p);
      const pay = X.payers.find((x) => x.short === p.payer) || { short: p.payer, name: p.payer, id: null };
      const prow = (X.D.payers || []).find((r) => r.short === p.payer) || {};
      const allP = X.D.payers || [];
      const wq = { month: q.ms }, wp = { payer: [p.payer], month: q.ms };
      const cl = total("claims", wp, ["claims", "clean", "denied_n"]), clA = total("claims", wq, ["claims", "clean", "denied_n"]);
      const dn = total("denials", wp, ["denials", "denied", "recovered", "written_off"]), dnA = total("denials", wq, ["denials", "denied", "recovered", "written_off"]);
      const nr = total("revenue", wp, ["expected_payment"]).expected_payment, nrA = total("revenue", wq, ["expected_payment"]).expected_payment;
      const ca = total("ledger", Object.assign({ kind: ["Cash"] }, wp), ["amount"]).amount, caA = total("ledger", Object.assign({ kind: ["Cash"] }, wq), ["amount"]).amount;
      const wavg = (k) => ratio(sumBy(allP, (r) => (r[k] || 0) * r.claims), sumBy(allP, (r) => r.claims));
      const billedA = sumBy(allP, (r) => r.billed_ar), ar90A = ratio(sumBy(allP, (r) => r.ar_over_90 * r.billed_ar), billedA);
      const share = (a, b) => ratio(a, b);
      const qn = `Q${q.q}`;
      const sc = handTable({
        head: "Measure", labelW: 34, sheet: "Scorecard",
        cols: [C("per", "Period", "text", 13), C("p", pay.short, "", 13), C("a", "All payers", "", 13), C("d", "Difference", "text", 13, null, { align: "r" })],
        rows: [
          ["Claims submitted", qn, "int", cl.claims, clA.claims, null, dr("claims", ["payer"], "month", "claims", wp)],
          ["Share of all claims", qn, "pct", share(cl.claims, clA.claims), 1, null],
          ["Clean claim rate", qn, "pct", ratio(cl.clean, cl.claims), ratio(clA.clean, clA.claims), "pts", dr("claims", ["payer"], "month", "clean_rate", wp)],
          ["Denied on first pass", qn, "pct", ratio(cl.denied_n, cl.claims), ratio(clA.denied_n, clA.claims), "pts", dr("claims", ["payer"], "month", "denial_rate", wp)],
          ["Denied dollars", qn, "usd", dn.denied, dnA.denied, null, dr("denials", ["reason"], "month", "denied", wp)],
          ["Recovered share of denied dollars", qn, "pct", ratio(dn.recovered, dn.denied), ratio(dnA.recovered, dnA.denied), "pts", dr("denials", ["reason"], "month", "recovery_rate", wp)],
          ["Written-off share of denied dollars", qn, "pct", ratio(dn.written_off, dn.denied), ratio(dnA.written_off, dnA.denied), "pts", dr("denials", ["reason"], "month", "writeoff_rate", wp)],
          ["Net revenue", qn, "usd", nr, nrA, null, dr("revenue", ["hospital"], "month", "expected_payment", wp)],
          ["Cash collected", qn, "usd", ca, caA, null, dr("ledger", ["flow"], "month", "amount", Object.assign({ kind: ["Cash"] }, wp))],
          ["Days to pay", "FYTD", "num1", prow.days_to_pay, wavg("days_to_pay"), "num"],
          ["Underpaid share of paid claims", "FYTD", "pct", prow.underpaid_rate, wavg("underpaid_rate"), "pts"],
          ["Appeals won", "FYTD", "pct", prow.appeal_overturn, wavg("appeal_overturn"), "pts"],
          ["Billed AR", "Today", "usd", prow.billed_ar, billedA, null, dr("ar", ["status"], "aging", "balance", { payer: [p.payer] }, "atb")],
          ["Billed AR over 90 days", "Today", "pct", prow.ar_over_90, ar90A, "pts"],
          ["Net collection rate", "FYTD", "pct", prow.net_collection_rate, wavg("net_collection_rate"), "pts"],
          ["Timely filing limit, days", "Contract", "int", prow.timely_filing_days, null, null],
        ].map(([label, per, f, a, b, diff, d]) => {
          const dv = diff && isNum(a) && isNum(b) ? a - b : null;
          return { k: "d", label, cells: [per, a, b, diff === "pts" && isNum(dv) ? `${dv >= 0 ? "+" : "−"}${Math.abs(dv * 100).toFixed(1)} pts` : diff === "num" && isNum(dv) ? `${dv >= 0 ? "+" : "−"}${Math.abs(dv).toFixed(1)}` : ""], types: ["text", f, f, "text"], dr: d ? [null, d, null, null] : null };
        }),
      });
      // Trends: thirteen months ending with the quarter
      const end = q.ms[q.ms.length - 1], ms13 = Array.from({ length: 13 }, (_, i) => addM(end, i - 12)).filter((m) => X.months.includes(m));
      const tr = (cid, w, mset) => tree(query(cid, ["month"], Object.assign({}, w, { month: ms13 }), mset), [], "month");
      const tCl = tr("claims", { payer: [p.payer] }, ["claims", "denied_n"]), tDn = tr("denials", { payer: [p.payer] }, ["denied"]);
      const tCa = tr("ledger", { payer: [p.payer], kind: ["Cash"] }, ["amount"]), tNr = tr("revenue", { payer: [p.payer] }, ["expected_payment"]);
      const spark = Object.fromEntries((prow.spark || []).map((s) => [String(s.m).slice(0, 7), s.v]));
      const trendTbl = handTable({
        head: "Month", labelW: 16, unit: "Dollars", sheet: "Trends",
        cols: [C("c", "Claims", "int", 10), C("dn", "Denied claims", "int", 10), C("dr", "Denial rate", "pct", 9), C("all", "All payers", "pct", 9), C("dd", "Denied dollars", "usd", 13), C("cash", "Cash", "usd", 13), C("nr", "Net revenue", "usd", 13)],
        rows: ms13.map((m) => ({
          k: "d", label: mLabel(m),
          cells: [cs(tCl, m, "claims"), cs(tCl, m, "denied_n"), spark[m] != null ? spark[m] : ratio(cs(tCl, m, "denied_n"), cs(tCl, m, "claims")), (kmAt(m) || {}).initial_denial_rate, cs(tDn, m, "denied"), cs(tCa, m, "amount"), cs(tNr, m, "expected_payment")],
          dr: [dr("claims", ["payer"], "month", "claims", { payer: [p.payer], month: [m] }), null, null, null, dr("denials", ["reason"], "month", "denied", { payer: [p.payer], month: [m] }), dr("ledger", ["flow"], "month", "amount", { payer: [p.payer], month: [m], kind: ["Cash"] }), dr("revenue", ["hospital"], "month", "expected_payment", { payer: [p.payer], month: [m] })],
        })),
      });
      const rr = tree(query("denials", ["reason"], wp, ["denials", "denied", "recovered", "written_off", "open_amt"]), ["reason"], null);
      const kids = sortKids(rr, "-denied"), top10 = kids.slice(0, 10), rest = kids.slice(10);
      const restM = {};
      rest.forEach((n) => addInto(restM, n.m));
      const rcols = [C("n", "Denials", "int", 8, (m) => m.denials), C("d", "Denied", "usd", 11, (m) => m.denied), C("r", "Recovered", "usd", 11, (m) => m.recovered), C("w", "Written off", "usd", 11, (m) => m.written_off), C("o", "Still open", "usd", 10, (m) => m.open_amt), C("rr", "Recovered %", "pct", 8, (m) => ratio(m.recovered, m.denied))];
      const reasonTbl = handTable({
        head: "Reason code (CARC)", labelW: 36, unit: "Dollars", sheet: "Top reasons",
        cols: rcols.map((c) => C(c.key, c.label, c.type, c.w)),
        rows: top10.map((n) => ({ k: "d", label: n.label, cells: rcols.map((c) => c.get(n.m)), dr: rcols.map((c, i) => (i < 5 ? dr("denials", ["reason"], "month", ["denials", "denied", "recovered", "written_off", "open_amt"][i], Object.assign({}, wp, { reason: [n.label] })) : null)) }))
          .concat(rest.length ? [{ k: "d", label: `All other reasons (${rest.length})`, cells: rcols.map((c) => c.get(restM)) }] : [])
          .concat([{ k: "t", label: `All ${pay.short} denials, ${qn}`, cells: rcols.map((c) => c.get(rr.m)), dr: [dr("denials", ["reason"], "month", "denials", wp), dr("denials", ["reason"], "month", "denied", wp), null, null, null, null] }]),
      });
      const ap = (X.D.denials.appeals || []).filter((a) => a.payer_id === pay.id);
      const apTbl = ap.length ? handTable({
        head: "Denial category", labelW: 36, unit: "Appeals decided since July 2024", sheet: "Appeals",
        cols: [C("n", "Appeals", "int", 10), C("w", "Won", "int", 10), C("r", "Overturn rate", "pct", 10), C("a", "Appealed", "usd", 12), C("rec", "Recovered", "usd", 12)],
        rows: ap.slice().sort((a, b) => b.amt - a.amt).map((a) => ({ k: "d", label: a.category, cells: [a.n, a.won, a.overturn_rate, a.amt, a.rec] })),
      }) : null;
      const drift = ((X.D.models.drift || {}).alerts || []).filter((a) => a.payer_id === pay.id);
      const under = ((X.D.models.under || {}).patterns || []).filter((u) => u.payer_id === pay.id);
      const slow = ((X.D.models.drift || {}).slow || []).filter((s) => s.payer_id === pay.id);
      const issues = [];
      drift.forEach((a) => issues.push(`${cap(a.category.toLowerCase())} denials on ${a.label.replace(/^[^,]+,\s*/, "")} claims rose to ${pct(a.recent_rate)} from ${pct(a.baseline_rate)} and were first flagged on ${R().date(a.first_detected)}, with ${money(a.excess_denied)} denied above the baseline.`));
      under.forEach((u) => issues.push(`${pay.short} paid ${pct(u.recent_rate)} of ${u.patient_class.toLowerCase()} claims below the contract from ${R().date(u.since)}, against ${pct(u.baseline_rate)} before, leaving ${money(u.variance)} short on ${num(u.claims)} claims.`));
      slow.forEach((s) => issues.push(`Days to pay rose to ${num(s.recent_days)} from ${num(s.baseline_days)}, first flagged ${R().date(s.first_detected)}.`));
      if (prow.timely_filing_days) issues.push(`The contract allows ${num(prow.timely_filing_days)} days to file. ${pay.short} carries ${pct(prow.ar_over_90)} of its billed AR more than 90 days from service.`);
      const tp = q.label.replace(/ \(.*\)$/, "");
      return {
        subtitle: `${pay.name}, ${tp}`, entity: "All hospitals", period: `${tp}, ${mLabel(q.ms[0])} to ${q.ms.includes(X.asOfM) ? R().date(X.asOf) : mLabel(q.ms[q.ms.length - 1])}`,
        cover: {
          kicker: "Payer joint operating committee", title: pay.name, sub: `${tp} · Contoso Health, all seven hospitals`,
          meta: [["Report", "RCM-JOC-01 v1"], ["Payer", `${pay.name} (${pay.fin_class})`], ["Quarter", q.label], ["Data as of", `${R().date(X.asOf)}, the last discharge in the Epic data`],
            ["Patient data", "Appendix A lists claims with patient names. Share the packet with the payer only under the business associate agreement."]],
          sign: ["Prepared by, managed care", "Reviewed by, revenue cycle"],
        },
        toc: true,
        sections: [
          sec("Scorecard", [
            facts([
              { k: `Claims, ${qn}`, v: num(cl.claims), n: `${pct(share(cl.claims, clA.claims))} of all claims`, dr: dr("claims", ["payer"], "month", "claims", wp) },
              { k: "Denied on first pass", v: pct(ratio(cl.denied_n, cl.claims)), n: `All payers ${pct(ratio(clA.denied_n, clA.claims))}`, dr: dr("claims", ["payer"], "month", "denial_rate", wp) },
              { k: "Denied dollars", v: money(dn.denied), n: `${pct(ratio(dn.recovered, dn.denied), 0)} recovered so far`, dr: dr("denials", ["reason"], "month", "denied", wp) },
              { k: "Net revenue", v: money(nr), n: `${pct(share(nr, nrA))} of all net revenue`, dr: dr("revenue", ["hospital"], "month", "expected_payment", wp) },
            ]),
            tableB(sc),
          ], { brk: true, short: "Scorecard" }),
          sec("Trends, last 13 months", [
            chartB(150, (wd) => svgLine([
              { name: pay.short, pts: ms13.map((m) => ({ x: m, y: spark[m] != null ? spark[m] : ratio(cs(tCl, m, "denied_n"), cs(tCl, m, "claims")) })) },
              { name: "All payers", dash: true, pts: ms13.map((m) => ({ x: m, y: (kmAt(m) || {}).initial_denial_rate })) },
            ], { w: wd, h: 150, fmt: (v) => pct(v), xfmt: (m) => mCol(m) }), (() => {
              const lm = ms13[ms13.length - 1], pv = spark[lm] != null ? spark[lm] : ratio(cs(tCl, lm, "denied_n"), cs(tCl, lm, "claims")), av = (kmAt(lm) || {}).initial_denial_rate;
              return isNum(pv) ? `Initial denial rate by month: ${pay.short} ${pct(pv)} in ${mLabel(lm)}${isNum(av) ? `, all payers ${pct(av)}` : ""}` : "Initial denial rate by month";
            })()),
            tableB(trendTbl),
          ], { brk: true, short: "Trends" }),
          sec("Top denial reasons", [tableB(reasonTbl), apTbl ? tableB(apTbl) : null], { brk: true, short: "Denial reasons" }),
          sec("Open issues for the agenda", [
            issues.length ? notesBig(issues) : para(`No open alerts for ${esc(pay.short)}.`),
          ], { short: "Open issues" }),
          sec("Appendix A. Claim examples", [para(`The largest denials in ${esc(tp)} for the top three reason codes${top.length ? `: ${esc(listJoin(top))}` : ""}.`)].concat(listingBlocks(L, {
            what: "denials", order: "largest denied amount first",
            table: (rows) => listTable({
              rows, group: (r) => r.reason, groupOrder: top, groupName: "Reason code", sheet: "Claim examples",
              cols: [{ key: "denial_id", label: "Denial", type: "id", w: 9 }, { key: "account_id", label: "Account", type: "id", w: 10 }, { key: "patient_name", label: "Patient", type: "text", w: 13 },
                { key: "hospital", label: "Hospital", type: "text", w: 11, fmt: hospShort }, { key: "service", label: "Service", type: "text", w: 20 }, { key: "denial_date", label: "Date", type: "date", w: 9 },
                { key: "status", label: "Status", type: "text", w: 12 }, { key: "denied", label: "Denied", type: "usd2", w: 9 }, { key: "recovered", label: "Recovered", type: "usd2", w: 8 }],
              sum: ["denied", "recovered"], span: 7, acct: acctOf,
            }),
          })), { phi: true, brk: true, short: "Appendix A" }),
        ],
      };
    },
  });
  const notesBig = (items) => ({ t: "list", items });

  REPORTS.push({
    id: "underpay", code: "RCM-UND-01", title: "Underpayments by payer", aud: "mc", cad: "Monthly", orient: "wide",
    purpose: "Paid claims checked against the contract, with underpaid claims, the variance in dollars and the underpaid rate by payer, patient class and month.",
    params: () => [P.fy(), P.payer("All payers", true)],
    build(p) {
      const months = fyAvail(p.fy), sh = (id) => (X.payers.find((x) => x.id === id) || {}).short || String(id);
      const rows = ((X.D.models.under || {}).monthly || []).filter((r) => months.includes(String(r.month).slice(0, 7)) && (!p.payer || sh(r.payer_id) === p.payer) && r.claims > 0);
      const recs = rows.map((r) => ({ d: { payer: sh(r.payer_id), patient_class: r.patient_class, month: String(r.month).slice(0, 7) }, m: { claims: r.claims, under: r.underpaid, variance: r.variance, expected: r.expected } }));
      const cols = () => [C("claims", "Paid claims", "int", 9, (n) => n.m.claims, { drill: false }), C("under", "Underpaid", "int", 9, (n) => n.m.under, { measure: "items" }),
        C("rate", "Underpaid rate", "pct", 8, (n) => ratio(n.m.under, n.m.claims), { drill: false }), C("exp", "Expected payment", "usd", 12, (n) => n.m.expected, { drill: false }),
        C("var", "Variance", "usd", 11, (n) => n.m.variance, { measure: "amount" }), C("vp", "Variance % of expected", "pct", 9, (n) => ratio(n.m.variance, n.m.expected), { drill: false })];
      const drill = { cube: "work", rows: ["payer", "hospital"], cols: "age", measure: "amount", where: { queue: ["Underpayments - Contract variance"] } };
      const root = tree(recs, ["payer", "patient_class"], null);
      const tbl = fromTree(root, { levels: ["payer", "patient_class"], head: "Payer and patient class", labelW: 22, order: ["-variance", "-variance"], keep: (n) => n.m.claims > 0, cols: cols(), total: "All payers", drill, drillWhere: (n) => (n.dim === "patient_class" ? { patient_class: undefined } : null), unit: "Dollars", flat: true, levelLabels: ["Payer", "Patient class"], sheet: "By payer" });
      tbl.rows.forEach((r) => (r.dr || []).forEach((d) => { if (d) delete d.filters.patient_class; }));
      const mRoot = tree(recs, ["month"], null);
      const mTbl = fromTree(mRoot, { levels: ["month"], head: "Month paid", labelW: 22, order: ["alpha"], show: (n) => mLong(n.label), cols: cols().map((c) => Object.assign(c, { drill: false })), total: `${p.fy} to date`, unit: "Dollars", sheet: "By month" });
      const U = X.D.models.under || {}, pat = (U.patterns || []).filter((u) => !p.payer || sh(u.payer_id) === p.payer);
      const t = root.m;
      return {
        subtitle: "Paid claims below the contracted amount", period: fyPeriod(p.fy),
        sections: [
          sec("By payer and patient class", [
            facts([
              { k: "Variance", v: money(t.variance), n: `${num(t.under)} underpaid claims`, dr: dr("work", ["payer", "hospital"], "age", "amount", Object.assign({ queue: ["Underpayments - Contract variance"] }, p.payer ? { payer: [p.payer] } : {})) },
              { k: "Underpaid rate", v: pct(ratio(t.under, t.claims)), n: `of ${num(t.claims)} paid claims` },
              { k: "Open in the variance queue today", v: money(U.open_total), n: `${num(U.open_n)} claims`, dr: dr("work", ["payer"], "age", "amount", { queue: ["Underpayments - Contract variance"] }) },
              pat[0] ? { k: "Pattern under review", v: pct(pat[0].recent_rate), n: `${sh(pat[0].payer_id)} ${pat[0].patient_class.toLowerCase()} since ${R().date(pat[0].since)}` } : null,
            ]),
            tableB(tbl),
          ], { short: "By payer" }),
          sec("By month", [
            tableB(mTbl),
            notes(["Expected payment comes from the contract terms loaded for each payer; a variance is a paid amount below it. A variance is a reason to investigate, and becomes an underpayment once the contract, the claim and the remittance confirm it.",
              "Medicare and Medicaid claims are priced by fee schedules and appear only when paid below them."]),
          ], { short: "By month" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "payer-mix", code: "RCM-MIX-01", title: "Payer mix by hospital", aud: "mc", cad: "Quarterly", also: "monthly", orient: "wide",
    purpose: "Each financial class and payer's share of net revenue, charges or accounts at every hospital.",
    params: () => [P.fy(), { id: "measure", label: "Share of", def: "expected_payment", opts: [["expected_payment", "Net revenue"], ["gross_charges", "Gross charges"], ["accounts", "Accounts"]] }],
    build(p) {
      const m = p.measure, w = { fiscal_year: [p.fy] }, H = X.hospitals;
      const root = tree(query("revenue", ["fin_class", "payer", "hospital"], w, [m]), ["fin_class", "payer"], "hospital");
      const ht = Object.fromEntries(H.map((h) => [h, cs(root, h, m)]));
      const tbl = fromTree(root, {
        levels: ["fin_class", "payer"], head: "Financial class and payer", labelW: 15, order: [FC_ORDER, `-${m}`],
        cols: H.map((h) => C(h, hospShort(h), "pct", 7.2, (n) => ratio(cs(n, h, m), ht[h]), { colVal: h, hg: "Share at each hospital" }))
          .concat([C("all", "All hospitals", "pct", 7.6, (n) => ratio(n.m[m], root.m[m]), { measure: m }), C("amt", m === "accounts" ? "Accounts" : "Amount", m === "accounts" ? "int" : "usd", 10, (n) => n.m[m], { measure: m })]),
        total: "All payers", unit: m === "accounts" ? "Shares of accounts" : "Shares of dollars; amount in dollars", flat: true, levelLabels: ["Financial class", "Payer"], sheet: "Payer mix",
        drill: { cube: "revenue", rows: ["fin_class", "payer"], cols: "hospital", measure: m, where: w, preset: "payer-mix" },
      });
      const gov = ["Medicare", "Medicare Advantage", "Medicaid", "Managed Medicaid"].reduce((s, f) => s + ((root.kids.get(f) || { m: {} }).m[m] || 0), 0);
      const com = (root.kids.get("Commercial") || { m: {} }).m[m] || 0;
      const mostGov = H.map((h) => ({ h, s: ratio(["Medicare", "Medicare Advantage", "Medicaid", "Managed Medicaid"].reduce((s, f) => s + (root.kids.get(f) ? cs(root.kids.get(f), h, m) : 0), 0), ht[h]) })).sort((a, b) => b.s - a.s)[0];
      const what = { expected_payment: "net revenue", gross_charges: "gross charges", accounts: "accounts" }[m];
      return {
        subtitle: `Share of ${what} by financial class, payer and hospital`, period: fyPeriod(p.fy),
        sections: [
          sec("Payer mix", [
            facts([
              { k: "Government payers", v: pct(ratio(gov, root.m[m])), n: `Medicare, Medicaid and their managed plans, share of ${what}` },
              { k: "Commercial", v: pct(ratio(com, root.m[m])), n: `Share of ${what}` },
              mostGov ? { k: "Most government-funded hospital", v: pct(mostGov.s), n: hospShort(mostGov.h) } : null,
              { k: m === "accounts" ? "Accounts" : cap(what), v: m === "accounts" ? num(root.m[m]) : money(root.m[m]), dr: dr("revenue", ["fin_class", "payer"], "hospital", m, w, "payer-mix") },
            ]),
            tableB(tbl),
            notes(["Shares are of each hospital's total for the fiscal year, by month of discharge or visit. Columns add to 100%."]),
          ], { short: "Payer mix" }),
        ],
      };
    },
  });

  // ===== Patient financial services =======================================================================================
  REPORTS.push({
    id: "patient", code: "RCM-PTB-01", title: "Patient balances by likelihood segment", aud: "pfs", cad: "Weekly", orient: "wide",
    purpose: "Open patient balances by propensity-to-pay segment, financial class and balance size, with the amount expected to be collected.",
    params: () => [P.hospital(), { id: "plan", label: "Payment plan", def: "", opts: [["", "All balances"], ["Payment plan", "On a payment plan"], ["No plan", "No payment plan"]] }],
    build(p) {
      const w = W(p);
      if (p.plan) w.payment_plan = [p.plan];
      const bands = dimValues("patient", "balance_band"), segs = dimValues("patient", "segment");
      const root = tree(query("patient", ["segment", "fin_class", "balance_band"], w, ["accounts", "patient_balance", "expected"]), ["segment", "fin_class"], "balance_band");
      const tbl = fromTree(root, {
        levels: ["segment", "fin_class"], head: "Segment and financial class", labelW: 16, order: [segs, FC_ORDER], sub: subLc,
        cols: bands.map((b) => C(b, b, "usd", 7.6, (n) => cs(n, b, "patient_balance"), { colVal: b, hg: "Balance by size of balance" }))
          .concat([M("patient_balance", "Balance", "usd", 8.6), M("accounts", "Accounts", "int", 6.4), M("expected", "Expected to collect", "usd", 8.6),
            C("cr", "Expected share", "pct", 6.4, (n) => ratio(n.m.expected, n.m.patient_balance), { measure: "collect_rate" })]),
        total: "All patient balances", unit: "Dollars", flat: true, levelLabels: ["Segment", "Financial class"], sheet: "By segment",
        drill: { cube: "patient", rows: ["segment", "fin_class"], cols: "balance_band", measure: "patient_balance", where: w, preset: "patient-segments" },
      });
      const t = root.m, seg = (s) => (root.kids.get(s) || { m: {} }).m;
      const fa = seg("Screen for financial assistance"), bd = seg("High risk of bad debt");
      return {
        subtitle: "Open patient balances by likelihood to pay", period: `As of ${R().date(X.asOf)}`,
        sections: [
          sec("Patient balances by segment", [
            facts([
              { k: "Patient balances", v: money(t.patient_balance), n: `${num(t.accounts)} accounts`, dr: dr("patient", ["segment"], "balance_band", "patient_balance", w, "patient-segments") },
              { k: "Expected to collect", v: money(t.expected), n: `${pct(ratio(t.expected, t.patient_balance))} of the balance`, dr: dr("patient", ["segment"], "balance_band", "expected", w) },
              { k: "Screen for financial assistance", v: money(fa.patient_balance), n: `${num(fa.accounts)} accounts`, dr: dr("patient", ["fin_class"], "balance_band", "patient_balance", Object.assign({}, w, { segment: ["Screen for financial assistance"] })) },
              { k: "High risk of bad debt", v: money(bd.patient_balance), n: `${num(bd.accounts)} accounts`, dr: dr("patient", ["fin_class"], "balance_band", "patient_balance", Object.assign({}, w, { segment: ["High risk of bad debt"] })) },
            ]),
            tableB(tbl),
            notes(["Segments come from the propensity-to-pay model on Insights, which sorts balances into likely to pay online, offer a payment plan, screen for financial assistance and high risk of bad debt. Expected to collect is each balance times the model's chance that the patient pays."]),
          ], { short: "Segments" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "credits", code: "RCM-CRB-01", title: "Credit balance and refund worklist", aud: "pfs", cad: "Weekly", also: "monthly review", orient: "tall", phi: true,
    purpose: "Accounts in credit by payer type, payer and age, then the worklist of credits to research and refund, largest first, a page for each payer type.",
    params: () => [P.hospital(), P.fc("Payer type"), { id: "min", label: "Worklist minimum", def: "0", opts: [["0", "Any amount"], ["100", "$100 or more"], ["500", "$500 or more"], ["1000", "$1,000 or more"]] }],
    listing(p) {
      const f = { status: ["Credit balance"] }, min = Number(p.min) || 0;
      if (p.hospital) f.hospital = [p.hospital];
      if (p.fc) f.fin_class = [p.fc];
      const req = { cube: "ar", filters: f, sort: "balance", dir: "asc", limit: LIST_N };
      if (min > 0) req.ranges = { balance: [null, -min] };
      return {
        what: min ? `credit balance accounts of ${money(min)} or more` : "credit balance accounts", req, map: rowObjs,
        sample: () => sampleAr((a) => a.status === "Credit balance" && (!p.hospital || R().facName(a.fac) === p.hospital))
          .filter((r) => (!p.fc || r.fin_class === p.fc) && -(r.balance || 0) >= min).sort((a, b) => a.balance - b.balance).slice(0, LIST_N),
      };
    },
    build(p, L) {
      const w = W(p, { status: ["Credit balance"] }), B = dimValues("ar", "aging"), over = B.slice(3);
      const root = tree(query("ar", ["fin_class", "payer", "aging"], w, ["accounts", "balance"]), ["fin_class", "payer"], "aging");
      const neg = (v) => (v ? -v : 0);
      const tbl = fromTree(root, {
        levels: ["fin_class", "payer"], head: "Payer type and payer", labelW: 24, order: [FC_ORDER, "balance"],
        cols: [M("accounts", "Accounts", "int", 8), C("cr", "Credit", "usd", 11, (n) => neg(n.m.balance), { measure: "balance" })]
          .concat(B.slice(0, 3).map((b) => C(b, b, "usd", 9, (n) => neg(cs(n, b, "balance")), { colVal: b, hg: "Credit by days since service" })))
          .concat([C("o90", "Over 90", "usd", 9, (n) => neg(csum(n, over, "balance")), { colVals: over, hg: "Credit by days since service" })]),
        total: "All credit balances", unit: "Dollars, shown as positive amounts", sheet: "Summary",
        drill: { cube: "ar", rows: ["fin_class", "payer"], cols: "aging", measure: "balance", where: w },
      });
      const min = Number(p.min) || 0, t = root.m;
      const fcOf = (r) => r.fin_class || X.shortFc[r.payer] || "Other";
      return {
        subtitle: "Accounts in credit to research and refund", period: `As of ${R().date(X.asOf)}`,
        sections: [
          sec("Credit balances by payer type, payer and age", [
            facts([
              { k: "Credit balances", v: money(neg(t.balance)), n: `${num(t.accounts)} accounts`, dr: dr("ar", ["fin_class", "payer"], "aging", "balance", w) },
              { k: "More than 90 days from service", v: money(neg(csum(root, over, "balance"))), n: `${pct(ratio(csum(root, over, "balance"), t.balance), 0)} of the credit`, dr: dr("ar", ["payer"], "aging", "balance", Object.assign({}, w, { aging: over })) },
              { k: "Medicare and Medicare Advantage", v: money(neg(((root.kids.get("Medicare") || { m: {} }).m.balance || 0) + ((root.kids.get("Medicare Advantage") || { m: {} }).m.balance || 0))), n: "Overpayments are reported and returned within 60 days of identification" },
            ]),
            tableB(tbl),
          ], { short: "Summary" }),
          sec("Refund worklist", [wlFacts(L, min)].concat(listingBlocks(L, {
            what: min ? `credit balance accounts of ${money(min)} or more` : "credit balance accounts", order: "largest credit first",
            note: `${min ? `The server applies the ${money(min)} minimum to the full list, so the count, the total and the CSV cover every credit of that size. ` : ""}Research each credit before refunding it; common causes are a late or duplicate payment, a secondary payer and a patient overpayment.`,
            table: (rows) => listTable({
              rows: rows.map((r) => Object.assign({}, r, { credit: -(r.balance || 0), fc: fcOf(r) })), group: (r) => r.fc, groupOrder: FC_ORDER, groupName: "Payer type", breakPerGroup: true, sheet: "Worklist",
              cols: [{ key: "account_id", label: "Account", type: "id", w: 10 }, { key: "patient_name", label: "Patient", type: "text", w: 14 }, { key: "hospital", label: "Hospital", type: "text", w: 12, fmt: hospShort },
                { key: "payer", label: "Payer", type: "text", w: 9 }, { key: "service_date", label: "Service", type: "date", w: 9.5 }, { key: "days_since_service", label: "Days", type: "days", w: 5 },
                { key: "denial_category", label: "Denial on file", type: "text", w: 14 }, { key: "credit", label: "Credit", type: "usd2", w: 9 }],
              sum: ["credit"], span: 7, acct: acctOf,
            }),
          })), { phi: true, brk: true, short: "Worklist" }),
        ],
      };
    },
  });

  function wlFacts(L, min) {
    if (!L || L.state !== "ready") return null;
    const rows = L.rows || [], all = L.sample ? rows.length : L.total;
    const credit = L.sample ? -sumBy(rows, (r) => r.balance) : -((L.sums || {}).balance || 0);
    return facts([
      { k: "Accounts on the worklist", v: num(all), n: min ? `Credits of ${money(min)} or more` : "Every credit balance account" },
      { k: "Credit on the worklist", v: money(credit), n: L.sample ? "Sample accounts" : "Sum over every listed account, from the server" },
      { k: "Listed on these pages", v: num(rows.length), n: all > rows.length ? "Largest credits first; the CSV has every row" : "Every account on the worklist" },
    ]);
  }

  // ===== Leadership =======================================================================================================
  const MAP_KEYS = [
    ["Patient access", [["PA-7", "Point-of-service cash", "pct", (r) => r.pos_cash_pct, "pos", "Patient cash collected at or before the visit, as a share of patient cash"]]],
    ["Pre-billing", [["PB-1", "DNFB days", "num1", (r) => r.dnfb_days, "dnfb_days", "Unbilled gross dollars over average daily gross charges"]]],
    ["Claims", [
      ["CL-1", "Clean claim rate", "pct", (r) => r.clean_claim_rate, "clean_claim", "No edit, rejection or denial on first submission"],
      ["", "Initial denial rate", "pct", (r) => r.initial_denial_rate, "denial_rate", "Claims denied in full or in part on first adjudication"]]],
    ["Account resolution", [
      ["", "Billed AR over 90 days", "pct", (r) => r.ar_over_90_pct, "ar_90", "Billed AR more than 90 days from service, as a share of billed AR"],
      ["AR-6", "Denial write-offs, % of net revenue", "pct", (r) => ratio(r.denial_writeoff, r.net_revenue), "denial_wo", "Final denial write-offs over net revenue"],
      ["AR-7", "Bad debt, % of net revenue", "pct", (r) => ratio(r.bad_debt, r.net_revenue), "bad_debt", "Bad debt write-offs over net revenue"],
      ["AR-8", "Charity care, % of net revenue", "pct", (r) => ratio(r.charity, r.net_revenue), null, "Charity write-offs over net revenue"]]],
    ["Financial management", [
      ["FM-1", "Net days in AR", "num1", (r) => r.net_days_in_ar, "ar_days", "Net AR over average daily net revenue for 90 days"],
      ["FM-2", "Cash as % of net revenue", "pct", (r) => ratio(r.cash, r.net_revenue), "cash", "Cash collected over net revenue"],
      ["FM-5", "Case mix index", "num3", (r) => r.cmi, "cmi", "MS-DRG weights over inpatient discharges"],
      ["FM-6", "Cost to collect", "pct", null, "cost_to_collect", "Revenue cycle cost over cash collected"]]],
  ];
  REPORTS.push({
    id: "map", code: "RCM-MAP-01", title: "HFMA MAP Keys scorecard", aud: "lead", cad: "Monthly", orient: "wide",
    purpose: "The month against the prior month, the same month last year, the fiscal year to date and published benchmarks, with thirteen months of history.",
    params: () => {
      const ks = kmSorted().map((r) => String(r.month).slice(0, 7));
      return [{ id: "month", label: "Month", def: X.lastClosed, opts: monthOpts(ks.filter((m) => ks.length && m >= addM(ks[0], 12))) }];
    },
    build(p) {
      const m = p.month, cur = kmAt(m) || {}, prev = kmAt(addM(m, -1)), ly = kmAt(addM(m, -12));
      const hist = Array.from({ length: 13 }, (_, i) => kmAt(addM(m, i - 12))).filter(Boolean);
      const rows = [];
      MAP_KEYS.forEach(([g, list]) => {
        rows.push({ k: "g0", label: g });
        list.forEach(([code, label, f, get, kid, def]) => {
          const k = kid ? kpi(kid) : {};
          const fyv = k.value != null && kid !== "cash" ? k.value : kid === "cash" ? ratio(k.value, kpi("net_revenue").value) : null;
          rows.push({
            k: "d", d: 1, label, types: ["text", f, f, f, f, f, "text", "spark"],
            cells: [code || "—", get && cur.month ? get(cur) : null, get && prev ? get(prev) : null, get && ly ? get(ly) : null, fyv, k.target != null ? k.target : null, k.target_label || "", get ? hist.map((r) => get(r)) : []],
            def, fmt: f,
          });
        });
      });
      const worse = rows.filter((r) => r.k === "d" && isNum(r.cells[1]) && isNum(r.cells[5])).filter((r) => {
        const kid = (MAP_KEYS.flatMap((g) => g[1]).find((x) => x[1] === r.label) || [])[4], k = kpi(kid);
        return k.good === "up" ? r.cells[1] < r.cells[5] : r.cells[1] > r.cells[5];
      });
      worse.forEach((r) => { r.miss = true; });
      const tbl = handTable({
        head: "Measure", labelW: 17, unit: "All seven hospitals", sheet: "Scorecard",
        cols: [C("code", "MAP Key", "text", 5), C("m", mLabel(m), "", 7), C("pm", mLabel(addM(m, -1)), "", 7), C("ly", mLabel(addM(m, -12)), "", 7), C("fy", `Dashboard, ${R().dateShort(X.asOf)}`, "", 7),
          C("bm", "Benchmark", "", 7), C("src", "Benchmark source", "text", 14), C("tr", "Last 13 months", "spark", 11)],
        rows,
      });
      return {
        subtitle: "Revenue cycle key performance indicators against HFMA definitions", period: mLong(m),
        sections: [
          sec("Scorecard", [
            facts([
              { k: "Net days in AR", v: num(cur.net_days_in_ar, 1), n: `Benchmark ${num(kpi("ar_days").target, 1)}` },
              { k: "Initial denial rate", v: pct(cur.initial_denial_rate), n: `Benchmark ${pct(kpi("denial_rate").target)}` },
              { k: "Cash as % of net revenue", v: pct(ratio(cur.cash, cur.net_revenue)), n: `${money(cur.cash)} collected`, dr: dr("ledger", ["fin_class", "payer"], "month", "amount", { kind: ["Cash"], month: [m] }, "cash-month") },
              { k: "Measures worse than the benchmark", v: `${worse.length} of ${rows.filter((r) => r.k === "d" && isNum(r.cells[5])).length}`, n: worse.length ? `${worse.slice(0, 2).map((r) => r.label).join("; ")}${worse.length > 2 ? ` and ${worse.length - 2} more` : ""}, in orange below` : "" },
            ]),
            tableB(tbl),
            notes([
              "Month columns are month-end values from the monthly KPI series. The dashboard column repeats the KPI tiles on Insights, which show flows such as cash and write-offs for the fiscal year to date and balances such as net days in AR at their latest value. Measures without a MAP Key number follow HFMA's definitions where one exists.",
              "Definitions: " + MAP_KEYS.flatMap((g) => g[1]).map((x) => `${x[1]}, ${/^[A-Z][a-z]/.test(x[5]) ? x[5].charAt(0).toLowerCase() + x[5].slice(1) : x[5]}`).join("; ") + ".",
            ]),
          ], { short: "Scorecard" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "denial-trend", code: "RCM-DTR-01", title: "Denial trend by category, 13 months", aud: "lead", cad: "Monthly", orient: "wide",
    purpose: "Denials or denied dollars by denial category for the thirteen months to the month chosen, with the initial denial rate.",
    params: () => [{ id: "month", label: "Through", def: X.lastClosed, opts: monthOpts(dimValues("denials", "month").filter((m) => m >= addM(dimValues("denials", "month")[0], 12))) },
      { id: "measure", label: "Count", def: "denials", opts: [["denials", "Denials"], ["denied", "Denied dollars"]] }, P.hospital()],
    build(p) {
      const ms13 = Array.from({ length: 13 }, (_, i) => addM(p.month, i - 12)), m = p.measure, t = m === "denials" ? "int" : "usdk";
      const w = W(p, { month: ms13 });
      const root = tree(query("denials", ["category", "month"], w, ["denials", "denied"]), ["category"], "month");
      const tbl = fromTree(root, {
        levels: ["category"], head: "Denial category", labelW: 15, order: [`-${m}`],
        cols: ms13.map((x) => C(x, mCol(x), t, 5.6, (n) => cs(n, x, m), { colVal: x })).concat([C("tot", "13 months", t, 7, (n) => n.m[m])]),
        total: "All categories", unit: m === "denials" ? "Denials" : "Thousands of dollars", flat: true, levelLabels: ["Denial category"], sheet: "By category",
        drill: { cube: "denials", rows: ["category"], cols: "month", measure: m, where: w, preset: "denials-trend" },
        memo: allHosp(p) ? [{ label: "Initial denial rate, all claims", cells: ms13.map((x) => (kmAt(x) || {}).initial_denial_rate).concat([null]), types: ms13.map(() => "pct").concat(["pct"]) }] : [],
      });
      const first = cs(root, ms13[0], m), last = cs(root, ms13[12], m);
      const grow = sortKids(root, `-${m}`).map((n) => ({ n, d: cs(n, ms13[12], m) - cs(n, ms13[0], m) })).sort((a, b) => b.d - a.d)[0];
      const f = m === "denials" ? (v) => num(v) : (v) => money(v);
      return {
        subtitle: `${m === "denials" ? "Denials" : "Denied dollars"} by the month the payer denied`, period: `${mLabel(ms13[0])} to ${mLabel(ms13[12])}`,
        sections: [
          sec("Thirteen-month trend", [
            facts([
              { k: mLong(ms13[12]), v: f(last), n: `${mLabel(ms13[0])}: ${f(first)}`, dr: dr("denials", ["category"], "month", m, Object.assign({}, w, { month: [ms13[12]] }), "denials-trend") },
              { k: "Change over 12 months", v: `${last >= first ? "+" : "−"}${pct(Math.abs(ratio(last - first, first) || 0))}` },
              grow && grow.d > 0 ? { k: "Largest increase", v: m === "denials" ? `+${num(grow.d)}` : `+${money(grow.d)}`, n: grow.n.label } : null,
              { k: "Thirteen-month total", v: f(root.m[m]), dr: dr("denials", ["category"], "month", m, w, "denials-trend") },
            ]),
            chartB(160, (wd) => svgColumns(ms13.map((x) => ({ x: mCol(x), y: cs(root, x, m) })), { w: wd, h: 160, fmt: m === "denials" ? (v) => num(v) : (v) => money(v) }), `${m === "denials" ? "Denials" : "Denied dollars"} by month: ${f(last)} in ${mLong(ms13[12])}`),
            tableB(tbl),
            notes(["Denials are counted in the month the payer denied the claim. The initial denial rate is the dashboard's monthly KPI: claims denied on first adjudication over claims adjudicated.",
              ms13.includes(X.asOfM) ? `${mLong(X.asOfM)} runs to ${R().date(X.asOf)}.` : null]),
          ], { short: "Trend" }),
        ],
      };
    },
  });

  REPORTS.push({
    id: "preventable", code: "RCM-PRV-01", title: "Preventable denials by owning team", aud: "lead", cad: "Monthly", orient: "tall",
    purpose: "Denied dollars each team could have prevented, by denial category, against denials that were clinical or payer decisions.",
    params: () => [P.fy(), P.hospital()],
    build(p) {
      const w = W(p, { fiscal_year: [p.fy] }), PV = "Preventable", CL = "Clinical or payer decision";
      const root = tree(query("denials", ["owner", "category", "preventable"], w, ["denials", "denied", "written_off"]), ["owner", "category"], "preventable");
      const tbl = fromTree(root, {
        levels: ["owner", "category"], head: "Owning team and denial category", labelW: 27, order: [`-denied`, "-denied"],
        cols: [C("pn", "Denials", "int", 7.5, (n) => cs(n, PV, "denials"), { colVal: PV, hg: "Preventable", measure: "denials" }), C("pd", "Denied", "usd", 10, (n) => cs(n, PV, "denied"), { colVal: PV, hg: "Preventable", measure: "denied" }),
          C("cn", "Denials", "int", 7.5, (n) => cs(n, CL, "denials"), { colVal: CL, hg: "Clinical or payer decision", measure: "denials" }), C("cd", "Denied", "usd", 10, (n) => cs(n, CL, "denied"), { colVal: CL, hg: "Clinical or payer decision", measure: "denied" }),
          C("wo", "Written off", "usd", 10, (n) => n.m.written_off, { hg: "All denials", measure: "written_off" }), C("ps", "Preventable share", "pct", 8, (n) => ratio(cs(n, PV, "denied"), n.m.denied), { hg: "All denials", drill: false })],
        total: "All teams", unit: "Dollars", flat: true, levelLabels: ["Owning team", "Denial category"], sheet: "By team",
        drill: { cube: "denials", rows: ["owner", "category"], cols: "preventable", measure: "denied", where: w, preset: "denials-owner" },
      });
      const pv = cs(root, PV, "denied"), top = sortKids(root, "-denied").sort((a, b) => cs(b, PV, "denied") - cs(a, PV, "denied"))[0];
      return {
        subtitle: "Denials by the team that owns the fix", period: fyPeriod(p.fy),
        sections: [
          sec("Preventable denials by owning team", [
            facts([
              { k: "Preventable denied dollars", v: money(pv), n: `${pct(ratio(pv, root.m.denied))} of ${money(root.m.denied)} denied`, dr: dr("denials", ["owner", "category"], "preventable", "denied", Object.assign({}, w, { preventable: [PV] }), "denials-owner") },
              { k: "Preventable denials", v: num(cs(root, PV, "denials")), n: `of ${num(root.m.denials)}` },
              top ? { k: "Most preventable dollars", v: money(cs(top, PV, "denied")), n: top.label } : null,
              { k: "Written off", v: money(root.m.written_off), n: `${pct(ratio(root.m.written_off, root.m.denied))} of denied dollars`, dr: dr("denials", ["owner"], "preventable", "written_off", w) },
            ]),
            tableB(tbl),
            notes(["The owning team and whether a denial was preventable follow from its reason code. Prior authorization, eligibility and registration, non-covered service, missing information, duplicate claim, coding, provider enrollment and timely filing denials count as preventable. Medical necessity and level-of-care denials are clinical or payer decisions, worked by utilization review and CDI."]),
          ], { short: "By team" }),
        ],
      };
    },
  });

  // ===== Document engine ==================================================================================================
  const REP = Object.fromEntries(REPORTS.map((r) => [r.id, r]));
  const audLabel = (id) => (AUD.find((a) => a.id === id) || { label: "" }).label;
  // Each report keeps one number, its place in the library read group by group, so a filtered list keeps the numbers.
  const REP_NO = Object.fromEntries(AUD.flatMap((a) => REPORTS.filter((r) => r.aud === a.id)).map((r, i) => [r.id, i + 1]));
  const orientLabel = (o, short) => (o === "wide" ? (short ? "Horizontal, 11 × 8.5 in" : "US Letter, horizontal (11 × 8.5 in)") : short ? "Vertical, 8.5 × 11 in" : "US Letter, vertical (8.5 × 11 in)");
  const addDay = (iso, n) => { const d = R().parseDate(iso); d.setDate(d.getDate() + n); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

  // Parameter values: accepts values, option labels, hospital codes and full payer names; fills defaults; cascades.
  function normParam(d, v) {
    if (v == null) return v;
    const s = String(v), vals = d.opts.map((o) => o[0]);
    if (vals.includes(s)) return s;
    const lo = s.toLowerCase();
    const byLabel = d.opts.find((o) => String(o[1]).toLowerCase() === lo);
    if (byLabel) return byLabel[0];
    if (d.id === "hospital") { const f = (X.D.meta.facilities || []).find((x) => x.code.toLowerCase() === lo); if (f) return f.name; }
    if (d.id === "payer") { const p = X.payers.find((x) => x.name.toLowerCase() === lo || x.short.toLowerCase() === lo); if (p) return p.short; }
    if (/^\d{4}-\d{2}-\d{2}/.test(s) && vals.includes(s.slice(0, 7))) return s.slice(0, 7);
    return undefined;
  }
  function resolveParams(rep, given, keep) {
    const p = Object.assign({}, S.params[rep.id] || {});
    if (given) {
      for (const d of rep.params(Object.assign({}, p, given))) if (given[d.id] !== undefined) { const v = normParam(d, given[d.id]); if (v !== undefined) p[d.id] = v; }
    }
    for (let pass = 0; pass < 2; pass++) {
      rep.params(p).forEach((d) => {
        const vals = d.opts.map((o) => o[0]);
        if (p[d.id] == null || !vals.includes(p[d.id])) p[d.id] = vals.includes(d.def) ? d.def : vals[0];
      });
    }
    if (!keep) S.params[rep.id] = p;
    return p;
  }
  const paramEcho = (rep, p) => rep.params(p).map((d) => [d.label, (d.opts.find((o) => o[0] === p[d.id]) || [0, String(p[d.id] || "")])[1]]);

  function buildDoc(rep, p, L) {
    const body = rep.build(p, L);
    const doc = Object.assign({
      rid: rep.id, code: rep.code, ver: "v1", title: rep.title, orient: rep.orient, phi: !!rep.phi, phiScope: rep.phiScope || (rep.phi ? "all" : "none"),
      entity: p.hospital || "All hospitals", params: paramEcho(rep, p), runAt: new Date(), aud: rep.aud, subtitle: "", period: "",
    }, body);
    doc.sections.forEach((s, i) => { s.num = i + 1; s.anchor = `rep-s-${rep.id}-${i + 1}`; s.short = s.short || s.title; });
    return doc;
  }
  // The flat list of blocks the layout places: the contents (if any), then each section's heading and blocks.
  function flatten(doc) {
    const items = [];
    if (doc.toc) items.push({ kind: "toc", brk: false });
    doc.sections.forEach((s, si) => {
      items.push({ kind: "head", sec: s, si, brk: !!s.brk, keep: true, phi: !!s.phi });
      s.blocks.forEach((b) => items.push({ kind: b.t === "table" ? "table" : "block", b, sec: s, si, phi: !!(s.phi || b.phi) }));
    });
    items.forEach((it, i) => { it.ii = i; });
    return items;
  }

  // --- block markup -------------------------------------------------------------------------------------------------
  const colIsNum = (c) => NUMERIC.has(c.type) || c.type === "";
  function theadHtml(tbl) {
    const cols = tbl.cols;
    let top = "";
    if (cols.some((c) => c.hg)) {
      const cells = [];
      let i = 0;
      while (i < cols.length) {
        const g = cols[i].hg || "";
        let j = i;
        while (j < cols.length && (cols[j].hg || "") === g) j += 1;
        cells.push(`<th colspan="${j - i}" class="${g ? "hg" : "hg0"}">${esc(g)}</th>`);
        i = j;
      }
      top = `<tr class="hgr">${cells.join("")}</tr>`;
    }
    return `<thead>${top}<tr>${cols.map((c, i) => `<th class="${i > 0 && (colIsNum(c) || c.align === "r") ? "n" : ""}${c.type === "spark" ? " sp" : ""}">${esc(c.label)}</th>`).join("")}</tr></thead>`;
  }
  function sparkSvg(vals, miss) {
    const v = (vals || []).map((x) => (isNum(x) ? x : null));
    const ok = v.filter((x) => x != null);
    if (ok.length < 2) return "";
    let lo = Math.min(...ok), hi = Math.max(...ok);
    if (hi === lo) { hi += 1; lo -= 1; }
    const pts = v.map((x, i) => (x == null ? null : `${((i / (v.length - 1)) * 96 + 2).toFixed(1)},${(14 - ((x - lo) / (hi - lo)) * 11).toFixed(1)}`)).filter(Boolean);
    const last = pts[pts.length - 1].split(",");
    return `<svg class="spk" viewBox="0 0 100 16" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts.join(" ")}" /><line x1="${last[0]}" x2="${last[0]}" y1="${Number(last[1]) - 1.6}" y2="${Number(last[1]) + 1.6}" class="end${miss ? " miss" : ""}" /></svg>`;
  }
  function rowHtml(tbl, r, ri, ctx, cont) {
    const cols = tbl.cols, n = cols.length;
    if (r.k === "g0" || r.k === "g1") {
      return `<tr class="${r.k}" data-ri="${ri}"><td colspan="${n}" class="c-l i${r.d}">${esc(r.label)}${cont ? `<span class="cont">, continued</span>` : ""}</td></tr>`;
    }
    const span = r.span || 1, ind = r.k === "d" ? r.d : r.k === "t" || r.k === "x" ? 0 : r.d;
    let h = `<tr class="${r.k}${r.acct ? " acct" : ""}${r.miss ? " miss" : ""}" data-ri="${ri}">`;
    for (let i = 0; i < n; i++) {
      if (i > 0 && i < span) continue;
      const c = cols[i], type = i > 0 && r.types && r.types[i - 1] != null ? r.types[i - 1] : c.type;
      const v = r.cells ? r.cells[i] : i === 0 ? r.label : null;
      let txt;
      if (type === "spark") txt = sparkSvg(v, r.miss);
      else if (i === 0 && r.k !== "d") txt = esc(v);
      else txt = esc(c.fmt && r.k === "d" ? c.fmt(v) : cellText(type, v));
      const d = r.dr && r.dr[i];
      if (d && isNum(v) && v !== 0 && txt) txt = ctx.link(d, txt);
      const cl = [i === 0 ? `c-l i${ind}` : "", i > 0 && (NUMERIC.has(type) || c.align === "r" || (type === "" && isNum(v))) ? "n" : "", c.type === "id" && r.k === "d" ? "mono" : "", type === "spark" ? "sp" : ""].filter(Boolean).join(" ");
      h += `<td${cl ? ` class="${cl}"` : ""}${i === 0 && span > 1 ? ` colspan="${span}"` : ""}>${txt}</td>`;
    }
    return `${h}</tr>`;
  }
  function tableHtml(it, ctx, frag) {
    const tbl = it.b.tbl, cols = tbl.cols, wsum = sumBy(cols, (c) => c.w || 8);
    const cg = `<colgroup>${cols.map((c) => `<col style="width:${(((c.w || 8) / wsum) * 100).toFixed(3)}%">`).join("")}</colgroup>`;
    let body = "";
    (frag.open || []).forEach((gi) => { body += rowHtml(tbl, tbl.rows[gi], gi, ctx, true); });
    for (let i = frag.from; i < frag.to; i++) body += rowHtml(tbl, tbl.rows[i], i, ctx, false);
    const cap = frag.cont ? `<div class="sx-cap">${esc(it.sec.title)}, continued${tbl.unit ? ` · ${esc(tbl.unit)}` : ""}</div>` : tbl.unit ? `<div class="sx-cap">${esc(tbl.unit)}</div>` : "";
    return `${cap}<table class="rt${tbl.listing ? " lst" : ""}" data-t="${it.ii}">${cg}${theadHtml(tbl)}<tbody>${body}</tbody></table>`;
  }
  function itemHtml(doc, it, ctx, frag) {
    if (it.kind === "toc") {
      return `<div class="toc"><h2 class="sx-h">Contents</h2><ol>${doc.sections.map((s) => `<li><span class="toc-n">${s.num}</span><a href="#${s.anchor}" data-toc="${s.anchor}">${esc(s.title)}</a><span class="toc-dots"></span><span class="toc-p">${ctx.secPage && ctx.secPage[s.num] ? ctx.secPage[s.num] : "00"}</span></li>`).join("")}</ol>
        <p class="toc-note">${doc.cover ? "Each section starts on a new page. " : ""}Numbers in the tables link to Explore in the app and in the saved PDF where the viewer allows it.</p></div>`;
    }
    if (it.kind === "head") {
      const s = it.sec;
      return `<div class="sx-head" id="${s.anchor}" data-sec="${it.si}"><h2 class="sx-h"><span class="sx-n">${s.num}</span>${esc(s.title)}${s.phi ? `<span class="sx-phi">Synthetic IDs</span>` : ""}</h2>${s.lede ? `<p class="sx-lede">${esc(s.lede)}</p>` : ""}</div>`;
    }
    const b = it.b;
    if (it.kind === "table") return tableHtml(it, ctx, frag);
    if (b.t === "facts") {
      return `<div class="sx-facts">${b.items.map((f, i) => `<div class="fx" data-fx="${i}"><div class="fx-k">${esc(f.k)}</div><div class="fx-v">${f.dr ? ctx.link(f.dr, esc(f.v)) : esc(f.v)}</div>${f.n ? `<div class="fx-n">${esc(f.n)}</div>` : ""}</div>`).join("")}</div>`;
    }
    if (b.t === "p") return `<p class="sx-p">${b.html}</p>`;
    if (b.t === "notes") return `<div class="sx-notes">${b.items.map((t) => `<p>${esc(t)}</p>`).join("")}</div>`;
    if (b.t === "list") return `<ul class="sx-list">${b.items.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`;
    if (b.t === "chart") {
      const w = SIZE[doc.orient][0] - 96;
      let svg = "";
      try { svg = b.draw(w); } catch (e) { console.error(e); }
      return `<figure class="sx-chart" data-chart="${it.ii}">${b.title ? `<figcaption>${esc(b.title)}</figcaption>` : ""}${svg}</figure>`;
    }
    return "";
  }

  // --- page markup ----------------------------------------------------------------------------------------------------
  const paramsLine = (doc) => doc.params.map(([k, v]) => `${k}: ${v}`).join(" · ");
  function headFirst(doc) {
    return `<header class="rh rh-first">
      <div class="rh-org"><span>Contoso Health · Revenue cycle</span><span>${esc(doc.code)} ${esc(doc.ver)}</span></div>
      <h1 class="rh-title">${esc(doc.title)}</h1>
      <div class="rh-sub">${esc([doc.subtitle, doc.entity, doc.period].filter(Boolean).join(" · "))}</div>
      <div class="rh-params">${doc.params.map(([k, v]) => `<span>${esc(k)} <b>${esc(v)}</b></span>`).join("")}</div>
      <div class="rh-meta"><span>Data as of ${esc(R().date(X.asOf))}, the last discharge in the Epic data</span><span>Run ${esc(runText(doc.runAt))}</span>${doc.phi && doc.phiScope === "all" ? `<span class="rh-phi">Synthetic IDs</span>` : ""}</div>
    </header>`;
  }
  function headRun(doc, o) {
    return `<header class="rh rh-run">
      <div class="rh-a"><span class="rh-t">${esc(doc.title)}</span><span>${esc(doc.entity)} · ${esc(doc.period)}</span>${o.group ? `<span class="rh-g">${esc(o.group)}</span>` : ""}</div>
      <div class="rh-b">Contoso Health · ${esc(doc.code)}${o.phi ? ` · <span class="rh-phi">Synthetic IDs</span>` : ""}</div>
      <div class="rh-c">${esc(paramsLine(doc))}</div>
      <div class="rh-d">Data as of ${esc(R().date(X.asOf))} · Run ${esc(runText(doc.runAt))}</div>
    </header>`;
  }
  function footHtml(doc, o) {
    return `<footer class="rf"><span>${esc(doc.code)} ${esc(doc.ver)} · Run ${esc(runText(doc.runAt))}</span>
      <span class="rf-c${o.phi ? " phi" : ""}">${o.phi ? "Demo only. Contains synthetic patient identifiers." : "Synthetic summary figures with no patient identifiers."}</span>
      <span class="rf-p">Page ${o.page} of ${o.total}</span></footer>`;
  }
  function sheetHtml(doc, o) {
    return `<div class="rep-sheet ${doc.orient}${o.first ? " first" : ""}" data-page="${o.page}">${o.first ? headFirst(doc) : headRun(doc, o)}<div class="rs-body">${o.body || ""}</div>${footHtml(doc, o)}</div>`;
  }
  function coverHtml(doc, o) {
    const c = doc.cover;
    return `<div class="rep-sheet ${doc.orient} cover" data-page="${o.page}"><div class="cv">
      <div class="cv-org"><span>Contoso Health · Revenue cycle</span><span>${esc(doc.code)} ${esc(doc.ver)}</span></div>
      <div class="cv-main">
        <div class="cv-kicker">${esc(c.kicker)}</div>
        <h1 class="cv-title">${esc(c.title)}</h1>
        <div class="cv-sub">${esc(c.sub)}</div>
        <div class="cv-rule"></div>
        <dl class="cv-meta">${c.meta.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}<dt>Parameters</dt><dd>${esc(paramsLine(doc))}</dd><dt>Run</dt><dd>${esc(runText(doc.runAt))}</dd></dl>
      </div>
      ${c.sign ? `<div class="cv-sign">${c.sign.map((s) => `<div><span>${esc(s)}</span><span>Date</span></div>`).join("")}</div>` : ""}
    </div>${footHtml(doc, o)}</div>`;
  }

  // --- charts drawn as SVG markup in ink, sized to the page body ---------------------------------------------------
  function svgLine(series, o) {
    const w = o.w, h = o.h, m = { t: 12, r: 132, b: 22, l: 56 };
    const xs = series[0].pts.map((p) => p.x);
    const vals = series.flatMap((s) => s.pts.map((p) => p.y)).filter(isNum);
    if (xs.length < 2 || !vals.length) return "";
    let lo = o.zero ? 0 : Math.min(...vals), hi = Math.max(...vals);
    if (hi === lo) hi = lo + 1;
    const y = d3.scaleLinear().domain([lo, hi]).nice(4).range([h - m.b, m.t]);
    const x = d3.scalePoint().domain(xs).range([m.l, w - m.r]);
    let g = y.ticks(4).map((t) => `<line x1="${m.l}" x2="${w - m.r}" y1="${y(t).toFixed(1)}" y2="${y(t).toFixed(1)}" class="gl"/><text x="${m.l - 6}" y="${(y(t) + 3).toFixed(1)}" text-anchor="end" class="ax">${esc(o.fmt(t))}</text>`).join("");
    const step = Math.max(1, Math.ceil(xs.length / 8));
    g += xs.map((d, i) => ((i % step === 0 && xs.length - 1 - i >= Math.ceil(step * 0.6)) || i === xs.length - 1 ? `<text x="${x(d).toFixed(1)}" y="${h - 5}" text-anchor="middle" class="ax">${esc(o.xfmt(d))}</text>` : "")).join("");
    const labels = [];
    series.forEach((s) => {
      const pts = s.pts.filter((p) => isNum(p.y));
      if (!pts.length) return;
      g += `<path d="${pts.map((p, i) => `${i ? "L" : "M"}${x(p.x).toFixed(1)},${y(p.y).toFixed(1)}`).join("")}" class="ln${s.dash ? " dash" : ""}"/>`;
      const last = pts[pts.length - 1];
      g += `<circle cx="${x(last.x).toFixed(1)}" cy="${y(last.y).toFixed(1)}" r="2.2" class="${s.dash ? "pt2" : "pt"}"/>`;
      labels.push({ x: x(last.x) + 6, y: y(last.y) + 3, t: `${s.name} ${o.fmt(last.y)}`, dash: s.dash });
    });
    labels.sort((a, b) => a.y - b.y);
    for (let i = 1; i < labels.length; i++) if (labels[i].y - labels[i - 1].y < 13) labels[i].y = labels[i - 1].y + 13;
    g += labels.map((l) => `<text x="${l.x.toFixed(1)}" y="${l.y.toFixed(1)}" class="lb${l.dash ? " mut" : ""}">${esc(l.t)}</text>`).join("");
    return `<svg class="rc" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img">${g}</svg>`;
  }
  function svgColumns(data, o) {
    const w = o.w, h = o.h, m = { t: 16, r: 6, b: 18, l: 6 };
    const max = Math.max(...data.map((d) => d.y || 0), 1);
    const x = d3.scaleBand().domain(data.map((d) => d.x)).range([m.l, w - m.r]).padding(0.28);
    const y = d3.scaleLinear().domain([0, max]).range([h - m.b, m.t]);
    let g = `<line x1="${m.l}" x2="${w - m.r}" y1="${h - m.b}" y2="${h - m.b}" class="base"/>`;
    data.forEach((d, i) => {
      const last = i === data.length - 1;
      g += `<rect x="${x(d.x).toFixed(1)}" y="${y(d.y || 0).toFixed(1)}" width="${x.bandwidth().toFixed(1)}" height="${Math.max(0.5, y(0) - y(d.y || 0)).toFixed(1)}" class="${last ? "bar last" : "bar"}"/>`;
      g += `<text x="${(x(d.x) + x.bandwidth() / 2).toFixed(1)}" y="${(y(d.y || 0) - 4).toFixed(1)}" text-anchor="middle" class="vl">${esc(o.fmt(d.y || 0))}</text>`;
      g += `<text x="${(x(d.x) + x.bandwidth() / 2).toFixed(1)}" y="${h - 5}" text-anchor="middle" class="ax">${esc(d.x)}</text>`;
    });
    return `<svg class="rc" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img">${g}</svg>`;
  }

  // --- measuring and pagination -------------------------------------------------------------------------------------
  function fontsReady() {
    return document.fonts?.ready || Promise.resolve();
  }
  let measureEl = null;
  function measureHost() {
    if (measureEl && measureEl.isConnected) return measureEl;
    measureEl = document.createElement("div");
    measureEl.className = "rep-measure";
    measureEl.setAttribute("aria-hidden", "true");
    measureEl.setAttribute("data-no-gloss", "");
    document.body.appendChild(measureEl);
    return measureEl;
  }
  const plainLinker = () => ({ list: [], link: (cfg, inner) => `<span class="dl">${inner}</span>` });
  // Renders every block once in a sheet of the report's size and records heights: page bodies, blocks, table rows.
  function measure(doc, items) {
    const host = measureHost(), ctxM = plainLinker();
    host.innerHTML = sheetHtml(doc, { first: true, page: 1, total: 1 }) + sheetHtml(doc, { first: false, page: 2, total: 2, group: "Group", phi: true })
      + `<div class="rep-sheet ${doc.orient} rs-flow"><div class="rs-body"></div></div>`;
    const sh = host.children;
    const cap1 = sh[0].querySelector(".rs-body").getBoundingClientRect().height;
    const capN = sh[1].querySelector(".rs-body").getBoundingClientRect().height;
    const flow = sh[2].querySelector(".rs-body");
    flow.innerHTML = items.map((it) => `<div class="rb">${itemHtml(doc, it, ctxM, it.kind === "table" ? { from: 0, to: it.b.tbl.rows.length, open: [], cont: false } : {})}</div>`).join("")
      + `<div class="rb rb-cap"><div class="sx-cap">Section, continued</div></div>`;
    const els = flow.children;
    items.forEach((it, i) => {
      const el = els[i];
      it.h = el.getBoundingClientRect().height;
      if (it.kind === "table") {
        const t = el.querySelector("table");
        it.theadH = t.tHead.getBoundingClientRect().height;
        it.rowH = Array.from(t.tBodies[0].rows, (tr) => tr.getBoundingClientRect().height);
        it.base = it.h - it.theadH - it.rowH.reduce((a, b) => a + b, 0);
      }
    });
    const capH = els[items.length].firstElementChild.getBoundingClientRect().height;
    host.innerHTML = "";
    return { cap1, capN, capH };
  }
  const isHeadRow = (r) => r.k === "g0" || r.k === "g1";
  const isTailRow = (r) => r.k === "s0" || r.k === "s1" || r.k === "t" || r.k === "x";
  // Group headings that enclose row i (repeated as "continued" when a page starts inside a group).
  function openGroups(rows, i) {
    const out = [];
    if (rows[i].k === "g0") return out;
    let g1ok = rows[i].k !== "g1";
    for (let j = i - 1; j >= 0; j--) {
      const k = rows[j].k;
      if (k === "s0" || k === "t") break;
      if (k === "s1") g1ok = false;
      if (k === "g1" && g1ok) { out.unshift(j); g1ok = false; }
      if (k === "g0") { out.unshift(j); break; }
    }
    return out;
  }
  function groupAt(rows, i) {
    if (rows[i].k === "g0") return rows[i].glabel || rows[i].label;
    for (let j = i - 1; j >= 0; j--) {
      if (rows[j].k === "s0" || rows[j].k === "t") return null;
      if (rows[j].k === "g0") return rows[j].glabel || rows[j].label;
    }
    return null;
  }
  function paginate(doc, items, Mz, safety) {
    const pages = [];
    let pg = null;
    const capOf = (idx) => (idx === 0 && !doc.cover ? Mz.cap1 : Mz.capN) - safety;
    const newPage = () => { pg = { items: [], used: 0, group: null, phi: false, idx: pages.length }; pages.push(pg); return pg; };
    if (doc.cover) pages.push({ cover: true, items: [], phi: false, idx: 0 });
    newPage();
    const minStart = (it) => {
      if (!it) return 0;
      if (it.kind !== "table") return it.h;
      let h = it.base + it.theadH;
      for (let i = 0; i < Math.min(it.rowH.length, 3); i++) h += it.rowH[i];
      return h;
    };
    items.forEach((it, ii) => {
      if (it.brk && pg.items.length) newPage();
      if (it.kind !== "table") {
        const need = it.h + (it.keep ? minStart(items[ii + 1]) : 0);
        if (pg.used + need > capOf(pg.idx) && pg.items.length) newPage();
        pg.items.push({ ii });
        pg.used += it.h;
        if (it.phi) pg.phi = true;
        return;
      }
      const tbl = it.b.tbl, rows = tbl.rows, rh = it.rowH, n = rows.length;
      let i = 0, first = true, guard = 0;
      while (i < n && guard++ < 5000) {
        if (tbl.breakPerGroup && rows[i].k === "g0" && i > 0 && pg.items.length) newPage();
        const open = first ? [] : openGroups(rows, i);
        const fixed = it.base + (!first && !tbl.unit ? Mz.capH : 0) + it.theadH + open.reduce((s, gi) => s + rh[gi], 0);
        const avail = capOf(pg.idx) - pg.used - fixed;
        let used = 0, j = i;
        while (j < n) {
          const r = rows[j];
          if (j > i && tbl.breakPerGroup && r.k === "g0") break;
          let need = rh[j];
          if (isHeadRow(r)) for (let k = j + 1; k < Math.min(n, j + 3); k++) need += rh[k];
          if (used + need > avail) break;
          used += rh[j];
          j += 1;
        }
        // keep a subtotal or total with the row above it
        if (j < n && j > i && isTailRow(rows[j])) {
          let b = j;
          while (b > i && isTailRow(rows[b])) b -= 1;
          if (b > i) j = b;
        }
        while (j > i + 1 && isHeadRow(rows[j - 1])) j -= 1;
        if (j === i) {
          if (pg.items.length) { newPage(); continue; }
          j = i + 1;
        }
        let h = fixed;
        for (let k = i; k < j; k++) h += rh[k];
        pg.items.push({ ii, from: i, to: j, open, cont: !first });
        pg.used += h;
        if (it.phi) pg.phi = true;
        if (tbl.breakPerGroup && !pg.group) { const g = groupAt(rows, i); if (g) pg.group = tbl.groupName ? `${tbl.groupName}: ${g}` : g; }
        i = j;
        first = false;
        if (i < n) newPage();
      }
    });
    return pages.filter((p) => p.cover || p.items.length);
  }
  function linker() {
    const list = [];
    return {
      list,
      link(cfg, inner) {
        const i = list.push(cfg) - 1, href = absHref(exploreHref(cfg));
        return href ? `<a class="dl" href="${esc(href)}" data-dl="${i}">${inner}</a>` : `<span class="dl" data-dl="${i}" role="link" tabindex="0">${inner}</span>`;
      },
    };
  }
  function pagesHtml(doc, items, pages, ctxL) {
    const total = pages.length;
    ctxL.secPage = {};
    pages.forEach((pg, pi) => pg.items.forEach((x) => { const it = items[x.ii]; if (it.kind === "head" && ctxL.secPage[it.sec.num] == null) ctxL.secPage[it.sec.num] = pi + 1; }));
    return pages.map((pg, pi) => {
      const o = { first: pi === 0 && !doc.cover, page: pi + 1, total, group: pg.group, phi: doc.phi && (doc.phiScope === "all" || pg.phi) };
      const inner = pg.cover ? coverHtml(doc, o) : sheetHtml(doc, Object.assign(o, { body: pg.items.map((x) => `<div class="rb">${itemHtml(doc, items[x.ii], ctxL, x)}</div>`).join("") }));
      return `<div class="rep-slot" id="rep-pg-${pi + 1}" data-pg="${pi + 1}">${inner}</div>`;
    }).join("");
  }

  // ===== Explore links ====================================================================================================
  // Keep only the dimensions the target cube has, so Explore receives a view it can apply.
  function cleanCfg(cfg) {
    const q = X && X.cubes[cfg.cube];
    if (!q) return cfg;
    const filters = {};
    Object.entries(cfg.filters || {}).forEach(([k, v]) => { if (q.dims[k] && v && v.length) filters[k] = v.slice(); });
    const rows = (cfg.rows || []).filter((d) => q.dims[d]);
    const cols = cfg.cols && q.dims[cfg.cols] ? cfg.cols : null;
    const out = { cube: cfg.cube, rows: rows.length ? rows : [Object.keys(q.dims)[0]], cols, measure: cfg.measure, filters };
    if (cfg.preset) out.preset = cfg.preset;
    return out;
  }
  // Links into Explore use its own encoder: RCMExplore.href(config) returns the "#ex-..." hash that opens the view.
  function exploreHref(cfg) {
    const E = window.RCMExplore;
    if (!cfg || !E || typeof E.href !== "function") return null;
    try {
      const h = E.href(cleanCfg(cfg));
      return typeof h === "string" && h ? (/^(#|https?:)/.test(h) ? h : `#${h}`) : null;
    } catch (e) {
      return null;
    }
  }
  // Chrome writes a link into a saved PDF only when it points at another URL, so the app's own URL carries a query.
  const absHref = (h) => (h && h[0] === "#" ? `${location.href.split("#")[0].split("?")[0]}?from=report${h}` : h);
  function drill(cfg) {
    if (!cfg) return;
    const E = window.RCMExplore, c = cleanCfg(cfg);
    if (E && typeof E.open === "function") {
      try { E.open(c); return; } catch (e) { console.error(e); }
    }
    location.hash = "#explore";
  }
  function measureLabel(cfg) {
    const q = X && X.cubes[cfg.cube];
    if (!q) return cfg.measure;
    const m = q.measures.find((x) => x.id === cfg.measure) || q.ratios.find((x) => x.id === cfg.measure);
    return m ? m.label : cfg.measure;
  }
  function drillTip(cfg) {
    const c = cleanCfg(cfg), q = X.cubes[c.cube];
    const f = Object.entries(c.filters).map(([k, v]) => `${q && q.dims[k] ? q.dims[k].label : k}: ${v.length > 3 ? `${v.length} values` : v.join(", ")}`);
    return `<div class="tt-head">Open in Explore</div><div class="tt-row">${esc(q ? q.c.label : c.cube)}<b>${esc(measureLabel(c))}</b></div>${f.length ? `<div class="tt-sub">${esc(f.join(" · "))}</div>` : ""}`;
  }

  // ===== Account listings ==================================================================================================
  function listingState(spec) {
    const chat = window.RCM_CHAT, key = JSON.stringify(spec.req);
    const sample = () => { try { return spec.sample ? spec.sample() : []; } catch (e) { console.error(e); return []; } };
    if (!chat || !chat.exploreRows || (chat.dataMode && chat.dataMode() === "file")) {
      return { state: "ready", sample: true, rows: sample(), total: null, key, reason: spec.sampleReason || "Opened from a file, this listing uses the sample accounts in the app. Open the app through its server to list every account." };
    }
    let st = S.listings.get(key);
    if (st) return st;
    st = { state: "loading", key, started: Date.now() };
    S.listings.set(key, st);
    chat.exploreRows(Object.assign({ offset: 0, limit: LIST_N }, spec.req)).then((res) => {
      if ((S.listings.get(key) || {}).state === "cancelled") return;
      S.listings.set(key, { state: "ready", rows: spec.map(res), total: res.total, sums: res.sums, key });
    }).catch((e) => {
      if ((S.listings.get(key) || {}).state === "cancelled") return;
      S.listings.set(key, { state: "ready", sample: true, rows: sample(), total: null, key, reason: `The server did not return the rows (${e.message}), so this listing uses the sample accounts.` });
    }).finally(() => {
      if (S.mode === "report" && S.built && S.built.spec && JSON.stringify(S.built.spec.req) === key) showDoc();
    });
    return st;
  }

  // ===== Excel ==============================================================================================================
  function xlColType(t, i) {
    const c = t.cols[i];
    if (i === 0) return t.listing ? XL_TYPE[c.type] || "text" : "text";
    if (c.type === "spark") return null;
    const types = new Set(t.rows.filter((r) => r.cells && r.k !== "x").map((r) => (r.types && r.types[i - 1] != null ? r.types[i - 1] : c.type)));
    if (types.size === 1) { const only = Array.from(types)[0]; return only === "" || only === "text" || only === "id" ? "text" : XL_TYPE[only] || "text"; }
    return "text";
  }
  function xlSheet(doc, t, name, rows, titleExtra, notesExtra) {
    const keep = t.cols.map((c, i) => i).filter((i) => xlColType(t, i) != null);
    const columns = keep.map((i) => {
      const c = t.cols[i];
      return { key: `c${i}`, label: i === 0 ? (c.label || "Row") : c.hg && !/^Items by|^Dollars by|^Share at|^Visits by|^Balance by|^Credit by/.test(c.hg) ? `${c.label} (${c.hg})` : c.label, type: xlColType(t, i), width: i === 0 ? (t.listing ? 14 : 34) : c.type === "text" || c.type === "" ? 22 : undefined };
    });
    const out = rows.map((r) => {
      const o = {};
      if (r.k === "g0" || r.k === "g1") { o.c0 = `${"  ".repeat(r.d)}${r.label}`; return o; }
      keep.forEach((i) => {
        const c = t.cols[i], ty = i > 0 && r.types && r.types[i - 1] != null ? r.types[i - 1] : c.type, colT = xlColType(t, i);
        let v = r.cells ? r.cells[i] : null;
        if (i > 0 && i < (r.span || 1)) v = null;
        if (i === 0 && !t.listing) v = `${"  ".repeat(r.k === "d" ? r.d : r.k === "t" || r.k === "x" ? 0 : r.d)}${v == null ? "" : v}`;
        else if (colT === "text" && v != null && typeof v !== "string") v = cellText(ty, v);
        else if (colT === "text" && typeof v === "string" && c.fmt && r.k === "d") v = c.fmt(v);
        else if (colT !== "text" && ty !== colT && XL_TYPE[ty] !== colT && isNum(v)) v = cellText(ty, v);
        if (isNum(v) && (ty === "pct" || ty === "pct0")) v = Math.round(v * 10000) / 10000;
        else if (isNum(v) && (ty === "usd" || ty === "usdk")) v = Math.round(v);
        else if (isNum(v) && ty === "num3") v = Math.round(v * 1000) / 1000;
        else if (isNum(v) && (ty === "num1" || ty === "num2")) v = Math.round(v * 100) / 100;
        o[`c${i}`] = v;
      });
      if (r.k === "s0" || r.k === "s1" || r.k === "t") o.__total = true;
      return o;
    });
    const title = [doc.title, `${doc.code} ${doc.ver} · Contoso Health · ${doc.entity} · ${doc.period}`, `Parameters: ${doc.params.map(([k, v]) => `${k}: ${v}`).join("; ")}`,
      `Data as of ${R().date(X.asOf)} · Run ${runText(doc.runAt)}`].concat(titleExtra || []);
    const unit = t.unit && /thousands/i.test(t.unit) ? "Amounts in dollars (the printed report shows thousands)." : t.unit ? `${t.unit}.` : null;
    return { name, title, columns, rows: out, notes: [unit].concat(notesExtra || [], ["Synthetic data: patients, accounts and payments are simulated."]).filter(Boolean) };
  }
  function flatSheet(doc, t) {
    const L = (t.levelLabels || t.levels || []).length, nums = t.cols.map((c, i) => i).filter((i) => i > 0 && xlColType(t, i) && xlColType(t, i) !== "text");
    const columns = (t.levelLabels || t.levels).map((l, k) => ({ key: `l${k}`, label: l, type: "text", width: 26 })).concat(nums.map((i) => ({ key: `c${i}`, label: t.cols[i].hg && !/^Items by|^Dollars by|^Share at|^Balance by|^Credit by/.test(t.cols[i].hg) ? `${t.cols[i].label} (${t.cols[i].hg})` : t.cols[i].label, type: xlColType(t, i) })));
    const rows = t.rows.filter((r) => r.k === "d" && r.node).map((r) => {
      const o = {};
      r.node.path.slice(0, L).forEach(([, lab], k) => { o[`l${k}`] = lab; });
      nums.forEach((i) => { const v = r.cells[i]; o[`c${i}`] = isNum(v) ? (/pct/.test(t.cols[i].type) ? Math.round(v * 10000) / 10000 : t.cols[i].type === "num3" ? Math.round(v * 1000) / 1000 : v) : v; });
      return o;
    });
    return { name: "Data", title: [doc.title, "Flat data for pivot tables: one row per line of the report, without group rows or totals", `Parameters: ${doc.params.map(([k, v]) => `${k}: ${v}`).join("; ")}`, `Data as of ${R().date(X.asOf)} · Run ${runText(doc.runAt)}`], columns, rows, notes: ["Synthetic data: patients, accounts and payments are simulated."] };
  }
  // Scorecards mix dollars, rates and days in one column; this sheet lists them once more as typed numbers.
  function valuesSheet(doc, t, name) {
    const rows = [];
    t.rows.forEach((r) => {
      if (!r.cells || r.k === "g0" || r.k === "g1") return;
      t.cols.forEach((c, i) => {
        if (i === 0) return;
        const ty = r.types && r.types[i - 1] != null ? r.types[i - 1] : c.type, v = r.cells[i];
        if (!isNum(v) || !NUMERIC.has(ty)) return;
        rows.push({ m: r.label || String(r.cells[0] || ""), c: c.hg ? `${c.label} (${c.hg})` : c.label, v: /pct/.test(ty) ? Math.round(v * 1e6) / 1e6 : ty === "usd" || ty === "usdk" ? Math.round(v) : Math.round(v * 1000) / 1000,
          u: /usd/.test(ty) ? "Dollars" : /pct/.test(ty) ? "Share (1 = 100%)" : ty === "num3" ? "Index" : ty === "int" ? "Count" : "Number" });
      });
    });
    return { name, title: [doc.title, "The same figures as typed numbers, one row per figure, for formulas and pivot tables", `Parameters: ${doc.params.map(([k, v]) => `${k}: ${v}`).join("; ")}`, `Data as of ${R().date(X.asOf)} · Run ${runText(doc.runAt)}`],
      columns: [{ key: "m", label: "Measure", type: "text", width: 40 }, { key: "c", label: "Column", type: "text", width: 26 }, { key: "v", label: "Value", type: "number", width: 18 }, { key: "u", label: "Unit", type: "text", width: 18 }], rows, notes: ["Synthetic data: patients, accounts and payments are simulated."] };
  }
  // One sheet per section table; tables that break pages by group get a sheet per group; plus a flat Data sheet.
  function workbook(doc) {
    const sheets = [];
    let flat = null;
    doc.sections.forEach((s) => s.blocks.forEach((b) => {
      if (b.t !== "table") return;
      const t = b.tbl, phi = b.phi || s.phi ? ["Demo only. Contains synthetic patient identifiers."] : [];
      const noteText = s.blocks.filter((x) => x.t === "notes").flatMap((x) => x.items);
      if (t.breakPerGroup) {
        const groups = [];
        let cur = null;
        t.rows.forEach((r) => {
          if (r.k === "g0") { cur = { label: r.glabel || r.label, rows: [] }; groups.push(cur); return; }
          if (r.k === "t" || r.k === "x") { cur = null; return; }
          if (cur) cur.rows.push(r);
        });
        groups.forEach((g) => sheets.push(xlSheet(doc, t, g.label, g.rows, [`${s.title}: ${t.groupName ? `${t.groupName.toLowerCase()} ` : ""}${g.label}`].concat(phi), noteText)));
      } else {
        sheets.push(xlSheet(doc, t, t.sheet || s.short || s.title, t.rows, [s.title].concat(phi), noteText));
        if (t.cols.some((c, i) => i > 0 && (c.type === "" || NUMERIC.has(c.type)) && xlColType(t, i) === "text" && t.rows.some((r) => r.cells && r.k !== "x" && isNum(r.cells[i])))) sheets.push(valuesSheet(doc, t, `${t.sheet || s.short || s.title} values`));
      }
      if (t.flat && !flat) flat = t;
    }));
    if (flat) sheets.push(flatSheet(doc, flat));
    return sheets;
  }
  function saveBlob(blob, name) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  }
  const fileBase = (doc) => `${doc.code} ${doc.title} ${doc.entity === "All hospitals" ? "" : `${hospShort(doc.entity)} `}${X.asOf}`.replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim();

  // ===== Subscriptions (kept in this browser; delivery runs in Fabric) ===================================================
  const loadSubs = () => { try { return JSON.parse(localStorage.getItem(SUBS_KEY) || "[]") || []; } catch (e) { return []; } };
  const saveSubs = (list) => { try { localStorage.setItem(SUBS_KEY, JSON.stringify(list)); } catch (e) { /* storage full or blocked */ } };
  const LISTS = { fin: "revenue-accounting", bo: "business-office", him: "him-coding", pa: "patient-access", mc: "managed-care", pfs: "patient-financial-services", lead: "revenue-cycle-leadership" };
  const SCHEDULES = [
    ["Daily", "Every weekday at 6:00 AM"], ["Daily", "Every day at 6:00 AM"], ["Weekly", "Mondays at 7:00 AM"], ["Weekly", "Fridays at 3:00 PM"],
    ["Monthly", "Third business day of the month at 7:00 AM"], ["Monthly", "First day of the month at 7:00 AM"], ["Quarterly", "Ten days after the quarter ends, at 7:00 AM"],
  ];
  function subsTable(list, compact) {
    if (!list.length) return `<p class="rep-subs-none">${compact ? "No subscriptions to this report in this browser yet." : "No subscriptions saved in this browser yet. Open a report and choose Subscribe."}</p>`;
    return `<table class="data-table compact rep-subs"><thead><tr>${compact ? "" : "<th>Report</th>"}<th>Delivery</th><th>When</th><th>Format</th><th>Send to</th><th>Parameters</th><th>Saved</th><th></th></tr></thead><tbody>
      ${list.map((s) => `<tr>${compact ? "" : `<td><a href="#rep-${esc(s.rid)}">${esc(s.title)}</a></td>`}<td>${esc(s.kind === "alert" ? "Activator rule" : "Paginated report subscription")}</td><td>${esc(s.when)}</td><td>${esc(s.formatLabel)}</td>
        <td>${esc(s.to)}${s.burst ? `<span class="rep-subs-sub">One copy per hospital</span>` : ""}</td><td class="rep-subs-p">${esc(s.paramsText)}</td><td>${esc(R().date(s.saved))}</td>
        <td><button type="button" class="btn" data-unsub="${esc(s.id)}">Remove</button></td></tr>`).join("")}</tbody></table>`;
  }
  function subFormHtml(rep, p) {
    const first = S.built && S.built.rep === rep ? ((S.built.doc.sections[0] || { blocks: [] }).blocks.find((b) => b.t === "facts") || { items: [] }).items[0] : null;
    const conds = first ? [`${first.k} rises more than 10% from the last run`, `${first.k} falls more than 10% from the last run`] : ["The report's first figure changes more than 10%"];
    const formats = rep.phi ? [["link", "A link to the report, no attachment"], ["pdf", "PDF attached"], ["both", "PDF and Excel attached"]] : [["both", "PDF and Excel"], ["pdf", "PDF"], ["xlsx", "Excel"], ["link", "A link to the report"]];
    return `<div class="rep-sub">
      <div class="rep-sub-text">
        <h3>Subscribe to this report</h3>
        <p>Delivery runs in Microsoft Fabric. This form saves the subscription in this browser only, to show how it is set up; the emails come from Fabric.</p>
        <p>In Fabric the report is a Power BI paginated report on the revenue cycle semantic model. A subscription runs it on the schedule with these parameters and emails the PDF and the Excel file to the list, and a dynamic subscription can send each hospital its own copy. An Activator rule watches a measure and sends the same files when it crosses the threshold. Each file carries the report's sensitivity label.</p>
        ${rep.phi ? "<p>This report lists patients. Send it as a link to the report. The email then carries no patient data, and opening the report still needs permission.</p>" : ""}
      </div>
      <form class="rep-sub-form" data-subform>
        <div class="seg" role="group" aria-label="Delivery"><button type="button" data-kind="schedule" aria-pressed="true">On a schedule</button><button type="button" data-kind="alert" aria-pressed="false">When a measure changes</button></div>
        <input type="hidden" name="kind" value="schedule" />
        <label class="rep-f" data-for="schedule"><span>Schedule</span><select name="schedule">${SCHEDULES.map(([c, t], i) => `<option${i === Math.max(0, SCHEDULES.findIndex((x) => x[0] === rep.cad)) ? " selected" : ""}>${esc(t)}</option>`).join("")}</select></label>
        <label class="rep-f" data-for="alert" hidden><span>Send when</span><select name="cond">${conds.map((t) => `<option>${esc(t)}</option>`).join("")}</select></label>
        <label class="rep-f"><span>Format</span><select name="format">${formats.map(([v, t]) => `<option value="${v}">${esc(t)}</option>`).join("")}</select></label>
        <label class="rep-f"><span>Send to</span><input type="text" name="to" value="${esc(`${LISTS[rep.aud] || "revenue-cycle"}@contoso.example`)}" spellcheck="false" /></label>
        <label class="rep-check"><input type="checkbox" name="burst"${p.hospital ? " disabled" : ""} /><span>Send each hospital its own copy, filtered to that hospital</span></label>
        <div class="rep-f-params">Parameters: ${esc(paramEcho(rep, p).map(([k, v]) => `${k}: ${v}`).join("; "))}</div>
        <div class="rep-f-actions"><button type="submit" class="btn btn-ink">Save the subscription</button><button type="button" class="btn" data-act="sub-close">Close</button></div>
      </form>
      <div class="rep-sub-saved"><div class="rep-sub-h">Subscriptions to this report in this browser</div>${subsTable(loadSubs().filter((s) => s.rid === rep.id), true)}</div>
    </div>`;
  }
  function saveSub(form) {
    const rep = REP[S.rid];
    if (!rep) return;
    const p = resolveParams(rep), fd = new FormData(form), kind = fd.get("kind") || "schedule";
    const fmtSel = form.querySelector("select[name=format]");
    const list = loadSubs();
    list.unshift({
      id: `s${Date.now().toString(36)}`, rid: rep.id, title: rep.title, kind, when: kind === "alert" ? fd.get("cond") : fd.get("schedule"),
      format: fd.get("format"), formatLabel: fmtSel ? fmtSel.options[fmtSel.selectedIndex].text : "", to: String(fd.get("to") || "").trim() || "No recipients",
      burst: !!fd.get("burst"), params: p, paramsText: paramEcho(rep, p).map(([k, v]) => `${k}: ${v}`).join("; "), saved: new Date().toISOString().slice(0, 10),
    });
    saveSubs(list);
  }

  // ===== Screen: headline, library, viewer =================================================================================
  function ctxLite() {
    if (window.RCM_EXPLORE) return ctx();
    if (X) return X;
    const D = R().DATA, payers = D.meta.payers || [];
    const months = (D.kpi_month || []).map((r) => String(r.month).slice(0, 7)).sort();
    const asOfM = D.meta.as_of.slice(0, 7);
    return {
      E: null, D, cubes: {}, asOf: D.meta.as_of, asOfM, months, lastClosed: addM(asOfM, -1), fys: Array.from(new Set(months.map(fyOf))).sort().reverse(), curFY: fyOf(asOfM),
      hospitals: (D.meta.facilities || []).map((f) => f.name), payers, shortFc: Object.fromEntries(payers.map((p) => [p.short, p.fin_class])),
      byName: Object.fromEntries(payers.map((p) => [p.name, p])), kpi: Object.fromEntries((D.kpis || []).map((k) => [k.id, k])), lite: true,
    };
  }
  function hero() {
    const h = document.getElementById("repHeadline"), l = document.getElementById("repLede");
    if (!h || !l) return;
    const C2 = window.RCM_EXPLORE ? ctx() : ctxLite(), D = C2.D, ar = D.ar || {};
    const arTot = C2.cubes && C2.cubes.ar ? total("ar", {}, ["balance"]).balance : (ar.total || 0) - (ar.credit || 0);
    const nr = (C2.kpi.net_revenue || {}).value;
    h.textContent = `${REPORTS.length} paginated reports built on the dashboard's numbers, from the ${money(arTot)} aged trial balance to the ${mLong(C2.lastClosed)} close package`;
    l.innerHTML = `Revenue cycle teams at large Epic health systems send the month-end aged trial balance, the DNFB list, denials by payer and reason, gross to net, cash and write-offs as PDF and Excel files. `
      + `Each report here lays out the dashboard's own figures on US Letter pages, with a running header, group subtotals and page numbers. Receivables total <b>${esc(money(arTot))}</b> and ${esc(C2.curFY)} net revenue to date is <b>${esc(money(nr))}</b>, the same as on Insights. `
      + `Any report prints or saves as PDF and downloads for Excel, and a click on a number opens it in Explore. Reports that list patients say so on every page.`;
  }
  function howCols() {
    return [
      { label: "One set of numbers", html: "Reports are computed in your browser from the same Explore cubes and dashboard data as the other tabs, so a total here matches the KPI on Insights and the pivot in Explore. Account listings come from the same database as the Explore drill-down." },
      { label: "Pages, print and PDF", html: "Each report is laid out on US Letter pages by measuring every row. Column headings and open group headings repeat on each page and subtotals stay with their rows. Some reports start a new page for each financial class, payer or payer type. Print or save as PDF sends only the pages to the browser's print dialog, where Save as PDF writes the file." },
      { label: "Excel", html: "Download for Excel writes an .xlsx file with a sheet for each section and for each group where the report breaks pages. A flat Data sheet holds the same rows without groups, for pivot tables. Columns keep their types and totals are bold." },
      { label: "In Fabric", html: "These would be Power BI paginated reports, built in Power BI Report Builder on the revenue cycle semantic model that Explore and the dashboard use. Fabric exports them to PDF and Excel and runs them on a schedule through subscriptions. A dynamic subscription sends each hospital or payer its own copy." },
      { label: "Drill and patient data", html: "Click a number to open Explore filtered to it, or right-click a row or section to ask Copilot about it. Summary reports carry no patient identifiers. Reports that list accounts flag synthetic identifiers." },
    ];
  }
  function libraryHtml() {
    const subs = loadSubs();
    const list = REPORTS.filter((r) => (!S.aud || r.aud === S.aud) && (!S.cad || r.cad === S.cad));
    const chips = (label, cur, opts, attr) => `<div class="rep-chipline"><span class="rep-chiplabel">${esc(label)}</span><div class="chips-row">${opts.map(([v, t]) =>
      `<button type="button" class="chip-btn${cur === v ? " on" : ""}" data-${attr}="${esc(v)}" aria-pressed="${cur === v}">${esc(t)}</button>`).join("")}</div></div>`;
    const C2 = ctxLite();
    const plist = (r) => { try { return r.params(S.params[r.id] || {}).map((d, i) => (i ? lcFirst(d.list || d.label) : d.list || d.label)).join(", "); } catch (e) { return ""; } };
    const prevX = X;
    X = C2;
    const rowsHtml = AUD.map((a) => {
      const rs = list.filter((r) => r.aud === a.id);
      if (!rs.length) return "";
      return `<tbody><tr class="rep-grp"><td colspan="4"><b>${esc(a.label)}</b><span data-n="${rs.length}" data-who="${esc(lcFirst(a.who))}">${rs.length} ${rs.length === 1 ? "report" : "reports"} for ${esc(lcFirst(a.who))}</span></td></tr>${rs.map((r) => `<tr class="rep-row" data-open="${r.id}" data-find-text="${esc(`${REP_NO[r.id]} ${r.title} ${r.code} ${r.purpose} ${r.cad} ${r.also || ""}`.toLowerCase())}">
        <td><div class="rep-item"><span class="rep-n">${REP_NO[r.id]}</span><div class="rep-item-b"><button type="button" class="rep-open" data-open="${r.id}">${esc(r.title)}</button><span class="rep-code mono">${esc(r.code)}</span><div class="rep-purpose">${esc(r.purpose)}</div></div></div></td>
        <td class="rep-cad">${esc(r.cad)}${r.also ? `<span>${esc(cap(r.also))}</span>` : ""}</td>
        <td class="rep-plist">${esc(plist(r))}</td>
        <td class="rep-lay">${orientLabel(r.orient, true)}${r.phi ? `<span class="rep-phi">${r.phiScope === "appendix" ? "Appendix lists patients" : "Lists patients"}</span>` : ""}</td></tr>`).join("")}</tbody>`;
    }).join("");
    X = prevX;
    return `<div class="rep-top">
        <div><h2 class="rep-h2">Report library</h2><p>${REPORTS.length} reports for ${AUD.length} audiences. Open one to see its pages and change its parameters, then print it or download it for Excel.</p></div>
        <div class="rep-top-tools">
          <button type="button" class="info-toggle" data-info-toggle aria-expanded="false" aria-controls="repHowDrawer"><span>How Reports work</span><svg class="info-chev" width="12" height="12" viewBox="0 0 12 12"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg></button>
          <button type="button" class="info-toggle" data-subs-toggle aria-expanded="${S.subsListOpen}"><span>Subscriptions${subs.length ? ` (${subs.length})` : ""}</span><svg class="info-chev" width="12" height="12" viewBox="0 0 12 12"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg></button>
        </div>
      </div>
      <div class="info-drawer" id="repHowDrawer"><div><div class="info-panel"><div class="info-cols">${howCols().map((c) => `<div><span class="info-col-label">${esc(c.label)}</span><p>${c.html}</p></div>`).join("")}</div></div></div></div>
      <div class="rep-subs-list"${S.subsListOpen ? "" : " hidden"}><p class="rep-subs-note">Subscriptions saved in this browser. Delivery runs in Fabric, where each one would be a Power BI paginated report subscription or an Activator rule.</p>${subsTable(subs)}</div>
      <div class="rep-filters">${chips("Audience", S.aud, [["", "All"]].concat(AUD.map((a) => [a.id, a.label])), "aud")}${chips("Cadence", S.cad, [["", "Any"]].concat(CADENCES.map((c) => [c, c])), "cad")}
        <div class="rep-chipline"><label class="rep-chiplabel" for="repFind">Find</label><div><input type="search" id="repFind" class="rep-find" data-find placeholder="Name, code or topic, such as DNFB" value="${esc(S.q || "")}" autocomplete="off" /></div></div></div>
      <table class="data-table rep-cat"><thead><tr><th>Report</th><th>Cadence</th><th>Parameters</th><th>Layout</th></tr></thead>${rowsHtml || `<tbody><tr><td colspan="4">No report matches these filters.</td></tr></tbody>`}</table>
      <p class="rep-find-none" hidden></p>`;
  }
  function railHtml() {
    return `<nav class="rep-rail" aria-label="Report library" data-no-gloss><a class="rep-rail-lib" href="#rep-library">Report library</a>${AUD.map((a) => `<div class="rep-rail-g"><div class="rep-rail-h">${esc(a.label)}</div><ul>${REPORTS.filter((r) => r.aud === a.id).map((r) =>
      `<li><a href="#rep-${r.id}" data-rail="${r.id}"${r.id === S.rid ? ' class="on" aria-current="page"' : ""}><span class="rep-rail-n">${REP_NO[r.id]}</span><span>${esc(r.title)}</span></a></li>`).join("")}</ul></div>`).join("")}</nav>`;
  }
  function viewerHtml(rep) {
    return `${railHtml()}<div class="rep-main">
      <div class="rep-vhead">
        <div class="rep-crumb"><a href="#rep-library">Report library</a><span aria-hidden="true">/</span><span>${esc(audLabel(rep.aud))}</span>
          <label class="rep-jump" data-no-gloss><span>Open another report</span><select data-jump>${AUD.map((a) => `<optgroup label="${esc(a.label)}">${REPORTS.filter((r) => r.aud === a.id).map((r) =>
            `<option value="${esc(r.id)}"${r.id === rep.id ? " selected" : ""}>${REP_NO[r.id]}. ${esc(r.title)}</option>`).join("")}</optgroup>`).join("")}</select></label></div>
        <div class="rep-vtitle" data-no-gloss><h2 class="rep-h2">${esc(rep.title)}</h2><span class="mono">${esc(rep.code)} v1</span></div>
        <p class="rep-vsub">${esc(rep.purpose)} ${esc(rep.cad)}${rep.also ? `, with a ${esc(rep.also)}` : ""}; ${esc(orientLabel(rep.orient))}.${rep.phi ? ` ${rep.phiScope === "appendix" ? "The appendix lists patients." : "Lists patients."}` : ""}</p>
      </div>
      <div class="rep-pbar" role="group" aria-label="Report parameters"></div>
      <div class="rep-tools">
        <button type="button" class="btn btn-ink" data-act="print" disabled>${R().ic ? R().ic("print") : ""}<span>Print or save as PDF</span></button>
        <button type="button" class="btn" data-act="xlsx" disabled>${R().ic ? R().ic("export") : ""}<span>Download for Excel</span></button>
        <button type="button" class="btn" data-act="csv" hidden>Download every row (CSV)</button>
        <button type="button" class="btn" data-act="sub" aria-expanded="false">Subscribe</button>
        <span class="rep-pinfo" data-pinfo></span>
      </div>
      <div class="rep-subpanel" hidden></div>
      <div class="rep-note" data-note hidden></div>
      <nav class="rep-jumps" data-jumps aria-label="Sections of the report" hidden></nav>
      <div class="rep-desk" aria-label="Report pages" data-no-gloss><p class="rep-wait">Loading the report data.</p></div>
    </div>`;
  }
  function pbarHtml(rep, p) {
    return rep.params(p).map((d) => `<div class="filter-pick${p[d.id] !== d.def ? " has-value" : ""}"><label for="repP-${d.id}">${esc(d.label)}</label><select id="repP-${d.id}" data-param="${d.id}">${d.opts.map(([v, t]) =>
      `<option value="${esc(v)}"${v === p[d.id] ? " selected" : ""}>${esc(t)}</option>`).join("")}</select></div>`).join("");
  }
  function setNote(html) {
    const el = document.querySelector("#repApp [data-note]");
    if (!el) return;
    el.hidden = !html;
    el.innerHTML = html || "";
  }
  function updateTools() {
    const app = document.getElementById("repApp"), b = S.built;
    if (!app || !b) return;
    const pinfo = app.querySelector("[data-pinfo]");
    if (pinfo) pinfo.textContent = `${b.pages.length} ${b.pages.length === 1 ? "page" : "pages"} · ${orientLabel(b.doc.orient)}`;
    app.querySelectorAll("[data-act=print], [data-act=xlsx]").forEach((x) => { x.disabled = false; });
    const csv = app.querySelector("[data-act=csv]"), L = b.L;
    if (csv) {
      const on = !!(b.spec && L && L.state === "ready" && !L.sample && L.total != null);
      csv.hidden = !on;
      if (on) csv.textContent = `Download all ${num(L.total)} rows (CSV)`;
    }
    const L2 = b.L;
    if (!b.spec || !L2) setNote("");
    else if (L2.state === "loading") setNote(`<span>Loading the ${esc(b.spec.what || "rows")} from the server. The first call after the server has been idle can take half a minute.</span><button type="button" class="btn" data-act="cancel">Cancel</button>`);
    else if (L2.state === "cancelled") setNote(`<span>The listing was cancelled.</span><button type="button" class="btn" data-act="reload">Load the listing</button>`);
    else if (L2.sample) setNote(`<span>${esc(L2.reason || "The listing uses the sample accounts.")}</span>`);
    else if (L2.total != null && L2.total > (L2.rows || []).length) setNote(`<span>The pages list the first ${num((L2.rows || []).length)} of ${num(L2.total)} ${esc(b.spec.what || "rows")}. The CSV has every row; it names patients and carries no sensitivity label, so keep it on a managed device.</span>`);
    else setNote("");
  }
  function rescale() {
    const desk = document.querySelector("#repApp .rep-desk");
    if (!desk || !S.built) return;
    const [Wd, Hd] = SIZE[S.built.doc.orient];
    const cs2 = getComputedStyle(desk), avail = desk.clientWidth - parseFloat(cs2.paddingLeft || 0) - parseFloat(cs2.paddingRight || 0);
    // Pages fill the desk, up to 1.3 times their printed size, so the type reads well on screen; print uses the real size.
    const s = Math.min(1.3, Math.max(0.3, avail / Wd));
    desk.querySelectorAll(".rep-slot").forEach((sl) => {
      sl.style.width = `${Math.floor(Wd * s)}px`;
      sl.style.height = `${Math.floor(Hd * s)}px`;
      sl.firstElementChild.style.transform = s !== 1 ? `scale(${s})` : "";
    });
  }

  // Builds, measures and paginates the open report; reuses the pages when nothing changed.
  async function showDoc(force) {
    const rep = REP[S.rid], app = document.getElementById("repApp");
    if (!rep || !app) return;
    const desk = app.querySelector(".rep-desk");
    if (!desk) return;
    const token = ++S.token;
    if (!window.RCM_EXPLORE) {
      try { await R().loadExplore(); } catch (e) { desk.innerHTML = `<p class="rep-wait">The report data did not load: ${esc(e.message)}</p>`; return; }
      if (token !== S.token) return;
      hero();
    }
    ctx();
    if (S.pending && S.pending.id === rep.id) { resolveParams(rep, S.pending.params); S.pending = null; }
    const p = resolveParams(rep);
    const pbar = app.querySelector(".rep-pbar");
    if (pbar && pbar.dataset.for !== JSON.stringify([rep.id, p])) { pbar.innerHTML = pbarHtml(rep, p); pbar.dataset.for = JSON.stringify([rep.id, p]); }
    const spec = rep.listing ? rep.listing(p) : null;
    const L = spec ? listingState(spec) : null;
    const key = JSON.stringify([rep.id, p, L ? [L.state, (L.rows || []).length, L.total, !!L.sample] : null, !!(window.RCMExplore && window.RCMExplore.href)]);
    if (!force && S.built && S.built.key === key && desk.querySelector(".rep-slot")) { rescale(); updateTools(); syncPrint(); return; }
    let doc;
    try { doc = buildDoc(rep, p, L); } catch (e) { console.error(e); desk.innerHTML = `<p class="rep-wait">This report could not be built: ${esc(e.message)}</p>`; return; }
    if (!desk.querySelector(".rep-slot")) desk.innerHTML = `<p class="rep-wait">Laying out the pages.</p>`;
    await fontsReady();
    if (token !== S.token) return;
    const items = flatten(doc), Mz = measure(doc, items);
    let pages = null, ctxL = null;
    for (let pass = 0, safety = 2; pass < 4; pass++, safety += 10) {
      pages = paginate(doc, items, Mz, safety);
      ctxL = linker();
      desk.innerHTML = pagesHtml(doc, items, pages, ctxL);
      const over = Array.from(desk.querySelectorAll(".rs-body")).some((el) => el.scrollHeight > el.clientHeight + 1);
      if (!over) break;
    }
    S.built = { key, doc, items, pages, links: ctxL.list, rep, p, L, spec };
    const jumps = app.querySelector("[data-jumps]");
    if (jumps) {
      const secs = doc.sections.filter((x) => ctxL.secPage[x.num] != null);
      jumps.hidden = secs.length < 2;
      jumps.innerHTML = secs.length < 2 ? "" : `<span class="rep-jumps-h">Sections</span>${secs.map((x) => `<a href="#${esc(x.anchor)}" data-toc="${esc(x.anchor)}"><span class="rep-jumps-n">${x.num}</span>${esc(x.short)}<span class="rep-jumps-p">page ${ctxL.secPage[x.num]}</span></a>`).join("")}`;
    }
    rescale();
    bindDocAsk(desk);
    updateTools();
    syncPrint();
  }
  function bindDocAsk(desk) {
    const b = S.built, doc = b.doc, ptxt = paramsLine(doc);
    desk.querySelectorAll("table.rt[data-t]").forEach((t) => {
      const it = b.items[Number(t.dataset.t)];
      if (!it) return;
      const tbl = it.b.tbl;
      t.querySelectorAll("tr[data-ri]").forEach((tr) => {
        const r = tbl.rows[Number(tr.dataset.ri)];
        if (!r || r.k === "g0" || r.k === "g1" || !r.cells) return;
        const vals = tbl.cols.map((c, i) => (i === 0 ? null : `${c.label}${c.hg ? ` (${c.hg})` : ""} ${plain(r.types && r.types[i - 1] != null ? r.types[i - 1] : c.type, c.fmt && r.k === "d" && typeof r.cells[i] === "string" ? c.fmt(r.cells[i]) : r.cells[i])}`)).filter((x) => x && !/ $/.test(x));
        const who = r.acct ? `${r.raw.patient_name || ""}${r.raw.account_id ? `, account ${r.raw.account_id}` : ""}` : r.node ? r.node.path.map((x) => x[1]).join(" › ") || r.label : r.label || String(r.cells[0] || "");
        const title = r.acct ? (r.raw.patient_name || String(r.cells[0])) : r.label || String(r.cells[0] || "");
        R().bindAsk(tr, {
          kind: r.acct ? "Report listing" : r.k === "t" ? "Report total" : "Report row", title, sub: `${doc.title} · ${doc.entity} · ${doc.period}`,
          context: `${doc.title} (${doc.code}), ${doc.entity}, ${doc.period}. Parameters: ${ptxt}. Section ${it.sec.num}, ${it.sec.title}. Row ${who}: ${vals.join("; ")}. Data as of ${X.asOf}.`,
          prompts: r.acct ? ["Draft the next step for this account.", "Why is this account still open, and what is the deadline?", "Which other accounts in this report share its payer and reason?"]
            : [`What is driving ${title} in the ${doc.title.toLowerCase()}?`, `How has ${title} changed over the last 13 months?`, `Which accounts make up ${title}, and which should we work first?`],
        });
      });
    });
    desk.querySelectorAll(".sx-head[data-sec]").forEach((h) => {
      const s = doc.sections[Number(h.dataset.sec)];
      if (!s) return;
      const f = (s.blocks.find((x) => x.t === "facts") || { items: [] }).items.map((x) => `${x.k} ${x.v}${x.n ? ` (${x.n})` : ""}`);
      const tb = s.blocks.find((x) => x.t === "table");
      const tot = tb ? tb.tbl.rows.find((r) => r.k === "t") : null;
      const totTxt = tot ? tb.tbl.cols.map((c, i) => (i === 0 ? null : `${c.label} ${plain(c.type, tot.cells[i])}`)).filter((x) => x && !/ $/.test(x)).slice(0, 10).join("; ") : "";
      R().bindAsk(h, {
        kind: "Report section", title: `${s.num}. ${s.title}`, sub: `${doc.title} · ${doc.entity} · ${doc.period}`,
        context: `${doc.title} (${doc.code}), ${doc.entity}, ${doc.period}. Parameters: ${ptxt}. Section ${s.num}, ${s.title}. ${f.length ? `Key figures: ${f.join("; ")}. ` : ""}${tot ? `${tot.label}: ${totTxt}. ` : ""}Data as of ${X.asOf}.`,
        prompts: [`Summarize ${s.title.toLowerCase()} for the ${audLabel(doc.aud).toLowerCase()} team in three sentences.`, "What changed from the prior month, and why?", "What should we do about the largest item in this section?"],
      });
    });
    desk.querySelectorAll(".sx-facts .fx").forEach((el) => {
      const k = el.querySelector(".fx-k").textContent, v = el.querySelector(".fx-v").textContent, n = (el.querySelector(".fx-n") || { textContent: "" }).textContent;
      R().bindAsk(el, {
        kind: "Report figure", title: `${k}: ${v}`, sub: `${doc.title} · ${doc.entity} · ${doc.period}`,
        context: `${doc.title} (${doc.code}), ${doc.entity}, ${doc.period}. Parameters: ${ptxt}. ${k}: ${v}${n ? ` (${n})` : ""}. Data as of ${X.asOf}.`,
        prompts: [`What is driving ${k.toLowerCase()}?`, `How does ${k.toLowerCase()} compare with last year and with the benchmark?`, `Break ${k.toLowerCase()} down by hospital and payer.`],
      });
    });
  }

  // --- print ------------------------------------------------------------------------------------------------------------
  function setPageCss(orient) {
    let el = document.getElementById("repPageCss");
    if (!el) { el = document.createElement("style"); el.id = "repPageCss"; document.head.appendChild(el); }
    const css = orient ? `@page { size: ${orient === "wide" ? "11in 8.5in" : "8.5in 11in"}; margin: 0; }` : "";
    if (el.textContent !== css) el.textContent = css;
  }
  function syncPrint() {
    const on = document.documentElement.getAttribute("data-view") === VIEW && S.mode === "report" && !!S.built && !!document.querySelector("#repApp .rep-slot");
    document.documentElement.classList.toggle("rep-doc", on);
    setPageCss(on ? S.built.doc.orient : null);
  }
  window.addEventListener("beforeprint", syncPrint);

  // ===== Mode and events ===================================================================================================
  function routeFromHash() {
    const raw = decodeURIComponent((location.hash || "").slice(1));
    if (raw === "rep-library") { S.mode = "library"; return true; }
    if (raw.startsWith("rep-") && REP[raw.slice(4)]) { S.mode = "report"; S.rid = raw.slice(4); return true; }
    return raw === VIEW;
  }
  function ensureShell(app) {
    if (app.dataset.repShell) return;
    app.dataset.repShell = "1";
    app.innerHTML = `<div class="rep-lib" id="rep-library" hidden></div><div class="rep-view" hidden></div>`;
    app.addEventListener("click", onClick);
    app.addEventListener("change", onChange);
    app.addEventListener("input", (ev) => { if (ev.target.matches && ev.target.matches("[data-find]")) { S.q = ev.target.value; applyFind(); } });
    app.addEventListener("submit", (ev) => {
      const form = ev.target.closest("[data-subform]");
      if (!form) return;
      ev.preventDefault();
      saveSub(form);
      openSub(true);
      renderSubsCounts();
    });
    app.addEventListener("keydown", (ev) => {
      if ((ev.key === "Enter" || ev.key === " ") && ev.target.classList && ev.target.classList.contains("dl")) { ev.preventDefault(); ev.target.click(); }
    });
    app.addEventListener("mouseover", (ev) => {
      const dl = ev.target.closest && ev.target.closest(".rep-desk .dl");
      if (!dl || !S.built) return;
      const cfg = S.built.links[Number(dl.dataset.dl)];
      if (cfg) R().showTip(ev, drillTip(cfg));
    });
    app.addEventListener("mousemove", (ev) => { if (ev.target.closest && ev.target.closest(".rep-desk .dl")) R().moveTip(ev); });
    app.addEventListener("mouseout", (ev) => { if (ev.target.closest && ev.target.closest(".rep-desk .dl")) R().hideTip(); });
    if (window.ResizeObserver) {
      let raf = 0;
      new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(rescale); }).observe(app);
    }
  }
  function renderSubsCounts() {
    const b = document.querySelector("#repApp [data-subs-toggle] span");
    if (b) { const n = loadSubs().length; b.textContent = `Subscriptions${n ? ` (${n})` : ""}`; }
  }
  function openSub(on) {
    const app = document.getElementById("repApp"), panel = app && app.querySelector(".rep-subpanel"), btn = app && app.querySelector("[data-act=sub]");
    if (!panel) return;
    S.subOpen = on;
    panel.hidden = !on;
    if (btn) btn.setAttribute("aria-expanded", String(on));
    if (on) { const rep = REP[S.rid]; panel.innerHTML = subFormHtml(rep, resolveParams(rep)); }
  }
  function onClick(ev) {
    const t = ev.target;
    const dl = t.closest(".rep-desk .dl");
    if (dl && S.built) {
      const cfg = S.built.links[Number(dl.dataset.dl)];
      R().hideTip();
      if (window.RCMExplore && typeof window.RCMExplore.open === "function") { ev.preventDefault(); drill(cfg); return; }
      if (!dl.getAttribute("href")) { ev.preventDefault(); drill(cfg); }
      return;
    }
    const toc = t.closest("[data-toc]");
    if (toc) {
      ev.preventDefault();
      const el = document.getElementById(toc.dataset.toc);
      if (el) el.closest(".rep-slot").scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    const acct = t.closest(".rep-desk tr.acct");
    if (acct && S.built) {
      const it = S.built.items[Number(acct.closest("table").dataset.t)], r = it && it.b.tbl.rows[Number(acct.dataset.ri)];
      if (r && r.acct && window.RCMDrawer) window.RCMDrawer.open(r.acct.id, r.acct.fb);
      return;
    }
    const open = t.closest("[data-open]");
    if (open && !t.closest("a")) { location.hash = `#rep-${open.dataset.open}`; return; }
    const chip = t.closest("[data-aud], [data-cad]");
    if (chip) {
      if (chip.dataset.aud != null) S.aud = chip.dataset.aud;
      if (chip.dataset.cad != null) S.cad = chip.dataset.cad;
      renderLibrary();
      return;
    }
    if (t.closest("[data-subs-toggle]")) {
      S.subsListOpen = !S.subsListOpen;
      const el = document.querySelector("#repApp .rep-subs-list");
      if (el) { el.hidden = !S.subsListOpen; el.innerHTML = `<p class="rep-subs-note">Subscriptions saved in this browser. Delivery runs in Fabric, where each one would be a Power BI paginated report subscription or an Activator rule.</p>${subsTable(loadSubs())}`; }
      t.closest("[data-subs-toggle]").setAttribute("aria-expanded", String(S.subsListOpen));
      return;
    }
    const un = t.closest("[data-unsub]");
    if (un) {
      saveSubs(loadSubs().filter((s) => s.id !== un.dataset.unsub));
      if (S.mode === "report" && S.subOpen) openSub(true);
      const el = document.querySelector("#repApp .rep-subs-list");
      if (el && !el.hidden) el.innerHTML = `<p class="rep-subs-note">Subscriptions saved in this browser. Delivery runs in Fabric, where each one would be a Power BI paginated report subscription or an Activator rule.</p>${subsTable(loadSubs())}`;
      renderSubsCounts();
      return;
    }
    const kind = t.closest("[data-kind]");
    if (kind) {
      const form = kind.closest("form");
      form.querySelectorAll("[data-kind]").forEach((b) => b.setAttribute("aria-pressed", String(b === kind)));
      form.querySelector("input[name=kind]").value = kind.dataset.kind;
      form.querySelectorAll("[data-for]").forEach((el) => { el.hidden = el.dataset.for !== kind.dataset.kind; });
      return;
    }
    const act = t.closest("[data-act]");
    if (!act) return;
    const a = act.dataset.act;
    if (a === "print" && S.built) { syncPrint(); window.print(); }
    else if (a === "xlsx" && S.built && window.RCMXlsx) window.RCMXlsx.download(`${fileBase(S.built.doc)}.xlsx`, workbook(S.built.doc));
    else if (a === "csv") downloadCsv(act);
    else if (a === "sub") openSub(!S.subOpen);
    else if (a === "sub-close") openSub(false);
    else if (a === "cancel" && S.built && S.built.L) { S.listings.set(S.built.L.key, { state: "cancelled", key: S.built.L.key }); showDoc(); }
    else if (a === "reload" && S.built && S.built.L) { S.listings.delete(S.built.L.key); showDoc(); }
  }
  async function downloadCsv(btn) {
    const b = S.built;
    if (!b || !b.spec || !window.RCM_CHAT) return;
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Preparing the CSV";
    try {
      const req = Object.assign({}, b.spec.req, { format: "csv", offset: 0 });
      delete req.limit;
      const text = await window.RCM_CHAT.exploreRows(req);
      saveBlob(new Blob([text], { type: "text/csv;charset=utf-8" }), `${fileBase(b.doc)} rows.csv`);
    } catch (e) {
      setNote(`<span>The CSV could not be prepared: ${esc(e.message)}</span>`);
    } finally {
      btn.disabled = false;
      btn.textContent = label;
    }
  }
  function onChange(ev) {
    const jump = ev.target.closest("[data-jump]");
    if (jump) { if (REP[jump.value] && jump.value !== S.rid) location.hash = `rep-${jump.value}`; return; }
    const sel = ev.target.closest("[data-param]");
    if (!sel || !S.rid) return;
    const rep = REP[S.rid];
    S.params[rep.id] = Object.assign({}, S.params[rep.id] || {}, { [sel.dataset.param]: sel.value });
    resolveParams(rep);
    if (S.subOpen) openSub(true);
    showDoc();
  }
  function renderLibrary() {
    const app = document.getElementById("repApp");
    if (!app) return;
    const lib = app.querySelector(".rep-lib");
    lib.innerHTML = libraryHtml();
    R().bindInfoToggles(lib);
    applyFind();
  }
  // Narrows the library to the reports whose number, name, code or purpose contain every word typed
  function applyFind() {
    const lib = document.querySelector("#repApp .rep-lib");
    if (!lib) return;
    const words = String(S.q || "").toLowerCase().split(/\s+/).filter(Boolean);
    let shown = 0;
    lib.querySelectorAll(".rep-cat tbody").forEach((tb) => {
      let n = 0;
      tb.querySelectorAll(".rep-row").forEach((tr) => {
        const t = tr.dataset.findText || "", on = words.every((w) => t.includes(w));
        tr.hidden = !on;
        if (on) n += 1;
      });
      if (tb.querySelector(".rep-row")) tb.hidden = !n;
      const cnt = tb.querySelector("[data-n]");
      if (cnt) { const all = Number(cnt.dataset.n); cnt.textContent = `${words.length ? `${n} of ${all}` : all} ${all === 1 ? "report" : "reports"} for ${cnt.dataset.who}`; }
      shown += n;
    });
    const none = lib.querySelector(".rep-find-none");
    if (none) {
      none.hidden = !(words.length && !shown);
      none.textContent = words.length && !shown ? `No report matches “${S.q.trim()}”${S.aud || S.cad ? " with these filters" : ""}.` : "";
    }
  }
  function renderMode() {
    const app = document.getElementById("repApp");
    if (!app) return;
    ensureShell(app);
    const lib = app.querySelector(".rep-lib"), view = app.querySelector(".rep-view");
    S.shown = `${S.mode}:${S.rid}`;
    if (R().hideTip) R().hideTip();
    // An open report hides the tab's headline so its pages start near the top
    const pane = document.getElementById("view-reports");
    if (pane) pane.classList.toggle("rep-is-open", S.mode === "report" && !!REP[S.rid]);
    if (S.mode === "report" && REP[S.rid]) {
      lib.hidden = true;
      view.hidden = false;
      if (view.dataset.rid !== S.rid) {
        view.dataset.rid = S.rid;
        S.subOpen = false;
        S.built = null;
        view.innerHTML = viewerHtml(REP[S.rid]);
      } else {
        view.querySelectorAll(".rep-rail a[data-rail]").forEach((a) => { const on = a.dataset.rail === S.rid; a.classList.toggle("on", on); if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
      }
      showDoc();
    } else {
      S.mode = "library";
      S.shown = "library:";
      view.hidden = true;
      lib.hidden = false;
      renderLibrary();
      syncPrint();
    }
  }
  function render() {
    const app = document.getElementById("repApp");
    if (!app) return;
    routeFromHash();
    hero();
    renderMode();
    if (!window.RCM_EXPLORE) R().loadExplore().then(() => { ctx(); hero(); }).catch(() => {});
  }
  window.addEventListener("hashchange", () => {
    if (R().hideTip) R().hideTip();
    const raw = decodeURIComponent((location.hash || "").slice(1));
    if (!raw.startsWith("rep-") || !(raw === "rep-library" || REP[raw.slice(4)])) { syncPrint(); return; }
    routeFromHash();
    if (S.shown !== `${S.mode}:${S.rid}` || !document.querySelector("#repApp .rep-slot")) {
      renderMode();
      const app = document.getElementById("repApp");
      if (app && raw !== "rep-library") requestAnimationFrame(() => window.scrollTo({ top: Math.max(0, app.getBoundingClientRect().top + window.scrollY - 70), behavior: "instant" }));
    }
  });
  new MutationObserver(syncPrint).observe(document.documentElement, { attributes: true, attributeFilter: ["data-view"] });
  R().onRender(VIEW, render);

  // ===== Public API ========================================================================================================
  function card(el, id, params) {
    const rep = REP[id];
    if (!el || !rep) return false;
    el.innerHTML = `<div class="rep-card">
      <div class="rep-card-top"><span>Report · ${esc(rep.code)}</span><span>${esc(rep.cad)} · ${esc(audLabel(rep.aud))}</span></div>
      <div class="rep-card-title">${esc(rep.title)}</div>
      <p class="rep-card-p">${esc(rep.purpose)}</p>
      <dl class="rep-card-figs"><div class="rep-card-wait">Loading the figures.</div></dl>
      <div class="rep-card-foot"><span class="rep-card-params"></span><button type="button" class="btn btn-ink">Open the report</button></div>
    </div>`;
    el.querySelector("button").addEventListener("click", () => window.RCMReports.open(id, params));
    R().loadExplore().then(() => {
      ctx();
      const p = resolveParams(rep, params, true);
      const doc = buildDoc(rep, p, rep.listing ? { state: "loading" } : null);
      const f = ((doc.sections[0] || { blocks: [] }).blocks.find((b) => b.t === "facts") || { items: [] }).items.slice(0, 3);
      el.querySelector(".rep-card-figs").innerHTML = f.map((x) => `<div><dt>${esc(x.k)}</dt><dd>${esc(x.v)}</dd>${x.n ? `<span>${esc(x.n)}</span>` : ""}</div>`).join("");
      el.querySelector(".rep-card-params").textContent = [doc.entity, doc.period].filter(Boolean).join(" · ");
      R().bindAsk(el.querySelector(".rep-card"), {
        kind: "Report", title: rep.title, sub: `${doc.entity} · ${doc.period}`,
        context: `${rep.title} (${rep.code}): ${rep.purpose} ${f.map((x) => `${x.k} ${x.v}${x.n ? ` (${x.n})` : ""}`).join("; ")}. Parameters: ${paramsLine(doc)}. Data as of ${X.asOf}.`,
        prompts: [`What stands out in the ${rep.title.toLowerCase()}?`, "Who should receive this report, and how often?", "What changed from last month?"],
      });
    }).catch((e) => { el.querySelector(".rep-card-figs").innerHTML = `<div class="rep-card-wait">The figures did not load: ${esc(e.message)}</div>`; });
    return true;
  }
  window.RCMReports = {
    open(id, params) {
      const rep = REP[id];
      if (!rep) return false;
      if (params) {
        if (window.RCM_EXPLORE) { ctx(); resolveParams(rep, params); } else S.pending = { id, params };
      }
      S.mode = "report";
      S.rid = id;
      if (location.hash !== `#rep-${id}`) location.hash = `#rep-${id}`;
      else { R().showView(VIEW); renderMode(); }
      if (S.shown === `report:${id}` && document.querySelector("#repApp .rep-slot")) showDoc();
      return true;
    },
    list() { return REPORTS.map((r) => ({ id: r.id, title: r.title, audience: audLabel(r.aud), cadence: r.cad, purpose: r.purpose })); },
    card,
  };
})();
