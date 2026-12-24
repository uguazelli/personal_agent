# Spec 004: Workspace UI Redesign & Light/Dark Theme Switcher

- **Status:** `implemented`
- **Date:** 2026-12-24
- **Skill Impact:** `update skills/LangGraph-init/SKILL.md (v1.5.0 — modular zero-build static/ layout and modern light-dark() theming convention)`

## 1. Context & Problem
The current Personal Agent dashboard lives in a single 1,739-line `personal_agent/api/static/index.html` file with a dark-only visual style. As workflows grew (Chat, HITL Approvals, Runs & Trace, Models & Mock Data, Telegram & Scheduler Settings), the monolith became harder to read, maintain, and navigate calmly across desktop and mobile viewports.

## 2. Goals
- Redesign the dashboard into a calm, high-craft **workspace app shell** (inspired by Linear and Vercel) with clear visual hierarchy across five focused views: **Chat**, **Approvals**, **Runs & Trace**, **Models & Mock Data**, and **Settings**.
- Add a modern **Light / Dark / System** theme system powered by standard CSS `color-scheme`, `light-dark()`, and an inline FOUC-prevention script — defaulting to OS preference with zero build steps.
- Split the monolithic HTML file into clean, maintainable zero-build static assets (`index.html`, `styles.css`, `app.js`) served directly by FastAPI `StaticFiles` at `/static`.
- Preserve 100% of existing `/api/*` contracts, HITL approval/editing flows, and write-only secret handling.

## 3. Non-Goals
- No Node.js, Vite, Tailwind, React, or frontend build pipeline.
- No changes to LangGraph graphs, state schemas, checkpointer, scheduler, Telegram bot, or `/api/*` backend contracts.
- No external CDN dependencies required for styling or icons.

## 4. Proposed Design

### FastAPI Static Mount (`personal_agent/api/app.py`)
- Mount `STATIC_DIR` at `/static` via `StaticFiles(directory=STATIC_DIR)` so `/static/styles.css` and `/static/app.js` load cleanly.
- Keep `GET /` returning `FileResponse(STATIC_DIR / "index.html", media_type="text/html")`.

### Modular Zero-Build Workspace UI (`personal_agent/api/static/`)
- **`index.html` (~240 lines):** Semantic app shell with `<meta name="color-scheme" content="light dark">`, inline anti-FOUC script reading `localStorage.getItem("color-scheme")`, accessible sidebar navigation (`<nav aria-label="Workspace navigation">` with `aria-current="page"` and inline 16px SVG icons), mobile slide-over toggle (`< 900px`), and five focused `<section class="view">` canvases:
  1. **Chat** — centered stream (`max-width: 760px`), starter prompt cards, sticky composer, inline jump links to trace and approvals.
  2. **Approvals** — dedicated HITL inbox with pending counter badge, editable Email/Job draft cards, editable Jira worklog table with live hour totals & warnings, generic JSON fallback, and empty state.
  3. **Runs & Trace** — master-detail split: filterable run list on the left, node-by-node execution timeline on the right (node name, model pill, timestamp, summary, collapsible interrupt JSON).
  4. **Models & Mock Data** — OpenRouter role routing table, API key status pills (`api_keys_configured` booleans only), APScheduler schedule, mock state stats, action log timeline, and collapsible JSON inspector.
  5. **Settings** — structured cards for **Appearance** (3-state System / Light / Dark segmented control showing what System currently resolves to), **Telegram Bot** (status badge, write-only token input + Clear button, allowed user IDs, enable toggle), and **Scheduler** (enable toggle, timezone, Save & Apply).
