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
      label: "Ultra-Fast",
      model: "qwen2.5:0.5b-instruct-q4_K_M",
      fallback: "qwen2.5:0.5b-instruct-q4_K_M",
      num_ctx: 1024,
      max_tokens: 110,
      temperature: 0.7,
      desc: "Lowest RAM · Fastest replies on 1 OCPU",
    },
    {
      label: "Balanced",
      model: "qwen2.5:1.5b-instruct-q4_K_M",
      fallback: "qwen2.5:0.5b-instruct-q4_K_M",
      num_ctx: 1024,
      max_tokens: 140,
      temperature: 0.75,
      desc: "Warm natural tone · Fast & smart",
    },
    {
      label: "Quality",
      model: "qwen2.5:3b-instruct-q4_K_M",
      fallback: "qwen2.5:1.5b-instruct-q4_K_M",
      num_ctx: 1024,
      max_tokens: 180,
      temperature: 0.75,
      desc: "Richest replies · Higher CPU latency",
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
          <button class="btn secondary small-btn" id="qa-backup" type="button">Create DB Snapshot</button>
          <button class="btn secondary small-btn" id="qa-diag" type="button">Run Diagnostics</button>
          <button class="btn ghost small-btn" id="qa-chars" type="button">Manage Characters</button>
          <button class="btn ghost small-btn" id="qa-ai" type="button">Tune AI Speed</button>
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
            <div class="kv-row"><span class="kv-key">Telegram Mode</span><span class="kv-val mono">${escapeHtml(d.telegram_mode)} · ${d.telegram_configured ? "Token set" : "Token missing"}</span></div>
            <div class="kv-row"><span class="kv-key">Active Inferences</span><span class="kv-val mono">${d.ai.active_requests} / ${d.ai.concurrency_limit}</span></div>
            <div class="kv-row"><span class="kv-key">Waiting Queue</span><span class="kv-val mono">${d.ai.queue_waiting} / ${d.ai.queue_max_size}</span></div>
            <div class="kv-row"><span class="kv-key">Avg Latency (boot)</span><span class="kv-val mono">${escapeHtml(avgLatency)}</span></div>
            <div class="kv-row"><span class="kv-key">Fallback Model</span><span class="kv-val mono small">${escapeHtml(d.ai.fallback_model)}</span></div>
          </div>
          ${d.ai.error ? `<div class="alert error" style="margin-top:12px;">${escapeHtml(d.ai.error)}</div>` : ""}
        </div>
      </div>
    `;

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
    document.getElementById("qa-backup").addEventListener("click", async () => {
      try {
        const info = await api("/api/admin/backups/create", { method: "POST" });
        toast(`Snapshot saved: ${info.name} (${formatBytes(info.size_bytes)})`, "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    });
    document.getElementById("qa-diag").addEventListener("click", () => switchTab("settings"));
    document.getElementById("qa-chars").addEventListener("click", () => switchTab("characters"));
    document.getElementById("qa-ai").addEventListener("click", () => switchTab("ai"));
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
        <td class="soft">${escapeHtml(u.selected_character || "—")}</td>
        <td class="num">${u.messages_today} / ${u.daily_limit}</td>
        <td class="num">${u.credit_balance}</td>
        <td class="muted small nowrap">${escapeHtml(formatDate(u.last_active_at))}</td>
        <td>
          <div class="row-actions">
            <button class="btn ghost small-btn" type="button" data-credits-user="${escapeHtml(u.id)}" data-user-name="${escapeHtml(u.display_name || "User")}" data-user-bal="${u.credit_balance}">Credits</button>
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
          <span class="muted small mono">${d.total} user(s)</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>User</th>
                <th>Status</th>
                <th>Plan</th>
                <th>Character</th>
                <th class="num">Today</th>
                <th class="num">Credits</th>
                <th>Last Active</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>${rows || `<tr><td colspan="8" class="empty-state">No Telegram users match this filter yet.</td></tr>`}</tbody>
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
        <form id="credits-form" class="form-stack">
          <div class="form-grid-2">
            <label class="field"><span>Amount (+ add / - deduct)</span><input type="number" name="amount" required step="1" placeholder="50" /></label>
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
      if (state.charFilter === "free" && c.tier !== "free") return false;
      if (state.charFilter === "premium" && c.tier !== "premium") return false;
      if (state.charFilter === "enabled" && !c.is_enabled) return false;
      if (state.charFilter === "disabled" && c.is_enabled) return false;
      if (q && !`${c.name} ${c.slug} ${c.tagline} ${c.description}`.toLowerCase().includes(q)) return false;
      return true;
    });

    const cards = filtered.map((c) => `
      <div class="char-card">
        <div class="char-top">
          ${renderAvatarHtml(c)}
          <div class="char-title-wrap">
            <div class="char-name truncate">${escapeHtml(c.name)}</div>
            <div class="char-meta">
              <span class="mono">${escapeHtml(c.slug)}</span>
              <span aria-hidden="true"> · </span>
              <span>${c.tier === "premium" ? "Premium" : "Free"}</span>
              <span aria-hidden="true"> · </span>
              <span class="${c.is_enabled ? "status-ok" : "status-err"}">${c.is_enabled ? "Enabled" : "Disabled"}</span>
            </div>
          </div>
        </div>
        <div class="char-tagline">${escapeHtml(c.tagline || "No tagline")}</div>
        <p class="char-desc">${escapeHtml(c.description || "No description provided.")}</p>
        <div class="char-actions">
          <button class="btn secondary small-btn" type="button" data-char-edit="${escapeHtml(c.id)}">Edit</button>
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
              ${[["all", "All"], ["free", "Free"], ["premium", "Premium"], ["enabled", "Enabled"], ["disabled", "Disabled"]]
                .map(([k, lbl]) => `<button type="button" class="seg-btn ${state.charFilter === k ? "active" : ""}" data-char-filter="${k}">${lbl}</button>`)
                .join("")}
            </div>
          </div>
          <button id="new-char-btn" class="btn primary small-btn" type="button">+ New Character</button>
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
    document.getElementById("new-char-btn").addEventListener("click", () => openCharacterModal(null));
    els.tabContent.querySelectorAll("[data-char-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const c = state.cachedChars.find((x) => x.id === btn.dataset.charEdit);
        if (c) openCharacterModal(c);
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
      name: "", slug: "", tagline: "", tier: "free", sort_order: 10, is_enabled: true,
      description: "", personality: "", speaking_style: "", interests: "",
      language_preferences: "en,ur,roman_ur", system_instructions: "", welcome_message: "",
    };

    openModal(
      isEdit ? `Edit Character — ${c.name}` : "Create New Character",
      `
        <form id="char-form" class="form-stack">
          <div class="form-grid-2">
            <label class="field"><span>Name</span><input name="name" required maxlength="80" value="${escapeHtml(c.name)}" placeholder="Aisha" /></label>
            <label class="field"><span>Slug</span><input name="slug" required pattern="[a-z0-9_-]+" maxlength="48" value="${escapeHtml(c.slug)}" placeholder="aisha" ${isEdit ? "disabled" : ""} /></label>
          </div>
          <div class="form-grid-3">
            <label class="field"><span>Tagline</span><input name="tagline" maxlength="140" value="${escapeHtml(c.tagline)}" placeholder="Warm & witty" /></label>
            <label class="field"><span>Tier</span>
              <select name="tier">
                <option value="free" ${c.tier === "free" ? "selected" : ""}>Free</option>
                <option value="premium" ${c.tier === "premium" ? "selected" : ""}>Premium</option>
              </select>
            </label>
            <label class="field"><span>Sort Order</span><input type="number" name="sort_order" min="0" max="999" value="${c.sort_order ?? 0}" /></label>
          </div>
          <label class="field"><span>Description</span><textarea name="description" maxlength="1200">${escapeHtml(c.description)}</textarea></label>
          <div class="form-grid-2">
            <label class="field"><span>Personality</span><textarea name="personality" maxlength="1500">${escapeHtml(c.personality)}</textarea></label>
            <label class="field"><span>Speaking Style</span><textarea name="speaking_style" maxlength="1000">${escapeHtml(c.speaking_style)}</textarea></label>
          </div>
          <div class="form-grid-2">
            <label class="field"><span>Interests</span><input name="interests" maxlength="500" value="${escapeHtml(c.interests)}" placeholder="music, books, travel" /></label>
            <label class="field"><span>Languages</span><input name="language_preferences" maxlength="120" value="${escapeHtml(c.language_preferences)}" placeholder="en,ur,roman_ur" /></label>
          </div>
          <label class="field"><span>System Instructions (min 10 chars)</span><textarea name="system_instructions" required minlength="10" maxlength="4000">${escapeHtml(c.system_instructions)}</textarea></label>
          <label class="field"><span>Welcome Message (min 5 chars)</span><textarea name="welcome_message" required minlength="5" maxlength="1200">${escapeHtml(c.welcome_message)}</textarea></label>
          <label class="field-check"><input type="checkbox" name="is_enabled" ${c.is_enabled ? "checked" : ""} /><span>Enabled for Telegram users</span></label>
          <div class="modal-actions">
            <button type="button" class="btn ghost" id="char-cancel">Cancel</button>
            <button type="submit" class="btn primary">${isEdit ? "Save Changes" : "Create Character"}</button>
          </div>
        </form>
      `,
      (body) => {
        body.querySelector("#char-cancel").addEventListener("click", closeModal);
        body.querySelector("#char-form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const fd = new FormData(e.target);
          const payload = {
            name: fd.get("name"),
            tagline: fd.get("tagline"),
            tier: fd.get("tier"),
            sort_order: Number(fd.get("sort_order") || 0),
            description: fd.get("description"),
            personality: fd.get("personality"),
            speaking_style: fd.get("speaking_style"),
            interests: fd.get("interests"),
            language_preferences: fd.get("language_preferences"),
            system_instructions: fd.get("system_instructions"),
            welcome_message: fd.get("welcome_message"),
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
  async function renderAI() {
    const d = await api("/api/admin/ai/settings");
    const h = d.health;
    const installed = h.installed_models || [];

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
            <div class="card-sub">Switch tuning presets optimized for 1 OCPU ARM64 hosting.</div>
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

      <div class="split-2">
        <div class="card">
          <div class="card-head"><h3>Generation Parameters</h3></div>
          <form id="ai-form" class="form-stack">
            <label class="field"><span>Primary Model</span><input name="primary_model" value="${escapeHtml(d.primary_model)}" required /></label>
            <label class="field"><span>Fallback Model (low RAM / retry)</span><input name="fallback_model" value="${escapeHtml(d.fallback_model)}" required /></label>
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
            : `<div class="empty-state">No models reported by Ollama. Run <span class="mono">ollama pull qwen2.5:1.5b-instruct-q4_K_M</span> on your VPS.</div>`
          }
        </div>
      </div>
    `;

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

    document.getElementById("ai-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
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
        <td style="font-weight:600;">${escapeHtml(c.character_name)}</td>
        <td class="mono small muted">${escapeHtml(c.user_id.slice(0, 10))}</td>
        <td class="soft">${escapeHtml(c.channel)}</td>
        <td class="mono small">${escapeHtml(c.detected_language)}</td>
        <td class="num">${c.message_count}</td>
        <td>${c.is_flagged ? `<span class="status-warn">${escapeHtml(c.flag_reason || "Flagged")}</span>` : `<span class="status-ok">Normal</span>`}</td>
        <td class="muted small nowrap">${escapeHtml(formatDate(c.updated_at))}</td>
        <td><button type="button" class="btn ghost small-btn" data-mod-conv="${escapeHtml(c.id)}" data-mod-char="${escapeHtml(c.character_name)}">Moderate View</button></td>
      </tr>
    `).join("");

    els.tabContent.innerHTML = `
      <div class="alert info">Private message text is hidden by default for user privacy. Exceptional moderation access requires a written reason and is permanently recorded in the audit log.</div>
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
              <tr><th>Character</th><th>User</th><th>Channel</th><th>Language</th><th class="num">Messages</th><th>Moderation</th><th>Updated</th><th>Action</th></tr>
            </thead>
            <tbody>${rows || `<tr><td colspan="8" class="empty-state">No conversations recorded yet.</td></tr>`}</tbody>
          </table>
        </div>
      </div>
    `;

    els.tabContent.querySelectorAll("[data-conv-flag]").forEach((btn) => {
      btn.addEventListener("click", () => { state.convFlaggedOnly = btn.dataset.convFlag === "true"; renderConversations(); });
    });
    els.tabContent.querySelectorAll("[data-mod-conv]").forEach((btn) => {
      btn.addEventListener("click", () => openModerationModal(btn.dataset.modConv, btn.dataset.modChar));
    });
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
          <input id="audit-search-input" class="search-input" type="search" placeholder="Filter actions or targets..." value="${escapeHtml(state.auditSearch)}" />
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
          <div class="card-head"><h3>Runtime Configuration</h3></div>
          <div class="kv-list">
            <div class="kv-row"><span class="kv-key">Environment</span><span class="kv-val mono">${escapeHtml(cfg.app_env)}</span></div>
            <div class="kv-row"><span class="kv-key">Public URL</span><span class="kv-val mono small">${escapeHtml(cfg.public_base_url || "Polling mode")}</span></div>
            <div class="kv-row"><span class="kv-key">Telegram Mode</span><span class="kv-val mono">${escapeHtml(cfg.telegram_mode)}</span></div>
            <div class="kv-row"><span class="kv-key">Bot Token</span><span class="kv-val ${cfg.telegram_configured ? "status-ok" : "status-warn"}">${cfg.telegram_configured ? "Configured" : "Missing"}</span></div>
            <div class="kv-row"><span class="kv-key">Webhook Secret</span><span class="kv-val">${cfg.webhook_secret_configured ? "Configured" : "Unset"}</span></div>
            <div class="kv-row"><span class="kv-key">Ollama Host</span><span class="kv-val mono small">${escapeHtml(cfg.ollama_host)}</span></div>
            <div class="kv-row"><span class="kv-key">Database Records</span><span class="kv-val mono small">${diag.counts.users} users · ${diag.counts.messages} msgs · ${diag.counts.memories} mems</span></div>
          </div>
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
    `;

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

  init();
})();
