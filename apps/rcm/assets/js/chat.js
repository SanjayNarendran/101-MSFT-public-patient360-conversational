/* Copilot chat for the revenue cycle app: Ask tab and Quick chat, saved chats, right-click Ask Copilot, local server or the
   Fabric relay, and visual-first answers drawn with the app's own charts, findings and account cards. */
(function () {
  "use strict";
  const { DATA: D, STATE, css, esc, showView } = window.RCM;

  // Six revenue cycle roles, each with sample questions written for that role
  const ROLES = [
    { id: "cfo", label: "Chief financial officer", questions: [
      "How does FYTD cash compare with net revenue, and what is the 13-week cash forecast?",
      "Which three issues cost us the most this fiscal year, and what is each worth if we fix it?",
      "Show the aged trial balance by financial class and days since service, and where the dollars over 90 days sit.",
      "How do our net days in AR, bad debt and charity compare with Massachusetts hospitals in the CMS cost report?",
      "If we cut the initial denial rate by two points, what happens to cash and AR days?",
    ]},
    { id: "vprc", label: "VP revenue cycle", questions: [
      "Which KPIs moved the most against the prior year, and which team owns each?",
      "What did the early warnings catch, and how many days earlier than a monthly report?",
      "Pivot this fiscal year's denied dollars by owning team and category, and show where preventable denials concentrate.",
      "Which work queues are growing faster than we clear them?",
      "Show the findings that matter most this week, with their dollar impact.",
    ]},
    { id: "access", label: "Patient access", questions: [
      "Which scheduled visits in the next week still have no approved authorization?",
      "What happened to night and weekend eligibility checks at Contoso Western, and what did it cost?",
      "Which payers and services drive our authorization denials this year?",
      "How often do we give estimates and collect at the point of service, by financial class?",
      "Which open registration errors will become denials if the claims drop today?",
    ]},
    { id: "him", label: "HIM, coding and CDI", questions: [
      "How fast is the inpatient coding backlog at Contoso Medical Center growing, and what do contract coders change?",
      "Where are we missing CC and MCC capture, and which indicators come up most?",
      "Which cardiology procedure pairs drive the coding denials since the April NCCI update?",
      "Which documented imaging studies at North Shore have no charge, and what are they worth?",
      "Which physicians enter professional charges the slowest?",
    ]},
    { id: "pfs", label: "Business office and denials", questions: [
      "What should my team work first today, and why are those items ranked at the top?",
      "Which open denials have appeal deadlines in the next 14 days?",
      "Which UHC Medicare Advantage level-of-care denials should go to peer-to-peer review first?",
      "Draft an appeal letter for the highest-value open medical necessity denial on an Epic patient.",
      "Break open denials down by payer and reason code, and list the accounts behind the largest one.",
    ]},
    { id: "contracting", label: "Managed care", questions: [
      "Show the payer scorecard: denials, days to pay, underpayments and appeal overturn rates.",
      "How much has Cigna underpaid on outpatient imaging since January, and which claims are largest?",
      "How has Anthem's time to pay changed since May?",
      "Which payers deny the most per claim for level of care and authorization?",
      "What should we bring to the next UnitedHealthcare Medicare Advantage meeting?",
    ]},
  ];

  const CHAT_STATE = {
    online: false,
    me: null,
    models: [],
    model: null,
    effort: "high",
    role: "vprc",
    roleMap: { cfo: "cfo", vprc: "vprc", access: "access", him: "him", pfs: "pfs", contracting: "contracting" },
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

  // ---- Visual-first answers: findings, account cards and charts drawn with the app's own components --------------------
  function renderVisual(container, v) {
    if (!v) return;
    const wrap = document.createElement("div");
    wrap.className = "chat-fig";
    container.appendChild(wrap);
    if (v.type === "finding") {
      const f = (D.findings || []).find((x) => x.id === v.id);
      if (!f) { wrap.remove(); return; }
      wrap.innerHTML = `<div class="chat-fig-title">${esc(f.title)}</div>
        <div class="chat-fig-sub">${esc(window.RCMFindings.tab(f))} finding · ${esc(f.owner)}${f.impact ? ` · ${window.RCM.usd(f.impact)}` : ""}</div>
        <div class="chart"></div>
        <p class="fig-note"><b>Next step.</b> ${esc(f.action)} <a href="#${esc(f.section)}">Open the section</a></p>`;
      requestAnimationFrame(() => window.RCMCharts.render(wrap.querySelector(".chart"), Object.assign({ height: 220 }, f.visual)));
      window.RCM.bindAsk(wrap, window.RCMFindings.askCtx(f));
      return;
    }
    if (v.type === "account") {
      const sm = v.summary || {};
      wrap.innerHTML = `<div class="chat-fig-title">${esc(sm.title || `Account ${v.id}`)}${sm.chart_linked ? ' <span class="badge-linked">Epic chart</span>' : ""}</div>
        ${(sm.lines || []).map((l) => `<div class="chat-fig-sub">${esc(l)}</div>`).join("")}
        <div class="fd-actions"><button type="button" class="btn">Open the account</button></div>`;
      wrap.querySelector("button").addEventListener("click", () => window.RCMDrawer.open(v.id));
      return;
    }
    if (v.type === "pivot") {
      const cfg = v.config || {};
      if (window.RCMExplore && window.RCMExplore.renderMini) {
        window.RCMExplore.renderMini(wrap, cfg);
      } else {
        const fmtV = (x) => window.RCM.fmt(v.fmt || "num", x);
        wrap.innerHTML = `<div class="chat-fig-title">${esc(cfg.title || `${v.subject || "Explore"}: ${v.measure || ""}`)}</div>
          <table class="data-table"><tbody>${(v.rows || []).map((r) => `<tr><td>${esc(r.value)}</td><td class="num">${esc(fmtV(r.measure))}</td></tr>`).join("")}
          <tr><td><b>Total</b></td><td class="num"><b>${esc(fmtV(v.total))}</b></td></tr></tbody></table>
          <div class="fd-actions"><button type="button" class="btn">Open in Explore</button></div>`;
        wrap.querySelector("button").addEventListener("click", () => {
          if (window.RCMExplore && window.RCMExplore.open) window.RCMExplore.open(cfg); else location.hash = "#explore";
        });
      }
      return;
    }
    if (v.type === "report") {
      if (window.RCMReports && window.RCMReports.card) {
        window.RCMReports.card(wrap, v.id, v.params || {});
      } else {
        wrap.innerHTML = `<div class="chat-fig-title">${esc(v.title || "Report")}</div><div class="fd-actions"><a class="btn" href="#reports">Open Reports</a></div>`;
      }
      return;
    }
    const spec = v.spec || v;
    wrap.innerHTML = `<div class="chat-fig-title">${esc(spec.title || "")}</div>${spec.subtitle ? `<div class="chat-fig-sub">${esc(spec.subtitle)}</div>` : ""}<div class="chart"></div>`;
    requestAnimationFrame(() => window.RCMCharts.render(wrap.querySelector(".chart"), spec));
    window.RCM.bindAsk(wrap, { kind: "Chart in the answer", title: spec.title || "Chart", sub: spec.subtitle || "",
      context: `Chart in a Copilot answer: ${spec.title || ""}. ${spec.subtitle || ""}`, prompts: ["Explain what this chart shows.", "Break this down further."] });
  }
  const renderInlineFigure = renderVisual;

  // Findings open as answers straight from the data, with their chart, without waiting for the model
  function showFindingTurn(id, surface) {
    const f = (D.findings || []).find((x) => x.id === id);
    if (!f) return;
    const logEl = document.getElementById(surface === "panel" ? "scLog" : "askLog");
    if (surface !== "panel") document.getElementById("askStart").classList.add("is-closed");
    const el = createTurnDom(logEl, f.title, `${window.RCMFindings.tab(f)} finding`);
    el.querySelector(".ans-status").remove();
    el.querySelector(".ans-model").textContent = "Pre-built finding";
    renderVisual(el.querySelector(".ans-figs"), { type: "finding", id: f.id });
    el.querySelector(".ans-text").innerHTML = renderMd(`${f.body}\n\n**Owner:** ${f.owner}\n\n**Next step:** ${f.action}`);
    const fu = document.createElement("div");
    fu.className = "q-chips is-right";
    fu.innerHTML = `<button type="button" class="q-chip"><span>${esc(f.ask)}</span><span class="q-chip-go">→</span></button>`;
    fu.querySelector("button").addEventListener("click", () => sendQuestion(surface === "panel" ? "panel" : "ask", f.ask, window.RCMFindings.askCtx(f)));
    el.querySelector(".ans").appendChild(fu);
    el.scrollIntoView({ behavior: "smooth", block: "end" });
  }

  function renderAskFindings() {
    const box = document.getElementById("askFindings");
    if (!box) return;
    // the role's findings from every pillar, most important first
    const list = window.RCMFindings.ordered("", CHAT_STATE.roleMap[CHAT_STATE.role] || "vprc").slice(0, 6);
    box.innerHTML = list.map((f) => `<button type="button" class="ask-finding" data-fid="${esc(f.id)}"><span class="af-t">${esc(f.title)}</span><span class="af-p">${esc(window.RCMFindings.tab(f))}</span></button>`).join("");
    box.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => showFindingTurn(b.dataset.fid, "ask")));
  }

  // ---- Role Tabs & Sample Questions -----------------------------------------------------------------
  function renderRolesAndSamples() {
    const rolesEl = document.getElementById("askRoles");
    const samplesEl = document.getElementById("askSamples");
    const labelEl = document.getElementById("askStartLabel");
    if (!rolesEl || !samplesEl) return;

    rolesEl.innerHTML = `<span class="ask-roles-k">Role</span>` + ROLES.map((r) =>
      `<button type="button" class="ask-role${r.id === CHAT_STATE.role ? " on" : ""}" role="tab" aria-selected="${r.id === CHAT_STATE.role}" data-role="${r.id}">${esc(r.label)}</button>`
    ).join("");
    rolesEl.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        CHAT_STATE.role = b.dataset.role;
        renderRolesAndSamples();
        renderAskFindings();
        // the same role on every tab
        if (window.RCM && window.RCM.STATE.role !== b.dataset.role) window.RCM.setState({ role: b.dataset.role });
      });
    });

    const cur = ROLES.find((r) => r.id === CHAT_STATE.role) || ROLES[0];
    labelEl.textContent = `Questions for the ${cur.label.replace(/^VP/, "VP of")}`.replace("the Chief", "the chief");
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
  const LS_KEY = "rcm-fabric-chats-v1";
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
        // Opened from a file there is no server to ask, so skip the request and show the offline note.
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
          : `<b>Copilot relay not connected.</b> See <code>apps/rcm/FABRIC_DEPLOY.md</code> for chat and account drill-through.`;
      }
      askAcc.innerHTML = `<span class="chat-who">${inFabric ? "Relay starting…" : "Offline (static mode)"}</span>`;
      scMeta.innerHTML = inFabric
        ? `<span>Copilot relay unavailable — reload shortly</span>`
        : `<span>Start <code>apps/rcm/copilot/server.py</code> for live Copilot</span>`;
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
          const pop = window.open(url, "rcm-github-auth", "width=540,height=680,menubar=no,toolbar=no");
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
    const groupName = { Default: "Ask Copilot", "Quick chats": "Quick chats" };
    list.forEach((c) => (groups[c.folder] || (groups[c.folder] = [])).push(c));
    tree.innerHTML = Object.entries(groups).filter(([, arr]) => arr.length).map(([folder, arr]) => `
      <div class="hs-group-title"><span>${esc(groupName[folder] || folder)}</span><span>${arr.length}</span></div>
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
        <div class="ans-status"><span class="ans-dot"></span><span data-status-txt>Reading the revenue cycle data…</span></div>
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
    if (window.RCMGlossary && window.RCMGlossary.annotate) { try { window.RCMGlossary.annotate(el.querySelector(".ans-text")); } catch (e) { /* optional */ } }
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
    const onScreen = `On screen: the ${STATE.view} tab. Data as of ${D.meta.as_of}; FY2026 began 1 October 2025.`;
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
            statusTxt.textContent = "Working through the numbers…";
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
          } else if (ev.type === "visual" || ev.type === "figure") {
            const vis = ev.visual || ev.figure;
            acc.figures.push(vis);
            renderVisual(figsEl, vis);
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

      // definitions on hover in the finished answer (assets/js/glossary.js)
      if (window.RCMGlossary && window.RCMGlossary.annotate) { try { window.RCMGlossary.annotate(textEl); } catch (e) { /* definitions are optional */ } }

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
      "What changed this week that I should act on?",
      "Which payer is costing us the most in denials this year, and why?",
      "What should the business office work first today?",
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
    if (el.__ask) {
      const c = el.__ask;
      return { kind: c.kind || "Item", title: c.title || "", sub: c.sub || "", context: c.context || c.title || "",
        prompts: (c.prompts && c.prompts.length ? c.prompts : [`Explain ${c.title}.`, "What is driving this?", "What should we do next?"]).slice(0, 4) };
    }
    const title = el.dataset.askTitle || el.textContent.trim().slice(0, 80);
    return { kind: el.dataset.askKind || "Item", title, sub: `Data as of ${D.meta.as_of}`, context: `Dashboard element: ${title}.`,
      prompts: [`Explain ${title} and what is driving it.`, "Which payers and hospitals account for most of it?", "What should the team do next?"] };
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

      const holder = ev.target.closest("[data-ask-kind]");
      let xcfg = null;
      for (let n = holder; n && !xcfg; n = n.parentElement) xcfg = n.__explore || null;
      const xel = document.getElementById("qcPopExplore");
      xel.hidden = !xcfg;
      xel.innerHTML = xcfg ? `<button type="button" class="btn">Open the numbers in Explore</button><span>Drill to the rows behind it and take it to Excel.</span>` : "";
      if (xcfg) xel.querySelector("button").addEventListener("click", () => { closePop(); if (window.RCMExplore) window.RCMExplore.open(xcfg); else location.hash = "#explore"; });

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

  // Rows behind an Explore cell or a report, from the local server or (in Fabric) the relay with the chat ticket.
  // Opened from a file there is no server; callers fall back to the sample accounts in assets/accounts.js.
  function dataMode() { return location.protocol === "file:" ? "file" : IS_FABRIC ? "fabric" : "local"; }
  async function exploreRows(body) {
    if (dataMode() === "file") throw Object.assign(new Error("Open the app through its server to list every row."), { code: "offline" });
    const res = await apiFetch("/api/explore/rows", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    if (body && body.format === "csv") {
      if (!res.ok) throw new Error(`The server could not list the rows (${res.status}).`);
      return res.text();
    }
    const data = await res.json().catch(() => ({ error: res.statusText }));
    if (!res.ok) throw new Error(data.error || "The server could not list the rows.");
    return data;
  }

  async function exploreAccount(id) {
    if (dataMode() === "file") throw Object.assign(new Error("Open the app through its server to see every account."), { code: "offline" });
    const res = await apiFetch(`/api/explore/account?id=${encodeURIComponent(id)}`);
    const data = await res.json().catch(() => ({ error: res.statusText }));
    if (!res.ok) throw new Error(data.error || "The server could not find the account.");
    return data;
  }

  // the MRN, encounter (CSN) and latest claim of up to 2,000 accounts: { rows: { "<account id>": { mrn, csn, claim, claims } } }
  async function exploreIds(ids) {
    if (dataMode() === "file") throw Object.assign(new Error("Open the app through its server to see the claim numbers."), { code: "offline" });
    const res = await apiFetch("/api/explore/ids", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids }) });
    const data = await res.json().catch(() => ({ error: res.statusText }));
    if (!res.ok) throw new Error(data.error || "The server could not look up the accounts.");
    return data;
  }

  window.RCM_CHAT = { openWithContext, openSidePanel, closeSidePanel, showFindingTurn, exploreRows, exploreAccount, exploreIds, dataMode };

  window.addEventListener("DOMContentLoaded", () => {
    // Ask follows the role chosen on the other tabs, and the other tabs follow Ask
    if (window.RCM) {
      if (CHAT_STATE.roleMap[window.RCM.STATE.role]) CHAT_STATE.role = window.RCM.STATE.role;
      window.RCM.onStateChange((st, patch) => {
        if (patch && patch.role && patch.role !== CHAT_STATE.role && CHAT_STATE.roleMap[patch.role]) {
          CHAT_STATE.role = patch.role;
          renderRolesAndSamples();
          renderAskFindings();
        }
      });
      const sub = document.getElementById("askSub");
      if (sub && D.meta && D.meta.as_of) {
        sub.textContent = `Copilot answers from Contoso Health's revenue cycle data through ${window.RCM.date(D.meta.as_of)}, draws the app's charts, pivots and reports, and drafts appeal letters for a person to review.`;
      }
    }
    renderRolesAndSamples();
    renderAskFindings();
    initWiring();
    initContextMenu();
    loadServerState();
  });
})();