- **`styles.css`:** Neutral slate/zinc design tokens with a single refined indigo accent (`#4f46e5` light / `#6366f1` dark) declared once on `:root` via `light-dark(...)`, `@media (prefers-color-scheme: dark)` fallback, `@media (forced-colors: active)` safe borders, `:has(> head > meta[name="color-scheme"][content="dark"|"light"])` override rules, `accent-color` / `scrollbar-color` tuning, focus-visible rings, and responsive drawer styles.
- **`app.js`:**
  - **Theme controller:** 1-click quick Light/Dark toggle in sidebar footer + 3-state System/Light/Dark control in Settings; persists explicit override in `localStorage` (`"color-scheme"`), removes key when returning to System, syncs across tabs via `window` `storage` events, and tracks `matchMedia("(prefers-color-scheme: dark)")` changes.
  - **View router:** hash-based routing (`#chat`, `#approvals`, `#runs`, `#models`, `#settings`), updates `aria-current="page"`, closes mobile drawer on navigate.
  - **API & state layer:** preserves all existing chat, approval/edit/reject, trace inspection, model routing, mock state reset, and write-only settings flows.

### Color Token Baseline
| Token | Light | Dark |
| :--- | :--- | :--- |
| `--bg` | `#fafafa` | `#09090b` |
| `--surface` | `#ffffff` | `#111114` |
| `--surface-subtle` | `#f4f4f5` | `#18181b` |
| `--border` / `--border-strong` | `#e4e4e7` / `#d4d4d8` | `#27272a` / `#3f3f46` |
| `--text` / `--text-muted` | `#09090b` / `#52525b` | `#fafafa` / `#a1a1aa` |
| `--accent` / `--accent-hover` | `#4f46e5` / `#4338ca` | `#6366f1` / `#818cf8` |

### Tests (`tests/test_api.py`)
- Verify `GET /` serves the new app shell HTML.
- Verify `GET /static/styles.css` and `GET /static/app.js` return HTTP 200 with expected content types.

## 5. Acceptance Criteria
- [x] `personal_agent/api/static/` contains modular zero-build `index.html`, `styles.css`, and `app.js` served via FastAPI `/static` mount.
- [x] All 5 views (`Chat`, `Approvals`, `Runs & Trace`, `Models & Mock Data`, `Settings`) render cleanly with zero console errors and zero failed network requests.
- [x] Theme defaults to OS preference with no FOUC on reload; sidebar quick toggle and Settings 3-state **System / Light / Dark** control work and sync across tabs.
- [x] Semantic status badges maintain ≥ 4.5:1 contrast with icon + label in both Light and Dark themes; `@media (forced-colors: active)` keeps safe borders.
- [x] Quick triggers, partial/edited Email & Job approvals, editable Jira worklog approvals, generic fallback, reset mock data, and write-only Settings continue to work end-to-end.
- [x] Automated tests and lint pass inside Docker (`ruff check`, `pytest -v`) with zero local Python artifacts on the host.
- [x] Light and Dark themes verified in a real browser across all 5 views (including desktop close-button hiding and centered narrow view cards).

## 6. Verification Results
- `docker compose run --rm app ruff check personal_agent tests` → `All checks passed!` (exit 0)
- `docker compose run --rm app pytest -v` → `32 passed in 3.31s` (zero warnings, exit 0)
- `node --check personal_agent/api/static/app.js` → `JS_SYNTAX_OK`
- External URL scan on `personal_agent/api/static/` → `NO_EXTERNAL_URLS`
- Live HTTP checks → `GET /` (200, HTML), `GET /static/styles.css` (200, CSS), `GET /static/app.js` (200, JS), `GET /api/settings` (200, booleans only, zero secrets leaked)
- Real-browser visual inspection (`http://127.0.0.1:8000`, `1280x800` + narrow viewport) → 0 console errors, 14/14 HTTP 200, Dark/Light/System toggle & reload persistence verified, both CSS polish fixes verified (`Close navigation menu` hidden on desktop, `LangGraph Workspace` single-line, `#settings` and `#approvals` cards symmetrically centered)
- Host workspace check → zero `.venv`, `.pytest_cache`, `.ruff_cache`, `data/`, or `__pycache__`

## 7. Skill Evolution Checklist
- [x] Reviewed whether this change alters the reusable standard in `skills/LangGraph-init/SKILL.md` (yes — modular `api/static/` and modern `light-dark()` theming convention)
- [x] Updated `AGENTS.md` repository map for `api/static/` (`index.html`, `styles.css`, `app.js`)
