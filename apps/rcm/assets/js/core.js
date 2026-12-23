/* Core: data, state and roles, formatting, theme, tooltips, sparklines, tab routing, chapters and the contents rail.
   Every tab registers a render function with RCM.onRender(view, fn); it runs when the tab is first shown and again
   after a theme change or resize, so charts always pick up the current colors and width. */
(function () {
  "use strict";

  const D = window.RCM_DATA;
  const ROLES = [
    { id: "cfo", label: "Chief financial officer", short: "CFO", who: "the chief financial officer" },
    { id: "vprc", label: "VP revenue cycle", short: "VP revenue cycle", who: "the VP of revenue cycle" },
    { id: "access", label: "Patient access", short: "Patient access", who: "patient access" },
    { id: "him", label: "HIM, coding and CDI", short: "HIM and CDI", who: "HIM, coding and CDI" },
    { id: "pfs", label: "Business office and denials", short: "Business office", who: "the business office and denials team" },
    { id: "contracting", label: "Managed care", short: "Managed care", who: "managed care" },
  ];
  let savedRole = null;
  try { savedRole = localStorage.getItem("rcm-role"); } catch (e) {}
  const STATE = { view: "overview", role: ROLES.some((r) => r.id === savedRole) ? savedRole : "vprc" };
  const listeners = [];
  const renderers = {};
  const rendered = {};

  function onStateChange(fn) { listeners.push(fn); }
  function setState(patch) {
    Object.assign(STATE, patch);
    if (patch.role) { try { localStorage.setItem("rcm-role", patch.role); } catch (e) {} }
    listeners.forEach((fn) => fn(STATE, patch));
    if (patch.role) { staleOthers(); rerender(STATE.view); }
  }
  function onRender(view, fn) { (renderers[view] = renderers[view] || []).push(fn); }
  // runs after every renderer of the tab, so a step can work on what they all drew (the strip sorts every tile)
  const after = {};
  function afterRender(view, fn) { (after[view] = after[view] || []).push(fn); }
  // Tabs drawn earlier redraw when next shown, so a theme, role or width change reaches every tab.
  function staleOthers() { Object.keys(rendered).forEach((v) => { if (v !== STATE.view) rendered[v] = false; }); }
  function rerender(view) {
    (renderers[view] || []).forEach((fn) => { try { fn(STATE); } catch (e) { console.error(e); } });
    (after[view] || []).forEach((fn) => { try { fn(STATE); } catch (e) { console.error(e); } });
    rendered[view] = true;
    // definitions on hover for the abbreviations in the tab's text (assets/js/glossary.js)
    if (window.RCMGlossary && window.RCMGlossary.annotate) { try { window.RCMGlossary.annotate(document.getElementById(`view-${view}`)); } catch (e) { console.error(e); } }
    bindInfoToggles(document.getElementById(`view-${view}`));
    if (view === STATE.view) railFor(view);
  }

  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const esc = (s) => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  // --- formatting -----------------------------------------------------------------------------------------------
  function usd(v, digits) {
    if (v == null || isNaN(v)) return "—";
    const a = Math.abs(v), s = v < 0 ? "-" : "";
    if (a >= 1e9) return `${s}$${(a / 1e9).toFixed(digits ?? 2)}B`;
    if (a >= 1e6) return `${s}$${(a / 1e6).toFixed(digits ?? (a >= 1e8 ? 0 : 1))}M`;
    if (a >= 1e4) return `${s}$${(a / 1e3).toFixed(digits ?? 0)}K`;
    return `${s}$${Math.round(a).toLocaleString("en-US")}`;
  }
  const usdFull = (v) => (v == null ? "—" : `$${Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
  const pct = (v, d = 1) => (v == null || isNaN(v) ? "—" : `${(v * 100).toFixed(d)}%`);
  const num = (v, d = 0) => (v == null || isNaN(v) ? "—" : Number(v).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d }));
  const days = (v, d = 1) => (v == null || isNaN(v) ? "—" : `${Number(v).toFixed(d)}`);
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function parseDate(s) {
    if (s instanceof Date) return s;
    const m = String(s).match(/^(\d{4})-(\d{2})-(\d{2})/);
    return m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(s);
  }
  const date = (s) => { if (!s) return "—"; const d = parseDate(s); return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`; };
  const dateShort = (s) => { if (!s) return "—"; const d = parseDate(s); return `${d.getDate()} ${MONTHS[d.getMonth()]}`; };
  const monthLabel = (s) => { const d = parseDate(s); return `${MONTHS[d.getMonth()]} ${String(d.getFullYear()).slice(2)}`; };
  function fmt(kind, v) {
    switch (kind) {
      case "usd": return usd(v);
      case "usdfull": return usdFull(v);
      case "pct": return pct(v);
      case "pct0": return pct(v, 0);
      case "days": return v == null ? "—" : `${Number(v).toFixed(1)} days`;
      case "days1": return days(v);
      case "num3": return v == null ? "—" : Number(v).toFixed(3);
      case "num1": return v == null ? "—" : Number(v).toFixed(1);
      case "num": case "int": return num(v);
      case "number": return v == null ? "—" : num(v, Math.abs(v) < 100 ? 1 : 0);
      default: return v == null ? "—" : String(v);
    }
  }

  const FAC = Object.fromEntries((D.meta.facilities || []).map((f) => [f.code, f]));
  const PAYER = Object.fromEntries((D.meta.payers || []).map((p) => [p.id, p]));
  const facName = (code) => (FAC[code] ? FAC[code].name : code);
  const payerName = (id) => (PAYER[id] ? PAYER[id].name : String(id));
  const payerShort = (id) => (PAYER[id] ? PAYER[id].short : String(id));

  // --- tooltip ----------------------------------------------------------------------------------------------------
  const tipEl = document.getElementById("tooltip");
  function showTip(ev, html) { tipEl.innerHTML = html; tipEl.classList.add("on"); moveTip(ev); }
  function moveTip(ev) {
    const pad = 14, w = tipEl.offsetWidth || 260, h = tipEl.offsetHeight || 90;
    let x = ev.clientX + pad, y = ev.clientY + pad;
    if (x + w > window.innerWidth - 10) x = Math.max(10, ev.clientX - w - pad);
    if (y + h > window.innerHeight - 10) y = Math.max(10, ev.clientY - h - pad);
    tipEl.style.transform = `translate3d(${x}px, ${y}px, 0)`;
  }
  function hideTip() { tipEl.classList.remove("on"); }

  // --- sparkline (points: [{m: "2025-01-01", v: 0.1}]) ----------------------------------------------------------
  function drawSpark(el, points, opts = {}) {
    el.innerHTML = "";
    const valid = (points || []).filter((p) => p.v != null);
    if (valid.length < 2) return;
    const tiny = !!opts.tiny;
    const w = opts.width || (tiny ? Math.max(40, el.clientWidth || 64) : Math.max(140, el.clientWidth || 170)), h = opts.height || (tiny ? 24 : 52);
    const m = tiny ? { t: 3, r: 3, b: 3, l: 1 } : { t: 12, r: 8, b: 12, l: 8 };
    const x = d3.scaleTime().domain(d3.extent(valid, (d) => parseDate(d.m))).range([m.l, w - m.r]);
    const vals = valid.map((d) => d.v);
    if (opts.ref != null) vals.push(opts.ref);
    const lo = d3.min(vals), hi = d3.max(vals), pad = (hi - lo) * (tiny ? 0.08 : 0.25) || Math.abs(hi) * 0.05 || 1;
    const y = d3.scaleLinear().domain([lo - pad, hi + pad]).range([h - m.b, m.t]);
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h);
    const stroke = opts.color || css("--text");
    if (opts.ref != null) {
      svg.append("line").attr("x1", m.l).attr("x2", w - m.r).attr("y1", y(opts.ref)).attr("y2", y(opts.ref))
        .attr("stroke", css("--text-2")).attr("stroke-opacity", 0.45).attr("stroke-dasharray", "3,2");
    }
    const area = d3.area().x((d) => x(parseDate(d.m))).y0(h - m.b).y1((d) => y(d.v)).curve(d3.curveMonotoneX);
    if (!tiny) svg.append("path").datum(valid).attr("fill", stroke).attr("fill-opacity", 0.07).attr("d", area);
    svg.append("path").datum(valid).attr("fill", "none").attr("stroke", stroke).attr("stroke-width", tiny ? 1.5 : 1.7)
      .attr("d", d3.line().x((d) => x(parseDate(d.m))).y((d) => y(d.v)).curve(d3.curveMonotoneX));
    const last = valid[valid.length - 1];
    svg.append("circle").attr("cx", x(parseDate(last.m))).attr("cy", y(last.v)).attr("r", tiny ? 2.2 : 2.8).attr("fill", stroke);
    if (opts.fmt && !tiny) {
      svg.append("text").attr("x", w - m.r).attr("y", Math.max(9, y(last.v) - 6)).attr("text-anchor", "end")
        .attr("font-size", 10).attr("font-weight", 600).attr("fill", stroke).text(fmt(opts.fmt, last.v));
    }
  }

  // --- KPI tiles ------------------------------------------------------------------------------------------------
  function kpiTile(k) {
    let delta = "";
    if (k.prior != null && k.value != null) {
      const diff = k.value - k.prior;
      const better = k.good === "up" ? diff > 0 : diff < 0;
      // a change that rounds to zero at the shown precision reads as no change, in the neutral color
      const shown = k.fmt === "pct" ? Math.round(diff * 1000) : k.fmt === "usd" ? Math.round((k.prior ? diff / k.prior : 0) * 1000) :
        Math.round(diff * (k.fmt === "num3" ? 1000 : 10));
      const cls = shown === 0 ? "flat" : better ? "good" : "bad";
      const txt = shown === 0 ? "No change" : ["pct"].includes(k.fmt) ? `${diff >= 0 ? "+" : ""}${(diff * 100).toFixed(1)} pts` :
        k.fmt === "usd" ? `${diff >= 0 ? "+" : ""}${pct(k.prior ? diff / k.prior : 0)}` :
        `${diff >= 0 ? "+" : ""}${Number(diff).toFixed(k.fmt === "num3" ? 3 : 1)}`;
      const arrow = shown === 0 ? "" : (window.RCMIcons ? window.RCMIcons.svg(diff >= 0 ? "up" : "down") : "");
      delta = `<span class="delta ${cls}">${arrow}${esc(txt)}</span><span class="kpi-sub">vs prior year</span>`;
    }
    const val = k.fmt === "days" || k.fmt === "days1" ? `${Number(k.value).toFixed(1)}<span class="kpi-unit">days</span>` : esc(fmt(k.fmt, k.value));
    const target = k.target_label ? `<div class="kpi-note">${esc(k.target_label)}</div>` : `<div class="kpi-note">${esc(k.note || "")}</div>`;
    return `<div class="kpi" data-kpi="${esc(k.id)}">
      <div class="kpi-label">${esc(k.label)}</div>
      <div class="kpi-value">${val}</div>
      <div class="kpi-row">${delta}</div>
      <div class="spark" data-spark="${esc(k.id)}"></div>
      ${target}
    </div>`;
  }
  // The Explore view behind each KPI tile (right-click a tile, then "Open the numbers in Explore")
  const KPI_EXPLORE = {
    net_revenue: { cube: "revenue", rows: ["hospital", "patient_class"], cols: "fiscal_year", measure: "expected_payment" },
    cash: { cube: "ledger", rows: ["fin_class", "payer"], cols: "fiscal_year", measure: "amount", filters: { kind: ["Cash"] } },
    ar_days: { cube: "ar", rows: ["fin_class", "payer"], cols: "aging", measure: "balance" },
    ar_90: { cube: "ar", rows: ["fin_class", "payer"], cols: "aging", measure: "balance" },
    denial_rate: { cube: "claims", rows: ["payer"], cols: "fiscal_year", measure: "denial_rate" },
    denial_wo: { cube: "denials", rows: ["owner", "category"], cols: "fiscal_year", measure: "written_off" },
    clean_claim: { cube: "claims", rows: ["payer"], cols: "fiscal_year", measure: "clean_rate" },
    dnfb_days: { cube: "ar", rows: ["hospital", "patient_class"], cols: "aging", measure: "balance", filters: { status: ["Unbilled (DNFB)"] } },
    bad_debt: { cube: "ledger", rows: ["hospital", "fin_class"], cols: "fiscal_year", measure: "amount", filters: { flow: ["Bad debt"] } },
    pos: { cube: "ledger", rows: ["hospital"], cols: "fiscal_year", measure: "amount", filters: { flow: ["Point-of-service collection"] } },
    cmi: { cube: "service", rows: ["hospital", "service_line"], cols: "fiscal_year", measure: "cmi", filters: { patient_class: ["Inpatient"] } },
  };
  function renderKpis(el, ids) {
    const ks = ids.map((id) => D.kpis.find((k) => k.id === id)).filter(Boolean);
    el.innerHTML = ks.map(kpiTile).join("");
    ks.forEach((k) => {
      const tile = el.querySelector(`[data-kpi="${k.id}"]`);
      const sp = tile.querySelector(".spark"), tiny = !!el.closest(".kpi-strip, .strip");
      tile.__kpi = k;
      if (k.spark && k.spark.length) drawSpark(sp, k.spark.slice(-24), { ref: tiny ? null : k.target, color: css("--text"), tiny });
      if (KPI_EXPLORE[k.id]) tile.__explore = Object.assign({ title: k.label }, KPI_EXPLORE[k.id]);
      bindAsk(tile, {
        kind: "KPI", title: k.label, sub: `${fmt(k.fmt, k.value)}${k.prior != null ? ` · prior year ${fmt(k.fmt, k.prior)}` : ""}`,
        context: `KPI ${k.label}: ${fmt(k.fmt, k.value)}; prior fiscal year to date ${fmt(k.fmt, k.prior)}; ${k.target_label || ""}. Definition: ${k.note || ""}. Data as of ${D.meta.as_of}.`,
        prompts: [`What is driving ${k.label.toLowerCase()} this year?`, `Break ${k.label.toLowerCase()} down by hospital and payer.`, `What would move ${k.label.toLowerCase()} toward the benchmark fastest?`],
      });
    });
  }

  // --- Ask Copilot context on any element (read by chat.js on right-click) -------------------------------------------
  function bindAsk(el, ctx) {
    if (!el) return;
    el.__ask = ctx;
    el.dataset.askKind = ctx.kind || "Item";
    el.dataset.askTitle = ctx.title || "";
  }

  // --- theme --------------------------------------------------------------------------------------------------------
  function initTheme() {
    const seg = document.getElementById("themeSeg");
    function apply(theme) {
      document.documentElement.setAttribute("data-theme", theme);
      const meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.setAttribute("content", theme === "dark" ? "#1D1C1A" : "#FAF9F5");
      seg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.themeSet === theme)));
      try { localStorage.setItem("rcm-theme", theme); } catch (e) {}
      staleOthers();
      rerender(STATE.view);
    }
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    seg.querySelectorAll("button").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.themeSet === cur));
      b.addEventListener("click", () => apply(b.dataset.themeSet));
    });
  }

  // --- roles --------------------------------------------------------------------------------------------------------
  function renderRoleBars() {
    document.querySelectorAll(".role-bar").forEach((bar) => {
      bar.innerHTML = `<span class="role-label">${ic("role")}<span>Findings for</span></span><div class="role-seg" role="tablist" aria-label="Role">${ROLES.map((r) =>
        `<button type="button" role="tab" data-role="${r.id}" aria-selected="${r.id === STATE.role}" class="${r.id === STATE.role ? "on" : ""}">${esc(r.short)}</button>`).join("")}</div>`;
      bar.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => setState({ role: b.dataset.role })));
    });
  }
  onStateChange((s, patch) => { if (patch && patch.role) renderRoleBars(); });

  // --- tabs ---------------------------------------------------------------------------------------------------------
  const VIEWS = ["overview", "briefing", "insights", "operations", "oi", "explore", "reports", "ask"];
  // Intelligence became part of Insights: old links and saved chats still open the same content
  const VIEW_ALIAS = { intelligence: "insights" };
  const PILLAR_VIEW = { Insights: "insights", Intelligence: "insights", Operations: "oi" };
  const TAB_NAME = { insights: "Insights", oi: "Operational Intelligence" };
  // the pipeline and the agent's actions have a tab of their own, Operations; the other ops- sections are Operational Intelligence's
  const OPS_IDS = new Set(["ops-pipeline", "ops-actions"]);
  const ic = (name, cls) => (window.RCMIcons ? window.RCMIcons.svg(name, cls) : "");

  /* The sections of the two pillars in rail order, grouped by topic. The tabs append their chapters in any order; the
     rail sorts and numbers them. Both pages run as one long page: the executive summary first, then each group under
     its heading, and the rail marks the section on screen. */
  const LAYOUT = {
    insights: [
      { group: "Across the cycle", icon: "warnings", ids: ["int-warnings", "ins-benchmarks"] },
      { group: "Patient access", icon: "access", ids: ["ins-access"] },
      { group: "Mid-cycle", icon: "midcycle", ids: ["ins-midcycle", "int-integrity", "int-backlog"] },
      { group: "Claims and denials", icon: "claims", ids: ["ins-denials", "int-prevent"] },
      { group: "AR and cash", icon: "cash", ids: ["ins-revenue", "ins-ar", "int-cash", "int-underpay"] },
      { group: "Patient financial experience", icon: "patient", ids: ["ins-patient", "int-propensity"] },
      { group: "Payers", icon: "payers", ids: ["ins-payers"] },
      { group: "Planning", icon: "planning", ids: ["int-scenario", "int-models"] },
    ],
    oi: [
      { group: "Today", icon: "mywork", ids: ["ops-today"] },
      { group: "Work by stage", icon: "stages", ids: ["ops-auth", "ops-dnfb", "ops-denials", "ops-ar", "ops-patient"] },
      { group: "Oversight", icon: "team", ids: ["ops-queues", "ops-capacity", "ops-payer-issues"] },
    ],
  };
  // the section above the first group: the headline, the role's measures and its findings
  const SUMMARY = { insights: "ins-summary", oi: "ops-summary" };
  const NAMES = {
    "int-warnings": "Early warnings", "ins-benchmarks": "Benchmarks", "ins-access": "Registration and authorization",
    "ins-midcycle": "DNFB, coding and CDI", "int-integrity": "Charge integrity", "int-backlog": "Coding backlog forecast",
    "ins-denials": "Denials", "int-prevent": "Denial prevention", "ins-revenue": "Revenue to cash", "ins-ar": "Accounts receivable",
    "int-cash": "13-week cash forecast", "int-underpay": "Underpayments", "ins-patient": "Patient balances", "int-propensity": "Propensity to pay",
    "ins-payers": "Payer scorecard", "int-scenario": "Scenario simulator", "int-models": "Model registry",
    "ops-today": "Today's work", "ops-auth": "Authorizations", "ops-dnfb": "DNFB board", "ops-denials": "Denials and appeals",
    "ops-ar": "AR follow-up", "ops-patient": "Patient balances", "ops-queues": "Work queues", "ops-capacity": "Team capacity",
    "ops-payer-issues": "Payer escalations",
  };
  const pad2 = (n) => String(n).padStart(2, "0");
  /* RCM.section(id) names a section the way the app shows it: { view, tab, num, name, group, label: "Insights 03" } */
  function section(id) {
    for (const view of Object.keys(LAYOUT)) {
      let n = 0;
      for (const g of LAYOUT[view]) for (const sid of g.ids) {
        n += 1;
        if (sid === id) return { view, tab: TAB_NAME[view], num: pad2(n), name: NAMES[sid] || sid, group: g.group, label: `${TAB_NAME[view]} ${pad2(n)}` };
      }
    }
    return null;
  }
  const isPanes = (view) => { const host = document.getElementById(`qSections-${view}`); return !!(host && host.closest(".q-layout.is-panes")); };

  function positionTabInk() {
    const tabs = document.querySelector(".view-tabs");
    const active = tabs.querySelector(".view-tab.on"), ink = tabs.querySelector(".view-tab-ink");
    if (!active || !ink) return;
    // the tabs can scroll sideways beside a docked panel: keep the open tab in view, and place the ink in the tabs' own coordinates
    if (tabs.scrollWidth > tabs.clientWidth + 1) {
      const a0 = active.offsetLeft, a1 = a0 + active.offsetWidth;
      if (a0 < tabs.scrollLeft) tabs.scrollLeft = Math.max(0, a0 - 12);
      else if (a1 > tabs.scrollLeft + tabs.clientWidth) tabs.scrollLeft = a1 - tabs.clientWidth + 12;
    }
    ink.style.transform = `translateX(${active.offsetLeft}px)`;
    ink.style.width = `${active.offsetWidth}px`;
  }
  function showView(view, scrollTarget) {
    if (VIEW_ALIAS[view]) view = VIEW_ALIAS[view];
    if (!VIEWS.includes(view)) view = "overview";
    STATE.view = view;
    document.documentElement.setAttribute("data-view", view);
    VIEWS.forEach((v) => {
      const main = document.getElementById(`view-${v}`), tab = document.getElementById(`tab-${v}`), on = v === view;
      if (main) main.hidden = !on;
      if (tab) { tab.classList.toggle("on", on); tab.setAttribute("aria-selected", String(on)); }
    });
    positionTabInk();
    document.querySelector(".view-tabs").classList.add("tabs-ready");
    if (!rendered[view]) rerender(view);
    railFor(view);
    if (scrollTarget) {
      const el = reveal(scrollTarget);
      requestAnimationFrame(() => { if (el) scrollToTarget(el); });
    } else {
      window.scrollTo({ top: 0, behavior: "instant" });
    }
  }
  const decodeHash = (h) => { try { return decodeURIComponent(h); } catch (e) { return h; } };
  function handleHash() {
    const raw = decodeHash((location.hash || "#overview").slice(1));
    // Back and Forward bring back the section and tab each entry showed (saveUi keeps them in history.state)
    const st = history.state;
    if (st && st.rcm) {
      Object.assign(PANE, st.panes || {});
      Object.entries(st.tabs || {}).forEach(([, tabId]) => { const t = document.getElementById(tabId); if (t) selectTab(t, true); });
    }
    if (VIEW_ALIAS[raw]) { history.replaceState(null, "", `#${VIEW_ALIAS[raw]}`); return showView(VIEW_ALIAS[raw]); }
    if (VIEWS.includes(raw)) return showView(raw);
    if (OPS_IDS.has(raw)) return showView("operations", raw);
    const pre = { "ins-": "insights", "int-": "insights", "ops-": "oi", "act-": "operations", "ov-": "overview", "ex-": "explore", "rep-": "reports", "br-": "briefing" };
    for (const [p, v] of Object.entries(pre)) if (raw.startsWith(p)) return showView(v, raw);
    if (raw.startsWith("finding-")) {
      const f = (D.findings || []).find((x) => `finding-${x.id}` === raw);
      return showView(f ? PILLAR_VIEW[f.pillar] || "insights" : "insights", raw);
    }
    showView("overview");
  }

  // --- tab sets inside a view (Operational Intelligence: Pipeline and Agent actions) -------------------------------
  const OWN_TAB = "[data-tabs] > [role=tablist] > [role=tab][aria-controls]";
  function selectTab(tab, quiet) {
    const set = tab.closest("[data-tabs]");
    if (!set || !tab.matches(OWN_TAB)) return;
    set.querySelectorAll(":scope > [role=tablist] > [role=tab][aria-controls]").forEach((t) => {
      const on = t === tab, panel = document.getElementById(t.getAttribute("aria-controls"));
      t.classList.toggle("on", on);
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      if (panel) { panel.classList.toggle("is-off", !on); panel.toggleAttribute("inert", !on); }
    });
    if (!quiet) saveUi();
  }
  document.addEventListener("click", (ev) => {
    const t = ev.target.closest && ev.target.closest(OWN_TAB);
    if (!t) return;
    const id = t.getAttribute("aria-controls");
    if (id && location.hash !== `#${id}`) pushHash(id);
    selectTab(t);
  });
  document.addEventListener("keydown", (ev) => {
    const t = ev.target.closest && ev.target.closest(OWN_TAB);
    if (!t || (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft")) return;
    const tabs = Array.from(t.closest("[role=tablist]").querySelectorAll(":scope > [role=tab][aria-controls]"));
    const next = tabs[(tabs.indexOf(t) + (ev.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    ev.preventDefault();
    next.focus();
    next.click();
  });

  // Opens whatever holds the element (its pane, its tab) and returns it, so a link can land on anything in a tab.
  function reveal(id) {
    let el = document.getElementById(id);
    if (!el && /^finding-/.test(id) && window.RCMFindings && window.RCMFindings.ensure) { window.RCMFindings.ensure(id.slice(8)); el = document.getElementById(id); }
    if (!el) return null;
    const ch = el.closest(".q-layout.is-panes .chapter");
    if (ch) activate(ch.closest(".q-sections").id.replace("qSections-", ""), ch.id);
    if (el.classList.contains("finding") && !el.classList.contains("open")) { const b = el.querySelector(".fd-row"); if (b) b.click(); }
    const panel = el.matches("[role=tabpanel]") ? el : el.closest("[role=tabpanel]");
    if (panel && panel.closest("[data-tabs]")) {
      const tab = document.querySelector(`[data-tabs] [role=tab][aria-controls="${panel.id}"]`);
      if (tab) selectTab(tab);
    }
    return el;
  }
  function barH() { return (document.querySelector(".topbar") || {}).offsetHeight || 56; }
  // The section and tab on screen, kept in the current history entry so Back can bring them back
  function uiState() {
    const tabs = {};
    document.querySelectorAll("[data-tabs]").forEach((set) => {
      const on = set.querySelector(":scope > [role=tablist] > [role=tab][aria-selected=true]");
      if (set.id && on && on.id) tabs[set.id] = on.id;
    });
    return { rcm: 1, panes: Object.assign({}, PANE), tabs };
  }
  function saveUi() { try { history.replaceState(Object.assign({}, history.state || {}, uiState()), "", location.href); } catch (e) { /* file:// can refuse */ } }
  function pushHash(id) {
    saveUi();
    try { history.pushState(null, "", `#${id}`); } catch (e) { /* the view still changes */ }
  }
  /* RCM.goTo(id) takes a click to anything in the app: it opens the pane or tab that holds it, records the move in
     history like a link, and scrolls to it, also when the address already points there. */
  function goTo(id) {
    const el0 = document.getElementById(id), main = el0 && el0.closest("main.view");
    if (!el0 || !main || main.id !== `view-${STATE.view}`) { if (location.hash === `#${id}`) handleHash(); else location.hash = `#${id}`; return; }
    if (location.hash !== `#${id}`) pushHash(id);
    const el = reveal(id);
    if (el) requestAnimationFrame(() => scrollToTarget(el));
  }
  function scrollToTarget(el) {
    // a pane opens at the top of the rail and pane, so its heading and the rail line up
    const box = el.classList.contains("chapter") && el.closest(".q-layout.is-panes") ? el.closest(".q-layout")
      : el.matches("[data-tabs] > [role=tabpanel]") ? el.closest("[data-tabs]") : el;
    const top = box.getBoundingClientRect().top + window.scrollY - barH() - 16;
    window.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
  }

  // --- chapters and the contents rail -----------------------------------------------------------------------------
  /* RCM.chapter({view, id, num, short, title, desc, caveat}) appends a numbered chapter to the tab and returns its
     inner element. The rail on the left lists the chapters by group and marks the one on screen. */
  function chapter(spec) {
    const host = document.getElementById(`qSections-${spec.view}`);
    const sec = document.createElement("section");
    const at = section(spec.id);
    const short = NAMES[spec.id] || spec.short, num = at ? at.num : spec.num;
    sec.className = "chapter";
    sec.id = spec.id;
    Object.assign(sec.dataset, { num, short, title: spec.title || "", desc: spec.desc || "", caveat: spec.caveat || "" });
    sec.innerHTML = `
      <div class="chapter-head"><div class="chapter-stick">
        <div class="chapter-tag"><span class="chapter-tag-num">${esc(num)}</span><span>${esc(short)}</span></div>
        <button type="button" class="chapter-act" aria-expanded="true"><span class="chapter-act-lbl">Hide</span><svg class="chapter-chev" width="12" height="12" viewBox="0 0 12 12"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg></button>
        <h2 class="chapter-title">${esc(spec.title || short)}</h2>
        <div class="chapter-lede"><div><p>${esc(spec.desc || "")}</p></div></div>
      </div></div>
      <div class="chapter-body"><div class="chapter-inner"></div></div>`;
    host.appendChild(sec);
    const btn = sec.querySelector(".chapter-act");
    btn.addEventListener("click", () => {
      const collapsed = sec.classList.toggle("collapsed");
      btn.setAttribute("aria-expanded", String(!collapsed));
      btn.querySelector(".chapter-act-lbl").textContent = collapsed ? "Show" : "Hide";
    });
    return sec.querySelector(".chapter-inner");
  }
  function clearChapters(view) { const host = document.getElementById(`qSections-${view}`); if (host) host.innerHTML = ""; }

  let railView = null;
  const PANE = {};
  function railFor(view) {
    railView = view;
    const host = document.getElementById(`qSections-${view}`);
    const toc = document.getElementById(`qToc-${view}`);
    const barPills = document.getElementById("sectionBarPills");
    barPills.innerHTML = "";
    if (!host || !toc) return;
    let chapters = Array.from(host.querySelectorAll(":scope > .chapter"));
    const lay = LAYOUT[view];
    const panes = isPanes(view);
    if (lay) {
      const order = lay.flatMap((g) => g.ids), rank = (c) => { const i = order.indexOf(c.id); return i < 0 ? order.length : i; };
      const groupOf = new Map();
      lay.forEach((g) => g.ids.forEach((id) => groupOf.set(id, g)));
      chapters = chapters.map((c, i) => [c, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map((x) => x[0]);
      // on a long page each group opens under its own heading, the one the rail shows
      host.querySelectorAll(":scope > .q-gband").forEach((n) => n.remove());
      let lastG = null;
      chapters.forEach((c, i) => {
        const g = groupOf.get(c.id) || null;
        if (!panes && g && g.group && g !== lastG) {
          const band = document.createElement("div");
          band.className = "q-gband";
          band.innerHTML = `${g.icon ? ic(g.icon) : ""}<span>${esc(g.group)}</span>`;
          host.appendChild(band);
        }
        lastG = g;
        host.appendChild(c);
        c.dataset.num = pad2(i + 1);
        const n = c.querySelector(".chapter-tag-num");
        if (n) n.textContent = c.dataset.num;
      });
    }
    const sumId = !panes && SUMMARY[view] && document.getElementById(SUMMARY[view]) ? SUMMARY[view] : null;
    const active = panes ? (chapters.find((c) => c.id === PANE[view]) || chapters[0]) : sumId ? null : chapters[0];
    const item = (ch) => {
      const on = ch === active;
      return `<li class="q-toc-item${on ? " on" : ""}" data-target="${esc(ch.id)}">
        <a class="q-toc-link" href="#${esc(ch.id)}"${on && panes ? ' aria-current="true"' : ""}><span class="chapter-pill${on ? " on" : ""}">${esc(ch.dataset.num)}</span><span class="q-toc-name">${esc(ch.dataset.short)}</span></a>
        <div class="q-toc-detail"><div>
          <div class="q-toc-title">${esc(ch.dataset.title)}</div>
          <div class="q-toc-desc"><p>${esc(ch.dataset.desc)}</p>${ch.dataset.caveat ? `<span class="caveat">${esc(ch.dataset.caveat)}</span>` : ""}</div>
        </div></div></li>`;
    };
    if (lay) {
      const byId = new Map(chapters.map((c) => [c.id, c]));
      const placed = new Set();
      const groups = lay.map((g) => ({ g, items: g.ids.map((id) => byId.get(id)).filter(Boolean) })).filter((x) => x.items.length);
      groups.forEach((x) => x.items.forEach((c) => placed.add(c)));
      const rest = chapters.filter((c) => !placed.has(c));
      if (rest.length) groups.push({ g: { group: null }, items: rest });
      const sum = sumId ? `<li class="q-toc-item q-toc-sum on" data-target="${esc(sumId)}"><a class="q-toc-link" href="#${esc(sumId)}"><span class="chapter-pill on">${ic("overview")}</span><span class="q-toc-name">Executive summary</span></a></li>` : "";
      toc.innerHTML = `<li class="q-toc-head">${ic(view === "oi" ? "operations" : view)}<span>${esc(TAB_NAME[view] || "Sections")}</span></li>${sum}` + groups.map(({ g, items }) =>
        `<li class="q-toc-group">${g.group ? `<span class="q-toc-glabel">${g.icon ? ic(g.icon) : ""}<span>${esc(g.group)}</span></span>` : ""}<ol class="q-toc-sub">${items.map(item).join("")}</ol></li>`).join("");
    } else {
      toc.innerHTML = chapters.map(item).join("");
    }
    chapters.forEach((ch) => {
      const pill = document.createElement("a");
      pill.className = "chapter-pill" + (ch === active ? " on" : "");
      pill.href = `#${ch.id}`;
      pill.textContent = ch.dataset.num;
      pill.dataset.target = ch.id;
      barPills.appendChild(pill);
    });
    if (panes && active) activate(view, active.id);
    onScroll();
  }
  // Shows one chapter of a tab with panes and marks it in the rail.
  function activate(view, id, animate) {
    const host = document.getElementById(`qSections-${view}`);
    if (!host || !isPanes(view)) return false;
    const chapters = Array.from(host.querySelectorAll(":scope > .chapter"));
    const target = chapters.find((c) => c.id === id);
    if (!target) return false;
    PANE[view] = id;
    chapters.forEach((c) => {
      const on = c === target;
      c.classList.toggle("is-off", !on);
      c.toggleAttribute("inert", !on);
      if (!on) c.classList.remove("pane-in");
    });
    if (animate) { target.classList.remove("pane-in"); void target.offsetWidth; target.classList.add("pane-in"); }
    setActive(view, id);
    if (view === STATE.view) saveUi();
    return true;
  }
  function openSection(view, id) {
    if (!activate(view, id, true)) return;
    const lay = document.getElementById(`qSections-${view}`).closest(".q-layout");
    const top = lay.getBoundingClientRect().top + window.scrollY - barH() - 16;
    if (window.scrollY > top + 4) window.scrollTo({ top: Math.max(0, top), behavior: "instant" });
    if (window.RCMGlossary && window.RCMGlossary.annotate) { try { window.RCMGlossary.annotate(document.getElementById(id)); } catch (e) { console.error(e); } }
  }
  document.addEventListener("click", (ev) => {
    const a = ev.target.closest && ev.target.closest(".q-toc-link, #sectionBarPills .chapter-pill");
    if (!a || !railView || !isPanes(railView) || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.button) return;
    const id = (a.getAttribute("href") || "").slice(1);
    if (!document.getElementById(id)) return;
    ev.preventDefault();
    if (location.hash !== `#${id}`) pushHash(id);
    openSection(railView, id);
  });
  function setActive(view, id) {
    const toc = document.getElementById(`qToc-${view}`);
    if (!toc) return;
    toc.querySelectorAll(".q-toc-item").forEach((li) => {
      const on = li.dataset.target === id;
      li.classList.toggle("on", on);
      li.querySelector(".chapter-pill").classList.toggle("on", on);
      const a = li.querySelector(".q-toc-link");
      if (isPanes(view) && on) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
    });
    document.querySelectorAll("#sectionBarPills .chapter-pill").forEach((p) => p.classList.toggle("on", p.dataset.target === id));
    const ch = document.getElementById(id), barName = document.getElementById("sectionBarName");
    if (ch) { barName.textContent = ch.dataset.num ? `${ch.dataset.num} · ${ch.dataset.short}` : ch.dataset.short || ""; barName.href = `#${id}`; }
    // a long rail scrolls itself to keep the marked section in sight
    if (toc.dataset.on !== id) {
      toc.dataset.on = id;
      const inner = toc.closest(".q-rail-inner"), li = toc.querySelector(".q-toc-item.on");
      if (inner && li && inner.scrollHeight > inner.clientHeight + 4) {
        const r = li.getBoundingClientRect(), box = inner.getBoundingClientRect();
        if (r.top < box.top + 8 || r.top + 220 > box.bottom) inner.scrollTo({ top: Math.max(0, inner.scrollTop + r.top - box.top - 60), behavior: "smooth" });
      }
    }
  }
  let ticking = false;
  function onScroll() {
    if (ticking || !railView) return;
    ticking = true;
    requestAnimationFrame(() => {
      ticking = false;
      const host = document.getElementById(`qSections-${railView}`);
      const sectionBar = document.getElementById("sectionBar");
      if (!host) { sectionBar.classList.remove("on"); return; }
      const chapters = Array.from(host.querySelectorAll(":scope > .chapter"));
      const panes = isPanes(railView);
      if (!panes) {
        const sum = SUMMARY[railView] && document.getElementById(SUMMARY[railView]);
        let current = sum ? sum.id : chapters[0] && chapters[0].id;
        for (const ch of chapters) if (ch.getBoundingClientRect().top <= 150) current = ch.id;
        if (current) setActive(railView, current);
      }
      const first = (panes ? host : chapters[0]) && (panes ? host : chapters[0]).getBoundingClientRect();
      sectionBar.classList.toggle("on", Boolean(window.innerWidth < 1100 && chapters.length && first && first.top < 50));
    });
  }

  // --- the rail beside a long page: drag its edge to resize it, or hide it. Both pages share the setting. ------------
  const RAIL_MIN = 200, RAIL_MAX = 560;
  let railW = null, railOff = false, railTimer = null;
  try { railW = +localStorage.getItem("rcm-rail-w") || null; railOff = localStorage.getItem("rcm-rail-off") === "1"; } catch (e) {}
  const clampRail = (w) => Math.max(RAIL_MIN, Math.min(RAIL_MAX, Math.round(w)));
  function saveRail() {
    try {
      if (railW) localStorage.setItem("rcm-rail-w", String(railW)); else localStorage.removeItem("rcm-rail-w");
      localStorage.setItem("rcm-rail-off", railOff ? "1" : "0");
    } catch (e) { /* the setting lasts for this visit */ }
  }
  function applyRail() {
    document.querySelectorAll(".q-layout.is-flow").forEach((lay) => {
      if (railW) lay.style.setProperty("--rail-w", `${railW}px`); else lay.style.removeProperty("--rail-w");
      lay.classList.toggle("is-rail-off", railOff);
      const t = lay.querySelector(".q-rail-toggle");
      if (t) {
        const label = railOff ? "Show the sections" : "Hide the sections";
        t.setAttribute("aria-expanded", String(!railOff));
        t.setAttribute("aria-label", label);
        t.title = label;
      }
      const h = lay.querySelector(".q-rail-handle"), rail = lay.querySelector(".q-rail");
      if (h && rail) h.setAttribute("aria-valuenow", String(Math.round(rail.getBoundingClientRect().width)));
    });
  }
  // the page column changed width: redraw the open tab's charts to fit it
  function redrawForRail() {
    clearTimeout(railTimer);
    railTimer = setTimeout(() => { staleOthers(); if (LAYOUT[STATE.view]) rerender(STATE.view); onScroll(); }, 80);
  }
  function railControls() {
    document.querySelectorAll(".q-layout.is-flow").forEach((lay) => {
      const rail = lay.querySelector(".q-rail");
      if (!rail || rail.querySelector(".q-rail-toggle")) return;
      rail.insertAdjacentHTML("afterbegin", `<button type="button" class="q-rail-toggle" aria-expanded="true">${ic("chevron-left")}</button>`);
      rail.insertAdjacentHTML("beforeend", `<div class="q-rail-handle" role="separator" aria-orientation="vertical" tabindex="0" aria-label="Resize the sections list" aria-valuemin="${RAIL_MIN}" aria-valuemax="${RAIL_MAX}" title="Drag to resize; double-click for the usual width"></div>`);
      rail.querySelector(".q-rail-toggle").addEventListener("click", () => {
        railOff = !railOff;
        saveRail(); applyRail(); redrawForRail();
      });
      const handle = rail.querySelector(".q-rail-handle");
      handle.addEventListener("pointerdown", (ev) => {
        if (railOff || ev.button) return;
        ev.preventDefault();
        handle.setPointerCapture(ev.pointerId);
        const x0 = ev.clientX, w0 = rail.getBoundingClientRect().width;
        lay.classList.add("is-resizing");
        const move = (e) => { railW = clampRail(w0 + e.clientX - x0); applyRail(); };
        const up = () => {
          handle.removeEventListener("pointermove", move);
          handle.removeEventListener("pointerup", up);
          handle.removeEventListener("pointercancel", up);
          lay.classList.remove("is-resizing");
          saveRail(); redrawForRail();
        };
        handle.addEventListener("pointermove", move);
        handle.addEventListener("pointerup", up);
        handle.addEventListener("pointercancel", up);
      });
      handle.addEventListener("dblclick", () => { railW = null; saveRail(); applyRail(); redrawForRail(); });
      handle.addEventListener("keydown", (ev) => {
        if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
        ev.preventDefault();
        railW = clampRail(rail.getBoundingClientRect().width + (ev.key === "ArrowRight" ? 16 : -16));
        saveRail(); applyRail(); redrawForRail();
      });
    });
    applyRail();
  }

  // --- "More info" drawers ----------------------------------------------------------------------------------------
  function moreInfo(id, label, cols) {
    return `<div class="sec-more-wrap">
      <button type="button" class="info-toggle" data-info-toggle aria-expanded="false" aria-controls="${esc(id)}">
        <span>${esc(label || "More info")}</span>
        <svg class="info-chev" width="12" height="12" viewBox="0 0 12 12"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>
      </button>
      <div class="info-drawer" id="${esc(id)}"><div><div class="info-panel"><div class="info-cols">
        ${cols.map((c) => `<div><span class="info-col-label">${esc(c.label)}</span><p>${c.html}</p></div>`).join("")}
      </div></div></div></div>
    </div>`;
  }
  function bindInfoToggles(root) {
    (root || document).querySelectorAll("[data-info-toggle]").forEach((btn) => {
      if (btn.dataset.infoBound) return;
      btn.dataset.infoBound = "1";
      btn.addEventListener("click", () => {
        const drawer = document.getElementById(btn.getAttribute("aria-controls"));
        if (!drawer) return;
        const next = !drawer.classList.contains("is-open");
        drawer.classList.toggle("is-open", next);
        btn.setAttribute("aria-expanded", String(next));
      });
    });
  }

  // --- figure shell ---------------------------------------------------------------------------------------------------
  /* RCM.fig({eyebrow, title, sub, legend: [{label, cls}], cls}) returns HTML for a figure with an empty .chart div
     carrying data-chart="<id>" so the caller can draw into it. */
  function fig(spec) {
    const legend = (spec.legend || []).length ? `<div class="legend-inline">${spec.legend.map((l) => `<span><i class="sw ${esc(l.cls || "")}" ${l.color ? `style="background:${l.color}"` : ""}></i>${esc(l.label)}</span>`).join("")}</div>` : "";
    return `<div class="fig ${esc(spec.cls || "")}" ${spec.id ? `id="${esc(spec.id)}"` : ""}>
      <div class="card-head"><div>
        ${spec.eyebrow ? `<div class="eyebrow">${esc(spec.eyebrow)}</div>` : ""}
        <h3>${esc(spec.title || "")}</h3>
        ${spec.sub ? `<p class="sub">${spec.sub}</p>` : ""}
      </div>${legend}</div>
      ${spec.more || ""}
      <div class="chart" data-chart="${esc(spec.chart || "")}"></div>
      ${spec.note ? `<p class="fig-note">${spec.note}</p>` : ""}
    </div>`;
  }

  // assets/explore.js (the Explore cubes, about 5 MB) loads the first time Explore or Reports needs it
  let exploreReady = null;
  function loadExplore() {
    if (window.RCM_EXPLORE) return Promise.resolve(window.RCM_EXPLORE);
    if (exploreReady) return exploreReady;
    const link = document.getElementById("exploreData");
    const src = (link && link.getAttribute("href")) || "assets/explore.js";
    exploreReady = new Promise((resolve, reject) => {
      const el = document.createElement("script");
      el.src = src;
      el.async = true;
      el.onload = () => (window.RCM_EXPLORE ? resolve(window.RCM_EXPLORE) : reject(new Error("The Explore data is empty; run build_rcm_data.py.")));
      el.onerror = () => { exploreReady = null; reject(new Error("Could not load assets/explore.js.")); };
      document.head.appendChild(el);
    });
    return exploreReady;
  }

  let resizeTimer = null;
  window.addEventListener("resize", () => {
    positionTabInk();
    onScroll();
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { staleOthers(); if (STATE.view !== "ask") rerender(STATE.view); }, 220);
  });
  window.addEventListener("scroll", onScroll, { passive: true });

  window.RCM = {
    DATA: D, STATE, ROLES, onStateChange, setState, onRender, rerender, css, esc, usd, usdFull, pct, num, days, date, dateShort, monthLabel, fmt,
    parseDate, facName, payerName, payerShort, FAC, PAYER, showTip, moveTip, hideTip, drawSpark, kpiTile, renderKpis, bindAsk, chapter,
    clearChapters, railFor, moreInfo, bindInfoToggles, fig, showView, loadExplore, afterRender, section, openSection, reveal, ic, goTo,
    KPI_EXPLORE, PILLAR_VIEW, sectionIds: () => Object.values(LAYOUT).flatMap((groups) => groups.flatMap((g) => g.ids)),
    accounts: () => window.RCM_ACCOUNTS || {},
  };

  window.addEventListener("DOMContentLoaded", () => {
    initTheme();
    // a docked panel (Quick chat, the account drawer) narrows the page without a window resize
    const tabsEl = document.querySelector(".view-tabs");
    if (tabsEl && window.ResizeObserver) new ResizeObserver(() => positionTabInk()).observe(tabsEl);
    renderRoleBars();
    railControls();
    document.getElementById("footAsOf").textContent = `${date(D.meta.as_of)}, the last discharge in the Epic data. Fiscal years run October to September; FY2026 started 1 October 2025.`;
    window.addEventListener("hashchange", handleHash);
    handleHash();
    setTimeout(positionTabInk, 60);
  });
})();
