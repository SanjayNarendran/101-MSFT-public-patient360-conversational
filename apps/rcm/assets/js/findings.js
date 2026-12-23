/* Findings: computed at build time, ordered for the selected role and numbered under a few work-area headings. Each is
   a row that opens on click with its chart, and can be asked about in Copilot or followed to its section. The data
   still tags the forecasts with the pillar Intelligence; they show on Insights. */
(function () {
  "use strict";
  const R = () => window.RCM;
  // work areas, matched on the finding's section and id
  const GROUPS = [
    { name: "Denials and patient access", re: /warning|denial|prevent|access|auth|eligib/i },
    { name: "Coding and billing", re: /backlog|integrity|midcycle|coding|dnfb|charge|cdi/i },
    { name: "Cash and receivables", re: /underpay|cash|revenue|benchmark|propensity|payer|patient|ar-/i },
  ];
  const groupOf = (f) => { const g = GROUPS.find((x) => x.re.test(`${f.section || ""} ${f.id}`)); return g ? g.name : "Other findings"; };
  // what the amount on the row is: the metric that carries the same dollar figure, if there is one
  function impactLabel(f) {
    if (f.impact_label) return f.impact_label;
    const u = R().usd(f.impact), m = (f.metrics || []).find((q) => String(q.value) === u);
    return m ? String(m.label).charAt(0).toLowerCase() + String(m.label).slice(1) : "at stake";
  }

  const TAB = { Insights: "Insights", Intelligence: "Insights", Operations: "Operational Intelligence" };
  const tab = (f) => TAB[f.pillar] || f.pillar;
  function ordered(pillar, role) {
    const all = R().DATA.findings || [];
    const pillars = Array.isArray(pillar) ? pillar : [pillar];
    const score = (f) => (f.roles.includes(role) ? 100 : 0) + (pillars.includes(f.pillar) ? 50 : 0) + f.severity * 10 + Math.min(9, Math.log10(1 + (f.impact || 0)));
    return all.filter((f) => pillars.includes(f.pillar) || f.roles.includes(role)).sort((a, b) => score(b) - score(a));
  }

  function askCtx(f) {
    return {
      kind: `Finding · ${tab(f)}`, title: f.title, sub: f.owner ? `Owner: ${f.owner}` : "",
      context: `Finding (${tab(f)}): ${f.title}. ${f.body} Next step: ${f.action}. Data as of ${R().DATA.meta.as_of}.`,
      prompts: [f.ask, `What would it be worth to act on this now: "${f.action}"?`, `Which accounts or claims make up this finding?`].filter(Boolean),
    };
  }

  function card(f, open, n) {
    const e = R().esc;
    return `<article class="finding${open ? " open" : ""}" id="finding-${e(f.id)}" data-fid="${e(f.id)}">
      <button type="button" class="fd-row" aria-expanded="${open}">
        <span class="fd-num">${n}</span>
        <span class="fd-title">${e(f.title)}</span>
        <span class="fd-meta">${f.impact ? `<b>${R().usd(f.impact)}</b><span>${e(impactLabel(f))}</span>` : ""}</span>
        <svg class="fd-chev" width="12" height="12" viewBox="0 0 12 12"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>
      </button>
      <div class="fd-body"><div><div class="fd-grid">
        <div class="fd-text">
          <p>${e(f.body)}</p>
          <dl class="fd-metrics">${(f.metrics || []).map((m) => `<div><dt>${e(m.label)}</dt><dd>${e(m.value)}</dd></div>`).join("")}</dl>
          <p class="fd-next"><span class="fd-k">Next step</span><span class="fd-v">${e(f.action)}</span></p>
          <p class="fd-owner"><span class="fd-k">Owner</span><span class="fd-v">${e(f.owner)}</span></p>
          <div class="fd-actions">
            <button type="button" class="btn btn-ink" data-fd-ask>${R().ic("ask")}<span>Ask Copilot about this</span></button>
            ${f.section ? `<a class="btn" href="#${e(f.section)}">${R().ic("go")}<span>${e((R().section(f.section) || {}).name || "Open the section")}</span></a>` : ""}
            ${f.explore ? `<button type="button" class="btn" data-fd-explore>${R().ic("explore")}<span>Explore the rows</span></button>` : ""}
          </div>
        </div>
        <div class="fd-viz">
          <div class="fd-viz-title">${e((f.visual && f.visual.title) || "")}</div>
          <div class="chart" data-fd-chart></div>
        </div>
      </div></div></div>
    </article>`;
  }

  function drawChart(art, f) {
    const host = art.querySelector("[data-fd-chart]");
    if (host && f.visual && !host.dataset.drawn) {
      host.dataset.drawn = "1";
      window.RCMCharts.render(host, Object.assign({ height: 220 }, f.visual));
    }
  }

  function render(el, pillar, opts = {}) {
    if (!el) return;
    const role = R().STATE.role;
    const list = ordered(pillar, role).slice(0, opts.limit || 5);
    // a link to one finding always finds it listed, even when the role's top five leave it out
    HOSTS.set(el.id, { pillar, opts });
    let hash = location.hash || "";
    try { hash = decodeURIComponent(hash); } catch (e) { /* keep the raw hash */ }
    const pillars = Array.isArray(pillar) ? pillar : [pillar], want = /^#finding-(.+)$/.exec(hash);
    if (want && !list.some((f) => f.id === want[1])) {
      const f = (R().DATA.findings || []).find((x) => x.id === want[1] && pillars.includes(x.pillar));
      if (f) list.push(f);
    }
    const roleWho = (R().ROLES.find((r) => r.id === role) || {}).who || "this role";
    const groups = [];
    list.forEach((f) => { const name = groupOf(f); let G = groups.find((x) => x.name === name); if (!G) groups.push((G = { name, items: [] })); G.items.push(f); });
    let n = 0;
    el.innerHTML = `<div class="fd-head"><h3>${list.length} ${list.length === 1 ? "finding" : "findings"} for ${R().esc(roleWho)}</h3><p>Found in the data on ${R().date(R().DATA.meta.as_of)}. Select one for its chart and next step, or right-click it to ask Copilot.</p></div>
      <div class="fd-list">${groups.map((G) => `<section class="fd-group"><h3 class="fd-group-h">${R().esc(G.name)}</h3>${G.items.map((f) => card(f, !!want && f.id === want[1], ++n)).join("")}</section>`).join("")}</div>`;
    el.querySelectorAll(".finding").forEach((art) => {
      const f = list.find((x) => x.id === art.dataset.fid);
      R().bindAsk(art, askCtx(f));
      if (f.explore) {
        art.__explore = Object.assign({ title: f.title }, f.explore);
        const xb = art.querySelector("[data-fd-explore]");
        if (xb) xb.addEventListener("click", (ev) => { ev.stopPropagation(); if (window.RCMExplore) window.RCMExplore.open(art.__explore); else location.hash = "#explore"; });
      }
      if (art.classList.contains("open")) drawChart(art, f);
      art.querySelector(".fd-row").addEventListener("click", () => {
        const open = !art.classList.contains("open");
        art.classList.toggle("open", open);
        art.querySelector(".fd-row").setAttribute("aria-expanded", String(open));
        if (open) requestAnimationFrame(() => drawChart(art, f));
      });
      art.querySelector("[data-fd-ask]").addEventListener("click", () => {
        if (window.RCM_CHAT) window.RCM_CHAT.openWithContext({ ...askCtx(f), prompt: f.ask, finding: f.id });
      });
    });
  }

  // The list a link to a finding expects to find it in: drawn again with the finding added when it isn't there yet
  const HOSTS = new Map();
  function ensure(fid) {
    if (document.getElementById(`finding-${fid}`)) return true;
    const f = (R().DATA.findings || []).find((x) => x.id === fid);
    if (!f) return false;
    for (const [hid, h] of HOSTS) {
      const el = document.getElementById(hid), pillars = Array.isArray(h.pillar) ? h.pillar : [h.pillar];
      if (el && pillars.includes(f.pillar)) { render(el, h.pillar, h.opts); return !!document.getElementById(`finding-${fid}`); }
    }
    return false;
  }

  window.RCMFindings = { render, ordered, askCtx, tab, ensure };
})();
