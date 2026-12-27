(() => {
  "use strict";

  const state = {
    csrfToken: "",
    admin: null,
    activeTab: "overview",
    userSearch: "",
    userStatus: "all",
    userSegment: "all",
    userChannel: "all",
    waQrAutoTimer: null,
    analyticsDays: 7,
    charSearch: "",
    charFilter: "all",
    convFlaggedOnly: false,
    convBotFilter: "all",
    broadcastBot: "all",
    billingSubTab: "methods",
    orderFilter: "all",
    ticketFilter: "all",
    trainingBotFilter: "all_filter",
    trainingSubTab: "library",
    cachedChars: [],
  };

  function renderSvgBarChart(labels, values, colorHex) {
    const safeVals = (values || []).map((v) => Math.max(0, Number(v) || 0));
    const n = safeVals.length || 1;
    const maxV = Math.max(1, ...safeVals);
    const w = 320;
    const h = 110;
    const gap = n > 12 ? 2 : 6;
    const barW = Math.max(3, (w - gap * (n - 1)) / n);
    const bars = safeVals.map((v, idx) => {
      const barH = v === 0 ? 2 : Math.max(6, Math.round((v / maxV) * (h - 14)));
      const x = idx * (barW + gap);
      const y = h - barH;
      const lbl = labels && labels[idx] ? labels[idx] : "";
      return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${barH}" rx="2.5" fill="${colorHex}" opacity="${v === 0 ? "0.22" : "0.92"}"><title>${escapeHtml(lbl)}: ${v}</title></rect>`;
    }).join("");
    const firstLbl = labels && labels.length ? labels[0] : "";
    const lastLbl = labels && labels.length ? labels[labels.length - 1] : "";
    return `
      <svg class="svg-bar-chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>
      <div class="chart-axis-labels"><span>${escapeHtml(firstLbl)}</span><span>${escapeHtml(lastLbl)}</span></div>
    `;
  }

  function updateNavBadges(pendingOrders, openTickets) {
    const badge = document.getElementById("nav-billing-badge");
    if (!badge) return;
    const total = Number(pendingOrders || 0) + Number(openTickets || 0);
    if (total > 0) {
      badge.textContent = String(total > 99 ? "99+" : total);
      badge.title = `${pendingOrders || 0} pending order(s), ${openTickets || 0} open ticket(s)`;
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }

  const TAB_TITLES = {
    overview: "Overview",
    bots: "Bots & Broadcast",
    whatsapp: "WhatsApp QR",
    users: "Users",
    characters: "Characters",
    conversations: "Conversations",
    training: "Training Studio",
    billing: "Plans & Support",
    ai: "AI & System",
  };

  const AI_PRESETS = [
    {
      label: "Multilingual Qwen 3B ★",
      model: "qwen2.5:3b-instruct-q4_K_M",
      fallback: "qwen2.5:1.5b-instruct-q4_K_M",
      num_ctx: 1024,
      max_tokens: 75,
      temperature: 0.35,
      desc: "Best Roman Urdu + Urdu Nastaliq + EN · ~2.1 GB RAM",
    },
    {
      label: "Fast Backup Qwen 1.5B",
      model: "qwen2.5:1.5b-instruct-q4_K_M",
      fallback: "qwen2.5:1.5b-instruct-q4_K_M",
      num_ctx: 1024,
      max_tokens: 75,
      temperature: 0.35,
      desc: "Low-latency backup if 1 OCPU > 15s · ~1.15 GB RAM",
    },
    {
      label: "Alina Custom (3B Locked)",
      model: "alina-model:latest",
      fallback: "qwen2.5:1.5b-instruct-q4_K_M",
      num_ctx: 1024,
      max_tokens: 75,
      temperature: 0.35,
      desc: "Custom Modelfile: strict language match + female grammar",
    },
    {
      label: "Ryan Custom (3B Locked)",
      model: "ryan-model:latest",
      fallback: "qwen2.5:1.5b-instruct-q4_K_M",
      num_ctx: 1024,
      max_tokens: 75,
      temperature: 0.35,
      desc: "Custom Modelfile: strict language match + male grammar",
    },
  ];

  const BROADCAST_TEMPLATES = {
    update: "Hey! Just dropped a fresh update — faster replies, warmer chats, and better memory. Text me anytime!",
    checkin: "Heyy, just checking in on you! How's your day going so far? Come chat for a bit.",
    roman_salam: "Salam jaan! Nayi update aa gayi hai — ab aur tez aur bilkul real-life style mein baatein hongi. Kabhi bhi text kar lo, main yahin hoon!",
    maintenance: "Quick heads-up: we are doing a brief server tune-up over the next 5 minutes. Back with you right after!",
  };

  function switchCardHtml({ name, id = "", title, desc = "", checked = false }) {
    const idAttr = id ? `id="${escapeHtml(id)}"` : "";
    const nameAttr = name ? `name="${escapeHtml(name)}"` : "";
    return `
      <label class="switch-card">
        <span class="switch-copy">
          <span class="switch-title">${escapeHtml(title)}</span>
          ${desc ? `<span class="switch-desc">${escapeHtml(desc)}</span>` : ""}
        </span>
        <span class="switch-control">
          <input class="switch-input" type="checkbox" ${idAttr} ${nameAttr} ${checked ? "checked" : ""} />
          <span class="switch-track" aria-hidden="true"></span>
        </span>
      </label>
    `;
  }

  const els = {
    authScreen: document.getElementById("auth-screen"),
    authSubtitle: document.getElementById("auth-subtitle"),
    authError: document.getElementById("auth-error"),
    loginForm: document.getElementById("login-form"),
    bootstrapForm: document.getElementById("bootstrap-form"),
    appShell: document.getElementById("app-shell"),
    sidebar: document.getElementById("sidebar"),
    sidebarBackdrop: document.getElementById("sidebar-backdrop"),
    mobileMenuBtn: document.getElementById("mobile-menu-btn"),
    sidebarCloseBtn: document.getElementById("sidebar-close-btn"),
    adminBadge: document.getElementById("admin-badge"),
    adminRole: document.getElementById("admin-role"),
    pageTitle: document.getElementById("page-title"),
    lastUpdated: document.getElementById("last-updated"),
    tabContent: document.getElementById("tab-content"),
    refreshBtn: document.getElementById("refresh-btn"),
    logoutBtn: document.getElementById("logout-btn"),
    modalRoot: document.getElementById("modal-root"),
    modalTitle: document.getElementById("modal-title"),
    modalBody: document.getElementById("modal-body"),
    modalCloseBtn: document.getElementById("modal-close-btn"),
    toastRoot: document.getElementById("toast-root"),
  };

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function formatDate(iso) {
    if (!iso) return "—";
    try {
      return new Date(iso).toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return String(iso);
    }
  }

  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  }

  function statusClass(status) {
    const s = String(status || "").toLowerCase();
    if (["ok", "healthy", "online", "active", "closed", "enabled"].includes(s)) return "status-ok";
    if (["warn", "warning", "suspended", "flagged", "polling"].includes(s)) return "status-warn";
    if (["error", "offline", "blocked", "open", "disabled", "paused"].includes(s)) return "status-err";
    return "";
  }

  function toast(message, kind = "ok") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    els.toastRoot.appendChild(el);
    setTimeout(() => el.remove(), 3600);
  }

  function openModal(title, html, onBind) {
    els.modalTitle.textContent = title;
    els.modalBody.innerHTML = html;
    els.modalRoot.classList.remove("hidden");
    if (typeof onBind === "function") onBind(els.modalBody);
  }

  function closeModal() {
    els.modalRoot.classList.add("hidden");
    els.modalBody.innerHTML = "";
  }

  els.modalCloseBtn.addEventListener("click", closeModal);
  els.modalRoot.addEventListener("click", (e) => {
    if (e.target === els.modalRoot) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !els.modalRoot.classList.contains("hidden")) closeModal();
  });

  function setSidebarOpen(open) {
    els.sidebar.classList.toggle("open", open);
    els.sidebarBackdrop.classList.toggle("hidden", !open);
  }
  els.mobileMenuBtn.addEventListener("click", () => setSidebarOpen(true));
  els.sidebarCloseBtn.addEventListener("click", () => setSidebarOpen(false));
  els.sidebarBackdrop.addEventListener("click", () => setSidebarOpen(false));

  async function api(path, options = {}) {
    const isFormData = options.body instanceof FormData;
    const headers = Object.assign({}, options.headers || {});
    if (!isFormData && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    if (options.method && options.method !== "GET" && state.csrfToken) {
      headers["X-CSRF-Token"] = state.csrfToken;
    }
    const resp = await fetch(path, Object.assign({ credentials: "same-origin" }, options, { headers }));
    if (resp.status === 401 && path !== "/api/admin/auth/login" && path !== "/api/admin/auth/me") {
      showAuth(false);
      throw new Error("Session expired. Please sign in again.");
    }
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const msg = typeof data.detail === "string" ? data.detail : `Request failed (${resp.status})`;
      throw new Error(msg);
    }
    return data;
  }

  function showError(msg) {
    els.authError.textContent = msg;
    els.authError.classList.remove("hidden");
  }

  function clearError() {
    els.authError.textContent = "";
    els.authError.classList.add("hidden");
  }

  function showAuth(setupRequired) {
    els.appShell.classList.add("hidden");
    els.authScreen.classList.remove("hidden");
    clearError();
    if (setupRequired) {
      els.authSubtitle.textContent = "First-run setup: create your administrator account. This locks permanently afterward.";
      els.loginForm.classList.add("hidden");
      els.bootstrapForm.classList.remove("hidden");
    } else {
      els.authSubtitle.textContent = "Sign in to manage your self-hosted Telegram AI companion platform.";
      els.bootstrapForm.classList.add("hidden");
      els.loginForm.classList.remove("hidden");
    }
  }

  function showApp() {
    els.authScreen.classList.add("hidden");
    els.appShell.classList.remove("hidden");
    els.adminBadge.textContent = state.admin ? state.admin.username : "Admin";
    els.adminRole.textContent = state.admin ? `${state.admin.role} · Luvora AI` : "Operator";
    loadTab(state.activeTab);
  }

  async function init() {
    try {
      const me = await api("/api/admin/auth/me");
      state.admin = me.admin;
      state.csrfToken = me.csrf_token;
      showApp();
    } catch {
      const status = await api("/api/admin/auth/status").catch(() => ({ setup_required: false }));
      showAuth(Boolean(status.setup_required));
    }
  }

  els.loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearError();
    try {
      const res = await api("/api/admin/auth/login", {
        method: "POST",
        body: JSON.stringify({
          username: document.getElementById("login-username").value.trim(),
          password: document.getElementById("login-password").value,
        }),
      });
      state.admin = res.admin;
      state.csrfToken = res.csrf_token;
      showApp();
    } catch (err) {
      showError(err.message);
    }
  });

  els.bootstrapForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearError();
    try {
      const res = await api("/api/admin/auth/bootstrap", {
        method: "POST",
        body: JSON.stringify({
          username: document.getElementById("boot-username").value.trim(),
          email: document.getElementById("boot-email").value.trim(),
          password: document.getElementById("boot-password").value,
        }),
      });
      state.admin = res.admin;
      state.csrfToken = res.csrf_token;
      showApp();
    } catch (err) {
      showError(err.message);
    }
  });

  els.logoutBtn.addEventListener("click", async () => {
    await api("/api/admin/auth/logout", { method: "POST" }).catch(() => {});
    state.admin = null;
    state.csrfToken = "";
    showAuth(false);
  });

  function switchTab(tab) {
    if (state.waQrAutoTimer && tab !== "whatsapp") {
      clearInterval(state.waQrAutoTimer);
      state.waQrAutoTimer = null;
    }
    state.activeTab = tab;
    document.querySelectorAll(".nav-item").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tab);
    });
    els.pageTitle.textContent = TAB_TITLES[tab] || tab;
    setSidebarOpen(false);
    loadTab(tab);
  }

  els.refreshBtn.addEventListener("click", () => loadTab(state.activeTab));
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  function stampUpdated() {
    els.lastUpdated.textContent = `Updated ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
  }

  function renderLoadingSkeleton() {
    els.tabContent.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card"><div class="skeleton" style="width:55%;height:12px;"></div><div class="skeleton" style="width:45%;height:28px;margin-top:10px;"></div></div>
        <div class="kpi-card"><div class="skeleton" style="width:55%;height:12px;"></div><div class="skeleton" style="width:45%;height:28px;margin-top:10px;"></div></div>
        <div class="kpi-card"><div class="skeleton" style="width:55%;height:12px;"></div><div class="skeleton" style="width:45%;height:28px;margin-top:10px;"></div></div>
        <div class="kpi-card"><div class="skeleton" style="width:55%;height:12px;"></div><div class="skeleton" style="width:45%;height:28px;margin-top:10px;"></div></div>
      </div>
      <div class="card"><div class="skeleton" style="width:30%;height:16px;margin-bottom:14px;"></div><div class="skeleton" style="width:100%;height:96px;"></div></div>
    `;
  }

  async function loadTab(tab) {
    renderLoadingSkeleton();
    try {
      if (tab === "overview") await renderOverview();
      else if (tab === "bots") await renderBots();
      else if (tab === "whatsapp") await renderWhatsApp();
      else if (tab === "users") await renderUsers();
      else if (tab === "characters") await renderCharacters();
      else if (tab === "conversations") await renderConversations();
      else if (tab === "training") await renderTraining();
      else if (tab === "billing") await renderBilling();
      else if (tab === "ai") await renderAI();
      stampUpdated();
    } catch (err) {
      els.tabContent.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
    }
  }

  function meterTone(pct) {
    if (pct >= 88) return "danger";
    if (pct >= 72) return "warn";
    return "";
  }

  function botLabel(key) {
    if (key === "alina") return "Alina Bot";
    if (key === "ryan") return "Ryan Bot";
    if (key === "support") return "Support Bot";
    if (key === "all") return "Alina & Ryan";
    return "Default Bot";
  }

  // ==================== OVERVIEW ====================
  async function renderOverview() {
    const [d, ts] = await Promise.all([
      api("/api/admin/overview"),
      api(`/api/admin/analytics/timeseries?days=${state.analyticsDays || 7}`).catch(() => ({ days: 7, labels: [], new_users: [], daily_chats: [], revenue_pkr: [], totals: { new_users: 0, daily_chats: 0, revenue_pkr: 0, revenue_usd_cents: 0 } })),
    ]);
    updateNavBadges(d.pending_orders, d.open_tickets);
    const r = d.ai.resources;
    const avgLatency = d.avg_latency_ms != null ? `${d.avg_latency_ms} ms` : (d.ai.metrics && d.ai.metrics.avg_latency_ms != null ? `${d.ai.metrics.avg_latency_ms} ms` : "No calls yet");
    const revPkr = Number(d.today_revenue_pkr || 0).toLocaleString();
    const revUsd = ((Number(d.today_revenue_usd_cents || 0)) / 100).toFixed(2);

    els.tabContent.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Total Users</div>
          <div class="kpi-value">${d.total_users}</div>
          <div class="kpi-sub">${d.active_users_24h} active in 24h</div>
        </div>
        <div class="kpi-card clickable" data-jump-users="vip" title="View Active VIP Subscribers">
          <div class="kpi-label">Active VIP Subscribers</div>
          <div class="kpi-value status-ok">${d.active_vip_count ?? 0}</div>
          <div class="kpi-sub">${d.pending_orders ?? 0} pending approval(s)</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Today's Revenue</div>
          <div class="kpi-value" style="font-size:21px;">Rs ${revPkr}</div>
          <div class="kpi-sub">$${revUsd} USD · ${d.today_messages} msgs today</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">AI Engine &amp; RAM</div>
          <div class="kpi-value ${d.ai.ollama_reachable ? "status-ok" : "status-err"}" style="font-size:20px;">${d.ai.ollama_reachable ? "Online" : "Offline"} · ${r.ram_percent}%</div>
          <div class="kpi-sub mono truncate">${escapeHtml(d.ai.active_model || d.ai.primary_model)} · CPU ${r.cpu_percent}%</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Growth &amp; Revenue Analytics (${ts.days}-Day)</h3>
            <div class="card-sub">Live trends for new Telegram signups, chat volume, and approved PKR revenue.</div>
          </div>
          <div class="segmented" role="group" aria-label="Analytics range">
            <button type="button" class="seg-btn ${(state.analyticsDays || 7) === 7 ? "active" : ""}" data-ts-days="7">7 Days</button>
            <button type="button" class="seg-btn ${(state.analyticsDays || 7) === 30 ? "active" : ""}" data-ts-days="30">30 Days</button>
          </div>
        </div>
        <div class="chart-grid-3">
          <div class="chart-box">
            <div class="chart-box-head"><span class="chart-box-title">New Users</span><span class="chart-box-total">${ts.totals.new_users}</span></div>
            ${renderSvgBarChart(ts.labels, ts.new_users, "#a78bfa")}
          </div>
          <div class="chart-box">
            <div class="chart-box-head"><span class="chart-box-title">Daily Active Chats</span><span class="chart-box-total">${ts.totals.daily_chats}</span></div>
            ${renderSvgBarChart(ts.labels, ts.daily_chats, "#38bdf8")}
          </div>
          <div class="chart-box">
            <div class="chart-box-head"><span class="chart-box-title">Revenue (PKR)</span><span class="chart-box-total">Rs ${Number(ts.totals.revenue_pkr || 0).toLocaleString()}</span></div>
            ${renderSvgBarChart(ts.labels, ts.revenue_pkr, "#34d399")}
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Alina &amp; Ryan Live Status</h3>
            <div class="card-sub">Both bots run independently with isolated conversations and private user memory.</div>
          </div>
          <div class="row-actions">
            <button class="btn primary small-btn" id="qa-broadcast" type="button">Send Broadcast</button>
            <button class="btn secondary small-btn" id="qa-manage-bots" type="button">Bot Settings</button>
          </div>
        </div>
        <div class="bot-overview-grid">
          ${(d.bots_summary || []).map((b) => {
            const avatar = b.avatar_url || `/static/avatars/${b.bot_key === "ryan" ? "ryan.jpg" : "alina.jpg"}`;
            const statusText = !b.token_configured ? "Token Missing" : (b.enabled ? (b.running_in_app ? "Online" : "Active") : "Paused");
            const statusTone = !b.token_configured ? "status-warn" : (b.enabled ? "status-ok" : "status-err");
            const lat = b.stats.avg_latency_ms != null ? `${b.stats.avg_latency_ms} ms` : "—";
            return `
              <div class="bot-mini-card">
                <div class="bot-identity-row">
                  <div class="bot-identity-left">
                    <img class="bot-avatar-badge" src="${escapeHtml(avatar)}" alt="${escapeHtml(b.display_name)}" />
                    <div>
                      <div style="font-weight:700;font-size:14.5px;">${escapeHtml(b.display_name)} Bot</div>
                      <div class="muted small mono">${b.username ? `@${escapeHtml(b.username)}` : escapeHtml(b.webhook_path)} · <span class="${statusTone}">${escapeHtml(statusText)}</span></div>
                    </div>
                  </div>
                  <button type="button" class="btn ${b.enabled ? "ghost" : "secondary"} small-btn" data-toggle-bot="${escapeHtml(b.bot_key)}" data-next-enabled="${!b.enabled}">
                    ${b.enabled ? "Pause" : "Resume"}
                  </button>
                </div>
                <div class="bot-stat-row">
                  <div class="bot-stat-box"><div class="bot-stat-label">Users</div><div class="bot-stat-val">${b.stats.total_users}</div></div>
                  <div class="bot-stat-box"><div class="bot-stat-label">Messages</div><div class="bot-stat-val">${b.stats.total_messages}</div></div>
                  <div class="bot-stat-box"><div class="bot-stat-label">Today</div><div class="bot-stat-val">${b.stats.messages_today}</div></div>
                  <div class="bot-stat-box"><div class="bot-stat-label">Latency</div><div class="bot-stat-val" style="font-size:13px;">${escapeHtml(lat)}</div></div>
                </div>
              </div>
            `;
          }).join("")}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Platform Operations &amp; Support Desk</h3>
            <div class="card-sub">Click any card to manage Payment Methods, Pending Orders, Support Tickets, or .txt Real-Time Training.</div>
          </div>
          <div class="row-actions">
            <button class="btn secondary small-btn" id="qa-training" type="button">Upload .txt Training</button>
            <button class="btn secondary small-btn" id="qa-billing" type="button">Payment Methods &amp; Desk</button>
          </div>
        </div>
        <div class="kpi-grid">
          <div class="kpi-card clickable" data-jump-billing="orders" title="Open Payment Orders">
            <div class="kpi-label">Pending Payment Orders</div>
            <div class="kpi-value ${d.pending_orders > 0 ? "status-warn" : ""}">${d.pending_orders ?? 0}</div>
            <div class="kpi-sub">Click to review &amp; activate →</div>
          </div>
          <div class="kpi-card clickable" data-jump-billing="tickets" title="Open Support Tickets">
            <div class="kpi-label">Open Support Tickets</div>
            <div class="kpi-value ${d.open_tickets > 0 ? "status-err" : "status-ok"}">${d.open_tickets ?? 0}</div>
            <div class="kpi-sub">Click to reply via Telegram →</div>
          </div>
          <div class="kpi-card clickable" data-jump-tab="training" title="Open Training Studio">
            <div class="kpi-label">Real-Time .txt Training</div>
            <div class="kpi-value">${d.training_docs ?? 0} <span class="muted small" style="font-size:13px;font-weight:500;">files</span></div>
            <div class="kpi-sub">${d.training_chunks ?? 0} chunks · ${d.training_hits ?? 0} live hits</div>
          </div>
          <div class="kpi-card clickable" data-jump-billing="methods" title="Manage Support Bot & Payment Methods">
            <div class="kpi-label">Support &amp; Billing Bot</div>
            <div class="kpi-value ${d.support_configured ? (d.support_bot && d.support_bot.enabled ? "status-ok" : "status-warn") : "muted"}" style="font-size:20px;">${d.support_configured ? (d.support_bot && d.support_bot.enabled ? "Online" : "Paused") : "Not Set"}</div>
            <div class="kpi-sub mono">${d.support_bot && d.support_bot.username ? `@${escapeHtml(d.support_bot.username)}` : "/api/telegram/webhook/support"}</div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Quick Actions</h3>
            <div class="card-sub">Essential day-to-day server controls.</div>
          </div>
        </div>
        <div class="quick-actions">
          <button class="btn primary small-btn" id="qa-warmup" type="button">Warm Up AI Model</button>
          <button class="btn secondary small-btn" id="qa-backup" type="button">Create DB Backup</button>
          <button class="btn secondary small-btn" id="qa-sync-personas" type="button">Sync Personas</button>
          <button class="btn ghost small-btn" id="qa-ai" type="button">Test AI Chat</button>
        </div>
      </div>

      <div class="split-2">
        <div class="card">
          <div class="card-head">
            <h3>Server Resources</h3>
            <span class="small mono muted">CPU · RAM · Disk</span>
          </div>
          <div class="meter-stack">
            <div>
              <div class="meter-head"><span>CPU Load</span><span class="mono">${r.cpu_percent}%</span></div>
              <div class="meter-track"><div class="meter-fill violet" style="width:${Math.min(100, r.cpu_percent)}%"></div></div>
            </div>
            <div>
              <div class="meter-head"><span>RAM (${r.ram_available_mb} MB free)</span><span class="mono">${r.ram_percent}%</span></div>
              <div class="meter-track"><div class="meter-fill ${meterTone(r.ram_percent)}" style="width:${Math.min(100, r.ram_percent)}%"></div></div>
            </div>
            <div>
              <div class="meter-head"><span>Disk (${r.disk_used_gb} / ${r.disk_total_gb} GB)</span><span class="mono">${r.disk_percent}%</span></div>
              <div class="meter-track"><div class="meter-fill ${meterTone(r.disk_percent)}" style="width:${Math.min(100, r.disk_percent)}%"></div></div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h3>Runtime Summary</h3>
            <span class="small ${statusClass(d.database_status)}">${escapeHtml(d.database_status)}</span>
          </div>
          <div class="kv-list">
            <div class="kv-row"><span class="kv-key">Telegram Mode</span><span class="kv-val mono">${escapeHtml(d.telegram_mode)} · ${d.alina_configured ? "Alina Ready" : "Alina Missing"} / ${d.ryan_configured ? "Ryan Ready" : "Ryan Missing"}</span></div>
            <div class="kv-row"><span class="kv-key">Active Inferences</span><span class="kv-val mono">${d.ai.active_requests} / ${d.ai.concurrency_limit} (Queue ${d.ai.queue_waiting})</span></div>
            <div class="kv-row"><span class="kv-key">Avg Model Latency</span><span class="kv-val mono">${escapeHtml(avgLatency)}</span></div>
            <div class="kv-row"><span class="kv-key">Fallback Model</span><span class="kv-val mono small">${escapeHtml(d.ai.fallback_model)}</span></div>
          </div>
          ${d.ai.error ? `<div class="alert error" style="margin-top:12px;">${escapeHtml(d.ai.error)}</div>` : ""}
        </div>
      </div>
    `;

    document.getElementById("qa-broadcast").addEventListener("click", () => switchTab("bots"));
    document.getElementById("qa-manage-bots").addEventListener("click", () => switchTab("bots"));
    document.getElementById("qa-training").addEventListener("click", () => switchTab("training"));
    document.getElementById("qa-billing").addEventListener("click", () => {
      state.billingSubTab = "methods";
      switchTab("billing");
    });
    document.getElementById("qa-ai").addEventListener("click", () => switchTab("ai"));

    els.tabContent.querySelectorAll("[data-jump-billing]").forEach((el) => {
      el.addEventListener("click", () => {
        state.billingSubTab = el.dataset.jumpBilling || "methods";
        switchTab("billing");
      });
    });
    els.tabContent.querySelectorAll("[data-jump-tab]").forEach((el) => {
      el.addEventListener("click", () => switchTab(el.dataset.jumpTab));
    });
    els.tabContent.querySelectorAll("[data-jump-users]").forEach((el) => {
      el.addEventListener("click", () => {
        state.userSegment = el.dataset.jumpUsers || "all";
        switchTab("users");
      });
    });
    els.tabContent.querySelectorAll("[data-ts-days]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.analyticsDays = Number(btn.dataset.tsDays || 7);
        renderOverview();
      });
    });

    els.tabContent.querySelectorAll("[data-toggle-bot]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const botKey = btn.dataset.toggleBot;
        const nextEnabled = btn.dataset.nextEnabled === "true";
        btn.disabled = true;
        try {
          await api(`/api/admin/bots/${botKey}/config`, {
            method: "PATCH",
            body: JSON.stringify({ enabled: nextEnabled }),
          });
          toast(`${botLabel(botKey)} ${nextEnabled ? "resumed" : "paused"}.`, "ok");
          renderOverview();
        } catch (err) {
          toast(err.message, "err");
          btn.disabled = false;
        }
      });
    });

    document.getElementById("qa-warmup").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Warming up...";
      try {
        const res = await api("/api/admin/ai/warmup", { method: "POST" });
        if (res.ok) toast(`Model ${res.model} ready in RAM (${res.latency_ms} ms).`, "ok");
        else toast(`Warmup failed: ${res.error || "Unknown error"}`, "err");
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "Warm Up AI Model";
      }
    });

    document.getElementById("qa-sync-personas").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await api("/api/admin/characters/refresh-defaults", { method: "POST" });
        toast(`Synced ${res.updated} updated / ${res.created} added personas.`, "ok");
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("qa-backup").addEventListener("click", async () => {
      try {
        const info = await api("/api/admin/backups/create", { method: "POST" });
        toast(`Snapshot saved: ${info.name} (${formatBytes(info.size_bytes)})`, "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    });
  }

  // ==================== BOTS & BROADCAST ====================
  async function renderBots() {
    const [data, history, waStatus] = await Promise.all([
      api("/api/admin/bots"),
      api("/api/admin/telegram/broadcasts?limit=12").catch(() => ({ items: [] })),
      api("/api/admin/whatsapp/status").catch(() => ({ reachable: false, status: "OFFLINE", linked_users: 0, session: "default" })),
    ]);
    const bots = data.bots || [];
    const models = data.available_models || [];
    const broadcasts = history.items || [];
    const waState = String(waStatus.status || "OFFLINE").toUpperCase();
    const waConnected = waState === "WORKING";
    const waNeedsQr = waState === "SCAN_QR_CODE" || waState === "STARTING";

    els.tabContent.innerHTML = `
      <div class="card">
        <div class="card-head">
          <div>
            <h3>WhatsApp Bridge &amp; QR Pairing</h3>
            <div class="card-sub">Manage live QR pairing, anti-ban protections, and WhatsApp-only users in the dedicated <strong>WhatsApp QR</strong> tab.</div>
          </div>
          <div class="row-actions">
            <span class="${waConnected ? "status-ok" : (waNeedsQr ? "status-warn" : "status-err")} mono small">${escapeHtml(waState)} · ${waStatus.linked_users || 0} user(s)</span>
            <button type="button" class="btn primary small-btn" id="open-wa-tab-btn">Open WhatsApp QR</button>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Dual-Bot Broadcast Studio</h3>
            <div class="card-sub">Send announcements to Alina Bot users, Ryan Bot users, or both bots simultaneously.</div>
          </div>
          <div class="segmented" role="group" aria-label="Target bot for broadcast">
            <button type="button" class="seg-btn ${state.broadcastBot === "all" ? "active" : ""}" data-bc-target="all">Both Bots</button>
            <button type="button" class="seg-btn ${state.broadcastBot === "alina" ? "active" : ""}" data-bc-target="alina">Alina Only</button>
            <button type="button" class="seg-btn ${state.broadcastBot === "ryan" ? "active" : ""}" data-bc-target="ryan">Ryan Only</button>
          </div>
        </div>

          <div class="broadcast-grid">
          <form id="broadcast-form" class="form-stack">
            <input type="hidden" name="bot_key" id="bc-bot-key" value="${escapeHtml(state.broadcastBot)}" />
            <div class="form-grid-2">
              <label class="field">
                <span>Delivery Channel</span>
                <select name="channel" id="bc-channel">
                  <option value="telegram" selected>Telegram Only</option>
                  <option value="whatsapp">WhatsApp Only (WAHA)</option>
                  <option value="both">Both Telegram &amp; WhatsApp</option>
                </select>
              </label>
              <label class="field">
                <span>User Segment</span>
                <select name="segment" id="bc-segment">
                  <option value="all" selected>All Users</option>
                  <option value="free">Free Users Only</option>
                  <option value="expired_vip">Expired VIPs</option>
                  <option value="active_vip">Active VIPs</option>
                </select>
              </label>
            </div>
            <div class="form-grid-2">
              <label class="field">
                <span>Recency</span>
                <select name="audience" id="bc-audience">
                  <option value="all" selected>Any Time</option>
                  <option value="active_7d">Active 7 Days</option>
                  <option value="active_24h">Active 24 Hours</option>
                </select>
              </label>
              <label class="field">
                <span>Message Format</span>
                <select name="parse_mode" id="bc-parse-mode">
                  <option value="plain" selected>Plain Text</option>
                  <option value="HTML">HTML (&lt;b&gt;, &lt;i&gt;, &lt;a&gt;)</option>
                </select>
              </label>
            </div>

            <div class="form-grid-3">
              <label class="field">
                <span>Image URL (optional)</span>
                <input name="image_url" id="bc-image-url" type="url" placeholder="https://.../banner.jpg" />
              </label>
              <label class="field">
                <span>CTA Button Text (optional)</span>
                <input name="cta_text" id="bc-cta-text" maxlength="64" placeholder="Upgrade Now" />
              </label>
              <label class="field">
                <span>CTA Button URL</span>
                <input name="cta_url" id="bc-cta-url" type="url" placeholder="https://t.me/..." />
              </label>
            </div>

            <div class="field">
              <div class="field-label-row">
                <span>Quick Templates</span>
                <span id="bc-char-count" class="mono small muted">0 / 1500</span>
              </div>
              <div class="quick-chip-row">
                <button type="button" class="btn ghost small-btn" data-bc-tpl="update">Feature Update</button>
                <button type="button" class="btn ghost small-btn" data-bc-tpl="checkin">Evening Check-In</button>
                <button type="button" class="btn ghost small-btn" data-bc-tpl="roman_salam">Roman Urdu Salam</button>
                <button type="button" class="btn ghost small-btn" data-bc-tpl="maintenance">Maintenance Notice</button>
              </div>
            </div>

            <label class="field">
              <span>Announcement Text</span>
              <textarea id="bc-message" name="message" minlength="3" maxlength="1500" rows="4" placeholder="Write a message for your Telegram users (English, Urdu, or Roman Urdu)... Rate-limited ~20 msgs/sec."></textarea>
            </label>

            ${switchCardHtml({
              name: "silent",
              id: "bc-silent",
              title: "Silent Delivery",
              desc: "Send without triggering Telegram notification sounds",
              checked: false,
            })}

            <div class="quick-actions">
              <button type="button" class="btn secondary" id="broadcast-preview-btn">Preview Reach</button>
              <button type="submit" class="btn primary" id="broadcast-send-btn">Send Broadcast</button>
            </div>
            <div id="broadcast-status"></div>
          </form>

          <div>
            <div class="broadcast-preview-box" style="margin-bottom:14px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong style="font-size:13px;">Reach Summary</strong>
                <span id="bc-reach-target" class="mono small muted">${escapeHtml(botLabel(state.broadcastBot))}</span>
              </div>
              <div id="bc-reach-summary" class="muted small">Click <strong>Preview Reach</strong> to count active recipients for Alina and Ryan before sending.</div>
            </div>

            <div style="font-weight:600;font-size:13px;margin-bottom:8px;">Recent Broadcasts</div>
            <div class="table-wrap" style="margin:0;padding:0;">
              <table>
                <thead><tr><th>Target</th><th class="num">Sent</th><th>Message</th><th>Time</th></tr></thead>
                <tbody>
                  ${broadcasts.map((item) => `
                    <tr>
                      <td class="mono small">${escapeHtml(botLabel(item.bot_key))}</td>
                      <td class="num small">${item.sent}${item.failed ? ` <span class="status-err">(${item.failed} err)</span>` : ""}</td>
                      <td class="small muted truncate" style="max-width:170px;" title="${escapeHtml(item.preview)}">${escapeHtml(item.preview || "—")}</td>
                      <td class="muted small nowrap">${escapeHtml(formatDate(item.created_at))}</td>
                    </tr>`).join("") || `<tr><td colspan="4" class="empty-state" style="padding:18px 8px;">No broadcasts sent yet.</td></tr>`}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      <div class="split-2">
        ${bots.map((b) => {
          const cfg = b.config || {};
          const avatar = b.avatar_url || `/static/avatars/${b.bot_key === "ryan" ? "ryan.jpg" : "alina.jpg"}`;
          const avgMs = b.stats.avg_latency_ms != null ? `${b.stats.avg_latency_ms} ms` : "—";
          const welcomeLen = (cfg.welcome_message || "").length;
          const addonLen = (cfg.system_prompt_addon || "").length;
          return `
            <div class="card" data-bot-card="${escapeHtml(b.bot_key)}">
              <div class="card-head">
                <div class="bot-identity-left">
                  <img class="bot-avatar-badge" src="${escapeHtml(avatar)}" alt="${escapeHtml(b.display_name)}" />
                  <div>
                    <h3>${escapeHtml(b.display_name)} Bot</h3>
                    <div class="card-sub mono">${b.configured_username ? `@${escapeHtml(b.configured_username)}` : "Check Telegram to verify"} · <span class="${b.token_configured ? "status-ok" : "status-err"}">${b.token_configured ? "Token Ready" : "Token Missing"}</span></div>
                  </div>
                </div>
                <div class="row-actions">
                  <button type="button" class="btn secondary small-btn" data-bot-test="${escapeHtml(b.bot_key)}">Test Reply</button>
                  ${b.character_id ? `<button type="button" class="btn ghost small-btn" data-bot-photo="${escapeHtml(b.bot_key)}">Photo</button>` : ""}
                  <button type="button" class="btn ghost small-btn" data-bot-check="${escapeHtml(b.bot_key)}">Check Telegram</button>
                </div>
              </div>

              <div class="bot-stat-row" style="margin-bottom:14px;">
                <div class="bot-stat-box"><div class="bot-stat-label">Users</div><div class="bot-stat-val">${b.stats.total_users}</div></div>
                <div class="bot-stat-box"><div class="bot-stat-label">Messages</div><div class="bot-stat-val">${b.stats.total_messages}</div></div>
                <div class="bot-stat-box"><div class="bot-stat-label">Memories</div><div class="bot-stat-val">${b.stats.total_memories}</div></div>
                <div class="bot-stat-box"><div class="bot-stat-label">Latency</div><div class="bot-stat-val" style="font-size:13px;">${escapeHtml(avgMs)}</div></div>
              </div>

              <div id="bot-probe-${escapeHtml(b.bot_key)}" style="margin-bottom:12px;"></div>

              <form class="form-stack" data-bot-form="${escapeHtml(b.bot_key)}">
                <div class="switch-grid">
                  ${switchCardHtml({
                    name: "enabled",
                    title: "Bot Active",
                    desc: `Respond to users on ${b.display_name}`,
                    checked: Boolean(cfg.enabled),
                  })}
                  ${switchCardHtml({
                    name: "show_start_photo",
                    title: "/start Portrait Photo",
                    desc: "Send portrait photo with greeting",
                    checked: cfg.show_start_photo !== false,
                  })}
                  ${switchCardHtml({
                    name: "introduce_peer",
                    title: `Mutual Intro (${b.display_name} ↔ ${b.peer_name})`,
                    desc: `Mention ${b.peer_name} warmly & privately`,
                    checked: cfg.introduce_peer !== false,
                  })}
                  ${switchCardHtml({
                    name: "roman_urdu_boost",
                    title: "Roman Urdu Native Boost",
                    desc: "Enforce natural Pakistani texting & gender",
                    checked: cfg.roman_urdu_boost !== false,
                  })}
                  ${switchCardHtml({
                    name: "allow_character_switching",
                    title: "Allow /characters",
                    desc: "Let users browse extra personas",
                    checked: Boolean(cfg.allow_character_switching),
                  })}
                </div>

                <div class="form-grid-3">
                  <label class="field">
                    <span>Default Vibe</span>
                    <select name="default_dynamic">
                      <option value="romantic" ${cfg.default_dynamic === "romantic" ? "selected" : ""}>Romantic (GF/BF)</option>
                      <option value="playful" ${cfg.default_dynamic === "playful" ? "selected" : ""}>Playful</option>
                      <option value="deep" ${cfg.default_dynamic === "deep" ? "selected" : ""}>Deep &amp; Caring</option>
                      <option value="friendly" ${cfg.default_dynamic === "friendly" ? "selected" : ""}>Friendly</option>
                    </select>
                  </label>
                  <label class="field">
                    <span>Reply Tone</span>
                    <select name="reply_tone">
                      <option value="natural" ${(cfg.reply_tone || "natural") === "natural" ? "selected" : ""}>Natural Real-Life</option>
                      <option value="flirty" ${cfg.reply_tone === "flirty" ? "selected" : ""}>Flirty &amp; Expressive</option>
                      <option value="playful" ${cfg.reply_tone === "playful" ? "selected" : ""}>Teasing &amp; Playful</option>
                      <option value="sweet" ${cfg.reply_tone === "sweet" ? "selected" : ""}>Sweet &amp; Affectionate</option>
                      <option value="supportive" ${cfg.reply_tone === "supportive" ? "selected" : ""}>Warm &amp; Supportive</option>
                    </select>
                  </label>
                  <label class="field">
                    <span>Reply Length</span>
                    <select name="response_mode">
                      <option value="short" ${cfg.response_mode === "short" ? "selected" : ""}>Short (Quick Text)</option>
                      <option value="normal" ${(cfg.response_mode || "normal") === "normal" ? "selected" : ""}>Normal</option>
                      <option value="detailed" ${cfg.response_mode === "detailed" ? "selected" : ""}>Detailed</option>
                    </select>
                  </label>
                </div>

                <label class="field">
                  <div class="field-label-row">
                    <span>Custom /start Greeting (optional)</span>
                    <span class="mono small muted" data-char-count="welcome_${escapeHtml(b.bot_key)}">${welcomeLen} / 800</span>
                  </div>
                  <textarea name="welcome_message" data-count-target="welcome_${escapeHtml(b.bot_key)}" maxlength="800" rows="2" placeholder="Leave blank for ${escapeHtml(b.display_name)}'s built-in greeting + ${escapeHtml(b.peer_name)} intro...">${escapeHtml(cfg.welcome_message || "")}</textarea>
                </label>

                <label class="field">
                  <div class="field-label-row">
                    <span>Extra Personality Note (optional)</span>
                    <span class="mono small muted" data-char-count="addon_${escapeHtml(b.bot_key)}">${addonLen} / 1000</span>
                  </div>
                  <textarea name="system_prompt_addon" data-count-target="addon_${escapeHtml(b.bot_key)}" maxlength="1000" rows="2" placeholder="Extra style rules for ${escapeHtml(b.display_name)} (e.g. Roman Urdu idioms, inside jokes)...">${escapeHtml(cfg.system_prompt_addon || "")}</textarea>
                </label>

                <details class="details-box">
                  <summary>Optional Model Override (Auto-configured by default)</summary>
                  <div class="form-grid-3">
                    <label class="field">
                      <span>Model</span>
                      <select name="model_override">
                        <option value="">Auto (Global)</option>
                        ${models.map((m) => `<option value="${escapeHtml(m)}" ${cfg.model_override === m ? "selected" : ""}>${escapeHtml(m)}</option>`).join("")}
                        ${cfg.model_override && !models.includes(cfg.model_override) ? `<option value="${escapeHtml(cfg.model_override)}" selected>${escapeHtml(cfg.model_override)}</option>` : ""}
                      </select>
                    </label>
                    <label class="field">
                      <span>Creativity</span>
                      <div class="input-affix">
                        <input type="number" step="0.05" min="0" max="2" name="temperature" placeholder="Auto" value="${cfg.temperature != null ? escapeHtml(cfg.temperature) : ""}" />
                        <span class="input-affix-tag">temp</span>
                      </div>
                    </label>
                    <label class="field">
                      <span>Max Tokens</span>
                      <div class="input-affix">
                        <input type="number" min="32" max="512" name="max_tokens" placeholder="Auto" value="${cfg.max_tokens != null ? escapeHtml(cfg.max_tokens) : ""}" />
                        <span class="input-affix-tag">tok</span>
                      </div>
                    </label>
                  </div>
                </details>

                <button type="submit" class="btn primary">Save ${escapeHtml(b.display_name)} Settings</button>
              </form>

              <div style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border);">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap;">
                  <strong style="font-size:13px;">Bot Token &amp; Live Push</strong>
                  <span class="muted small mono">${b.masked_token ? `${escapeHtml(b.masked_token)} (${escapeHtml(b.token_source || "env")})` : "No token set"}</span>
                </div>
                <form class="form-stack" data-bot-token-form="${escapeHtml(b.bot_key)}">
                  <div class="row-actions" style="flex-wrap:wrap;">
                    <input type="password" name="token" placeholder="Paste new @BotFather token to update & push..." autocomplete="off" style="flex:1;min-width:200px;" />
                    <button type="submit" class="btn secondary small-btn">Save &amp; Push Live</button>
                    <button type="button" class="btn ghost small-btn" data-bot-push="${escapeHtml(b.bot_key)}">Push Commands</button>
                  </div>
                </form>
                <div id="bot-push-${escapeHtml(b.bot_key)}" style="margin-top:8px;"></div>
              </div>
            </div>
          `;
        }).join("")}
      </div>

      ${(() => {
        const sb = data.support_bot;
        if (!sb) return "";
        const scfg = sb.config || {};
        return `
          <div class="card">
            <div class="card-head">
              <div>
                <h3>Dedicated Subscription &amp; Support Bot</h3>
                <div class="card-sub mono">${sb.configured_username ? `@${escapeHtml(sb.configured_username)}` : "Set SUPPORT_BOT_TOKEN in .env"} · <span class="${sb.token_configured ? "status-ok" : "status-warn"}">${sb.token_configured ? "Token Ready" : "Token Missing"}</span> · ${escapeHtml(sb.webhook_path)}</div>
              </div>
              <div class="row-actions">
                <button type="button" class="btn secondary small-btn" id="goto-billing-btn">Open Orders &amp; Tickets</button>
                <button type="button" class="btn ghost small-btn" data-bot-check="support">Check Telegram</button>
              </div>
            </div>
            <div id="bot-probe-support" style="margin-bottom:10px;"></div>
            <form id="support-bot-config-form" class="form-stack">
              <div class="switch-grid">
                ${switchCardHtml({
                  name: "enabled",
                  title: "Support Bot Active",
                  desc: "Serve /plans, /subscribe, /redeem, /ticket & FAQ replies",
                  checked: scfg.enabled !== false,
                })}
                ${switchCardHtml({
                  name: "roman_urdu_boost",
                  title: "Roman Urdu FAQ Support",
                  desc: "Reply in friendly Pakistani Roman Urdu when user asks in Roman Urdu",
                  checked: scfg.roman_urdu_boost !== false,
                })}
              </div>
              <div class="form-grid-2">
                <label class="field">
                  <span>Custom Support /start Greeting</span>
                  <textarea name="welcome_message" rows="2" maxlength="800" placeholder="Leave blank for default Subscription & Support Desk welcome...">${escapeHtml(scfg.welcome_message || "")}</textarea>
                </label>
                <label class="field">
                  <span>Support AI Extra Instructions</span>
                  <textarea name="system_prompt_addon" rows="2" maxlength="1000" placeholder="Optional instructions for answering user questions (payment numbers, SLA, etc.)...">${escapeHtml(scfg.system_prompt_addon || "")}</textarea>
                </label>
              </div>
              <div><button type="submit" class="btn primary small-btn">Save Support Bot Settings</button></div>
            </form>

            <div style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border);">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap;">
                <strong style="font-size:13px;">Support Bot Token &amp; Live Push</strong>
                <span class="muted small mono">${sb.masked_token ? `${escapeHtml(sb.masked_token)} (${escapeHtml(sb.token_source || "env")})` : "No token set"}</span>
              </div>
              <form class="form-stack" data-bot-token-form="support">
                <div class="row-actions" style="flex-wrap:wrap;">
                  <input type="password" name="token" placeholder="Paste new Support @BotFather token to update & push..." autocomplete="off" style="flex:1;min-width:200px;" />
                  <button type="submit" class="btn secondary small-btn">Save &amp; Push Live</button>
                  <button type="button" class="btn ghost small-btn" data-bot-push="support">Push Commands</button>
                </div>
              </form>
              <div id="bot-push-support" style="margin-top:8px;"></div>
            </div>
          </div>
        `;
      })()}
    `;

    const openWaTabBtn = document.getElementById("open-wa-tab-btn");
    if (openWaTabBtn) openWaTabBtn.addEventListener("click", () => switchTab("whatsapp"));

    // Per-bot token save & live push listeners (Alina, Ryan, Support)
    els.tabContent.querySelectorAll("[data-bot-token-form]").forEach((form) => {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const botKey = form.dataset.botTokenForm;
        const input = form.querySelector('[name="token"]');
        const token = String(input.value || "").trim();
        const out = document.getElementById(`bot-push-${botKey}`);
        if (!token) {
          toast("Paste a @BotFather token first.", "err");
          return;
        }
        const submitBtn = form.querySelector('button[type="submit"]');
        submitBtn.disabled = true;
        submitBtn.textContent = "Verifying & Pushing...";
        try {
          const res = await api(`/api/admin/bots/${botKey}/token`, {
            method: "PUT",
            body: JSON.stringify({ token, push: true }),
          });
          input.value = "";
          const pr = res.push_result || {};
          toast(`Saved & pushed token for @${res.username || botKey}.`, "ok");
          if (out) {
            out.innerHTML = `<div class="alert success">Saved <strong>${escapeHtml(res.masked_token)}</strong> for <strong>@${escapeHtml(res.username || botKey)}</strong>${res.env_synced ? " · .env synced" : ""}${pr.note ? `<div class="small" style="margin-top:4px;">${escapeHtml(pr.note)}</div>` : ""}</div>`;
          }
          setTimeout(() => {
            if (state.activeTab === "bots") renderBots();
          }, 900);
        } catch (err) {
          if (out) out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
          toast(err.message, "err");
        } finally {
          submitBtn.disabled = false;
          submitBtn.textContent = "Save & Push Live";
        }
      });
    });

    els.tabContent.querySelectorAll("[data-bot-push]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const botKey = btn.dataset.botPush;
        const out = document.getElementById(`bot-push-${botKey}`);
        btn.disabled = true;
        btn.textContent = "Pushing...";
        try {
          const res = await api(`/api/admin/bots/${botKey}/push`, { method: "POST" });
          if (!res.ok) {
            if (out) out.innerHTML = `<div class="alert error">${escapeHtml(res.error || "Push failed.")}</div>`;
            toast(res.error || "Push failed.", "err");
          } else {
            if (out) {
              out.innerHTML = `<div class="alert success">Pushed live to <strong>@${escapeHtml(res.username || botKey)}</strong> · Commands: ${res.commands_pushed ? "OK" : "Skipped"}${res.webhook_updated ? " · Webhook: Updated" : ""}<div class="small" style="margin-top:4px;">${escapeHtml(res.note || "")}</div></div>`;
            }
            toast(`Pushed live config to @${res.username || botKey}.`, "ok");
          }
        } catch (err) {
          if (out) out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
          toast(err.message, "err");
        } finally {
          btn.disabled = false;
          btn.textContent = "Push Commands";
        }
      });
    });

    // Broadcast target selector
    const botKeyInput = document.getElementById("bc-bot-key");
    const reachTarget = document.getElementById("bc-reach-target");
    const reachSummary = document.getElementById("bc-reach-summary");
    const bcMsg = document.getElementById("bc-message");
    const bcCharCount = document.getElementById("bc-char-count");
    const bcChannel = document.getElementById("bc-channel");

    const runBroadcastPreview = async (silentOnEmpty = false) => {
      const text = (bcMsg.value || "").trim() || "Preview message";
      const target = botKeyInput.value || "all";
      const channel = (bcChannel && bcChannel.value) || "telegram";
      const audience = document.getElementById("bc-audience").value || "all";
      const segment = document.getElementById("bc-segment").value || "all";
      try {
        const res = await api("/api/admin/telegram/broadcast", {
          method: "POST",
          body: JSON.stringify({ message: text, channel, bot_key: target, audience, segment, dry_run: true }),
        });
        const pb = res.per_bot_recipients || {};
        const breakdown = Object.entries(pb).map(([k, cnt]) => `${k === "whatsapp" ? "WhatsApp" : botLabel(k)}: ${cnt}`).join(" · ");
        reachSummary.innerHTML = `<strong class="mono">${res.recipients}</strong> active delivery target(s)${breakdown ? ` <span class="mono">(${escapeHtml(breakdown)})</span>` : ""} · Channel: <strong>${escapeHtml(channel)}</strong> · Segment: <strong>${escapeHtml(segment.replace("_", " "))}</strong>.`;
      } catch (err) {
        if (!silentOnEmpty) reachSummary.innerHTML = `<span class="status-err">${escapeHtml(err.message)}</span>`;
      }
    };

    els.tabContent.querySelectorAll("[data-bc-target]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.broadcastBot = btn.dataset.bcTarget;
        botKeyInput.value = state.broadcastBot;
        reachTarget.textContent = botLabel(state.broadcastBot);
        els.tabContent.querySelectorAll("[data-bc-target]").forEach((b) => b.classList.toggle("active", b === btn));
        runBroadcastPreview(true);
      });
    });

    if (bcChannel) bcChannel.addEventListener("change", () => runBroadcastPreview(true));
    document.getElementById("bc-audience").addEventListener("change", () => runBroadcastPreview(true));
    document.getElementById("bc-segment").addEventListener("change", () => runBroadcastPreview(true));

    bcMsg.addEventListener("input", () => {
      bcCharCount.textContent = `${bcMsg.value.length} / 1500`;
    });

    els.tabContent.querySelectorAll("[data-bc-tpl]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tpl = BROADCAST_TEMPLATES[btn.dataset.bcTpl] || "";
        bcMsg.value = tpl;
        bcCharCount.textContent = `${bcMsg.value.length} / 1500`;
        bcMsg.focus();
      });
    });

    document.getElementById("broadcast-preview-btn").addEventListener("click", () => runBroadcastPreview(false));
    runBroadcastPreview(true);

    document.getElementById("broadcast-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const msg = String(fd.get("message") || "").trim();
      const botKey = String(fd.get("bot_key") || "all");
      const channel = String(fd.get("channel") || "telegram");
      const audience = String(fd.get("audience") || "all");
      const segment = String(fd.get("segment") || "all");
      const imageUrl = String(fd.get("image_url") || "").trim();
      const ctaText = String(fd.get("cta_text") || "").trim();
      const ctaUrl = String(fd.get("cta_url") || "").trim();
      const parseMode = String(fd.get("parse_mode") || "plain");
      const silent = Boolean(document.getElementById("bc-silent").checked);

      openModal(
        `Confirm Broadcast — ${channel === "whatsapp" ? "WhatsApp" : (channel === "both" ? "Telegram + WhatsApp" : botLabel(botKey))}`,
        `
          <p class="soft" style="margin:0;">Deliver this message to <strong>${escapeHtml(segment.replace("_", " "))}</strong> on <strong>${escapeHtml(channel)}</strong> (${escapeHtml(audience.replace("_", " "))})?</p>
          <div class="msg-item"><div class="msg-body">${escapeHtml(msg)}</div></div>
          ${imageUrl ? `<div class="muted small mono">Image: ${escapeHtml(imageUrl)}</div>` : ""}
          ${ctaText && ctaUrl ? `<div class="muted small mono">CTA Button: [${escapeHtml(ctaText)}] → ${escapeHtml(ctaUrl)}</div>` : ""}
          <div class="modal-actions">
            <button type="button" class="btn ghost" id="bc-cancel">Cancel</button>
            <button type="button" class="btn primary" id="bc-confirm">Send Broadcast Now</button>
          </div>
        `,
        (body) => {
          body.querySelector("#bc-cancel").addEventListener("click", closeModal);
          body.querySelector("#bc-confirm").addEventListener("click", async (ev) => {
            ev.currentTarget.disabled = true;
            ev.currentTarget.textContent = "Sending...";
            try {
              const res = await api("/api/admin/telegram/broadcast", {
                method: "POST",
                body: JSON.stringify({
                  message: msg,
                  channel,
                  bot_key: botKey,
                  audience,
                  segment,
                  image_url: imageUrl,
                  cta_text: ctaText,
                  cta_url: ctaUrl,
                  parse_mode: parseMode,
                  silent,
                  dry_run: false,
                }),
              });
              const pb = res.per_bot || {};
              const detail = Object.entries(pb).map(([k, v]) => `${botLabel(k)}: ${v.sent} sent / ${v.failed} failed`).join(" · ");
              toast(`Broadcast sent to ${res.sent} recipient(s).`, "ok");
              closeModal();
              await renderBots();
              const out = document.getElementById("broadcast-status");
              if (out) {
                out.innerHTML = `<div class="alert success">Delivered: <strong>${res.sent}</strong> · Failed: <strong>${res.failed}</strong>${detail ? ` <span class="mono">(${escapeHtml(detail)})</span>` : ""}</div>`;
              }
            } catch (err) {
              toast(err.message, "err");
              ev.currentTarget.disabled = false;
              ev.currentTarget.textContent = "Send Broadcast Now";
            }
          });
        }
      );
    });

    // Live character counters on bot textareas
    els.tabContent.querySelectorAll("[data-count-target]").forEach((ta) => {
      ta.addEventListener("input", () => {
        const lbl = els.tabContent.querySelector(`[data-char-count="${ta.dataset.countTarget}"]`);
        const max = ta.getAttribute("maxlength") || "800";
        if (lbl) lbl.textContent = `${ta.value.length} / ${max}`;
      });
    });

    // Quick Photo Studio button on each bot card
    els.tabContent.querySelectorAll("[data-bot-photo]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const b = bots.find((item) => item.bot_key === btn.dataset.botPhoto);
        if (!b || !b.character_id) {
          toast("Sync personas first to customize this bot's photo.", "err");
          return;
        }
        openAvatarStudio({
          id: b.character_id,
          name: b.display_name,
          avatar_url: b.avatar_url || `/static/avatars/${b.bot_key}.jpg`,
        });
      });
    });

    // Quick Test Reply modal per bot
    els.tabContent.querySelectorAll("[data-bot-test]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const b = bots.find((item) => item.bot_key === btn.dataset.botTest);
        if (b) openBotTestModal(b);
      });
    });

    // Broadcast form requires message cleanly
    const bcSubmitBtn = document.getElementById("broadcast-send-btn");
    if (bcMsg) bcMsg.required = true;
    void bcSubmitBtn;

    els.tabContent.querySelectorAll("[data-bot-check]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const botKey = btn.dataset.botCheck;
        const out = document.getElementById(`bot-probe-${botKey}`);
        btn.disabled = true;
        btn.textContent = "Checking...";
        try {
          const res = await api(`/api/admin/bots/${botKey}/check`, { method: "POST" });
          if (!res.ok) {
            out.innerHTML = `<div class="alert error">${escapeHtml(res.error || "Telegram check failed")}</div>`;
          } else {
            out.innerHTML = `
              <div class="alert success">
                Connected as <strong>@${escapeHtml(res.username || botKey)}</strong> · Mode: <span class="mono">${escapeHtml(res.mode)}</span> · Pending: <span class="mono">${res.pending_updates}</span>
                ${res.webhook_url ? `<div class="small mono" style="margin-top:4px;">Webhook: ${escapeHtml(res.webhook_url)}</div>` : ""}
              </div>`;
          }
        } catch (err) {
          out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
        } finally {
          btn.disabled = false;
          btn.textContent = "Check Telegram";
        }
      });
    });

    els.tabContent.querySelectorAll("[data-bot-form]").forEach((form) => {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const botKey = form.dataset.botForm;
        const fd = new FormData(form);
        const tempRaw = String(fd.get("temperature") || "").trim();
        const tokRaw = String(fd.get("max_tokens") || "").trim();
        try {
          await api(`/api/admin/bots/${botKey}/config`, {
            method: "PATCH",
            body: JSON.stringify({
              enabled: form.querySelector('[name="enabled"]').checked,
              show_start_photo: form.querySelector('[name="show_start_photo"]').checked,
              introduce_peer: form.querySelector('[name="introduce_peer"]').checked,
              roman_urdu_boost: form.querySelector('[name="roman_urdu_boost"]').checked,
              allow_character_switching: form.querySelector('[name="allow_character_switching"]').checked,
              model_override: String(fd.get("model_override") || "").trim(),
              default_dynamic: fd.get("default_dynamic"),
              reply_tone: fd.get("reply_tone"),
              response_mode: fd.get("response_mode"),
              temperature: tempRaw === "" ? null : Number(tempRaw),
              max_tokens: tokRaw === "" ? null : Number(tokRaw),
              welcome_message: String(fd.get("welcome_message") || "").trim(),
              system_prompt_addon: String(fd.get("system_prompt_addon") || "").trim(),
            }),
          });
          toast(`Saved settings for ${botLabel(botKey)}.`, "ok");
          renderBots();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    const gotoBilling = document.getElementById("goto-billing-btn");
    if (gotoBilling) gotoBilling.addEventListener("click", () => switchTab("billing"));

    const supBotForm = document.getElementById("support-bot-config-form");
    if (supBotForm) {
      supBotForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(supBotForm);
        try {
          await api("/api/admin/bots/support/config", {
            method: "PATCH",
            body: JSON.stringify({
              enabled: supBotForm.querySelector('[name="enabled"]').checked,
              roman_urdu_boost: supBotForm.querySelector('[name="roman_urdu_boost"]').checked,
              welcome_message: String(fd.get("welcome_message") || "").trim(),
              system_prompt_addon: String(fd.get("system_prompt_addon") || "").trim(),
            }),
          });
          toast("Support Bot settings saved.", "ok");
          renderBots();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    }
  }

  // ==================== DEDICATED WHATSAPP QR TAB ====================
  async function renderWhatsApp() {
    const [waStatus, waUsersResp] = await Promise.all([
      api("/api/admin/whatsapp/status").catch(() => ({ reachable: false, status: "OFFLINE", linked_users: 0, whatsapp_only_users: 0, session: "default" })),
      api("/api/admin/users?channel=whatsapp&limit=15").catch(() => ({ total: 0, items: [] })),
    ]);

    const waState = String(waStatus.status || "OFFLINE").toUpperCase();
    const waConnected = waState === "WORKING";
    const waNeedsQr = waState === "SCAN_QR_CODE" || waState === "STARTING";
    const antiban = waStatus.antiban || {
      per_user_per_minute: 12,
      global_per_minute: 30,
      typing_delay_range: "1.5s–3.0s",
      ignores_groups_broadcasts_calls: true,
    };
    const waUsers = waUsersResp.items || [];

    els.tabContent.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Session Status</div>
          <div class="kpi-value ${waConnected ? "status-ok" : (waNeedsQr ? "status-warn" : "status-err")}">${escapeHtml(waState)}</div>
          <div class="kpi-sub mono">${escapeHtml(waStatus.session || "default")} (${escapeHtml(waStatus.engine || "NOWEB")})</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Connected Number</div>
          <div class="kpi-value mono" style="font-size:18px;">${waStatus.me_id ? escapeHtml(waStatus.me_id.split("@")[0]) : "Unpaired"}</div>
          <div class="kpi-sub">${waConnected ? "Bridge online & ready" : "Scan QR to link device"}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">WhatsApp Users</div>
          <div class="kpi-value">${waStatus.linked_users || 0}</div>
          <div class="kpi-sub">${waStatus.whatsapp_only_users || 0} WhatsApp-only</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Anti-Ban Guard</div>
          <div class="kpi-value" style="font-size:18px;">${antiban.per_user_per_minute}/min · ${antiban.global_per_minute}/min</div>
          <div class="kpi-sub">Typing delay ${escapeHtml(antiban.typing_delay_range)}</div>
        </div>
      </div>

      <div class="split-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h3>Pair WhatsApp via QR Code</h3>
              <div class="card-sub">Open WhatsApp on your phone → Linked Devices → Link a Device, then scan below.</div>
            </div>
            <span class="${waConnected ? "status-ok" : (waNeedsQr ? "status-warn" : "status-err")} mono small">${escapeHtml(waState)}</span>
          </div>

          <div style="text-align:center;background:#fff;padding:18px;border-radius:12px;min-height:240px;display:flex;align-items:center;justify-content:center;margin-bottom:14px;">
            ${waConnected
              ? `<div style="color:#0f172a;padding:16px;">
                  <div style="font-size:20px;font-weight:700;margin-bottom:6px;">WhatsApp Connected</div>
                  <div class="mono" style="font-size:13px;color:#475569;">${escapeHtml(waStatus.me_id ? waStatus.me_id.split("@")[0] : "Active session")}</div>
                  <div style="font-size:12px;color:#64748b;margin-top:8px;">No QR scan needed. Restart session only if you want to re-pair.</div>
                </div>`
              : `<img id="wa-inline-qr-img" class="proof-preview-img" src="/api/admin/whatsapp/qr?ts=${Date.now()}" alt="WhatsApp QR Code" style="max-width:260px;max-height:260px;" />`
            }
          </div>
          <div id="wa-qr-feedback" class="small muted" style="margin-bottom:12px;"></div>

          <div class="row-actions wrap">
            <button type="button" class="btn primary small-btn" id="wa-qr-refresh-btn">Refresh QR</button>
            <button type="button" class="btn secondary small-btn" id="wa-auto-refresh-btn">${state.waQrAutoTimer ? "Stop Auto-Refresh" : "Auto-Refresh (10s)"}</button>
            <button type="button" class="btn ghost small-btn" id="wa-tab-restart-btn">Restart Session</button>
            <button type="button" class="btn ghost small-btn" id="wa-tab-status-btn">Refresh Status</button>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h3>Anti-Ban Protection Rules</h3>
              <div class="card-sub">Built-in safeguards keeping your WhatsApp number natural and low-risk.</div>
            </div>
          </div>
          <div class="kv-list" style="margin-bottom:16px;">
            <div class="kv-row"><span class="kv-key">Human Typing Delay</span><span class="kv-val mono">${escapeHtml(antiban.typing_delay_range)}</span></div>
            <div class="kv-row"><span class="kv-key">Per-User Rate Limit</span><span class="kv-val mono">${antiban.per_user_per_minute} replies / min</span></div>
            <div class="kv-row"><span class="kv-key">Global Outgoing Cap</span><span class="kv-val mono">${antiban.global_per_minute} replies / min</span></div>
            <div class="kv-row"><span class="kv-key">Ignored Events</span><span class="kv-val mono">fromMe, groups, broadcasts, calls</span></div>
            <div class="kv-row"><span class="kv-key">Broadcast Jitter</span><span class="kv-val mono">0.5s – 1.5s random pause</span></div>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <strong style="font-size:13px;">Recent WhatsApp Users</strong>
            <button type="button" class="btn ghost small-btn" id="wa-view-all-users-btn">View All in Users</button>
          </div>
          <div class="table-wrap" style="margin:0;padding:0;">
            <table>
              <thead><tr><th>User</th><th>Phone</th><th>Plan</th><th>Last Active</th></tr></thead>
              <tbody>
                ${waUsers.map((u) => `
                  <tr>
                    <td>${escapeHtml(u.display_name || "User")} ${u.telegram_user_id ? `<span class="badge-chip">TG+WA</span>` : `<span class="badge-chip accent">WA</span>`}</td>
                    <td class="mono small">${escapeHtml(u.whatsapp_phone || "—")}</td>
                    <td class="small">${escapeHtml(u.plan_name || u.plan)}</td>
                    <td class="muted small nowrap">${escapeHtml(formatDate(u.last_active_at))}</td>
                  </tr>`).join("") || `<tr><td colspan="4" class="empty-state" style="padding:18px 8px;">No WhatsApp users yet.</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    const qrImg = document.getElementById("wa-inline-qr-img");
    const qrFeedback = document.getElementById("wa-qr-feedback");
    if (qrImg) {
      qrImg.addEventListener("error", () => {
        if (qrFeedback) qrFeedback.innerHTML = `<span class="status-warn">QR unavailable right now. The bridge may still be starting or offline — try Restart Session or wait a few seconds.</span>`;
      });
      qrImg.addEventListener("load", () => {
        if (qrFeedback) qrFeedback.textContent = `QR updated at ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}.`;
      });
    }

    document.getElementById("wa-qr-refresh-btn").addEventListener("click", () => {
      if (qrImg) {
        if (qrFeedback) qrFeedback.textContent = "Loading fresh QR...";
        qrImg.src = `/api/admin/whatsapp/qr?ts=${Date.now()}`;
      } else {
        renderWhatsApp();
      }
    });

    document.getElementById("wa-auto-refresh-btn").addEventListener("click", (e) => {
      if (state.waQrAutoTimer) {
        clearInterval(state.waQrAutoTimer);
        state.waQrAutoTimer = null;
        e.currentTarget.textContent = "Auto-Refresh (10s)";
      } else {
        state.waQrAutoTimer = setInterval(() => {
          if (state.activeTab === "whatsapp") renderWhatsApp();
          else {
            clearInterval(state.waQrAutoTimer);
            state.waQrAutoTimer = null;
          }
        }, 10000);
        e.currentTarget.textContent = "Stop Auto-Refresh";
      }
    });

    document.getElementById("wa-tab-status-btn").addEventListener("click", () => renderWhatsApp());

    document.getElementById("wa-tab-restart-btn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await api("/api/admin/whatsapp/restart", { method: "POST" });
        toast(res.ok ? "WhatsApp session restarted." : `Restart failed: ${res.error || "bridge offline"}`, res.ok ? "ok" : "err");
        setTimeout(() => {
          if (state.activeTab === "whatsapp") renderWhatsApp();
        }, 1000);
      } catch (err) {
        toast(err.message, "err");
        btn.disabled = false;
      }
    });

    document.getElementById("wa-view-all-users-btn").addEventListener("click", () => {
      state.userChannel = "whatsapp";
      switchTab("users");
    });
  }

  function openBotTestModal(bot) {
    const cfg = bot.config || {};
    openModal(
      `Quick Test — ${bot.display_name} Bot`,
      `
        <form id="bt-form" class="form-stack">
          <div class="form-grid-3">
            <label class="field">
              <span>Language</span>
              <select name="preferred_language" id="bt-lang">
                <option value="roman_ur" selected>Roman Urdu</option>
                <option value="auto">Auto-detect</option>
                <option value="en">English</option>
                <option value="ur">Urdu</option>
              </select>
            </label>
            <label class="field">
              <span>Vibe</span>
              <select name="dynamic_mode">
                <option value="romantic" ${(cfg.default_dynamic || "romantic") === "romantic" ? "selected" : ""}>Romantic (GF/BF)</option>
                <option value="playful" ${cfg.default_dynamic === "playful" ? "selected" : ""}>Playful</option>
                <option value="deep" ${cfg.default_dynamic === "deep" ? "selected" : ""}>Deep</option>
                <option value="friendly" ${cfg.default_dynamic === "friendly" ? "selected" : ""}>Friendly</option>
              </select>
            </label>
            <label class="field">
              <span>Length</span>
              <select name="response_mode">
                <option value="short" ${cfg.response_mode === "short" ? "selected" : ""}>Short</option>
                <option value="normal" ${(cfg.response_mode || "normal") === "normal" ? "selected" : ""}>Normal</option>
                <option value="detailed" ${cfg.response_mode === "detailed" ? "selected" : ""}>Detailed</option>
              </select>
            </label>
          </div>
          <div class="quick-chip-row">
            <button type="button" class="btn ghost small-btn" data-bt-chip="Assalam o alaikum, kya haal hain?" data-bt-lang="roman_ur">Roman Urdu Salam</button>
            <button type="button" class="btn ghost small-btn" data-bt-chip="Aaj mood off hai, thak gayi hoon" data-bt-lang="roman_ur">Mood Off</button>
            <button type="button" class="btn ghost small-btn" data-bt-chip="Do you know ${escapeHtml(bot.peer_name)}?" data-bt-lang="auto">Ask about ${escapeHtml(bot.peer_name)}</button>
            <button type="button" class="btn ghost small-btn" data-bt-chip="Heyy miss you!" data-bt-lang="en">Flirty EN</button>
          </div>
          <div class="inline-select-row">
            <input id="bt-msg" name="message" value="Assalam o alaikum, kya haal hain?" placeholder="Write a test message..." required />
            <button type="submit" class="btn primary" id="bt-submit">Send Test</button>
          </div>
        </form>
        <div id="bt-out" style="margin-top:12px;"><div class="muted small">Runs against ${escapeHtml(bot.display_name)}'s active bot settings and local model.</div></div>
      `,
      (body) => {
        const msgEl = body.querySelector("#bt-msg");
        const langEl = body.querySelector("#bt-lang");
        const outEl = body.querySelector("#bt-out");
        const btn = body.querySelector("#bt-submit");

        body.querySelectorAll("[data-bt-chip]").forEach((chip) => {
          chip.addEventListener("click", () => {
            msgEl.value = chip.dataset.btChip;
            if (chip.dataset.btLang) langEl.value = chip.dataset.btLang;
            msgEl.focus();
          });
        });

        body.querySelector("#bt-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          btn.disabled = true;
          btn.textContent = "Replying...";
          outEl.innerHTML = `<div class="muted small">Generating ${escapeHtml(bot.display_name)}'s reply...</div>`;
          try {
            const res = await api("/api/admin/ai/test-chat", {
              method: "POST",
              body: JSON.stringify({
                bot_key: bot.bot_key,
                character_id: bot.character_id || "",
                preferred_language: fd.get("preferred_language"),
                dynamic_mode: fd.get("dynamic_mode"),
                response_mode: fd.get("response_mode"),
                message: fd.get("message"),
              }),
            });
            outEl.innerHTML = `
              <div class="msg-item">
                <div class="msg-head">
                  <strong>${escapeHtml(res.character || bot.display_name)} · ${escapeHtml(res.detected_language || "")} · ${escapeHtml(res.dynamic_mode || "")}</strong>
                  <span class="mono">${res.latency_ms} ms · ${escapeHtml(res.model_used || "—")}</span>
                </div>
                <div class="msg-body">${escapeHtml(res.reply)}</div>
              </div>
            `;
          } catch (err) {
            outEl.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
          } finally {
            btn.disabled = false;
            btn.textContent = "Send Test";
          }
        });
      }
    );
  }

  // ==================== USERS ====================
  async function renderUsers() {
    const params = new URLSearchParams({
      q: state.userSearch,
      status_filter: state.userStatus,
      segment: state.userSegment || "all",
      channel: state.userChannel || "all",
      limit: "100",
    });
    const [d, plansResp] = await Promise.all([
      api(`/api/admin/users?${params.toString()}`),
      api("/api/admin/billing/plans").catch(() => ({ items: [{ code: "free", name: "Free" }, { code: "premium", name: "Premium" }, { code: "admin", name: "Admin" }] })),
    ]);
    const planOpts = (plansResp.items && plansResp.items.length)
      ? plansResp.items
      : [{ code: "free", name: "Free" }, { code: "premium", name: "Premium" }, { code: "admin", name: "Admin" }];
    const allCount = d.all_count != null ? d.all_count : d.total;
    const tgCount = d.telegram_count != null ? d.telegram_count : 0;
    const waCount = d.whatsapp_count != null ? d.whatsapp_count : 0;

    const rows = d.items.map((u) => {
      const ch = Array.isArray(u.channels) ? u.channels : [];
      const hasTg = ch.includes("telegram") || Boolean(u.telegram_user_id);
      const hasWa = ch.includes("whatsapp") || Boolean(u.whatsapp_phone);
      const isUnlimited = Boolean(u.is_unlimited || u.plan === "unlimited" || Number(u.daily_limit || 0) >= 999999);
      const chanBadge = hasTg && hasWa
        ? `<span class="badge-chip chan-both">TG+WA</span>`
        : (hasWa ? `<span class="badge-chip chan-wa">WA</span>` : `<span class="badge-chip chan-tg">TG</span>`);
      const handleParts = [];
      if (hasTg) handleParts.push(u.telegram_username ? "@" + u.telegram_username : String(u.telegram_user_id || ""));
      if (hasWa) handleParts.push(u.whatsapp_phone);
      if (!handleParts.length) handleParts.push(u.id.slice(0, 8));
      const initial = String((u.display_name || "U").trim().charAt(0) || "U").toUpperCase();
      return `
      <tr>
        <td>
          <div class="user-cell">
            <span class="user-avatar-dot ${hasWa && !hasTg ? "wa" : ""}" aria-hidden="true">${escapeHtml(initial)}</span>
            <div style="min-width:0;">
              <div class="user-cell-name">${escapeHtml(u.display_name || "User")} ${chanBadge} ${isUnlimited ? `<span class="badge-chip unlimited">∞ UNLIMITED</span>` : (u.is_vip ? `<span class="badge-chip accent">VIP</span>` : "")} ${u.age_verified ? `<span class="badge-chip accent" title="18+ verified for Mature Romance">18+</span>` : (u.age_under_18 ? `<span class="badge-chip chan-tg" title="Restricted under 18">U18</span>` : "")}</div>
              <div class="muted small mono">${escapeHtml(handleParts.filter(Boolean).join(" · "))}${u.referral_count ? ` · ${u.referral_count} ref` : ""}</div>
            </div>
          </div>
        </td>
        <td><span class="status-pill ${statusClass(u.status)}">${escapeHtml(u.status)}</span></td>
        <td>
          <select class="table-select" data-plan-user="${escapeHtml(u.id)}" aria-label="Plan for ${escapeHtml(u.display_name || "user")}">
            ${planOpts.map((p) => `<option value="${escapeHtml(p.code)}" ${u.plan === p.code ? "selected" : ""}>${escapeHtml(p.name)}</option>`).join("")}
          </select>
        </td>
        <td>
          <select class="table-select" data-lang-user="${escapeHtml(u.id)}" aria-label="Language for ${escapeHtml(u.display_name || "user")}">
            <option value="auto" ${u.preferred_language === "auto" ? "selected" : ""}>Auto</option>
            <option value="en" ${u.preferred_language === "en" ? "selected" : ""}>English</option>
            <option value="ur" ${u.preferred_language === "ur" ? "selected" : ""}>Urdu</option>
            <option value="roman_ur" ${u.preferred_language === "roman_ur" ? "selected" : ""}>Roman Urdu</option>
          </select>
        </td>
        <td>
          <select class="table-select" data-mode-user="${escapeHtml(u.id)}" aria-label="Response mode for ${escapeHtml(u.display_name || "user")}">
            <option value="short" ${u.response_mode === "short" ? "selected" : ""}>Short</option>
            <option value="normal" ${(u.response_mode || "normal") === "normal" ? "selected" : ""}>Normal</option>
            <option value="detailed" ${u.response_mode === "detailed" ? "selected" : ""}>Detailed</option>
          </select>
        </td>
        <td class="soft">${escapeHtml(u.selected_character || "—")}</td>
        <td class="num">${isUnlimited ? `${u.messages_today} / <span class="unlimited-sym">∞</span>` : `${u.messages_today} / ${u.daily_limit}${u.bonus_messages ? ` <span class="muted small">(+${u.bonus_messages})</span>` : ""}`}</td>
        <td class="num">${u.credit_balance}</td>
        <td class="muted small nowrap">${escapeHtml(formatDate(u.last_active_at))}</td>
        <td>
          <div class="row-actions">
            <button class="btn secondary small-btn" type="button" data-user-profile="${escapeHtml(u.id)}">Profile</button>
            <button class="btn ${isUnlimited ? "unlimited-active" : "unlimited"} small-btn" type="button" data-user-unlimited="${escapeHtml(u.id)}" data-next-unlimited="${isUnlimited ? "0" : "1"}" data-user-name="${escapeHtml(u.display_name || "User")}" title="${isUnlimited ? "Revoke Unlimited Access" : "Grant Lifetime Unlimited Access"}">${isUnlimited ? "Revoke ∞" : "∞ Unlimited"}</button>
            <button class="btn ghost small-btn" type="button" data-credits-user="${escapeHtml(u.id)}" data-user-name="${escapeHtml(u.display_name || "User")}" data-user-bal="${u.credit_balance}">Credits</button>
            <button class="btn ghost small-btn" type="button" data-reset-quota="${escapeHtml(u.id)}" data-user-name="${escapeHtml(u.display_name || "User")}">Reset</button>
            <button class="btn ${u.status === "blocked" ? "secondary" : "warn"} small-btn" type="button" data-user-toggle="${escapeHtml(u.id)}" data-next-status="${u.status === "blocked" ? "active" : "blocked"}">${u.status === "blocked" ? "Unban" : "Ban"}</button>
            <button class="btn danger small-btn" type="button" data-user-delete="${escapeHtml(u.id)}" data-user-name="${escapeHtml(u.display_name || "User")}">Delete</button>
          </div>
        </td>
      </tr>
    `;
    }).join("");

    els.tabContent.innerHTML = `
      <div class="card">
        <div class="toolbar" style="margin-bottom:10px;">
          <div class="segmented" role="group" aria-label="Filter users by channel">
            <button type="button" class="seg-btn ${(state.userChannel || "all") === "all" ? "active" : ""}" data-channel-filter="all">All Users (${allCount})</button>
            <button type="button" class="seg-btn ${state.userChannel === "telegram" ? "active" : ""}" data-channel-filter="telegram">Telegram (${tgCount})</button>
            <button type="button" class="seg-btn ${state.userChannel === "whatsapp" ? "active" : ""}" data-channel-filter="whatsapp">WhatsApp (${waCount})</button>
          </div>
          <div class="toolbar-group">
            <span class="muted small mono">${d.total} showing</span>
            <button class="btn ghost small-btn" type="button" id="view-plans-btn">Plan Limits</button>
            <a class="btn ghost small-btn" href="/api/admin/users/export-csv" download="luvora-users.csv">Export CSV</a>
          </div>
        </div>
        <div class="toolbar" style="margin-bottom:14px;">
          <div class="toolbar-group">
            <input id="user-search-input" class="search-input" type="search" placeholder="Search name, @username, phone..." value="${escapeHtml(state.userSearch)}" />
            <div class="segmented" role="group" aria-label="Filter users by segment">
              ${[["all", "All"], ["free", "Free"], ["vip", "VIP"], ["expired", "Expired"], ["banned", "Banned"]].map(([val, lbl]) => `<button type="button" class="seg-btn ${(state.userSegment || "all") === val ? "active" : ""}" data-segment-filter="${val}">${lbl}</button>`).join("")}
            </div>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>User</th>
                <th>Status</th>
                <th>Plan</th>
                <th>Language</th>
                <th>Length</th>
                <th>Character</th>
                <th class="num">Today</th>
                <th class="num">Credits</th>
                <th>Last Active</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>${rows || `<tr><td colspan="10" class="empty-state">No ${state.userChannel === "whatsapp" ? "WhatsApp" : (state.userChannel === "telegram" ? "Telegram" : "")} users match this filter yet.</td></tr>`}</tbody>
          </table>
        </div>
      </div>
    `;

    document.getElementById("view-plans-btn").addEventListener("click", openPlansModal);

    let searchTimer = null;
    document.getElementById("user-search-input").addEventListener("input", (e) => {
      state.userSearch = e.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => renderUsers(), 280);
    });
    els.tabContent.querySelectorAll("[data-channel-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.userChannel = btn.dataset.channelFilter || "all";
        renderUsers();
      });
    });
    els.tabContent.querySelectorAll("[data-segment-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.userSegment = btn.dataset.segmentFilter || "all";
        state.userStatus = "all";
        renderUsers();
      });
    });
    els.tabContent.querySelectorAll("[data-user-profile]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const u = d.items.find((x) => x.id === btn.dataset.userProfile);
        if (!u) return;
        openModal(
          `User Profile — ${u.display_name || "User"}`,
          `
            <div class="profile-meta-grid">
              <div class="profile-stat"><div class="profile-stat-label">Active Plan</div><div class="profile-stat-val">${escapeHtml((u.plan_name || u.plan).toUpperCase())}</div></div>
              <div class="profile-stat"><div class="profile-stat-label">Usage Today</div><div class="profile-stat-val">${u.is_unlimited ? `${u.messages_today} / ∞` : `${u.messages_today} / ${u.daily_limit}`}</div></div>
              <div class="profile-stat"><div class="profile-stat-label">Bonus Msgs</div><div class="profile-stat-val">+${u.bonus_messages || 0}</div></div>
              <div class="profile-stat"><div class="profile-stat-label">Referrals</div><div class="profile-stat-val">${u.referral_count || 0}</div></div>
            </div>
            <div class="kv-list">
              <div class="kv-row"><span class="kv-key">Telegram</span><span class="kv-val mono">${escapeHtml(u.telegram_username ? "@" + u.telegram_username : String(u.telegram_user_id || "—"))}</span></div>
              <div class="kv-row"><span class="kv-key">WhatsApp</span><span class="kv-val mono">${escapeHtml(u.whatsapp_phone || "—")}</span></div>
              <div class="kv-row"><span class="kv-key">Plan Expiry</span><span class="kv-val mono">${u.is_unlimited ? "Lifetime (∞ Never Expires)" : (u.subscription_expires_at ? escapeHtml(formatDate(u.subscription_expires_at)) : "No expiry / Free")}</span></div>
              <div class="kv-row"><span class="kv-key">18+ Mature Gate</span><span class="kv-val mono">${u.age_verified ? `Verified${u.age_years ? ` (${u.age_years}+)` : ""}` : (u.age_under_18 ? "Locked (Under 18)" : "Unverified")}</span></div>
              <div class="kv-row"><span class="kv-key">Credits</span><span class="kv-val mono">${u.credit_balance}</span></div>
            </div>
            <div class="row-actions wrap" style="margin:10px 0;">
              <button type="button" class="btn secondary small-btn" id="up-age-verify">${u.age_verified ? "Re-verify 18+" : "Approve 18+"}</button>
              <button type="button" class="btn ghost small-btn" id="up-age-reset">Reset Age Gate</button>
              <button type="button" class="btn warn small-btn" id="up-age-block">Block 18+</button>
            </div>
            <form id="grant-plan-form" class="form-stack" style="padding-top:10px;border-top:1px solid var(--border);">
              <strong style="font-size:13px;">Manual Grant / Extend Days / Bonus Messages</strong>
              <div class="form-grid-3">
                <label class="field"><span>Plan</span>
                  <select name="plan_code">${planOpts.map((p) => `<option value="${escapeHtml(p.code)}" ${u.plan === p.code ? "selected" : ""}>${escapeHtml(p.name)}</option>`).join("")}</select>
                </label>
                <label class="field"><span>Extend Days</span><input type="number" name="extend_days" min="0" max="3650" value="30" /></label>
                <label class="field"><span>+Bonus Msgs/Day</span><input type="number" name="bonus_messages" min="0" max="5000" value="0" /></label>
              </div>
              <div class="modal-actions" style="flex-wrap:wrap;justify-content:space-between;">
                <div class="row-actions wrap">
                  <button type="button" class="btn ghost small-btn" id="up-memories">Memories</button>
                  <button type="button" class="btn ghost small-btn" id="up-export">Export JSON</button>
                  <button type="button" class="btn ${u.is_unlimited ? "unlimited-active" : "unlimited"} small-btn" id="up-unlimited">${u.is_unlimited ? "Revoke Unlimited" : "Grant ∞ Unlimited"}</button>
                  <button type="button" class="btn danger small-btn" id="up-delete">Delete User</button>
                </div>
                <button type="submit" class="btn primary">Grant / Extend Plan</button>
              </div>
            </form>
          `,
          (body) => {
            const setAgeGate = async (action, label) => {
              try {
                await api(`/api/admin/users/${u.id}/age-verify`, {
                  method: "POST",
                  body: JSON.stringify({ action }),
                });
                toast(`18+ age gate updated: ${label}.`, "ok");
                closeModal();
                renderUsers();
              } catch (err) {
                toast(err.message, "err");
              }
            };
            body.querySelector("#up-age-verify").addEventListener("click", () => setAgeGate("verify", "Verified 18+"));
            body.querySelector("#up-age-reset").addEventListener("click", () => setAgeGate("reset", "Reset"));
            body.querySelector("#up-age-block").addEventListener("click", () => setAgeGate("block", "Blocked (Under 18)"));
            body.querySelector("#up-memories").addEventListener("click", () => openMemoryInspector(u.id, u.display_name || "User"));
            body.querySelector("#up-unlimited").addEventListener("click", async () => {
              try {
                const next = !u.is_unlimited;
                await api(`/api/admin/users/${u.id}/unlimited`, {
                  method: "POST",
                  body: JSON.stringify({ enabled: next }),
                });
                toast(next ? `Granted lifetime Unlimited Access to ${u.display_name || "user"}.` : `Revoked Unlimited Access for ${u.display_name || "user"}.`, "ok");
                closeModal();
                renderUsers();
              } catch (err) {
                toast(err.message, "err");
              }
            });
            body.querySelector("#up-delete").addEventListener("click", () => {
              openModal(
                "Delete User Permanently",
                `
                  <div class="alert error">Permanently delete <strong>${escapeHtml(u.display_name || "User")}</strong>? All chats, memories, credits, subscriptions, payment orders, and support tickets for this user will be erased forever.</div>
                  <div class="modal-actions">
                    <button type="button" class="btn ghost" id="du-cancel">Cancel</button>
                    <button type="button" class="btn danger" id="du-confirm">Yes, Delete Permanently</button>
                  </div>
                `,
                (cbody) => {
                  cbody.querySelector("#du-cancel").addEventListener("click", closeModal);
                  cbody.querySelector("#du-confirm").addEventListener("click", async (ev) => {
                    ev.currentTarget.disabled = true;
                    try {
                      await api(`/api/admin/users/${u.id}`, { method: "DELETE" });
                      toast(`Deleted user ${u.display_name || "User"}.`, "ok");
                      closeModal();
                      renderUsers();
                    } catch (err) {
                      toast(err.message, "err");
                      ev.currentTarget.disabled = false;
                    }
                  });
                }
              );
            });
            body.querySelector("#up-export").addEventListener("click", async () => {
              const data = await api(`/api/admin/users/${u.id}/export`);
              const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
              const url = URL.createObjectURL(blob);
              const a = document.createElement("a");
              a.href = url;
              a.download = `luvora-user-${u.id}.json`;
              a.click();
              URL.revokeObjectURL(url);
            });
            body.querySelector("#grant-plan-form").addEventListener("submit", async (e) => {
              e.preventDefault();
              const fd = new FormData(e.target);
              try {
                await api(`/api/admin/users/${u.id}/grant-plan`, {
                  method: "POST",
                  body: JSON.stringify({
                    plan_code: fd.get("plan_code"),
                    extend_days: Number(fd.get("extend_days") || 0),
                    bonus_messages: Number(fd.get("bonus_messages") || 0),
                  }),
                });
                toast("Plan updated & bonus messages applied.", "ok");
                closeModal();
                renderUsers();
              } catch (err) {
                toast(err.message, "err");
              }
            });
          }
        );
      });
    });
    els.tabContent.querySelectorAll("[data-plan-user]").forEach((sel) => {
      sel.addEventListener("change", async () => {
        try {
          await api(`/api/admin/users/${sel.dataset.planUser}/plan`, {
            method: "POST",
            body: JSON.stringify({ plan_code: sel.value, days: 30 }),
          });
          toast(`Plan updated to ${sel.value} (30 days).`, "ok");
          renderUsers();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
    els.tabContent.querySelectorAll("[data-lang-user]").forEach((sel) => {
      sel.addEventListener("change", async () => {
        try {
          await api(`/api/admin/users/${sel.dataset.langUser}/preferences`, {
            method: "PATCH",
            body: JSON.stringify({ preferred_language: sel.value }),
          });
          toast(`Language saved (${sel.value}).`, "ok");
        } catch (err) {
          toast(err.message, "err");
          renderUsers();
        }
      });
    });
    els.tabContent.querySelectorAll("[data-mode-user]").forEach((sel) => {
      sel.addEventListener("change", async () => {
        try {
          await api(`/api/admin/users/${sel.dataset.modeUser}/preferences`, {
            method: "PATCH",
            body: JSON.stringify({ response_mode: sel.value }),
          });
          toast(`Reply length saved (${sel.value}).`, "ok");
        } catch (err) {
          toast(err.message, "err");
          renderUsers();
        }
      });
    });
    els.tabContent.querySelectorAll("[data-user-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/admin/users/${btn.dataset.userToggle}/status`, {
            method: "PATCH",
            body: JSON.stringify({ status: btn.dataset.nextStatus, reason: "Admin console update" }),
          });
          toast(`User status set to ${btn.dataset.nextStatus}.`, "ok");
          renderUsers();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
    els.tabContent.querySelectorAll("[data-user-unlimited]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const enable = btn.dataset.nextUnlimited === "1";
        btn.disabled = true;
        try {
          await api(`/api/admin/users/${btn.dataset.userUnlimited}/unlimited`, {
            method: "POST",
            body: JSON.stringify({ enabled: enable }),
          });
          toast(
            enable
              ? `Lifetime Unlimited Access granted to ${btn.dataset.userName}!`
              : `Unlimited Access revoked for ${btn.dataset.userName}.`,
            "ok"
          );
          renderUsers();
        } catch (err) {
          toast(err.message, "err");
          btn.disabled = false;
        }
      });
    });
    els.tabContent.querySelectorAll("[data-user-delete]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const uid = btn.dataset.userDelete;
        const uname = btn.dataset.userName || "User";
        openModal(
          "Delete User Permanently",
          `
            <div class="alert error">Permanently delete <strong>${escapeHtml(uname)}</strong>? All chats, memories, credits, subscriptions, payment orders, and support tickets for this user will be deleted forever.</div>
            <div class="modal-actions">
              <button type="button" class="btn ghost" id="du-row-cancel">Cancel</button>
              <button type="button" class="btn danger" id="du-row-confirm">Delete Permanently</button>
            </div>
          `,
          (cbody) => {
            cbody.querySelector("#du-row-cancel").addEventListener("click", closeModal);
            cbody.querySelector("#du-row-confirm").addEventListener("click", async (ev) => {
              ev.currentTarget.disabled = true;
              try {
                await api(`/api/admin/users/${uid}`, { method: "DELETE" });
                toast(`Deleted user ${uname}.`, "ok");
                closeModal();
                renderUsers();
              } catch (err) {
                toast(err.message, "err");
                ev.currentTarget.disabled = false;
              }
            });
          }
        );
      });
    });
    els.tabContent.querySelectorAll("[data-credits-user]").forEach((btn) => {
      btn.addEventListener("click", () => openCreditsModal(btn.dataset.creditsUser, btn.dataset.userName, btn.dataset.userBal));
    });
    els.tabContent.querySelectorAll("[data-reset-quota]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const res = await api(`/api/admin/users/${btn.dataset.resetQuota}/reset-quota`, { method: "POST" });
          toast(`Reset daily quota for ${btn.dataset.userName} (was ${res.previous}).`, "ok");
          renderUsers();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
    els.tabContent.querySelectorAll("[data-mem-user]").forEach((btn) => {
      btn.addEventListener("click", () => openMemoryInspector(btn.dataset.memUser, btn.dataset.userName));
    });
    els.tabContent.querySelectorAll("[data-user-export]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const data = await api(`/api/admin/users/${btn.dataset.userExport}/export`);
          const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `luvora-user-${btn.dataset.userExport}.json`;
          a.click();
          URL.revokeObjectURL(url);
          toast("User data exported as JSON.", "ok");
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
  }

  async function openPlansModal() {
    openModal("Subscription Plans & Limits", `<div class="muted small">Loading plans...</div>`);
    try {
      const plans = await api("/api/admin/billing/plans");
      els.modalBody.innerHTML = `
        <div class="table-wrap" style="margin:0;padding:0;">
          <table>
            <thead><tr><th>Plan</th><th class="num">Daily Msgs</th><th class="num">Context</th><th class="num">Memory</th><th>Premium Chars</th></tr></thead>
            <tbody>
              ${plans.items.map((p) => `
                <tr>
                  <td><strong>${escapeHtml(p.name)}</strong><div class="muted small">${escapeHtml(p.description)}</div></td>
                  <td class="num">${p.daily_message_limit >= 999999 || p.code === "unlimited" ? "∞ Unlimited" : p.daily_message_limit}</td>
                  <td class="num">${p.context_message_limit}</td>
                  <td class="num">${p.memory_item_limit}</td>
                  <td>${p.allow_premium_characters ? "Yes" : "No"}</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      `;
    } catch (err) {
      els.modalBody.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
    }
  }

  function openCreditsModal(userId, userName, balance) {
    openModal(
      `Adjust Credits — ${userName}`,
      `
        <p class="muted small" style="margin:0;">Current balance: <strong class="mono">${escapeHtml(balance)}</strong> credits.</p>
        <div class="quick-chip-row">
          <button type="button" class="btn secondary small-btn" data-quick-amt="50">+50</button>
          <button type="button" class="btn secondary small-btn" data-quick-amt="200">+200</button>
          <button type="button" class="btn secondary small-btn" data-quick-amt="500">+500</button>
          <button type="button" class="btn ghost small-btn" data-quick-amt="-25">-25</button>
        </div>
        <form id="credits-form" class="form-stack">
          <div class="form-grid-2">
            <label class="field"><span>Amount (+ add / - deduct)</span><input type="number" id="credits-amount-input" name="amount" required step="1" placeholder="50" /></label>
            <label class="field"><span>Type</span>
              <select name="tx_type">
                <option value="bonus">Bonus</option>
                <option value="grant">Grant</option>
                <option value="admin_adjust">Admin Adjust</option>
                <option value="refund">Refund</option>
              </select>
            </label>
          </div>
          <label class="field"><span>Reason</span><input type="text" name="reason" minlength="3" required placeholder="Manual bonus or adjustment" /></label>
          <div class="modal-actions">
            <button type="button" class="btn ghost" id="modal-cancel">Cancel</button>
            <button type="submit" class="btn primary">Apply Credits</button>
          </div>
        </form>
      `,
      (body) => {
        body.querySelector("#modal-cancel").addEventListener("click", closeModal);
        body.querySelectorAll("[data-quick-amt]").forEach((chip) => {
          chip.addEventListener("click", () => {
            body.querySelector("#credits-amount-input").value = chip.dataset.quickAmt;
          });
        });
        body.querySelector("#credits-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          try {
            const res = await api(`/api/admin/users/${userId}/credits`, {
              method: "POST",
              body: JSON.stringify({
                amount: Number(fd.get("amount")),
                tx_type: fd.get("tx_type"),
                reason: fd.get("reason"),
              }),
            });
            toast(`Updated balance: ${res.balance_after} credits.`, "ok");
            closeModal();
            renderUsers();
          } catch (err) {
            toast(err.message, "err");
          }
        });
      }
    );
  }

  async function openMemoryInspector(userId, userName) {
    openModal(`Saved Memories — ${userName}`, `<div class="muted small">Loading isolated memories...</div>`);
    try {
      const data = await api(`/api/admin/users/${userId}/memories`);
      if (!data.items.length) {
        els.modalBody.innerHTML = `<div class="empty-state">No saved memories for this user.</div>`;
        return;
      }
      els.modalBody.innerHTML = `
        <p class="muted small" style="margin:0;">Showing ${data.items.length} saved item(s).</p>
        <div class="table-wrap" style="margin:0;padding:0;">
          <table>
            <thead><tr><th>Category</th><th>Key</th><th>Value</th><th></th></tr></thead>
            <tbody>
              ${data.items.map((m) => `
                <tr>
                  <td class="muted small">${escapeHtml(m.category)}</td>
                  <td class="mono small">${escapeHtml(m.memory_key)}</td>
                  <td>${escapeHtml(m.memory_value)}</td>
                  <td style="text-align:right;"><button type="button" class="btn danger small-btn" data-del-mem="${escapeHtml(m.id)}">Delete</button></td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      `;
      els.modalBody.querySelectorAll("[data-del-mem]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            await api(`/api/admin/users/${userId}/memories/${btn.dataset.delMem}`, { method: "DELETE" });
            toast("Memory entry deleted.", "ok");
            openMemoryInspector(userId, userName);
          } catch (err) {
            toast(err.message, "err");
          }
        });
      });
    } catch (err) {
      els.modalBody.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
    }
  }

  // ==================== CHARACTERS ====================
  function renderAvatarHtml(c) {
    const initials = (c.name || "C").slice(0, 2).toUpperCase();
    if (c.avatar_url) {
      return `<img class="char-avatar" src="${escapeHtml(c.avatar_url)}" alt="${escapeHtml(c.name)} avatar" loading="lazy" onerror="this.style.display='none';this.nextElementSibling.style.display='grid';" /><div class="char-avatar" style="display:none;">${escapeHtml(initials)}</div>`;
    }
    return `<div class="char-avatar">${escapeHtml(initials)}</div>`;
  }

  async function renderCharacters() {
    const d = await api("/api/admin/characters");
    state.cachedChars = d.items || [];
    paintCharacters();
  }

  function paintCharacters() {
    const q = state.charSearch.trim().toLowerCase();
    const filtered = state.cachedChars.filter((c) => {
      if (state.charFilter === "female" && c.gender !== "female") return false;
      if (state.charFilter === "male" && c.gender !== "male") return false;
      if (state.charFilter === "free" && c.tier !== "free") return false;
      if (state.charFilter === "premium" && c.tier !== "premium") return false;
      if (state.charFilter === "enabled" && !c.is_enabled) return false;
      if (state.charFilter === "disabled" && c.is_enabled) return false;
      if (q && !`${c.name} ${c.slug} ${c.tagline} ${c.description} ${c.gender || ""}`.toLowerCase().includes(q)) return false;
      return true;
    });

    const genderLabel = (g) => (g === "female" ? "Female" : g === "male" ? "Male" : "Custom");

    const cards = filtered.map((c) => `
      <div class="char-card">
        <div class="char-top">
          ${renderAvatarHtml(c)}
          <div class="char-title-wrap">
            <div class="char-name truncate">${escapeHtml(c.name)}</div>
            <div class="char-meta">
              <span class="mono">${escapeHtml(c.slug)}</span>
              <span aria-hidden="true"> · </span>
              <span>${genderLabel(c.gender)}</span>
              <span aria-hidden="true"> · </span>
              <span>${escapeHtml((c.default_dynamic || "romantic").replace(/^./, (ch) => ch.toUpperCase()))}</span>
              <span aria-hidden="true"> · </span>
              <span>${c.tier === "premium" ? "Premium" : "Free"}</span>
              <span aria-hidden="true"> · </span>
              <span class="${c.is_enabled ? "status-ok" : "status-err"}">${c.is_enabled ? "Enabled" : "Disabled"}</span>
            </div>
          </div>
        </div>
        <div class="char-tagline">${escapeHtml(c.tagline || "No tagline")}</div>
        <p class="char-desc">${escapeHtml(c.description || "No description provided.")}</p>
        ${c.backstory ? `<div class="muted small truncate" title="${escapeHtml(c.backstory)}">Story: ${escapeHtml(c.backstory)}</div>` : ""}
        <div class="char-actions">
          <button class="btn secondary small-btn" type="button" data-char-edit="${escapeHtml(c.id)}">Edit</button>
          <button class="btn ghost small-btn" type="button" data-char-preview="${escapeHtml(c.id)}">Preview Prompt</button>
          <button class="btn ghost small-btn" type="button" data-char-avatar="${escapeHtml(c.id)}">Avatar</button>
          <button class="btn ghost small-btn" type="button" data-char-toggle="${escapeHtml(c.id)}" data-enabled="${c.is_enabled}">${c.is_enabled ? "Disable" : "Enable"}</button>
          <button class="btn danger small-btn" type="button" data-char-del="${escapeHtml(c.id)}" data-char-name="${escapeHtml(c.name)}">Delete</button>
        </div>
      </div>
    `).join("");

    els.tabContent.innerHTML = `
      <div class="card" style="padding:14px 18px;">
        <div class="toolbar">
          <div class="toolbar-group">
            <input id="char-search-input" class="search-input" type="search" placeholder="Search characters..." value="${escapeHtml(state.charSearch)}" />
            <div class="segmented" role="group" aria-label="Filter characters">
              ${[["all", "All"], ["female", "Female"], ["male", "Male"], ["free", "Free"], ["premium", "Premium"], ["enabled", "Enabled"], ["disabled", "Disabled"]]
                .map(([k, lbl]) => `<button type="button" class="seg-btn ${state.charFilter === k ? "active" : ""}" data-char-filter="${k}">${lbl}</button>`)
                .join("")}
            </div>
          </div>
          <div class="toolbar-group">
            <button id="sync-chars-btn" class="btn secondary small-btn" type="button">Sync Personas</button>
            <button id="new-char-btn" class="btn primary small-btn" type="button">+ New Character</button>
          </div>
        </div>
      </div>
      <div class="char-grid">${cards || `<div class="card empty-state" style="grid-column:1/-1;">No characters match your filter.</div>`}</div>
    `;

    document.getElementById("char-search-input").addEventListener("input", (e) => {
      state.charSearch = e.target.value;
      const pos = e.target.selectionStart;
      paintCharacters();
      const ref = document.getElementById("char-search-input");
      if (ref) { ref.focus(); ref.setSelectionRange(pos, pos); }
    });
    els.tabContent.querySelectorAll("[data-char-filter]").forEach((btn) => {
      btn.addEventListener("click", () => { state.charFilter = btn.dataset.charFilter; paintCharacters(); });
    });
    document.getElementById("sync-chars-btn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await api("/api/admin/characters/refresh-defaults", { method: "POST" });
        toast(`Synced ${res.updated} updated / ${res.created} added personas.`, "ok");
        renderCharacters();
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });
    document.getElementById("new-char-btn").addEventListener("click", () => openCharacterModal(null));
    els.tabContent.querySelectorAll("[data-char-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const c = state.cachedChars.find((x) => x.id === btn.dataset.charEdit);
        if (c) openCharacterModal(c);
      });
    });
    els.tabContent.querySelectorAll("[data-char-preview]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const c = state.cachedChars.find((x) => x.id === btn.dataset.charPreview);
        if (c) openPromptPreviewModal(c);
      });
    });
    els.tabContent.querySelectorAll("[data-char-avatar]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const c = state.cachedChars.find((x) => x.id === btn.dataset.charAvatar);
        if (c) openAvatarStudio(c);
      });
    });
    els.tabContent.querySelectorAll("[data-char-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const next = btn.dataset.enabled !== "true";
          await api(`/api/admin/characters/${btn.dataset.charToggle}`, {
            method: "PATCH",
            body: JSON.stringify({ is_enabled: next }),
          });
          toast(`Character ${next ? "enabled" : "disabled"}.`, "ok");
          renderCharacters();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
    els.tabContent.querySelectorAll("[data-char-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openModal(
          `Delete ${btn.dataset.charName}?`,
          `
            <p class="soft" style="margin:0;">This permanently removes <strong>${escapeHtml(btn.dataset.charName)}</strong> from the catalog.</p>
            <div class="modal-actions">
              <button type="button" class="btn ghost" id="cancel-del">Cancel</button>
              <button type="button" class="btn danger" id="confirm-del">Delete Character</button>
            </div>
          `,
          (body) => {
            body.querySelector("#cancel-del").addEventListener("click", closeModal);
            body.querySelector("#confirm-del").addEventListener("click", async () => {
              try {
                await api(`/api/admin/characters/${btn.dataset.charDel}`, { method: "DELETE" });
                toast("Character deleted.", "ok");
                closeModal();
                renderCharacters();
              } catch (err) {
                toast(err.message, "err");
              }
            });
          }
        );
      });
    });
  }

  function openCharacterModal(existing) {
    const isEdit = Boolean(existing);
    const c = existing || {
      name: "", slug: "", gender: "female", tagline: "", tier: "free", sort_order: 10, is_enabled: true,
      default_dynamic: "romantic", affection_style: "warm, attentive & playfully teasing", mood_tags: "warm, affectionate, teasing, caring",
      backstory: "", description: "", personality: "", speaking_style: "", interests: "",
      language_preferences: "en,ur,roman_ur", system_instructions: "", welcome_message: "",
      example_conversations: [],
    };
    const examples = Array.isArray(c.example_conversations) ? c.example_conversations.map((e) => ({ user: e.user || "", assistant: e.assistant || "" })) : [];

    const renderExampleRows = (list) => list.map((ex, idx) => `
      <div class="example-pair-row" data-ex-idx="${idx}">
        <div class="example-pair-head">
          <span>Example #${idx + 1}</span>
          <button type="button" class="btn ghost small-btn" data-ex-remove="${idx}" style="min-height:24px;padding:2px 8px;">Remove</button>
        </div>
        <input type="text" data-ex-user="${idx}" value="${escapeHtml(ex.user)}" placeholder="User message (e.g. Aaj mera din acha nahi tha.)" />
        <textarea data-ex-assistant="${idx}" style="min-height:54px;" placeholder="Character reply in their distinctive voice">${escapeHtml(ex.assistant)}</textarea>
      </div>
    `).join("");

    openModal(
      isEdit ? `Edit Character — ${c.name}` : "Create New Character",
      `
        <form id="char-form" class="form-stack">
          <div class="form-grid-3">
            <label class="field"><span>Name</span><input name="name" required maxlength="80" value="${escapeHtml(c.name)}" placeholder="Aisha" /></label>
            <label class="field"><span>Slug</span><input name="slug" required pattern="[a-z0-9_-]+" maxlength="48" value="${escapeHtml(c.slug)}" placeholder="aisha" ${isEdit ? "disabled" : ""} /></label>
            <label class="field"><span>Gender</span>
              <select name="gender">
                <option value="female" ${(c.gender || "female") === "female" ? "selected" : ""}>Female</option>
                <option value="male" ${c.gender === "male" ? "selected" : ""}>Male</option>
                <option value="other" ${c.gender === "other" ? "selected" : ""}>Custom</option>
              </select>
            </label>
          </div>
          <div class="form-grid-3">
            <label class="field"><span>Tagline</span><input name="tagline" maxlength="140" value="${escapeHtml(c.tagline)}" placeholder="Sweet girlfriend vibe" /></label>
            <label class="field"><span>Default Vibe</span>
              <select name="default_dynamic">
                <option value="romantic" ${(c.default_dynamic || "romantic") === "romantic" ? "selected" : ""}>Romantic (GF/BF)</option>
                <option value="playful" ${c.default_dynamic === "playful" ? "selected" : ""}>Playful Banter</option>
                <option value="deep" ${c.default_dynamic === "deep" ? "selected" : ""}>Deep Emotional</option>
                <option value="friendly" ${c.default_dynamic === "friendly" ? "selected" : ""}>Warm Friendly</option>
              </select>
            </label>
            <label class="field"><span>Tier</span>
              <select name="tier">
                <option value="free" ${c.tier === "free" ? "selected" : ""}>Free</option>
                <option value="premium" ${c.tier === "premium" ? "selected" : ""}>Premium</option>
              </select>
            </label>
          </div>
          <div class="form-grid-2">
            <label class="field"><span>Affection Style</span><input name="affection_style" maxlength="200" value="${escapeHtml(c.affection_style || "")}" placeholder="cute teasing, pet names & warm check-ins" /></label>
            <label class="field"><span>Mood Tags</span><input name="mood_tags" maxlength="255" value="${escapeHtml(c.mood_tags || "")}" placeholder="affectionate, playful, flirty, caring" /></label>
          </div>
          <label class="field"><span>Custom Backstory</span><textarea name="backstory" maxlength="2000" placeholder="How you two met, shared late-night habits, inside jokes...">${escapeHtml(c.backstory || "")}</textarea></label>
          <label class="field"><span>Description</span><textarea name="description" maxlength="1200">${escapeHtml(c.description)}</textarea></label>
          <div class="form-grid-2">
            <label class="field"><span>Personality</span><textarea name="personality" maxlength="1500">${escapeHtml(c.personality)}</textarea></label>
            <label class="field"><span>Speaking Style</span><textarea name="speaking_style" maxlength="1000">${escapeHtml(c.speaking_style)}</textarea></label>
          </div>
          <div class="form-grid-3">
            <label class="field"><span>Interests</span><input name="interests" maxlength="500" value="${escapeHtml(c.interests)}" placeholder="music, late-night drives" /></label>
            <label class="field"><span>Languages</span><input name="language_preferences" maxlength="120" value="${escapeHtml(c.language_preferences)}" placeholder="en,ur,roman_ur" /></label>
            <label class="field"><span>Sort Order</span><input type="number" name="sort_order" min="0" max="999" value="${c.sort_order ?? 0}" /></label>
          </div>
          <label class="field">
            <span style="display:flex;justify-content:space-between;align-items:center;">
              <span>System Instructions (min 10 chars)</span>
              <span id="sys-token-est" class="mono small muted">~0 tok</span>
            </span>
            <textarea name="system_instructions" id="sys-instr-input" required minlength="10" maxlength="4000">${escapeHtml(c.system_instructions)}</textarea>
          </label>
          <label class="field"><span>Welcome Message (min 5 chars)</span><textarea name="welcome_message" required minlength="5" maxlength="1200">${escapeHtml(c.welcome_message)}</textarea></label>
          <div class="field">
            <span style="display:flex;justify-content:space-between;align-items:center;">
              <span>Example Conversations (few-shot anchors)</span>
              <button type="button" class="btn secondary small-btn" id="add-ex-btn" style="min-height:28px;padding:4px 10px;">+ Add Example</button>
            </span>
            <div id="ex-pair-list" class="example-pair-list">${renderExampleRows(examples)}</div>
          </div>
          ${switchCardHtml({
            name: "is_enabled",
            title: "Enabled for Telegram Users",
            desc: "Show this persona inside /characters and chat routing",
            checked: Boolean(c.is_enabled),
          })}
          <div class="modal-actions">
            <button type="button" class="btn ghost" id="char-cancel">Cancel</button>
            <button type="submit" class="btn primary">${isEdit ? "Save Changes" : "Create Character"}</button>
          </div>
        </form>
      `,
      (body) => {
        const sysInput = body.querySelector("#sys-instr-input");
        const sysEst = body.querySelector("#sys-token-est");
        const exListEl = body.querySelector("#ex-pair-list");

        const syncExamplesFromDom = () => {
          const rows = [];
          exListEl.querySelectorAll(".example-pair-row").forEach((row) => {
            const u = (row.querySelector("[data-ex-user]")?.value || "").trim();
            const a = (row.querySelector("[data-ex-assistant]")?.value || "").trim();
            rows.push({ user: u, assistant: a });
          });
          return rows;
        };

        const bindExampleRemove = () => {
          exListEl.querySelectorAll("[data-ex-remove]").forEach((btn) => {
            btn.addEventListener("click", () => {
              const cur = syncExamplesFromDom();
              cur.splice(Number(btn.dataset.exRemove), 1);
              exListEl.innerHTML = renderExampleRows(cur);
              bindExampleRemove();
            });
          });
        };
        bindExampleRemove();

        body.querySelector("#add-ex-btn").addEventListener("click", () => {
          const cur = syncExamplesFromDom();
          if (cur.length >= 6) {
            toast("Keep up to 6 concise examples per character.", "err");
            return;
          }
          cur.push({ user: "", assistant: "" });
          exListEl.innerHTML = renderExampleRows(cur);
          bindExampleRemove();
        });

        const updateTokenEstimate = () => {
          const chars = (sysInput.value || "").length;
          const tok = chars ? Math.max(1, Math.round(chars / 4)) : 0;
          sysEst.textContent = `~${tok} tok · ${chars}/340 injected`;
          sysEst.className = `mono small ${chars > 340 ? "status-warn" : "muted"}`;
        };
        sysInput.addEventListener("input", updateTokenEstimate);
        updateTokenEstimate();
        body.querySelector("#char-cancel").addEventListener("click", closeModal);
        body.querySelector("#char-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const cleanedExamples = syncExamplesFromDom().filter((x) => x.user && x.assistant);
          const payload = {
            name: fd.get("name"),
            gender: fd.get("gender"),
            tagline: fd.get("tagline"),
            default_dynamic: fd.get("default_dynamic"),
            affection_style: fd.get("affection_style"),
            mood_tags: fd.get("mood_tags"),
            backstory: fd.get("backstory"),
            tier: fd.get("tier"),
            sort_order: Number(fd.get("sort_order") || 0),
            description: fd.get("description"),
            personality: fd.get("personality"),
            speaking_style: fd.get("speaking_style"),
            interests: fd.get("interests"),
            language_preferences: fd.get("language_preferences"),
            system_instructions: fd.get("system_instructions"),
            welcome_message: fd.get("welcome_message"),
            example_conversations: cleanedExamples,
            is_enabled: body.querySelector('[name="is_enabled"]').checked,
          };
          try {
            if (isEdit) {
              await api(`/api/admin/characters/${c.id}`, { method: "PATCH", body: JSON.stringify(payload) });
              toast("Character updated.", "ok");
            } else {
              payload.slug = String(fd.get("slug") || "").toLowerCase().trim();
              await api("/api/admin/characters", { method: "POST", body: JSON.stringify(payload) });
              toast("Character created.", "ok");
            }
            closeModal();
            renderCharacters();
          } catch (err) {
            toast(err.message, "err");
          }
        });
      }
    );
  }

  function openPromptPreviewModal(c) {
    openModal(
      `Prompt Preview — ${c.name}`,
      `
        <form id="pp-form" class="form-stack">
          <div class="form-grid-2">
            <label class="field"><span>Preset Sample</span>
              <select id="pp-preset">
                <option value="Hello">Greeting (EN)</option>
                <option value="My love">Affection (EN)</option>
                <option value="Aaj mera din acha nahi tha.">Emotional (Roman Urdu)</option>
                <option value="I'm bored">Playful / Bored (EN)</option>
                <option value="آپ کیسے ہیں؟">Greeting (Urdu)</option>
              </select>
            </label>
            <label class="field"><span>Relationship Vibe</span>
              <select name="dynamic_mode">
                <option value="romantic" ${(c.default_dynamic || "romantic") === "romantic" ? "selected" : ""}>Romantic (GF/BF)</option>
                <option value="playful" ${c.default_dynamic === "playful" ? "selected" : ""}>Playful</option>
                <option value="deep" ${c.default_dynamic === "deep" ? "selected" : ""}>Deep</option>
                <option value="friendly" ${c.default_dynamic === "friendly" ? "selected" : ""}>Friendly</option>
              </select>
            </label>
          </div>
          <div class="form-grid-2">
            <label class="field"><span>Language</span>
              <select name="preferred_language">
                <option value="auto" selected>Auto-detect</option>
                <option value="en">English</option>
                <option value="roman_ur">Roman Urdu</option>
                <option value="ur">Urdu</option>
              </select>
            </label>
            <label class="field"><span>Length</span>
              <select name="response_mode">
                <option value="short">Short</option>
                <option value="normal" selected>Normal</option>
                <option value="detailed">Detailed</option>
              </select>
            </label>
          </div>
          <div class="inline-select-row">
            <input id="pp-message" name="message" value="Hello" placeholder="Enter a test message..." required />
            <button type="submit" class="btn primary small-btn">Inspect</button>
          </div>
        </form>
        <div id="pp-out"><div class="muted small">Loading assembled prompt...</div></div>
      `,
      (body) => {
        const presetSel = body.querySelector("#pp-preset");
        const msgInput = body.querySelector("#pp-message");
        const out = body.querySelector("#pp-out");
        const form = body.querySelector("#pp-form");

        const runPreview = async () => {
          const fd = new FormData(form);
          try {
            const res = await api(`/api/admin/characters/${c.id}/preview-prompt`, {
              method: "POST",
              body: JSON.stringify({
                message: msgInput.value,
                preferred_language: fd.get("preferred_language"),
                response_mode: fd.get("response_mode"),
                dynamic_mode: fd.get("dynamic_mode"),
              }),
            });
            const fewShot = (res.messages || []).slice(1, -1);
            out.innerHTML = `
              <div class="kv-list" style="margin-bottom:10px;">
                <div class="kv-row"><span class="kv-key">Language / Intent / Vibe</span><span class="kv-val mono">${escapeHtml(res.detected_language)} · ${escapeHtml(res.intent_hint)} · ${escapeHtml(res.dynamic_mode || "romantic")}</span></div>
                <div class="kv-row"><span class="kv-key">Estimated Prompt Tokens</span><span class="kv-val mono">~${res.estimated_tokens} tok</span></div>
              </div>
              <div class="muted small" style="margin-bottom:6px;">Assembled System Prompt</div>
              <div class="prompt-preview-box">${escapeHtml(res.system_prompt)}</div>
              ${fewShot.length ? `
                <div class="muted small" style="margin:12px 0 6px;">Matched 1-Shot Voice Anchor</div>
                <div class="msg-list">
                  ${fewShot.map((m) => `<div class="msg-item"><div class="msg-head"><strong>${escapeHtml(m.role)}</strong></div><div class="msg-body">${escapeHtml(m.content)}</div></div>`).join("")}
                </div>
              ` : ""}
            `;
          } catch (err) {
            out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
          }
        };

        presetSel.addEventListener("change", () => {
          msgInput.value = presetSel.value;
          runPreview();
        });
        form.addEventListener("submit", (e) => {
          e.preventDefault();
          runPreview();
        });
        runPreview();
      }
    );
  }

  function openAvatarStudio(c) {
    openModal(
      `Avatar Studio — ${c.name}`,
      `
        <div class="avatar-studio-preview" id="av-preview">
          ${c.avatar_url ? `<img src="${escapeHtml(c.avatar_url)}" alt="${escapeHtml(c.name)}" />` : `<div class="char-avatar" style="width:72px;height:72px;font-size:24px;">${escapeHtml(c.name.slice(0, 2).toUpperCase())}</div>`}
          <div>
            <div style="font-weight:600;">${escapeHtml(c.name)}</div>
            <div class="muted small">Generate a clean SVG emblem locally or upload JPG/PNG/WebP.</div>
          </div>
        </div>
        <form id="svg-av-form" class="form-stack">
          <div class="form-grid-2">
            <label class="field"><span>Motif</span>
              <select name="motif">
                <option value="orbital">Orbital</option>
                <option value="prism">Prism</option>
                <option value="monogram">Monogram</option>
                <option value="waves">Waves</option>
              </select>
            </label>
            <label class="field"><span>Palette</span>
              <select name="palette">
                <option value="">Auto (from name)</option>
                <option value="violet">Violet &amp; Indigo</option>
                <option value="ocean">Ocean &amp; Blue</option>
                <option value="sunset">Coral &amp; Amber</option>
                <option value="emerald">Emerald &amp; Teal</option>
                <option value="rose">Rose &amp; Plum</option>
              </select>
            </label>
          </div>
          <button type="submit" class="btn primary">Generate Instant SVG Avatar</button>
        </form>
        <div style="border-top:1px solid var(--border);padding-top:14px;">
          <form id="upload-av-form" class="form-stack">
            <label class="field"><span>Or upload image (JPG, PNG, WebP — max 2 MB)</span>
              <input type="file" name="file" accept="image/jpeg,image/png,image/webp" required />
            </label>
            <button type="submit" class="btn secondary">Upload Avatar Image</button>
          </form>
        </div>
      `,
      (body) => {
        body.querySelector("#svg-av-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const q = new URLSearchParams({
            motif: fd.get("motif"),
            salt: String(Date.now()),
          });
          if (fd.get("palette")) q.set("palette", fd.get("palette"));
          try {
            const res = await api(`/api/admin/characters/${c.id}/generate-avatar?${q.toString()}`, { method: "POST" });
            c.avatar_url = res.avatar_url;
            toast("Generated new SVG avatar.", "ok");
            openAvatarStudio(c);
            if (state.activeTab === "characters") renderCharacters();
            else if (state.activeTab === "bots") renderBots();
          } catch (err) {
            toast(err.message, "err");
          }
        });
        body.querySelector("#upload-av-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          try {
            const res = await api(`/api/admin/characters/${c.id}/avatar`, { method: "POST", body: fd });
            c.avatar_url = res.avatar_url;
            toast("Avatar image uploaded.", "ok");
            openAvatarStudio(c);
            if (state.activeTab === "characters") renderCharacters();
            else if (state.activeTab === "bots") renderBots();
          } catch (err) {
            toast(err.message, "err");
          }
        });
      }
    );
  }

  // ==================== CONVERSATIONS ====================
  async function renderConversations() {
    const q = new URLSearchParams({
      flagged_only: state.convFlaggedOnly ? "true" : "false",
      limit: "100",
    });
    if (state.convBotFilter !== "all") {
      q.set("bot_key", state.convBotFilter);
    }
    const d = await api(`/api/admin/conversations?${q.toString()}`);

    const rows = d.items.map((c) => `
      <tr>
        <td>
          <div style="font-weight:600;">${escapeHtml(c.character_name)}</div>
          <div class="muted small mono">${escapeHtml(c.bot_key === "alina" ? "Alina Bot" : c.bot_key === "ryan" ? "Ryan Bot" : "Default")}</div>
        </td>
        <td class="mono small muted">${escapeHtml(c.user_id.slice(0, 10))}</td>
        <td class="small">
          <div>${escapeHtml((c.dynamic_mode || "romantic").replace(/^./, (ch) => ch.toUpperCase()))}</div>
          <div class="muted mono">${escapeHtml(c.current_mood || "warm")}</div>
        </td>
        <td>
          <div class="affection-wrap">
            <div style="display:flex;justify-content:space-between;font-size:11.5px;">
              <span>${escapeHtml(c.affection_stage || "Spark")}</span>
              <span class="mono">${Number(c.affection_score ?? 20)}/100</span>
            </div>
            <div class="affection-track"><div class="affection-fill" style="width:${Math.min(100, Math.max(0, Number(c.affection_score ?? 20)))}%"></div></div>
          </div>
        </td>
        <td class="mono small">${escapeHtml(c.detected_language)}</td>
        <td class="num">${c.message_count}</td>
        <td>${c.is_flagged ? `<span class="status-warn">${escapeHtml(c.flag_reason || "Flagged")}</span>` : `<span class="status-ok">Normal</span>`}</td>
        <td class="muted small nowrap">${escapeHtml(formatDate(c.updated_at))}</td>
        <td>
          <div class="row-actions">
            <button type="button" class="btn secondary small-btn" data-rel-conv="${escapeHtml(c.id)}">Bond &amp; Story</button>
            <button type="button" class="btn ghost small-btn" data-mod-conv="${escapeHtml(c.id)}" data-mod-char="${escapeHtml(c.character_name)}">Moderate</button>
          </div>
        </td>
      </tr>
    `).join("");

    els.tabContent.innerHTML = `
      <div class="card">
        <div class="toolbar" style="margin-bottom:14px;">
          <div class="toolbar-group">
            <div class="segmented" role="group" aria-label="Filter by bot">
              <button type="button" class="seg-btn ${state.convBotFilter === "all" ? "active" : ""}" data-conv-bot="all">All Bots</button>
              <button type="button" class="seg-btn ${state.convBotFilter === "alina" ? "active" : ""}" data-conv-bot="alina">Alina Bot</button>
              <button type="button" class="seg-btn ${state.convBotFilter === "ryan" ? "active" : ""}" data-conv-bot="ryan">Ryan Bot</button>
            </div>
            <div class="segmented" role="group" aria-label="Filter by safety status">
              <button type="button" class="seg-btn ${!state.convFlaggedOnly ? "active" : ""}" data-conv-flag="false">All</button>
              <button type="button" class="seg-btn ${state.convFlaggedOnly ? "active" : ""}" data-conv-flag="true">Flagged Only</button>
            </div>
          </div>
          <span class="muted small mono">${d.items.length} conversation(s)</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>Character / Bot</th><th>User</th><th>Vibe &amp; Mood</th><th>Affection</th><th>Lang</th><th class="num">Msgs</th><th>Moderation</th><th>Updated</th><th>Action</th></tr>
            </thead>
            <tbody>${rows || `<tr><td colspan="9" class="empty-state">No conversations match this filter yet.</td></tr>`}</tbody>
          </table>
        </div>
      </div>
    `;

    els.tabContent.querySelectorAll("[data-conv-bot]").forEach((btn) => {
      btn.addEventListener("click", () => { state.convBotFilter = btn.dataset.convBot; renderConversations(); });
    });
    els.tabContent.querySelectorAll("[data-conv-flag]").forEach((btn) => {
      btn.addEventListener("click", () => { state.convFlaggedOnly = btn.dataset.convFlag === "true"; renderConversations(); });
    });
    els.tabContent.querySelectorAll("[data-rel-conv]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const conv = (d.items || []).find((x) => x.id === btn.dataset.relConv);
        if (conv) openRelationshipModal(conv);
      });
    });
    els.tabContent.querySelectorAll("[data-mod-conv]").forEach((btn) => {
      btn.addEventListener("click", () => openModerationModal(btn.dataset.modConv, btn.dataset.modChar));
    });
  }

  function openRelationshipModal(conv) {
    openModal(
      `Bond & Story — ${conv.character_name}`,
      `
        <form id="rel-form" class="form-stack">
          <div class="form-grid-3">
            <label class="field"><span>Dynamic Mode</span>
              <select name="dynamic_mode">
                <option value="romantic" ${(conv.dynamic_mode || "romantic") === "romantic" ? "selected" : ""}>Romantic (GF/BF)</option>
                <option value="playful" ${conv.dynamic_mode === "playful" ? "selected" : ""}>Playful</option>
                <option value="deep" ${conv.dynamic_mode === "deep" ? "selected" : ""}>Deep</option>
                <option value="friendly" ${conv.dynamic_mode === "friendly" ? "selected" : ""}>Friendly</option>
              </select>
            </label>
            <label class="field"><span>Affection (0–100)</span>
              <input type="number" name="affection_score" min="0" max="100" value="${Number(conv.affection_score ?? 20)}" required />
            </label>
            <label class="field"><span>Current Mood</span>
              <input type="text" name="current_mood" maxlength="32" value="${escapeHtml(conv.current_mood || "warm")}" required />
            </label>
          </div>
          <label class="field"><span>Custom Backstory Override</span>
            <textarea name="custom_backstory" maxlength="600" placeholder="e.g. Met on a rainy coffee run and always text late at night...">${escapeHtml(conv.custom_backstory || "")}</textarea>
          </label>
          <div class="modal-actions">
            <button type="button" class="btn ghost" id="rel-cancel">Cancel</button>
            <button type="submit" class="btn primary">Save Relationship</button>
          </div>
        </form>
      `,
      (body) => {
        body.querySelector("#rel-cancel").addEventListener("click", closeModal);
        body.querySelector("#rel-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          try {
            await api(`/api/admin/conversations/${conv.id}/relationship`, {
              method: "PATCH",
              body: JSON.stringify({
                dynamic_mode: fd.get("dynamic_mode"),
                affection_score: Number(fd.get("affection_score")),
                current_mood: fd.get("current_mood"),
                custom_backstory: fd.get("custom_backstory"),
              }),
            });
            toast(`Updated relationship state for ${conv.character_name}.`, "ok");
            closeModal();
            renderConversations();
          } catch (err) {
            toast(err.message, "err");
          }
        });
      }
    );
  }

  function openModerationModal(convId, charName) {
    openModal(
      `Audited Moderation Review — ${charName}`,
      `
        <div class="alert info">Viewing message contents records an entry in the audit log.</div>
        <form id="mod-form" class="form-stack">
          <label class="field"><span>Written reason (min 10 characters)</span><input name="reason" minlength="10" required placeholder="Investigating safety flag or user support request" /></label>
          <div class="modal-actions">
            <button type="button" class="btn ghost" id="mod-cancel">Cancel</button>
            <button type="submit" class="btn primary">Log Access &amp; View</button>
          </div>
        </form>
        <div id="mod-result"></div>
      `,
      (body) => {
        body.querySelector("#mod-cancel").addEventListener("click", closeModal);
        body.querySelector("#mod-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const reason = new FormData(e.target).get("reason");
          try {
            const res = await api(`/api/admin/conversations/${convId}/moderate-view`, {
              method: "POST",
              body: JSON.stringify({ reason }),
            });
            body.querySelector("#mod-form").classList.add("hidden");
            const msgs = res.messages.map((m) => `
              <div class="msg-item">
                <div class="msg-head">
                  <strong class="soft">${escapeHtml(m.role)}</strong>
                  <span class="mono">${escapeHtml(formatDate(m.created_at))}${m.inference_failed ? " · failed" : ""}</span>
                </div>
                <div class="msg-body">${escapeHtml(m.content)}</div>
              </div>
            `).join("");
            body.querySelector("#mod-result").innerHTML = `<div class="msg-list">${msgs || `<div class="empty-state">No messages stored.</div>`}</div>`;
          } catch (err) {
            toast(err.message, "err");
          }
        });
      }
    );
  }

  // ==================== AI & SYSTEM ====================
  let pullPollTimer = null;

  async function renderAI() {
    if (pullPollTimer) {
      clearInterval(pullPollTimer);
      pullPollTimer = null;
    }
    const [d, cat, cfg, backups, groq, wa] = await Promise.all([
      api("/api/admin/ai/settings"),
      api("/api/admin/ai/catalog"),
      api("/api/admin/settings"),
      api("/api/admin/backups"),
      api("/api/admin/ai/groq").catch(() => ({
        mode: "groq_only",
        source: "none",
        key_count: 0,
        masked_keys: [],
        masked_textarea: "",
        primary_model: "openai/gpt-oss-120b",
        fast_model: "openai/gpt-oss-20b",
        active_tier: "tier_1_70b",
        last_model_used: "",
        last_latency_ms: 0,
        active_cooldowns: 0,
        metrics: { total_succeeded: 0, total_failed: 0, total_429: 0, total_ollama_fallbacks: 0 },
      })),
      api("/api/admin/whatsapp/status").catch(() => null),
    ]);
    const h = d.health;
    const installed = h.installed_models || [];
    const recommended = cat.recommended || [];
    const pullState = cat.pull_status || {};
    const g = groq || {};
    const gMetrics = g.metrics || {};
    const groqOnly = g.mode === "groq_only";
    const groqPrimaryShort = String(g.primary_model || "openai/gpt-oss-120b").split("/").pop();
    const groqFastShort = String(g.fast_model || "openai/gpt-oss-20b").split("/").pop();
    const groqTierLabel = g.active_tier === "tier_1_70b"
      ? groqPrimaryShort
      : (g.active_tier === "tier_2_8b" ? groqFastShort : (groqOnly ? groqPrimaryShort : "Ollama Local"));
    const groqActive = g.mode !== "ollama_only";
    const activeModelDisplay = groqActive
      ? `groq/${g.last_model_used || g.primary_model || "openai/gpt-oss-120b"}`
      : (h.active_model || d.primary_model || "None");
    const waConnected = Boolean(wa && wa.reachable && String(wa.status || "").toUpperCase() === "WORKING");
    const waStatusLabel = wa ? (wa.status || (wa.reachable ? "ONLINE" : "OFFLINE")) : "Unavailable";

    const renderPullBanner = (ps) => {
      if (!ps || (!ps.active && ps.status !== "completed" && ps.status !== "failed")) return "";
      if (ps.status === "failed") {
        return `<div class="alert error" style="margin-bottom:14px;">Model pull failed (${escapeHtml(ps.model)}): ${escapeHtml(ps.error || "Unknown error")}</div>`;
      }
      if (ps.status === "completed") {
        return `<div class="alert success" style="margin-bottom:14px;">Model <strong>${escapeHtml(ps.model)}</strong> downloaded locally and ready.</div>`;
      }
      return `
        <div class="pull-status-banner">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
            <strong>Deploying <span class="mono">${escapeHtml(ps.model)}</span></strong>
            <span class="mono small">${escapeHtml(ps.status)} · ${Number(ps.percent || 0)}%</span>
          </div>
          <div class="meter-track"><div class="meter-fill" style="width:${Math.min(100, Number(ps.percent || 0))}%"></div></div>
        </div>
      `;
    };

    els.tabContent.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">${groqActive ? "Groq Cloud Engine" : "Ollama Status"}</div>
          <div class="kpi-value ${groqActive ? (Number(g.key_count || 0) > 0 ? "status-ok" : "status-warn") : (h.ollama_reachable ? "status-ok" : "status-err")}">${groqActive ? `${Number(g.key_count || 0)} Keys` : (h.ollama_reachable ? "Online" : "Offline")}</div>
          <div class="kpi-sub mono truncate">${groqActive ? `${escapeHtml(g.mode === "groq_only" ? "Cloud Only" : "Cloud First")} · ${Number(g.last_latency_ms || 0)} ms` : escapeHtml(h.ollama_host)}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Active Model</div>
          <div class="kpi-value" style="font-size:16px;margin-top:10px;" title="${escapeHtml(activeModelDisplay)}">${escapeHtml(activeModelDisplay.replace("groq/", "").split(":")[0])}</div>
          <div class="kpi-sub mono truncate">${escapeHtml(activeModelDisplay)}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">WhatsApp Bridge</div>
          <div class="kpi-value ${waConnected ? "status-ok" : (wa && wa.reachable ? "status-warn" : "status-err")}" style="font-size:17px;margin-top:8px;">${escapeHtml(waStatusLabel)}</div>
          <div class="kpi-sub mono truncate">${wa ? `${escapeHtml(wa.engine || "BAILEYS")} · ${Number(wa.linked_users || 0)} linked` : "Status unavailable"}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">RAM Available</div>
          <div class="kpi-value ${h.memory_pressure ? "status-warn" : "status-ok"}">${h.resources.ram_available_mb} MB</div>
          <div class="kpi-sub">${h.resources.ram_percent}% used</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Groq Cloud Engine (Multi-Key Round-Robin)</h3>
            <div class="card-sub">Paste your free Groq API keys (one per line) for sub-second replies across Alina, Ryan, Support Bot, and WhatsApp with automatic 429 failover.</div>
          </div>
          <div class="row-actions">
            <span class="mono small ${Number(g.key_count || 0) > 0 ? "status-ok" : "status-warn"}">${Number(g.key_count || 0)} Loaded · ${escapeHtml(groqTierLabel)}</span>
            <button id="groq-test-btn" class="btn secondary small-btn" type="button">Test All Keys</button>
          </div>
        </div>
        <div class="kpi-grid" style="margin-bottom:14px;">
          <div class="kpi-card" style="padding:12px 14px;">
            <div class="kpi-label">Total Loaded Keys</div>
            <div class="kpi-value" style="font-size:20px;">${Number(g.key_count || 0)}</div>
            <div class="kpi-sub mono">Source: ${escapeHtml(g.source || "none")}</div>
          </div>
          <div class="kpi-card" style="padding:12px 14px;">
            <div class="kpi-label">Active Tier</div>
            <div class="kpi-value" style="font-size:16px;margin-top:6px;">${escapeHtml(groqTierLabel)}</div>
            <div class="kpi-sub mono">${Number(g.active_cooldowns || 0)} cooldown(s)</div>
          </div>
          <div class="kpi-card" style="padding:12px 14px;">
            <div class="kpi-label">Last Latency</div>
            <div class="kpi-value" style="font-size:20px;">${Number(g.last_latency_ms || 0)} <span class="muted" style="font-size:13px;">ms</span></div>
            <div class="kpi-sub mono">${g.last_model_used ? escapeHtml(g.last_model_used) : "Waiting for call"}</div>
          </div>
          <div class="kpi-card" style="padding:12px 14px;">
            <div class="kpi-label">Cloud / 429 / Fallback</div>
            <div class="kpi-value" style="font-size:18px;">${Number(gMetrics.total_succeeded || 0)} <span class="muted" style="font-size:13px;">/ ${Number(gMetrics.total_429 || 0)} / ${Number(gMetrics.total_ollama_fallbacks || 0)}</span></div>
            <div class="kpi-sub mono">${g.last_error_code ? `Last: ${escapeHtml(g.last_error_code)}` : "Healthy"}</div>
          </div>
        </div>
        <form id="groq-form" class="form-stack">
          <div class="form-grid-3">
            <label class="field"><span>AI Mode</span>
              <select id="groq-mode-select" name="mode">
                <option value="groq_only" ${g.mode === "groq_only" ? "selected" : ""}>Groq Cloud Only (Recommended — Zero Local RAM)</option>
                <option value="groq_first" ${g.mode === "groq_first" ? "selected" : ""}>Groq Cloud First (Local Ollama Fallback)</option>
                <option value="ollama_only" ${g.mode === "ollama_only" ? "selected" : ""}>Local Ollama Only (Legacy)</option>
              </select>
            </label>
            <label class="field"><span>Tier 1 Model (Companions)</span>
              <input id="groq-primary-model" name="primary_model" type="text" value="${escapeHtml(g.primary_model || "qwen/qwen3.8-27b")}" placeholder="qwen/qwen3.8-27b" required />
            </label>
            <label class="field"><span>Tier 2 Model (Fast / Support)</span>
              <input id="groq-fast-model" name="fast_model" type="text" value="${escapeHtml(g.fast_model || "openai/gpt-oss-120b")}" placeholder="openai/gpt-oss-120b" required />
            </label>
          </div>
          <label class="field">
            <span>Groq API Keys (one per line — stored keys stay masked as <span class="mono">gsk_****abcd</span> and are preserved on save)</span>
            <textarea id="groq-keys-input" name="api_keys_text" rows="5" class="mono" spellcheck="false" autocomplete="off" placeholder="gsk_key_1&#10;gsk_key_2&#10;gsk_key_3&#10;gsk_key_4&#10;gsk_key_5">${escapeHtml(g.masked_textarea || "")}</textarea>
          </label>
          <div class="row-actions">
            <button id="groq-save-btn" type="submit" class="btn primary small-btn">Save Groq Settings</button>
            <button id="groq-clear-btn" type="button" class="btn ghost small-btn">Clear Stored Keys</button>
          </div>
        </form>
        <div id="groq-test-results" style="margin-top:12px;"></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>WhatsApp Bridge (ARM64 Native Baileys)</h3>
            <div class="card-sub">Lightweight Node.js bridge managed by PM2 · Powered directly by the 5-Key Groq Cloud Engine (&lt;1s replies).</div>
          </div>
          <div class="row-actions">
            <span class="mono small ${waConnected ? "status-ok" : "status-warn"}">${escapeHtml(waStatusLabel)}</span>
            <button id="open-bots-wa-btn" type="button" class="btn secondary small-btn">Manage Bots &amp; QR</button>
          </div>
        </div>
        <div class="kpi-grid" style="margin-bottom:0;">
          <div class="kpi-card" style="padding:12px 14px;">
            <div class="kpi-label">Session</div>
            <div class="kpi-value" style="font-size:16px;margin-top:6px;">${escapeHtml((wa && wa.session) || "default")}</div>
            <div class="kpi-sub mono">${escapeHtml((wa && wa.engine) || "BAILEYS")}</div>
          </div>
          <div class="kpi-card" style="padding:12px 14px;">
            <div class="kpi-label">Connected Account</div>
            <div class="kpi-value" style="font-size:15px;margin-top:6px;" title="${escapeHtml((wa && wa.me_id) || "")}">${escapeHtml((wa && wa.me_name) || (waConnected ? "Connected" : "Not paired"))}</div>
            <div class="kpi-sub mono truncate">${escapeHtml((wa && wa.me_id) || "Open Bots & QR to pair")}</div>
          </div>
          <div class="kpi-card" style="padding:12px 14px;">
            <div class="kpi-label">Linked Users</div>
            <div class="kpi-value" style="font-size:20px;">${Number((wa && wa.linked_users) || 0)}</div>
            <div class="kpi-sub mono">${wa && wa.enabled ? "Channel Enabled" : "Check WHATSAPP_ENABLED"}</div>
          </div>
          <div class="kpi-card" style="padding:12px 14px;">
            <div class="kpi-label">Local Ollama</div>
            <div class="kpi-value muted" style="font-size:16px;margin-top:6px;">${groqOnly ? "Disabled" : (h.ollama_reachable ? "Online" : "Offline")}</div>
            <div class="kpi-sub mono">${groqOnly ? "0 MB RAM reserved" : "Fallback enabled"}</div>
          </div>
        </div>
      </div>

      <div class="split-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h3>Live Quick Chat Test</h3>
              <div class="card-sub">Verify Alina, Ryan, or any companion replies naturally in English, Urdu, or Roman Urdu.</div>
            </div>
          </div>
          <form id="test-chat-form" class="form-stack">
            <div class="form-grid-2">
              <label class="field"><span>Companion</span>
                <select id="tc-char-select" name="character_id"></select>
              </label>
              <label class="field"><span>Language</span>
                <select id="tc-lang-select" name="preferred_language">
                  <option value="auto" selected>Auto-detect</option>
                  <option value="roman_ur">Roman Urdu</option>
                  <option value="en">English</option>
                  <option value="ur">Urdu</option>
                </select>
              </label>
            </div>
            <div class="form-grid-2">
              <label class="field"><span>Vibe</span>
                <select name="dynamic_mode">
                  <option value="romantic" selected>Romantic (GF/BF)</option>
                  <option value="playful">Playful</option>
                  <option value="deep">Deep</option>
                  <option value="friendly">Friendly</option>
                </select>
              </label>
              <label class="field"><span>Length</span>
                <select name="response_mode">
                  <option value="short">Short</option>
                  <option value="normal" selected>Normal</option>
                  <option value="detailed">Detailed</option>
                </select>
              </label>
            </div>
            <div class="quick-chip-row">
              <button type="button" class="btn ghost small-btn" data-tc-chip="Kya haal hain jaan?" data-tc-lang="roman_ur">Kya haal hain?</button>
              <button type="button" class="btn ghost small-btn" data-tc-chip="Aaj mera din acha nahi tha" data-tc-lang="roman_ur">Aaj din acha nahi tha</button>
              <button type="button" class="btn ghost small-btn" data-tc-chip="Do you know Ryan?" data-tc-lang="auto">Ask about Ryan</button>
              <button type="button" class="btn ghost small-btn" data-tc-chip="Heyy!" data-tc-lang="en">Hello</button>
            </div>
            <div class="inline-select-row">
              <input id="tc-msg-input" name="message" placeholder="Say hello or test Roman Urdu..." value="Kya haal hain?" required />
              <button type="submit" class="btn primary" id="tc-submit-btn">Test Reply</button>
            </div>
          </form>
          <div id="tc-result" style="margin-top:12px;"></div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h3>SQLite Backups &amp; Ops</h3>
              <div class="card-sub mono">${escapeHtml(cfg.backup_dir)} · ${backups.items.length} archive(s)</div>
            </div>
            <div class="row-actions">
              <button id="open-audit-btn" class="btn ghost small-btn" type="button">Audit Log</button>
              <button id="create-backup-btn" class="btn primary small-btn" type="button">Create Backup</button>
            </div>
          </div>
          <div class="table-wrap" style="margin:0;padding:0;margin-bottom:14px;">
            <table>
              <thead><tr><th>Snapshot</th><th class="num">Size</th><th>Date</th></tr></thead>
              <tbody>
                ${backups.items.slice(0, 4).map((b) => `
                  <tr>
                    <td class="mono small truncate" style="max-width:190px;">${escapeHtml(b.name)}</td>
                    <td class="num small">${formatBytes(b.size_bytes)}</td>
                    <td class="muted small nowrap">${escapeHtml(formatDate(b.created_at))}</td>
                  </tr>`).join("") || `<tr><td colspan="3" class="empty-state" style="padding:14px;">No backups yet.</td></tr>`}
              </tbody>
            </table>
          </div>
          <form id="sys-settings-form" class="form-stack">
            <div class="form-grid-2">
              <label class="field"><span>Public URL (HTTPS webhooks)</span><input name="public_base_url" value="${escapeHtml(cfg.public_base_url)}" placeholder="https://fx.ahsanali.bond" /></label>
              <label class="field"><span>Support Contact</span><input name="support_contact" placeholder="@luvora_support" /></label>
            </div>
            <div><button type="submit" class="btn secondary small-btn">Save URL &amp; Support</button></div>
          </form>
        </div>
      </div>

      <div class="card">
        <details class="details-box" ${groqOnly ? "" : "open"}>
          <summary style="cursor:pointer;font-weight:600;">Legacy Local Ollama Models &amp; Speed Profiles ${groqOnly ? "(Disabled — Groq Cloud Only Active)" : "(Fallback Active)"}</summary>
          <div style="margin-top:14px;">
            <div class="card-head" style="padding-left:0;padding-right:0;">
              <div>
                <h3>One-Click Speed Profiles (Local Ollama)</h3>
                <div class="card-sub">Only used if you switch AI Mode back to Groq First or Local Ollama Only.</div>
              </div>
              <button id="ai-warmup-btn" class="btn secondary small-btn" type="button">Warm Up Active Model</button>
            </div>
            <div class="preset-grid">
              ${AI_PRESETS.map((p, idx) => `
                <button type="button" class="preset-btn ${d.primary_model === p.model ? "active" : ""}" data-preset="${idx}">
                  <div class="preset-title">${escapeHtml(p.label)}</div>
                  <div class="preset-meta">${escapeHtml(p.model)}</div>
                  <div class="muted small">${escapeHtml(p.desc)}</div>
                </button>
              `).join("")}
            </div>
            <details class="details-box" style="margin-top:14px;">
              <summary>Manual Ollama Model Override</summary>
              <form id="ai-form" class="form-stack">
                <div class="form-grid-2">
                  <label class="field"><span>Primary Model</span>
                    <select id="primary-model-select" name="primary_model_select">
                      ${Array.from(new Set([d.primary_model, ...installed, ...recommended.map((m) => m.tag)].filter(Boolean))).map((m) => `<option value="${escapeHtml(m)}" ${m === d.primary_model ? "selected" : ""}>${escapeHtml(m)}${installed.includes(m) ? " ✓" : ""}</option>`).join("")}
                      <option value="__custom__">Custom tag…</option>
                    </select>
                    <div id="primary-custom-wrap" class="custom-model-wrap hidden">
                      <input id="primary-model-custom" type="text" placeholder="e.g. llama3.2:1b-instruct-q4_K_M" value="${escapeHtml(d.primary_model)}" />
                    </div>
                  </label>
                  <label class="field"><span>Fallback Model</span>
                    <select id="fallback-model-select" name="fallback_model_select">
                      ${Array.from(new Set([d.fallback_model, ...installed, ...recommended.map((m) => m.tag)].filter(Boolean))).map((m) => `<option value="${escapeHtml(m)}" ${m === d.fallback_model ? "selected" : ""}>${escapeHtml(m)}${installed.includes(m) ? " ✓" : ""}</option>`).join("")}
                      <option value="__custom__">Custom tag…</option>
                    </select>
                    <div id="fallback-custom-wrap" class="custom-model-wrap hidden">
                      <input id="fallback-model-custom" type="text" placeholder="e.g. qwen2.5:1.5b-instruct-q4_K_M" value="${escapeHtml(d.fallback_model)}" />
                    </div>
                  </label>
                </div>
                <div class="form-grid-3">
                  <label class="field"><span>Creativity (Temp)</span><div class="input-affix"><input type="number" step="0.05" min="0" max="2" name="temperature" value="${d.temperature}" /><span class="input-affix-tag">temp</span></div></label>
                  <label class="field"><span>Max Tokens</span><div class="input-affix"><input type="number" min="64" max="512" name="max_tokens" value="${d.max_tokens}" /><span class="input-affix-tag">tok</span></div></label>
                  <label class="field"><span>Context Window</span><div class="input-affix"><input type="number" min="512" max="4096" name="num_ctx" value="${d.num_ctx}" /><span class="input-affix-tag">ctx</span></div></label>
                </div>
                <div><button type="submit" class="btn primary small-btn">Apply Custom Override</button></div>
              </form>
            </details>
            <div class="card-head" style="padding-left:0;padding-right:0;margin-top:16px;">
              <div>
                <h3>Local Model Library</h3>
                <div class="card-sub">Optional local Ollama models (removed by <span class="mono">scripts/cleanup_local_models.sh</span>).</div>
              </div>
              <form id="custom-pull-form" class="inline-select-row">
                <input id="custom-pull-tag" type="text" style="width:230px;" placeholder="e.g. llama3.2:1b-instruct-q4_K_M" required />
                <button type="submit" class="btn secondary small-btn">Pull Tag</button>
              </form>
            </div>
            <div id="pull-banner-wrap">${renderPullBanner(pullState)}</div>
            <div class="model-catalog-grid">
              ${recommended.map((m) => `
                <div class="model-card">
                  <div>
                    <div class="model-card-head">
                      <div class="model-card-title">${escapeHtml(m.label)}</div>
                      <span class="small mono ${m.installed ? "status-ok" : "muted"}">${m.installed ? "Installed" : escapeHtml(m.speed)}</span>
                    </div>
                    <div class="model-card-tag">${escapeHtml(m.tag)}</div>
                    <p class="muted small" style="margin:6px 0 0;">${escapeHtml(m.strength)}</p>
                  </div>
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding-top:6px;border-top:1px solid var(--border);">
                    <span class="mono small muted">${escapeHtml(m.ram)}</span>
                    ${m.installed
                      ? `<div class="row-actions">
                           <button type="button" class="btn secondary small-btn" data-use-model="${escapeHtml(m.tag)}">Activate</button>
                           <button type="button" class="btn ghost small-btn" data-warm-model="${escapeHtml(m.tag)}">Warm</button>
                         </div>`
                      : `<button type="button" class="btn primary small-btn" data-pull-model="${escapeHtml(m.tag)}">Install</button>`}
                  </div>
                </div>`).join("")}
            </div>
          </div>
        </details>
      </div>
    `;

    const openBotsWaBtn = document.getElementById("open-bots-wa-btn");
    if (openBotsWaBtn) {
      openBotsWaBtn.addEventListener("click", () => {
        const navBtn = document.querySelector('.nav-item[data-tab="bots"]');
        if (navBtn) navBtn.click();
      });
    }

    document.getElementById("groq-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("groq-save-btn");
      btn.disabled = true;
      btn.textContent = "Saving...";
      try {
        const res = await api("/api/admin/ai/groq", {
          method: "PUT",
          body: JSON.stringify({
            mode: document.getElementById("groq-mode-select").value,
            primary_model: document.getElementById("groq-primary-model").value.trim(),
            fast_model: document.getElementById("groq-fast-model").value.trim(),
            api_keys_text: document.getElementById("groq-keys-input").value,
          }),
        });
        const count = (res.groq && res.groq.key_count) || 0;
        toast(`Saved Groq settings (${count} key(s) loaded).`, "ok");
        renderAI();
      } catch (err) {
        toast(err.message, "err");
        btn.disabled = false;
        btn.textContent = "Save Groq Settings";
      }
    });

    document.getElementById("groq-clear-btn").addEventListener("click", async () => {
      try {
        await api("/api/admin/ai/groq", {
          method: "PUT",
          body: JSON.stringify({
            mode: document.getElementById("groq-mode-select").value,
            primary_model: document.getElementById("groq-primary-model").value.trim(),
            fast_model: document.getElementById("groq-fast-model").value.trim(),
            clear_keys: true,
          }),
        });
        toast("Cleared stored Groq keys.", "ok");
        renderAI();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("groq-test-btn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const out = document.getElementById("groq-test-results");
      btn.disabled = true;
      btn.textContent = "Testing...";
      out.innerHTML = `<div class="muted small">Testing Groq API keys in parallel...</div>`;
      try {
        const res = await api("/api/admin/ai/groq/test", {
          method: "POST",
          body: JSON.stringify({
            api_keys_text: document.getElementById("groq-keys-input").value,
          }),
        });
        if (res.groq) {
          const pInp = document.getElementById("groq-primary-model");
          const fInp = document.getElementById("groq-fast-model");
          if (pInp && res.groq.primary_model) pInp.value = res.groq.primary_model;
          if (fInp && res.groq.fast_model) fInp.value = res.groq.fast_model;
        }
        const rows = res.results || [];
        if (!rows.length) {
          out.innerHTML = `<div class="alert warn">No Groq API keys entered or stored yet.</div>`;
        } else {
          const statusLabel = (s) => {
            if (s === "valid") return `<span class="status-ok mono">Valid</span>`;
            if (s === "rate_limited") return `<span class="status-warn mono">Rate-Limited</span>`;
            if (s === "invalid") return `<span class="status-err mono">Invalid</span>`;
            return `<span class="status-err mono">Error</span>`;
          };
          out.innerHTML = `
            <div class="small muted" style="margin-bottom:6px;">
              Tested ${Number(res.total || 0)} key(s): <strong class="status-ok">${Number(res.valid || 0)} valid</strong>,
              <strong class="status-warn">${Number(res.rate_limited || 0)} rate-limited</strong>,
              <strong class="status-err">${Number(res.invalid || 0)} invalid</strong>.
            </div>
            <div class="table-wrap" style="margin:0;padding:0;">
              <table>
                <thead><tr><th>#</th><th>Key</th><th>Status</th><th class="num">Latency</th><th>Detail</th></tr></thead>
                <tbody>
                  ${rows.map((r) => `
                    <tr>
                      <td class="mono small">${Number(r.index || 0)}</td>
                      <td class="mono small">${escapeHtml(r.masked || "****")}</td>
                      <td>${statusLabel(r.status)}</td>
                      <td class="num mono small">${Number(r.latency_ms || 0)} ms</td>
                      <td class="muted small">${escapeHtml(r.detail || "")}</td>
                    </tr>`).join("")}
                </tbody>
              </table>
            </div>
          `;
        }
      } catch (err) {
        out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
      } finally {
        btn.disabled = false;
        btn.textContent = "Test All Keys";
      }
    });

    const startPullPolling = () => {
      if (pullPollTimer) return;
      pullPollTimer = setInterval(async () => {
        if (state.activeTab !== "ai") {
          clearInterval(pullPollTimer);
          pullPollTimer = null;
          return;
        }
        try {
          const ps = await api("/api/admin/ai/pull-status");
          const wrap = document.getElementById("pull-banner-wrap");
          if (wrap) wrap.innerHTML = renderPullBanner(ps);
          if (!ps.active) {
            clearInterval(pullPollTimer);
            pullPollTimer = null;
            if (ps.status === "completed") {
              toast(`Deployed ${ps.model} locally.`, "ok");
              renderAI();
            }
          }
        } catch {
          clearInterval(pullPollTimer);
          pullPollTimer = null;
        }
      }, 2000);
    };

    if (pullState && pullState.active) startPullPolling();

    const triggerModelPull = async (tag) => {
      try {
        const ps = await api("/api/admin/ai/pull", {
          method: "POST",
          body: JSON.stringify({ model: tag }),
        });
        const wrap = document.getElementById("pull-banner-wrap");
        if (wrap) wrap.innerHTML = renderPullBanner(ps);
        toast(`Downloading ${tag}...`, "ok");
        startPullPolling();
      } catch (err) {
        toast(err.message, "err");
      }
    };

    els.tabContent.querySelectorAll("[data-pull-model]").forEach((btn) => {
      btn.addEventListener("click", () => triggerModelPull(btn.dataset.pullModel));
    });
    document.getElementById("custom-pull-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const tag = document.getElementById("custom-pull-tag").value.trim();
      if (tag) triggerModelPull(tag);
    });

    api("/api/admin/characters").then((cd) => {
      const sel = document.getElementById("tc-char-select");
      if (!sel) return;
      sel.innerHTML = (cd.items || []).map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}</option>`).join("");
    }).catch(() => {});

    els.tabContent.querySelectorAll("[data-tc-chip]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const msgInput = document.getElementById("tc-msg-input");
        const langSel = document.getElementById("tc-lang-select");
        if (msgInput) {
          msgInput.value = chip.dataset.tcChip;
          msgInput.focus();
        }
        if (langSel && chip.dataset.tcLang) langSel.value = chip.dataset.tcLang;
      });
    });

    document.getElementById("test-chat-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const btn = document.getElementById("tc-submit-btn");
      const out = document.getElementById("tc-result");
      btn.disabled = true;
      btn.textContent = "Thinking...";
      out.innerHTML = `<div class="muted small">Generating reply...</div>`;
      try {
        const res = await api("/api/admin/ai/test-chat", {
          method: "POST",
          body: JSON.stringify({
            character_id: fd.get("character_id"),
            preferred_language: fd.get("preferred_language"),
            dynamic_mode: fd.get("dynamic_mode"),
            response_mode: fd.get("response_mode"),
            message: fd.get("message"),
          }),
        });
        out.innerHTML = `
          <div class="msg-item">
            <div class="msg-head">
              <strong>${escapeHtml(res.character || "Reply")} · ${escapeHtml(res.detected_language || "")} · ${escapeHtml(res.dynamic_mode || "romantic")}</strong>
              <span class="mono">${res.latency_ms} ms · ${escapeHtml(res.model_used || "—")}</span>
            </div>
            <div class="msg-body">${escapeHtml(res.reply)}</div>
          </div>
        `;
      } catch (err) {
        out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
      } finally {
        btn.disabled = false;
        btn.textContent = "Test Reply";
      }
    });

    document.getElementById("ai-warmup-btn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Warming up...";
      try {
        const res = await api("/api/admin/ai/warmup", { method: "POST" });
        if (res.ok) toast(`Warmed ${res.model} in ${res.latency_ms} ms.`, "ok");
        else toast(`Warmup failed: ${res.error}`, "err");
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "Warm Up Active Model";
      }
    });

    els.tabContent.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const p = AI_PRESETS[Number(btn.dataset.preset)];
        try {
          await api("/api/admin/ai/settings", {
            method: "PATCH",
            body: JSON.stringify({
              primary_model: p.model,
              fallback_model: p.fallback,
              num_ctx: p.num_ctx,
              max_tokens: p.max_tokens,
              temperature: p.temperature,
              top_p: 0.9,
              concurrency_limit: 1,
              queue_max_size: 10,
            }),
          });
          toast(`Applied ${p.label} profile.`, "ok");
          renderAI();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    els.tabContent.querySelectorAll("[data-use-model]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api("/api/admin/ai/settings", {
            method: "PATCH",
            body: JSON.stringify({ primary_model: btn.dataset.useModel }),
          });
          toast(`Primary model set to ${btn.dataset.useModel}.`, "ok");
          renderAI();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    els.tabContent.querySelectorAll("[data-warm-model]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          const res = await api(`/api/admin/ai/warmup?model=${encodeURIComponent(btn.dataset.warmModel)}`, { method: "POST" });
          if (res.ok) toast(`Warmed ${res.model} (${res.latency_ms} ms).`, "ok");
          else toast(`Warmup error: ${res.error}`, "err");
        } catch (err) {
          toast(err.message, "err");
        } finally {
          btn.disabled = false;
        }
      });
    });

    const bindCustomModelToggle = (selectId, wrapId) => {
      const sel = document.getElementById(selectId);
      const wrap = document.getElementById(wrapId);
      if (!sel || !wrap) return;
      sel.addEventListener("change", () => wrap.classList.toggle("hidden", sel.value !== "__custom__"));
    };
    bindCustomModelToggle("primary-model-select", "primary-custom-wrap");
    bindCustomModelToggle("fallback-model-select", "fallback-custom-wrap");

    document.getElementById("ai-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const pSel = document.getElementById("primary-model-select").value;
      const fSel = document.getElementById("fallback-model-select").value;
      const primaryModel = pSel === "__custom__" ? document.getElementById("primary-model-custom").value.trim() : pSel;
      const fallbackModel = fSel === "__custom__" ? document.getElementById("fallback-model-custom").value.trim() : fSel;
      try {
        await api("/api/admin/ai/settings", {
          method: "PATCH",
          body: JSON.stringify({
            primary_model: primaryModel,
            fallback_model: fallbackModel,
            temperature: Number(fd.get("temperature")),
            max_tokens: Number(fd.get("max_tokens")),
            num_ctx: Number(fd.get("num_ctx")),
          }),
        });
        toast("Custom AI settings applied.", "ok");
        renderAI();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("create-backup-btn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const info = await api("/api/admin/backups/create", { method: "POST" });
        toast(`Saved backup ${info.name}.`, "ok");
        renderAI();
      } catch (err) {
        toast(err.message, "err");
        btn.disabled = false;
      }
    });

    document.getElementById("sys-settings-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const values = { public_base_url: String(fd.get("public_base_url") || "").trim() };
      const support = String(fd.get("support_contact") || "").trim();
      if (support) values.support_contact = support;
      try {
        await api("/api/admin/settings", { method: "PATCH", body: JSON.stringify({ values }) });
        toast("Settings saved.", "ok");
        renderAI();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("open-audit-btn").addEventListener("click", openAuditModal);
  }

  async function openAuditModal() {
    openModal("Recent Admin Activity", `<div class="muted small">Loading audit log...</div>`);
    try {
      const data = await api("/api/admin/audit-logs?limit=40");
      els.modalBody.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span class="muted small">${data.items.length} recent record(s)</span>
          <a class="btn ghost small-btn" href="/api/admin/audit-logs/export-csv" download="luvora-audit-logs.csv">Export CSV</a>
        </div>
        <div class="table-wrap" style="margin:0;padding:0;">
          <table>
            <thead><tr><th>Time</th><th>Action</th><th>Target</th></tr></thead>
            <tbody>
              ${data.items.map((l) => `
                <tr>
                  <td class="muted small nowrap">${escapeHtml(formatDate(l.created_at))}</td>
                  <td class="mono small">${escapeHtml(l.action)}</td>
                  <td class="mono small muted">${escapeHtml(l.target_type || "—")}${l.target_id ? ` / ${escapeHtml(String(l.target_id).slice(0, 14))}` : ""}</td>
                </tr>`).join("") || `<tr><td colspan="3" class="empty-state">No audit logs yet.</td></tr>`}
            </tbody>
          </table>
        </div>
      `;
    } catch (err) {
      els.modalBody.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
    }
  }

  // ==================== REAL-TIME .TXT TRAINING STUDIO ====================
  async function renderTraining() {
    if (state.trainingSubTab === "support_kb") {
      const kb = await api("/api/admin/support/knowledge");
      els.tabContent.innerHTML = `
        <div class="subtab-bar" role="tablist" aria-label="Training Studio sections">
          <button type="button" class="subtab-btn" data-tr-subtab="library"><span>.txt Files &amp; Retrieval</span></button>
          <button type="button" class="subtab-btn active" data-tr-subtab="support_kb"><span>Support Bot AI Knowledge &amp; Persona</span></button>
        </div>
        <div class="split-2">
          <div class="card">
            <div class="card-head">
              <div>
                <h3>Support Bot AI FAQ &amp; Billing Knowledge Base</h3>
                <div class="card-sub">Edit official English, Urdu (اردو), and Roman Urdu answers used live by the Support Bot AI.</div>
              </div>
            </div>
            <form id="sup-kb-form" class="form-stack">
              <label class="field">
                <span>Support Agent Persona &amp; Tone</span>
                <input name="persona_note" value="${escapeHtml(kb.persona_note || "")}" placeholder="Friendly, concise, helpful customer support agent." />
              </label>
              <label class="field">
                <span>Trilingual FAQ &amp; Policies (EN / Roman Urdu / اردو)</span>
                <textarea name="knowledge_text" rows="12" maxlength="8000">${escapeHtml(kb.knowledge_text || "")}</textarea>
              </label>
              <button type="submit" class="btn primary">Save Support Bot Knowledge</button>
            </form>
          </div>
          <div class="card">
            <div class="card-head">
              <div>
                <h3>Test Support Bot AI Reply (Live)</h3>
                <div class="card-sub">Preview exact replies grounded in live plans, payment accounts, and your FAQ knowledge above.</div>
              </div>
            </div>
            <form id="sup-kb-test-form" class="form-stack">
              <label class="field">
                <span>Test User Question</span>
                <textarea id="sup-test-msg" rows="3" placeholder="e.g. Easypaisa se payment kaise karni ha? / How do I upgrade? / ادائیگی کا طریقہ بتائیں"></textarea>
              </label>
              <div class="quick-chip-row">
                <button type="button" class="btn ghost small-btn" data-sup-sample="Easypaisa se payment kaise karni ha?">Roman Urdu</button>
                <button type="button" class="btn ghost small-btn" data-sup-sample="How much is the Premium plan and how do I pay?">English</button>
                <button type="button" class="btn ghost small-btn" data-sup-sample="ادائیگی اور ایکٹیویشن کا طریقہ کیا ہے؟">Urdu</button>
              </div>
              <button type="submit" class="btn secondary" id="sup-test-btn">Run Live Support Reply</button>
            </form>
            <div id="sup-test-out" style="margin-top:12px;"></div>
          </div>
        </div>
      `;
      els.tabContent.querySelectorAll("[data-tr-subtab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.trainingSubTab = btn.dataset.trSubtab || "library";
          renderTraining();
        });
      });
      els.tabContent.querySelectorAll("[data-sup-sample]").forEach((btn) => {
        btn.addEventListener("click", () => {
          document.getElementById("sup-test-msg").value = btn.dataset.supSample || "";
        });
      });
      document.getElementById("sup-kb-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        try {
          await api("/api/admin/support/knowledge", {
            method: "PATCH",
            body: JSON.stringify({
              persona_note: fd.get("persona_note"),
              knowledge_text: fd.get("knowledge_text"),
            }),
          });
          toast("Support Bot FAQ knowledge saved live.", "ok");
        } catch (err) {
          toast(err.message, "err");
        }
      });
      document.getElementById("sup-kb-test-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const msg = (document.getElementById("sup-test-msg").value || "").trim();
        const out = document.getElementById("sup-test-out");
        const btn = document.getElementById("sup-test-btn");
        if (!msg) return;
        btn.disabled = true;
        btn.textContent = "Generating...";
        try {
          const res = await api("/api/admin/support/test-reply", {
            method: "POST",
            body: JSON.stringify({ message: msg }),
          });
          out.innerHTML = `
            <div class="msg-item">
              <div class="msg-head"><strong>Support AI (${escapeHtml(res.language)})</strong><span class="mono small">${escapeHtml(res.model_used)} · ${res.latency_ms}ms</span></div>
              <div class="msg-body">${escapeHtml(res.reply)}</div>
            </div>
          `;
        } catch (err) {
          out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
        } finally {
          btn.disabled = false;
          btn.textContent = "Run Live Support Reply";
        }
      });
      return;
    }

    const data = await api(`/api/admin/training/documents?bot_key=${encodeURIComponent(state.trainingBotFilter || "all_filter")}`);
    const docs = data.items || [];
    const sum = data.summary || { total_documents: 0, enabled_documents: 0, total_chunks: 0, total_hits: 0 };

    els.tabContent.innerHTML = `
      <div class="subtab-bar" role="tablist" aria-label="Training Studio sections">
        <button type="button" class="subtab-btn active" data-tr-subtab="library"><span>.txt Files &amp; Retrieval</span></button>
        <button type="button" class="subtab-btn" data-tr-subtab="support_kb"><span>Support Bot AI Knowledge &amp; Persona</span></button>
      </div>
      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">Visible Files</div><div class="kpi-value">${sum.total_documents}</div><div class="kpi-sub">${sum.enabled_documents} active in real time</div></div>
        <div class="kpi-card"><div class="kpi-label">Indexed Snippets</div><div class="kpi-value">${sum.total_chunks}</div><div class="kpi-sub">Dialogue pairs &amp; knowledge chunks</div></div>
        <div class="kpi-card"><div class="kpi-label">Real-Time Fetches</div><div class="kpi-value">${sum.total_hits}</div><div class="kpi-sub">Live matches injected into chats</div></div>
        <div class="kpi-card"><div class="kpi-label">Supported Formats</div><div class="kpi-value" style="font-size:18px;">.TXT · .MD · .CSV</div><div class="kpi-sub">Zero restart required</div></div>
      </div>

      <div class="split-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h3>Upload .txt Training File (Real-Time)</h3>
              <div class="card-sub">Supports <span class="mono">User: / Alina: / Ryan: / Q: / A:</span> pairs or plain Roman Urdu &amp; English knowledge notes.</div>
            </div>
          </div>
          <form id="training-upload-form" class="form-stack">
            <label class="drop-zone" id="training-drop-zone" for="training-file-input">
              <strong style="font-size:13.5px;">Click to choose a .txt / .md / .csv file or drag &amp; drop here</strong>
              <span id="training-file-label" class="muted small">No file selected · Max 1.5 MB UTF-8</span>
              <input id="training-file-input" type="file" name="file" accept=".txt,.md,.csv,text/plain" style="display:none;" />
            </label>
            <div class="form-grid-2">
              <label class="field">
                <span>Title (optional)</span>
                <input name="title" placeholder="e.g. Alina Roman Urdu Romance Pack" />
              </label>
              <label class="field">
                <span>Target Bot</span>
                <select name="bot_key">
                  <option value="all" selected>All Bots (Shared)</option>
                  <option value="alina">Alina Bot Only</option>
                  <option value="ryan">Ryan Bot Only</option>
                  <option value="support">Support Bot FAQ</option>
                </select>
              </label>
            </div>
            <div class="form-grid-2">
              <label class="field">
                <span>Training Type</span>
                <select name="category">
                  <option value="dialogue" selected>Dialogue Examples (User / Bot)</option>
                  <option value="style">Tone &amp; Slang Style Guide</option>
                  <option value="knowledge">Companion Lore &amp; Facts</option>
                  <option value="faq">Support &amp; Pricing FAQ</option>
                </select>
              </label>
              <label class="field">
                <span>Priority (1–10)</span>
                <input type="number" name="priority" min="1" max="10" value="7" />
              </label>
            </div>
            <button type="submit" class="btn primary" id="training-upload-btn">Upload &amp; Activate Immediately</button>
          </form>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h3>Quick Paste Training &amp; Live Fetch Tester</h3>
              <div class="card-sub">Paste training lines directly or test what the bot fetches for any user message.</div>
            </div>
            <button type="button" class="btn ghost small-btn" id="training-fill-sample">Fill Sample Format</button>
          </div>
          <form id="training-paste-form" class="form-stack" style="margin-bottom:16px;">
            <div class="form-grid-3">
              <label class="field"><span>Title</span><input id="paste-title" name="title" placeholder="Roman Urdu Lines" required /></label>
              <label class="field"><span>Bot</span>
                <select id="paste-bot" name="bot_key">
                  <option value="alina">Alina Bot</option>
                  <option value="ryan">Ryan Bot</option>
                  <option value="all">All Bots</option>
                  <option value="support">Support Bot</option>
                </select>
              </label>
              <label class="field"><span>Type</span>
                <select id="paste-cat" name="category">
                  <option value="dialogue">Dialogue</option>
                  <option value="style">Style</option>
                  <option value="faq">FAQ</option>
                  <option value="knowledge">Knowledge</option>
                </select>
              </label>
            </div>
            <label class="field">
              <span>Training Lines</span>
              <textarea id="paste-raw-text" name="raw_text" rows="4" placeholder="User: Kya kar rahi ho jaan?&#10;Alina: Bas tumhara hi wait kar rahi thi, sunao din kaisa guzra?&#10;&#10;User: Mood off hai&#10;Alina: Arey idhar aao, kya hua? Sab choro mujhe batao..." required></textarea>
            </label>
            <button type="submit" class="btn secondary small-btn">Save Pasted Training</button>
          </form>

          <form id="training-test-form" class="form-stack" style="padding-top:12px;border-top:1px solid var(--border);">
            <div style="font-weight:600;font-size:13px;">Test Real-Time Fetch</div>
            <div class="inline-select-row">
              <select name="bot_key" style="width:130px;flex-shrink:0;">
                <option value="alina">Alina</option>
                <option value="ryan">Ryan</option>
                <option value="support">Support</option>
              </select>
              <input name="query" placeholder="Type message (e.g. mood off hai, payment info)..." required />
              <button type="submit" class="btn primary small-btn">Test Fetch</button>
            </div>
            <div id="training-test-result"></div>
          </form>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Active Real-Time Training Library</h3>
            <div class="card-sub">Toggle files on/off, inspect extracted chunks, or delete anytime — takes effect on the very next Telegram reply.</div>
          </div>
          <div class="segmented" role="group" aria-label="Filter training files by bot">
            <button type="button" class="seg-btn ${state.trainingBotFilter === "all_filter" ? "active" : ""}" data-tr-filter="all_filter">All Files</button>
            <button type="button" class="seg-btn ${state.trainingBotFilter === "all" ? "active" : ""}" data-tr-filter="all">Shared</button>
            <button type="button" class="seg-btn ${state.trainingBotFilter === "alina" ? "active" : ""}" data-tr-filter="alina">Alina</button>
            <button type="button" class="seg-btn ${state.trainingBotFilter === "ryan" ? "active" : ""}" data-tr-filter="ryan">Ryan</button>
            <button type="button" class="seg-btn ${state.trainingBotFilter === "support" ? "active" : ""}" data-tr-filter="support">Support</button>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Document</th>
                <th>Target Bot</th>
                <th>Type</th>
                <th class="num">Priority</th>
                <th class="num">Chunks</th>
                <th class="num">Hits</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              ${docs.map((doc) => `
                <tr>
                  <td>
                    <div style="font-weight:600;">${escapeHtml(doc.title)}</div>
                    <div class="muted small mono">${escapeHtml(doc.filename)} · ${formatBytes(doc.file_size_bytes)}</div>
                  </td>
                  <td><span class="badge-chip accent">${escapeHtml(botLabel(doc.bot_key))}</span></td>
                  <td><span class="badge-chip">${escapeHtml(doc.category)}</span></td>
                  <td class="num mono">${doc.priority}/10</td>
                  <td class="num mono">${doc.chunk_count}</td>
                  <td class="num mono">${doc.total_hits}</td>
                  <td><span class="${doc.is_enabled ? "status-ok" : "status-err"}">${doc.is_enabled ? "Active" : "Paused"}</span></td>
                  <td>
                    <div class="row-actions">
                      <button type="button" class="btn ghost small-btn" data-doc-chunks="${escapeHtml(doc.id)}">Chunks</button>
                      <button type="button" class="btn secondary small-btn" data-doc-toggle="${escapeHtml(doc.id)}" data-doc-next="${!doc.is_enabled}">${doc.is_enabled ? "Pause" : "Enable"}</button>
                      <button type="button" class="btn danger small-btn" data-doc-delete="${escapeHtml(doc.id)}" data-doc-title="${escapeHtml(doc.title)}">Delete</button>
                    </div>
                  </td>
                </tr>
              `).join("") || `<tr><td colspan="8" class="empty-state">No training files match this filter yet.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;

    els.tabContent.querySelectorAll("[data-tr-subtab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.trainingSubTab = btn.dataset.trSubtab || "library";
        renderTraining();
      });
    });

    els.tabContent.querySelectorAll("[data-tr-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.trainingBotFilter = btn.dataset.trFilter || "all_filter";
        renderTraining();
      });
    });

    document.getElementById("training-fill-sample").addEventListener("click", () => {
      const botVal = document.getElementById("paste-bot").value;
      const titleEl = document.getElementById("paste-title");
      const textEl = document.getElementById("paste-raw-text");
      if (botVal === "support") {
        titleEl.value = titleEl.value || "Support Payment & Subscription FAQ";
        document.getElementById("paste-cat").value = "faq";
        textEl.value = "Q: Payment karne ke baad kitni der mein plan active hota hai?\nA: Jaise hi aap Payment Reference / TRX ID bhejte hain, verification ke baad 5-15 minute mein aapka plan active ho jata hai.\n\nQ: Promo code kaise use karein?\nA: Redeem Promo button dabayein ya /redeem CODE likh kar bhej dein.";
      } else if (botVal === "ryan") {
        titleEl.value = titleEl.value || "Ryan Natural Roman Urdu & Care Pack";
        textEl.value = "User: Thak gaya hoon aaj\nRyan: Arey yaar idhar aao, thoda relax karo. Chai peeli ya abhi kaam mein phase ho? Main yahin hoon batao kya scene hai.\n\nUser: Miss me?\nRyan: Hamesha yaar, tu msg na kare toh din adhoora sa lagta hai.";
      } else {
        titleEl.value = titleEl.value || "Alina Natural Roman Urdu & Warmth Pack";
        textEl.value = "User: Kya kar rahi ho?\nAlina: Bas tumhare msg ka hi wait kar rahi thi jaan, sunao aaj ka din kaisa guzra?\n\nUser: Mood off hai\nAlina: Arey kya hua batao mujhe, sab choro idhar aao — main hoon na tumhare paas.";
      }
      toast("Sample training template filled.", "ok");
    });

    const fileInput = document.getElementById("training-file-input");
    const fileLabel = document.getElementById("training-file-label");
    const dropZone = document.getElementById("training-drop-zone");

    fileInput.addEventListener("change", () => {
      const f = fileInput.files && fileInput.files[0];
      fileLabel.textContent = f ? `${f.name} (${formatBytes(f.size)})` : "No file selected · Max 1.5 MB UTF-8";
    });
    ["dragenter", "dragover"].forEach((ev) => {
      dropZone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropZone.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      dropZone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropZone.classList.remove("dragover");
      });
    });
    dropZone.addEventListener("drop", (e) => {
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        fileInput.files = e.dataTransfer.files;
        const f = e.dataTransfer.files[0];
        fileLabel.textContent = `${f.name} (${formatBytes(f.size)})`;
      }
    });

    document.getElementById("training-upload-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!fileInput.files || !fileInput.files[0]) {
        toast("Please pick a .txt, .md, or .csv file first.", "err");
        return;
      }
      const btn = document.getElementById("training-upload-btn");
      btn.disabled = true;
      btn.textContent = "Indexing...";
      try {
        const fd = new FormData(e.target);
        const res = await api("/api/admin/training/upload", { method: "POST", body: fd });
        toast(`Indexed '${res.title}' (${res.chunk_count} snippets) — active immediately!`, "ok");
        renderTraining();
      } catch (err) {
        toast(err.message, "err");
        btn.disabled = false;
        btn.textContent = "Upload & Activate Immediately";
      }
    });

    document.getElementById("training-paste-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await api("/api/admin/training/text", {
          method: "POST",
          body: JSON.stringify({
            title: fd.get("title"),
            bot_key: fd.get("bot_key"),
            category: fd.get("category"),
            raw_text: fd.get("raw_text"),
          }),
        });
        toast(`Saved '${res.title}' (${res.chunk_count} chunks).`, "ok");
        renderTraining();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    document.getElementById("training-test-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const out = document.getElementById("training-test-result");
      try {
        const res = await api("/api/admin/training/test-fetch", {
          method: "POST",
          body: JSON.stringify({ bot_key: fd.get("bot_key"), query: fd.get("query") }),
        });
        if (!res.matches || !res.matches.length) {
          out.innerHTML = `<div class="alert info">No matching training snippets found for that message yet.</div>`;
        } else {
          out.innerHTML = res.matches.map((m) => `
            <div class="msg-item" style="margin-top:8px;">
              <div class="msg-head">
                <strong>${escapeHtml(m.document_title)} · ${escapeHtml(botLabel(m.bot_key))} (${escapeHtml(m.category)})</strong>
                <span class="mono status-ok">Score ${m.score}</span>
              </div>
              <div class="msg-body">${escapeHtml(m.content)}</div>
            </div>
          `).join("");
        }
      } catch (err) {
        out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
      }
    });

    els.tabContent.querySelectorAll("[data-doc-chunks]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        openModal("Training Snippets", `<div class="muted small">Loading chunks...</div>`);
        try {
          const d = await api(`/api/admin/training/documents/${btn.dataset.docChunks}/chunks`);
          els.modalBody.innerHTML = `
            <div class="muted small"><strong>${escapeHtml(d.document.title)}</strong> (${d.items.length} chunk(s))</div>
            <div class="msg-list">
              ${d.items.map((c) => `
                <div class="msg-item">
                  <div class="msg-head"><span>#${c.chunk_index + 1}</span><span class="mono">${c.hit_count} hits</span></div>
                  <div class="msg-body">${escapeHtml(c.content)}</div>
                </div>
              `).join("") || `<div class="empty-state">No chunks found.</div>`}
            </div>
          `;
        } catch (err) {
          els.modalBody.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
        }
      });
    });

    els.tabContent.querySelectorAll("[data-doc-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/admin/training/documents/${btn.dataset.docToggle}`, {
            method: "PATCH",
            body: JSON.stringify({ is_enabled: btn.dataset.docNext === "true" }),
          });
          toast("Training file status updated.", "ok");
          renderTraining();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    els.tabContent.querySelectorAll("[data-doc-delete]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/admin/training/documents/${btn.dataset.docDelete}`, { method: "DELETE" });
          toast(`Deleted '${btn.dataset.docTitle}'.`, "ok");
          renderTraining();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
  }

  // ==================== SUBSCRIPTIONS, PAYMENT METHODS & SUPPORT DESK ====================
  async function renderBilling() {
    const [plansResp, ordersResp, promosResp, ticketsResp, bCfg, botsResp, methodsResp] = await Promise.all([
      api("/api/admin/billing/plans"),
      api("/api/admin/billing/orders?limit=80"),
      api("/api/admin/billing/promos"),
      api("/api/admin/support/tickets?limit=80"),
      api("/api/admin/billing/config"),
      api("/api/admin/bots"),
      api("/api/admin/billing/payment-methods"),
    ]);

    const plans = plansResp.items || [];
    const allOrders = ordersResp.items || [];
    const promos = promosResp.items || [];
    const allTickets = ticketsResp.items || [];
    const methods = methodsResp.items || [];
    const supBot = botsResp.support_bot || null;

    const pendingOrders = allOrders.filter((o) => o.status === "pending").length;
    const openTickets = allTickets.filter((t) => t.status === "open").length;
    const activeMethods = methods.filter((m) => m.is_active).length;
    updateNavBadges(pendingOrders, openTickets);

    const activeSubTab = state.billingSubTab || "methods";
    const filteredOrders = state.orderFilter === "all" ? allOrders : allOrders.filter((o) => o.status === state.orderFilter);
    const filteredTickets = state.ticketFilter === "all" ? allTickets : allTickets.filter((t) => t.status === state.ticketFilter);

    const renderMethodsWorkspace = () => `
      <div class="card">
        <div class="card-head">
          <div>
            <h3>Transaction &amp; Payment Methods Manager</h3>
            <div class="card-sub">Add, edit, pause, or delete payment accounts shown live inside Telegram <span class="mono">/subscribe</span> and the Support Bot wizard.</div>
          </div>
          <button type="button" class="btn primary small-btn" id="add-payment-method-btn">+ Add Payment Method</button>
        </div>
        ${methods.length ? `
          <div class="method-grid">
            ${methods.map((m) => `
              <div class="method-card ${m.is_active ? "" : "paused"}">
                <div>
                  <div class="method-card-head">
                    <div>
                      <div class="method-name">${escapeHtml(m.name)}</div>
                      <div class="muted small mono">${escapeHtml(m.currency || "PKR")} · Order #${m.sort_order ?? 10}</div>
                    </div>
                    <span class="badge-chip ${m.is_active ? "accent" : ""}">${m.is_active ? "Active" : "Paused"}</span>
                  </div>
                  <div class="method-account-box" style="margin-top:10px;">
                    <div class="small"><strong>Title:</strong> ${escapeHtml(m.account_title || "—")}</div>
                    <div class="method-account-num">${escapeHtml(m.account_number || "Not configured")}</div>
                  </div>
                  ${m.instructions ? `<div class="muted small" style="margin-top:8px;">${escapeHtml(m.instructions)}</div>` : ""}
                </div>
                <div class="method-actions">
                  <button type="button" class="btn secondary small-btn" data-pm-edit="${escapeHtml(m.id)}">Edit</button>
                  <button type="button" class="btn ghost small-btn" data-pm-toggle="${escapeHtml(m.id)}" data-pm-next="${!m.is_active}">${m.is_active ? "Pause" : "Activate"}</button>
                  <button type="button" class="btn danger small-btn" data-pm-delete="${escapeHtml(m.id)}" data-pm-name="${escapeHtml(m.name)}">Delete</button>
                </div>
              </div>
            `).join("")}
          </div>
        ` : `<div class="empty-state">No payment methods configured yet. Click <strong>+ Add Payment Method</strong> to add EasyPaisa, JazzCash, Bank IBFT, or USDT.</div>`}
      </div>

      <div class="split-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h3>Support Bot Control &amp; Quick Status</h3>
              <div class="card-sub">Dedicated Telegram bot for subscriptions, payment verification &amp; AI helpdesk.</div>
            </div>
            <button type="button" class="btn ghost small-btn" id="goto-bots-from-billing">Open Bots Studio</button>
          </div>
          <div class="kv-list" style="margin-bottom:14px;">
            <div class="kv-row"><span class="kv-key">Token Status</span><span class="kv-val ${supBot && supBot.token_configured ? "status-ok" : "status-warn"}">${supBot && supBot.token_configured ? "Configured" : "Missing SUPPORT_BOT_TOKEN"}</span></div>
            <div class="kv-row"><span class="kv-key">Username</span><span class="kv-val mono">${supBot && supBot.configured_username ? `@${escapeHtml(supBot.configured_username)}` : "—"}</span></div>
            <div class="kv-row"><span class="kv-key">Runtime State</span><span class="kv-val ${supBot && supBot.config && supBot.config.enabled !== false ? "status-ok" : "status-err"}">${supBot && supBot.config && supBot.config.enabled !== false ? "Online & Listening" : "Paused"}</span></div>
            <div class="kv-row"><span class="kv-key">Active Payment Methods</span><span class="kv-val mono">${activeMethods} / ${methods.length}</span></div>
          </div>
          ${supBot && supBot.token_configured ? `
            <div class="row-actions">
              <button type="button" class="btn ${supBot.config && supBot.config.enabled !== false ? "ghost" : "primary"} small-btn" id="toggle-support-bot-btn" data-next-enabled="${!(supBot.config && supBot.config.enabled !== false)}">
                ${supBot.config && supBot.config.enabled !== false ? "Pause Support Bot" : "Resume Support Bot"}
              </button>
            </div>
          ` : `<div class="alert info">Add <span class="mono">SUPPORT_BOT_TOKEN</span> and <span class="mono">SUPPORT_BOT_USERNAME</span> in your <span class="mono">.env</span> file to launch the Support Bot.</div>`}
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h3>Self-Serve Rules &amp; General Instructions</h3>
              <div class="card-sub">Controls welcome copy, extra payment notes, and bot feature toggles.</div>
            </div>
          </div>
          <form id="billing-config-form" class="form-stack">
            <div class="form-grid-2">
              <label class="field"><span>Currency Label</span><input name="currency_label" value="${escapeHtml(bCfg.currency_label || "PKR / USD")}" /></label>
              <label class="field"><span>Default Order Days</span><input type="number" name="default_order_days" min="1" max="365" value="${bCfg.default_order_days || 30}" /></label>
            </div>
            <label class="field">
              <span>Extra Payment Note (Optional Footer)</span>
              <textarea name="payment_instructions" rows="2" maxlength="1500">${escapeHtml(bCfg.payment_instructions || "")}</textarea>
            </label>
            <label class="field">
              <span>Support Bot Welcome Message</span>
              <textarea name="support_welcome" rows="2" maxlength="800">${escapeHtml(bCfg.support_welcome || "")}</textarea>
            </label>
            <div class="form-grid-2">
              <label class="field"><span>Admin Telegram IDs (comma-separated)</span><input name="admin_telegram_ids" value="${escapeHtml(bCfg.admin_telegram_ids || "")}" placeholder="e.g. 123456789" /></label>
              <label class="field"><span>Support AI Model</span>
                <select name="support_ai_model">
                  <option value="qwen2.5:1.5b-instruct-q4_K_M" ${(bCfg.support_ai_model || "qwen2.5:1.5b-instruct-q4_K_M") === "qwen2.5:1.5b-instruct-q4_K_M" ? "selected" : ""}>Qwen 2.5 1.5B (Fast 3–5s)</option>
                  <option value="qwen2.5:3b-instruct-q4_K_M" ${bCfg.support_ai_model === "qwen2.5:3b-instruct-q4_K_M" ? "selected" : ""}>Qwen 2.5 3B (Shared w/ Alina/Ryan)</option>
                </select>
              </label>
            </div>
            <div class="switch-grid">
              ${switchCardHtml({ name: "allow_order_submissions", title: "Allow Payment Submissions", checked: bCfg.allow_order_submissions !== false })}
              ${switchCardHtml({ name: "allow_promo_redemption", title: "Allow Promo Redemption", checked: bCfg.allow_promo_redemption !== false })}
              ${switchCardHtml({ name: "allow_support_tickets", title: "Allow Support Tickets", checked: bCfg.allow_support_tickets !== false })}
            </div>
            <button type="submit" class="btn primary small-btn">Save Rules &amp; Welcome Copy</button>
          </form>
        </div>
      </div>
    `;

    const renderOrdersWorkspace = () => `
      <div class="card">
        <div class="card-head">
          <div>
            <h3>Payments &amp; Proofs Queue</h3>
            <div class="card-sub">Inspect uploaded payment screenshots &amp; TRX IDs — approval activates immediately and sends receipts on Support + Companion bots.</div>
          </div>
          <div class="segmented" role="group" aria-label="Filter payment orders">
            <button type="button" class="seg-btn ${state.orderFilter === "all" ? "active" : ""}" data-order-filter="all">All (${allOrders.length})</button>
            <button type="button" class="seg-btn ${state.orderFilter === "pending" ? "active" : ""}" data-order-filter="pending">Pending (${pendingOrders})</button>
            <button type="button" class="seg-btn ${state.orderFilter === "approved" ? "active" : ""}" data-order-filter="approved">Approved</button>
            <button type="button" class="seg-btn ${state.orderFilter === "rejected" ? "active" : ""}" data-order-filter="rejected">Rejected</button>
          </div>
        </div>
        <div class="queue-list">
          ${filteredOrders.map((o) => `
            <div class="queue-item status-${escapeHtml(o.status)}">
              <div class="queue-head">
                <div>
                  <strong>${escapeHtml(o.user_name)}</strong>
                  <span class="muted small mono">${o.telegram_username ? `@${escapeHtml(o.telegram_username)}` : ""} · ${escapeHtml(botLabel(o.bot_key))} · ${escapeHtml(formatDate(o.created_at))}</span>
                  <div class="small" style="margin-top:4px;">Plan: <strong class="mono">${escapeHtml(o.plan_code.toUpperCase())}</strong> (${o.duration_days}d) · Method: <span class="badge-chip accent">${escapeHtml(o.payment_method)}</span> · Amount: <strong class="mono">${escapeHtml(o.amount_label || (o.amount_pkr ? `Rs ${o.amount_pkr}` : "—"))}</strong>${o.coupon_code ? ` <span class="badge-chip">${escapeHtml(o.coupon_code)}: ${escapeHtml(o.discount_applied)}</span>` : ""}</div>
                  <div class="muted small mono" style="margin-top:4px;">Ref / TRX: <strong style="color:var(--text);">${escapeHtml(o.payment_reference)}</strong></div>
                </div>
                <span class="status-pill ${o.status === "approved" ? "status-ok" : (o.status === "rejected" ? "status-err" : "status-warn")} mono small">${escapeHtml(o.status.toUpperCase())}</span>
              </div>
              <div class="row-actions wrap">
                ${o.has_proof && o.proof_url ? `<button type="button" class="btn secondary small-btn" data-view-proof="${escapeHtml(o.proof_url)}" data-proof-title="${escapeHtml(o.user_name)} — #${escapeHtml(o.id.slice(0, 8))}">View Screenshot Proof</button>` : ""}
                ${o.status === "pending" ? `
                  <button type="button" class="btn primary small-btn" data-order-approve="${escapeHtml(o.id)}" data-order-days="${o.duration_days}">Quick Approve (${o.duration_days}d)</button>
                  <button type="button" class="btn secondary small-btn" data-order-custom-approve="${escapeHtml(o.id)}" data-order-days="${o.duration_days}" data-order-user="${escapeHtml(o.user_name)}" data-order-plan="${escapeHtml(o.plan_code)}">Approve w/ Custom Days</button>
                  <button type="button" class="btn warn small-btn" data-order-reject="${escapeHtml(o.id)}">Reject</button>
                ` : (o.admin_note ? `<span class="muted small">Admin Note: ${escapeHtml(o.admin_note)}</span>` : "")}
                <button type="button" class="btn danger small-btn" data-order-delete="${escapeHtml(o.id)}" data-order-user="${escapeHtml(o.user_name)}" data-order-ref="${escapeHtml(o.payment_reference)}">Delete</button>
              </div>
            </div>
          `).join("") || `<div class="empty-state">No subscription orders match this filter.</div>`}
        </div>
      </div>
    `;

    const renderTicketsWorkspace = () => `
      <div class="card">
        <div class="card-head">
          <div>
            <h3>User Support Tickets Inbox</h3>
            <div class="card-sub">Reply using custom notes or 1-click canned templates — replies push straight to the user's Telegram chat.</div>
          </div>
          <div class="segmented" role="group" aria-label="Filter support tickets">
            <button type="button" class="seg-btn ${state.ticketFilter === "all" ? "active" : ""}" data-ticket-filter="all">All (${allTickets.length})</button>
            <button type="button" class="seg-btn ${state.ticketFilter === "open" ? "active" : ""}" data-ticket-filter="open">Open (${openTickets})</button>
            <button type="button" class="seg-btn ${state.ticketFilter === "replied" ? "active" : ""}" data-ticket-filter="replied">Replied</button>
            <button type="button" class="seg-btn ${state.ticketFilter === "closed" ? "active" : ""}" data-ticket-filter="closed">Closed</button>
          </div>
        </div>
        <div class="queue-list">
          ${filteredTickets.map((t) => `
            <div class="queue-item status-${escapeHtml(t.status)}">
              <div class="queue-head">
                <div style="flex:1;min-width:220px;">
                  <strong>${escapeHtml(t.user_name)}</strong>
                  <span class="muted small mono">${t.telegram_username ? `@${escapeHtml(t.telegram_username)}` : ""} · ${escapeHtml(botLabel(t.bot_key))} · ${escapeHtml(formatDate(t.created_at))}</span>
                  <div class="small" style="margin-top:6px;white-space:pre-wrap;">${escapeHtml(t.message)}</div>
                  ${t.admin_reply ? `<div class="small status-ok" style="margin-top:6px;padding:6px 10px;background:rgba(52,211,153,0.08);border-radius:6px;">Your Reply: ${escapeHtml(t.admin_reply)}</div>` : ""}
                </div>
                <span class="status-pill ${statusClass(t.status)} mono small">${escapeHtml(t.status.toUpperCase())}</span>
              </div>
              <div class="row-actions wrap">
                <button type="button" class="btn secondary small-btn" data-ticket-reply="${escapeHtml(t.id)}" data-ticket-user="${escapeHtml(t.user_name)}" data-ticket-msg="${escapeHtml(t.message)}">Reply &amp; Notify</button>
                ${t.status !== "closed" ? `<button type="button" class="btn ghost small-btn" data-ticket-close="${escapeHtml(t.id)}">Close Ticket</button>` : ""}
                <button type="button" class="btn danger small-btn" data-ticket-delete="${escapeHtml(t.id)}" data-ticket-user="${escapeHtml(t.user_name)}">Delete</button>
              </div>
            </div>
          `).join("") || `<div class="empty-state">No support tickets match this filter.</div>`}
        </div>
      </div>
    `;

    const renderPlansWorkspace = () => `
      <div class="card">
        <div class="card-head">
          <div>
            <h3>Promo &amp; Redeem Codes</h3>
            <div class="card-sub">Users redeem inside Telegram with <span class="mono">/redeem CODE</span> or Support Bot tap.</div>
          </div>
        </div>
        <form id="promo-create-form" class="form-stack" style="margin-bottom:16px;">
          <div class="form-grid-3">
            <label class="field"><span>Code</span><input name="code" placeholder="LUVORA20" required /></label>
            <label class="field"><span>Type</span>
              <select name="reward_type">
                <option value="plan_days" selected>Free Plan Days</option>
                <option value="credits">Bonus Credits</option>
                <option value="percent">% Checkout Discount</option>
                <option value="flat_pkr">Flat PKR Discount</option>
              </select>
            </label>
            <label class="field"><span>Plan</span>
              <select name="plan_code">
                ${plans.filter((p) => p.code !== "admin").map((p) => `<option value="${escapeHtml(p.code)}" ${p.code === "premium" ? "selected" : ""}>${escapeHtml(p.name)}</option>`).join("")}
              </select>
            </label>
          </div>
          <div class="form-grid-3">
            <label class="field"><span>Discount Value (% or PKR)</span><input type="number" name="discount_value" min="0" max="100000" value="0" /></label>
            <label class="field"><span>Days / Credits</span><input type="number" name="days" min="1" max="365" value="30" /></label>
            <label class="field"><span>Max Uses</span><input type="number" name="max_uses" min="1" max="10000" value="25" /></label>
          </div>
          <div class="form-grid-2">
            <label class="field"><span>Bonus Credits (optional)</span><input type="number" name="credits_amount" min="0" max="50000" value="0" /></label>
            <label class="field"><span>Expiry Date (optional)</span><input type="date" name="expires_at" /></label>
          </div>
          <button type="submit" class="btn primary small-btn">Create Promo / Coupon Code</button>
        </form>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Code</th><th>Reward / Discount</th><th class="num">Uses</th><th>Expiry</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
              ${promos.map((p) => {
                let rewardTxt = `${escapeHtml(p.plan_code)} (${p.days}d${p.credits_amount ? ` +${p.credits_amount}cr` : ""})`;
                if (p.reward_type === "credits") rewardTxt = `+${p.credits_amount} credits`;
                else if (p.discount_type === "percent") rewardTxt = `${p.discount_value}% OFF checkout`;
                else if (p.discount_type === "flat_pkr") rewardTxt = `Rs ${p.discount_value} OFF checkout`;
                return `
                <tr>
                  <td class="mono" style="font-weight:700;">${escapeHtml(p.code)}</td>
                  <td class="small">${rewardTxt}</td>
                  <td class="num mono">${p.used_count} / ${p.max_uses}</td>
                  <td class="muted small mono">${p.expires_at ? escapeHtml(p.expires_at.slice(0, 10)) : "Never"}</td>
                  <td><span class="${p.is_active ? "status-ok" : "status-err"}">${p.is_active ? "Active" : "Paused"}</span></td>
                  <td>
                    <div class="row-actions">
                      <button type="button" class="btn ghost small-btn" data-promo-toggle="${escapeHtml(p.id)}" data-promo-next="${!p.is_active}">${p.is_active ? "Pause" : "Activate"}</button>
                      <button type="button" class="btn danger small-btn" data-promo-delete="${escapeHtml(p.id)}">Del</button>
                    </div>
                  </td>
                </tr>`;
              }).join("") || `<tr><td colspan="6" class="empty-state">No promo or coupon codes created yet.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Subscription Plans &amp; Limits</h3>
            <div class="card-sub">Edit PKR/USD pricing, duration, daily quotas, context depth, and perks shown in Support Bot <span class="mono">/plans</span>.</div>
          </div>
          <button type="button" class="btn primary small-btn" id="new-plan-btn">+ New Plan</button>
        </div>
        <div class="plan-grid">
          ${plans.map((p) => `
            <div class="plan-card">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <div>
                  <strong style="font-size:15px;">${escapeHtml(p.name)}</strong>
                  <div class="muted small mono">${escapeHtml(p.code)} · ${p.code === "unlimited" || (p.duration_days || 0) >= 36500 ? "Lifetime" : `${p.duration_days || 30}d`}</div>
                </div>
                <strong class="mono">${(p.price_pkr || p.price_usd_cents) ? `${p.price_pkr ? `Rs ${p.price_pkr}` : ""}${p.price_pkr && p.price_usd_cents ? " / " : ""}${p.price_usd_cents ? `$${(p.price_usd_cents / 100).toFixed(2)}` : ""}` : "Free"}</strong>
              </div>
              <div class="muted small">${escapeHtml(p.perks_text || p.description || "No description")}</div>
              <div class="kv-list">
                <div class="kv-row"><span class="kv-key">Daily Messages</span><span class="kv-val mono">${p.daily_message_limit >= 999999 || p.code === "unlimited" ? "∞ Unlimited" : p.daily_message_limit}</span></div>
                <div class="kv-row"><span class="kv-key">Monthly Credits</span><span class="kv-val mono">${p.monthly_credits}</span></div>
                <div class="kv-row"><span class="kv-key">Premium Companions</span><span class="kv-val">${p.allow_premium_characters ? "Yes" : "No"}</span></div>
              </div>
              <button type="button" class="btn secondary small-btn" data-edit-plan="${escapeHtml(p.id)}">Edit Plan</button>
            </div>
          `).join("")}
        </div>
      </div>
    `;

    els.tabContent.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card clickable ${activeSubTab === "methods" ? "active-focus" : ""}" data-subtab-kpi="methods">
          <div class="kpi-label">Payment Methods</div>
          <div class="kpi-value status-ok">${activeMethods} <span class="muted small" style="font-size:13px;font-weight:500;">active</span></div>
          <div class="kpi-sub">${methods.length} total configured</div>
        </div>
        <div class="kpi-card clickable ${activeSubTab === "orders" ? "active-focus" : ""}" data-subtab-kpi="orders">
          <div class="kpi-label">Pending Orders</div>
          <div class="kpi-value ${pendingOrders > 0 ? "status-warn" : "status-ok"}">${pendingOrders}</div>
          <div class="kpi-sub">${allOrders.length} total order(s)</div>
        </div>
        <div class="kpi-card clickable ${activeSubTab === "tickets" ? "active-focus" : ""}" data-subtab-kpi="tickets">
          <div class="kpi-label">Open Support Tickets</div>
          <div class="kpi-value ${openTickets > 0 ? "status-err" : "status-ok"}">${openTickets}</div>
          <div class="kpi-sub">${allTickets.length} total ticket(s)</div>
        </div>
        <div class="kpi-card clickable ${activeSubTab === "plans" ? "active-focus" : ""}" data-subtab-kpi="plans">
          <div class="kpi-label">Plans &amp; Promos</div>
          <div class="kpi-value">${plans.length} <span class="muted small" style="font-size:13px;font-weight:500;">plans</span></div>
          <div class="kpi-sub">${promos.filter((p) => p.is_active).length} active promo(s)</div>
        </div>
      </div>

      <div class="subtab-bar" role="tablist" aria-label="Plans and Support sections">
        <button type="button" class="subtab-btn ${activeSubTab === "methods" ? "active" : ""}" data-billing-subtab="methods">
          <span>Payment Methods &amp; Desk</span>
          <span class="subtab-count">${activeMethods}</span>
        </button>
        <button type="button" class="subtab-btn ${activeSubTab === "orders" ? "active" : ""}" data-billing-subtab="orders">
          <span>Payment Orders</span>
          <span class="subtab-count ${pendingOrders > 0 ? "warn" : ""}">${pendingOrders}</span>
        </button>
        <button type="button" class="subtab-btn ${activeSubTab === "tickets" ? "active" : ""}" data-billing-subtab="tickets">
          <span>Support Tickets</span>
          <span class="subtab-count ${openTickets > 0 ? "warn" : ""}">${openTickets}</span>
        </button>
        <button type="button" class="subtab-btn ${activeSubTab === "plans" ? "active" : ""}" data-billing-subtab="plans">
          <span>Plans &amp; Promos</span>
          <span class="subtab-count">${plans.length}</span>
        </button>
      </div>

      ${activeSubTab === "methods" ? renderMethodsWorkspace() : ""}
      ${activeSubTab === "orders" ? renderOrdersWorkspace() : ""}
      ${activeSubTab === "tickets" ? renderTicketsWorkspace() : ""}
      ${activeSubTab === "plans" ? renderPlansWorkspace() : ""}
    `;

    // Sub-tab switching
    els.tabContent.querySelectorAll("[data-billing-subtab], [data-subtab-kpi]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.billingSubTab = btn.dataset.billingSubtab || btn.dataset.subtabKpi || "methods";
        renderBilling();
      });
    });

    // Payment Methods Workspace listeners
    const addPmBtn = document.getElementById("add-payment-method-btn");
    if (addPmBtn) addPmBtn.addEventListener("click", () => openPaymentMethodModal(null));

    els.tabContent.querySelectorAll("[data-pm-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const m = methods.find((x) => x.id === btn.dataset.pmEdit);
        if (m) openPaymentMethodModal(m);
      });
    });

    els.tabContent.querySelectorAll("[data-pm-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/admin/billing/payment-methods/${encodeURIComponent(btn.dataset.pmToggle)}`, {
            method: "PATCH",
            body: JSON.stringify({ is_active: btn.dataset.pmNext === "true" }),
          });
          toast("Payment method status updated.", "ok");
          renderBilling();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    els.tabContent.querySelectorAll("[data-pm-delete]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openModal(
          "Delete Payment Method",
          `
            <p class="small">Remove <strong>${escapeHtml(btn.dataset.pmName)}</strong>? Users will no longer see it inside Telegram.</p>
            <div class="modal-actions">
              <button type="button" class="btn ghost" id="pm-del-cancel">Cancel</button>
              <button type="button" class="btn danger" id="pm-del-confirm">Delete Method</button>
            </div>
          `,
          (body) => {
            body.querySelector("#pm-del-cancel").addEventListener("click", closeModal);
            body.querySelector("#pm-del-confirm").addEventListener("click", async () => {
              try {
                await api(`/api/admin/billing/payment-methods/${encodeURIComponent(btn.dataset.pmDelete)}`, { method: "DELETE" });
                closeModal();
                toast(`Deleted '${btn.dataset.pmName}'.`, "ok");
                renderBilling();
              } catch (err) {
                toast(err.message, "err");
              }
            });
          }
        );
      });
    });

    const gotoBots = document.getElementById("goto-bots-from-billing");
    if (gotoBots) gotoBots.addEventListener("click", () => switchTab("bots"));

    const toggleSupBtn = document.getElementById("toggle-support-bot-btn");
    if (toggleSupBtn) {
      toggleSupBtn.addEventListener("click", async () => {
        try {
          const nextEnabled = toggleSupBtn.dataset.nextEnabled === "true";
          await api("/api/admin/bots/support/config", {
            method: "PATCH",
            body: JSON.stringify({ enabled: nextEnabled }),
          });
          toast(`Support Bot ${nextEnabled ? "resumed" : "paused"}.`, "ok");
          renderBilling();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    }

    const bCfgForm = document.getElementById("billing-config-form");
    if (bCfgForm) {
      bCfgForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        try {
          await api("/api/admin/billing/config", {
            method: "PATCH",
            body: JSON.stringify({
              currency_label: fd.get("currency_label"),
              default_order_days: Number(fd.get("default_order_days") || 30),
              payment_instructions: fd.get("payment_instructions"),
              support_welcome: fd.get("support_welcome"),
              admin_telegram_ids: fd.get("admin_telegram_ids") || "",
              support_ai_model: fd.get("support_ai_model") || "qwen2.5:1.5b-instruct-q4_K_M",
              allow_order_submissions: e.target.querySelector('[name="allow_order_submissions"]').checked,
              allow_promo_redemption: e.target.querySelector('[name="allow_promo_redemption"]').checked,
              allow_support_tickets: e.target.querySelector('[name="allow_support_tickets"]').checked,
            }),
          });
          toast("Billing & Support rules saved.", "ok");
        } catch (err) {
          toast(err.message, "err");
        }
      });
    }

    // Orders Workspace listeners
    els.tabContent.querySelectorAll("[data-order-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.orderFilter = btn.dataset.orderFilter || "all";
        renderBilling();
      });
    });

    els.tabContent.querySelectorAll("[data-view-proof]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openModal(
          `Payment Screenshot — ${btn.dataset.proofTitle || "Proof"}`,
          `
            <img class="proof-preview-img" src="${escapeHtml(btn.dataset.viewProof)}" alt="Uploaded payment proof screenshot" />
            <div class="modal-actions">
              <button type="button" class="btn ghost" id="proof-close-btn">Close</button>
            </div>
          `,
          (body) => {
            body.querySelector("#proof-close-btn").addEventListener("click", closeModal);
          }
        );
      });
    });

    els.tabContent.querySelectorAll("[data-order-approve]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          const res = await api(`/api/admin/billing/orders/${btn.dataset.orderApprove}/review`, {
            method: "POST",
            body: JSON.stringify({ decision: "approved", duration_days: Number(btn.dataset.orderDays || 30) }),
          });
          toast(`Approved & activated!${res.notified ? " User notified on Telegram." : ""}`, "ok");
          renderBilling();
        } catch (err) {
          toast(err.message, "err");
          btn.disabled = false;
        }
      });
    });

    els.tabContent.querySelectorAll("[data-order-custom-approve]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openModal(
          `Approve Order — ${btn.dataset.orderUser}`,
          `
            <form id="app-custom-form" class="form-stack">
              <div class="alert info">Plan: <strong class="mono">${escapeHtml(String(btn.dataset.orderPlan || "").toUpperCase())}</strong></div>
              <label class="field"><span>Duration (Days)</span><input type="number" name="duration_days" min="1" max="3650" value="${Number(btn.dataset.orderDays || 30)}" required /></label>
              <label class="field"><span>Optional Note (sent to user on Telegram)</span><input name="admin_note" placeholder="Thank you for upgrading to VIP!" /></label>
              <div class="modal-actions">
                <button type="button" class="btn ghost" id="app-cancel">Cancel</button>
                <button type="submit" class="btn primary">Approve &amp; Activate</button>
              </div>
            </form>
          `,
          (body) => {
            body.querySelector("#app-cancel").addEventListener("click", closeModal);
            body.querySelector("#app-custom-form").addEventListener("submit", async (e) => {
              e.preventDefault();
              const fd = new FormData(e.target);
              try {
                const res = await api(`/api/admin/billing/orders/${btn.dataset.orderCustomApprove}/review`, {
                  method: "POST",
                  body: JSON.stringify({
                    decision: "approved",
                    duration_days: Number(fd.get("duration_days") || 30),
                    admin_note: fd.get("admin_note"),
                  }),
                });
                closeModal();
                toast(`Approved!${res.notified ? " User notified on Telegram." : ""}`, "ok");
                renderBilling();
              } catch (err) {
                toast(err.message, "err");
              }
            });
          }
        );
      });
    });

    els.tabContent.querySelectorAll("[data-order-reject]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openModal(
          "Reject Payment Order",
          `
            <form id="rej-form" class="form-stack">
              <label class="field"><span>Reason (sent to user on Telegram)</span><input name="admin_note" value="Transaction reference could not be verified." required /></label>
              <div class="modal-actions">
                <button type="button" class="btn ghost" id="rej-cancel">Cancel</button>
                <button type="submit" class="btn danger">Reject Order</button>
              </div>
            </form>
          `,
          (body) => {
            body.querySelector("#rej-cancel").addEventListener("click", closeModal);
            body.querySelector("#rej-form").addEventListener("submit", async (e) => {
              e.preventDefault();
              const fd = new FormData(e.target);
              try {
                await api(`/api/admin/billing/orders/${btn.dataset.orderReject}/review`, {
                  method: "POST",
                  body: JSON.stringify({ decision: "rejected", admin_note: fd.get("admin_note") }),
                });
                closeModal();
                toast("Order rejected.", "ok");
                renderBilling();
              } catch (err) {
                toast(err.message, "err");
              }
            });
          }
        );
      });
    });

    els.tabContent.querySelectorAll("[data-order-delete]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const oid = btn.dataset.orderDelete;
        const uname = btn.dataset.orderUser || "User";
        const ref = btn.dataset.orderRef || "";
        openModal(
          "Delete Payment Order",
          `
            <div class="alert error">Permanently delete payment order from <strong>${escapeHtml(uname)}</strong>${ref ? ` (<span class="mono">${escapeHtml(ref)}</span>)` : ""}? Any uploaded screenshot proof will also be removed.</div>
            <div class="modal-actions">
              <button type="button" class="btn ghost" id="od-cancel">Cancel</button>
              <button type="button" class="btn danger" id="od-confirm">Delete Order</button>
            </div>
          `,
          (cbody) => {
            cbody.querySelector("#od-cancel").addEventListener("click", closeModal);
            cbody.querySelector("#od-confirm").addEventListener("click", async (ev) => {
              ev.currentTarget.disabled = true;
              try {
                await api(`/api/admin/billing/orders/${oid}`, { method: "DELETE" });
                toast("Payment order deleted.", "ok");
                closeModal();
                renderBilling();
              } catch (err) {
                toast(err.message, "err");
                ev.currentTarget.disabled = false;
              }
            });
          }
        );
      });
    });

    // Tickets Workspace listeners
    els.tabContent.querySelectorAll("[data-ticket-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.ticketFilter = btn.dataset.ticketFilter || "all";
        renderBilling();
      });
    });

    const CANNED_REPLIES = [
      { label: "Verified & Activated", text: "Assalam o Alaikum! Aapki payment verify ho gayi hai aur aapka VIP/Premium plan active kar diya gaya hai. Enjoy chatting!" },
      { label: "Ask for TRX ID", text: "Please apna exact Transaction ID / TRX number aur payment method share kar dein taa ke hum jaldi verify kar sakein." },
      { label: "Promo Code Help", text: "Promo code use karne ke liye Support Bot mein 'Redeem Promo' button dabayein ya '/redeem YOURCODE' send karein." },
      { label: "Fixed / Try Again", text: "Thank you for reporting! Issue resolve kar diya gaya hai — please ab dubara try karein aur batayein agar koi masla ho." },
    ];

    els.tabContent.querySelectorAll("[data-ticket-reply]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openModal(
          `Reply to ${btn.dataset.ticketUser}`,
          `
            <form id="tk-reply-form" class="form-stack">
              <div class="msg-item">
                <div class="msg-head"><strong>User Message</strong></div>
                <div class="msg-body">${escapeHtml(btn.dataset.ticketMsg || "")}</div>
              </div>
              <div class="field">
                <span>1-Click Canned Replies</span>
                <div class="quick-chip-row">
                  ${CANNED_REPLIES.map((c, idx) => `<button type="button" class="btn ghost small-btn" data-canned-idx="${idx}">${escapeHtml(c.label)}</button>`).join("")}
                </div>
              </div>
              <label class="field"><span>Your Reply (delivered live on Telegram)</span><textarea id="tk-reply-textarea" name="admin_reply" rows="3" required placeholder="Hi! We checked your account..."></textarea></label>
              <label class="field"><span>Ticket Status</span>
                <select name="status">
                  <option value="replied" selected>Replied</option>
                  <option value="closed">Replied &amp; Close</option>
                </select>
              </label>
              <div class="modal-actions">
                <button type="button" class="btn ghost" id="tk-cancel">Cancel</button>
                <button type="submit" class="btn primary">Send Reply</button>
              </div>
            </form>
          `,
          (body) => {
            body.querySelectorAll("[data-canned-idx]").forEach((cBtn) => {
              cBtn.addEventListener("click", () => {
                const preset = CANNED_REPLIES[Number(cBtn.dataset.cannedIdx)];
                if (preset) body.querySelector("#tk-reply-textarea").value = preset.text;
              });
            });
            body.querySelector("#tk-cancel").addEventListener("click", closeModal);
            body.querySelector("#tk-reply-form").addEventListener("submit", async (e) => {
              e.preventDefault();
              const fd = new FormData(e.target);
              try {
                const res = await api(`/api/admin/support/tickets/${btn.dataset.ticketReply}/reply`, {
                  method: "POST",
                  body: JSON.stringify({ admin_reply: fd.get("admin_reply"), status: fd.get("status") }),
                });
                closeModal();
                toast(`Reply saved.${res.notified ? " User notified on Telegram." : ""}`, "ok");
                renderBilling();
              } catch (err) {
                toast(err.message, "err");
              }
            });
          }
        );
      });
    });

    els.tabContent.querySelectorAll("[data-ticket-close]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/admin/support/tickets/${btn.dataset.ticketClose}/reply`, {
            method: "POST",
            body: JSON.stringify({ status: "closed", admin_reply: "" }),
          });
          toast("Ticket closed.", "ok");
          renderBilling();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    els.tabContent.querySelectorAll("[data-ticket-delete]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tid = btn.dataset.ticketDelete;
        const uname = btn.dataset.ticketUser || "User";
        openModal(
          "Delete Support Ticket",
          `
            <div class="alert error">Permanently delete support ticket from <strong>${escapeHtml(uname)}</strong>? This action cannot be undone.</div>
            <div class="modal-actions">
              <button type="button" class="btn ghost" id="td-cancel">Cancel</button>
              <button type="button" class="btn danger" id="td-confirm">Delete Ticket</button>
            </div>
          `,
          (cbody) => {
            cbody.querySelector("#td-cancel").addEventListener("click", closeModal);
            cbody.querySelector("#td-confirm").addEventListener("click", async (ev) => {
              ev.currentTarget.disabled = true;
              try {
                await api(`/api/admin/support/tickets/${tid}`, { method: "DELETE" });
                toast("Support ticket deleted.", "ok");
                closeModal();
                renderBilling();
              } catch (err) {
                toast(err.message, "err");
                ev.currentTarget.disabled = false;
              }
            });
          }
        );
      });
    });

    // Plans & Promos Workspace listeners
    const promoForm = document.getElementById("promo-create-form");
    if (promoForm) {
      promoForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        try {
          await api("/api/admin/billing/promos", {
            method: "POST",
            body: JSON.stringify({
              code: fd.get("code"),
              reward_type: fd.get("reward_type"),
              discount_value: Number(fd.get("discount_value") || 0),
              plan_code: fd.get("plan_code"),
              days: Number(fd.get("days") || 30),
              credits_amount: Number(fd.get("credits_amount") || 0),
              max_uses: Number(fd.get("max_uses") || 25),
              expires_at: String(fd.get("expires_at") || "").trim(),
            }),
          });
          toast("Promo / coupon code created.", "ok");
          renderBilling();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    }

    els.tabContent.querySelectorAll("[data-promo-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/admin/billing/promos/${btn.dataset.promoToggle}`, {
            method: "PATCH",
            body: JSON.stringify({ is_active: btn.dataset.promoNext === "true" }),
          });
          renderBilling();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    els.tabContent.querySelectorAll("[data-promo-delete]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/admin/billing/promos/${btn.dataset.promoDelete}`, { method: "DELETE" });
          toast("Promo deleted.", "ok");
          renderBilling();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });

    const newPlanBtn = document.getElementById("new-plan-btn");
    if (newPlanBtn) newPlanBtn.addEventListener("click", () => openPlanEditorModal(null));
    els.tabContent.querySelectorAll("[data-edit-plan]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const plan = plans.find((x) => x.id === btn.dataset.editPlan);
        if (plan) openPlanEditorModal(plan);
      });
    });
  }

  function openPaymentMethodModal(method) {
    const isEdit = Boolean(method);
    const m = method || {
      name: "",
      account_title: "",
      account_number: "",
      currency: "PKR",
      instructions: "Send amount and reply with your TRX ID / screenshot reference.",
      sort_order: 10,
      is_active: true,
    };
    openModal(
      isEdit ? `Edit Payment Method — ${m.name}` : "Add Payment Method",
      `
        <form id="pm-modal-form" class="form-stack">
          <div class="form-grid-2">
            <label class="field"><span>Method Name</span><input name="name" value="${escapeHtml(m.name)}" placeholder="e.g. EasyPaisa, JazzCash, Meezan Bank, USDT TRC20" required /></label>
            <label class="field"><span>Currency</span><input name="currency" value="${escapeHtml(m.currency || "PKR")}" placeholder="PKR / USD / USDT" /></label>
          </div>
          <div class="form-grid-2">
            <label class="field"><span>Account / Holder Title</span><input name="account_title" value="${escapeHtml(m.account_title || "")}" placeholder="e.g. Ahsan Ali" /></label>
            <label class="field"><span>Display Order</span><input type="number" name="sort_order" min="1" max="999" value="${m.sort_order ?? 10}" /></label>
          </div>
          <label class="field"><span>Account Number / IBAN / Wallet Address</span><input name="account_number" value="${escapeHtml(m.account_number || "")}" placeholder="03XX-XXXXXXX or PKXX MEZN ..." required /></label>
          <label class="field"><span>Instructions for User</span><textarea name="instructions" rows="2" maxlength="400" placeholder="Send amount and paste TRX ID in Support Bot">${escapeHtml(m.instructions || "")}</textarea></label>
          ${switchCardHtml({ name: "is_active", title: "Visible & Active in Telegram Bots", checked: m.is_active !== false })}
          <div class="modal-actions">
            <button type="button" class="btn ghost" id="pm-cancel">Cancel</button>
            <button type="submit" class="btn primary">${isEdit ? "Save Changes" : "Add Method"}</button>
          </div>
        </form>
      `,
      (body) => {
        body.querySelector("#pm-cancel").addEventListener("click", closeModal);
        body.querySelector("#pm-modal-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const payload = {
            name: fd.get("name"),
            currency: fd.get("currency"),
            account_title: fd.get("account_title"),
            account_number: fd.get("account_number"),
            instructions: fd.get("instructions"),
            sort_order: Number(fd.get("sort_order") || 10),
            is_active: body.querySelector('[name="is_active"]').checked,
          };
          try {
            if (isEdit) {
              await api(`/api/admin/billing/payment-methods/${encodeURIComponent(m.id)}`, {
                method: "PATCH",
                body: JSON.stringify(payload),
              });
              toast(`Updated '${payload.name}'.`, "ok");
            } else {
              await api("/api/admin/billing/payment-methods", {
                method: "POST",
                body: JSON.stringify(payload),
              });
              toast(`Added '${payload.name}'. Now live in Telegram!`, "ok");
            }
            closeModal();
            renderBilling();
          } catch (err) {
            toast(err.message, "err");
          }
        });
      }
    );
  }

  function openPlanEditorModal(plan) {
    const isEdit = Boolean(plan);
    const p = plan || {
      code: "vip",
      name: "VIP Companion",
      description: "Unlimited-feel daily chat & all premium personas",
      daily_message_limit: 300,
      context_message_limit: 12,
      memory_item_limit: 80,
      allow_premium_characters: true,
      monthly_credits: 250,
      price_usd_cents: 700,
      price_pkr: 1900,
      duration_days: 30,
      perks_text: "",
    };
    openModal(
      isEdit ? `Edit Plan — ${p.name}` : "Create New Plan",
      `
        <form id="plan-edit-form" class="form-stack">
          <div class="form-grid-2">
            <label class="field"><span>Plan Code</span><input name="code" value="${escapeHtml(p.code)}" ${isEdit ? "disabled" : "required"} /></label>
            <label class="field"><span>Plan Name</span><input name="name" value="${escapeHtml(p.name)}" required /></label>
          </div>
          <label class="field"><span>Description</span><input name="description" value="${escapeHtml(p.description || "")}" /></label>
          <label class="field"><span>Perks Summary (shown in /plans)</span><input name="perks_text" value="${escapeHtml(p.perks_text || "")}" placeholder="e.g. 120 msgs/day · Deep memory · VIP priority" /></label>
          <div class="form-grid-3">
            <label class="field"><span>Price (PKR)</span><input type="number" name="price_pkr" min="0" value="${p.price_pkr || 0}" /></label>
            <label class="field"><span>Price (USD cents)</span><input type="number" name="price_usd_cents" min="0" value="${p.price_usd_cents}" /></label>
            <label class="field"><span>Duration (Days)</span><input type="number" name="duration_days" min="1" max="3650" value="${p.duration_days || 30}" /></label>
          </div>
          <div class="form-grid-3">
            <label class="field"><span>Daily Limit</span><input type="number" name="daily_message_limit" min="1" value="${p.daily_message_limit}" /></label>
            <label class="field"><span>Monthly Credits</span><input type="number" name="monthly_credits" min="0" value="${p.monthly_credits}" /></label>
            <label class="field"><span>Memory Limit</span><input type="number" name="memory_item_limit" min="5" value="${p.memory_item_limit}" /></label>
          </div>
          <label class="field"><span>Context Depth</span><input type="number" name="context_message_limit" min="2" max="40" value="${p.context_message_limit}" /></label>
          ${switchCardHtml({ name: "allow_premium_characters", title: "Unlock Premium Companions", checked: Boolean(p.allow_premium_characters) })}
          <div class="modal-actions">
            <button type="button" class="btn ghost" id="plan-cancel">Cancel</button>
            <button type="submit" class="btn primary">${isEdit ? "Save Plan" : "Create Plan"}</button>
          </div>
        </form>
      `,
      (body) => {
        body.querySelector("#plan-cancel").addEventListener("click", closeModal);
        body.querySelector("#plan-edit-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const payload = {
            name: fd.get("name"),
            description: fd.get("description"),
            perks_text: fd.get("perks_text"),
            daily_message_limit: Number(fd.get("daily_message_limit")),
            price_pkr: Number(fd.get("price_pkr") || 0),
            price_usd_cents: Number(fd.get("price_usd_cents") || 0),
            duration_days: Number(fd.get("duration_days") || 30),
            monthly_credits: Number(fd.get("monthly_credits") || 0),
            memory_item_limit: Number(fd.get("memory_item_limit") || 20),
            context_message_limit: Number(fd.get("context_message_limit") || 8),
            allow_premium_characters: body.querySelector('[name="allow_premium_characters"]').checked,
          };
          try {
            if (isEdit) {
              await api(`/api/admin/billing/plans/${p.id}`, { method: "PATCH", body: JSON.stringify(payload) });
              toast("Plan updated.", "ok");
            } else {
              payload.code = fd.get("code");
              await api("/api/admin/billing/plans", { method: "POST", body: JSON.stringify(payload) });
              toast("New plan created.", "ok");
            }
            closeModal();
            renderBilling();
          } catch (err) {
            toast(err.message, "err");
          }
        });
      }
    );
  }

  let autoRefreshTimer = null;
  const autoRefreshEl = document.getElementById("auto-refresh-select");
  if (autoRefreshEl) {
    autoRefreshEl.addEventListener("change", () => {
      clearInterval(autoRefreshTimer);
      autoRefreshTimer = null;
      const ms = Number(autoRefreshEl.value || 0);
      if (ms > 0) {
        autoRefreshTimer = setInterval(() => {
          if (state.admin && els.modalRoot.classList.contains("hidden")) {
            loadTab(state.activeTab);
          }
        }, ms);
      }
    });
  }

  init();
})();
