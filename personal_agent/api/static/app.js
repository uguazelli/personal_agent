(() => {
  "use strict";

  const THEME_STORAGE_KEY = "color-scheme";
  const VALID_VIEWS = new Set(["chat", "approvals", "runs", "agents", "triggers", "settings"]);

  const state = {
    activeView: "chat",
    activeThreadId: null,
    chatMessages: [],
    runs: [],
    runFilter: "all",
    selectedRunId: null,
    selectedRunDetail: null,
    agents: [],
    supportedProviders: ["openrouter", "gemini", "anthropic", "openai", "ollama"],
    selectedAgentId: null,
  };

  const el = (id) => document.getElementById(id);

  // ---------------------------------------------------------------------------
  // Utilities & Human-Readable Formatters
  // ---------------------------------------------------------------------------

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function shortId(id) {
    if (!id) return "";
    return id.length > 10 ? id.slice(0, 8) : id;
  }

  function fmtTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function formatStatusLabel(status) {
    const map = {
      completed: "Completed",
      waiting_approval: "Waiting for approval",
    };
    return map[status] || status || "Unknown";
  }

  function formatIntentLabel(intent) {
    const map = {
      email_jobs: "Email & Jobs",
      jira_hours: "Jira Hours",
      direct_chat: "Direct Chat",
    };
    return map[intent] || intent || "";
  }

  function formatSourceLabel(source) {
    const map = {
      scheduler: "Scheduled",
      user: "Chat",
    };
    return map[source] || source || "";
  }

  function describeCron(expr) {
    const parts = String(expr || "").trim().split(/\s+/);
    if (parts.length !== 5) return "Expected 5 fields: min hour day month weekday";
    const [min, hour, dom, month, dow] = parts;
    const isNum = (v) => /^\d+$/.test(v);
    if (dom === "*" && month === "*" && isNum(min) && isNum(hour)) {
      const hh = hour.padStart(2, "0");
      const mm = min.padStart(2, "0");
      const dowNorm = dow.toLowerCase();
      if (dowNorm === "*") return `Every day at ${hh}:${mm}`;
      if (dowNorm === "mon-fri" || dowNorm === "1-5") return `Weekdays at ${hh}:${mm}`;
      if (dowNorm === "sat,sun" || dowNorm === "0,6") return `Weekends at ${hh}:${mm}`;
      return `At ${hh}:${mm} on ${dow}`;
    }
    if (min.startsWith("*/") && hour === "*" && dom === "*" && month === "*" && dow === "*") {
      return `Every ${min.slice(2)} minutes`;
    }
    if (min === "0" && hour.startsWith("*/") && dom === "*" && month === "*" && dow === "*") {
      return `Every ${hour.slice(2)} hours`;
    }
    return `Custom schedule (${expr.trim()})`;
  }

  function toast(message, kind = "info") {
    const wrap = el("toastWrap");
    const node = document.createElement("div");
    node.className = `toast ${kind}`;
    node.textContent = message;
    wrap.appendChild(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transition = "opacity 0.2s ease";
      setTimeout(() => node.remove(), 220);
    }, 3800);
  }

  function confirmAction({ title, message, confirmLabel = "Confirm", danger = false }) {
    const dialog = el("confirmDialog");
    if (!dialog || typeof dialog.showModal !== "function") {
      return Promise.resolve(window.confirm(message || title));
    }
    el("confirmDialogTitle").textContent = title || "Confirm action";
    el("confirmDialogMessage").textContent = message || "";
    const okBtn = el("confirmDialogOk");
    okBtn.textContent = confirmLabel;
    okBtn.className = danger ? "btn btn-danger btn-sm" : "btn btn-primary btn-sm";
    dialog.returnValue = "";

    return new Promise((resolve) => {
      const onClose = () => {
        const accepted = dialog.returnValue === "confirm";
        dialog.returnValue = "";
        dialog.removeEventListener("close", onClose);
        resolve(accepted);
      };
      dialog.addEventListener("close", onClose);
      dialog.showModal();
    });
  }

  async function apiFetch(url, options = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const text = await res.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = { detail: text || res.statusText };
    }
    if (!res.ok) {
      throw new Error((data && data.detail) || `HTTP ${res.status}`);
    }
    return data;
  }

  function statusBadge(status) {
    const label = escapeHtml(formatStatusLabel(status));
    if (status === "completed") {
      return `<span class="badge badge-emerald"><span class="badge-dot" aria-hidden="true"></span>${label}</span>`;
    }
    if (status === "waiting_approval") {
      return `<span class="badge badge-amber"><span class="badge-dot" aria-hidden="true"></span>${label}</span>`;
    }
    return `<span class="badge badge-muted">${label}</span>`;
  }

  function intentBadge(intent) {
    if (!intent) return "";
    const map = {
      email_jobs: "badge-sky",
      jira_hours: "badge-purple",
      direct_chat: "badge-muted",
    };
    return `<span class="badge ${map[intent] || "badge-muted"}">${escapeHtml(formatIntentLabel(intent))}</span>`;
  }

  function sourceBadge(source) {
    if (!source) return "";
    const cls = source === "scheduler" ? "badge-purple" : "badge-muted";
    return `<span class="badge ${cls}">${escapeHtml(formatSourceLabel(source))}</span>`;
  }

  // ---------------------------------------------------------------------------
  // Theme Controller (System / Light / Dark + 2-state quick toggle)
  // ---------------------------------------------------------------------------

  const schemeQuery = window.matchMedia("(prefers-color-scheme: dark)");

  const ICONS = {
    sun: `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>`,
    moon: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`,
  };

  function getStoredTheme() {
    try {
      const value = localStorage.getItem(THEME_STORAGE_KEY);
      return value === "light" || value === "dark" ? value : null;
    } catch {
      return null;
    }
  }

  function getSystemScheme() {
    return schemeQuery.matches ? "dark" : "light";
  }

  function getRenderedScheme() {
    return getStoredTheme() ?? getSystemScheme();
  }

  function applyThemeMeta(stored) {
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) {
      meta.content = stored === "light" || stored === "dark" ? stored : "light dark";
    }
  }

  function syncThemeUI() {
    const stored = getStoredTheme();
    const systemScheme = getSystemScheme();
    const rendered = stored ?? systemScheme;
    const isDark = rendered === "dark";
    const nextScheme = isDark ? "light" : "dark";
    const sourceLabel = stored ? stored[0].toUpperCase() + stored.slice(1) : "System";

    const sidebarBtn = el("btnThemeToggle");
    if (sidebarBtn) {
      sidebarBtn.setAttribute("aria-label", `Switch to ${nextScheme} theme (currently ${rendered})`);
      sidebarBtn.innerHTML = `
        <span class="theme-toggle-inner">
          ${isDark ? ICONS.sun : ICONS.moon}
          <span>${isDark ? "Light mode" : "Dark mode"}</span>
        </span>
        <span class="theme-toggle-state">${escapeHtml(sourceLabel)}</span>
      `;
    }

    const mobileBtn = el("btnThemeToggleMobile");
    if (mobileBtn) {
      mobileBtn.setAttribute("aria-label", `Switch to ${nextScheme} theme (currently ${rendered})`);
      mobileBtn.innerHTML = isDark ? ICONS.sun : ICONS.moon;
    }

    const activeChoice = stored ?? "system";
    const systemBtn = el("themeChoiceSystem");
    if (systemBtn) {
      systemBtn.textContent = `System (${systemScheme === "dark" ? "Dark" : "Light"})`;
    }
    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.setAttribute("aria-checked", String(btn.dataset.themeChoice === activeChoice));
    });

    const hint = el("themeChoiceHint");
    if (hint) {
      hint.textContent = stored
        ? `Set to ${stored}. Choose System to follow your device preference.`
        : `Following your device preference (currently ${systemScheme}).`;
    }
  }

  function setThemeChoice(choice) {
    try {
      if (choice === "light" || choice === "dark") {
        localStorage.setItem(THEME_STORAGE_KEY, choice);
        applyThemeMeta(choice);
      } else {
        localStorage.removeItem(THEME_STORAGE_KEY);
        applyThemeMeta(null);
      }
    } catch {
      applyThemeMeta(choice === "light" || choice === "dark" ? choice : null);
    }
    syncThemeUI();
  }

  function toggleQuickTheme() {
    const target = getRenderedScheme() === "dark" ? "light" : "dark";
    const systemScheme = getSystemScheme();
    try {
      if (target === systemScheme) {
        localStorage.removeItem(THEME_STORAGE_KEY);
        applyThemeMeta(null);
      } else {
        localStorage.setItem(THEME_STORAGE_KEY, target);
        applyThemeMeta(target);
      }
    } catch {
      applyThemeMeta(target);
    }
    syncThemeUI();
  }

  schemeQuery.addEventListener("change", syncThemeUI);
  window.addEventListener("storage", (e) => {
    if (e.key === THEME_STORAGE_KEY || e.key === null) {
      applyThemeMeta(getStoredTheme());
      syncThemeUI();
    }
  });

  // ---------------------------------------------------------------------------
  // Sidebar Drawer & Hash View Router
  // ---------------------------------------------------------------------------

  function setSidebarOpen(open) {
    el("sidebar").classList.toggle("open", open);
    el("sidebarBackdrop").hidden = !open;
    el("btnMobileMenu").setAttribute("aria-expanded", String(open));
  }

  function getViewFromHash() {
    const raw = window.location.hash.replace(/^#/, "").trim().toLowerCase();
    return VALID_VIEWS.has(raw) ? raw : "chat";
  }

  function navigateTo(view, updateHash = true) {
    const target = VALID_VIEWS.has(view) ? view : "chat";
    state.activeView = target;

    if (updateHash && window.location.hash !== `#${target}`) {
      window.location.hash = target;
    }

    document.querySelectorAll(".view").forEach((section) => {
      const isMatch = section.dataset.view === target;
      section.classList.toggle("active", isMatch);
      section.hidden = !isMatch;
    });

    document.querySelectorAll("[data-nav]").forEach((link) => {
      if (link.dataset.nav === target) {
        link.setAttribute("aria-current", "page");
      } else {
        link.removeAttribute("aria-current");
      }
    });

    setSidebarOpen(false);
  }

  window.addEventListener("hashchange", () => navigateTo(getViewFromHash(), false));

  function setStatusIndicator(containerId, tone, text) {
    const row = el(containerId);
    if (!row) return;
    const dot = row.querySelector(".status-dot");
    const label = row.querySelector(".status-text");
    if (dot) dot.className = `status-dot status-dot-${tone}`;
    if (label) label.textContent = text;
    row.title = text;
  }

  // ---------------------------------------------------------------------------
  // Chat View
  // ---------------------------------------------------------------------------

  function setActiveThread(threadId) {
    state.activeThreadId = threadId || null;
    const badge = el("activeThreadBadge");
    if (state.activeThreadId) {
      badge.hidden = false;
      badge.textContent = shortId(state.activeThreadId);
      badge.title = `Thread ID: ${state.activeThreadId}`;
    } else {
      badge.hidden = true;
    }
  }

  function renderChat() {
    const container = el("chatMessages");
    if (state.chatMessages.length === 0) {
      container.innerHTML = `
        <div class="chat-empty">
          <p class="empty-desc">No messages yet. Ask a question or give a task below.</p>
        </div>`;
      return;
    }
    container.innerHTML = state.chatMessages
      .map((m) => {
        if (m.role === "user") {
          return `
            <article class="msg msg-user">
              <div class="msg-meta">
                <span class="msg-author">You</span>
                <span>${escapeHtml(fmtTime(m.time))}</span>
              </div>
              <div class="msg-body">${escapeHtml(m.text)}</div>
            </article>`;
        }
        return `
          <article class="msg msg-assistant">
            <div class="msg-meta">
              <span class="msg-author">Assistant</span>
              ${statusBadge(m.status)}
              ${intentBadge(m.intent)}
              ${m.thread_id ? `<button type="button" class="inline-link" data-inspect-run="${escapeHtml(m.thread_id)}">View steps</button>` : ""}
              ${m.status === "waiting_approval" ? `<button type="button" class="inline-link" data-go-approvals="true">Open approvals</button>` : ""}
            </div>
            <div class="msg-body">${escapeHtml(m.text || "(no response)")}</div>
          </article>`;
      })
      .join("");
    container.scrollTop = container.scrollHeight;
  }

  async function handleSendChat(text) {
    const msg = text.trim();
    if (!msg) return;
    const btn = el("btnSendChat");
    btn.disabled = true;
    btn.textContent = "Running…";

    state.chatMessages.push({ role: "user", text: msg, time: new Date().toISOString() });
    renderChat();

    try {
      const result = await apiFetch("/api/chat", {
        method: "POST",
        body: JSON.stringify({ message: msg, thread_id: state.activeThreadId }),
      });
      setActiveThread(result.thread_id);
      state.chatMessages.push({
        role: "assistant",
        text: result.assistant_message,
        status: result.status,
        intent: result.intent,
        thread_id: result.thread_id,
      });
      renderChat();
      if (result.status === "waiting_approval") {
        toast("Paused for your approval — open Approvals to review.", "info");
      }
      await Promise.all([loadRuns(false), selectRun(result.thread_id, false)]);
    } catch (err) {
      toast(`Chat failed: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Send";
    }
  }

  // ---------------------------------------------------------------------------
  // Approvals View
  // ---------------------------------------------------------------------------

  function renderApprovalInbox() {
    const box = el("approvalInbox");
    const waiting = state.runs.filter((r) => r.status === "waiting_approval");

    const headerBadge = el("approvalCountBadge");
    headerBadge.textContent = `${waiting.length} pending`;
    headerBadge.className = waiting.length > 0 ? "badge badge-amber" : "badge badge-muted";

    const navBadge = el("navApprovalBadge");
    if (waiting.length > 0) {
      navBadge.hidden = false;
      navBadge.textContent = String(waiting.length);
    } else {
      navBadge.hidden = true;
    }

    if (waiting.length === 0) {
      box.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>
          </div>
          <h2 class="empty-title">All caught up</h2>
          <p class="empty-desc">Nothing is waiting for your approval right now.</p>
        </div>`;
      return;
    }

    box.innerHTML = waiting.map((run) => renderApprovalCard(run)).join("");

    box.querySelectorAll("[data-jira-card]").forEach((card) => {
      const updateTotal = () => {
        let sum = 0;
        card.querySelectorAll("tr[data-jira-row]").forEach((tr) => {
          const inc = tr.querySelector(".jira-include");
          const hrs = parseFloat(tr.querySelector(".jira-hours").value);
          if ((!inc || inc.checked) && !Number.isNaN(hrs)) sum += hrs;
        });
        const target = card.querySelector(".jira-total");
        if (target) target.textContent = `${sum.toFixed(2)} h`;
      };
      card.addEventListener("input", updateTotal);
      card.addEventListener("change", updateTotal);
      updateTotal();
    });
  }

  function renderApprovalCard(run) {
    const intr = run.pending_interrupt || {};
    const type = intr.type || "generic";
    const tid = escapeHtml(run.thread_id);

    const header = `
      <div class="approval-head">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          ${statusBadge(run.status)}
          ${intentBadge(run.intent)}
          ${sourceBadge(run.source)}
        </div>
        <button type="button" class="btn btn-sm" data-inspect-run="${tid}">View steps</button>
      </div>
      <p class="approval-summary">${escapeHtml(intr.summary || run.assistant_message || "Review and approve pending actions.")}</p>
    `;

    if (type === "email_jobs_approval" && Array.isArray(intr.items)) {
      const itemsHtml = intr.items
        .map((item, idx) => {
          const isEmail = item.kind === "email_reply";
          const kindBadge = isEmail
            ? `<span class="badge badge-sky">Email reply</span>`
            : `<span class="badge badge-purple">Job application</span>`;
          const title = isEmail
            ? `${item.subject || "(no subject)"} → ${item.to || item.sender || ""}`
            : `${item.title || ""} @ ${item.company || ""}`;
          const draftText = isEmail
            ? (item.body ?? item.draft ?? item.text ?? "")
            : (item.cover_note ?? item.body ?? item.draft ?? item.text ?? "");
          const fieldId = `ej-text-${run.thread_id}-${idx}`.replace(/[^a-zA-Z0-9_-]/g, "");
          return `
            <div class="approval-item" data-ej-item data-item-id="${escapeHtml(item.id)}" data-item-kind="${escapeHtml(item.kind || "")}">
              <div class="approval-item-head">
                <label class="check-wrap">
                  <input type="checkbox" class="ej-approved" checked />
                  <span>Include</span>
                </label>
                ${kindBadge}
                <span style="font-size:13px;font-weight:600;">${escapeHtml(title || `Item ${idx + 1}`)}</span>
              </div>
              <label for="${fieldId}" class="sr-only">Editable ${isEmail ? "reply body" : "cover note"}</label>
              <textarea id="${fieldId}" class="ej-text auto-textarea" placeholder="Editable ${isEmail ? "reply body" : "cover note"}…">${escapeHtml(draftText)}</textarea>
            </div>`;
        })
        .join("");

      return `
        <article class="approval-card" data-thread-id="${tid}" data-ej-card>
          ${header}
          ${itemsHtml || `<div class="empty-inline">No items to review.</div>`}
          <div class="approval-actions">
            <button type="button" class="btn btn-danger btn-sm" data-reject-all="${tid}">Reject all</button>
            <button type="button" class="btn btn-success btn-sm" data-submit-ej="${tid}">Approve &amp; send</button>
          </div>
        </article>`;
    }

    if (type === "jira_worklog_approval" && Array.isArray(intr.entries)) {
      const warnings = Array.isArray(intr.warnings) ? intr.warnings : [];
      const warningsHtml = warnings.length
        ? `<div class="warning-banner"><strong>Checks flagged</strong><ul>${warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul></div>`
        : "";

      const rowsHtml = intr.entries
        .map((entry) => `
          <tr data-jira-row data-entry-id="${escapeHtml(entry.id || "")}" data-entry-date="${escapeHtml(entry.date || intr.date || "")}">
            <td style="width:40px;text-align:center;">
              <input type="checkbox" class="jira-include" checked aria-label="Include worklog for ${escapeHtml(entry.issue_key || "issue")}" />
            </td>
            <td style="width:120px;">
              <input type="text" class="jira-key mono" aria-label="Issue key" value="${escapeHtml(entry.issue_key || "")}" />
            </td>
            <td style="width:90px;">
              <input type="number" class="jira-hours" aria-label="Hours" step="0.25" min="0" value="${escapeHtml(entry.hours ?? 0)}" />
            </td>
            <td>
              <input type="text" class="jira-comment" aria-label="Comment" value="${escapeHtml(entry.comment || "")}" />
            </td>
          </tr>`)
        .join("");

      return `
        <article class="approval-card" data-thread-id="${tid}" data-jira-card data-jira-date="${escapeHtml(intr.date || "")}">
          ${header}
          <div style="font-size:13px;color:var(--text-muted);margin-bottom:10px;">
            Date: <strong class="mono" style="color:var(--text);">${escapeHtml(intr.date || "today")}</strong>
            &nbsp;·&nbsp; Total: <strong class="jira-total mono" style="color:var(--text);">0.00 h</strong>
          </div>
          ${warningsHtml}
          <div class="table-wrap" style="border:1px solid var(--border);border-radius:var(--radius-sm);">
            <table>
              <thead>
                <tr>
                  <th><span class="sr-only">Include</span></th>
                  <th>Issue</th>
                  <th>Hours</th>
                  <th>Comment</th>
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
          <div class="approval-actions">
            <button type="button" class="btn btn-danger btn-sm" data-reject-all="${tid}">Reject all</button>
            <button type="button" class="btn btn-success btn-sm" data-submit-jira="${tid}">Approve &amp; log</button>
          </div>
        </article>`;
    }

    const genId = `generic-decision-${run.thread_id}`.replace(/[^a-zA-Z0-9_-]/g, "");
    return `
      <article class="approval-card" data-thread-id="${tid}" data-generic-card>
        ${header}
        <pre class="json-view">${escapeHtml(JSON.stringify(intr, null, 2))}</pre>
        <label for="${genId}" class="section-label" style="display:block;">Decision JSON</label>
        <textarea id="${genId}" class="generic-decision mono auto-textarea" rows="3">{"approved": true}</textarea>
        <div class="approval-actions">
          <button type="button" class="btn btn-danger btn-sm" data-reject-all="${tid}">Reject</button>
          <button type="button" class="btn btn-success btn-sm" data-submit-generic="${tid}">Approve</button>
        </div>
      </article>`;
  }

  async function resumeRun(threadId, decision, btn) {
    if (btn) btn.disabled = true;
    try {
      const result = await apiFetch(`/api/runs/${encodeURIComponent(threadId)}/resume`, {
        method: "POST",
        body: JSON.stringify({ decision }),
      });
      toast(`Run updated: ${formatStatusLabel(result.status)}`, "success");
      if (state.activeThreadId === threadId) {
        state.chatMessages.push({
          role: "assistant",
          text: result.assistant_message,
          status: result.status,
          intent: result.intent,
          thread_id: result.thread_id,
        });
        renderChat();
      }
      await Promise.all([loadRuns(false), selectRun(result.thread_id, false)]);
    } catch (err) {
      toast(`Could not resume run: ${err.message}`, "error");
      if (btn) btn.disabled = false;
    }
  }

  // ---------------------------------------------------------------------------
  // Runs View
  // ---------------------------------------------------------------------------

  function getFilteredRuns() {
    if (state.runFilter === "all") return state.runs;
    if (state.runFilter === "scheduler") {
      return state.runs.filter((r) => r.source === "scheduler");
    }
    return state.runs.filter((r) => r.status === state.runFilter);
  }

  function renderRunsList() {
    const list = el("runsList");
    const runs = getFilteredRuns();
    if (!runs.length) {
      list.innerHTML = `<div class="empty-inline">No matching runs found.</div>`;
      return;
    }
    list.innerHTML = runs
      .map((r) => {
        const sel = r.thread_id === state.selectedRunId ? "selected" : "";
        const preview = (
          r.assistant_message ||
          (r.pending_interrupt && r.pending_interrupt.summary) ||
          "(no output)"
        ).replace(/\s+/g, " ");
        return `
          <button type="button" class="run-row ${sel}" data-select-run="${escapeHtml(r.thread_id)}">
            <div class="run-row-top">
              <div class="run-row-badges">
                ${statusBadge(r.status)}
                ${intentBadge(r.intent)}
              </div>
              <span class="muted" style="font-size:11px;">${escapeHtml(fmtTime(r.updated_at))}</span>
            </div>
            <div class="run-row-msg">${escapeHtml(preview)}</div>
          </button>`;
      })
      .join("");
  }

  function renderTraceInspector() {
    const box = el("traceInspector");
    const run = state.selectedRunDetail;
    if (!run) {
      box.innerHTML = `<div class="empty-inline">Select a run to inspect its steps.</div>`;
      return;
    }

    const trace = Array.isArray(run.trace) ? run.trace : [];
    const traceHtml = trace.length
      ? `<div class="timeline-list">
          ${trace
            .map(
              (step) => `
            <div class="timeline-step">
              <div class="timeline-dot" aria-hidden="true"></div>
              <div class="trace-step">
                <div class="trace-head">
                  <span class="trace-node">${escapeHtml(step.node || "step")}</span>
                  ${step.model
                    ? `<span class="badge badge-sky mono">${escapeHtml(step.model)}</span>`
                    : `<span class="badge badge-muted">Code</span>`}
                  <span class="trace-time">${escapeHtml(fmtTime(step.timestamp))}</span>
                </div>
                <div class="trace-summary">${escapeHtml(step.summary || "")}</div>
              </div>
            </div>`
            )
            .join("")}
        </div>`
      : `<div class="empty-inline">No steps recorded for this run.</div>`;

    box.innerHTML = `
      <div class="trace-meta-bar">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <strong style="font-size:14px;">Run Steps</strong>
          <span class="mono muted" style="font-size:11.5px;">${escapeHtml(shortId(run.thread_id))}</span>
        </div>
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          ${intentBadge(run.intent)}
          ${sourceBadge(run.source)}
          ${statusBadge(run.status)}
        </div>
      </div>
      ${run.assistant_message ? `<div class="trace-message-box">${escapeHtml(run.assistant_message)}</div>` : ""}
      <div class="section-label" style="margin-top:0;">Steps (${trace.length})</div>
      ${traceHtml}
      ${run.pending_interrupt
        ? `<details style="margin-top:16px;">
            <summary>Approval payload</summary>
            <div class="details-body">
              <pre class="json-view">${escapeHtml(JSON.stringify(run.pending_interrupt, null, 2))}</pre>
            </div>
          </details>`
        : ""}
    `;
  }

  async function loadRuns(preserveSelection = true) {
    try {
      const runs = await apiFetch("/api/runs");
      state.runs = Array.isArray(runs) ? runs : [];
      renderRunsList();
      renderApprovalInbox();
      if (preserveSelection && state.selectedRunId) {
        await selectRun(state.selectedRunId, false);
      } else if (!state.selectedRunId && state.runs.length > 0) {
        await selectRun(state.runs[0].thread_id, false);
      }
    } catch (err) {
      toast(`Failed to load runs: ${err.message}`, "error");
    }
  }

  async function selectRun(threadId, switchView = false) {
    state.selectedRunId = threadId;
    renderRunsList();
    if (switchView) navigateTo("runs");
    try {
      state.selectedRunDetail = await apiFetch(`/api/runs/${encodeURIComponent(threadId)}`);
      renderTraceInspector();
    } catch (err) {
      el("traceInspector").innerHTML = `<div class="empty-inline">Failed to load steps: ${escapeHtml(err.message)}</div>`;
    }
  }

  // ---------------------------------------------------------------------------
  // Agents View (Master-Detail Inspector)
  // ---------------------------------------------------------------------------

  function renderAgentsMasterList() {
    const list = el("agentsMasterList");
    if (!state.agents.length) {
      list.innerHTML = `<div class="empty-inline">No agents registered.</div>`;
      return;
    }

    list.innerHTML = state.agents
      .map((agent) => {
        const selected = agent.id === state.selectedAgentId ? "selected" : "";
        const hasOverride =
          agent.model_roles.some((r) => r.overridden) ||
          agent.prompts.some((p) => p.overridden);
        const primaryModel = agent.model_roles[0] ? agent.model_roles[0].model : "—";
        const toolCount = agent.tools.length;
        return `
          <button type="button" class="master-item ${selected}" data-select-agent="${escapeHtml(agent.id)}">
            <div class="master-item-top">
              <span class="master-item-title">${escapeHtml(agent.name)}</span>
              ${hasOverride ? `<span class="badge badge-amber">Custom</span>` : ""}
            </div>
            <div class="master-item-desc">${escapeHtml(agent.description)}</div>
            <div class="master-item-meta">
              <span class="mono">${escapeHtml(primaryModel)}</span>
              <span>·</span>
              <span>${toolCount} ${toolCount === 1 ? "tool" : "tools"}</span>
            </div>
          </button>`;
      })
      .join("");
  }

  function renderAgentInspector() {
    const box = el("agentInspector");
    const agent = state.agents.find((a) => a.id === state.selectedAgentId);
    if (!agent) {
      box.innerHTML = `<div class="empty-inline">Select an agent to edit its configuration.</div>`;
      return;
    }

    const aid = escapeHtml(agent.id);
    const hasOverride =
      agent.model_roles.some((r) => r.overridden) ||
      agent.prompts.some((p) => p.overridden);

    const modelsHtml = agent.model_roles
      .map((cfg) => {
        const roleId = `role-${agent.id}-${cfg.role}`.replace(/[^a-zA-Z0-9_-]/g, "");
        const opts = state.supportedProviders
          .map(
            (p) =>
              `<option value="${escapeHtml(p)}"${p === cfg.provider ? " selected" : ""}>${escapeHtml(p)}</option>`
          )
          .join("");
        return `
          <div class="model-role-card" data-agent-model-row data-role="${escapeHtml(cfg.role)}" data-max-tokens="${escapeHtml(cfg.max_tokens ?? "")}">
            <div class="model-role-head">
              <strong class="mono" style="font-size:12.5px;">${escapeHtml(cfg.role)}</strong>
              ${cfg.overridden ? `<span class="badge badge-amber">Custom</span>` : ""}
            </div>
            <div class="model-role-grid">
              <div class="field">
                <label class="field-label" for="${roleId}-provider">Provider</label>
                <select id="${roleId}-provider" class="agent-model-provider">${opts}</select>
              </div>
              <div class="field">
                <label class="field-label" for="${roleId}-model">Model</label>
                <input id="${roleId}-model" type="text" class="agent-model-name mono" value="${escapeHtml(cfg.model)}" />
              </div>
              <div class="field">
                <label class="field-label" for="${roleId}-temp">Temperature</label>
                <input id="${roleId}-temp" type="number" class="agent-model-temp mono" step="0.05" min="0" max="2" value="${escapeHtml(cfg.temperature ?? 0)}" />
              </div>
            </div>
          </div>`;
      })
      .join("");

    const toolsHtml = agent.tools.length
      ? `<div class="tool-list">
          ${agent.tools
            .map(
              (t) => `
            <div class="tool-row">
              <div class="tool-row-head">
                <code class="tool-name">${escapeHtml(t.name)}</code>
                <span class="badge badge-muted">Read-only</span>
              </div>
              <p class="tool-desc">${escapeHtml(t.description || "No description provided.")}</p>
            </div>`
            )
            .join("")}
        </div>`
      : `<p class="muted" style="margin:0;font-size:13px;">No external tools bound. This agent handles routing or structured steps directly.</p>`;

    const promptsHtml = agent.prompts
      .map((p) => {
        const pid = `prompt-${agent.id}-${p.key}`.replace(/[^a-zA-Z0-9_-]/g, "");
        return `
          <div class="field">
            <label class="field-label" for="${pid}">
              <span class="mono">${escapeHtml(p.key)}</span>
              ${p.overridden ? `<span class="badge badge-amber" style="margin-left:6px;">Edited</span>` : ""}
            </label>
            <textarea id="${pid}" class="prompt-editor auto-textarea" data-agent-prompt="${escapeHtml(p.key)}">${escapeHtml(p.content)}</textarea>
          </div>`;
      })
      .join("");

    box.innerHTML = `
      <div class="inspector-card" data-agent-card="${aid}">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">
              ${escapeHtml(agent.name)}
              ${agent.hitl_gated ? `<span class="badge badge-amber" style="margin-left:6px;">Needs approval</span>` : ""}
            </h2>
            <p class="panel-desc">${escapeHtml(agent.description)}</p>
          </div>
          <div class="inspector-actions">
            ${hasOverride ? `<button type="button" class="btn btn-danger btn-sm" data-reset-agent="${aid}">Reset</button>` : ""}
            <button type="button" class="btn btn-primary btn-sm" data-save-agent="${aid}">Save changes</button>
          </div>
        </div>
        <div class="panel-body inspector-body">
          <section class="inspector-section">
            <h3 class="inspector-section-title">Model</h3>
            <div class="model-roles-stack">${modelsHtml}</div>
          </section>

          <section class="inspector-section">
            <h3 class="inspector-section-title">Tools</h3>
            ${toolsHtml}
          </section>

          <section class="inspector-section">
            <h3 class="inspector-section-title">Instructions</h3>
            <div class="form-stack">${promptsHtml}</div>
          </section>
        </div>
      </div>`;
  }

  async function loadAgents() {
    try {
      const data = await apiFetch("/api/agents");
      state.supportedProviders = Array.isArray(data.supported_providers)
        ? data.supported_providers
        : state.supportedProviders;
      state.agents = Array.isArray(data.agents) ? data.agents : [];
      if (
        !state.selectedAgentId ||
        !state.agents.some((a) => a.id === state.selectedAgentId)
      ) {
        state.selectedAgentId = state.agents[0] ? state.agents[0].id : null;
      }
      renderAgentsMasterList();
      renderAgentInspector();
    } catch (err) {
      el("agentsMasterList").innerHTML = `<div class="empty-inline">Failed to load agents.</div>`;
      toast(`Failed to load agents: ${err.message}`, "error");
    }
  }

  // ---------------------------------------------------------------------------
  // Triggers View (Stacked Cards with Multi-Line Message Textarea)
  // ---------------------------------------------------------------------------

  async function loadTriggers() {
    try {
      const data = await apiFetch("/api/triggers");
      const sched = data.scheduler || {};
      const badge = el("schedStatusBadge");

      if (sched.enabled && sched.running) {
        badge.className = "badge badge-emerald";
        badge.textContent = `Running (${sched.timezone || ""})`;
        setStatusIndicator("sidebarSchedulerStatus", "emerald", `Scheduler: running`);
      } else if (sched.enabled) {
        badge.className = "badge badge-amber";
        badge.textContent = "Enabled (stopped)";
        setStatusIndicator("sidebarSchedulerStatus", "amber", "Scheduler: stopped");
      } else {
        badge.className = "badge badge-muted";
        badge.textContent = "Paused";
        setStatusIndicator("sidebarSchedulerStatus", "muted", "Scheduler: paused");
      }

      el("trigSchedEnabled").checked = Boolean(sched.enabled);
      el("trigTimezone").value = sched.timezone || "America/Sao_Paulo";

      const triggers = Array.isArray(data.triggers) ? data.triggers : [];
      el("triggersCardsList").innerHTML = triggers.length
        ? triggers
            .map((t) => {
              const tid = escapeHtml(t.id);
              const cronId = `trig-cron-${tid}`;
              const msgId = `trig-msg-${tid}`;
              return `
                <article class="panel trigger-card" data-trigger-card data-trigger-id="${tid}">
                  <div class="panel-header">
                    <div class="trigger-card-title-group">
                      <label class="trigger-toggle">
                        <input type="checkbox" class="trig-enabled" ${t.enabled ? "checked" : ""} aria-label="Enable ${escapeHtml(t.name)}" />
                        <span class="trigger-card-name">${escapeHtml(t.name)}</span>
                      </label>
                      <button type="button" class="agent-jump-link" data-open-agent="${escapeHtml(t.task)}" title="Open ${escapeHtml(formatIntentLabel(t.task))} agent">
                        <span class="agent-jump-prefix">Agent:</span>
                        ${intentBadge(t.task)}
                        <span class="agent-jump-arrow" aria-hidden="true">↗</span>
                      </button>
                    </div>
                    <div class="trigger-card-meta">
                      <span class="muted" style="font-size:12px;">Next: ${escapeHtml(t.next_run_time ? fmtTime(t.next_run_time) : "—")}</span>
                      <button type="button" class="btn btn-sm" data-run-trigger="${escapeHtml(t.task)}" data-run-name="${escapeHtml(t.name)}">Run now</button>
                    </div>
                  </div>
                  <div class="panel-body form-stack">
                    <div class="field">
                      <label class="field-label" for="${cronId}">Schedule (5-field cron)</label>
                      <input type="text" id="${cronId}" class="trig-cron mono" value="${escapeHtml(t.cron || "")}" />
                      <div class="field-hint trig-cron-preview">${escapeHtml(describeCron(t.cron))}</div>
                    </div>
                    <div class="field">
                      <label class="field-label" for="${msgId}">Starting message</label>
                      <textarea id="${msgId}" class="trig-prompt auto-textarea" rows="3" placeholder="Message sent to the agent when this trigger runs…">${escapeHtml(t.prompt || "")}</textarea>
                    </div>
                  </div>
                </article>`;
            })
            .join("")
        : `<div class="empty-inline">No scheduled triggers configured.</div>`;

      // Wire live plain-English cron previews
      el("triggersCardsList").querySelectorAll("[data-trigger-card]").forEach((card) => {
        const input = card.querySelector(".trig-cron");
        const preview = card.querySelector(".trig-cron-preview");
        input.addEventListener("input", () => {
          preview.textContent = describeCron(input.value);
        });
      });

      el("trigWebhookSecret").value = "";
      el("trigWebhookSecret").placeholder = data.webhook_secret_configured
        ? "Saved — leave blank to keep current secret"
        : "Leave blank to allow requests without a token";
      el("webhookSecretHint").textContent = data.webhook_secret_configured
        ? "Secret is set. Include X-Webhook-Token header in requests."
        : "No secret set. Any POST request to these URLs will start the agent.";

      const webhooks = Array.isArray(data.webhooks) ? data.webhooks : [];
      el("webhooksList").innerHTML = webhooks
        .map((w) => {
          const fullUrl = `${window.location.origin}${w.path}`;
          const curlExample = data.webhook_secret_configured
            ? `curl -X POST "${fullUrl}" \\\n  -H "Content-Type: application/json" \\\n  -H "X-Webhook-Token: YOUR_SECRET" \\\n  -d '{"message": "Optional custom message"}'`
            : `curl -X POST "${fullUrl}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"message": "Optional custom message"}'`;
          return `
            <div class="webhook-card">
              <div class="webhook-row-main">
                <div>
                  <div style="display:flex;align-items:center;gap:8px;margin-bottom:4px;flex-wrap:wrap;">
                    <span class="badge badge-muted mono">${escapeHtml(w.method)}</span>
                    <button type="button" class="agent-jump-link" data-open-agent="${escapeHtml(w.task)}" title="Open ${escapeHtml(formatIntentLabel(w.task))} agent">
                      <span class="agent-jump-prefix">Agent:</span>
                      ${intentBadge(w.task)}
                      <span class="agent-jump-arrow" aria-hidden="true">↗</span>
                    </button>
                  </div>
                  <div class="webhook-url">${escapeHtml(fullUrl)}</div>
                </div>
                <button type="button" class="btn btn-sm" data-copy-text="${escapeHtml(fullUrl)}">Copy URL</button>
              </div>
              <details class="webhook-example">
                <summary>Example request (curl)</summary>
                <div class="details-body">
                  <pre class="json-view">${escapeHtml(curlExample)}</pre>
                </div>
              </details>
            </div>`;
        })
        .join("");
    } catch (err) {
      toast(`Failed to load triggers: ${err.message}`, "error");
    }
  }

  // ---------------------------------------------------------------------------
  // Settings View
  // ---------------------------------------------------------------------------

  function setProviderBadge(badgeId, configured) {
    const node = el(badgeId);
    if (!node) return;
    node.className = configured ? "badge badge-emerald" : "badge badge-muted";
    node.textContent = configured ? "Configured" : "Not set";
  }

  async function loadSettings() {
    try {
      const data = await apiFetch("/api/settings");
      const tg = data.telegram_status || {};
      const badge = el("tgStatusBadge");

      if (tg.enabled && tg.running) {
        badge.className = "badge badge-emerald";
        badge.innerHTML = `<span class="badge-dot" aria-hidden="true"></span><span>Running (${tg.allowed_user_count || 0})</span>`;
        setStatusIndicator("sidebarTelegramStatus", "emerald", `Telegram: running`);
      } else if (tg.enabled && !tg.configured) {
        badge.className = "badge badge-amber";
        badge.innerHTML = `<span class="badge-dot" aria-hidden="true"></span><span>Needs setup</span>`;
        setStatusIndicator("sidebarTelegramStatus", "amber", "Telegram: needs setup");
      } else if (tg.enabled) {
        badge.className = "badge badge-amber";
        badge.innerHTML = `<span class="badge-dot" aria-hidden="true"></span><span>Stopped</span>`;
        setStatusIndicator("sidebarTelegramStatus", "amber", "Telegram: stopped");
      } else {
        badge.className = "badge badge-muted";
        badge.innerHTML = `<span class="badge-dot" aria-hidden="true"></span><span>Disabled</span>`;
        setStatusIndicator("sidebarTelegramStatus", "muted", "Telegram: disabled");
      }

      const errBanner = el("tgErrorBanner");
      if (tg.last_error) {
        errBanner.hidden = false;
        errBanner.textContent = `Telegram error: ${tg.last_error}`;
      } else {
        errBanner.hidden = true;
      }

      el("setTgEnabled").checked = Boolean(data.telegram_enabled);
      el("setTgToken").value = "";
      el("setTgToken").placeholder = data.telegram_bot_token_configured
        ? "Saved — leave blank to keep current token"
        : "Paste token from @BotFather";
      el("tgTokenHint").textContent = data.telegram_bot_token_configured
        ? "Token is saved (hidden for security)."
        : "No token configured yet.";
      el("setTgAllowed").value = data.telegram_allowed_user_ids || "";

      const providerFields = [
        ["setOpenrouterKey", "badgeOpenrouterKey", data.openrouter_api_key_configured, "sk-or-..."],
        ["setOpenaiKey", "badgeOpenaiKey", data.openai_api_key_configured, "sk-..."],
        ["setGoogleKey", "badgeGoogleKey", data.google_api_key_configured, "AIza..."],
        ["setAnthropicKey", "badgeAnthropicKey", data.anthropic_api_key_configured, "sk-ant-..."],
      ];
      providerFields.forEach(([inputId, badgeId, isSet, placeholder]) => {
        el(inputId).value = "";
        el(inputId).placeholder = isSet ? "Saved — leave blank to keep current key" : placeholder;
        setProviderBadge(badgeId, isSet);
      });

      const ollamaUrl = data.ollama_base_url || "http://localhost:11434";
      el("setOllamaUrl").value = ollamaUrl;
      const ollamaBadge = el("badgeOllamaUrl");
      if (ollamaBadge) {
        try {
          ollamaBadge.textContent = new URL(ollamaUrl).host;
        } catch {
          ollamaBadge.textContent = ollamaUrl;
        }
      }
    } catch (err) {
      toast(`Failed to load settings: ${err.message}`, "error");
    }
  }

  // ---------------------------------------------------------------------------
  // Confirmed Manual Trigger Run
  // ---------------------------------------------------------------------------

  async function runTriggerConfirmed(task, label) {
    const ok = await confirmAction({
      title: `Run "${label}"?`,
      message: "This will start the agent once right now using its current message. Any external write still pauses for your approval.",
      confirmLabel: "Run now",
    });
    if (!ok) return;

    try {
      const result = await apiFetch(`/api/trigger/${encodeURIComponent(task)}`, {
        method: "POST",
      });
      const isPaused = result.status === "waiting_approval";
      toast(
        isPaused
          ? `Ran ${label} — waiting for your approval.`
          : `Ran ${label} (${formatStatusLabel(result.status)}).`,
        "success"
      );
      await Promise.all([loadRuns(false), selectRun(result.thread_id, false)]);
      navigateTo(isPaused ? "approvals" : "runs");
    } catch (err) {
      toast(`Run failed: ${err.message}`, "error");
    }
  }

  // ---------------------------------------------------------------------------
  // Event Wiring
  // ---------------------------------------------------------------------------

  function bindEvents() {
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.addEventListener("click", toggleQuickTheme);
    });
    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.addEventListener("click", () => setThemeChoice(btn.dataset.themeChoice));
    });

    el("btnMobileMenu").addEventListener("click", () => {
      setSidebarOpen(!el("sidebar").classList.contains("open"));
    });
    el("btnCloseSidebar").addEventListener("click", () => setSidebarOpen(false));
    el("sidebarBackdrop").addEventListener("click", () => setSidebarOpen(false));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && el("sidebar").classList.contains("open")) {
        setSidebarOpen(false);
      }
    });

    document.querySelectorAll("[data-nav]").forEach((link) => {
      link.addEventListener("click", (e) => {
        e.preventDefault();
        navigateTo(link.dataset.nav);
      });
    });

    // Chat form with IME-safe Enter-to-submit
    const chatForm = el("chatForm");
    const chatInput = el("chatInput");
    chatForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const val = chatInput.value;
      chatInput.value = "";
      handleSendChat(val);
    });
    chatInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        if (e.isComposing || e.keyCode === 229) return;
        if (chatInput.value.trim()) chatForm.requestSubmit();
      }
    });
    el("btnNewThread").addEventListener("click", () => {
      setActiveThread(null);
      state.chatMessages = [];
      renderChat();
      toast("Started a new chat thread.");
    });

    el("btnRefreshApprovals").addEventListener("click", () => loadRuns(true));
    el("btnRefreshRuns").addEventListener("click", () => loadRuns(true));
    el("btnRefreshAgents").addEventListener("click", loadAgents);
    el("btnRefreshTriggers").addEventListener("click", loadTriggers);
    el("btnReloadSettings").addEventListener("click", loadSettings);

    document.querySelectorAll("[data-run-filter]").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.runFilter = pill.dataset.runFilter;
        document.querySelectorAll("[data-run-filter]").forEach((p) => {
          p.classList.toggle("active", p.dataset.runFilter === state.runFilter);
        });
        renderRunsList();
      });
    });

    el("settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = el("btnSaveSettings");
      btn.disabled = true;
      try {
        const payload = {
          telegram_enabled: el("setTgEnabled").checked,
          telegram_allowed_user_ids: el("setTgAllowed").value.trim(),
          ollama_base_url: el("setOllamaUrl").value.trim() || "http://localhost:11434",
        };
        [
          ["setTgToken", "telegram_bot_token"],
          ["setOpenrouterKey", "openrouter_api_key"],
          ["setOpenaiKey", "openai_api_key"],
          ["setGoogleKey", "google_api_key"],
          ["setAnthropicKey", "anthropic_api_key"],
        ].forEach(([inputId, key]) => {
          const val = el(inputId).value.trim();
          if (val) payload[key] = val;
        });

        await apiFetch("/api/settings", {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        toast("Settings saved.", "success");
        await Promise.all([loadSettings(), loadAgents()]);
      } catch (err) {
        toast(`Failed to save settings: ${err.message}`, "error");
      } finally {
        btn.disabled = false;
      }
    });

    el("triggersForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = el("btnSaveTriggers");
      btn.disabled = true;
      try {
        const triggers = Array.from(document.querySelectorAll("[data-trigger-card]")).map(
          (card) => ({
            id: card.dataset.triggerId,
            enabled: card.querySelector(".trig-enabled").checked,
            cron: card.querySelector(".trig-cron").value.trim(),
            prompt: card.querySelector(".trig-prompt").value.trim(),
          })
        );
        const payload = {
          scheduler_enabled: el("trigSchedEnabled").checked,
          timezone: el("trigTimezone").value.trim() || "America/Sao_Paulo",
          triggers,
        };
        const secretVal = el("trigWebhookSecret").value.trim();
        if (secretVal) payload.webhook_secret = secretVal;

        await apiFetch("/api/triggers", {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        toast("Triggers saved.", "success");
        await loadTriggers();
      } catch (err) {
        toast(`Failed to save triggers: ${err.message}`, "error");
      } finally {
        btn.disabled = false;
      }
    });

    el("btnClearWebhookSecret").addEventListener("click", async () => {
      const ok = await confirmAction({
        title: "Clear webhook secret?",
        message: "Anyone with the webhook URL will be able to trigger this agent until you set a new secret.",
        confirmLabel: "Clear secret",
        danger: true,
      });
      if (!ok) return;
      try {
        await apiFetch("/api/triggers", {
          method: "PUT",
          body: JSON.stringify({ clear_webhook_secret: true }),
        });
        toast("Webhook secret cleared.", "success");
        await loadTriggers();
      } catch (err) {
        toast(`Failed to clear webhook secret: ${err.message}`, "error");
      }
    });

    el("btnClearTgToken").addEventListener("click", async () => {
      try {
        await apiFetch("/api/settings", {
          method: "PUT",
          body: JSON.stringify({ clear_telegram_bot_token: true }),
        });
        toast("Telegram bot token cleared.", "success");
        await loadSettings();
      } catch (err) {
        toast(`Failed to clear token: ${err.message}`, "error");
      }
    });

    document.body.addEventListener("click", async (e) => {
      const clearBtn = e.target.closest("[data-clear-secret]");
      if (clearBtn) {
        const secretKey = clearBtn.dataset.clearSecret;
        try {
          await apiFetch("/api/settings", {
            method: "PUT",
            body: JSON.stringify({ [`clear_${secretKey}`]: true }),
          });
          toast("API key cleared.", "success");
          await Promise.all([loadSettings(), loadAgents()]);
        } catch (err) {
          toast(`Failed to clear key: ${err.message}`, "error");
        }
        return;
      }

      const selectAgentBtn = e.target.closest("[data-select-agent]");
      if (selectAgentBtn) {
        state.selectedAgentId = selectAgentBtn.dataset.selectAgent;
        renderAgentsMasterList();
        renderAgentInspector();
        return;
      }

      const openAgentBtn = e.target.closest("[data-open-agent]");
      if (openAgentBtn) {
        state.selectedAgentId = openAgentBtn.dataset.openAgent;
        renderAgentsMasterList();
        renderAgentInspector();
        navigateTo("agents");
        return;
      }

      const saveAgentBtn = e.target.closest("[data-save-agent]");
      if (saveAgentBtn) {
        const agentId = saveAgentBtn.dataset.saveAgent;
        const card = saveAgentBtn.closest("[data-agent-card]");
        saveAgentBtn.disabled = true;
        try {
          const models = {};
          card.querySelectorAll("[data-agent-model-row]").forEach((row) => {
            const role = row.dataset.role;
            const maxRaw = (row.dataset.maxTokens || "").trim();
            models[role] = {
              provider: row.querySelector(".agent-model-provider").value.trim(),
              model: row.querySelector(".agent-model-name").value.trim(),
              temperature: parseFloat(row.querySelector(".agent-model-temp").value) || 0,
              max_tokens: maxRaw ? parseInt(maxRaw, 10) : null,
            };
          });
          const prompts = {};
          card.querySelectorAll("[data-agent-prompt]").forEach((ta) => {
            prompts[ta.dataset.agentPrompt] = ta.value;
          });
          await apiFetch(`/api/agents/${encodeURIComponent(agentId)}`, {
            method: "PUT",
            body: JSON.stringify({ models, prompts }),
          });
          toast("Agent saved.", "success");
          await loadAgents();
        } catch (err) {
          toast(`Failed to save agent: ${err.message}`, "error");
        } finally {
          saveAgentBtn.disabled = false;
        }
        return;
      }

      const resetAgentBtn = e.target.closest("[data-reset-agent]");
      if (resetAgentBtn) {
        const agentId = resetAgentBtn.dataset.resetAgent;
        const ok = await confirmAction({
          title: "Reset agent to defaults?",
          message: "Your custom model settings and edited instructions for this agent will be reverted.",
          confirmLabel: "Reset",
          danger: true,
        });
        if (!ok) return;
        try {
          await apiFetch(`/api/agents/${encodeURIComponent(agentId)}/reset`, { method: "POST" });
          toast("Agent reset to defaults.", "success");
          await loadAgents();
        } catch (err) {
          toast(`Failed to reset agent: ${err.message}`, "error");
        }
        return;
      }

      const runTrigBtn = e.target.closest("[data-run-trigger]");
      if (runTrigBtn) {
        runTriggerConfirmed(runTrigBtn.dataset.runTrigger, runTrigBtn.dataset.runName);
        return;
      }

      const copyBtn = e.target.closest("[data-copy-text]");
      if (copyBtn) {
        try {
          await navigator.clipboard.writeText(copyBtn.dataset.copyText);
          toast("Copied URL.", "success");
        } catch {
          toast("Could not copy URL.", "error");
        }
        return;
      }

      const goApprovals = e.target.closest("[data-go-approvals]");
      if (goApprovals) {
        navigateTo("approvals");
        return;
      }

      const inspectBtn = e.target.closest("[data-inspect-run]");
      if (inspectBtn) {
        selectRun(inspectBtn.dataset.inspectRun, true);
        return;
      }

      const runRow = e.target.closest("[data-select-run]");
      if (runRow) {
        selectRun(runRow.dataset.selectRun, false);
        return;
      }

      const rejectBtn = e.target.closest("[data-reject-all]");
      if (rejectBtn) {
        resumeRun(rejectBtn.dataset.rejectAll, { approved: false }, rejectBtn);
        return;
      }

      const ejBtn = e.target.closest("[data-submit-ej]");
      if (ejBtn) {
        const card = ejBtn.closest("[data-ej-card]");
        const items = Array.from(card.querySelectorAll("[data-ej-item]")).map((node) => {
          const approved = node.querySelector(".ej-approved").checked;
          const text = node.querySelector(".ej-text").value;
          const item = { id: node.dataset.itemId, approved };
          if (node.dataset.itemKind === "email_reply") item.body = text;
          else item.cover_note = text;
          return item;
        });
        resumeRun(ejBtn.dataset.submitEj, { approved: items.some((i) => i.approved), items }, ejBtn);
        return;
      }

      const jiraBtn = e.target.closest("[data-submit-jira]");
      if (jiraBtn) {
        const card = jiraBtn.closest("[data-jira-card]");
        const defaultDate = card.dataset.jiraDate || "";
        const entries = Array.from(card.querySelectorAll("tr[data-jira-row]"))
          .filter((tr) => tr.querySelector(".jira-include").checked)
          .map((tr) => ({
            id: tr.dataset.entryId || undefined,
            issue_key: tr.querySelector(".jira-key").value.trim(),
            hours: parseFloat(tr.querySelector(".jira-hours").value) || 0,
            comment: tr.querySelector(".jira-comment").value.trim(),
            date: tr.dataset.entryDate || defaultDate,
          }));
        resumeRun(
          jiraBtn.dataset.submitJira,
          entries.length ? { approved: true, entries } : { approved: false },
          jiraBtn
        );
        return;
      }

      const genBtn = e.target.closest("[data-submit-generic]");
      if (genBtn) {
        const card = genBtn.closest("[data-generic-card]");
        try {
          const parsed = JSON.parse(card.querySelector(".generic-decision").value);
          resumeRun(genBtn.dataset.submitGeneric, parsed, genBtn);
        } catch (err) {
          toast(`Invalid JSON decision: ${err.message}`, "error");
        }
      }
    });
  }

  // ---------------------------------------------------------------------------
  // Bootstrap
  // ---------------------------------------------------------------------------

  syncThemeUI();
  bindEvents();
  navigateTo(getViewFromHash(), false);
  Promise.all([loadAgents(), loadTriggers(), loadRuns(false), loadSettings()]);
})();
