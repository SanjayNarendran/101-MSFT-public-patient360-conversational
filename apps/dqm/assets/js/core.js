/* Core state, formatting, theme, tooltips, sparklines, tab routing, and section rail. */
(function () {
  "use strict";

  const D = window.DQM_DATA;
  const STATE = {
    view: "measures",
    campus: "ALL",
    year: String(D.latest_retro),
    liftMode: "rate",
    benchMeasure: "CMS165",
    cqlMeasure: "CMS165",
    specView: "cql",
    gapSearch: "",
    gapMeasure: "ALL",
    gapNlpOnly: false,
    gapPage: 0,
    gapOpenPat: null,
    dirSearch: "",
    dirDomain: "ALL",
  };

  const listeners = [];
  function onStateChange(fn) { listeners.push(fn); }
  function setState(patch) {
    Object.assign(STATE, patch);
    listeners.forEach((fn) => fn(STATE));
  }

  function css(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function fmtNum(n) {
    return n == null ? "—" : Number(n).toLocaleString("en-US");
  }

  function fmtPct(v) {
    return v == null ? "—" : `${Number(v).toFixed(1)}%`;
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function meetsP75(m, rate) {
    if (rate == null) return null;
    return m.direction === "higher" ? rate >= m.p75 : rate <= m.p75;
  }

  function benchStatus(m, rate) {
    if (rate == null) return { cls: "similar", label: "No data" };
    if (m.direction === "higher") {
      if (rate >= m.p90) return { cls: "better", label: "≥ 90th pct" };
      if (rate >= m.p75) return { cls: "better", label: "≥ 75th pct" };
      if (rate >= m.p50) return { cls: "similar", label: "50th–75th" };
      return { cls: "worse", label: "< 50th pct" };
    }
    if (rate <= m.p90) return { cls: "better", label: "≥ 90th pct" };
    if (rate <= m.p75) return { cls: "better", label: "≥ 75th pct" };
    if (rate <= m.p50) return { cls: "similar", label: "50th–75th" };
    return { cls: "worse", label: "< 50th pct" };
  }

  function campusLabel(id) {
    if (id === "ALL") return "All 7 Massachusetts campuses";
    const c = D.campuses.find((x) => x.id === id);
    return c ? `${c.name} (${c.city})` : id;
  }

  function measureById(id) {
    return D.measures.find((m) => m.id === id);
  }

  // Shared floating tooltip
  const tipEl = document.getElementById("tooltip");
  function showTip(ev, html) {
    tipEl.innerHTML = html;
    tipEl.classList.add("on");
    moveTip(ev);
  }
  function moveTip(ev) {
    const pad = 14;
    const w = tipEl.offsetWidth || 260;
    const h = tipEl.offsetHeight || 90;
    let x = ev.clientX + pad;
    let y = ev.clientY + pad;
    if (x + w > window.innerWidth - 10) x = Math.max(10, ev.clientX - w - pad);
    if (y + h > window.innerHeight - 10) y = Math.max(10, ev.clientY - h - pad);
    tipEl.style.transform = `translate3d(${x}px, ${y}px, 0)`;
  }
  function hideTip() {
    tipEl.classList.remove("on");
  }

  // Reusable D3 sparkline with per-year markers, subtle fill, and start/end labels
  function drawSpark(el, points, opts = {}) {
    el.innerHTML = "";
    const valid = points.filter((p) => p.v != null);
    if (valid.length < 2) return;
    const w = opts.width || Math.max(150, el.clientWidth || 175);
    const h = opts.height || 52;
    const fmt = opts.fmt || ((v) => (opts.unit === "%" ? `${Number(v).toFixed(1)}%` : Math.round(v).toLocaleString("en-US")));
    const m = { t: 14, r: 10, b: 14, l: 10 };
    const x = d3.scaleLinear().domain(d3.extent(valid, (d) => d.y)).range([m.l, w - m.r]);
    const vals = valid.map((d) => d.v);
    if (opts.ref != null) vals.push(opts.ref);
    const lo = d3.min(vals), hi = d3.max(vals);
    const pad = Math.max((hi - lo) * 0.28, 1.5);
    const y = d3.scaleLinear().domain([lo - pad, hi + pad]).range([h - m.b, m.t]);

    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h);
    const stroke = opts.color || css("--text");

    if (opts.ref != null) {
      svg.append("line")
        .attr("x1", m.l).attr("x2", w - m.r).attr("y1", y(opts.ref)).attr("y2", y(opts.ref))
        .attr("stroke", css("--text-2")).attr("stroke-opacity", 0.4).attr("stroke-dasharray", "3,2").attr("stroke-width", 1);
    }

    const area = d3.area().x((d) => x(d.y)).y0(h - m.b).y1((d) => y(d.v)).curve(d3.curveMonotoneX);
    svg.append("path").datum(valid).attr("fill", stroke).attr("fill-opacity", 0.08).attr("d", area);

    const line = d3.line().x((d) => x(d.y)).y((d) => y(d.v)).curve(d3.curveMonotoneX);
    svg.append("path").datum(valid).attr("fill", "none").attr("stroke", stroke).attr("stroke-width", 1.9).attr("d", line);

    valid.forEach((d, idx) => {
      const isEnd = idx === 0 || idx === valid.length - 1;
      svg.append("circle")
        .attr("cx", x(d.y)).attr("cy", y(d.v))
        .attr("r", isEnd ? 3.1 : 2.0)
        .attr("fill", stroke).attr("stroke", css("--bg")).attr("stroke-width", isEnd ? 1.2 : 0.7);
    });

    const first = valid[0], last = valid[valid.length - 1];
    if (opts.showValues !== false) {
      svg.append("text").attr("x", x(first.y)).attr("y", Math.max(10, y(first.v) - 5))
        .attr("text-anchor", "start").attr("fill", css("--muted")).attr("font-size", 9.5).text(fmt(first.v));
      svg.append("text").attr("x", x(last.y)).attr("y", Math.max(10, y(last.v) - 5))
        .attr("text-anchor", "end").attr("fill", stroke).attr("font-size", 10).attr("font-weight", 600).text(fmt(last.v));
    }
    if (opts.showYears !== false) {
      svg.append("text").attr("x", x(first.y)).attr("y", h - 2).attr("text-anchor", "start")
        .attr("fill", css("--faint")).attr("font-size", 9).text(first.y);
      svg.append("text").attr("x", x(last.y)).attr("y", h - 2).attr("text-anchor", "end")
        .attr("fill", css("--faint")).attr("font-size", 9).text(last.y);
    }
  }

  // Theme toggle
  function initTheme() {
    const seg = document.getElementById("themeSeg");
    function apply(theme) {
      document.documentElement.setAttribute("data-theme", theme);
      const meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.setAttribute("content", theme === "dark" ? "#1D1C1A" : "#FAF9F5");
      seg.querySelectorAll("button").forEach((b) => {
        b.setAttribute("aria-pressed", String(b.dataset.themeSet === theme));
      });
      try { localStorage.setItem("dqm-theme", theme); } catch (e) {}
      listeners.forEach((fn) => fn(STATE));
    }
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    seg.querySelectorAll("button").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.themeSet === cur));
      b.addEventListener("click", () => apply(b.dataset.themeSet));
    });
  }

  // Top tabs & sliding ink indicator
  const VIEWS = ["overview", "measures", "insights", "ask"];
  function positionTabInk() {
    const tabs = document.querySelector(".view-tabs");
    const active = tabs.querySelector(".view-tab.on");
    const ink = tabs.querySelector(".view-tab-ink");
    if (!active || !ink) return;
    const r = active.getBoundingClientRect();
    const pr = tabs.getBoundingClientRect();
    ink.style.transform = `translateX(${r.left - pr.left}px)`;
    ink.style.width = `${r.width}px`;
  }

  function showView(view, scrollTarget) {
    if (!VIEWS.includes(view)) view = "measures";
    STATE.view = view;
    document.documentElement.setAttribute("data-view", view);
    VIEWS.forEach((v) => {
      const main = document.getElementById(`view-${v}`);
      const tab = document.getElementById(`tab-${v}`);
      const on = v === view;
      if (main) main.hidden = !on;
      if (tab) {
        tab.classList.toggle("on", on);
        tab.setAttribute("aria-selected", String(on));
      }
    });
    positionTabInk();
    document.querySelector(".view-tabs").classList.add("tabs-ready");
    if (scrollTarget) {
      requestAnimationFrame(() => {
        const el = document.getElementById(scrollTarget);
        if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    } else {
      window.scrollTo({ top: 0, behavior: "instant" });
    }
    if (view === "measures") {
      requestAnimationFrame(() => listeners.forEach((fn) => fn(STATE)));
    }
  }

  function handleHash() {
    const raw = (location.hash || "#measures").slice(1);
    if (VIEWS.includes(raw)) {
      showView(raw);
    } else if (raw.startsWith("sec-")) {
      showView("measures", raw);
    } else if (raw.startsWith("finding-")) {
      showView("insights", raw);
    } else {
      showView("measures");
    }
  }

  // Sticky left contents rail + collapsible chapters + narrow section bar
  function initChaptersAndRail() {
    const chapters = Array.from(document.querySelectorAll("#qSections .chapter"));
    const toc = document.getElementById("qToc");
    const barPills = document.getElementById("sectionBarPills");
    const barName = document.getElementById("sectionBarName");
    const sectionBar = document.getElementById("sectionBar");

    toc.innerHTML = "";
    barPills.innerHTML = "";
    chapters.forEach((ch, idx) => {
      const id = ch.id;
      const num = ch.dataset.num;
      const short = ch.dataset.short;
      const title = ch.dataset.title;
      const desc = ch.dataset.desc;
      const caveat = ch.dataset.caveat || "";

      const li = document.createElement("li");
      li.className = "q-toc-item" + (idx === 0 ? " on" : "");
      li.dataset.target = id;
      li.innerHTML = `
        <a class="q-toc-link" href="#${id}">
          <span class="chapter-pill${idx === 0 ? " on" : ""}">${num}</span>
          <span class="q-toc-name">${esc(short)}</span>
        </a>
        <div class="q-toc-detail"><div>
          <div class="q-toc-title">${esc(title)}</div>
          <div class="q-toc-desc">
            <p>${esc(desc)}</p>
            ${caveat ? `<span class="caveat">${esc(caveat)}</span>` : ""}
          </div>
        </div></div>`;
      toc.appendChild(li);

      const pill = document.createElement("a");
      pill.className = "chapter-pill" + (idx === 0 ? " on" : "");
      pill.href = `#${id}`;
      pill.textContent = num;
      pill.dataset.target = id;
      barPills.appendChild(pill);

      const btn = ch.querySelector(".chapter-act");
      if (btn) {
        btn.addEventListener("click", () => {
          const collapsed = ch.classList.toggle("collapsed");
          btn.setAttribute("aria-expanded", String(!collapsed));
          btn.querySelector(".chapter-act-lbl").textContent = collapsed ? "Show" : "Hide";
        });
      }
    });

    function setActive(id) {
      toc.querySelectorAll(".q-toc-item").forEach((li) => {
        const on = li.dataset.target === id;
        li.classList.toggle("on", on);
        li.querySelector(".chapter-pill").classList.toggle("on", on);
      });
      barPills.querySelectorAll(".chapter-pill").forEach((p) => {
        p.classList.toggle("on", p.dataset.target === id);
      });
      const ch = document.getElementById(id);
      if (ch) {
        barName.textContent = `${ch.dataset.num} · ${ch.dataset.short}`;
        barName.href = `#${id}`;
      }
    }

    let ticking = false;
    function onScroll() {
      if (ticking || STATE.view !== "measures") return;
      ticking = true;
      requestAnimationFrame(() => {
        ticking = false;
        const offset = 150;
        let current = chapters[0]?.id;
        for (const ch of chapters) {
          const r = ch.getBoundingClientRect();
          if (r.top <= offset) current = ch.id;
        }
        if (current) setActive(current);
        const firstRect = chapters[0]?.getBoundingClientRect();
        const showBar = window.innerWidth < 1100 && firstRect && firstRect.top < 50;
        sectionBar.classList.toggle("on", Boolean(showBar));
      });
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", () => { positionTabInk(); onScroll(); });
  }

  // Reusable smooth expandable "More info" / Glossary toggle helper (closed by default)
  function renderGlossaryHtml() {
    const items = D.glossary || [];
    return `<dl class="glossary-grid">${items.map((g) => `
      <div class="glossary-item">
        <dt>${esc(g.term)}</dt>
        <dd>${esc(g.plain)}</dd>
      </div>`).join("")}</dl>`;
  }

  function bindInfoToggles(root) {
    (root || document).querySelectorAll("[data-info-toggle]").forEach((btn) => {
      if (btn.dataset.infoBound) return;
      btn.dataset.infoBound = "1";
      btn.addEventListener("click", () => {
        const targetId = btn.getAttribute("aria-controls");
        const drawer = targetId && document.getElementById(targetId);
        if (!drawer) return;
        const next = !drawer.classList.contains("is-open");
        drawer.classList.toggle("is-open", next);
        btn.setAttribute("aria-expanded", String(next));
      });
    });
  }

  // Expose core namespace
  window.DQM = {
    DATA: D,
    STATE,
    onStateChange,
    setState,
    css,
    fmtNum,
    fmtPct,
    esc,
    meetsP75,
    benchStatus,
    campusLabel,
    measureById,
    showTip,
    moveTip,
    hideTip,
    drawSpark,
    showView,
    positionTabInk,
    renderGlossaryHtml,
    bindInfoToggles,
  };

  window.addEventListener("DOMContentLoaded", () => {
    initTheme();
    initChaptersAndRail();
    bindInfoToggles(document);
    window.addEventListener("hashchange", handleHash);
    handleHash();
    setTimeout(positionTabInk, 60);
  });
})();
