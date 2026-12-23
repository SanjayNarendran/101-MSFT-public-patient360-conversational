/* Ask your data tab, Role-based sample questions, Quick chat side panel, Right-click Ask Copilot popup,
   Saved chats sidebar, and inline Rayfin-styled D3 figure renderer. */
(function () {
  "use strict";
  const { DATA: D, STATE, css, esc, fmtNum, fmtPct, campusLabel, measureById, showView } = window.DQM;

  // Six leadership roles with sample questions for the synthetic health system.
  const ROLES = [
    {
      id: "cqo",
      label: "Chief Quality Officer",
      questions: [
        "Which digital quality measures trailed the CMS 75th-percentile benchmark in 2025, and how far are they from target?",
        "How many total care gaps did multi-source EHR + NLP extraction close beyond claims alone in 2025, ranked by measure?",
        "Compare our seven Massachusetts campuses on Blood Pressure Control (CMS165) and Colorectal Cancer Screening (CMS130) in 2025.",
        "How have CMS165, CMS122, CMS130, and HEDIS-MRP trended from 2019 through 2025?",
        "If we close 25 open gaps before year-end, which single measure moves us closest to clearing another CMS 75th-percentile gate?",
      ],
    },
    {
      id: "equity",
      label: "Health Equity & AQEIP",
      questions: [
        "Which priority measures show the widest racial and ethnic disparity spreads in 2025 under MassHealth AQEIP stratification?",
        "Break down Breast Cancer Screening (CMS125) and Statin Therapy (CMS347) by race and ethnicity in 2025 with denominator counts.",
        "Where do Black and Hispanic patients have the highest concentration of open 2026 YTD care gaps across our seven campuses?",
        "How is our MassHealth AQEIP Domain 1 demographic and social-needs data completeness performing, and what gate is currently warning?",
        "Compare hypertension control (CMS165) across racial and ethnic groups at Contoso Medical Center vs. Contoso Western and South Coast.",
      ],
    },
    {
      id: "inpatient",
      label: "Inpatient Safety (CY 2026 IQR)",
      questions: [
        "How do our seven hospitals perform on the three CY 2026 mandatory Hospital IQR eCQMs (CMS506, CMS871, and PC-07)?",
        "How does concurrent opioid prescribing (CMS506) vary by campus, and how has it trended since 2019?",
        "Explain the gap between structured order rates and full discharge-note NLP rates on 30-day Medication Reconciliation (HEDIS-MRP).",
        "How many false numerator hits on CMS506 and CMS871 were eliminated by automated exclusion checks from clinical notes?",
        "Show the 2026 YTD open safety and post-discharge reconciliation flags across Contoso Medical Center and Contoso Central.",
      ],
    },
    {
      id: "pophealth",
      label: "Population Health & Care Gaps",
      questions: [
        "List the top 10 synthetic patients with the most open 2026 YTD care gaps and highlight which ones already have an NLP-reviewable note on file.",
        "How many 2026 YTD care gaps across the system can potentially be closed by automated clinical note or PDF NLP review without scheduling a visit?",
        "Break down open 2026 YTD gaps by hospital campus and measure so our care-management team can assign outreach.",
        "Which primary care providers have the largest open 2026 YTD hypertension (CMS165) and colorectal screening (CMS130) queues?",
        "Show open 2026 YTD diabetes poor-control (CMS122) patients and explain what evidence is missing for each.",
      ],
    },
    {
      id: "informatics",
      label: "Clinical Informatics (FHIR / OMOP)",
      questions: [
        "Summarize our NCQA Data Aggregator Validation (DAV) and Silver OMOP terminology conformance scores across SNOMED, LOINC, RxNorm, and CPT.",
        "Which clinical measures rely on unstructured notes, scanned PDFs, or outside ECDS feeds for the largest rate improvement over claims?",
        "Walk through the population funnel and exclusions for Colorectal Cancer Screening (CMS130) in 2025.",
        "Which base Clarity EHR tables vs. isolated DQM supplemental evaluations power each of the twelve measures?",
        "How many clinical document facts exist for blood pressure, HbA1c, and statins across our unstructured notes?",
      ],
    },
    {
      id: "plan",
      label: "Health Plan (HEDIS ECDS)",
      questions: [
        "Compare Claims-only vs. EHR vs. full ECDS digital scoring across HEDIS COL-E, BCS-E, SPC-E, and DSF-E in 2025.",
        "How many manual nurse chart chases were avoided in 2025 by moving from claims-only reporting to digital multi-source measurement?",
        "Which HEDIS measures clear the national 75th percentile today, and where does outside imaging capture make the difference?",
        "Show 2019–2025 performance on Kidney Health Evaluation in Diabetes (HEDIS-KED) and Diabetes Glycemic Status >9% (CMS122).",
        "Which campuses are dragging down system-wide Medicare Advantage Star performance on Post-Discharge Medication Reconciliation (HEDIS-MRP)?",
      ],
    },
  ];

  const CHAT_STATE = {
    online: false,
    me: null,
    models: [],
    model: null,
    effort: "high",
    role: ROLES[0].id,
    // Separate live conversations for Ask tab and Quick chat panel
    ask: { id: null, serverChatId: null, sessionId: null, turns: [], busy: false },
    panel: { id: null, serverChatId: null, sessionId: null, turns: [], busy: false, context: null },
    history: [],
  };

  // ---- Simple safe Markdown renderer ----------------------------------------------------------------
  function renderMd(md) {
    if (!md) return "";
    const lines = String(md).replace(/\r/g, "").split("\n");
    let out = "", inUl = false, inOl = false, inCode = false, inTable = false, tableRows = [];

    function flushLists() {
      if (inUl) { out += "</ul>"; inUl = false; }
      if (inOl) { out += "</ol>"; inOl = false; }
    }
    function flushTable() {
      if (!inTable) return;
      inTable = false;
      if (tableRows.length >= 2) {
        const head = tableRows[0];
        const body = tableRows.slice(2);
        out += `<table><thead><tr>${head.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>` +
          body.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("") + `</tbody></table>`;
      }
      tableRows = [];
    }
    function inline(s) {
      return esc(s)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
        .replace(/\*([^*]+)\*/g, "<i>$1</i>");
    }

    for (const raw of lines) {
      if (raw.trim().startsWith("```")) {
        flushLists(); flushTable();
        if (!inCode) { inCode = true; out += "<pre><code>"; }
        else { inCode = false; out += "</code></pre>"; }
        continue;
      }
      if (inCode) { out += esc(raw) + "\n"; continue; }
      if (/^\|.+\|$/.test(raw.trim())) {
        flushLists();
        inTable = true;
        tableRows.push(raw.trim().slice(1, -1).split("|").map((c) => c.trim()));
        continue;
      }
      flushTable();
      if (!raw.trim()) { flushLists(); continue; }
      const hm = raw.match(/^#{1,4}\s+(.+)$/);
      if (hm) { flushLists(); out += `<h4>${inline(hm[1])}</h4>`; continue; }
      const ulm = raw.match(/^\s*[-*]\s+(.+)$/);
      if (ulm) { if (inOl) { out += "</ol>"; inOl = false; } if (!inUl) { out += "<ul>"; inUl = true; } out += `<li>${inline(ulm[1])}</li>`; continue; }
      const olm = raw.match(/^\s*\d+\.\s+(.+)$/);
      if (olm) { if (inUl) { out += "</ul>"; inUl = false; } if (!inOl) { out += "<ol>"; inOl = true; } out += `<li>${inline(olm[1])}</li>`; continue; }
      flushLists();
      out += `<p>${inline(raw)}</p>`;
    }
    flushLists(); flushTable();
    if (inCode) out += "</code></pre>";
    return out;
  }

  // ---- Inline Rayfin-styled D3 Figure Renderer inside Copilot Answers -------------------------------
  function renderInlineFigure(container, fig) {
    const wrap = document.createElement("div");
    wrap.className = "ans-fig";
    wrap.innerHTML = `<h4>${esc(fig.title || "Figure")}</h4>${fig.subtitle ? `<p class="sub">${esc(fig.subtitle)}</p>` : ""}<div class="chart"></div>`;
    container.appendChild(wrap);
    const box = wrap.querySelector(".chart");
    const rows = Array.isArray(fig.rows) ? fig.rows : [];
    if (!rows.length) { box.innerHTML = `<p class="loc">No data rows returned.</p>`; return; }

    const keys = Object.keys(rows[0]);
    const lf = fig.label_field || keys[0];
    const vf = fig.value_field || keys.find((k) => k !== lf && typeof rows[0][k] === "number") || keys[1];
    const unit = fig.unit ?? "%";
    const fmt = (v) => v == null ? "—" : (unit === "%" ? `${Number(v).toFixed(1)}%` : `${Number(v).toLocaleString("en-US")}${unit ? " " + unit : ""}`);

    if (fig.kind === "table") {
      box.innerHTML = `<div class="table-wrap"><table class="ex-table" style="min-width:340px">
        <thead><tr>${keys.map((k) => `<th>${esc(k)}</th>`).join("")}</tr></thead>
        <tbody>${rows.map((r) => `<tr>${keys.map((k) => `<td class="tnum">${esc(r[k])}</td>`).join("")}</tr>`).join("")}</tbody>
      </table></div>`;
      return;
    }

    const w = Math.max(340, container.clientWidth || 540);
    if (fig.kind === "line") {
      const h = 190, pad = { t: 18, r: 22, b: 28, l: 42 };
      const pts = rows.map((r) => ({ x: Number(r[lf]), y: Number(r[vf]), b: fig.from_field ? Number(r[fig.from_field]) : null })).filter((d) => !isNaN(d.x) && !isNaN(d.y));
      if (pts.length < 2) return;
      const ys = pts.flatMap((d) => [d.y, d.b]).filter((v) => v != null && !isNaN(v));
      if (fig.ref_line != null) ys.push(Number(fig.ref_line));
      const x = d3.scaleLinear().domain(d3.extent(pts, (d) => d.x)).range([pad.l, w - pad.r]);
      const y = d3.scaleLinear().domain([Math.max(0, d3.min(ys) - 6), d3.max(ys) + 6]).nice().range([h - pad.b, pad.t]);
      const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h);
      y.ticks(4).forEach((t) => {
        svg.append("line").attr("x1", pad.l).attr("x2", w - pad.r).attr("y1", y(t)).attr("y2", y(t)).attr("stroke", css("--grid"));
        svg.append("text").attr("x", pad.l - 6).attr("y", y(t) + 3).attr("text-anchor", "end").attr("fill", css("--faint")).attr("font-size", 10.5).text(unit === "%" ? `${t}%` : t);
      });
      pts.forEach((d) => {
        svg.append("text").attr("x", x(d.x)).attr("y", h - 8).attr("text-anchor", "middle").attr("fill", css("--faint")).attr("font-size", 10.5).text(d.x);
      });
      if (fig.ref_line != null) {
        svg.append("line").attr("x1", pad.l).attr("x2", w - pad.r).attr("y1", y(fig.ref_line)).attr("y2", y(fig.ref_line))
          .attr("stroke", css("--border-strong")).attr("stroke-dasharray", "3,2");
        if (fig.ref_label) {
          svg.append("text").attr("x", w - pad.r).attr("y", y(fig.ref_line) - 5).attr("text-anchor", "end").attr("fill", css("--muted")).attr("font-size", 10.5).text(fig.ref_label);
        }
      }
      if (pts.some((d) => d.b != null)) {
        const lb = d3.line().x((d) => x(d.x)).y((d) => y(d.b)).curve(d3.curveMonotoneX);
        svg.append("path").datum(pts.filter((d) => d.b != null)).attr("fill", "none").attr("stroke", css("--neutral")).attr("stroke-dasharray", "3,2").attr("stroke-width", 1.5).attr("d", lb);
      }
      const line = d3.line().x((d) => x(d.x)).y((d) => y(d.y)).curve(d3.curveMonotoneX);
      svg.append("path").datum(pts).attr("fill", "none").attr("stroke", css("--good")).attr("stroke-width", 2.2).attr("d", line);
      pts.forEach((d) => {
        svg.append("circle").attr("cx", x(d.x)).attr("cy", y(d.y)).attr("r", 3.5).attr("fill", css("--good"));
      });
      return;
    }

    // Horizontal bar or dumbbell
    const rowH = 30, pad = { t: 18, r: 74, b: 24, l: Math.min(185, Math.max(120, w * 0.34)) };
    const h = pad.t + rows.length * rowH + pad.b;
    const ff = fig.from_field || keys[1];
    const tf = fig.to_field || vf;
    const nums = rows.flatMap((r) => fig.kind === "dumbbell" ? [Number(r[ff]), Number(r[tf])] : [Number(r[vf])]).filter((v) => !isNaN(v));
    if (fig.ref_line != null) nums.push(Number(fig.ref_line));
    const maxX = d3.max(nums) || 100;
    const x = d3.scaleLinear().domain([0, unit === "%" ? Math.min(100, Math.max(maxX * 1.1, 20)) : maxX * 1.12]).nice().range([pad.l, w - pad.r]);
    const y = d3.scaleBand().domain(rows.map((r) => String(r[lf]))).range([pad.t, h - pad.b]).padding(0.28);

    const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${w} ${h}`).attr("width", "100%").attr("height", h);
    x.ticks(4).forEach((t) => {
      svg.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", pad.t).attr("y2", h - pad.b).attr("stroke", css("--grid"));
      svg.append("text").attr("x", x(t)).attr("y", h - 6).attr("text-anchor", "middle").attr("fill", css("--faint")).attr("font-size", 10.5).text(unit === "%" ? `${t}%` : fmtNum(t));
    });
    if (fig.ref_line != null) {
      svg.append("line").attr("x1", x(fig.ref_line)).attr("x2", x(fig.ref_line)).attr("y1", pad.t - 4).attr("y2", h - pad.b)
        .attr("stroke", css("--text-2")).attr("stroke-dasharray", "3,2").attr("stroke-width", 1.3);
      if (fig.ref_label) {
        svg.append("text").attr("x", x(fig.ref_line)).attr("y", pad.t - 7).attr("text-anchor", "middle").attr("fill", css("--text-2")).attr("font-size", 10).text(fig.ref_label);
      }
    }

    rows.forEach((r) => {
      const lbl = String(r[lf]);
      const cy = y(lbl) + y.bandwidth() / 2;
      svg.append("text").attr("x", pad.l - 8).attr("y", cy + 4).attr("text-anchor", "end").attr("fill", css("--text")).attr("font-size", 11.5)
        .text(lbl.length > 26 ? lbl.slice(0, 25) + "…" : lbl);

      if (fig.kind === "dumbbell") {
        const a = Number(r[ff]), b = Number(r[tf]);
        svg.append("line").attr("x1", x(a)).attr("x2", x(b)).attr("y1", cy).attr("y2", cy).attr("stroke", css("--good")).attr("stroke-width", 3);
        svg.append("circle").attr("cx", x(a)).attr("cy", cy).attr("r", 4).attr("fill", css("--bg")).attr("stroke", css("--neutral")).attr("stroke-width", 1.8);
        svg.append("circle").attr("cx", x(b)).attr("cy", cy).attr("r", 4.8).attr("fill", css("--good"));
        svg.append("text").attr("x", w - pad.r + 8).attr("y", cy + 4).attr("fill", css("--good")).attr("font-size", 11.5).attr("font-weight", 600).text(fmt(b));
      } else {
        const v = Number(r[vf]);
        let col = css("--good");
        if (fig.ref_line != null) {
          const ok = fig.direction === "lower" ? v <= fig.ref_line : v >= fig.ref_line;
          col = ok ? css("--good") : css("--bad");
        }
        svg.append("rect").attr("x", x(0)).attr("y", y(lbl)).attr("width", Math.max(2, x(v) - x(0))).attr("height", y.bandwidth()).attr("fill", col).attr("rx", 2);
        svg.append("text").attr("x", x(v) + 6).attr("y", cy + 4).attr("fill", css("--text-2")).attr("font-size", 11.5).attr("font-weight", 500).text(fmt(v));
      }
    });
  }

  // ---- Role Tabs & Sample Questions -----------------------------------------------------------------
  function renderRolesAndSamples() {
    const rolesEl = document.getElementById("askRoles");
    const samplesEl = document.getElementById("askSamples");
    const labelEl = document.getElementById("askStartLabel");
    if (!rolesEl || !samplesEl) return;

    rolesEl.innerHTML = ROLES.map((r) =>
      `<button type="button" class="ask-role${r.id === CHAT_STATE.role ? " on" : ""}" role="tab" aria-selected="${r.id === CHAT_STATE.role}" data-role="${r.id}">${esc(r.label)}</button>`
    ).join("");
    rolesEl.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        CHAT_STATE.role = b.dataset.role;
        renderRolesAndSamples();
      });
    });

    const cur = ROLES.find((r) => r.id === CHAT_STATE.role) || ROLES[0];
    labelEl.textContent = `Sample questions for ${cur.label}`;
    samplesEl.innerHTML = cur.questions.map((q) => `
      <button type="button" class="q-chip" data-sample-q="${esc(q)}">
        <span>${esc(q)}</span>
        <span class="q-chip-go" aria-hidden="true">→</span>
      </button>`).join("");
    samplesEl.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => sendQuestion("ask", b.dataset.sampleQ));
    });
  }

  // ---- Transport: local server vs. Fabric RayfinBridge + Azure Container App relay ------------------
  const IS_FABRIC = Boolean(window.RayfinBridge);
  const LS_KEY = "dqm-fabric-chats-v1";
  let ticketCache = null; // { ticket, expiresAt, chatUrl, user }

  async function ensureTicket(force = false) {
    if (!IS_FABRIC) return null;
    const now = Math.floor(Date.now() / 1000);
    if (!force && ticketCache && ticketCache.expiresAt - 120 > now) return ticketCache;
    const raw = await window.RayfinBridge.call("chatTicket");
    const parsed = typeof raw === "string" ? JSON.parse(raw) : raw;
    if (!parsed || !parsed.ticket || !parsed.chatUrl) {
      throw new Error((parsed && parsed.error) || "Could not obtain chat ticket from Fabric.");
    }
    ticketCache = { ...parsed, chatUrl: String(parsed.chatUrl).replace(/\/$/, "") };
    return ticketCache;
  }

  async function apiFetch(path, opts = {}) {
    if (!IS_FABRIC) return fetch(path, opts);
    const tk = await ensureTicket();
    const headers = { ...(opts.headers || {}), "X-Chat-Ticket": tk.ticket };
    let res = await fetch(`${tk.chatUrl}${path}`, { ...opts, headers });
    if (res.status === 401) {
      const clone = await res.clone().json().catch(() => ({}));
      if (clone.code === "ticket") {
        const fresh = await ensureTicket(true);
        res = await fetch(`${fresh.chatUrl}${path}`, { ...opts, headers: { ...(opts.headers || {}), "X-Chat-Ticket": fresh.ticket } });
      }
    }
    return res;
  }

  function lsRead() {
    try { return JSON.parse(localStorage.getItem(LS_KEY) || "{}"); } catch { return {}; }
  }
  function lsWrite(map) {
    try { localStorage.setItem(LS_KEY, JSON.stringify(map)); } catch {}
  }

  // Listen for GitHub OAuth popup completion in Fabric relay mode
  window.addEventListener("message", (ev) => {
    if (ev.data && ev.data.type === "dqm-github" && ev.data.ok) {
      loadServerState();
    }
  });

  // ---- Account & Model Controls ---------------------------------------------------------------------
  async function loadServerState() {
    CHAT_STATE.needFabricSignIn = false;
    CHAT_STATE.initError = "";

    if (IS_FABRIC) {
      const signedIn = await window.RayfinBridge.ready;
      if (!signedIn) {
        CHAT_STATE.online = false;
        CHAT_STATE.needFabricSignIn = true;
        document.getElementById("askOfflineBanner").hidden = true;
        renderAccountUI();
        return;
      }
      try {
        await ensureTicket();
        const h = await fetch(`${ticketCache.chatUrl}/api/health`);
        if (!h.ok) throw new Error("relay unhealthy");
        CHAT_STATE.online = true;
        document.getElementById("askOfflineBanner").hidden = true;
      } catch (e) {
        CHAT_STATE.online = false;
        CHAT_STATE.initError = e.message || "Could not reach the Copilot relay.";
        document.getElementById("askOfflineBanner").hidden = false;
        renderAccountUI();
        return;
      }
    } else {
      try {
        if (location.protocol === "file:") throw new Error("offline");
        const h = await fetch("/api/health");
        if (!h.ok || (await h.json()).chat === false) throw new Error("offline");
        CHAT_STATE.online = true;
        document.getElementById("askOfflineBanner").hidden = true;
      } catch {
        CHAT_STATE.online = false;
        document.getElementById("askOfflineBanner").hidden = false;
        renderAccountUI();
        return;
      }
    }

    const meRes = await apiFetch("/api/me");
    CHAT_STATE.me = meRes.ok ? await meRes.json() : null;
    if (CHAT_STATE.me?.github) {
      const mRes = await apiFetch("/api/models");
      if (mRes.ok) {
        const md = await mRes.json();
        CHAT_STATE.models = md.models || [];
        CHAT_STATE.model = CHAT_STATE.model || md.default;
        CHAT_STATE.effort = CHAT_STATE.effort || md.default_effort || "high";
      }
    }
    renderAccountUI();
    renderModelControls();
    await refreshHistory();
  }

  function renderAccountUI() {
    const askAcc = document.getElementById("askAccount");
    const askGate = document.getElementById("askGate");
    const scMeta = document.getElementById("scMeta");
    const composer = document.getElementById("askComposer");

    if (CHAT_STATE.needFabricSignIn) {
      const gateHtml = `
        <div><b>Sign in with your Microsoft Fabric account</b></div>
        <div class="chat-accounts"><button type="button" class="btn btn-ink" data-fabric-signin>Sign in with Fabric</button></div>`;
      askAcc.innerHTML = `<span class="chat-who">Fabric sign-in required</span>`;
      askGate.innerHTML = gateHtml;
      askGate.hidden = false;
      scMeta.innerHTML = gateHtml;
      composer.hidden = true;
      document.querySelectorAll("[data-fabric-signin]").forEach((b) => b.addEventListener("click", async () => {
        try {
          await window.RayfinBridge.signIn();
          await loadServerState();
        } catch (e) {
          alert(e.message || String(e));
        }
      }));
      return;
    }

    if (!CHAT_STATE.online) {
      const inFabric = IS_FABRIC || /\.fabricapps\.net$/i.test(location.hostname);
      const banner = document.getElementById("askOfflineBanner");
      if (banner && inFabric) {
        banner.innerHTML = CHAT_STATE.initError
          ? `<b>Copilot relay unavailable:</b> ${esc(CHAT_STATE.initError)} See <code>apps/rcm/FABRIC_DEPLOY.md</code>.`
          : `<b>Copilot relay not connected.</b> The dashboard still works. See <code>apps/rcm/FABRIC_DEPLOY.md</code> to attach the shared relay.`;
      }
      askAcc.innerHTML = `<span class="chat-who">${inFabric ? "Relay starting…" : "Offline (static mode)"}</span>`;
      scMeta.innerHTML = inFabric
        ? `<span>Copilot relay unavailable — reload shortly</span>`
        : `<span>Start <code>apps/dqm/copilot/server.py</code> for live Copilot</span>`;
      askGate.hidden = true;
      composer.hidden = false;
      return;
    }

    const gh = CHAT_STATE.me?.github;
    const accs = CHAT_STATE.me?.accounts || [];
    if (gh) {
      const html = `<span class="chat-who">Copilot as <span class="chat-who-v">${esc(gh.login)}</span> <button type="button" class="chat-link" data-signout>${IS_FABRIC ? "Sign out" : "Switch"}</button></span>`;
      askAcc.innerHTML = html;
      scMeta.innerHTML = html;
      askGate.hidden = true;
      composer.hidden = false;
      document.querySelectorAll("[data-signout]").forEach((b) => b.addEventListener("click", async () => {
        await apiFetch("/api/signout", { method: "POST" });
        CHAT_STATE.me.github = null;
        renderAccountUI();
      }));
    } else if (IS_FABRIC) {
      askAcc.innerHTML = `<span class="chat-who">Sign in with GitHub to use Copilot</span>`;
      const gateHtml = `
        <div><b>Sign in with your GitHub account</b> <span class="loc">(questions run on your own Copilot plan)</span></div>
        <div class="chat-accounts"><button type="button" class="btn btn-ink" data-gh-oauth>Sign in with GitHub</button></div>`;
      askGate.innerHTML = gateHtml;
      askGate.hidden = false;
      scMeta.innerHTML = gateHtml;
      composer.hidden = true;
      document.querySelectorAll("[data-gh-oauth]").forEach((b) => b.addEventListener("click", async () => {
        try {
          const tk = await ensureTicket(true);
          const url = `${tk.chatUrl}/auth/github/start?ticket=${encodeURIComponent(tk.ticket)}&origin=${encodeURIComponent(window.location.origin)}`;
          const pop = window.open(url, "dqm-github-auth", "width=540,height=680,menubar=no,toolbar=no");
          if (!pop) alert("Allow popups for this Fabric app to sign in with GitHub.");
        } catch (e) {
          alert(e.message || String(e));
        }
      }));
    } else {
      askAcc.innerHTML = `<span class="chat-who">Sign in to GitHub Copilot</span>`;
      const buttons = accs.map((a) =>
        `<button type="button" class="btn" data-pick-acc="${esc(a.id)}">${esc(a.login)} <span class="loc">(${esc(a.source)})</span></button>`
      ).join("");
      const gateHtml = `
        <div><b>Choose a GitHub Copilot sign-in on this machine</b></div>
        <div class="chat-accounts">${buttons || `<span class="loc">Run <code>copilot login</code> or <code>gh auth login</code>, or paste a token below.</span>`}</div>`;
      askGate.innerHTML = gateHtml;
      askGate.hidden = false;
      scMeta.innerHTML = gateHtml;
      composer.hidden = true;
      document.querySelectorAll("[data-pick-acc]").forEach((b) => b.addEventListener("click", async () => {
        await apiFetch("/api/signin", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: b.dataset.pickAcc }) });
        await loadServerState();
      }));
    }
  }

  function renderModelControls() {
    if (!CHAT_STATE.models.length) return;
    const curM = CHAT_STATE.models.find((m) => m.id === CHAT_STATE.model) || CHAT_STATE.models[0];
    CHAT_STATE.model = curM.id;
    const efforts = curM.efforts?.length ? curM.efforts : [];
    const html = `
      <label class="chat-pick">Model
        <select data-model-pick>
          ${CHAT_STATE.models.map((m) => `<option value="${esc(m.id)}"${m.id === curM.id ? " selected" : ""}>${esc(m.name || m.id)}</option>`).join("")}
        </select>
      </label>
      ${efforts.length ? `<label class="chat-pick">Thinking
        <select data-effort-pick>
          ${efforts.map((e) => `<option value="${esc(e)}"${e === CHAT_STATE.effort ? " selected" : ""}>${esc(e)}</option>`).join("")}
        </select>
      </label>` : ""}`;
    ["askModels", "scModels"].forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.innerHTML = html;
      el.querySelector("[data-model-pick]")?.addEventListener("change", (e) => {
        CHAT_STATE.model = e.target.value;
        renderModelControls();
      });
      el.querySelector("[data-effort-pick]")?.addEventListener("change", (e) => {
        CHAT_STATE.effort = e.target.value;
      });
    });
  }

  // ---- Saved Chats Sidebar --------------------------------------------------------------------------
  async function refreshHistory() {
    if (IS_FABRIC) {
      const map = lsRead();
      CHAT_STATE.history = Object.values(map)
        .sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0))
        .map((c) => ({ id: c.id, folder: c.folder, title: c.title, session_id: c.session_id, updated_at: c.updated_at, turn_count: (c.turns || []).length }));
      renderHistoryTree();
      return;
    }
    if (!CHAT_STATE.online) return;
    const res = await apiFetch("/api/history");
    if (!res.ok) return;
    const data = await res.json();
    CHAT_STATE.history = data.chats || [];
    renderHistoryTree();
  }

  function renderHistoryTree() {
    const tree = document.getElementById("hsTree");
    if (!tree) return;
    const q = (document.getElementById("hsSearch")?.value || "").trim().toLowerCase();
    const list = CHAT_STATE.history.filter((c) => !q || c.title.toLowerCase().includes(q));
    if (!list.length) {
      tree.innerHTML = `<div class="hs-empty">No saved chats yet. Pick a sample question or ask your own.</div>`;
      return;
    }
    const groups = { Default: [], "Quick chats": [] };
    list.forEach((c) => (groups[c.folder] || (groups[c.folder] = [])).push(c));
    tree.innerHTML = Object.entries(groups).filter(([, arr]) => arr.length).map(([folder, arr]) => `
      <div class="hs-group-title"><span>${esc(folder)}</span><span>${arr.length}</span></div>
      ${arr.map((c) => `
        <div class="hs-row${CHAT_STATE.ask.id === c.id ? " on" : ""}" data-open-chat="${esc(c.id)}">
          <span class="hs-title" title="${esc(c.title)}">${esc(c.title)}</span>
          <button type="button" class="hs-del" data-del-chat="${esc(c.id)}" title="Delete chat" aria-label="Delete">×</button>
        </div>`).join("")}`).join("");

    tree.querySelectorAll("[data-open-chat]").forEach((row) => {
      row.addEventListener("click", () => openSavedChat(row.dataset.openChat));
    });
    tree.querySelectorAll("[data-del-chat]").forEach((btn) => {
      btn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        const cid = btn.dataset.delChat;
        if (IS_FABRIC) {
          const map = lsRead();
          delete map[cid];
          lsWrite(map);
        } else {
          await apiFetch(`/api/history/chats/${cid}`, { method: "DELETE" });
        }
        if (CHAT_STATE.ask.id === cid) resetChat("ask");
        await refreshHistory();
      });
    });
  }

  async function openSavedChat(chatId) {
    let data = null;
    if (IS_FABRIC) {
      data = lsRead()[chatId] || null;
    } else {
      const res = await apiFetch(`/api/history/chats/${chatId}`);
      if (res.ok) data = await res.json();
    }
    if (!data) return;
    CHAT_STATE.ask = { id: data.id, serverChatId: null, sessionId: data.session_id, turns: data.turns || [], busy: false };
    document.getElementById("askStart").classList.add("is-closed");
    const log = document.getElementById("askLog");
    log.innerHTML = "";
    CHAT_STATE.ask.turns.forEach((t) => renderCompletedTurn(log, t));
    renderHistoryTree();
  }

  function resetChat(surface) {
    if (surface === "ask") {
      CHAT_STATE.ask = { id: null, serverChatId: null, sessionId: null, turns: [], busy: false };
      document.getElementById("askLog").innerHTML = "";
      document.getElementById("askStart").classList.remove("is-closed");
      renderHistoryTree();
    } else {
      CHAT_STATE.panel = { id: null, serverChatId: null, sessionId: null, turns: [], busy: false, context: null };
      document.getElementById("scLog").innerHTML = "";
      document.getElementById("scCtx").hidden = true;
      renderPanelDefaultSuggestions();
    }
  }

  // ---- Turn Rendering & Streaming -------------------------------------------------------------------
  function createTurnDom(logEl, question, contextTitle) {
    const el = document.createElement("div");
    el.className = "turn";
    el.innerHTML = `
      <div class="turn-msg">
        <p class="turn-q">${esc(question)}</p>
        ${contextTitle ? `<p class="turn-ctx">Context: ${esc(contextTitle)}</p>` : ""}
      </div>
      <div class="ans">
        <div class="ans-head">
          <span class="ans-by">Copilot</span>
          <span class="ans-model"></span>
          <button type="button" class="ans-steps-toggle" aria-expanded="false" hidden>
            <span data-steps-lbl>Steps</span>
            <svg width="11" height="11" viewBox="0 0 12 12"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>
          </button>
        </div>
        <ul class="ans-trace" hidden></ul>
        <div class="ans-figs"></div>
        <div class="ans-text md"></div>
        <div class="ans-status"><span class="ans-dot"></span><span data-status-txt>Querying DQM database…</span></div>
      </div>`;
    logEl.appendChild(el);
    const toggle = el.querySelector(".ans-steps-toggle");
    const trace = el.querySelector(".ans-trace");
    toggle.addEventListener("click", () => {
      const open = trace.hidden;
      trace.hidden = !open;
      toggle.setAttribute("aria-expanded", String(open));
    });
    return el;
  }

  function addTraceStep(turnEl, step) {
    const trace = turnEl.querySelector(".ans-trace");
    const toggle = turnEl.querySelector(".ans-steps-toggle");
    toggle.hidden = false;
    const li = document.createElement("li");
    li.className = `tr-item${step.running ? " is-running" : ""}${step.ok === false ? " fail" : ""}`;
    li.dataset.stepId = step.id || "";
    li.innerHTML = `
      <button type="button" class="tr-row" aria-expanded="false">
        <span class="tr-dot"></span>
        <span class="tr-l">${esc(step.name)}</span>
        <span class="tr-t">${esc(step.label || "")}</span>
      </button>
      <div class="tr-body" hidden>
        ${step.args ? `<pre class="tr-pre">${esc(step.args)}</pre>` : ""}
        <div data-res-wrap>${step.result ? `<pre class="tr-pre" style="margin-top:6px">${esc(step.result)}</pre>` : ""}</div>
      </div>`;
    const row = li.querySelector(".tr-row");
    const body = li.querySelector(".tr-body");
    row.addEventListener("click", () => {
      const open = body.hidden;
      body.hidden = !open;
      row.setAttribute("aria-expanded", String(open));
    });
    trace.appendChild(li);
    const cnt = trace.children.length;
    turnEl.querySelector("[data-steps-lbl]").textContent = `${cnt} step${cnt === 1 ? "" : "s"}`;
    return li;
  }

  function renderCompletedTurn(logEl, turn) {
    const el = createTurnDom(logEl, turn.question, turn.context);
    el.querySelector(".ans-status").remove();
    if (turn.model) el.querySelector(".ans-model").textContent = turn.model;
    (turn.steps || []).forEach((s) => addTraceStep(el, s));
    const figsEl = el.querySelector(".ans-figs");
    (turn.figures || []).forEach((f) => renderInlineFigure(figsEl, f));
    el.querySelector(".ans-text").innerHTML = renderMd(turn.answer_md);
  }

  async function sendQuestion(surface, question, explicitCtx) {
    const q = (question || "").trim();
    if (!q) return;
    const st = CHAT_STATE[surface];
    if (st.busy) return;

    if (!CHAT_STATE.online) {
      showView("ask");
      document.getElementById("askOfflineBanner").hidden = false;
      return;
    }
    if (!CHAT_STATE.me?.github) {
      if (surface === "panel") openSidePanel();
      return;
    }

    if (surface === "ask") {
      document.getElementById("askStart").classList.add("is-closed");
    } else {
      document.getElementById("scSuggestions").innerHTML = "";
    }

    const logEl = document.getElementById(surface === "ask" ? "askLog" : "scLog");
    const sendBtn = document.getElementById(surface === "ask" ? "askSendBtn" : "scSendBtn");
    const ctxObj = explicitCtx || (surface === "panel" ? st.context : null);
    const onScreen = `Current dashboard filters: Hospital=${campusLabel(STATE.campus)}, Period=${STATE.year}.`;
    const contextText = ctxObj ? `${ctxObj.context}\n${onScreen}` : onScreen;

    const turnEl = createTurnDom(logEl, q, ctxObj?.title || "");
    const statusEl = turnEl.querySelector(".ans-status");
    const statusTxt = turnEl.querySelector("[data-status-txt]");
    const textEl = turnEl.querySelector(".ans-text");
    const figsEl = turnEl.querySelector(".ans-figs");

    st.busy = true;
    sendBtn.textContent = "Stop";
    sendBtn.classList.add("is-stop");
    turnEl.scrollIntoView({ behavior: "smooth", block: "end" });

    const acc = { text: "", figures: [], steps: [] };
    const stepMap = new Map();

    // Build resume transcript if reopening a saved chat without an active server session
    let resume = null;
    if (!st.serverChatId && st.turns.length) {
      resume = {
        session_id: st.sessionId,
        transcript: st.turns.map((t) => `User: ${t.question}\nAssistant: ${t.answer_md}`).join("\n\n"),
      };
    }

    try {
      const resp = await apiFetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: q,
          surface,
          chat_id: st.serverChatId,
          model: CHAT_STATE.model,
          effort: CHAT_STATE.effort,
          context: contextText,
          resume,
        }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ error: resp.statusText }));
        throw new Error(err.error || "Request failed");
      }

      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let nl;
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).trim();
          buf = buf.slice(nl + 1);
          if (!line) continue;
          const ev = JSON.parse(line);
          if (ev.type === "chat") {
            st.serverChatId = ev.chat_id;
            st.sessionId = ev.session_id;
            turnEl.querySelector(".ans-model").textContent = ev.model || "";
          } else if (ev.type === "thinking" || ev.type === "reasoning") {
            statusTxt.textContent = "Analyzing quality data…";
          } else if (ev.type === "tool") {
            statusTxt.textContent = `Running ${ev.name}${ev.label ? ": " + ev.label : ""}…`;
            const s = { id: ev.id, name: ev.name, label: ev.label, args: ev.args, running: true };
            acc.steps.push(s);
            stepMap.set(ev.id, { s, li: addTraceStep(turnEl, s) });
          } else if (ev.type === "tool_done") {
            const rec = stepMap.get(ev.id);
            if (rec) {
              rec.s.running = false;
              rec.s.ok = ev.ok;
              rec.s.result = ev.result || ev.error || "";
              rec.li.classList.remove("is-running");
              if (!ev.ok) rec.li.classList.add("fail");
              const rw = rec.li.querySelector("[data-res-wrap]");
              if (rw && rec.s.result) rw.innerHTML = `<pre class="tr-pre" style="margin-top:6px">${esc(rec.s.result)}</pre>`;
            }
          } else if (ev.type === "figure") {
            acc.figures.push(ev.figure);
            renderInlineFigure(figsEl, ev.figure);
          } else if (ev.type === "delta") {
            acc.text += ev.text || "";
            textEl.innerHTML = renderMd(acc.text);
          } else if (ev.type === "message") {
            if (ev.text) {
              acc.text = ev.text;
              textEl.innerHTML = renderMd(acc.text);
            }
          } else if (ev.type === "error") {
            textEl.innerHTML += `<p class="ans-error">${esc(ev.text)}</p>`;
          }
        }
      }

      // Persist turn to local history (or browser localStorage in Fabric relay mode)
      if (!st.id) st.id = "chat-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 6);
      const turnRecord = {
        question: q, context: ctxObj?.title || "", answer_md: acc.text,
        figures: acc.figures, steps: acc.steps, model: CHAT_STATE.model,
      };
      st.turns.push(turnRecord);
      if (IS_FABRIC) {
        const map = lsRead();
        const existing = map[st.id] || { id: st.id, folder: surface === "panel" ? "Quick chats" : "Default", title: q.slice(0, 72), turns: [] };
        existing.session_id = st.sessionId;
        existing.updated_at = Date.now() / 1000;
        existing.turns = [...(existing.turns || []), turnRecord];
        map[st.id] = existing;
        lsWrite(map);
      } else {
        await apiFetch(`/api/history/chats/${st.id}/turns`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            folder: surface === "panel" ? "Quick chats" : "Default",
            title: q.slice(0, 72),
            session_id: st.sessionId,
            turn: turnRecord,
          }),
        });
      }
      await refreshHistory();
    } catch (e) {
      textEl.innerHTML = `<p class="ans-error">${esc(e.message || String(e))}</p>`;
    } finally {
      statusEl.remove();
      st.busy = false;
      sendBtn.textContent = "Ask";
      sendBtn.classList.remove("is-stop");
    }
  }

  // ---- Docked Quick Chat Panel + Right-Click Ask Copilot Popup --------------------------------------
  function openSidePanel() {
    const panel = document.getElementById("sideChat");
    const btn = document.getElementById("qcLaunch");
    panel.classList.add("is-open");
    document.documentElement.classList.add("has-dock");
    btn.setAttribute("aria-expanded", "true");
    if (!CHAT_STATE.panel.turns.length && !CHAT_STATE.panel.context) renderPanelDefaultSuggestions();
    setTimeout(() => document.getElementById("scInput")?.focus(), 200);
  }

  function closeSidePanel() {
    const panel = document.getElementById("sideChat");
    const btn = document.getElementById("qcLaunch");
    panel.classList.remove("is-open");
    document.documentElement.classList.remove("has-dock");
    btn.setAttribute("aria-expanded", "false");
  }

  function renderPanelDefaultSuggestions() {
    const box = document.getElementById("scSuggestions");
    if (!box) return;
    const qs = [
      `Summarize ${STATE.year} dQM performance for ${campusLabel(STATE.campus)}`,
      "Which measures trail CMS 75th percentile and why?",
      "Where does unstructured note NLP deliver the biggest care-gap lift?",
    ];
    box.innerHTML = `<div class="q-chips is-right">${qs.map((q) =>
      `<button type="button" class="q-chip" data-sc-q="${esc(q)}"><span>${esc(q)}</span><span class="q-chip-go">→</span></button>`
    ).join("")}</div>`;
    box.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => sendQuestion("panel", b.dataset.scQ)));
  }

  function openWithContext(ctx) {
    CHAT_STATE.panel.context = ctx;
    const ctxEl = document.getElementById("scCtx");
    ctxEl.hidden = false;
    ctxEl.innerHTML = `
      <div class="sc-ctx-eyebrow">${esc(ctx.kind || "Selected")}</div>
      <div class="sc-ctx-title">${esc(ctx.title)}</div>
      ${ctx.sub ? `<div class="sc-ctx-sub">${esc(ctx.sub)}</div>` : ""}`;
    openSidePanel();
    if (ctx.prompt) sendQuestion("panel", ctx.prompt, ctx);
  }

  function contextForElement(el) {
    const kind = el.dataset.askKind;
    const id = el.dataset.askId;
    const title = el.dataset.askTitle || id;
    const yr = STATE.year;
    if (kind === "measure" || (kind === "kpi" && measureById(id))) {
      const m = measureById(id);
      const s = D.series[STATE.campus]?.[m.id]?.[yr] || {};
      return {
        kind: `${m.id} · ${m.hedis}`,
        title: `${m.id} · ${m.name}`,
        sub: `${yr}: ${fmtPct(s.r3)} (Claims ${fmtPct(s.r1)} · CMS p75 ${m.direction === "lower" ? "≤" : "≥"}${m.p75}%)`,
        context: `Measure ${m.id} (${m.name}, HEDIS ${m.hedis}) in ${yr} for ${campusLabel(STATE.campus)}: Full dQM ${fmtPct(s.r3)}, EHR ${fmtPct(s.r2)}, Claims ${fmtPct(s.r1)}, Denominator ${s.d}, CMS p75 ${m.p75}%.`,
        prompts: [
          `Explain ${m.id} (${m.short}) performance in ${yr} and compare all seven campuses.`,
          `How much did EHR feeds and unstructured note NLP lift ${m.id} over claims alone?`,
          `Show the racial and ethnic equity breakdown for ${m.id} in ${yr}.`,
          `List open 2026 YTD care gaps for ${m.id} with NLP review candidates.`,
        ],
      };
    }
    if (kind === "patient") {
      const p = D.worklist.find((x) => x.mrn === id);
      return {
        kind: "2026 Open Care Gaps",
        title,
        sub: p ? `${p.age}y ${p.sex} · ${p.equity} · ${p.campus_short} · ${p.gaps.length} open gaps` : "",
        context: p ? `Synthetic patient ${p.name} (MRN ${p.mrn}), ${p.age}y ${p.sex}, ${p.equity}, ${p.campus_short}, PCP ${p.pcp}, open 2026 gaps: ${p.gaps.map((g) => g.measure_id).join(", ")}.` : title,
        prompts: [
          `Review all open 2026 quality gaps and clinical document facts for ${title}.`,
          `Which open gaps for ${title} can be resolved via NLP chart review vs. scheduling an outpatient visit?`,
        ],
      };
    }
    return {
      kind: kind || "Dashboard item",
      title,
      sub: `${campusLabel(STATE.campus)} · ${yr}`,
      context: `Dashboard element: ${title} (${campusLabel(STATE.campus)}, ${yr}).`,
      prompts: [
        `Explain ${title} and what is driving the numbers.`,
        `Which campuses and equity groups account for the largest gap here?`,
        `What concrete operational action should quality leadership take next?`,
      ],
    };
  }

  function initContextMenu() {
    const pop = document.getElementById("qcPop");
    const popCtx = document.getElementById("qcPopCtx");
    const popChips = document.getElementById("qcPopChips");
    const popInput = document.getElementById("qcPopInput");
    let currentCtx = null;
    let askedEl = null;

    function closePop() {
      pop.hidden = true;
      if (askedEl) { askedEl.classList.remove("is-asked"); askedEl = null; }
    }

    document.addEventListener("contextmenu", (ev) => {
      const target = ev.target.closest("[data-ask-kind]");
      if (!target) return;
      ev.preventDefault();
      if (askedEl) askedEl.classList.remove("is-asked");
      askedEl = target;
      askedEl.classList.add("is-asked");

      currentCtx = contextForElement(target);
      popCtx.innerHTML = `
        <div class="sc-ctx-eyebrow">${esc(currentCtx.kind)}</div>
        <div class="sc-ctx-title">${esc(currentCtx.title)}</div>
        <div class="sc-ctx-sub">${esc(currentCtx.sub)}</div>`;
      popChips.innerHTML = currentCtx.prompts.map((p) =>
        `<button type="button" class="q-chip" data-pop-q="${esc(p)}"><span>${esc(p)}</span><span class="q-chip-go">→</span></button>`
      ).join("");
      popChips.querySelectorAll("button").forEach((b) => {
        b.addEventListener("click", () => {
          const ctx = { ...currentCtx, prompt: b.dataset.popQ };
          closePop();
          openWithContext(ctx);
        });
      });

      pop.hidden = false;
      const pw = pop.offsetWidth || 380, ph = pop.offsetHeight || 280;
      const x = Math.min(window.innerWidth - pw - 12, Math.max(12, ev.clientX + 6));
      const y = Math.min(window.innerHeight - ph - 12, Math.max(12, ev.clientY + 6));
      pop.style.left = `${x}px`;
      pop.style.top = `${y}px`;
      popInput.value = "";
    });

    document.getElementById("qcPopClose").addEventListener("click", closePop);
    document.getElementById("qcPopSend").addEventListener("click", () => {
      const q = popInput.value.trim();
      if (!q || !currentCtx) return;
      const ctx = { ...currentCtx, prompt: q };
      closePop();
      openWithContext(ctx);
    });
    popInput.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); document.getElementById("qcPopSend").click(); }
      if (ev.key === "Escape") closePop();
    });
    document.addEventListener("click", (ev) => {
      if (!pop.hidden && !pop.contains(ev.target)) closePop();
    });
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && !pop.hidden) closePop(); });
  }

  function initWiring() {
    // Ask tab controls
    const askIn = document.getElementById("askInput");
    const askSend = document.getElementById("askSendBtn");
    askSend.addEventListener("click", async () => {
      if (CHAT_STATE.ask.busy && CHAT_STATE.ask.serverChatId) {
        await apiFetch("/api/stop", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ chat_id: CHAT_STATE.ask.serverChatId }) });
        return;
      }
      const q = askIn.value.trim();
      if (!q) return;
      askIn.value = "";
      sendQuestion("ask", q);
    });
    askIn.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); askSend.click(); }
    });

    // Quick chat controls
    const scIn = document.getElementById("scInput");
    const scSend = document.getElementById("scSendBtn");
    scSend.addEventListener("click", async () => {
      if (CHAT_STATE.panel.busy && CHAT_STATE.panel.serverChatId) {
        await apiFetch("/api/stop", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ chat_id: CHAT_STATE.panel.serverChatId }) });
        return;
      }
      const q = scIn.value.trim();
      if (!q) return;
      scIn.value = "";
      sendQuestion("panel", q);
    });
    scIn.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); scSend.click(); }
    });

    document.getElementById("qcLaunch").addEventListener("click", () => {
      const open = document.getElementById("sideChat").classList.contains("is-open");
      if (open) closeSidePanel(); else openSidePanel();
    });
    document.getElementById("scCloseBtn").addEventListener("click", closeSidePanel);
    document.getElementById("scNewBtn").addEventListener("click", () => resetChat("panel"));
    document.getElementById("scExpandBtn").addEventListener("click", () => {
      const pid = CHAT_STATE.panel.id;
      closeSidePanel();
      location.hash = "#ask";
      if (pid) openSavedChat(pid);
    });

    // Sidebar hide/show & new chat
    const shell = document.getElementById("askShell");
    document.getElementById("hsHideBtn").addEventListener("click", () => shell.classList.add("hs-hidden"));
    document.getElementById("hsShowBtn").addEventListener("click", () => shell.classList.remove("hs-hidden"));
    document.getElementById("hsNewBtn").addEventListener("click", () => resetChat("ask"));
    document.getElementById("hsRailNewBtn").addEventListener("click", () => resetChat("ask"));
    document.getElementById("hsSearch").addEventListener("input", renderHistoryTree);

    // Quick chat left-edge drag resizer
    const resizer = document.getElementById("scResize");
    let dragging = false;
    resizer.addEventListener("mousedown", (ev) => { ev.preventDefault(); dragging = true; document.documentElement.classList.add("dock-resizing"); });
    resizer.addEventListener("dblclick", () => document.documentElement.style.setProperty("--dock-w", "440px"));
    window.addEventListener("mousemove", (ev) => {
      if (!dragging) return;
      const w = Math.max(340, Math.min(720, window.innerWidth - ev.clientX));
      document.documentElement.style.setProperty("--dock-w", `${w}px`);
    });
    window.addEventListener("mouseup", () => {
      if (!dragging) return;
      dragging = false;
      document.documentElement.classList.remove("dock-resizing");
    });
  }

  window.DQM_CHAT = { openWithContext, openSidePanel, closeSidePanel };

  window.addEventListener("DOMContentLoaded", () => {
    renderRolesAndSamples();
    initWiring();
    initContextMenu();
    loadServerState();
  });
})();
