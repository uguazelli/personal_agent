(() => {
  "use strict";

  const THEME_STORAGE_KEY = "color-scheme";
  const VALID_VIEWS = new Set(["chat", "approvals", "runs", "models", "settings"]);

  const state = {
    activeView: "chat",
    activeThreadId: null,
    chatMessages: [],
    runs: [],
    runFilter: "all",
    selectedRunId: null,
    selectedRunDetail: null,
  };

  const el = (id) => document.getElementById(id);

  // ---------------------------------------------------------------------------
  // Utilities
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
      second: "2-digit",
    });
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
    if (status === "completed") {
      return `<span class="badge badge-emerald"><span class="badge-dot" aria-hidden="true"></span>completed</span>`;
    }
    if (status === "waiting_approval") {
      return `<span class="badge badge-amber"><span class="badge-dot" aria-hidden="true"></span>waiting_approval</span>`;
    }
    return `<span class="badge badge-muted">${escapeHtml(status || "unknown")}</span>`;
  }

  function intentBadge(intent) {
    if (!intent) return "";
    const map = {
      email_jobs: "badge-sky",
      jira_hours: "badge-purple",
      direct_chat: "badge-muted",
    };
    return `<span class="badge ${map[intent] || "badge-muted"}">${escapeHtml(intent)}</span>`;
  }

  function sourceBadge(source) {
    if (!source) return "";
    return source === "scheduler"
      ? `<span class="badge badge-purple">scheduler</span>`
      : `<span class="badge badge-muted">${escapeHtml(source)}</span>`;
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

    // Sidebar footer quick toggle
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

    // Mobile header quick icon toggle
    const mobileBtn = el("btnThemeToggleMobile");
    if (mobileBtn) {
      mobileBtn.setAttribute("aria-label", `Switch to ${nextScheme} theme (currently ${rendered})`);
      mobileBtn.innerHTML = isDark ? ICONS.sun : ICONS.moon;
    }

    // Settings 3-state segmented control
    const activeChoice = stored ?? "system";
    const systemLabel = `System (${systemScheme === "dark" ? "Dark" : "Light"})`;
    const systemBtn = el("themeChoiceSystem");
    if (systemBtn) {
      systemBtn.textContent = systemLabel;
    }
    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.setAttribute("aria-checked", String(btn.dataset.themeChoice === activeChoice));
    });

    const hint = el("themeChoiceHint");
    if (hint) {
      hint.textContent = stored
        ? `Explicitly set to ${stored}. Choose System to follow your OS preference again.`
        : `Following your OS preference (currently ${systemScheme}).`;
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
        // Matches OS preference: remove explicit override so it returns to System.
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

  schemeQuery.addEventListener("change", () => {
    // Do NOT retroactively remove stored value on OS change.
    syncThemeUI();
  });

  window.addEventListener("storage", (e) => {
    if (e.key === THEME_STORAGE_KEY || e.key === null) {
      applyThemeMeta(getStoredTheme());
      syncThemeUI();
    }
  });

  // ---------------------------------------------------------------------------
  // Sidebar Drawer (Mobile < 900px) & Hash View Router
  // ---------------------------------------------------------------------------

  function setSidebarOpen(open) {
    const sidebar = el("sidebar");
    const backdrop = el("sidebarBackdrop");
    const menuBtn = el("btnMobileMenu");
    sidebar.classList.toggle("open", open);
    backdrop.hidden = !open;
    menuBtn.setAttribute("aria-expanded", String(open));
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

  window.addEventListener("hashchange", () => {
    navigateTo(getViewFromHash(), false);
  });

  // ---------------------------------------------------------------------------
  // Sidebar Status Summary
  // ---------------------------------------------------------------------------

  function setStatusIndicator(containerId, tone, text) {
    const row = el(containerId);
    if (!row) return;
    const dot = row.querySelector(".status-dot");
    const label = row.querySelector(".status-text");
    if (dot) {
      dot.className = `status-dot status-dot-${tone}`;
    }
    if (label) {
      label.textContent = text;
    }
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
      badge.textContent = `thread: ${shortId(state.activeThreadId)}`;
      badge.title = state.activeThreadId;
    } else {
      badge.hidden = true;
    }
  }

  function renderEmptyChat() {
    return `
      <div class="chat-empty">
        <div class="empty-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
          </svg>
        </div>
        <h2 class="empty-title">What would you like to delegate?</h2>
        <p class="empty-desc">
          The supervisor routes messages to specialized subgraphs and pauses before every external write for your approval.
        </p>
        <div class="starter-grid">
          <button class="starter-card" type="button" data-prompt="Check my unread emails and matching job leads, and draft replies or applications.">
            <span class="starter-title">Triage emails &amp; jobs</span>
            <span class="starter-desc">Classify unread inbox items and draft replies or job applications.</span>
          </button>
          <button class="starter-card" type="button" data-prompt="Propose my Jira worklogs for today based on my assigned issues.">
            <span class="starter-title">Propose Jira hours</span>
            <span class="starter-desc">Draft today's worklog entries with validation guardrails.</span>
          </button>
          <button class="starter-card" type="button" data-prompt="What Jira tickets are currently assigned to me?">
            <span class="starter-title">Assigned Jira tickets</span>
            <span class="starter-desc">Run a read-only lookup across your active tickets.</span>
          </button>
        </div>
      </div>`;
  }

  function renderChat() {
    const container = el("chatMessages");
    if (state.chatMessages.length === 0) {
      container.innerHTML = renderEmptyChat();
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
              <span class="msg-author">Supervisor</span>
              ${statusBadge(m.status)}
              ${intentBadge(m.intent)}
              ${m.thread_id ? `<button type="button" class="inline-link" data-inspect-run="${escapeHtml(m.thread_id)}">Inspect trace</button>` : ""}
              ${m.status === "waiting_approval" ? `<button type="button" class="inline-link" data-go-approvals="true">Review approval</button>` : ""}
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
        toast("Run paused for approval — open Approvals to review.", "info");
      }
      await Promise.all([loadRuns(false), selectRun(result.thread_id, false), loadMockState()]);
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
          <p class="empty-desc">No paused runs are waiting for human review. Trigger a workflow to draft actions for approval.</p>
          <div class="empty-state-actions">
            <button type="button" class="btn btn-primary btn-sm" data-quick-trigger="email_jobs">Check Emails &amp; Jobs</button>
            <button type="button" class="btn btn-sm" data-quick-trigger="jira_hours">Fill Jira Hours</button>
          </div>
        </div>`;
      return;
    }

    box.innerHTML = waiting.map((run) => renderApprovalCard(run)).join("");

    // Wire live hour totals for Jira worklog tables
    box.querySelectorAll("[data-jira-card]").forEach((card) => {
      const updateTotal = () => {
        let sum = 0;
        card.querySelectorAll("tr[data-jira-row]").forEach((tr) => {
          const inc = tr.querySelector(".jira-include");
          const hrs = parseFloat(tr.querySelector(".jira-hours").value);
          if ((!inc || inc.checked) && !Number.isNaN(hrs)) {
            sum += hrs;
          }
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
          <span class="mono muted" style="font-size:11px;" title="${tid}">${shortId(run.thread_id)}</span>
        </div>
        <button type="button" class="btn btn-sm" data-inspect-run="${tid}">View trace</button>
      </div>
      <p class="approval-summary">${escapeHtml(intr.summary || run.assistant_message || "Review and approve pending actions.")}</p>
    `;

    if (type === "email_jobs_approval" && Array.isArray(intr.items)) {
      const itemsHtml = intr.items
        .map((item, idx) => {
          const isEmail = item.kind === "email_reply";
          const kindBadge = isEmail
            ? `<span class="badge badge-sky">Email Reply</span>`
            : `<span class="badge badge-purple">Job Application</span>`;
          const title = isEmail
            ? `${item.subject || "(no subject)"} → ${item.to || item.sender || ""}`
            : `${item.title || ""} @ ${item.company || ""}`;
          const draftText = isEmail
            ? (item.body ?? item.draft ?? item.text ?? "")
            : (item.cover_note ?? item.body ?? item.draft ?? item.text ?? "");
          const metaExtra = isEmail && item.email_id
            ? `Email ID: ${escapeHtml(item.email_id)}`
            : item.job_id
              ? `Job ID: ${escapeHtml(item.job_id)}`
              : "";
          const fieldId = `ej-text-${run.thread_id}-${idx}`.replace(/[^a-zA-Z0-9_-]/g, "");
          return `
            <div class="approval-item" data-ej-item data-item-id="${escapeHtml(item.id)}" data-item-kind="${escapeHtml(item.kind || "")}">
              <div class="approval-item-head">
                <label class="check-wrap">
                  <input type="checkbox" class="ej-approved" checked />
                  <span>Approve</span>
                </label>
                ${kindBadge}
                <span style="font-size:12.5px;font-weight:600;">${escapeHtml(title || `Item ${idx + 1}`)}</span>
              </div>
              ${metaExtra ? `<div class="approval-item-meta mono">${metaExtra}</div>` : ""}
              <label for="${fieldId}" class="sr-only">Editable ${isEmail ? "reply body" : "cover note"}</label>
              <textarea id="${fieldId}" class="ej-text" placeholder="Editable ${isEmail ? "reply body" : "cover note"}…">${escapeHtml(draftText)}</textarea>
            </div>`;
        })
        .join("");

      return `
        <article class="approval-card" data-thread-id="${tid}" data-ej-card>
          ${header}
          ${itemsHtml || `<div class="empty-inline">No items in payload.</div>`}
          <div class="approval-actions">
            <button type="button" class="btn btn-danger btn-sm" data-reject-all="${tid}">Reject All</button>
            <button type="button" class="btn btn-success btn-sm" data-submit-ej="${tid}">Submit Decision</button>
          </div>
        </article>`;
    }

    if (type === "jira_worklog_approval" && Array.isArray(intr.entries)) {
      const warnings = Array.isArray(intr.warnings) ? intr.warnings : [];
      const warningsHtml = warnings.length
        ? `<div class="warning-banner"><strong>Validation warnings</strong><ul>${warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul></div>`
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
          <div style="font-size:12.5px;color:var(--text-muted);margin-bottom:10px;">
            Date: <strong class="mono" style="color:var(--text);">${escapeHtml(intr.date || "today")}</strong>
            &nbsp;·&nbsp; Selected total: <strong class="jira-total mono" style="color:var(--text);">0.00 h</strong>
          </div>
          ${warningsHtml}
          <div class="table-wrap" style="border:1px solid var(--border);border-radius:var(--radius-sm);">
            <table>
              <thead>
                <tr>
                  <th><span class="sr-only">Include</span></th>
                  <th>Issue Key</th>
                  <th>Hours</th>
                  <th>Comment</th>
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
          <div class="approval-actions">
            <button type="button" class="btn btn-danger btn-sm" data-reject-all="${tid}">Reject All</button>
            <button type="button" class="btn btn-success btn-sm" data-submit-jira="${tid}">Approve &amp; Log</button>
          </div>
        </article>`;
    }

    const genId = `generic-decision-${run.thread_id}`.replace(/[^a-zA-Z0-9_-]/g, "");
    return `
      <article class="approval-card" data-thread-id="${tid}" data-generic-card>
        ${header}
        <pre class="json-view">${escapeHtml(JSON.stringify(intr, null, 2))}</pre>
        <label for="${genId}" class="section-label" style="display:block;">Decision JSON (optional edit)</label>
        <textarea id="${genId}" class="generic-decision mono" rows="3">{"approved": true}</textarea>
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
      toast(`Run ${shortId(threadId)} → ${result.status}`, "success");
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
      await Promise.all([loadRuns(false), selectRun(result.thread_id, false), loadMockState()]);
    } catch (err) {
      toast(`Resume failed: ${err.message}`, "error");
      if (btn) btn.disabled = false;
    }
  }

  // ---------------------------------------------------------------------------
  // Runs & Trace View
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
                ${sourceBadge(r.source)}
              </div>
              <span class="mono muted" style="font-size:11px;">${escapeHtml(fmtTime(r.updated_at))}</span>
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
      box.innerHTML = `<div class="empty-inline">Select a run to inspect its node-by-node trace.</div>`;
      return;
    }

    const trace = Array.isArray(run.trace) ? run.trace : [];
    const traceHtml = trace.length
      ? trace
          .map((step) => `
            <div class="trace-step">
              <div class="trace-head">
                <span class="trace-node">${escapeHtml(step.node || "node")}</span>
                ${step.model
                  ? `<span class="badge badge-sky mono">${escapeHtml(step.model)}</span>`
                  : `<span class="badge badge-muted">deterministic</span>`}
                <span class="trace-time">${escapeHtml(fmtTime(step.timestamp))}</span>
              </div>
              <div class="trace-summary">${escapeHtml(step.summary || "")}</div>
            </div>`)
          .join("")
      : `<div class="empty-inline">No trace entries recorded for this run.</div>`;

    box.innerHTML = `
      <div class="trace-meta-bar">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <strong style="font-size:14px;">Execution Trace</strong>
          <span class="mono muted" style="font-size:11.5px;">${escapeHtml(run.thread_id)}</span>
        </div>
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          ${intentBadge(run.intent)}
          ${sourceBadge(run.source)}
          ${statusBadge(run.status)}
        </div>
      </div>
      ${run.assistant_message ? `<div class="trace-message-box">${escapeHtml(run.assistant_message)}</div>` : ""}
      <div class="section-label" style="margin-top:0;">Node Timeline (${trace.length})</div>
      ${traceHtml}
      ${run.pending_interrupt
        ? `<details style="margin-top:14px;">
            <summary>Pending Interrupt Payload</summary>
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
      el("traceInspector").innerHTML = `<div class="empty-inline">Failed to load trace: ${escapeHtml(err.message)}</div>`;
    }
  }

  // ---------------------------------------------------------------------------
  // Models & Mock Data View
  // ---------------------------------------------------------------------------

  async function loadModelsAndScheduler() {
    try {
      const data = await apiFetch("/api/models");
      const sched = data.scheduler || {};
      if (sched.enabled && sched.running) {
        setStatusIndicator("sidebarSchedulerStatus", "emerald", `Scheduler: active (${sched.timezone || ""})`);
      } else if (sched.enabled) {
        setStatusIndicator("sidebarSchedulerStatus", "amber", "Scheduler: enabled (stopped)");
      } else {
        setStatusIndicator("sidebarSchedulerStatus", "muted", `Scheduler: disabled`);
      }

      const keys = data.api_keys_configured || {};
      el("apiKeysPanel").innerHTML = Object.entries(keys)
        .map(([name, configured]) =>
          configured
            ? `<span class="badge badge-emerald"><span class="badge-dot" aria-hidden="true"></span>${escapeHtml(name)}: set</span>`
            : `<span class="badge badge-muted"><span class="badge-dot" aria-hidden="true"></span>${escapeHtml(name)}: unset</span>`
        )
        .join("");

      const providers = Array.isArray(data.supported_providers)
        ? data.supported_providers
        : ["openrouter", "gemini", "anthropic", "openai", "ollama"];
      const overridden = new Set(Array.isArray(data.overridden_roles) ? data.overridden_roles : []);
      const roles = Object.entries(data.models || {});
      el("modelsTableWrap").innerHTML = roles.length
        ? `<table>
            <thead><tr><th>Role</th><th>Provider</th><th>Model</th><th>Temp</th><th>Max Tokens</th></tr></thead>
            <tbody>
              ${roles.map(([role, cfg]) => {
                const isOverridden = overridden.has(role);
                const opts = providers
                  .map((p) => `<option value="${escapeHtml(p)}"${p === cfg.provider ? " selected" : ""}>${escapeHtml(p)}</option>`)
                  .join("");
                return `
                  <tr data-model-row data-role="${escapeHtml(role)}">
                    <td class="mono">
                      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                        <strong>${escapeHtml(role)}</strong>
                        ${isOverridden ? `<span class="badge badge-amber">overridden</span>` : ""}
                      </div>
                    </td>
                    <td style="width:135px;">
                      <select class="model-provider">${opts}</select>
                    </td>
                    <td style="min-width:210px;">
                      <input type="text" class="model-name mono" value="${escapeHtml(cfg.model)}" />
                    </td>
                    <td style="width:86px;">
                      <input type="number" class="model-temp mono" step="0.05" min="0" max="2" value="${escapeHtml(cfg.temperature ?? 0)}" />
                    </td>
                    <td style="width:104px;">
                      <input type="number" class="model-max-tokens mono" step="1" min="1" placeholder="default" value="${escapeHtml(cfg.max_tokens ?? "")}" />
                    </td>
                  </tr>`;
              }).join("")}
            </tbody>
          </table>`
        : `<div class="empty-inline">No model roles configured.</div>`;

      const jobs = Array.isArray(sched.jobs) ? sched.jobs : [];
      el("schedulerTableWrap").innerHTML = jobs.length
        ? `<table>
            <thead><tr><th>Job ID</th><th>Task</th><th>Schedule</th><th>Next Run</th></tr></thead>
            <tbody>
              ${jobs.map((j) => `
                <tr>
                  <td class="mono">${escapeHtml(j.id)}</td>
                  <td>${intentBadge(j.task)}</td>
                  <td>${escapeHtml(j.schedule || "")}</td>
                  <td class="mono muted">${escapeHtml(j.next_run_time ? fmtTime(j.next_run_time) : "—")}</td>
                </tr>`).join("")}
            </tbody>
          </table>`
        : `<div class="empty-inline">No scheduled jobs.</div>`;
    } catch (err) {
      toast(`Failed to load models: ${err.message}`, "error");
    }
  }

  async function loadMockState() {
    try {
      const data = await apiFetch("/api/mock-state");
      const unread = Array.isArray(data.emails)
        ? data.emails.filter((e) => !e.is_read).length
        : 0;
      const stats = [
        ["Unread Emails", unread],
        ["Total Emails", (data.emails || []).length],
        ["Jobs", (data.jobs || []).length],
        ["Jira Issues", (data.jira_issues || []).length],
        ["Worklogs", (data.worklogs || []).length],
        ["Sent Emails", (data.sent_emails || []).length],
        ["Drafts", (data.drafts || []).length],
        ["Applications", (data.applications || []).length],
      ];
      el("mockStats").innerHTML = stats
        .map(([lbl, val]) => `<div class="stat"><div class="stat-val">${val}</div><div class="stat-lbl">${escapeHtml(lbl)}</div></div>`)
        .join("");

      const log = Array.isArray(data.action_log) ? [...data.action_log].reverse() : [];
      el("actionLogList").innerHTML = log.length
        ? log
            .map((entry) => `
              <div class="log-item">
                <div class="log-head">
                  <span class="badge badge-sky mono">${escapeHtml(entry.kind || "action")}</span>
                  <span class="mono muted" style="font-size:11px;">${escapeHtml(fmtTime(entry.timestamp || entry.at))}</span>
                </div>
                <div class="log-detail">${escapeHtml(typeof entry.detail === "string" ? entry.detail : JSON.stringify(entry.detail))}</div>
              </div>`)
            .join("")
        : `<div class="empty-inline">No actions logged yet.</div>`;

      const sections = [
        ["Emails", data.emails],
        ["Job Listings", data.jobs],
        ["Jira Issues", data.jira_issues],
        ["Worklogs", data.worklogs],
        ["Sent Emails", data.sent_emails],
        ["Drafts", data.drafts],
        ["Applications", data.applications],
      ];
      el("mockDetails").innerHTML = sections
        .map(([label, items]) => {
          const count = Array.isArray(items) ? items.length : 0;
          return `
            <details>
              <summary>${escapeHtml(label)} <span class="muted">(${count})</span></summary>
              <div class="details-body">
                <pre class="json-view">${escapeHtml(JSON.stringify(items ?? [], null, 2))}</pre>
              </div>
            </details>`;
        })
        .join("");
    } catch (err) {
      toast(`Failed to load mock state: ${err.message}`, "error");
    }
  }

  // ---------------------------------------------------------------------------
  // Settings View (Write-only Telegram & Scheduler)
  // ---------------------------------------------------------------------------

  async function loadSettings() {
    try {
      const data = await apiFetch("/api/settings");
      const tg = data.telegram_status || {};
      const badge = el("tgStatusBadge");

      if (tg.enabled && tg.running) {
        badge.className = "badge badge-emerald";
        badge.innerHTML = `<span class="badge-dot" aria-hidden="true"></span><span>Running (${tg.allowed_user_count || 0} allowed)</span>`;
        setStatusIndicator("sidebarTelegramStatus", "emerald", `Telegram: running (${tg.allowed_user_count || 0})`);
      } else if (tg.enabled && !tg.configured) {
        badge.className = "badge badge-amber";
        badge.innerHTML = `<span class="badge-dot" aria-hidden="true"></span><span>Missing token/IDs</span>`;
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
        ? "Saved — leave blank to keep existing token"
        : "Paste token from @BotFather";
      el("tgTokenHint").textContent = data.telegram_bot_token_configured
        ? "Status: token is configured (hidden for security)."
        : "Status: no token configured yet.";
      el("setTgAllowed").value = data.telegram_allowed_user_ids || "";
      el("setSchedEnabled").checked = Boolean(data.scheduler_enabled);
      el("setTimezone").value = data.timezone || "America/Sao_Paulo";

      const providerFields = [
        ["setOpenrouterKey", "hintOpenrouterKey", data.openrouter_api_key_configured, "sk-or-..."],
        ["setOpenaiKey", "hintOpenaiKey", data.openai_api_key_configured, "sk-..."],
        ["setGoogleKey", "hintGoogleKey", data.google_api_key_configured, "AIza..."],
        ["setAnthropicKey", "hintAnthropicKey", data.anthropic_api_key_configured, "sk-ant-..."],
      ];
      providerFields.forEach(([inputId, hintId, isSet, defaultPlaceholder]) => {
        el(inputId).value = "";
        el(inputId).placeholder = isSet
          ? "Saved — leave blank to keep existing key"
          : defaultPlaceholder;
        el(hintId).textContent = isSet
          ? "Status: configured (hidden for security)."
          : "Status: not configured.";
      });
      el("setOllamaUrl").value = data.ollama_base_url || "http://localhost:11434";
    } catch (err) {
      toast(`Failed to load settings: ${err.message}`, "error");
    }
  }

  // ---------------------------------------------------------------------------
  // Quick Triggers
  // ---------------------------------------------------------------------------

  async function triggerTask(task, btn, defaultLabel) {
    const labelSpan = btn ? btn.querySelector(".trigger-label") : null;
    if (btn) btn.disabled = true;
    if (labelSpan) labelSpan.textContent = "Running…";

    try {
      const result = await apiFetch(`/api/trigger/${encodeURIComponent(task)}`, {
        method: "POST",
      });
      const isPaused = result.status === "waiting_approval";
      toast(
        isPaused
          ? `Triggered ${task} — waiting for your approval.`
          : `Triggered ${task} (${result.status}).`,
        "success"
      );
      await Promise.all([loadRuns(false), selectRun(result.thread_id, false), loadMockState()]);
      navigateTo(isPaused ? "approvals" : "runs");
    } catch (err) {
      toast(`Trigger ${task} failed: ${err.message}`, "error");
    } finally {
      if (btn) btn.disabled = false;
      if (labelSpan) labelSpan.textContent = defaultLabel;
    }
  }

  // ---------------------------------------------------------------------------
  // Event Wiring
  // ---------------------------------------------------------------------------

  function bindEvents() {
    // Theme controls
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.addEventListener("click", toggleQuickTheme);
    });
    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.addEventListener("click", () => setThemeChoice(btn.dataset.themeChoice));
    });

    // Mobile drawer
    el("btnMobileMenu").addEventListener("click", () => {
      const isOpen = el("sidebar").classList.contains("open");
      setSidebarOpen(!isOpen);
    });
    el("btnCloseSidebar").addEventListener("click", () => setSidebarOpen(false));
    el("sidebarBackdrop").addEventListener("click", () => setSidebarOpen(false));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && el("sidebar").classList.contains("open")) {
        setSidebarOpen(false);
      }
    });

    // Nav links
    document.querySelectorAll("[data-nav]").forEach((link) => {
      link.addEventListener("click", (e) => {
        e.preventDefault();
        navigateTo(link.dataset.nav);
      });
    });

    // Quick triggers
    el("btnTriggerEmail").addEventListener("click", (e) =>
      triggerTask("email_jobs", e.currentTarget, "Check Emails & Jobs")
    );
    el("btnTriggerJira").addEventListener("click", (e) =>
      triggerTask("jira_hours", e.currentTarget, "Fill Jira Hours")
    );

    // Chat form
    el("chatForm").addEventListener("submit", (e) => {
      e.preventDefault();
      const input = el("chatInput");
      const val = input.value;
      input.value = "";
      handleSendChat(val);
    });
    el("chatInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        const val = el("chatInput").value;
        if (val.trim()) {
          el("chatInput").value = "";
          handleSendChat(val);
        }
      }
    });
    el("btnNewThread").addEventListener("click", () => {
      setActiveThread(null);
      state.chatMessages = [];
      renderChat();
      toast("Started a new chat thread.");
    });

    // Refresh buttons
    el("btnRefreshApprovals").addEventListener("click", () => loadRuns(true));
    el("btnRefreshRuns").addEventListener("click", () => loadRuns(true));
    el("btnRefreshModelsMock").addEventListener("click", () =>
      Promise.all([loadModelsAndScheduler(), loadMockState()])
    );
    el("btnReloadSettings").addEventListener("click", loadSettings);

    // Run filter pills
    document.querySelectorAll("[data-run-filter]").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.runFilter = pill.dataset.runFilter;
        document.querySelectorAll("[data-run-filter]").forEach((p) => {
          p.classList.toggle("active", p.dataset.runFilter === state.runFilter);
        });
        renderRunsList();
      });
    });

    // Reset mock data (with confirmation)
    el("btnResetMock").addEventListener("click", async (e) => {
      if (!window.confirm("Reset mock emails, jobs, Jira issues, and action log to initial seed data?")) {
        return;
      }
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        await apiFetch("/api/mock-state/reset", { method: "POST" });
        toast("Mock data reset to initial seed state.", "success");
        await loadMockState();
      } catch (err) {
        toast(`Reset failed: ${err.message}`, "error");
      } finally {
        btn.disabled = false;
      }
    });

    // Settings form (write-only Telegram & LLM provider secret handling)
    el("settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = el("btnSaveSettings");
      btn.disabled = true;
      try {
        const payload = {
          telegram_enabled: el("setTgEnabled").checked,
          telegram_allowed_user_ids: el("setTgAllowed").value.trim(),
          scheduler_enabled: el("setSchedEnabled").checked,
          timezone: el("setTimezone").value.trim() || "America/Sao_Paulo",
          ollama_base_url: el("setOllamaUrl").value.trim() || "http://localhost:11434",
        };
        const secretInputs = [
          ["setTgToken", "telegram_bot_token"],
          ["setOpenrouterKey", "openrouter_api_key"],
          ["setOpenaiKey", "openai_api_key"],
          ["setGoogleKey", "google_api_key"],
          ["setAnthropicKey", "anthropic_api_key"],
        ];
        secretInputs.forEach(([inputId, key]) => {
          const val = el(inputId).value.trim();
          if (val) payload[key] = val;
        });

        await apiFetch("/api/settings", {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        toast("Settings saved & applied.", "success");
        await Promise.all([loadSettings(), loadModelsAndScheduler()]);
      } catch (err) {
        toast(`Failed to save settings: ${err.message}`, "error");
      } finally {
        btn.disabled = false;
      }
    });

    el("btnSaveModels").addEventListener("click", async () => {
      const btn = el("btnSaveModels");
      btn.disabled = true;
      try {
        const models = {};
        document.querySelectorAll("tr[data-model-row]").forEach((tr) => {
          const role = tr.dataset.role;
          const maxRaw = tr.querySelector(".model-max-tokens").value.trim();
          models[role] = {
            provider: tr.querySelector(".model-provider").value.trim(),
            model: tr.querySelector(".model-name").value.trim(),
            temperature: parseFloat(tr.querySelector(".model-temp").value) || 0,
            max_tokens: maxRaw ? parseInt(maxRaw, 10) : null,
          };
        });
        await apiFetch("/api/models", {
          method: "PUT",
          body: JSON.stringify({ models }),
        });
        toast("Model routing saved.", "success");
        await loadModelsAndScheduler();
      } catch (err) {
        toast(`Failed to save model routing: ${err.message}`, "error");
      } finally {
        btn.disabled = false;
      }
    });

    el("btnResetModels").addEventListener("click", async () => {
      if (!window.confirm("Reset all role model overrides back to config/models.yaml?")) {
        return;
      }
      const btn = el("btnResetModels");
      btn.disabled = true;
      try {
        await apiFetch("/api/models/reset", { method: "POST" });
        toast("Model routing reset to config/models.yaml.", "success");
        await loadModelsAndScheduler();
      } catch (err) {
        toast(`Failed to reset model routing: ${err.message}`, "error");
      } finally {
        btn.disabled = false;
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
      if (!clearBtn) return;
      const secretKey = clearBtn.dataset.clearSecret;
      try {
        await apiFetch("/api/settings", {
          method: "PUT",
          body: JSON.stringify({ [`clear_${secretKey}`]: true }),
        });
        toast(`${secretKey} cleared.`, "success");
        await Promise.all([loadSettings(), loadModelsAndScheduler()]);
      } catch (err) {
        toast(`Failed to clear ${secretKey}: ${err.message}`, "error");
      }
    });

    // Delegated clicks for dynamically rendered elements
    document.body.addEventListener("click", (e) => {
      const promptCard = e.target.closest("[data-prompt]");
      if (promptCard) {
        const input = el("chatInput");
        input.value = promptCard.dataset.prompt;
        input.focus();
        return;
      }

      const goApprovals = e.target.closest("[data-go-approvals]");
      if (goApprovals) {
        navigateTo("approvals");
        return;
      }

      const quickTrigger = e.target.closest("[data-quick-trigger]");
      if (quickTrigger) {
        const task = quickTrigger.dataset.quickTrigger;
        const sidebarBtn = task === "email_jobs" ? el("btnTriggerEmail") : el("btnTriggerJira");
        const label = task === "email_jobs" ? "Check Emails & Jobs" : "Fill Jira Hours";
        triggerTask(task, sidebarBtn, label);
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
          const kind = node.dataset.itemKind;
          const item = { id: node.dataset.itemId, approved };
          if (kind === "email_reply") {
            item.body = text;
          } else {
            item.cover_note = text;
          }
          return item;
        });
        const anyApproved = items.some((i) => i.approved);
        resumeRun(ejBtn.dataset.submitEj, { approved: anyApproved, items }, ejBtn);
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
        if (entries.length === 0) {
          resumeRun(jiraBtn.dataset.submitJira, { approved: false }, jiraBtn);
          return;
        }
        resumeRun(jiraBtn.dataset.submitJira, { approved: true, entries }, jiraBtn);
        return;
      }

      const genBtn = e.target.closest("[data-submit-generic]");
      if (genBtn) {
        const card = genBtn.closest("[data-generic-card]");
        const raw = card.querySelector(".generic-decision").value;
        try {
          const parsed = JSON.parse(raw);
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
  Promise.all([loadModelsAndScheduler(), loadRuns(false), loadMockState(), loadSettings()]);
})();
