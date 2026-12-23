/* Insights and takeaways tab: sticky numbered TOC rail + eight executive findings with sparklines. */
(function () {
  "use strict";
  const { DATA: D, esc, css, drawSpark, bindInfoToggles } = window.DQM;

  function renderInsights() {
    const planEl = document.getElementById("insPlan");
    if (planEl && D.priority_actions?.length) {
      planEl.innerHTML = `
        <div class="ins-plan-head">
          <h2>Where the hospital should focus first</h2>
          <p>Four highest-leverage actions before CY 2026 closes — click any priority to jump to its full finding.</p>
        </div>
        <div class="table-wrap">
          <table class="ins-plan-table">
            <thead>
              <tr>
                <th style="width:48px">Rank</th>
                <th style="width:23%">Priority &amp; owner</th>
                <th style="width:28%">Exact focus in the data</th>
                <th style="width:28%">Immediate action to take</th>
                <th>Expected result</th>
              </tr>
            </thead>
            <tbody>
              ${D.priority_actions.map((p) => `
                <tr>
                  <td><span class="ins-plan-rank${p.rank === "P1" ? " p1" : ""}">${esc(p.rank)}</span></td>
                  <td>
                    <a class="ins-plan-link" href="#finding-${esc(p.finding)}">${esc(p.theme)}</a>
                    <div class="loc" style="margin-top:2px">Owner: ${esc(p.owner)}</div>
                  </td>
                  <td>${esc(p.focus)}</td>
                  <td><b>${esc(p.action)}</b></td>
                  <td>${esc(p.target)}</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>`;
    }

    const toc = document.getElementById("insToc");
    const list = document.getElementById("insFindings");
    if (!toc || !list) return;

    toc.innerHTML = D.insights.map((ins, i) => `
      <li>
        <a class="ins-toc-item${i === 0 ? " on" : ""}" href="#finding-${ins.num}" data-target="finding-${ins.num}">
          <span class="chapter-pill${i === 0 ? " on" : ""}">${ins.num}</span>
          <span class="ins-toc-name">${esc(ins.tag)}</span>
        </a>
      </li>`).join("");

    list.innerHTML = D.insights.map((ins) => {
      const first = ins.trend[0];
      const last = ins.trend[ins.trend.length - 1];
      const fmt = (v) => ins.trend_unit === "%" ? `${v.toFixed(1)}%` : Number(v).toLocaleString("en-US");
      const priCls = (ins.priority || "").startsWith("Urgent") ? " urgent"
        : ((ins.priority || "").startsWith("Quick win") || (ins.priority || "").startsWith("High ROI")) ? " quick" : "";
      const actionsHtml = (ins.actions || []).map((a) => `<li>${esc(a)}</li>`).join("");
      const moreHtml = (ins.plain_english || ins.provider_impact) ? `
            <div class="ins-more-wrap">
              <button type="button" class="info-toggle" data-info-toggle aria-expanded="false" aria-controls="more-finding-${ins.num}">
                <span>More info · Plain-English context &amp; why it matters to hospitals</span>
                <svg class="info-chev" width="12" height="12" viewBox="0 0 12 12"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>
              </button>
              <div class="info-drawer" id="more-finding-${ins.num}"><div>
                <div class="info-panel">
                  <div class="info-cols">
                    <div>
                      <span class="info-col-label">In plain English</span>
                      <p>${esc(ins.plain_english || "")}</p>
                    </div>
                    <div>
                      <span class="info-col-label">Why it matters for the hospital</span>
                      <p>${esc(ins.provider_impact || "")}</p>
                    </div>
                  </div>
                </div>
              </div></div>
            </div>` : "";
      return `
        <article class="ins-finding" id="finding-${ins.num}" data-ask-kind="insight" data-ask-id="${ins.num}" data-ask-title="${esc(ins.tag)}: ${esc(ins.metric)}">
          <div>
            <div class="ins-tag"><span class="ins-num">${ins.num}</span><span>${esc(ins.tag)}</span></div>
            ${ins.priority ? `<span class="ins-pri${priCls}">${esc(ins.priority)}</span>` : ""}
            <div class="ins-stat">
              <div class="ins-val num">${esc(ins.metric)}</div>
              <div class="ins-val-note">${esc(ins.metric_note)}</div>
            </div>
            <div class="ins-trend">
              <div class="ins-trend-label">${esc(ins.trend_label)}</div>
              <div class="ins-spark" id="ins-spark-${ins.num}"></div>
              <div class="ins-trend-meta">
                <span>${first.y}: ${fmt(first.v)}</span>
                <span>${last.y}: ${fmt(last.v)}</span>
              </div>
            </div>
          </div>
          <div class="ins-main">
            <h2>${esc(ins.title)}</h2>
            <p class="ins-text">${esc(ins.text)}</p>
            <div class="ins-takeaway">
              <div class="ins-takeaway-head">
                <span class="ins-takeaway-label">What the hospital needs to focus on &amp; do next</span>
                ${ins.owner ? `<span class="ins-owner">Owner: <b>${esc(ins.owner)}</b></span>` : ""}
              </div>
              ${ins.focus ? `<p class="ins-focus"><span class="ins-focus-k">Where to focus:</span> ${esc(ins.focus)}</p>` : ""}
              ${actionsHtml ? `<ol class="ins-actions">${actionsHtml}</ol>` : ""}
              ${ins.impact ? `<p class="ins-impact"><b>Expected impact:</b> ${esc(ins.impact)}</p>` : ""}
            </div>
            ${moreHtml}
          </div>
        </article>`;
    }).join("");

    bindInfoToggles(list);

    // Draw sparklines with markers (start/end years already printed below)
    D.insights.forEach((ins) => {
      const el = document.getElementById(`ins-spark-${ins.num}`);
      if (!el) return;
      const first = ins.trend[0].v, last = ins.trend[ins.trend.length - 1].v;
      const improved = ins.good_dir === "higher" ? last >= first : last <= first;
      drawSpark(el, ins.trend, { width: 210, height: 48, color: improved ? css("--good") : css("--bad"), unit: ins.trend_unit, showYears: false });
    });

    // Scroll spy for insights TOC
    window.addEventListener("scroll", () => {
      if (window.DQM.STATE.view !== "insights") return;
      let cur = `finding-${D.insights[0].num}`;
      for (const ins of D.insights) {
        const el = document.getElementById(`finding-${ins.num}`);
        if (el && el.getBoundingClientRect().top <= 160) cur = el.id;
      }
      toc.querySelectorAll(".ins-toc-item").forEach((a) => {
        const on = a.dataset.target === cur;
        a.classList.toggle("on", on);
        a.querySelector(".chapter-pill").classList.toggle("on", on);
      });
    }, { passive: true });
  }

  window.addEventListener("DOMContentLoaded", renderInsights);
  window.DQM.onStateChange(() => {
    // Re-color sparklines on theme toggle
    D.insights.forEach((ins) => {
      const el = document.getElementById(`ins-spark-${ins.num}`);
      if (!el) return;
      const first = ins.trend[0].v, last = ins.trend[ins.trend.length - 1].v;
      const improved = ins.good_dir === "higher" ? last >= first : last <= first;
      drawSpark(el, ins.trend, { width: 210, height: 48, color: improved ? css("--good") : css("--bad"), unit: ins.trend_unit, showYears: false });
    });
  });
})();
