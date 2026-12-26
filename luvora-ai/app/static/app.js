(() => {
  "use strict";

  const state = {
    csrfToken: "",
    admin: null,
    activeTab: "overview",
  };

  const els = {
    authScreen: document.getElementById("auth-screen"),
    authSubtitle: document.getElementById("auth-subtitle"),
    authError: document.getElementById("auth-error"),
    loginForm: document.getElementById("login-form"),
    bootstrapForm: document.getElementById("bootstrap-form"),
    appShell: document.getElementById("app-shell"),
    adminBadge: document.getElementById("admin-badge"),
    pageTitle: document.getElementById("page-title"),
    tabContent: document.getElementById("tab-content"),
    refreshBtn: document.getElementById("refresh-btn"),
    logoutBtn: document.getElementById("logout-btn"),
  };

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  async function api(path, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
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
      throw new Error(data.detail || `Request failed (${resp.status})`);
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
    els.adminBadge.textContent = state.admin ? `Signed in as ${state.admin.username}` : "";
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
          username: document.getElementById("login-username").value,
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
          username: document.getElementById("boot-username").value,
          email: document.getElementById("boot-email").value,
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

  els.refreshBtn.addEventListener("click", () => loadTab(state.activeTab));

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.activeTab = btn.dataset.tab;
      els.pageTitle.textContent = btn.textContent;
      loadTab(state.activeTab);
    });
  });

  async function loadTab(tab) {
    els.tabContent.innerHTML = `<div class="card muted">Loading ${escapeHtml(tab)}...</div>`;
    try {
      if (tab === "overview") return await renderOverview();
      if (tab === "users") return await renderUsers();
      if (tab === "characters") return await renderCharacters();
      if (tab === "ai") return await renderAI();
      if (tab === "conversations") return await renderConversations();
      if (tab === "billing") return await renderBilling();
      if (tab === "analytics") return await renderAnalytics();
      if (tab === "settings") return await renderSettings();
    } catch (err) {
      els.tabContent.innerHTML = `<div class="alert error">${escapeHtml(err.message)}</div>`;
    }
  }

  async function renderOverview() {
    const d = await api("/api/admin/overview");
    const r = d.ai.resources;
    els.tabContent.innerHTML = `
      <div class="kpi-grid">
        <div class="card"><div class="kpi-label">Total Users</div><div class="kpi-value">${d.total_users}</div><div class="kpi-sub">${d.active_users_24h} active in 24h</div></div>
        <div class="card"><div class="kpi-label">Total Messages</div><div class="kpi-value">${d.total_messages}</div><div class="kpi-sub">${d.today_messages} today</div></div>
        <div class="card"><div class="kpi-label">Local AI Engine</div><div class="kpi-value">${d.ai.ollama_reachable ? "Online" : "Offline"}</div><div class="kpi-sub">${escapeHtml(d.ai.active_model || d.ai.primary_model)}</div></div>
        <div class="card"><div class="kpi-label">Memory Usage</div><div class="kpi-value">${r.ram_percent}%</div><div class="kpi-sub">${r.ram_used_mb} / ${r.ram_total_mb} MB</div></div>
      </div>
      <div class="split-grid">
        <div class="card">
          <h3>Service Health</h3>
          <p class="muted small">Database: <strong>${escapeHtml(d.database_status)}</strong></p>
          <p class="muted small">CPU Load: <strong>${r.cpu_percent}%</strong></p>
          <p class="muted small">Disk Usage: <strong>${r.disk_used_gb} / ${r.disk_total_gb} GB (${r.disk_percent}%)</strong></p>
          <p class="muted small">Telegram Mode: <strong>${escapeHtml(d.telegram_mode)}</strong> (${d.telegram_configured ? "token set" : "token missing"})</p>
        </div>
        <div class="card">
          <h3>AI Queue</h3>
          <p class="muted small">Active inferences: <strong>${d.ai.active_requests} / ${d.ai.concurrency_limit}</strong></p>
          <p class="muted small">Queued requests: <strong>${d.ai.queue_waiting} / ${d.ai.queue_max_size}</strong></p>
          <p class="muted small">Fallback model: <strong>${escapeHtml(d.ai.fallback_model)}</strong></p>
          ${d.ai.error ? `<div class="alert error">${escapeHtml(d.ai.error)}</div>` : ""}
        </div>
      </div>
    `;
  }

  async function renderUsers() {
    const d = await api("/api/admin/users");
    const rows = d.items.map((u) => `
      <tr>
        <td>${escapeHtml(u.display_name || "User")}<div class="muted small">${escapeHtml(u.telegram_username ? "@" + u.telegram_username : u.telegram_user_id || "")}</div></td>
        <td>${escapeHtml(u.status)}</td>
        <td>${escapeHtml(u.plan)}</td>
        <td>${escapeHtml(u.selected_character || "—")}</td>
        <td class="num">${u.messages_today} / ${u.daily_limit}</td>
        <td class="num">${u.credit_balance}</td>
        <td>
          <div class="row-actions">
            <button class="btn ghost small-btn" data-user-toggle="${escapeHtml(u.id)}" data-next-status="${u.status === "blocked" ? "active" : "blocked"}">${u.status === "blocked" ? "Unblock" : "Block"}</button>
            <button class="btn ghost small-btn" data-user-export="${escapeHtml(u.id)}">Export</button>
          </div>
        </td>
      </tr>`).join("");
    els.tabContent.innerHTML = `
      <div class="card">
        <div class="table-wrap">
          <table>
            <thead><tr><th>User</th><th>Status</th><th>Plan</th><th>Character</th><th class="num">Today</th><th class="num">Credits</th><th>Actions</th></tr></thead>
            <tbody>${rows || `<tr><td colspan="7" class="muted">No registered Telegram users yet.</td></tr>`}</tbody>
          </table>
        </div>
      </div>
    `;
    els.tabContent.querySelectorAll("[data-user-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/admin/users/${btn.dataset.userToggle}/status`, {
          method: "PATCH",
          body: JSON.stringify({ status: btn.dataset.nextStatus, reason: "Admin dashboard action" }),
        });
        renderUsers();
      });
    });
    els.tabContent.querySelectorAll("[data-user-export]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const data = await api(`/api/admin/users/${btn.dataset.userExport}/export`);
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `luvora-user-${btn.dataset.userExport}.json`;
        a.click();
      });
    });
  }

  async function renderCharacters() {
    const d = await api("/api/admin/characters");
    const cards = d.items.map((c) => `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>${escapeHtml(c.name)}</strong>
          <span class="muted small">${escapeHtml(c.tier)} · ${c.is_enabled ? "enabled" : "disabled"}</span>
        </div>
        <p class="muted small">${escapeHtml(c.tagline)}</p>
        <p class="small">${escapeHtml(c.description)}</p>
        <div class="row-actions">
          <button class="btn ghost small-btn" data-char-toggle="${escapeHtml(c.id)}" data-enabled="${c.is_enabled}">${c.is_enabled ? "Disable" : "Enable"}</button>
        </div>
      </div>`).join("");
    els.tabContent.innerHTML = `<div class="split-grid">${cards}</div>`;
    els.tabContent.querySelectorAll("[data-char-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/admin/characters/${btn.dataset.charToggle}`, {
          method: "PATCH",
          body: JSON.stringify({ is_enabled: btn.dataset.enabled !== "true" }),
        });
        renderCharacters();
      });
    });
  }

  async function renderAI() {
    const d = await api("/api/admin/ai/settings");
    els.tabContent.innerHTML = `
      <div class="card">
        <h3>Local Inference Parameters</h3>
        <form id="ai-form" class="form-stack">
          <label>Primary Model<input name="primary_model" value="${escapeHtml(d.primary_model)}" required /></label>
          <label>Fallback Model<input name="fallback_model" value="${escapeHtml(d.fallback_model)}" required /></label>
          <div class="split-grid">
            <label>Temperature<input type="number" step="0.05" min="0" max="2" name="temperature" value="${d.temperature}" /></label>
            <label>Top P<input type="number" step="0.05" min="0.1" max="1" name="top_p" value="${d.top_p}" /></label>
            <label>Max Tokens<input type="number" min="64" max="1024" name="max_tokens" value="${d.max_tokens}" /></label>
            <label>Context Window<input type="number" min="512" max="8192" name="num_ctx" value="${d.num_ctx}" /></label>
            <label>Concurrency Limit<input type="number" min="1" max="4" name="concurrency_limit" value="${d.concurrency_limit}" /></label>
            <label>Queue Max Size<input type="number" min="1" max="100" name="queue_max_size" value="${d.queue_max_size}" /></label>
          </div>
          <button type="submit" class="btn primary">Save AI Settings</button>
        </form>
      </div>
    `;
    document.getElementById("ai-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      await api("/api/admin/ai/settings", {
        method: "PATCH",
        body: JSON.stringify({
          primary_model: fd.get("primary_model"),
          fallback_model: fd.get("fallback_model"),
          temperature: Number(fd.get("temperature")),
          top_p: Number(fd.get("top_p")),
          max_tokens: Number(fd.get("max_tokens")),
          num_ctx: Number(fd.get("num_ctx")),
          concurrency_limit: Number(fd.get("concurrency_limit")),
          queue_max_size: Number(fd.get("queue_max_size")),
        }),
      });
      renderAI();
    });
  }

  async function renderConversations() {
    const d = await api("/api/admin/conversations");
    const rows = d.items.map((c) => `
      <tr>
        <td>${escapeHtml(c.character_name)}</td>
        <td>${escapeHtml(c.channel)}</td>
        <td>${escapeHtml(c.detected_language)}</td>
        <td class="num">${c.message_count}</td>
        <td>${c.is_flagged ? escapeHtml(c.flag_reason || "Flagged") : "Normal"}</td>
      </tr>`).join("");
    els.tabContent.innerHTML = `
      <div class="alert info">Private message text is hidden by default. Exceptional moderation reviews are restricted and permanently logged.</div>
      <div class="card table-wrap">
        <table>
          <thead><tr><th>Character</th><th>Channel</th><th>Language</th><th class="num">Messages</th><th>Moderation</th></tr></thead>
          <tbody>${rows || `<tr><td colspan="5" class="muted">No conversations recorded yet.</td></tr>`}</tbody>
        </table>
      </div>
    `;
  }

  async function renderBilling() {
    const [plans, ledger] = await Promise.all([api("/api/admin/billing/plans"), api("/api/admin/billing/ledger")]);
    els.tabContent.innerHTML = `
      <div class="split-grid">
        ${plans.items.map((p) => `
          <div class="card">
            <h3>${escapeHtml(p.name)}</h3>
            <p class="muted small">${escapeHtml(p.description)}</p>
            <p class="small">Daily limit: <strong>${p.daily_message_limit}</strong> · Context: <strong>${p.context_message_limit}</strong> · Premium chars: <strong>${p.allow_premium_characters ? "Yes" : "No"}</strong></p>
          </div>`).join("")}
      </div>
      <div class="card table-wrap">
        <h3>Credit Ledger</h3>
        <table>
          <thead><tr><th>Type</th><th class="num">Amount</th><th class="num">Balance After</th><th>Reason</th></tr></thead>
          <tbody>${ledger.items.map((t) => `<tr><td>${escapeHtml(t.tx_type)}</td><td class="num">${t.amount}</td><td class="num">${t.balance_after}</td><td>${escapeHtml(t.reason)}</td></tr>`).join("") || `<tr><td colspan="4" class="muted">No credit transactions recorded yet.</td></tr>`}</tbody>
        </table>
      </div>
    `;
  }

  async function renderAnalytics() {
    const d = await api("/api/admin/analytics");
    const maxCount = Math.max(1, ...d.messages_per_character.map((x) => x.count));
    els.tabContent.innerHTML = `
      <div class="kpi-grid">
        <div class="card"><div class="kpi-label">DAU</div><div class="kpi-value">${d.dau}</div></div>
        <div class="card"><div class="kpi-label">WAU</div><div class="kpi-value">${d.wau}</div></div>
        <div class="card"><div class="kpi-label">MAU</div><div class="kpi-value">${d.mau}</div></div>
        <div class="card"><div class="kpi-label">Avg Model Latency</div><div class="kpi-value">${d.avg_latency_ms !== null ? d.avg_latency_ms + " ms" : "—"}</div></div>
      </div>
      <div class="card">
        <h3>Messages per Character</h3>
        ${d.messages_per_character.map((c) => `
          <div class="bar-row">
            <span>${escapeHtml(c.character)}</span>
            <div class="bar-track"><div class="bar-fill" style="width:${Math.round((c.count / maxCount) * 100)}%"></div></div>
            <span class="num">${c.count}</span>
          </div>`).join("")}
      </div>
    `;
  }

  async function renderSettings() {
    const d = await api("/api/admin/settings");
    els.tabContent.innerHTML = `
      <div class="card">
        <h3>Runtime Configuration Summary</h3>
        <p class="muted small">Environment: <strong>${escapeHtml(d.app_env)}</strong></p>
        <p class="muted small">Public URL: <strong>${escapeHtml(d.public_base_url || "Not set (polling mode)")}</strong></p>
        <p class="muted small">Telegram Mode: <strong>${escapeHtml(d.telegram_mode)}</strong></p>
        <p class="muted small">Bot Token Configured: <strong>${d.telegram_configured ? "Yes" : "No"}</strong></p>
        <p class="muted small">Webhook Secret Configured: <strong>${d.webhook_secret_configured ? "Yes" : "No"}</strong></p>
        <p class="muted small">Ollama Host: <strong>${escapeHtml(d.ollama_host)}</strong></p>
        <p class="muted small">Backup Directory: <strong>${escapeHtml(d.backup_dir)}</strong> (retain ${d.backup_retention_days} days)</p>
      </div>
    `;
  }

  init();
})();
