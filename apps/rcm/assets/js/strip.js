/* The measures strip in the executive summary of Insights and Operational Intelligence: the selected role's measures in
   one row of tiles, most concerning first, scrolled sideways with the arrows, and under it a detail panel for the
   selected tile (its trend, benchmark, definition and where to go next). The standard KPI tiles (RCM.renderKpis) carry
   tile.__kpi; the tabs' own tiles carry
   tile.__strip = { concern, why, about, section, caption, draw(el) }. Concern is positive when a measure is worse than
   its benchmark or its prior year, so the order explains itself in each panel. */
(function () {
  "use strict";
  const R = () => window.RCM;
  const OPEN = {};
  const CONCERN_LINE = 0.3;
  // the section that explains each KPI
  const KPI_SECTION = {
    net_revenue: "ins-revenue", cash: "ins-revenue", ar_days: "ins-ar", ar_90: "ins-ar", denial_rate: "ins-denials", denial_wo: "ins-denials",
    clean_claim: "ins-denials", dnfb_days: "ins-midcycle", bad_debt: "ins-patient", pos: "ins-patient", cmi: "ins-midcycle", cost_to_collect: "ins-benchmarks",
  };
  const ic = (n) => R().ic(n);
  const esc = (s) => R().esc(s);
  // The measures each role sees, the ones its work moves. A role not listed, the VP of revenue cycle, sees them all.
  const ROLE_TILES = {
    insStrip: {
      cfo: ["net_revenue", "cash", "ar_days", "denial_wo", "bad_debt", "cost_to_collect", "int-cash", "int-under", "int-warn"],
      access: ["pos", "denial_rate", "clean_claim", "int-risk", "int-warn", "bad_debt"],
      him: ["dnfb_days", "cmi", "clean_claim", "denial_rate", "int-risk", "net_revenue"],
      pfs: ["ar_days", "ar_90", "cash", "denial_rate", "denial_wo", "clean_claim", "bad_debt", "int-warn", "int-lead", "int-risk", "int-under"],
      contracting: ["net_revenue", "ar_days", "denial_rate", "denial_wo", "int-under", "int-warn", "int-lead"],
    },
    opsStrip: {
      cfo: ["ops-dollars", "ops-ev100", "ops-dnfb", "ops-due"],
      access: ["ops-auth", "ops-due", "ops-open"],
      him: ["ops-dnfb", "ops-due", "ops-open"],
      pfs: ["ops-open", "ops-dollars", "ops-ev100", "ops-due"],
      contracting: ["ops-dollars", "ops-ev100", "ops-due"],
    },
  };
  const HINT = { insStrip: "Select one for its trend, benchmark and definition.", opsStrip: "Select one for its detail." };

  // --- concern --------------------------------------------------------------------------------------------------------
  const worse = (k, d) => (k.good === "up" ? d < 0 : d > 0);
  function kpiConcern(k) {
    let s = 0;
    if (k.value == null) return -9;
    if (k.target != null && k.target !== 0) s += (worse(k, k.value - k.target) ? 1 : -1) * Math.min(1, Math.abs((k.value - k.target) / k.target)) * 2;
    if (k.prior != null && k.prior !== 0) s += (worse(k, k.value - k.prior) ? 1 : -1) * Math.min(1, Math.abs((k.value - k.prior) / k.prior) * 4);
    return s;
  }
  function gapText(k, ref) {
    const d = k.value - ref, a = Math.abs(d), dir = d > 0 ? "above" : "below";
    if (a < 1e-9) return "level with";
    switch (k.fmt) {
      case "pct": return `${(a * 100).toFixed(1)} points ${dir}`;
      case "days": case "days1": return `${a.toFixed(1)} days ${dir}`;
      case "usd": return `${R().pct(a / Math.abs(ref))} ${dir}`;
      case "num3": return `${a.toFixed(3)} ${dir}`;
      default: return `${R().num(a, 1)} ${dir}`;
    }
  }
  function benchOf(label) {
    const l = String(label || "");
    if (/\bto\b/.test(l)) return l.charAt(0).toLowerCase() + l.slice(1);
    return `the ${l.replace(/\s*[\d.,]+\s*%?\s*$/, "").replace(/[:\s]+$/, "")}`;
  }
  function kpiWhy(k) {
    const out = [];
    if (k.target != null) out.push(`${gapText(k, k.target)} ${benchOf(k.target_label)}`);
    if (k.prior != null) out.push(`${gapText(k, k.prior)} a year earlier`);
    const t = out.join(", and ");
    return t ? `${t.charAt(0).toUpperCase()}${t.slice(1)}.` : "";
  }

  // --- charts ---------------------------------------------------------------------------------------------------------
  // Some tiles show a share while their monthly series holds dollars (denial write-offs, bad debt), and the FYTD totals
  // plot each month's amount; the chart reads the series in its own unit and draws the benchmark only when units match.
  const seriesOf = (k) => (k.spark || []).filter((p) => p.v != null).slice(-24);
  function seriesFmt(k, pts) {
    const mx = d3.max(pts, (d) => Math.abs(d.v)) || 0;
    return (k.fmt === "pct" || k.fmt === "num3") && mx > 2 ? "usd" : k.fmt;
  }
  function trendCaption(k) {
    const pts = seriesOf(k), n = pts.length, noun = String(k.label || "").replace(/,.*$/, "");
    if (n < 2) return "";
    if (seriesFmt(k, pts) !== k.fmt) return `${noun} in dollars each month, last ${n} months.`;
    if (k.fmt === "usd") return `${noun} each month, last ${n} months; the tile shows the fiscal year to date.`;
    return `Monthly, last ${n} months${k.target != null ? "; the dashed line is the benchmark" : ""}.`;
  }
  // the monthly trend of a standard measure, as a labeled line with its benchmark, for the detail panel
  function kpiSpec(k) {
    const pts = seriesOf(k);
    if (pts.length < 2) return null;
    const sf = seriesFmt(k, pts), bench = sf === k.fmt && k.target != null;
    const noun = String(k.label || "").replace(/,.*$/, "");
    return {
      kind: "line", height: 190, fmt: sf, zero: sf === "usd",
      ylabel: sf !== k.fmt ? `${noun} in dollars, each month` : `${noun}, each month`,
      series: [{ name: noun, points: pts.map((p) => ({ x: p.m, y: p.v })) }],
      ref: bench ? { y: k.target, label: k.target_label || "Benchmark" } : null,
    };
  }
  // A panel chart is one spec, or several, each under its own heading: [{ title, spec }]
  function drawPanel(el, info) {
    const out = info.spec && window.RCMCharts ? info.spec() : null;
    if (!out) {
      if (info.draw) info.draw(el);
      else el.innerHTML = `<p class="sd-cap">This measure has no monthly series; the value covers ${esc(R().DATA.meta.fy || "the fiscal year")} to date.</p>`;
      return;
    }
    const parts = Array.isArray(out) ? out : [{ spec: out }];
    el.innerHTML = parts.map((p) => `<div class="sd-part">${p.title ? `<h5 class="sd-part-h">${esc(p.title)}</h5>` : ""}<div class="sd-part-c"></div></div>`).join("");
    el.querySelectorAll(".sd-part-c").forEach((c, i) => window.RCMCharts.render(c, parts[i].spec));
  }

  // --- the panel ------------------------------------------------------------------------------------------------------
  function infoOf(tile) {
    const k = tile.__kpi, s = tile.__strip || {};
    if (k) {
      return {
        label: k.label, about: k.note || "", section: KPI_SECTION[k.id], caption: trendCaption(k),
        why: kpiWhy(k), spec: () => kpiSpec(k), draw: null, bench: k.target_label || "",
      };
    }
    return { label: (tile.querySelector(".kpi-label") || {}).textContent || "", about: s.about || "", section: s.section, caption: s.caption || "", why: s.why || "", spec: s.spec || null, draw: s.draw, bench: "" };
  }
  function panelHtml(tile, rank, n) {
    const info = infoOf(tile), sec = info.section ? R().section(info.section) : null;
    const value = tile.querySelector(".kpi-value"), row = tile.querySelector(".kpi-row");
    return `<div class="sd-main">
        <div class="sd-head"><span class="sd-label">${esc(info.label)}</span><span class="sd-rank">${rank} of ${n} by concern</span></div>
        <div class="sd-fig"><span class="sd-value">${value ? value.innerHTML : ""}</span>${row ? row.innerHTML : ""}${info.bench ? `<span class="sd-bench">${esc(info.bench)}</span>` : ""}</div>
        <div class="sd-chart" data-h="150"></div>
        ${info.caption ? `<p class="sd-cap">${esc(info.caption)}</p>` : ""}
      </div>
      <div class="sd-side">
        ${info.why ? `<h4>Why it ranks here</h4><p>${info.why}</p>` : ""}
        ${info.about ? `<h4>What it measures</h4><p>${esc(info.about)}</p>` : ""}
        <div class="sd-actions">
          <button type="button" class="btn btn-ink" data-sd="ask">${ic("ask")}<span>Ask Copilot</span></button>
          ${tile.__explore ? `<button type="button" class="btn" data-sd="explore">${ic("explore")}<span>Open in Explore</span></button>` : ""}
          ${sec ? `<a class="btn" href="#${esc(info.section)}" data-sd="section">${ic("go")}<span>${esc(sec.name)}</span></a>` : ""}
          <button type="button" class="btn sd-close" data-sd="close" aria-label="Close the detail">${ic("close")}<span>Close</span></button>
        </div>
      </div>`;
  }

  function tilesOf(strip) { return Array.from(strip.querySelectorAll(".kpi-strip > .kpi:not([hidden])")); }
  function openTile(strip, tile, toggle) {
    const detail = strip.querySelector(".strip-detail"), panel = detail.querySelector(".strip-panel");
    const tiles = tilesOf(strip), id = tile ? tile.dataset.kpi : null;
    if (!tile || (toggle && OPEN[strip.id] === id && detail.classList.contains("is-open"))) {
      OPEN[strip.id] = null;
      tiles.forEach((t) => { t.classList.remove("is-open"); t.setAttribute("aria-expanded", "false"); });
      detail.classList.remove("is-open");
      return;
    }
    OPEN[strip.id] = id;
    tiles.forEach((t) => { const on = t === tile; t.classList.toggle("is-open", on); t.setAttribute("aria-expanded", String(on)); });
    panel.innerHTML = panelHtml(tile, tiles.indexOf(tile) + 1, tiles.length);
    detail.classList.add("is-open");
    const info = infoOf(tile), chart = panel.querySelector(".sd-chart");
    if (chart) { try { drawPanel(chart, info); } catch (e) { console.error(e); } }
    if (tile.__ask) R().bindAsk(panel, tile.__ask);
    panel.querySelectorAll("[data-sd]").forEach((b) => b.addEventListener("click", (ev) => {
      const what = b.dataset.sd;
      if (what === "close") { openTile(strip, null); tile.focus(); }
      else if (what === "ask") { if (window.RCM_CHAT && tile.__ask) window.RCM_CHAT.openWithContext(tile.__ask); }
      else if (what === "explore") { if (window.RCMExplore && tile.__explore) window.RCMExplore.open(tile.__explore); else location.hash = "#explore"; }
      else if (what === "section") { ev.preventDefault(); const id = b.getAttribute("href").slice(1); if (R().goTo) R().goTo(id); else location.hash = `#${id}`; }
    }));
    if (window.RCMGlossary && window.RCMGlossary.annotate) { try { window.RCMGlossary.annotate(panel); } catch (e) { /* the glossary is optional */ } }
  }

  function navState(strip) {
    const row = strip.querySelector(".kpi-strip");
    const [prev, next] = strip.querySelectorAll("[data-strip-go]");
    if (!row || !prev || !next) return;
    prev.disabled = row.scrollLeft <= 2;
    next.disabled = row.scrollLeft + row.clientWidth >= row.scrollWidth - 2;
    strip.querySelector(".strip-nav").hidden = row.scrollWidth <= row.clientWidth + 2;
  }

  /* Shows the role's measures, sorts them, marks the concerning ones, binds selection and the arrows, and reopens the
     tile that was open. */
  function mount(strip) {
    if (!strip) return;
    const row = strip.querySelector(".kpi-strip");
    if (!row) return;
    const allow = (ROLE_TILES[strip.id] || {})[R().STATE.role] || null;
    Array.from(row.querySelectorAll(":scope > .kpi")).forEach((t) => { t.hidden = !!allow && !allow.includes(t.dataset.kpi); });
    const tiles = tilesOf(strip);
    const scored = tiles.map((t, i) => {
      const c = t.__kpi ? kpiConcern(t.__kpi) : t.__strip && t.__strip.concern != null ? t.__strip.concern : 0;
      return { t, c, i };
    }).sort((a, b) => b.c - a.c || a.i - b.i);
    scored.forEach(({ t, c }, i) => {
      row.appendChild(t);
      t.classList.toggle("is-concern", c > CONCERN_LINE);
      t.setAttribute("role", "listitem");
      t.tabIndex = 0;
      t.setAttribute("aria-expanded", "false");
      t.setAttribute("aria-label", `${(t.querySelector(".kpi-label") || {}).textContent || ""}, ${i + 1} of ${tiles.length} by concern`);
      // the small chart on a tile has no axes: hovering it says what it shows
      const sp = t.querySelector(".spark"), cap = infoOf(t).caption;
      if (sp && cap) sp.title = `${cap} Select the tile for the full chart.`;
    });
    row.querySelectorAll(":scope > .kpi[hidden]").forEach((t) => row.appendChild(t));
    const sub = strip.querySelector(".strip-sub");
    if (sub) {
      const who = (R().ROLES.find((r) => r.id === R().STATE.role) || {}).who || "this role";
      sub.textContent = `${tiles.length} ${tiles.length === 1 ? "measure" : "measures"} for ${who}, most concerning first. ${HINT[strip.id] || ""}`.trim();
    }
    if (!row.__stripBound) {
      row.__stripBound = true;
      row.addEventListener("click", (ev) => { const t = ev.target.closest(".kpi"); if (t && row.contains(t)) openTile(strip, t, true); });
      row.addEventListener("keydown", (ev) => {
        const t = ev.target.closest(".kpi");
        if (!t) return;
        if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); openTile(strip, t, true); }
        if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
          const all = tilesOf(strip), n = all[all.indexOf(t) + (ev.key === "ArrowRight" ? 1 : -1)];
          if (n) { ev.preventDefault(); n.focus(); n.scrollIntoView({ block: "nearest", inline: "nearest" }); }
        }
      });
      row.addEventListener("scroll", () => navState(strip), { passive: true });
      strip.querySelectorAll("[data-strip-go]").forEach((b) => b.addEventListener("click", () => {
        row.scrollBy({ left: Number(b.dataset.stripGo) * Math.max(200, row.clientWidth * 0.8), behavior: "smooth" });
      }));
      strip.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && OPEN[strip.id]) { const t = row.querySelector(".kpi.is-open"); openTile(strip, null); if (t) t.focus(); } });
    }
    const keep = OPEN[strip.id] && row.querySelector(`.kpi[data-kpi="${CSS.escape(OPEN[strip.id])}"]:not([hidden])`);
    if (keep) { openTile(strip, keep); keep.scrollIntoView({ block: "nearest", inline: "nearest" }); }
    else { strip.querySelector(".strip-detail").classList.remove("is-open"); row.scrollLeft = 0; }
    navState(strip);
  }

  R().afterRender("insights", () => mount(document.getElementById("insStrip")));
  R().afterRender("oi", () => mount(document.getElementById("opsStrip")));
  window.addEventListener("resize", () => document.querySelectorAll(".strip").forEach(navState));
  window.RCMStrip = { mount, open: (stripId, kpiId) => { const s = document.getElementById(stripId); const t = s && s.querySelector(`.kpi[data-kpi="${CSS.escape(kpiId)}"]`); if (t) openTile(s, t); }, concern: kpiConcern };
})();
