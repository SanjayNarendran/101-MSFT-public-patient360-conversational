/* Overview tab: hero facts, clickable section directory, and shared plain-English glossary drawers. */
(function () {
  "use strict";
  const { DATA: D, fmtNum, esc, renderGlossaryHtml } = window.DQM;

  function renderOverview() {
    const t = D.totals;
    const comp25 = D.composites.ALL["2025"];
    const facts = document.getElementById("ovFacts");
    if (facts) {
      facts.innerHTML = [
        ["Health system", `${esc(D.health_system)} <span class="note">(${t.hospitals} hospitals)</span>`],
        ["Active patients", `${fmtNum(t.active_2025)} <span class="note">seen in 2025 (${fmtNum(t.patients)} total synthetic records)</span>`],
        ["Quality measures", `${t.measures} <span class="note">illustrative eCQM and ECDS measures (${comp25.met_p75} met the demo p75 target)</span>`],
        ["Time window", `2019–2025 <span class="note">closed years + simulated 2026 year-to-date (YTD)</span>`],
        ["Clinical documents", `${fmtNum(t.documents)} <span class="note">doctor notes, reports &amp; ${fmtNum(t.scanned_pdfs)} scanned PDFs</span>`],
        ["Extra gaps closed", `+${fmtNum(t.gaps_closed_2025)} <span class="note">in 2025 beyond claims (${fmtNum(t.nlp_closed_2025)} via simulated NLP/ECDS)</span>`],
      ].map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("");
    }

    const secList = document.getElementById("ovSections");
    if (secList) {
      const chapters = Array.from(document.querySelectorAll("#qSections .chapter"));
      secList.innerHTML = chapters.map((ch) => `
        <li>
          <a class="ov-row" href="#${ch.id}">
            <span class="chapter-pill">${ch.dataset.num}</span>
            <span class="ov-row-name">${esc(ch.dataset.short)}</span>
            <span class="ov-row-about">${esc(ch.dataset.title)}</span>
          </a>
        </li>`).join("");
    }

    // Populate the closed-by-default plain-English glossary across Overview, Quality measures, and Insights
    const glossaryHtml = renderGlossaryHtml();
    ["ovGlossaryBody", "measGlossaryBody", "insGlossaryBody"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.innerHTML = glossaryHtml;
    });
  }

  window.addEventListener("DOMContentLoaded", renderOverview);
})();
