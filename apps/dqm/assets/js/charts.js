/* Quality measures tab: KPIs + all eight D3/interactive analytical sections. */
(function () {
  "use strict";
  const {
    DATA: D, STATE, onStateChange, setState, css, fmtNum, fmtPct, esc,
    meetsP75, benchStatus, campusLabel, measureById, showTip, moveTip, hideTip, drawSpark,
  } = window.DQM;

  function seriesOf(camp, mid, yr) {
    return D.series[camp]?.[mid]?.[String(yr)] || { ip: 0, ex: 0, d: 0, n1: 0, n2: 0, n3: 0, r1: null, r2: null, r3: null };
  }

  function liftPatients(m, s, fromTier) {
    const a = s[`n${fromTier}`], b = s.n3;
    return m.direction === "higher" ? Math.max(0, b - a) : Math.max(0, a - b);
  }

  function liftPp(m, s, fromTier) {
    const a = s[`r${fromTier}`], b = s.r3;
    if (a == null || b == null) return 0;
    return m.direction === "higher" ? b - a : a - b;
  }

  // ---- Controls initialization ----------------------------------------------------------------------
  function initControls() {
    const campSel = document.getElementById("campusSelect");
    campSel.innerHTML = `<option value="ALL">All 7 MA campuses</option>` +
      D.campuses.map((c) => `<option value="${esc(c.id)}">${esc(c.name)} (${esc(c.city.replace(", MA", ""))})</option>`).join("");
    campSel.value = STATE.campus;
    campSel.addEventListener("change", () => {
      document.getElementById("campusPickWrap").classList.toggle("has-value", campSel.value !== "ALL");
      setState({ campus: campSel.value, gapPage: 0 });
    });

    const yrSel = document.getElementById("yearSelect");
    yrSel.innerHTML = [...D.years].reverse().map((y) =>
      `<option value="${y}">${y === D.prospective_year ? `${y} YTD (Prospective)` : `${y} (Closed year)`}</option>`
    ).join("");
    yrSel.value = STATE.year;
    yrSel.addEventListener("change", () => setState({ year: yrSel.value }));

    // Section 02 lift toggle
    const liftSeg = document.getElementById("liftModeSeg");
    liftSeg.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        liftSeg.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
        setState({ liftMode: b.dataset.liftMode });
      });
    });

    // Section 03 benchmark measure chips
    const benchChips = document.getElementById("benchChips");
    benchChips.innerHTML = D.measures.map((m) =>
      `<button type="button" class="chip${m.id === STATE.benchMeasure ? " on" : ""}" data-mid="${m.id}">${esc(m.id)} · ${esc(m.short)}</button>`
    ).join("");
    benchChips.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        benchChips.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
        setState({ benchMeasure: b.dataset.mid });
      });
    });

    // Section 06 CQL measure picker & view toggle
    const cqlSel = document.getElementById("cqlMeasureSelect");
    cqlSel.innerHTML = D.measures.map((m) => `<option value="${m.id}">${esc(m.id)} · ${esc(m.name)}</option>`).join("");
    cqlSel.value = STATE.cqlMeasure;
    cqlSel.addEventListener("change", () => setState({ cqlMeasure: cqlSel.value }));
    const specSeg = document.getElementById("specViewSeg");
    specSeg.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        specSeg.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
        setState({ specView: b.dataset.specView });
      });
    });

    // Section 07 worklist filters
    const gapSel = document.getElementById("gapMeasureFilter");
    gapSel.innerHTML = `<option value="ALL">All measures</option>` +
      D.measures.map((m) => `<option value="${m.id}">${esc(m.id)} · ${esc(m.short)}</option>`).join("");
    gapSel.addEventListener("change", () => setState({ gapMeasure: gapSel.value, gapPage: 0 }));
    document.getElementById("gapSearch").addEventListener("input", (e) => setState({ gapSearch: e.target.value.trim().toLowerCase(), gapPage: 0 }));
    document.getElementById("gapNlpOnly").addEventListener("change", (e) => setState({ gapNlpOnly: e.target.checked, gapPage: 0 }));
    document.getElementById("gapPrev").addEventListener("click", () => setState({ gapPage: Math.max(0, STATE.gapPage - 1) }));
    document.getElementById("gapNext").addEventListener("click", () => setState({ gapPage: STATE.gapPage + 1 }));

    // Section 08 directory filters
    const domains = ["ALL", ...new Set(D.measures.map((m) => m.domain))];
    const dirChips = document.getElementById("dirDomainChips");
    dirChips.innerHTML = domains.map((d) =>
      `<button type="button" class="chip${d === "ALL" ? " on" : ""}" data-dom="${esc(d)}">${d === "ALL" ? "All domains" : esc(d)}</button>`
    ).join("");
    dirChips.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        dirChips.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
        setState({ dirDomain: b.dataset.dom });
      });
    });
    document.getElementById("dirSearch").addEventListener("input", (e) => setState({ dirSearch: e.target.value.trim().toLowerCase() }));
  }

  // ---- Hero & 6 KPI Tiles ---------------------------------------------------------------------------
  function renderHeroAndKpis() {
    const camp = STATE.campus;
    const yr = Number(STATE.year);
    const comp = D.composites[camp][String(yr)];
    const trailing = comp.total - comp.met_p75;
    const gapsClosed = D.measures.reduce((acc, m) => acc + liftPatients(m, seriesOf(camp, m.id, yr), 1), 0);
    const nlpClosed = D.measures.reduce((acc, m) => acc + liftPatients(m, seriesOf(camp, m.id, yr), 2), 0);

    document.getElementById("headline").textContent =
      camp === "ALL"
        ? `Multi-source measurement closes ${fmtNum(gapsClosed)} simulated gaps in ${yr}. ${trailing} ${trailing === 1 ? "measure trails" : "measures trail"} the demo targets.`
        : `${campusLabel(camp)}: ${comp.met_p75} of ${comp.total} digital measures meet the demo targets in ${yr}.`;

    const yrNote = yr === D.prospective_year ? "current year-to-date — still open for patient outreach" : "completed reporting year";
    document.getElementById("lede").innerHTML =
      `Showing <b>${esc(campusLabel(camp))}</b> for <b>${yr}</b> (${yrNote}). Of <b>${fmtNum(gapsClosed)}</b> additional gaps closed beyond claims, <b>${fmtNum(nlpClosed)}</b> come from simulated note and outside evidence. The system includes ${fmtNum(D.totals.documents)} synthetic documents. Right-click any tile, chart or patient to ask Copilot.`;

    const sBP = seriesOf(camp, "CMS165", yr);
    const sBP19 = seriesOf(camp, "CMS165", 2019);
    const sDM = seriesOf(camp, "CMS122", yr);
    const sOp = seriesOf(camp, "CMS506", yr);
    const openWorklist = D.worklist.filter((p) => camp === "ALL" || p.campus === camp);
    const openGapCount = camp === "ALL"
      ? D.totals.open_gaps_2026
      : D.measures.reduce((acc, m) => {
        const s = seriesOf(camp, m.id, D.prospective_year);
        return acc + (m.direction === "higher" ? Math.max(0, s.d - s.n3) : s.n3);
      }, 0);

    const kpis = [
      {
        id: "composite",
        label: "Measures meeting the demo target (p75)",
        val: `${comp.met_p75}<span class="kpi-unit">/ ${comp.total}</span>`,
        deltaCls: trailing === 0 ? "good" : (trailing <= 3 ? "flat" : "bad"),
        delta: `Score index ${comp.index}`,
        sub: `${trailing} below target`,
        spark: D.retro_years.map((y) => ({ y, v: D.composites[camp][String(y)].index })),
        color: css("--good"),
        note: `${yr} across all 12 CMS & HEDIS dQMs`,
        alert: false,
      },
      {
        id: "CMS165",
        label: "Controlled blood pressure (CMS165)",
        val: fmtPct(sBP.r3),
        deltaCls: meetsP75(measureById("CMS165"), sBP.r3) ? "good" : "bad",
        delta: sBP.r3 != null && sBP19.r3 != null ? `${(sBP.r3 - sBP19.r3 >= 0 ? "+" : "")}${(sBP.r3 - sBP19.r3).toFixed(1)} pp vs 2019` : "",
        sub: `Goal (p75): ≥72.0%`,
        spark: D.retro_years.map((y) => ({ y, v: seriesOf(camp, "CMS165", y).r3 })),
        ref: 72.0,
        color: meetsP75(measureById("CMS165"), sBP.r3) ? css("--good") : css("--bad"),
        note: `${fmtNum(sBP.n3)} / ${fmtNum(sBP.d)} patients (+${liftPp(measureById("CMS165"), sBP, 1).toFixed(1)}pp vs claims)`,
        alert: !meetsP75(measureById("CMS165"), sBP.r3),
      },
      {
        id: "CMS122",
        label: "Poor diabetes control >9% (CMS122)",
        val: fmtPct(sDM.r3),
        deltaCls: meetsP75(measureById("CMS122"), sDM.r3) ? "good" : "bad",
        delta: "Lower is better",
        sub: `Goal (p75): ≤22.0%`,
        spark: D.retro_years.map((y) => ({ y, v: seriesOf(camp, "CMS122", y).r3 })),
        ref: 22.0,
        color: meetsP75(measureById("CMS122"), sDM.r3) ? css("--good") : css("--bad"),
        note: `Claims-only looked like ${fmtPct(sDM.r1)} (missed labs)`,
        alert: !meetsP75(measureById("CMS122"), sDM.r3),
      },
      {
        id: "lift",
        label: "Extra gaps closed beyond claims",
        val: `+${fmtNum(gapsClosed)}`,
        deltaCls: "good",
        delta: `${fmtNum(nlpClosed)} from notes/ECDS`,
        sub: `${yr} total lift`,
        spark: D.retro_years.map((y) => ({
          y,
          v: D.measures.reduce((acc, m) => acc + liftPatients(m, seriesOf(camp, m.id, y), 1), 0),
        })),
        color: css("--good"),
        note: "Manual nurse chart checks avoided",
        alert: false,
      },
      {
        id: "CMS506",
        label: "Risky opioid discharges (CMS506)",
        val: fmtPct(sOp.r3),
        deltaCls: meetsP75(measureById("CMS506"), sOp.r3) ? "good" : "bad",
        delta: meetsP75(measureById("CMS506"), sOp.r3) ? "Meets target" : "Above limit (lower better)",
        sub: `Goal (p75): ≤12.5%`,
        spark: D.retro_years.map((y) => ({ y, v: seriesOf(camp, "CMS506", y).r3 })),
        ref: 12.5,
        color: meetsP75(measureById("CMS506"), sOp.r3) ? css("--good") : css("--bad"),
        note: "Mandatory 2026 Hospital IQR safety check",
        alert: !meetsP75(measureById("CMS506"), sOp.r3),
      },
      {
        id: "open2026",
        label: "Open 2026 patient care gaps",
        val: fmtNum(openGapCount),
        deltaCls: "flat",
        delta: `${fmtNum(camp === "ALL" ? D.totals.nlp_candidates_2026 : openWorklist.reduce((a, p) => a + p.nlp_hits, 0))} note-reviewable`,
        sub: "Active 2026 queue",
        spark: D.retro_years.map((y) => ({
          y,
          v: D.measures.reduce((acc, m) => {
            const s = seriesOf(camp, m.id, y);
            return acc + (m.direction === "higher" ? Math.max(0, s.d - s.n3) : s.n3);
          }, 0),
        })),
        color: css("--text-2"),
        note: "Patients to reach before Dec 31",
        alert: false,
      },
    ];

    const strip = document.getElementById("kpiStrip");
    strip.innerHTML = kpis.map((k, i) => `
      <div class="kpi${k.alert ? " alert" : ""}" data-ask-kind="kpi" data-ask-id="${esc(k.id)}" data-ask-title="${esc(k.label)}">
        <div class="kpi-label">${esc(k.label)}</div>
        <div class="kpi-value num">${k.val}</div>
        <div class="kpi-row">
          <span class="delta ${k.deltaCls}">${esc(k.delta)}</span>
          <span class="kpi-sub">${esc(k.sub)}</span>
        </div>
        <div class="spark" id="kpi-spark-${i}"></div>
        <div class="kpi-note">${esc(k.note)}</div>
      </div>`).join("");

    const units = ["", "%", "%", "", "%", ""];
    kpis.forEach((k, i) => {
      const el = document.getElementById(`kpi-spark-${i}`);
      if (el) drawSpark(el, k.spark, { width: 175, height: 52, color: k.color, ref: k.ref, unit: units[i] });
    });
  }

  // Vertical label de-overlapping helper for right-margin annotations
  function resolveLabelY(items, minY, maxY, minGap = 13) {
    const sorted = items.map((it) => ({ ...it, yPos: Math.max(minY, Math.min(maxY, it.y)) })).sort((a, b) => a.yPos - b.yPos);
    for (let i = 1; i < sorted.length; i++) {
      if (sorted[i].yPos - sorted[i - 1].yPos < minGap) {
        sorted[i].yPos = sorted[i - 1].yPos + minGap;
      }
    }
    for (let i = sorted.length - 1; i >= 0; i--) {
      if (sorted[i].yPos > maxY) {
        sorted[i].yPos = maxY;
        for (let j = i - 1; j >= 0; j--) {
          if (sorted[j + 1].yPos - sorted[j].yPos < minGap) {
            sorted[j].yPos = sorted[j + 1].yPos - minGap;
          }
        }
      }
    }
    return sorted;
  }

  // ---- Section 01: 12-panel Small Multiples with Synced Hover & Direct Labels -----------------------
  function renderTrends() {
    const camp = STATE.campus;
    const yrSel = Number(STATE.year);
    const wrap = document.getElementById("chartTrends");
    document.getElementById("fig1Title").textContent = `Annual performance — ${campusLabel(camp)}`;
    wrap.innerHTML = "";

    const panels = [];
    D.measures.forEach((m) => {
      const sCur = seriesOf(camp, m.id, yrSel);
      const ok = meetsP75(m, sCur.r3);
      const liftCur = liftPp(m, sCur, 1);
      const statusText = ok === true ? "Meets p75" : ok === false ? "Trails p75" : "—";
      const dirTag = m.direction === "lower" ? "Lower is better ↓" : "Higher is better ↑";

      const div = document.createElement("div");
      div.className = "sm-panel";
      div.dataset.askKind = "measure";
      div.dataset.askId = m.id;
      div.dataset.askTitle = `${m.id} · ${m.name}`;
      div.innerHTML = `
        <div class="sm-top">
          <span class="sm-id">${esc(m.id)} · ${esc(m.hedis)} · ${dirTag}</span>
          <span class="sm-val-wrap">
            <span class="sm-val ${ok === true ? "good" : ok === false ? "bad" : ""}" data-val-el>${fmtPct(sCur.r3)}</span>
            <span class="sm-status ${ok === true ? "good" : ok === false ? "bad" : ""}">${statusText}</span>
          </span>
        </div>
        <div class="sm-name">${esc(m.name)}</div>
        <div class="chart" data-svg-el></div>
        <div class="sm-meta">
          <span data-yr-el>${yrSel}${yrSel === 2026 ? " YTD" : ""} · n=${fmtNum(sCur.d)} eligible</span>
          <span class="sm-lift" data-lift-el>${liftCur > 0 ? `+${liftCur.toFixed(1)} pp over claims` : "Matches claims"}</span>
          <span>Target p75: ${m.direction === "lower" ? "≤" : "≥"}${m.p75.toFixed(1)}%</span>
        </div>`;
      wrap.appendChild(div);

      const pts = D.years.map((y) => {
        const s = seriesOf(camp, m.id, y);
        return { y, r1: s.r1, r2: s.r2, r3: s.r3, d: s.d, n3: s.n3 };
      });
      const retro = pts.filter((p) => p.y <= 2025 && p.r3 != null);
      const retroClaims = pts.filter((p) => p.y <= 2025 && p.r1 != null);
      const p25 = pts.find((p) => p.y === 2025);
      const p26 = pts.find((p) => p.y === 2026);

      const chartBox = div.querySelector("[data-svg-el]");
      const w = 430, h = 148, pad = { t: 20, r: 78, b: 22, l: 34 };
      const allV = pts.flatMap((p) => [p.r1, p.r3]).filter((v) => v != null).concat([m.p75]);
      const span = Math.max(10, (d3.max(allV) || 100) - (d3.min(allV) || 0));
      const lo = Math.max(0, Math.floor((d3.min(allV) - Math.max(5, span * 0.18)) / 5) * 5);
      const hi = Math.min(100, Math.ceil((d3.max(allV) + Math.max(6, span * 0.22)) / 5) * 5);
      const x = d3.scaleLinear().domain([2019, 2026.15]).range([pad.l, w - pad.r]);
      const y = d3.scaleLinear().domain([lo, hi]).range([h - pad.b, pad.t]);
      const col = ok === false ? css("--bad") : css("--good");

      const svg = d3.select(chartBox).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h);

      // Subtle shaded prospective 2026 YTD band so nobody misreads YTD as a sudden drop
      svg.append("rect")
        .attr("x", x(2025.45)).attr("y", pad.t).attr("width", x(2026.15) - x(2025.45)).attr("height", h - pad.t - pad.b)
        .attr("fill", css("--surface-2")).attr("rx", 2);
      svg.append("line")
        .attr("x1", x(2025.45)).attr("x2", x(2025.45)).attr("y1", pad.t).attr("y2", h - pad.b)
        .attr("stroke", css("--border")).attr("stroke-width", 1);

      // Horizontal grid ticks (lo, mid, hi)
      const midTick = Math.round((lo + hi) / 10) * 5;
      const yTicks = midTick > lo && midTick < hi ? [lo, midTick, hi] : [lo, hi];
      yTicks.forEach((tick) => {
        svg.append("line").attr("x1", pad.l).attr("x2", w - pad.r).attr("y1", y(tick)).attr("y2", y(tick))
          .attr("stroke", css("--grid")).attr("stroke-width", 1);
        svg.append("text").attr("x", pad.l - 5).attr("y", y(tick) + 3).attr("text-anchor", "end")
          .attr("fill", css("--faint")).attr("font-size", 9.5).text(`${tick}%`);
      });

      // X-axis year ticks including explicit '26 YTD label
      [[2019, "2019"], [2021, "2021"], [2023, "2023"], [2025, "2025"], [2026, "'26 YTD"]].forEach(([yr, lbl]) => {
        svg.append("text").attr("x", x(yr)).attr("y", h - 5).attr("text-anchor", "middle")
          .attr("fill", yr === 2026 ? css("--text-2") : css("--faint"))
          .attr("font-size", yr === 2026 ? 9 : 9.5).attr("font-weight", yr === 2026 ? 500 : 400).text(lbl);
      });

      // Shaded multi-source lift band between Claims-only and Full dQM (2019-2025)
      if (retro.length >= 2) {
        const liftArea = d3.area()
          .x((d) => x(d.y))
          .y0((d) => y(d.r1 != null ? d.r1 : d.r3))
          .y1((d) => y(d.r3))
          .curve(d3.curveMonotoneX);
        svg.append("path").datum(retro).attr("fill", col).attr("fill-opacity", 0.10).attr("d", liftArea);
      }

      // CMS 75th-percentile benchmark line (distinct long-dash ink line)
      svg.append("line").attr("x1", pad.l).attr("x2", x(2025.45)).attr("y1", y(m.p75)).attr("y2", y(m.p75))
        .attr("stroke", css("--text-2")).attr("stroke-opacity", 0.55).attr("stroke-dasharray", "5,3").attr("stroke-width", 1.2);

      // Claims-only baseline (distinct fine dotted curve + hollow mini-dots at every year)
      if (retroClaims.length >= 2) {
        const line1 = d3.line().x((d) => x(d.y)).y((d) => y(d.r1)).curve(d3.curveMonotoneX);
        svg.append("path").datum(retroClaims).attr("fill", "none").attr("stroke", css("--muted"))
          .attr("stroke-opacity", 0.7).attr("stroke-dasharray", "2,2.5").attr("stroke-width", 1.4).attr("d", line1);
        retroClaims.forEach((d) => {
          svg.append("circle").attr("cx", x(d.y)).attr("cy", y(d.r1)).attr("r", 2.0)
            .attr("fill", css("--bg")).attr("stroke", css("--muted")).attr("stroke-width", 1.1);
        });
      }

      // Full multi-source dQM curve (bold solid + crisp circular markers on EVERY year 2019-2025)
      if (retro.length >= 2) {
        const line3 = d3.line().x((d) => x(d.y)).y((d) => y(d.r3)).curve(d3.curveMonotoneX);
        svg.append("path").datum(retro).attr("fill", "none").attr("stroke", col).attr("stroke-width", 2.3).attr("d", line3);
        retro.forEach((d) => {
          const isKey = d.y === 2019 || d.y === 2025;
          svg.append("circle").attr("cx", x(d.y)).attr("cy", y(d.r3))
            .attr("r", isKey ? 3.8 : 2.8)
            .attr("fill", col).attr("stroke", css("--bg")).attr("stroke-width", 1.3);
        });

        // Direct numeric labels on 2019, 2022, and 2025 (placed away from Claims curve so they never cross the shaded lift)
        const dqmAboveClaims = (d) => d.r1 == null || d.r3 >= d.r1;
        [retro[0], retro.find((d) => d.y === 2022), retro[retro.length - 1]].filter(Boolean).forEach((d, idx, arr) => {
          const above = dqmAboveClaims(d);
          let ly = above ? y(d.r3) - 8 : y(d.r3) + 14;
          if (ly < pad.t - 4) ly = y(d.r3) + 14;
          if (ly > h - pad.b - 2) ly = y(d.r3) - 8;
          const isEnd = idx === arr.length - 1;
          svg.append("text")
            .attr("x", x(d.y)).attr("y", ly)
            .attr("text-anchor", idx === 0 ? "start" : "middle")
            .attr("fill", isEnd ? col : css("--text-2"))
            .attr("font-size", isEnd ? 10.5 : 9.5)
            .attr("font-weight", isEnd ? 700 : 500)
            .text(`${d.r3.toFixed(1)}%`);
        });
      }

      // 2026 YTD isolated prospective marker + direct numeric label
      if (p25?.r3 != null && p26?.r3 != null) {
        svg.append("line").attr("x1", x(2025)).attr("x2", x(2026)).attr("y1", y(p25.r3)).attr("y2", y(p26.r3))
          .attr("stroke", col).attr("stroke-opacity", 0.55).attr("stroke-dasharray", "2,2").attr("stroke-width", 1.4);
        svg.append("circle").attr("cx", x(2026)).attr("cy", y(p26.r3)).attr("r", 3.6)
          .attr("fill", css("--bg")).attr("stroke", col).attr("stroke-width", 1.8);
        const y26 = y(p26.r3) > pad.t + 16 ? y(p26.r3) - 7 : y(p26.r3) + 14;
        svg.append("text").attr("x", x(2026)).attr("y", y26).attr("text-anchor", "middle")
          .attr("fill", css("--text-2")).attr("font-size", 9.5).attr("font-weight", 500)
          .text(`${p26.r3.toFixed(1)}%`);
      }

      // Collision-free direct labels in the right margin: Full dQM, CMS p75, and Claims
      const rightItems = [];
      if (p25?.r3 != null) rightItems.push({ y: y(p25.r3), text: `dQM ${p25.r3.toFixed(1)}%`, fill: col, weight: 600 });
      rightItems.push({ y: y(m.p75), text: `p75 ${m.p75.toFixed(0)}%`, fill: css("--text-2"), weight: 500 });
      if (p25?.r1 != null) rightItems.push({ y: y(p25.r1), text: `Claims ${p25.r1.toFixed(0)}%`, fill: css("--muted"), weight: 400 });
      resolveLabelY(rightItems, pad.t + 4, h - pad.b - 2, 12.5).forEach((it) => {
        svg.append("text").attr("x", w - pad.r + 7).attr("y", it.yPos + 3)
          .attr("fill", it.fill).attr("font-size", 9.5).attr("font-weight", it.weight).text(it.text);
      });

      // Hover sync elements
      const rule = svg.append("line").attr("y1", pad.t).attr("y2", h - pad.b)
        .attr("stroke", css("--text")).attr("stroke-width", 1).style("opacity", 0);
      const dot = svg.append("circle").attr("r", 4.8).attr("fill", col).attr("stroke", css("--bg")).attr("stroke-width", 1.5).style("opacity", 0);
      const dotC = svg.append("circle").attr("r", 3.4).attr("fill", css("--bg")).attr("stroke", css("--muted")).attr("stroke-width", 1.5).style("opacity", 0);
      const valEl = div.querySelector("[data-val-el]");
      const yrEl = div.querySelector("[data-yr-el]");
      const liftEl = div.querySelector("[data-lift-el]");

      panels.push({ m, pts, x, y, rule, dot, dotC, valEl, yrEl, liftEl, sCur, yrSel, liftCur });

      svg.append("rect").attr("x", pad.l).attr("y", pad.t).attr("width", w - pad.l - pad.r).attr("height", h - pad.t - pad.b)
        .attr("fill", "transparent").style("cursor", "crosshair")
        .on("mousemove", (ev) => {
          const [mx] = d3.pointer(ev);
          const hy = Math.max(2019, Math.min(2026, Math.round(x.invert(mx))));
          syncHover(hy);
          const pt = pts.find((p) => p.y === hy);
          if (pt) {
            const lp = pt.r1 != null && pt.r3 != null ? (m.direction === "higher" ? pt.r3 - pt.r1 : pt.r1 - pt.r3) : 0;
            showTip(ev, `
              <div class="tt-title">${esc(m.id)} · ${esc(m.name)}</div>
              <div class="tt-sub">${hy}${hy === 2026 ? " YTD (open year)" : ""} · ${esc(campusLabel(camp))}</div>
              <table>
                <tr><td>Full dQM (+EHR &amp; NLP)</td><td>${fmtPct(pt.r3)}</td></tr>
                <tr><td>Structured EHR only</td><td>${fmtPct(pt.r2)}</td></tr>
                <tr><td>Claims-only baseline</td><td>${fmtPct(pt.r1)}</td></tr>
                <tr><td>Lift over claims</td><td>+${Math.max(0, lp).toFixed(1)} pp</td></tr>
                <tr><td>CMS 75th pct target</td><td>${m.direction === "lower" ? "≤" : "≥"}${m.p75.toFixed(1)}%</td></tr>
                <tr><td>Eligible patients (n)</td><td>${fmtNum(pt.d)}</td></tr>
              </table>`);
          }
        })
        .on("mouseleave", () => { clearSyncHover(); hideTip(); });
    });

    function syncHover(hy) {
      panels.forEach((p) => {
        const pt = p.pts.find((d) => d.y === hy);
        if (!pt || pt.r3 == null) return;
        p.rule.attr("x1", p.x(hy)).attr("x2", p.x(hy)).style("opacity", 0.55);
        p.dot.attr("cx", p.x(hy)).attr("cy", p.y(pt.r3)).style("opacity", 1);
        if (pt.r1 != null && hy <= 2025) p.dotC.attr("cx", p.x(hy)).attr("cy", p.y(pt.r1)).style("opacity", 1);
        else p.dotC.style("opacity", 0);
        p.valEl.textContent = fmtPct(pt.r3);
        p.yrEl.textContent = `${hy}${hy === 2026 ? " YTD" : ""} · n=${fmtNum(pt.d)} eligible`;
        const lp = pt.r1 != null ? (p.m.direction === "higher" ? pt.r3 - pt.r1 : pt.r1 - pt.r3) : 0;
        p.liftEl.textContent = lp > 0 ? `+${lp.toFixed(1)} pp over claims` : "Matches claims";
      });
    }
    function clearSyncHover() {
      panels.forEach((p) => {
        p.rule.style("opacity", 0);
        p.dot.style("opacity", 0);
        p.dotC.style("opacity", 0);
        p.valEl.textContent = fmtPct(p.sCur.r3);
        p.yrEl.textContent = `${p.yrSel}${p.yrSel === 2026 ? " YTD" : ""} · n=${fmtNum(p.sCur.d)} eligible`;
        p.liftEl.textContent = p.liftCur > 0 ? `+${p.liftCur.toFixed(1)} pp over claims` : "Matches claims";
      });
    }

    document.getElementById("fig1Note").innerHTML =
      `Every panel labels its <b>2019, 2022, 2025</b> points, <b>CMS p75 target</b> (dashed horizontal), <b>Claims-only baseline</b> (dotted curve with hollow dots), shaded multi-source lift, and shaded <b>'26 YTD</b> open period. Hover any panel to line up all 12 measures by year.`;
  }

  // ---- Section 02: Multi-Source & NLP Lift Chart (Direct Start/End Value Labels) --------------------
  function renderLift() {
    const camp = STATE.campus;
    const yr = Number(STATE.year);
    const mode = STATE.liftMode;
    const box = document.getElementById("chartLift");
    box.innerHTML = "";
    document.getElementById("fig2Title").textContent =
      mode === "rate"
        ? `Rate lift from claims-only to full multi-source dQM (${yr})`
        : `Additional care gaps closed beyond claims (${yr})`;

    const rows = D.measures.map((m) => {
      const s = seriesOf(camp, m.id, yr);
      return {
        m, s,
        totalLiftPp: liftPp(m, s, 1),
        nlpLiftPp: liftPp(m, s, 2),
        ehrPts: Math.max(0, liftPatients(m, s, 1) - liftPatients(m, s, 2)),
        nlpPts: liftPatients(m, s, 2),
        totalPts: liftPatients(m, s, 1),
      };
    }).sort((a, b) => mode === "rate" ? b.totalLiftPp - a.totalLiftPp : b.totalPts - a.totalPts);

    const w = Math.max(580, box.clientWidth || 760);
    const rowH = 38;
    const pad = { t: 26, r: 145, b: 28, l: 235 };
    const h = pad.t + rows.length * rowH + pad.b;

    const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h);
    const y = d3.scaleBand().domain(rows.map((r) => r.m.id)).range([pad.t, h - pad.b]).padding(0.28);

    // Column headers
    svg.append("text").attr("x", pad.l - 10).attr("y", 13).attr("text-anchor", "end")
      .attr("fill", css("--muted")).attr("font-size", 11).attr("font-weight", 500).text("Measure");
    svg.append("text").attr("x", pad.l).attr("y", 13).attr("text-anchor", "start")
      .attr("fill", css("--muted")).attr("font-size", 11).attr("font-weight", 500)
      .text(mode === "rate" ? "Claims (open) → EHR (dark) → Full dQM (+NLP, blue)" : "Patients recovered: EHR/Labs (dark) + Notes/ECDS NLP (blue)");
    svg.append("text").attr("x", w - pad.r + 12).attr("y", 13).attr("text-anchor", "start")
      .attr("fill", css("--muted")).attr("font-size", 11).attr("font-weight", 500)
      .text(mode === "rate" ? "Improvement" : "Total closed");

    if (mode === "rate") {
      const x = d3.scaleLinear().domain([0, 100]).range([pad.l + 32, w - pad.r - 36]);
      [0, 25, 50, 75, 100].forEach((t) => {
        svg.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", pad.t).attr("y2", h - pad.b)
          .attr("stroke", css("--grid")).attr("stroke-width", 1);
        svg.append("text").attr("x", x(t)).attr("y", h - 8).attr("text-anchor", "middle")
          .attr("fill", css("--faint")).attr("font-size", 11).text(`${t}%`);
      });

      rows.forEach((r) => {
        const cy = y(r.m.id) + y.bandwidth() / 2;
        const g = svg.append("g").style("cursor", "pointer")
          .on("mousemove", (ev) => showTip(ev, `
            <div class="tt-title">${esc(r.m.id)} · ${esc(r.m.name)}</div>
            <div class="tt-sub">${yr} · ${r.m.direction === "lower" ? "Inverse (lower is better)" : "Higher is better"}</div>
            <table>
              <tr><td>Tier 1 · Claims only</td><td>${fmtPct(r.s.r1)}</td></tr>
              <tr><td>Tier 2 · + EHR &amp; Labs</td><td>${fmtPct(r.s.r2)}</td></tr>
              <tr><td>Tier 3 · + Notes/PDF NLP &amp; ECDS</td><td>${fmtPct(r.s.r3)}</td></tr>
              <tr><td>Total improvement</td><td>+${r.totalLiftPp.toFixed(1)} pp (${fmtNum(r.totalPts)} pts)</td></tr>
            </table>`))
          .on("mouseleave", hideTip);

        g.append("text").attr("x", pad.l - 10).attr("y", cy + 4).attr("text-anchor", "end")
          .attr("fill", css("--text")).attr("font-size", 12.5)
          .text(`${r.m.id} · ${r.m.short}${r.m.direction === "lower" ? " ↓" : ""}`);

        if (r.s.r1 != null && r.s.r3 != null) {
          g.append("line").attr("x1", x(r.s.r1)).attr("x2", x(r.s.r2)).attr("y1", cy).attr("y2", cy)
            .attr("stroke", css("--border-strong")).attr("stroke-width", 3.5);
          g.append("line").attr("x1", x(r.s.r2)).attr("x2", x(r.s.r3)).attr("y1", cy).attr("y2", cy)
            .attr("stroke", css("--good")).attr("stroke-width", 4);
          g.append("circle").attr("cx", x(r.s.r1)).attr("cy", cy).attr("r", 4.6)
            .attr("fill", css("--bg")).attr("stroke", css("--muted")).attr("stroke-width", 1.8);
          g.append("circle").attr("cx", x(r.s.r2)).attr("cy", cy).attr("r", 4.0)
            .attr("fill", css("--text"));
          g.append("circle").attr("cx", x(r.s.r3)).attr("cy", cy).attr("r", 5.5)
            .attr("fill", css("--good")).attr("stroke", css("--bg")).attr("stroke-width", 1.5);

          // Direct numeric labels on Claims start and Full dQM end (placed cleanly on outer sides)
          const goingRight = r.s.r3 >= r.s.r1;
          const distPx = Math.abs(x(r.s.r3) - x(r.s.r1));
          if (distPx >= 14) {
            g.append("text")
              .attr("x", goingRight ? x(r.s.r1) - 8 : x(r.s.r1) + 8).attr("y", cy + 3.5)
              .attr("text-anchor", goingRight ? "end" : "start")
              .attr("fill", css("--muted")).attr("font-size", 10.5).text(`${r.s.r1.toFixed(0)}%`);
          }
          g.append("text")
            .attr("x", goingRight ? x(r.s.r3) + 9 : x(r.s.r3) - 9).attr("y", cy + 3.5)
            .attr("text-anchor", goingRight ? "start" : "end")
            .attr("fill", css("--text")).attr("font-size", 11).attr("font-weight", 600).text(`${r.s.r3.toFixed(1)}%`);

          g.append("text").attr("x", w - pad.r + 12).attr("y", cy + 4).attr("fill", css("--good"))
            .attr("font-size", 12).attr("font-weight", 600)
            .text(`+${r.totalLiftPp.toFixed(1)} pp`)
            .append("tspan").attr("fill", css("--muted")).attr("font-weight", 400).attr("font-size", 11)
            .text(` (+${fmtNum(r.totalPts)})`);
        }
      });
    } else {
      const maxPts = Math.max(10, d3.max(rows, (r) => r.totalPts) || 10);
      const x = d3.scaleLinear().domain([0, maxPts * 1.12]).nice().range([pad.l, w - pad.r]);
      x.ticks(5).forEach((t) => {
        svg.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", pad.t).attr("y2", h - pad.b)
          .attr("stroke", css("--grid")).attr("stroke-width", 1);
        svg.append("text").attr("x", x(t)).attr("y", h - 8).attr("text-anchor", "middle")
          .attr("fill", css("--faint")).attr("font-size", 11).text(fmtNum(t));
      });
      rows.forEach((r) => {
        const top = y(r.m.id);
        const bh = y.bandwidth();
        const g = svg.append("g").style("cursor", "pointer")
          .on("mousemove", (ev) => showTip(ev, `
            <div class="tt-title">${esc(r.m.id)} · ${esc(r.m.name)}</div>
            <div class="tt-sub">${yr} care gaps closed beyond claims</div>
            <table>
              <tr><td>Structured EHR &amp; Labs</td><td>+${fmtNum(r.ehrPts)} patients</td></tr>
              <tr><td>Notes, Scanned PDFs &amp; ECDS NLP</td><td>+${fmtNum(r.nlpPts)} patients</td></tr>
              <tr><td>Total closed beyond claims</td><td>+${fmtNum(r.totalPts)} patients</td></tr>
            </table>`))
          .on("mouseleave", hideTip);
        g.append("text").attr("x", pad.l - 10).attr("y", top + bh / 2 + 4).attr("text-anchor", "end")
          .attr("fill", css("--text")).attr("font-size", 12.5).text(`${r.m.id} · ${r.m.short}`);
        const w1 = Math.max(0, x(r.ehrPts) - x(0));
        const w2 = Math.max(0, x(r.ehrPts + r.nlpPts) - x(r.ehrPts));
        g.append("rect").attr("x", x(0)).attr("y", top).attr("width", w1).attr("height", bh)
          .attr("fill", css("--text")).attr("rx", 2);
        g.append("rect").attr("x", x(r.ehrPts)).attr("y", top).attr("width", w2).attr("height", bh)
          .attr("fill", css("--good")).attr("rx", 2);
        // Inline segment counts inside wide enough bars
        if (w1 >= 34) {
          g.append("text").attr("x", x(0) + w1 / 2).attr("y", top + bh / 2 + 3.5).attr("text-anchor", "middle")
            .attr("fill", css("--bg")).attr("font-size", 10).attr("font-weight", 600).text(fmtNum(r.ehrPts));
        }
        if (w2 >= 34) {
          g.append("text").attr("x", x(r.ehrPts) + w2 / 2).attr("y", top + bh / 2 + 3.5).attr("text-anchor", "middle")
            .attr("fill", "#FFFFFF").attr("font-size", 10).attr("font-weight", 600).text(fmtNum(r.nlpPts));
        }
        g.append("text").attr("x", w - pad.r + 12).attr("y", top + bh / 2 + 4)
          .attr("fill", css("--text")).attr("font-size", 12).attr("font-weight", 600)
          .text(`+${fmtNum(r.totalPts)} pts`)
          .append("tspan").attr("fill", css("--good")).attr("font-weight", 500).attr("font-size", 11)
          .text(r.nlpPts > 0 ? ` (${fmtNum(r.nlpPts)} NLP)` : "");
      });
    }

    const totAll = rows.reduce((a, r) => a + r.totalPts, 0);
    const totNlp = rows.reduce((a, r) => a + r.nlpPts, 0);
    document.getElementById("fig2Note").innerHTML =
      `In ${yr}, multi-source digital measurement closes <b>+${fmtNum(totAll)}</b> gaps over claims alone across ${esc(campusLabel(camp))}, including <b>${fmtNum(totNlp)}</b> recovered strictly from clinical notes, discharge summaries, scanned PDFs, and ECDS records.`;
  }

  // ---- Section 03: Seven-Hospital Benchmarking (Direct Values + Delta vs CMS p75) -------------------
  function renderBench() {
    const mid = STATE.benchMeasure;
    const m = measureById(mid);
    const yr = Number(STATE.year);
    const box = document.getElementById("chartBench");
    box.innerHTML = "";
    document.getElementById("fig3Title").textContent = `${m.id} · ${m.name} (${yr})`;

    const rows = D.campuses.map((c) => {
      const s = seriesOf(c.id, mid, yr);
      return { c, s, r: s.r3, r1: s.r1 };
    }).sort((a, b) => {
      if (a.r == null) return 1;
      if (b.r == null) return -1;
      return m.direction === "higher" ? b.r - a.r : a.r - b.r;
    });

    const w = Math.max(580, box.clientWidth || 760);
    const rowH = 42;
    const pad = { t: 30, r: 126, b: 28, l: 225 };
    const h = pad.t + rows.length * rowH + pad.b;

    const vals = rows.map((r) => r.r).filter((v) => v != null).concat([m.p50, m.p75, m.p90]);
    const lo = Math.max(0, Math.floor((d3.min(vals) - 10) / 5) * 5);
    const hi = Math.min(100, Math.ceil((d3.max(vals) + 10) / 5) * 5);
    const x = d3.scaleLinear().domain([lo, hi]).range([pad.l, w - pad.r]);
    const y = d3.scaleBand().domain(rows.map((r) => r.c.id)).range([pad.t, h - pad.b]).padding(0.24);

    const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h);

    // Subtle vertical gridlines
    x.ticks(6).forEach((t) => {
      svg.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", pad.t).attr("y2", h - pad.b)
        .attr("stroke", css("--grid")).attr("stroke-width", 1);
      svg.append("text").attr("x", x(t)).attr("y", h - 8).attr("text-anchor", "middle")
        .attr("fill", css("--faint")).attr("font-size", 11).text(`${t}%`);
    });

    // Shaded 50th-75th CMS percentile band
    const bx1 = x(Math.min(m.p50, m.p75)), bx2 = x(Math.max(m.p50, m.p75));
    svg.append("rect").attr("x", bx1).attr("y", pad.t).attr("width", Math.max(1, bx2 - bx1)).attr("height", h - pad.t - pad.b)
      .attr("fill", css("--surface-2")).attr("fill-opacity", 0.85);

    // Reference lines for p50, p75, p90
    [[m.p50, "p50", "2,2"], [m.p75, "CMS p75", "none"], [m.p90, "p90", "2,2"]].forEach(([val, lbl, dash]) => {
      svg.append("line").attr("x1", x(val)).attr("x2", x(val)).attr("y1", pad.t - 4).attr("y2", h - pad.b)
        .attr("stroke", lbl === "CMS p75" ? css("--text") : css("--border-strong"))
        .attr("stroke-dasharray", dash).attr("stroke-width", lbl === "CMS p75" ? 1.7 : 1.1);
      svg.append("text").attr("x", x(val)).attr("y", pad.t - 10).attr("text-anchor", "middle")
        .attr("fill", lbl === "CMS p75" ? css("--text") : css("--muted")).attr("font-size", 10.5)
        .attr("font-weight", lbl === "CMS p75" ? 700 : 400).text(`${lbl} ${val}%`);
    });

    svg.append("text").attr("x", w - pad.r + 12).attr("y", pad.t - 10).attr("text-anchor", "start")
      .attr("fill", css("--muted")).attr("font-size", 10.5).attr("font-weight", 500).text("Rate · vs p75");

    rows.forEach((r) => {
      const cy = y(r.c.id) + y.bandwidth() / 2;
      const ok = meetsP75(m, r.r);
      const isFocused = STATE.campus === r.c.id;
      const col = ok ? css("--good") : css("--bad");

      const g = svg.append("g").style("cursor", "pointer")
        .on("click", () => {
          const next = STATE.campus === r.c.id ? "ALL" : r.c.id;
          document.getElementById("campusSelect").value = next;
          document.getElementById("campusPickWrap").classList.toggle("has-value", next !== "ALL");
          setState({ campus: next, gapPage: 0 });
        })
        .on("mousemove", (ev) => showTip(ev, `
          <div class="tt-title">${esc(r.c.name)}</div>
          <div class="tt-sub">${esc(r.c.city)} · ${esc(r.c.type)} (${r.c.beds} beds)</div>
          <table>
            <tr><td>${esc(m.id)} Full dQM</td><td>${fmtPct(r.r)}</td></tr>
            <tr><td>Claims-only</td><td>${fmtPct(r.r1)}</td></tr>
            <tr><td>Denominator</td><td>${fmtNum(r.s.d)}</td></tr>
            <tr><td>CMS 75th pct</td><td>${m.direction === "lower" ? "≤" : "≥"}${m.p75}%</td></tr>
          </table>`))
        .on("mouseleave", hideTip);

      if (isFocused) {
        g.append("rect").attr("x", 0).attr("y", y(r.c.id)).attr("width", w).attr("height", y.bandwidth())
          .attr("fill", css("--accent-soft")).attr("rx", 2);
      }
      g.append("text").attr("x", pad.l - 12).attr("y", cy + 1).attr("text-anchor", "end")
        .attr("fill", isFocused ? css("--accent-strong") : css("--text"))
        .attr("font-weight", isFocused ? 600 : 500).attr("font-size", 12.5)
        .text(r.c.name);
      g.append("text").attr("x", pad.l - 12).attr("y", cy + 13).attr("text-anchor", "end")
        .attr("fill", css("--muted")).attr("font-size", 10.5)
        .text(`${r.c.city.replace(", MA", "")} · n=${fmtNum(r.s.d)}`);

      if (r.r != null) {
        // Claims faint reference dot on same track
        if (r.r1 != null) {
          g.append("circle").attr("cx", x(r.r1)).attr("cy", cy).attr("r", 3.2)
            .attr("fill", css("--bg")).attr("stroke", css("--neutral")).attr("stroke-width", 1.4);
        }
        g.append("line").attr("x1", x(m.p75)).attr("x2", x(r.r)).attr("y1", cy).attr("y2", cy)
          .attr("stroke", col).attr("stroke-width", 2.8);
        g.append("circle").attr("cx", x(r.r)).attr("cy", cy).attr("r", 6)
          .attr("fill", col).attr("stroke", css("--bg")).attr("stroke-width", 1.6);

        // Direct rate label placed on outer side of dot (away from p75 stem)
        const rightSide = r.r >= m.p75;
        g.append("text")
          .attr("x", rightSide ? x(r.r) + 10 : x(r.r) - 10).attr("y", cy + 4)
          .attr("text-anchor", rightSide ? "start" : "end")
          .attr("fill", css("--text")).attr("font-size", 11).attr("font-weight", 600)
          .text(`${r.r.toFixed(1)}%`);

        const diff = m.direction === "higher" ? r.r - m.p75 : m.p75 - r.r;
        const diffTxt = `${diff >= 0 ? "+" : ""}${diff.toFixed(1)} pp`;
        g.append("text").attr("x", w - pad.r + 12).attr("y", cy + 4).attr("fill", col)
          .attr("font-size", 12).attr("font-weight", 600).text(fmtPct(r.r))
          .append("tspan").attr("fill", col).attr("font-weight", 400).attr("font-size", 11)
          .text(` (${diffTxt})`);
      } else {
        g.append("text").attr("x", w - pad.r + 12).attr("y", cy + 4).attr("fill", css("--faint")).attr("font-size", 12).text("n=0");
      }
    });

    const sys = seriesOf("ALL", mid, yr);
    document.getElementById("fig3Note").innerHTML =
      `System-wide <b>${esc(m.id)}</b> in ${yr}: <b>${fmtPct(sys.r3)}</b> (n=${fmtNum(sys.d)}). Hollow grey dot shows each campus's claims-only baseline. Click any hospital row to filter the entire dashboard.`;
  }

  // ---- Section 04: CY 2026 Hospital IQR & Transitions Matrix ----------------------------------------
  function renderIqrMatrix() {
    const yr = Number(STATE.year);
    const ids = ["CMS506", "CMS871", "PC-07", "HEDIS-MRP"];
    const ms = ids.map(measureById);
    const wrap = document.getElementById("iqrMatrixWrap");

    const rowsHtml = [
      { id: "ALL", name: "System total (7 campuses)", city: "Massachusetts", isTotal: true },
      ...D.campuses,
    ].map((c) => {
      const cells = ms.map((m) => {
        const s = seriesOf(c.id, m.id, yr);
        const ok = meetsP75(m, s.r3);
        const cls = s.r3 == null ? "similar" : (ok ? "better" : "worse");
        let gapLbl = "—";
        if (s.r3 != null) {
          const diff = m.direction === "higher" ? s.r3 - m.p75 : m.p75 - s.r3;
          gapLbl = ok ? `Meets (${diff >= 0 ? "+" : ""}${diff.toFixed(1)})` : `${Math.abs(diff).toFixed(1)} pp ${m.direction === "lower" ? "over" : "short"}`;
        }
        return `<td class="r tnum">
          <span class="pill ${cls}" title="Denom: ${fmtNum(s.d)} | Claims: ${fmtPct(s.r1)} | Target: ${m.direction === "lower" ? "≤" : "≥"}${m.p75}%">${fmtPct(s.r3)}</span>
          <div class="loc">${esc(gapLbl)} · n=${fmtNum(s.d)}</div>
        </td>`;
      }).join("");
      const activeRow = STATE.campus === c.id ? ' style="background:var(--accent-soft)"' : "";
      return `<tr${activeRow} data-ask-kind="hospital" data-ask-id="${esc(c.id)}" data-ask-title="${esc(c.name)} (${yr} IQR safety)">
        <td><div class="nm">${esc(c.name)}</div><div class="loc">${esc(c.city)}</div></td>
        ${cells}
      </tr>`;
    }).join("");

    wrap.innerHTML = `<table class="ex-table" style="min-width:720px">
      <thead><tr>
        <th>Hospital campus (${yr})</th>
        ${ms.map((m) => `<th class="r">${esc(m.id)} · ${esc(m.short)}<div class="loc">${m.direction === "lower" ? "Lower better · ≤" : "Higher better · ≥"}${m.p75}%</div></th>`).join("")}
      </tr></thead>
      <tbody>${rowsHtml}</tbody>
    </table>`;

    document.getElementById("fig4Note").innerHTML =
      `CMS CY 2026 Hospital IQR requires reporting eight inpatient eCQMs including <b>CMS506</b> (Safe Use of Opioids), <b>CMS871</b> (Severe Hyperglycemia), and <b>PC-07</b> (Severe Obstetric Complications). <b>HEDIS-MRP</b> tracks 30-day post-discharge medication reconciliation across the same inpatient cohort.`;
  }

  // ---- Section 05: Health Equity & MassHealth AQEIP Stratification (Direct Group Labels) ------------
  function renderEquity() {
    const camp = STATE.campus;
    const yr = ["2024", "2025", "2026"].includes(STATE.year) ? STATE.year : "2025";
    const box = document.getElementById("chartEquity");
    box.innerHTML = "";
    document.getElementById("fig5Title").textContent = `Race & Ethnicity disparity spreads — ${campusLabel(camp)} (${yr})`;

    const eqMeasures = ["CMS125", "CMS347", "CMS165", "CMS130", "CMS2", "HEDIS-MRP"];
    const groupColors = {
      "White (Non-Hispanic)": css("--good"),
      "Black": css("--bad"),
      "Hispanic or Latino": css("--fig"),
      "Asian": css("--olive"),
    };
    const shortGrp = {
      "White (Non-Hispanic)": "White",
      "Black": "Black",
      "Hispanic or Latino": "Hispanic",
      "Asian": "Asian",
    };

    const rows = eqMeasures.map((mid) => {
      const m = measureById(mid);
      const raw = (D.equity[camp]?.[yr]?.[mid] || []).filter((g) => g.d >= 10 && groupColors[g.group]);
      const sorted = [...raw].sort((a, b) => a.r - b.r);
      const rates = sorted.map((g) => g.r).filter((v) => v != null);
      const spread = rates.length >= 2 ? d3.max(rates) - d3.min(rates) : 0;
      return { m, groups: sorted, loGrp: sorted[0], hiGrp: sorted[sorted.length - 1], lo: d3.min(rates), hi: d3.max(rates), spread };
    }).sort((a, b) => b.spread - a.spread);

    const w = Math.max(580, box.clientWidth || 760);
    const rowH = 58;
    const pad = { t: 24, r: 104, b: 28, l: 242 };
    const h = pad.t + rows.length * rowH + pad.b;

    const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h);
    const x = d3.scaleLinear().domain([45, 95]).range([pad.l, w - pad.r]);
    const y = d3.scaleBand().domain(rows.map((r) => r.m.id)).range([pad.t, h - pad.b]).padding(0.18);

    [50, 60, 70, 80, 90].forEach((t) => {
      svg.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", pad.t).attr("y2", h - pad.b)
        .attr("stroke", css("--grid")).attr("stroke-width", 1);
      svg.append("text").attr("x", x(t)).attr("y", h - 8).attr("text-anchor", "middle")
        .attr("fill", css("--faint")).attr("font-size", 11).text(`${t}%`);
    });
    svg.append("text").attr("x", pad.l).attr("y", 12).attr("fill", css("--muted")).attr("font-size", 10.5)
      .text("Lowest group → Highest group (vertical tick = CMS p75 target)");
    svg.append("text").attr("x", w - pad.r + 12).attr("y", 12).attr("fill", css("--muted")).attr("font-size", 10.5).attr("font-weight", 500)
      .text("Spread");

    rows.forEach((r) => {
      const cy = y(r.m.id) + y.bandwidth() / 2 + 2;
      const g = svg.append("g");
      g.append("text").attr("x", pad.l - 12).attr("y", cy + 1).attr("text-anchor", "end")
        .attr("fill", css("--text")).attr("font-size", 12.5).attr("font-weight", 500).text(`${r.m.id} · ${r.m.short}`);
      g.append("text").attr("x", pad.l - 12).attr("y", cy + 14).attr("text-anchor", "end")
        .attr("fill", css("--muted")).attr("font-size", 10.5).text(`CMS p75: ${r.m.p75}%`);

      // CMS p75 vertical tick on the row
      const p75x = x(Math.max(45, Math.min(95, r.m.p75)));
      svg.append("line").attr("x1", p75x).attr("x2", p75x).attr("y1", cy - 11).attr("y2", cy + 11)
        .attr("stroke", css("--text-2")).attr("stroke-opacity", 0.5).attr("stroke-dasharray", "2,2").attr("stroke-width", 1.3);

      if (r.lo != null && r.hi != null) {
        const xLo = x(Math.max(45, Math.min(95, r.lo)));
        const xHi = x(Math.max(45, Math.min(95, r.hi)));
        g.append("line").attr("x1", xLo).attr("x2", xHi).attr("y1", cy).attr("y2", cy)
          .attr("stroke", css("--border-strong")).attr("stroke-width", 3.5);

        r.groups.forEach((grp) => {
          const cx = x(Math.max(45, Math.min(95, grp.r)));
          g.append("circle")
            .attr("cx", cx).attr("cy", cy).attr("r", 6.2)
            .attr("fill", groupColors[grp.group]).attr("stroke", css("--bg")).attr("stroke-width", 1.6)
            .style("cursor", "pointer")
            .on("mousemove", (ev) => showTip(ev, `
              <div class="tt-title">${esc(r.m.id)} · ${esc(grp.group)}</div>
              <div class="tt-sub">${yr} · ${esc(campusLabel(camp))}</div>
              <table>
                <tr><td>Full dQM rate</td><td>${fmtPct(grp.r)}</td></tr>
                <tr><td>Numerator / Denom</td><td>${fmtNum(grp.n)} / ${fmtNum(grp.d)}</td></tr>
                <tr><td>Measure spread</td><td>${r.spread.toFixed(1)} pp</td></tr>
              </table>`))
            .on("mouseleave", hideTip);
        });

        // Direct labels for lowest & highest groups so disparities read instantly without hovering
        if (r.loGrp && r.hiGrp && r.groups.length >= 2) {
          g.append("text").attr("x", xLo).attr("y", cy - 11).attr("text-anchor", "end")
            .attr("fill", groupColors[r.loGrp.group]).attr("font-size", 10.5).attr("font-weight", 600)
            .text(`${shortGrp[r.loGrp.group]} ${r.loGrp.r.toFixed(1)}%`);
          g.append("text").attr("x", xHi).attr("y", cy - 11).attr("text-anchor", "start")
            .attr("fill", groupColors[r.hiGrp.group]).attr("font-size", 10.5).attr("font-weight", 600)
            .text(`${shortGrp[r.hiGrp.group]} ${r.hiGrp.r.toFixed(1)}%`);
        }

        g.append("text").attr("x", w - pad.r + 12).attr("y", cy + 4)
          .attr("fill", r.spread >= 10 ? css("--bad") : css("--text-2"))
          .attr("font-size", 12).attr("font-weight", r.spread >= 10 ? 700 : 500)
          .text(r.groups.length >= 2 ? `${r.spread.toFixed(1)} pp gap` : "Small n");
      } else {
        g.append("text").attr("x", pad.l + 10).attr("y", cy + 4).attr("fill", css("--faint")).attr("font-size", 12)
          .text("Fewer than two groups with n ≥ 10 at this campus — select All campuses for full equity stratification.");
      }
    });

    const widest = rows[0];
    document.getElementById("fig5Note").innerHTML = widest && widest.spread > 0
      ? `Widest <b>${yr}</b> disparity in current filter: <b>${esc(widest.m.id)} (${esc(widest.m.name)})</b> at <b>${widest.spread.toFixed(1)} percentage points</b> (${esc(shortGrp[widest.loGrp.group])} ${widest.loGrp.r.toFixed(1)}% vs. ${esc(shortGrp[widest.hiGrp.group])} ${widest.hiGrp.r.toFixed(1)}%).`
      : `Select <b>All 7 MA campuses</b> to compare system-wide race and ethnicity cohorts with sufficient denominator sizes (n ≥ 10).`;
  }

  // ---- Section 06: FHIR / CQL Inspector & Data Readiness --------------------------------------------
  function renderCqlAndReadiness() {
    const m = measureById(STATE.cqlMeasure);
    const camp = STATE.campus;
    const yr = Number(STATE.year);
    const s = seriesOf(camp, m.id, yr);

    document.getElementById("cqlTitle").textContent = `${m.id} · ${m.name}`;
    document.getElementById("cqlSub").textContent = `${m.fhir_profile} · ${m.summary}`;

    const maxV = Math.max(1, s.ip);
    const openGaps = m.direction === "higher" ? Math.max(0, s.d - s.n3) : s.n3;
    const funnelItems = [
      ["Initial Population", s.ip, css("--text-2")],
      ["Denominator (net excl.)", s.d, css("--text")],
      ["Tier 1 · Claims only", s.n1, css("--neutral")],
      ["Tier 2 · + EHR & Labs", s.n2, css("--text-2")],
      ["Tier 3 · Full dQM (+NLP)", s.n3, m.direction === "higher" ? css("--good") : css("--bad")],
      [m.direction === "higher" ? "Open Care Gaps" : "Safety / Harm Events", openGaps, css("--bad")],
    ];

    document.getElementById("cqlFunnel").innerHTML = funnelItems.map(([lbl, n, col]) => {
      const pct = s.d > 0 ? ` · ${(100 * n / s.d).toFixed(1)}%` : "";
      return `
      <div class="funnel-row">
        <span class="funnel-lbl">${lbl}</span>
        <div class="funnel-bar"><i style="width:${Math.max(2, (100 * n / maxV)).toFixed(1)}%;background:${col}"></i></div>
        <span class="funnel-num">${fmtNum(n)}<span class="loc">${lbl.startsWith("Initial") ? "" : pct}</span></span>
      </div>`;
    }).join("");

    const codeBox = document.getElementById("cqlCode");
    if (STATE.specView === "cql") {
      codeBox.textContent = m.cql.trim();
    } else {
      const report = {
        resourceType: "MeasureReport",
        id: `dqm-${m.id.toLowerCase()}-${yr}-${camp === "ALL" ? "system" : "campus"}`,
        status: yr === D.prospective_year ? "pending" : "complete",
        type: "summary",
        measure: `http://ecqi.healthit.gov/ecqms/Measure/${m.id}FHIR|1.0.0`,
        subject: { display: campusLabel(camp) },
        date: `${D.generated_at.replace(" ", "T")}:00Z`,
        period: { start: `${yr}-01-01`, end: yr === D.prospective_year ? "2026-09-28" : `${yr}-12-31` },
        improvementNotation: { coding: [{ code: m.direction === "higher" ? "increase" : "decrease" }] },
        group: [{
          population: [
            { code: { text: "initial-population" }, count: s.ip },
            { code: { text: "denominator-exclusion" }, count: s.ex },
            { code: { text: "denominator" }, count: s.d },
            { code: { text: "numerator" }, count: s.n3 },
          ],
          measureScore: { value: s.r3 != null ? Number((s.r3 / 100).toFixed(4)) : null },
        }],
      };
      codeBox.textContent = JSON.stringify(report, null, 2);
    }

    // Data Readiness table + dynamic gate summary
    const passedGates = D.readiness.filter((r) => r.status === "pass").length;
    const warnNames = D.readiness.filter((r) => r.status !== "pass").map((r) => `${r.check} (${r.pct.toFixed(1)}%)`).join("; ");
    const rSub = document.getElementById("readinessSub");
    if (rSub) {
      rSub.textContent = warnNames
        ? `${passedGates} of ${D.readiness.length} validation gates pass; warnings: ${warnNames}.`
        : `All ${D.readiness.length} validation gates pass across conformance, completeness, and plausibility.`;
    }
    const rWrap = document.getElementById("readinessTableWrap");
    rWrap.innerHTML = `<table class="ex-table" style="min-width:460px">
      <thead><tr>
        <th>Validation gate</th>
        <th class="r">Passed</th>
        <th class="r">Rate</th>
        <th class="c">Status</th>
      </tr></thead>
      <tbody>
        ${D.readiness.map((r) => `
          <tr>
            <td><div class="nm">${esc(r.check)}</div><div class="loc">${esc(r.category)} · ${esc(r.domain)}</div></td>
            <td class="r tnum">${fmtNum(r.passed)} <span class="loc">/ ${fmtNum(r.total)}</span></td>
            <td class="r tnum"><b>${r.pct.toFixed(1)}%</b><div class="loc">Gate ≥${r.threshold}%</div></td>
            <td class="c"><span class="pill ${r.status === "pass" ? "better" : "worse"}">${r.status === "pass" ? "Pass" : "Warn"}</span></td>
          </tr>`).join("")}
      </tbody>
    </table>`;
  }

  // ---- Section 07: Prospective 2026 YTD Care-Gap Worklist -------------------------------------------
  function renderWorklist() {
    const camp = STATE.campus;
    const q = STATE.gapSearch;
    const mf = STATE.gapMeasure;
    const nlpOnly = STATE.gapNlpOnly;
    const pageSize = 12;

    const filtered = D.worklist.filter((p) => {
      if (camp !== "ALL" && p.campus !== camp) return false;
      if (mf !== "ALL" && !p.gaps.some((g) => g.measure_id === mf)) return false;
      if (nlpOnly && p.nlp_hits === 0) return false;
      if (q) {
        const hay = `${p.name} ${p.mrn} ${p.pcp} ${p.campus_short} ${p.equity} ${p.gaps.map((g) => g.measure_id).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
    const page = Math.min(STATE.gapPage, pages - 1);
    const slice = filtered.slice(page * pageSize, (page + 1) * pageSize);

    document.getElementById("gapCount").textContent = `${fmtNum(filtered.length)} priority patients shown`;
    document.getElementById("gapPageInfo").textContent = `Page ${page + 1} of ${pages}`;
    document.getElementById("gapPrev").disabled = page <= 0;
    document.getElementById("gapNext").disabled = page >= pages - 1;

    const tbody = document.getElementById("gapTbody");
    if (!slice.length) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:30px">No matching 2026 YTD open care-gap patients for this filter.</td></tr>`;
      return;
    }

    tbody.innerHTML = slice.map((p) => {
      const open = STATE.gapOpenPat === p.pat_id;
      const pills = p.gaps.map((g) => {
        const suffix = g.events > 1 ? ` ×${g.events}` : "";
        return `<span class="pill ${g.nlp_candidate ? "better" : "worse"}" style="margin:1px 3px 1px 0" title="${esc(g.reason)}">${esc(g.measure_id)}${suffix}</span>`;
      }).join("");
      let html = `
        <tr class="clickable" data-pat-row="${esc(p.pat_id)}" data-ask-kind="patient" data-ask-id="${esc(p.mrn)}" data-ask-title="${esc(p.name)} (MRN ${esc(p.mrn)})">
          <td><div class="nm">${esc(p.name)}</div><div class="loc mono">MRN ${esc(p.mrn)}</div></td>
          <td><div>${esc(p.campus_short)}</div><div class="loc">${esc(p.pcp)}</div></td>
          <td><div>${p.age}y · ${esc(p.sex)}</div><div class="loc">${esc(p.equity)}</div></td>
          <td class="c tnum"><b>${p.gaps.length}</b></td>
          <td>${pills}</td>
          <td class="c">${p.nlp_hits > 0 ? `<span class="pill better">${p.nlp_hits} note${p.nlp_hits > 1 ? "s" : ""}</span>` : `<span class="loc">—</span>`}</td>
        </tr>`;
      if (open) {
        html += `<tr class="ex-detail"><td colspan="6">
          <div class="pat-drawer">
            <div class="pat-drawer-head">
              <div><b>${esc(p.name)}</b> <span class="loc mono">MRN ${esc(p.mrn)} · ${esc(p.campus_short)} · PCP: ${esc(p.pcp)}</span></div>
              <button type="button" class="btn btn-ink" data-ask-patient="${esc(p.mrn)}">Ask Copilot about this patient</button>
            </div>
            <ul class="pat-gap-list">
              ${p.gaps.map((g) => `
                <li>
                  <span class="mono"><b>${esc(g.measure_id)}</b></span>
                  <div>
                    <div><b>${esc(g.reason)}</b></div>
                    <div class="loc">Latest record (${esc(g.last_date)}): ${esc(g.evidence)}</div>
                  </div>
                  <span>${g.nlp_candidate ? `<span class="pill better">Uncoded note / PDF candidate</span>` : `<span class="pill tag">Outreach needed</span>`}</span>
                </li>`).join("")}
            </ul>
          </div>
        </td></tr>`;
      }
      return html;
    }).join("");

    tbody.querySelectorAll("tr[data-pat-row]").forEach((tr) => {
      tr.addEventListener("click", () => {
        const pid = tr.dataset.patRow;
        setState({ gapOpenPat: STATE.gapOpenPat === pid ? null : pid });
      });
    });
    tbody.querySelectorAll("button[data-ask-patient]").forEach((btn) => {
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const mrn = btn.dataset.askPatient;
        const p = D.worklist.find((x) => x.mrn === mrn);
        if (window.DQM_CHAT && p) {
          window.DQM_CHAT.openWithContext({
            kind: "patient",
            title: `${p.name} (MRN ${p.mrn})`,
            sub: `${p.age}y ${p.sex} · ${p.equity} · ${p.campus_short} · ${p.gaps.length} open 2026 gaps`,
            context: `Patient ${p.name} (MRN ${p.mrn}), ${p.age}y ${p.sex}, ${p.equity}, campus ${p.campus_short}, PCP ${p.pcp}. Open 2026 measures: ${p.gaps.map((g) => `${g.measure_id} (${g.reason}; evidence: ${g.evidence})`).join("; ")}.`,
            prompt: `Summarize the open 2026 digital quality care gaps for patient ${p.name} (MRN ${p.mrn}) and recommend which gaps can be closed via NLP chart review versus clinical outreach.`,
          });
        }
      });
    });
  }

  // ---- Section 08: Measure Directory & Crosswalk ----------------------------------------------------
  function renderDirectory() {
    const camp = STATE.campus;
    const yr = Number(STATE.year);
    const q = STATE.dirSearch;
    const dom = STATE.dirDomain;

    const list = D.measures.filter((m) => {
      if (dom !== "ALL" && m.domain !== dom) return false;
      if (q) {
        const hay = `${m.id} ${m.hedis} ${m.name} ${m.domain} ${m.setting} ${m.programs.join(" ")} ${m.source_mode}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    document.getElementById("dirCount").textContent = `${list.length} of ${D.measures.length} measures (${yr})`;
    document.getElementById("dirTbody").innerHTML = list.map((m) => {
      const s = seriesOf(camp, m.id, yr);
      const lift = liftPp(m, s, 1);
      const ok = meetsP75(m, s.r3);
      return `<tr data-ask-kind="measure" data-ask-id="${esc(m.id)}" data-ask-title="${esc(m.id)} · ${esc(m.name)}">
        <td><div class="nm">${esc(m.name)}</div><div class="loc mono">${esc(m.id)} · HEDIS ${esc(m.hedis)} · ${esc(m.domain)}</div></td>
        <td><div class="loc">${m.programs.map(esc).join(" · ")}</div></td>
        <td class="r tnum">${fmtNum(s.d)}</td>
        <td class="r tnum">${fmtPct(s.r1)}</td>
        <td class="r tnum"><span class="pill ${ok === true ? "better" : ok === false ? "worse" : "similar"}">${fmtPct(s.r3)}</span></td>
        <td class="r tnum" style="color:var(--good);font-weight:500">+${lift.toFixed(1)} pp</td>
        <td class="r tnum">${m.direction === "lower" ? "≤" : "≥"}${m.p75.toFixed(1)}%</td>
        <td><span class="pill tag">${esc(m.source_mode)}</span></td>
      </tr>`;
    }).join("");
  }

  function renderAll() {
    if (STATE.view !== "measures") return;
    renderHeroAndKpis();
    renderTrends();
    renderLift();
    renderBench();
    renderIqrMatrix();
    renderEquity();
    renderCqlAndReadiness();
    renderWorklist();
    renderDirectory();
  }

  window.addEventListener("DOMContentLoaded", () => {
    initControls();
    onStateChange(renderAll);
    renderAll();
    // Re-draw D3 charts smoothly when Quick Chat opens/closes or viewport resizes
    if (window.ResizeObserver) {
      let timer = null;
      const ro = new ResizeObserver(() => {
        clearTimeout(timer);
        timer = setTimeout(() => {
          if (STATE.view === "measures") {
            renderLift();
            renderBench();
            renderEquity();
          }
        }, 120);
      });
      const main = document.getElementById("view-measures");
      if (main) ro.observe(main);
    }
  });
})();
