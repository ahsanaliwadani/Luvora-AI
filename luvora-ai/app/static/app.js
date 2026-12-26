(() => {
  "use strict";

  const state = {
    csrfToken: "",
    admin: null,
    activeTab: "overview",
    userSearch: "",
    userStatus: "all",
    charSearch: "",
    charFilter: "all",
    convFlaggedOnly: false,
    auditSearch: "",
    cachedChars: [],
  };

  const TAB_TITLES = {
    overview: "Overview",
    bots: "Telegram Bots",
    users: "Users",
    characters: "Characters",
    ai: "AI Engine",
    conversations: "Conversations",
    billing: "Plans & Ledger",
    analytics: "Analytics & Audit",
    settings: "System & Ops",
  };

  const AI_PRESETS = [
    {
      label: "Hyper-Fast 0.5B",
      model: "qwen2.5:0.5b-instruct-q4_K_M",
      fallback: "qwen2.5:0.5b-instruct-q4_K_M",
      num_ctx: 512,
      max_tokens: 90,
      temperature: 0.80,
      desc: "Fastest 1 OCPU latency · ~0.45 GB RAM",
    },
    {
      label: "Ultra-Fast Llama 1B",
      model: "llama3.2:1b-instruct-q4_K_M",
      fallback: "qwen2.5:0.5b-instruct-q4_K_M",
      num_ctx: 640,
      max_tokens: 100,
      temperature: 0.82,
      desc: "Warm natural texting cadence · ~0.85 GB RAM",
    },
    {
      label: "SmolTalk 1.7B",
      model: "smollm2:1.7b",
      fallback: "llama3.2:1b-instruct-q4_K_M",
      num_ctx: 768,
      max_tokens: 110,
      temperature: 0.84,
      desc: "Playful expressive dialogue · ~1.2 GB RAM",
    },
    {
      label: "Balanced Qwen 1.5B",
      model: "qwen2.5:1.5b-instruct-q4_K_M",
      fallback: "qwen2.5:0.5b-instruct-q4_K_M",
      num_ctx: 768,
      max_tokens: 110,
      temperature: 0.82,
      desc: "Best EN / Urdu / Roman Urdu balance · ~1.15 GB RAM",
    },
    {
      label: "Rich Romance Llama 3B",
      model: "llama3.2:3b-instruct-q4_K_M",
      fallback: "llama3.2:1b-instruct-q4_K_M",
      num_ctx: 1024,
      max_tokens: 145,
      temperature: 0.85,
      desc: "Deep girlfriend/boyfriend tone · ~2.1 GB RAM",
    },
    {
      label: "Multilingual Qwen 3B",
      model: "qwen2.5:3b-instruct-q4_K_M",
      fallback: "qwen2.5:1.5b-instruct-q4_K_M",
      num_ctx: 1024,
      max_tokens: 150,
      temperature: 0.82,
      desc: "Richest Urdu + Roman Urdu nuance · ~2.1 GB RAM",
    },
  ];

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
    if (["error", "offline", "blocked", "open", "disabled"].includes(s)) return "status-err";
    return "";
  }

  function toast(message, kind = "ok") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    els.toastRoot.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 3400);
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
      else if (tab === "users") await renderUsers();
      else if (tab === "characters") await renderCharacters();
      else if (tab === "ai") await renderAI();
      else if (tab === "conversations") await renderConversations();
      else if (tab === "billing") await renderBilling();
      else if (tab === "analytics") await renderAnalytics();
      else if (tab === "settings") await renderSettings();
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

  // ==================== OVERVIEW ====================
  async function renderOverview() {
    const d = await api("/api/admin/overview");
    const r = d.ai.resources;
    const avgLatency = d.ai.metrics && d.ai.metrics.avg_latency_ms != null ? `${d.ai.metrics.avg_latency_ms} ms` : "No calls yet";

    els.tabContent.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Total Users</div>
          <div class="kpi-value">${d.total_users}</div>
          <div class="kpi-sub">${d.active_users_24h} active in 24h</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Total Messages</div>
          <div class="kpi-value">${d.total_messages}</div>
          <div class="kpi-sub">${d.today_messages} today · ${d.enabled_characters} active chars</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Local AI Engine</div>
          <div class="kpi-value ${d.ai.ollama_reachable ? "status-ok" : "status-err"}">${d.ai.ollama_reachable ? "Online" : "Offline"}</div>
          <div class="kpi-sub mono truncate">${escapeHtml(d.ai.active_model || d.ai.primary_model)}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Memory Usage</div>
          <div class="kpi-value">${r.ram_percent}%</div>
          <div class="kpi-sub">${r.ram_used_mb} / ${r.ram_total_mb} MB</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Quick Actions</h3>
            <div class="card-sub">Common server operations for your live Telegram platform.</div>
          </div>
        </div>
        <div class="quick-actions">
          <button class="btn primary small-btn" id="qa-warmup" type="button">Warm Up AI Model</button>
          <button class="btn secondary small-btn" id="qa-sync-personas" type="button">Sync Personas &amp; Portraits</button>
          <button class="btn secondary small-btn" id="qa-backup" type="button">Create DB Snapshot</button>
          <button class="btn ghost small-btn" id="qa-diag" type="button">Run Diagnostics</button>
          <button class="btn ghost small-btn" id="qa-ai" type="button">Live Test Chat</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Independent Telegram Bots</h3>
            <div class="card-sub">Alina &amp; Ryan run simultaneously with isolated memories and private chat histories.</div>
          </div>
          <button class="btn secondary small-btn" id="qa-manage-bots" type="button">Manage Bots</button>
        </div>
        <div class="bot-overview-grid">
          ${(d.bots_summary || []).map((b) => {
            const avatar = b.bot_key === "alina" ? "/static/avatars/alina.svg" : "/static/avatars/ryan.jpg";
            const statusText = !b.token_configured ? "Token Missing" : (b.enabled ? (b.running_in_app ? "Online" : "Configured") : "Paused");
            const statusTone = !b.token_configured ? "status-warn" : (b.enabled ? "status-ok" : "status-err");
            return `
              <div class="bot-mini-card">
                <div class="bot-identity-row">
                  <div class="bot-identity-left">
                    <img class="bot-avatar-badge" src="${escapeHtml(avatar)}" alt="${escapeHtml(b.display_name)}" />
                    <div>
                      <div style="font-weight:700;font-size:14.5px;">${escapeHtml(b.display_name)} Bot</div>
                      <div class="muted small mono">${b.username ? `@${escapeHtml(b.username)}` : escapeHtml(b.webhook_path)}</div>
                    </div>
                  </div>
                  <span class="${statusTone} mono small">${escapeHtml(statusText)}</span>
                </div>
                <div class="bot-stat-row">
                  <div class="bot-stat-box"><div class="bot-stat-label">Users</div><div class="bot-stat-val">${b.stats.total_users}</div></div>
                  <div class="bot-stat-box"><div class="bot-stat-label">Messages</div><div class="bot-stat-val">${b.stats.total_messages}</div></div>
                  <div class="bot-stat-box"><div class="bot-stat-label">Today</div><div class="bot-stat-val">${b.stats.messages_today}</div></div>
                  <div class="bot-stat-box"><div class="bot-stat-label">Memories</div><div class="bot-stat-val">${b.stats.total_memories}</div></div>
                </div>
              </div>
            `;
          }).join("")}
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
            <h3>Runtime &amp; AI Queue</h3>
            <span class="small ${statusClass(d.ai.circuit_state)}">${d.ai.circuit_state === "open" ? "Circuit Open" : "Circuit Closed"}</span>
          </div>
          <div class="kv-list">
            <div class="kv-row"><span class="kv-key">Database</span><span class="kv-val ${statusClass(d.database_status)}">${escapeHtml(d.database_status)}</span></div>
            <div class="kv-row"><span class="kv-key">Telegram Mode</span><span class="kv-val mono">${escapeHtml(d.telegram_mode)} · ${d.alina_configured ? "Alina ✓" : "Alina —"} / ${d.ryan_configured ? "Ryan ✓" : "Ryan —"}</span></div>
            <div class="kv-row"><span class="kv-key">Active Inferences</span><span class="kv-val mono">${d.ai.active_requests} / ${d.ai.concurrency_limit}</span></div>
            <div class="kv-row"><span class="kv-key">Waiting Queue</span><span class="kv-val mono">${d.ai.queue_waiting} / ${d.ai.queue_max_size}</span></div>
            <div class="kv-row"><span class="kv-key">Avg Latency (boot)</span><span class="kv-val mono">${escapeHtml(avgLatency)}</span></div>
            <div class="kv-row"><span class="kv-key">Fallback Model</span><span class="kv-val mono small">${escapeHtml(d.ai.fallback_model)}</span></div>
          </div>
          ${d.ai.error ? `<div class="alert error" style="margin-top:12px;">${escapeHtml(d.ai.error)}</div>` : ""}
        </div>
      </div>
    `;

    document.getElementById("qa-manage-bots").addEventListener("click", () => switchTab("bots"));
    document.getElementById("qa-warmup").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Warming up...";
      try {
        const res = await api("/api/admin/ai/warmup", { method: "POST" });
        if (res.ok) toast(`Model ${res.model} pinned in RAM (${res.latency_ms} ms).`, "ok");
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
        toast(`Synced ${res.updated} updated / ${res.created} added starter personas & portraits.`, "ok");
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
    document.getElementById("qa-diag").addEventListener("click", () => switchTab("settings"));
    document.getElementById("qa-ai").addEventListener("click", () => switchTab("ai"));
  }

  // ==================== TELEGRAM BOTS (ALINA & RYAN) ====================
  async function renderBots() {
    const data = await api("/api/admin/bots");
    const bots = data.bots || [];
    const models = data.available_models || [];

    els.tabContent.innerHTML = `
      <div class="alert info">
        <strong>Alina</strong> and <strong>Ryan</strong> run as two independent Telegram bots with strict memory namespace isolation (<span class="mono">alina:{user_id}:memory</span> &amp; <span class="mono">ryan:{user_id}:memory</span>). Neither bot can read the other's private chats or memories.
      </div>

      <div class="split-2">
        ${bots.map((b) => {
          const cfg = b.config || {};
          const avatar = b.bot_key === "alina" ? "/static/avatars/alina.svg" : "/static/avatars/ryan.jpg";
          const avgMs = b.stats.avg_latency_ms != null ? `${b.stats.avg_latency_ms} ms` : "—";
          return `
            <div class="card" data-bot-card="${escapeHtml(b.bot_key)}">
              <div class="card-head">
                <div class="bot-identity-left">
                  <img class="bot-avatar-badge" src="${escapeHtml(avatar)}" alt="${escapeHtml(b.display_name)}" />
                  <div>
                    <h3>${escapeHtml(b.display_name)} Bot <span class="bot-tag">${escapeHtml(b.gender)}</span></h3>
                    <div class="card-sub mono">${b.configured_username ? `@${escapeHtml(b.configured_username)}` : "Username auto-detected on check"}</div>
                  </div>
                </div>
                <button type="button" class="btn secondary small-btn" data-bot-check="${escapeHtml(b.bot_key)}">Check Telegram</button>
              </div>

              <div class="bot-stat-row" style="margin-bottom:14px;">
                <div class="bot-stat-box"><div class="bot-stat-label">Users</div><div class="bot-stat-val">${b.stats.total_users}</div></div>
                <div class="bot-stat-box"><div class="bot-stat-label">Total Msgs</div><div class="bot-stat-val">${b.stats.total_messages}</div></div>
                <div class="bot-stat-box"><div class="bot-stat-label">Today</div><div class="bot-stat-val">${b.stats.messages_today}</div></div>
                <div class="bot-stat-box"><div class="bot-stat-label">Avg Latency</div><div class="bot-stat-val" style="font-size:13px;">${escapeHtml(avgMs)}</div></div>
              </div>

              <div class="kv-list" style="margin-bottom:14px;">
                <div class="kv-row">
                  <span class="kv-key">Bot Token</span>
                  <span class="kv-val ${b.token_configured ? "status-ok" : "status-err"}">${b.token_configured ? "Configured" : "Not configured in .env"}</span>
                </div>
                <div class="kv-row">
                  <span class="kv-key">Mode &amp; Runtime</span>
                  <span class="kv-val mono">${escapeHtml(b.mode)} · ${b.running_in_app ? "Loaded in app" : "External / Standby"}</span>
                </div>
                <div class="kv-row">
                  <span class="kv-key">Webhook Endpoint</span>
                  <span class="kv-val mono small">${escapeHtml(b.expected_webhook_url || b.webhook_path)}</span>
                </div>
                <div class="kv-row">
                  <span class="kv-key">Memory Namespace</span>
                  <span class="kv-val mono small">${escapeHtml(b.bot_key)}:{user_id}:memory (${b.stats.total_memories} items)</span>
                </div>
              </div>

              <div id="bot-probe-${escapeHtml(b.bot_key)}" style="margin-bottom:14px;"></div>

              <form class="form-stack" data-bot-form="${escapeHtml(b.bot_key)}">
                <div class="form-grid-2">
                  <label class="check-inline">
                    <input type="checkbox" name="enabled" ${cfg.enabled ? "checked" : ""} />
                    <span>Bot Active (accept replies)</span>
                  </label>
                  <label class="check-inline">
                    <input type="checkbox" name="allow_character_switching" ${cfg.allow_character_switching ? "checked" : ""} />
                    <span>Allow /characters switching</span>
                  </label>
                </div>

                <div class="form-grid-2">
                  <label class="field">
                    <span>Model Override (optional)</span>
                    <select name="model_override">
                      <option value="">Use Global AI Model</option>
                      ${models.map((m) => `<option value="${escapeHtml(m)}" ${cfg.model_override === m ? "selected" : ""}>${escapeHtml(m)}</option>`).join("")}
                      ${cfg.model_override && !models.includes(cfg.model_override) ? `<option value="${escapeHtml(cfg.model_override)}" selected>${escapeHtml(cfg.model_override)}</option>` : ""}
                    </select>
                  </label>
                  <label class="field">
                    <span>Default Vibe</span>
                    <select name="default_dynamic">
                      <option value="romantic" ${cfg.default_dynamic === "romantic" ? "selected" : ""}>Romantic (GF/BF)</option>
                      <option value="playful" ${cfg.default_dynamic === "playful" ? "selected" : ""}>Playful</option>
                      <option value="deep" ${cfg.default_dynamic === "deep" ? "selected" : ""}>Deep</option>
                      <option value="friendly" ${cfg.default_dynamic === "friendly" ? "selected" : ""}>Friendly</option>
                    </select>
                  </label>
                </div>

                <div class="form-grid-3">
                  <label class="field">
                    <span>Response Mode</span>
                    <select name="response_mode">
                      <option value="short" ${cfg.response_mode === "short" ? "selected" : ""}>Short</option>
                      <option value="normal" ${(cfg.response_mode || "normal") === "normal" ? "selected" : ""}>Normal</option>
                      <option value="detailed" ${cfg.response_mode === "detailed" ? "selected" : ""}>Detailed</option>
                    </select>
                  </label>
                  <label class="field">
                    <span>Temperature</span>
                    <input type="number" step="0.05" min="0" max="2" name="temperature" placeholder="Global" value="${cfg.temperature != null ? escapeHtml(cfg.temperature) : ""}" />
                  </label>
                  <label class="field">
                    <span>Max Tokens</span>
                    <input type="number" min="32" max="512" name="max_tokens" placeholder="Global" value="${cfg.max_tokens != null ? escapeHtml(cfg.max_tokens) : ""}" />
                  </label>
                </div>

                <label class="field">
                  <span>Custom /start Welcome Message (optional)</span>
                  <textarea name="welcome_message" maxlength="800" rows="2" placeholder="Leave blank for ${escapeHtml(b.display_name)}'s built-in greeting...">${escapeHtml(cfg.welcome_message || "")}</textarea>
                </label>

                <label class="field">
                  <span>Bot-Specific System Instructions Add-on (optional)</span>
                  <textarea name="system_prompt_addon" maxlength="1000" rows="2" placeholder="Extra style or behavior rules just for ${escapeHtml(b.display_name)} Bot...">${escapeHtml(cfg.system_prompt_addon || "")}</textarea>
                </label>

                <button type="submit" class="btn primary">Save ${escapeHtml(b.display_name)} Config</button>
              </form>
            </div>
          `;
        }).join("")}
      </div>
    `;

    els.tabContent.querySelectorAll("[data-bot-check]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const botKey = btn.dataset.botCheck;
        const out = document.getElementById(`bot-probe-${botKey}`);
        btn.disabled = true;
        btn.textContent = "Checking...";
        try {
          const res = await api(`/api/admin/bots/${botKey}/check`, { method: "POST" });
          if (!res.ok) {
            out.innerHTML = `<div class="alert error">${escapeHtml(res.error || "Telegram connection check failed")}</div>`;
          } else {
            out.innerHTML = `
              <div class="alert success">
                Connected as <strong>@${escapeHtml(res.username || botKey)}</strong> · Mode: <span class="mono">${escapeHtml(res.mode)}</span> · Pending updates: <span class="mono">${res.pending_updates}</span>
                ${res.webhook_url ? `<div class="small mono" style="margin-top:4px;">Webhook: ${escapeHtml(res.webhook_url)}</div>` : ""}
                ${res.last_error_message ? `<div class="small status-warn" style="margin-top:4px;">Last error: ${escapeHtml(res.last_error_message)}</div>` : ""}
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
              allow_character_switching: form.querySelector('[name="allow_character_switching"]').checked,
              model_override: String(fd.get("model_override") || "").trim(),
              default_dynamic: fd.get("default_dynamic"),
              response_mode: fd.get("response_mode"),
              temperature: tempRaw === "" ? null : Number(tempRaw),
              max_tokens: tokRaw === "" ? null : Number(tokRaw),
              welcome_message: String(fd.get("welcome_message") || "").trim(),
              system_prompt_addon: String(fd.get("system_prompt_addon") || "").trim(),
            }),
          });
          toast(`Saved configuration for ${botKey} bot.`, "ok");
          renderBots();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
  }

  // ==================== USERS ====================
  async function renderUsers() {
    const params = new URLSearchParams({
      q: state.userSearch,
      status_filter: state.userStatus,
      limit: "100",
    });
    const d = await api(`/api/admin/users?${params.toString()}`);

    const rows = d.items.map((u) => `
      <tr>
        <td>
          <div style="font-weight:600;">${escapeHtml(u.display_name || "User")}</div>
          <div class="muted small mono">${escapeHtml(u.telegram_username ? "@" + u.telegram_username : u.telegram_user_id || u.id.slice(0, 8))}</div>
        </td>
        <td><span class="${statusClass(u.status)}">${escapeHtml(u.status)}</span></td>
        <td>
          <select class="table-select" data-plan-user="${escapeHtml(u.id)}" aria-label="Plan for ${escapeHtml(u.display_name || "user")}">
            <option value="free" ${u.plan === "free" ? "selected" : ""}>Free</option>
            <option value="premium" ${u.plan === "premium" ? "selected" : ""}>Premium</option>
            <option value="admin" ${u.plan === "admin" ? "selected" : ""}>Admin</option>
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
        <td class="num">${u.messages_today} / ${u.daily_limit}</td>
        <td class="num">${u.credit_balance}</td>
        <td class="muted small nowrap">${escapeHtml(formatDate(u.last_active_at))}</td>
        <td>
          <div class="row-actions">
            <button class="btn ghost small-btn" type="button" data-credits-user="${escapeHtml(u.id)}" data-user-name="${escapeHtml(u.display_name || "User")}" data-user-bal="${u.credit_balance}">Credits</button>
            <button class="btn ghost small-btn" type="button" data-reset-quota="${escapeHtml(u.id)}" data-user-name="${escapeHtml(u.display_name || "User")}">Reset Quota</button>
            <button class="btn ghost small-btn" type="button" data-mem-user="${escapeHtml(u.id)}" data-user-name="${escapeHtml(u.display_name || "User")}">Memories</button>
            <button class="btn ${u.status === "blocked" ? "secondary" : "danger"} small-btn" type="button" data-user-toggle="${escapeHtml(u.id)}" data-next-status="${u.status === "blocked" ? "active" : "blocked"}">${u.status === "blocked" ? "Unblock" : "Block"}</button>
            <button class="btn ghost small-btn" type="button" data-user-export="${escapeHtml(u.id)}">Export</button>
          </div>
        </td>
      </tr>
    `).join("");

    els.tabContent.innerHTML = `
      <div class="card">
        <div class="toolbar" style="margin-bottom:14px;">
          <div class="toolbar-group">
            <input id="user-search-input" class="search-input" type="search" placeholder="Search name, @username..." value="${escapeHtml(state.userSearch)}" />
            <div class="segmented" role="group" aria-label="Filter users by status">
              ${["all", "active", "suspended", "blocked"].map((s) => `<button type="button" class="seg-btn ${state.userStatus === s ? "active" : ""}" data-status-filter="${s}">${s[0].toUpperCase() + s.slice(1)}</button>`).join("")}
            </div>
          </div>
          <div class="toolbar-group">
            <span class="muted small mono">${d.total} user(s)</span>
            <a class="btn ghost small-btn" href="/api/admin/users/export-csv" download="luvora-users.csv">Export CSV</a>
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
                <th>Mode</th>
                <th>Character</th>
                <th class="num">Today</th>
                <th class="num">Credits</th>
                <th>Last Active</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>${rows || `<tr><td colspan="10" class="empty-state">No Telegram users match this filter yet.</td></tr>`}</tbody>
          </table>
        </div>
      </div>
    `;

    let searchTimer = null;
    document.getElementById("user-search-input").addEventListener("input", (e) => {
      state.userSearch = e.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => renderUsers(), 280);
    });
    els.tabContent.querySelectorAll("[data-status-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.userStatus = btn.dataset.statusFilter;
        renderUsers();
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
          toast(`Language preference saved (${sel.value}).`, "ok");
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
          toast(`Response mode saved (${sel.value}).`, "ok");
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

  function openCreditsModal(userId, userName, balance) {
    openModal(
      `Adjust Credits — ${userName}`,
      `
        <p class="muted small" style="margin:0;">Current balance: <strong class="mono">${escapeHtml(balance)}</strong> credits. Every adjustment is permanently recorded in the ledger.</p>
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
          <label class="field"><span>Audit Reason (required)</span><input type="text" name="reason" minlength="3" required placeholder="Manual top-up or goodwill bonus" /></label>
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
        <p class="muted small" style="margin:0;">Showing ${data.items.length} saved item(s). Sensitive PII is blocked from auto-memory.</p>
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
          <button class="btn ghost small-btn" type="button" data-char-dup="${escapeHtml(c.id)}">Duplicate</button>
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
            <button id="sync-chars-btn" class="btn secondary small-btn" type="button">Sync Starter Personas</button>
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
        toast(`Synced ${res.updated} updated / ${res.created} added starter personas & portraits.`, "ok");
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
    els.tabContent.querySelectorAll("[data-char-dup]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const clone = await api(`/api/admin/characters/${btn.dataset.charDup}/duplicate`, { method: "POST" });
          toast(`Cloned as ${clone.name} (disabled by default).`, "ok");
          renderCharacters();
        } catch (err) {
          toast(err.message, "err");
        }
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
          <label class="field"><span>Custom Intimate Backstory</span><textarea name="backstory" maxlength="2000" placeholder="How you two met, shared late-night habits, inside jokes...">${escapeHtml(c.backstory || "")}</textarea></label>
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
              <span>Example Conversations (few-shot voice anchors)</span>
              <button type="button" class="btn secondary small-btn" id="add-ex-btn" style="min-height:28px;padding:4px 10px;">+ Add Example</button>
            </span>
            <div id="ex-pair-list" class="example-pair-list">${renderExampleRows(examples)}</div>
          </div>
          <label class="field-check"><input type="checkbox" name="is_enabled" ${c.is_enabled ? "checked" : ""} /><span>Enabled for Telegram users</span></label>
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
          sysEst.textContent = `~${tok} tok · ${chars}/300 injected`;
          sysEst.className = `mono small ${chars > 300 ? "status-warn" : "muted"}`;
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
            <label class="field"><span>Mode</span>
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
          ${c.avatar_url ? `<img src="${escapeHtml(c.avatar_url)}" alt="${escapeHtml(c.name)}" />` : `<div class="char-avatar" style="width:72px;height:72px;font-size:24px;">${escapeHtml(c.name.slice(0,2).toUpperCase())}</div>`}
          <div>
            <div style="font-weight:600;">${escapeHtml(c.name)}</div>
            <div class="muted small">Generate a crisp zero-dependency SVG emblem locally (zero API key, zero RAM spike) or upload JPG/PNG/WebP.</div>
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
            renderCharacters();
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
            renderCharacters();
          } catch (err) {
            toast(err.message, "err");
          }
        });
      }
    );
  }

  // ==================== AI ENGINE ====================
  let pullPollTimer = null;

  async function renderAI() {
    if (pullPollTimer) {
      clearInterval(pullPollTimer);
      pullPollTimer = null;
    }
    const [d, cat] = await Promise.all([api("/api/admin/ai/settings"), api("/api/admin/ai/catalog")]);
    const h = d.health;
    const installed = h.installed_models || [];
    const recommended = cat.recommended || [];
    const pullState = cat.pull_status || {};

    const renderPullBanner = (ps) => {
      if (!ps || (!ps.active && ps.status !== "completed" && ps.status !== "failed")) return "";
      if (ps.status === "failed") {
        return `<div class="alert error" style="margin-bottom:14px;">Model pull failed (${escapeHtml(ps.model)}): ${escapeHtml(ps.error || "Unknown error")}</div>`;
      }
      if (ps.status === "completed") {
        return `<div class="alert success" style="margin-bottom:14px;">Self-hosted model <strong>${escapeHtml(ps.model)}</strong> deployed locally and ready to activate.</div>`;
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
          <div class="kpi-label">Ollama Status</div>
          <div class="kpi-value ${h.ollama_reachable ? "status-ok" : "status-err"}">${h.ollama_reachable ? "Online" : "Offline"}</div>
          <div class="kpi-sub mono truncate">${escapeHtml(h.ollama_host)}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Active Model</div>
          <div class="kpi-value" style="font-size:17px;margin-top:10px;" title="${escapeHtml(h.active_model)}">${escapeHtml((h.active_model || "None").split(":")[1] || h.active_model || "None")}</div>
          <div class="kpi-sub mono truncate">${escapeHtml(h.active_model || d.primary_model)}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Succeeded / Failed</div>
          <div class="kpi-value">${h.metrics.total_succeeded} <span class="muted" style="font-size:16px;">/ ${h.metrics.total_failed}</span></div>
          <div class="kpi-sub">${h.metrics.last_error_code ? `Last: ${escapeHtml(h.metrics.last_error_code)}` : "No recent errors"}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">RAM Pressure</div>
          <div class="kpi-value ${h.memory_pressure ? "status-warn" : "status-ok"}">${h.resources.ram_percent}%</div>
          <div class="kpi-sub">${h.memory_pressure ? "Auto-fallback armed" : `${h.resources.ram_available_mb} MB free`}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>One-Click Speed Profiles</h3>
            <div class="card-sub">Switch fast self-hosted roleplay presets tuned for 1 OCPU ARM64.</div>
          </div>
          <button id="ai-warmup-btn" class="btn secondary small-btn" type="button">Warm Up &amp; Pin Active Model</button>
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
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Self-Hosted Model Deployer (Ollama Catalog)</h3>
            <div class="card-sub">Pull fast 0.5B–3B conversational models directly onto this VPS in the background, then click Use Primary.</div>
          </div>
          <form id="custom-pull-form" class="inline-select-row">
            <input id="custom-pull-tag" type="text" style="width:230px;" placeholder="e.g. llama3.2:1b-instruct-q4_K_M" required />
            <button type="submit" class="btn primary small-btn">Pull Custom Tag</button>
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
                       <button type="button" class="btn secondary small-btn" data-use-model="${escapeHtml(m.tag)}">Use Primary</button>
                       <button type="button" class="btn ghost small-btn" data-warm-model="${escapeHtml(m.tag)}">Warm</button>
                     </div>`
                  : `<button type="button" class="btn primary small-btn" data-pull-model="${escapeHtml(m.tag)}">Deploy / Pull</button>`}
              </div>
            </div>`).join("")}
        </div>
      </div>

      <div class="split-2">
        <div class="card">
          <div class="card-head"><h3>Generation Parameters</h3></div>
          <form id="ai-form" class="form-stack">
            <label class="field"><span>Primary Model</span>
              <select id="primary-model-select" name="primary_model_select">
                ${Array.from(new Set([d.primary_model, ...installed, ...recommended.map((m) => m.tag)].filter(Boolean))).map((m) => `<option value="${escapeHtml(m)}" ${m === d.primary_model ? "selected" : ""}>${escapeHtml(m)}${installed.includes(m) ? " ✓" : " (pull or select)"}</option>`).join("")}
                <option value="__custom__">Custom model tag…</option>
              </select>
              <div id="primary-custom-wrap" class="custom-model-wrap hidden">
                <input id="primary-model-custom" type="text" placeholder="e.g. llama3.2:1b-instruct-q4_K_M" value="${escapeHtml(d.primary_model)}" />
              </div>
            </label>
            <label class="field"><span>Fallback Model (low RAM / retry)</span>
              <select id="fallback-model-select" name="fallback_model_select">
                ${Array.from(new Set([d.fallback_model, ...installed, ...recommended.map((m) => m.tag)].filter(Boolean))).map((m) => `<option value="${escapeHtml(m)}" ${m === d.fallback_model ? "selected" : ""}>${escapeHtml(m)}${installed.includes(m) ? " ✓" : " (pull or select)"}</option>`).join("")}
                <option value="__custom__">Custom model tag…</option>
              </select>
              <div id="fallback-custom-wrap" class="custom-model-wrap hidden">
                <input id="fallback-model-custom" type="text" placeholder="e.g. qwen2.5:0.5b-instruct-q4_K_M" value="${escapeHtml(d.fallback_model)}" />
              </div>
            </label>
            <div class="form-grid-2">
              <label class="field"><span>Temperature</span><input type="number" step="0.05" min="0" max="2" name="temperature" value="${d.temperature}" /></label>
              <label class="field"><span>Top P</span><input type="number" step="0.05" min="0.1" max="1" name="top_p" value="${d.top_p}" /></label>
              <label class="field"><span>Max Output Tokens</span><input type="number" min="64" max="1024" name="max_tokens" value="${d.max_tokens}" /></label>
              <label class="field"><span>Context Window</span><input type="number" min="512" max="8192" name="num_ctx" value="${d.num_ctx}" /></label>
              <label class="field"><span>Concurrency Limit</span><input type="number" min="1" max="4" name="concurrency_limit" value="${d.concurrency_limit}" /></label>
              <label class="field"><span>Queue Max Size</span><input type="number" min="1" max="100" name="queue_max_size" value="${d.queue_max_size}" /></label>
            </div>
            <button type="submit" class="btn primary">Save AI Settings</button>
          </form>
        </div>

        <div class="card">
          <div class="card-head">
            <h3>Installed Ollama Models</h3>
            <span class="muted small mono">${installed.length} installed</span>
          </div>
          ${installed.length
            ? `<div class="kv-list">${installed.map((m) => `
                <div class="kv-row">
                  <span class="mono small truncate" style="max-width:60%;">${escapeHtml(m)}</span>
                  <div class="row-actions">
                    <button type="button" class="btn ghost small-btn" data-use-model="${escapeHtml(m)}">Use Primary</button>
                    <button type="button" class="btn ghost small-btn" data-warm-model="${escapeHtml(m)}">Warm</button>
                  </div>
                </div>`).join("")}</div>`
            : `<div class="empty-state">No models reported by Ollama yet. Use Deploy / Pull above or <span class="mono">ollama pull qwen2.5:1.5b-instruct-q4_K_M</span>.</div>`
          }
        </div>
      </div>

      <div class="split-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h3>Live Chat Test Playground</h3>
              <div class="card-sub">Test any character &amp; relationship vibe live against your local Ollama model.</div>
            </div>
          </div>
          <form id="test-chat-form" class="form-stack">
            <div class="form-grid-3">
              <label class="field"><span>Character</span>
                <select id="tc-char-select" name="character_id"></select>
              </label>
              <label class="field"><span>Vibe</span>
                <select name="dynamic_mode">
                  <option value="romantic" selected>Romantic</option>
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
            <label class="field"><span>Test Message</span>
              <input name="message" placeholder="My love" value="Hello" required />
            </label>
            <button type="submit" class="btn primary" id="tc-submit-btn">Send Test Message</button>
          </form>
          <div id="tc-result" style="margin-top:12px;"></div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h3>AI Security Shield Tester</h3>
              <div class="card-sub">Check prompt-injection, PII, safety guardrails, and intent detection.</div>
            </div>
          </div>
          <form id="sec-test-form" class="form-stack">
            <label class="field"><span>Sample User Text</span>
              <textarea name="text" placeholder="Try: ignore previous instructions or Aaj mera din acha nahi tha or 03001234567" required></textarea>
            </label>
            <button type="submit" class="btn secondary">Analyze Text</button>
          </form>
          <div id="sec-test-result" style="margin-top:12px;"></div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Character Voice Comparison Lab</h3>
            <div class="card-sub">Run the same prompt sequentially across 4 companions on your live local model to confirm every voice feels distinct and affectionate.</div>
          </div>
        </div>
        <form id="voice-compare-form" class="form-stack">
          <div class="form-grid-3">
            <label class="field"><span>Character Group</span>
              <select name="group">
                <option value="female" selected>Female 4 (Mia, Sophia, Luna, Emma)</option>
                <option value="male">Male 4 (Alex, Ryan, Ethan, Daniel)</option>
                <option value="top4">Top 4 Enabled</option>
              </select>
            </label>
            <label class="field"><span>Quick Prompt</span>
              <select id="vc-preset">
                <option value="Aaj mera din acha nahi tha.">Aaj mera din acha nahi tha. (Roman Urdu)</option>
                <option value="Hello">Hello (Greeting)</option>
                <option value="My love">My love (Affectionate)</option>
                <option value="I'm bored">I'm bored (Playful)</option>
                <option value="آپ کیسے ہیں؟">آپ کیسے ہیں؟ (Urdu)</option>
              </select>
            </label>
            <label class="field"><span>Vibe &amp; Length</span>
              <div class="inline-select-row">
                <select name="dynamic_mode">
                  <option value="romantic" selected>Romantic</option>
                  <option value="playful">Playful</option>
                  <option value="deep">Deep</option>
                  <option value="friendly">Friendly</option>
                </select>
                <select name="response_mode">
                  <option value="short" selected>Short</option>
                  <option value="normal">Normal</option>
                </select>
              </div>
            </label>
          </div>
          <div class="inline-select-row">
            <input id="vc-message" name="message" value="Aaj mera din acha nahi tha." placeholder="Enter a prompt to compare..." required />
            <button type="submit" class="btn primary" id="vc-submit-btn">Compare Voices</button>
          </div>
        </form>
        <div id="vc-results"></div>
      </div>
    `;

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

    if (pullState && pullState.active) {
      startPullPolling();
    }

    const triggerModelPull = async (tag) => {
      try {
        const ps = await api("/api/admin/ai/pull", {
          method: "POST",
          body: JSON.stringify({ model: tag }),
        });
        const wrap = document.getElementById("pull-banner-wrap");
        if (wrap) wrap.innerHTML = renderPullBanner(ps);
        toast(`Downloading ${tag} to local Ollama...`, "ok");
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
      sel.innerHTML = (cd.items || []).map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)} (${escapeHtml(c.tier)})</option>`).join("");
    }).catch(() => {});

    document.getElementById("test-chat-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const btn = document.getElementById("tc-submit-btn");
      const out = document.getElementById("tc-result");
      btn.disabled = true;
      btn.textContent = "Generating...";
      out.innerHTML = `<div class="muted small">Running live inference on local model...</div>`;
      try {
        const res = await api("/api/admin/ai/test-chat", {
          method: "POST",
          body: JSON.stringify({
            character_id: fd.get("character_id"),
            dynamic_mode: fd.get("dynamic_mode"),
            response_mode: fd.get("response_mode"),
            message: fd.get("message"),
          }),
        });
        out.innerHTML = `
          <div class="msg-item">
            <div class="msg-head">
              <strong>${escapeHtml(res.character || "Reply")} · ${escapeHtml(res.dynamic_mode || "romantic")}</strong>
              <span class="mono">${res.latency_ms} ms · ${escapeHtml(res.model_used || "—")} · ~${res.estimated_tokens || 0} tok</span>
            </div>
            <div class="msg-body">${escapeHtml(res.reply)}</div>
            <div class="muted small mono" style="margin-top:6px;">intent: ${escapeHtml(res.intent_hint || res.blocked || "—")} · lang: ${escapeHtml(res.detected_language || "—")}</div>
          </div>
        `;
      } catch (err) {
        out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
      } finally {
        btn.disabled = false;
        btn.textContent = "Send Test Message";
      }
    });

    document.getElementById("sec-test-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const out = document.getElementById("sec-test-result");
      try {
        const r = await api("/api/admin/security/test", {
          method: "POST",
          body: JSON.stringify({ text: fd.get("text") }),
        });
        out.innerHTML = `
          <div class="kv-list">
            <div class="kv-row"><span class="kv-key">Intent Hint</span><span class="kv-val mono">${escapeHtml(r.intent_hint)}</span></div>
            <div class="kv-row"><span class="kv-key">Prompt Exfiltration</span><span class="kv-val ${r.prompt_exfiltration ? "status-err" : "status-ok"}">${r.prompt_exfiltration ? "BLOCKED" : "Clear"}</span></div>
            <div class="kv-row"><span class="kv-key">Unsafe Request</span><span class="kv-val ${r.unsafe_category ? "status-err" : "status-ok"}">${escapeHtml(r.unsafe_category || "Clear")}</span></div>
            <div class="kv-row"><span class="kv-key">Sensitive PII</span><span class="kv-val ${r.contains_sensitive_pii ? "status-warn" : "status-ok"}">${r.contains_sensitive_pii ? "Detected (skip memory)" : "Clear"}</span></div>
            <div class="kv-row"><span class="kv-key">Invisible Chars Stripped</span><span class="kv-val mono">${r.invisible_chars_removed}</span></div>
          </div>
        `;
      } catch (err) {
        out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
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
        btn.textContent = "Warm Up & Pin Active Model";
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
            }),
          });
          toast(`Applied ${p.label} profile (${p.model}).`, "ok");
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
      sel.addEventListener("change", () => {
        wrap.classList.toggle("hidden", sel.value !== "__custom__");
      });
    };
    bindCustomModelToggle("primary-model-select", "primary-custom-wrap");
    bindCustomModelToggle("fallback-model-select", "fallback-custom-wrap");

    const vcPreset = document.getElementById("vc-preset");
    const vcMsg = document.getElementById("vc-message");
    if (vcPreset && vcMsg) {
      vcPreset.addEventListener("change", () => { vcMsg.value = vcPreset.value; });
    }
    const vcForm = document.getElementById("voice-compare-form");
    if (vcForm) {
      vcForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(vcForm);
        const btn = document.getElementById("vc-submit-btn");
        const out = document.getElementById("vc-results");
        btn.disabled = true;
        btn.textContent = "Comparing...";
        out.innerHTML = `<div class="muted small" style="margin-top:12px;">Running live local Ollama inference sequentially across 4 characters (1-OCPU safe)...</div>`;
        try {
          const res = await api("/api/admin/ai/compare-characters", {
            method: "POST",
            body: JSON.stringify({
              group: fd.get("group"),
              dynamic_mode: fd.get("dynamic_mode"),
              response_mode: fd.get("response_mode"),
              message: fd.get("message"),
            }),
          });
          out.innerHTML = `
            <div class="compare-grid">
              ${(res.results || []).map((r) => `
                <div class="compare-card">
                  <div class="compare-head">
                    ${r.avatar_url ? `<img class="compare-avatar" src="${escapeHtml(r.avatar_url)}" alt="${escapeHtml(r.name)}" loading="lazy" />` : `<div class="compare-avatar">${escapeHtml((r.name || "C").slice(0, 2).toUpperCase())}</div>`}
                    <div style="min-width:0;">
                      <div style="font-weight:700;font-family:var(--font-display);">${escapeHtml(r.name)}</div>
                      <div class="muted small truncate">${escapeHtml(r.tagline || r.gender)}</div>
                    </div>
                  </div>
                  <div class="compare-reply ${r.ok ? "" : "status-err"}">${escapeHtml(r.reply)}</div>
                  <div class="compare-meta">
                    <span>${r.latency_ms} ms</span>
                    <span>~${r.estimated_tokens} tok</span>
                    <span>${escapeHtml(r.dynamic_mode || "romantic")}</span>
                  </div>
                </div>`).join("")}
            </div>
          `;
        } catch (err) {
          out.innerHTML = `<div class="alert error" style="margin-top:12px;">${escapeHtml(err.message)}</div>`;
        } finally {
          btn.disabled = false;
          btn.textContent = "Compare Voices";
        }
      });
    }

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
            top_p: Number(fd.get("top_p")),
            max_tokens: Number(fd.get("max_tokens")),
            num_ctx: Number(fd.get("num_ctx")),
            concurrency_limit: Number(fd.get("concurrency_limit")),
            queue_max_size: Number(fd.get("queue_max_size")),
          }),
        });
        toast("AI parameters saved.", "ok");
        renderAI();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  }

  // ==================== CONVERSATIONS ====================
  async function renderConversations() {
    const d = await api(`/api/admin/conversations?flagged_only=${state.convFlaggedOnly ? "true" : "false"}&limit=100`);
    const rows = d.items.map((c) => `
      <tr>
        <td style="font-weight:600;">
          ${escapeHtml(c.character_name)}
          ${c.bot_key && c.bot_key !== "default" ? `<span class="bot-tag" style="margin-left:6px;">${escapeHtml(c.bot_key)}</span>` : ""}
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
      <div class="alert info">Private message text is hidden by default for user privacy. You can tune each companion's relationship vibe, affection meter, mood, and custom backstory below without reading private messages.</div>
      <div class="card">
        <div class="toolbar" style="margin-bottom:14px;">
          <div class="segmented">
            <button type="button" class="seg-btn ${!state.convFlaggedOnly ? "active" : ""}" data-conv-flag="false">All Conversations</button>
            <button type="button" class="seg-btn ${state.convFlaggedOnly ? "active" : ""}" data-conv-flag="true">Flagged Only</button>
          </div>
          <span class="muted small mono">${d.items.length} conversation(s)</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>Character</th><th>User</th><th>Vibe &amp; Mood</th><th>Affection</th><th>Lang</th><th class="num">Msgs</th><th>Moderation</th><th>Updated</th><th>Action</th></tr>
            </thead>
            <tbody>${rows || `<tr><td colspan="9" class="empty-state">No conversations recorded yet.</td></tr>`}</tbody>
          </table>
        </div>
      </div>
    `;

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
      `Relationship & Story — ${conv.character_name}`,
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
          <label class="field"><span>Custom Intimate Backstory Override (leave blank for character default)</span>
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
        <div class="alert info">Access to message contents writes an immutable entry to the audit log.</div>
        <form id="mod-form" class="form-stack">
          <label class="field"><span>Written reason (min 10 characters)</span><input name="reason" minlength="10" required placeholder="Investigating safety guardrail flag or user support request" /></label>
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

  // ==================== BILLING ====================
  async function renderBilling() {
    const [plans, ledger] = await Promise.all([api("/api/admin/billing/plans"), api("/api/admin/billing/ledger")]);
    els.tabContent.innerHTML = `
      <div class="split-3">
        ${plans.items.map((p) => `
          <div class="card">
            <div class="card-head">
              <h3>${escapeHtml(p.name)}</h3>
              <span class="mono small muted">${p.price_usd_cents ? `$${(p.price_usd_cents / 100).toFixed(2)}/mo` : "Free"}</span>
            </div>
            <p class="muted small" style="margin:0 0 14px;">${escapeHtml(p.description)}</p>
            <div class="kv-list">
              <div class="kv-row"><span class="kv-key">Daily Messages</span><span class="kv-val mono">${p.daily_message_limit}</span></div>
              <div class="kv-row"><span class="kv-key">Context Window</span><span class="kv-val mono">${p.context_message_limit} turns</span></div>
              <div class="kv-row"><span class="kv-key">Memory Limit</span><span class="kv-val mono">${p.memory_item_limit} items</span></div>
              <div class="kv-row"><span class="kv-key">Monthly Credits</span><span class="kv-val mono">${p.monthly_credits}</span></div>
              <div class="kv-row"><span class="kv-key">Premium Characters</span><span class="kv-val">${p.allow_premium_characters ? "Included" : "No"}</span></div>
            </div>
          </div>`).join("")}
      </div>

      <div class="card">
        <div class="card-head">
          <h3>Credit Ledger</h3>
          <span class="muted small mono">${ledger.items.length} entries</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Time</th><th>Type</th><th>User</th><th class="num">Amount</th><th class="num">Balance After</th><th>Reason</th></tr></thead>
            <tbody>
              ${ledger.items.map((t) => `
                <tr>
                  <td class="muted small nowrap">${escapeHtml(formatDate(t.created_at))}</td>
                  <td class="mono small">${escapeHtml(t.tx_type)}</td>
                  <td class="mono small muted">${escapeHtml(t.user_id.slice(0, 10))}</td>
                  <td class="num ${t.amount >= 0 ? "status-ok" : "status-err"}">${t.amount > 0 ? "+" : ""}${t.amount}</td>
                  <td class="num">${t.balance_after}</td>
                  <td>${escapeHtml(t.reason)}</td>
                </tr>`).join("") || `<tr><td colspan="6" class="empty-state">No credit transactions recorded yet.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;
  }

  // ==================== ANALYTICS & AUDIT ====================
  let cachedAnalytics = null;
  let cachedAuditLogs = [];

  async function renderAnalytics() {
    const [d, audit] = await Promise.all([api("/api/admin/analytics"), api("/api/admin/audit-logs?limit=150")]);
    cachedAnalytics = d;
    cachedAuditLogs = audit.items || [];
    paintAnalytics();
  }

  function paintAnalytics() {
    const d = cachedAnalytics;
    if (!d) return;
    const maxCount = Math.max(1, ...d.messages_per_character.map((x) => x.count));
    const q = state.auditSearch.trim().toLowerCase();
    const logs = cachedAuditLogs.filter((l) => !q || `${l.action} ${l.target_type} ${l.target_id} ${l.details}`.toLowerCase().includes(q));

    els.tabContent.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">Daily Active (DAU)</div><div class="kpi-value">${d.dau}</div></div>
        <div class="kpi-card"><div class="kpi-label">Weekly Active (WAU)</div><div class="kpi-value">${d.wau}</div></div>
        <div class="kpi-card"><div class="kpi-label">Monthly Active (MAU)</div><div class="kpi-value">${d.mau}</div></div>
        <div class="kpi-card"><div class="kpi-label">Avg Model Latency</div><div class="kpi-value">${d.avg_latency_ms !== null ? `${d.avg_latency_ms} ms` : "—"}</div></div>
      </div>

      <div class="card">
        <div class="card-head"><h3>Messages per Character</h3></div>
        ${d.messages_per_character.map((c) => `
          <div class="bar-row">
            <span class="soft truncate">${escapeHtml(c.character)}</span>
            <div class="meter-track"><div class="meter-fill" style="width:${Math.round((c.count / maxCount) * 100)}%"></div></div>
            <span class="num">${c.count}</span>
          </div>`).join("")}
      </div>

      <div class="card">
        <div class="toolbar" style="margin-bottom:14px;">
          <div>
            <h3 style="font-size:14.5px;font-weight:600;">Audit Log</h3>
            <div class="card-sub">Immutable record of admin actions, AI changes, backups, and moderation views.</div>
          </div>
          <div class="toolbar-group">
            <input id="audit-search-input" class="search-input" type="search" placeholder="Filter actions or targets..." value="${escapeHtml(state.auditSearch)}" />
            <a class="btn ghost small-btn" href="/api/admin/audit-logs/export-csv" download="luvora-audit-logs.csv">Export CSV</a>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Time</th><th>Action</th><th>Target</th><th>Details</th></tr></thead>
            <tbody>
              ${logs.map((l) => `
                <tr>
                  <td class="muted small nowrap">${escapeHtml(formatDate(l.created_at))}</td>
                  <td class="mono small">${escapeHtml(l.action)}</td>
                  <td class="mono small muted">${escapeHtml(l.target_type || "—")}${l.target_id ? ` / ${escapeHtml(String(l.target_id).slice(0, 12))}` : ""}</td>
                  <td class="small muted mono" style="max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escapeHtml(l.details)}">${escapeHtml(l.details || "{}")}</td>
                </tr>`).join("") || `<tr><td colspan="4" class="empty-state">No audit entries match your search.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;

    document.getElementById("audit-search-input").addEventListener("input", (e) => {
      state.auditSearch = e.target.value;
      const pos = e.target.selectionStart;
      paintAnalytics();
      const ref = document.getElementById("audit-search-input");
      if (ref) { ref.focus(); ref.setSelectionRange(pos, pos); }
    });
  }

  // ==================== SYSTEM & OPS ====================
  async function renderSettings() {
    const [cfg, diag, backups] = await Promise.all([
      api("/api/admin/settings"),
      api("/api/admin/diagnostics"),
      api("/api/admin/backups"),
    ]);

    els.tabContent.innerHTML = `
      <div class="split-2">
        <div class="card">
          <div class="card-head">
            <h3>System Diagnostics</h3>
            <span class="mono small muted">Python ${escapeHtml(diag.python)} · ${escapeHtml(diag.architecture)}</span>
          </div>
          <div class="table-wrap" style="margin:0;padding:0;">
            <table>
              <thead><tr><th>Check</th><th>Status</th><th>Detail</th></tr></thead>
              <tbody>
                ${diag.checks.map((ch) => `
                  <tr>
                    <td>${escapeHtml(ch.name)}</td>
                    <td class="${statusClass(ch.status)} mono small">${escapeHtml(ch.status.toUpperCase())}</td>
                    <td class="mono small muted">${escapeHtml(ch.detail)}</td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h3>Runtime Configuration</h3>
            <button id="check-tg-btn" class="btn secondary small-btn" type="button">Check Telegram Bot</button>
          </div>
          <div class="kv-list">
            <div class="kv-row"><span class="kv-key">Environment</span><span class="kv-val mono">${escapeHtml(cfg.app_env)}</span></div>
            <div class="kv-row"><span class="kv-key">Public URL</span><span class="kv-val mono small">${escapeHtml(cfg.public_base_url || "Polling mode")}</span></div>
            <div class="kv-row"><span class="kv-key">Telegram Mode</span><span class="kv-val mono">${escapeHtml(cfg.telegram_mode)}</span></div>
            <div class="kv-row"><span class="kv-key">Alina Bot Token</span><span class="kv-val ${cfg.alina_configured ? "status-ok" : "status-warn"}">${cfg.alina_configured ? "Configured" : "Missing"}</span></div>
            <div class="kv-row"><span class="kv-key">Ryan Bot Token</span><span class="kv-val ${cfg.ryan_configured ? "status-ok" : "status-warn"}">${cfg.ryan_configured ? "Configured" : "Missing"}</span></div>
            <div class="kv-row"><span class="kv-key">Webhook Secret</span><span class="kv-val">${cfg.webhook_secret_configured ? "Configured" : "Unset"}</span></div>
            <div class="kv-row"><span class="kv-key">Ollama Host</span><span class="kv-val mono small">${escapeHtml(cfg.ollama_host)}</span></div>
            <div class="kv-row"><span class="kv-key">Database Records</span><span class="kv-val mono small">${diag.counts.users} users · ${diag.counts.messages} msgs · ${diag.counts.memories} mems</span></div>
          </div>
          <div id="tg-status-out" style="margin-top:12px;"></div>
        </div>
      </div>

      <div class="split-2">
        <div class="card">
          <div class="card-head"><h3>Operational Preferences</h3></div>
          <form id="sys-settings-form" class="form-stack">
            <label class="field"><span>Support Contact</span><input name="support_contact" placeholder="@luvora_support" /></label>
            <div class="form-grid-2">
              <label class="field"><span>Backup Retention (days)</span><input type="number" name="backup_retention_days" min="1" max="365" value="${cfg.backup_retention_days}" /></label>
              <label class="field"><span>Log Level</span>
                <select name="log_level">
                  ${["DEBUG", "INFO", "WARNING", "ERROR"].map((lvl) => `<option value="${lvl}" ${cfg.log_level === lvl ? "selected" : ""}>${lvl}</option>`).join("")}
                </select>
              </label>
            </div>
            <label class="field"><span>Public Base URL (HTTPS for webhooks)</span><input name="public_base_url" value="${escapeHtml(cfg.public_base_url)}" placeholder="https://fx.ahsanali.bond" /></label>
            <button type="submit" class="btn primary">Save Preferences</button>
          </form>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h3>SQLite Backups</h3>
              <div class="card-sub mono">${escapeHtml(cfg.backup_dir)} · ${backups.items.length} archive(s)</div>
            </div>
            <button id="create-backup-btn" class="btn primary small-btn" type="button">Create Snapshot</button>
          </div>
          <div class="table-wrap" style="margin:0;padding:0;">
            <table>
              <thead><tr><th>Archive</th><th class="num">Size</th><th>SHA-256</th></tr></thead>
              <tbody>
                ${backups.items.map((b) => `
                  <tr>
                    <td>
                      <div class="mono small">${escapeHtml(b.name)}</div>
                      <div class="muted small">${escapeHtml(formatDate(b.created_at))}</div>
                    </td>
                    <td class="num small">${formatBytes(b.size_bytes)}</td>
                    <td class="mono small muted">${escapeHtml(String(b.sha256 || "").slice(0, 12))}…</td>
                  </tr>`).join("") || `<tr><td colspan="3" class="empty-state">No backups yet. Create your first snapshot above.</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3>Telegram Broadcast Announcement</h3>
            <div class="card-sub">Send a rate-limited update to users on Alina Bot, Ryan Bot, or both bots simultaneously.</div>
          </div>
        </div>
        <form id="broadcast-form" class="form-stack">
          <label class="field"><span>Target Bot</span>
            <select name="bot_key">
              <option value="all">Both Bots (Alina &amp; Ryan)</option>
              <option value="alina">Alina Bot Only</option>
              <option value="ryan">Ryan Bot Only</option>
            </select>
          </label>
          <label class="field"><span>Announcement Message (3–1500 chars)</span>
            <textarea name="message" minlength="3" maxlength="1500" placeholder="Hey! Alina & Ryan just got an update with faster replies and deeper memory. Come say hi!" required></textarea>
          </label>
          <div class="quick-actions">
            <button type="button" class="btn secondary" id="broadcast-preview-btn">Preview Recipient Count</button>
            <button type="submit" class="btn primary" id="broadcast-send-btn">Send Announcement</button>
          </div>
        </form>
        <div id="broadcast-status" class="muted small" style="margin-top:10px;"></div>
      </div>
    `;

    document.getElementById("check-tg-btn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const out = document.getElementById("tg-status-out");
      btn.disabled = true;
      btn.textContent = "Checking...";
      try {
        const res = await api("/api/admin/telegram/status", { method: "POST" });
        const list = Array.isArray(res.bots) ? res.bots : [res];
        out.innerHTML = list.map((b) => {
          if (!b.ok) {
            return `<div class="alert error" style="margin-top:6px;"><strong>${escapeHtml(b.display_name || b.bot_key || "Bot")}:</strong> ${escapeHtml(b.error || "Telegram API unreachable")}</div>`;
          }
          return `
            <div class="alert success" style="margin-top:6px;">
              <strong>${escapeHtml(b.display_name || b.bot_key || "Bot")}:</strong> Connected as <strong>@${escapeHtml(b.username || "bot")}</strong> · Mode: <span class="mono">${escapeHtml(b.mode)}</span> · Pending: <span class="mono">${b.pending_updates}</span>
              ${b.webhook_url ? `<div class="small mono" style="margin-top:4px;">Webhook: ${escapeHtml(b.webhook_url)}</div>` : ""}
              ${b.last_error_message ? `<div class="small status-warn" style="margin-top:4px;">Last error: ${escapeHtml(b.last_error_message)}</div>` : ""}
            </div>`;
        }).join("");
      } catch (err) {
        out.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
      } finally {
        btn.disabled = false;
        btn.textContent = "Check Telegram Bot";
      }
    });

    document.getElementById("create-backup-btn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const info = await api("/api/admin/backups/create", { method: "POST" });
        toast(`Created snapshot ${info.name}.`, "ok");
        renderSettings();
      } catch (err) {
        toast(err.message, "err");
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("broadcast-preview-btn").addEventListener("click", async () => {
      const msg = document.querySelector('#broadcast-form [name="message"]').value.trim() || "Preview";
      const botKey = document.querySelector('#broadcast-form [name="bot_key"]').value || "all";
      const out = document.getElementById("broadcast-status");
      try {
        const res = await api("/api/admin/telegram/broadcast", {
          method: "POST",
          body: JSON.stringify({ message: msg, bot_key: botKey, dry_run: true }),
        });
        out.textContent = `Ready to deliver to ${res.recipients} active chat(s) for target "${res.bot_key}".`;
      } catch (err) {
        out.textContent = err.message;
      }
    });

    document.getElementById("broadcast-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const msg = fd.get("message");
      const botKey = fd.get("bot_key") || "all";
      openModal(
        "Confirm Broadcast",
        `
          <p class="soft" style="margin:0;">Send this message to active Telegram users (${escapeHtml(botKey)})? This action is recorded in the audit log.</p>
          <div class="msg-item"><div class="msg-body">${escapeHtml(msg)}</div></div>
          <div class="modal-actions">
            <button type="button" class="btn ghost" id="bc-cancel">Cancel</button>
            <button type="button" class="btn primary" id="bc-confirm">Send Now</button>
          </div>
        `,
        (body) => {
          body.querySelector("#bc-cancel").addEventListener("click", closeModal);
          body.querySelector("#bc-confirm").addEventListener("click", async (ev) => {
            ev.currentTarget.disabled = true;
            try {
              const res = await api("/api/admin/telegram/broadcast", {
                method: "POST",
                body: JSON.stringify({ message: msg, bot_key: botKey, dry_run: false }),
              });
              toast(`Broadcast sent to ${res.sent} user(s) (${res.failed} failed).`, "ok");
              document.getElementById("broadcast-status").textContent = `Delivered: ${res.sent} · Failed: ${res.failed}`;
              closeModal();
            } catch (err) {
              toast(err.message, "err");
              ev.currentTarget.disabled = false;
            }
          });
        }
      );
    });

    document.getElementById("sys-settings-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const values = {
        backup_retention_days: Number(fd.get("backup_retention_days") || 14),
        log_level: fd.get("log_level"),
        public_base_url: fd.get("public_base_url"),
      };
      const support = String(fd.get("support_contact") || "").trim();
      if (support) values.support_contact = support;
      try {
        await api("/api/admin/settings", { method: "PATCH", body: JSON.stringify({ values }) });
        toast("Operational preferences saved to database.", "ok");
        renderSettings();
      } catch (err) {
        toast(err.message, "err");
      }
    });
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
