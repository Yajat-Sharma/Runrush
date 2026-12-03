# RunRush — Full Product, Codebase & UX Audit

**Date:** 2026-12-03
**Scope:** Full read-only inspection of the RunRush Flask application — architecture, features, UI/UX, mobile responsiveness, backend, database, security, performance, tests, and product opportunities.
**Method:** Direct code reading (app.py, services/, models/, templates/, static/, migrations/, tests/, CI workflows) plus targeted verification of the highest-severity findings. No files were modified, no migrations were run, no destructive commands were executed, no packages were installed.

A note on confidence: every finding below is labeled **Confirmed** (verified by reading the exact code path, in most cases myself directly against current `app.py`/service files) or **Potential/Unverified** (plausible from the code but not independently exercised at runtime — e.g. rendered-layout overflow, numeric contrast ratios). Findings sourced only from the project's own archived audits (`docs/archive/`) are marked **Per prior audit, re-verified** or **Per prior audit, not re-checked**.

---

## 1. Executive Summary

RunRush is a substantial, actively-developed solo/small-team Flask application — a single 9,920-line `app.py` with ~139 routes, a reasonably well-factored `services/` layer, a 353-line normalized Postgres/SQLite-compatible schema extended by 21 sequential migrations, and a feature-rich vanilla-JS/Jinja frontend (an 11,472-line `templates/index.html` plus large JS modules like `live_run_tracker.js` at 3,897 lines). It has 67 Python test files and solid CI (pytest on every PR, plus Bandit/pip-audit/Gitleaks security scanning weekly and on every push).

The engineering is more careful in places than a typical side project — bcrypt PIN hashing, `secrets`-based tokens, constant-time HMAC comparison for cron auth, image re-encoding on upload, parameterized SQL throughout the sampled code, and a genuinely good incremental-migration discipline. But the audit also found **two unauthenticated, unconditional endpoints that are each, on their own, a critical production security hole**: a `/testlogin` route that logs any visitor in as a specific real user, and an `/api/admin/clean-spam` route that lets anyone delete named user accounts and their run history with a single unauthenticated GET request. Both appear to be debug/cleanup scaffolding that was never removed or gated, and at least one (`/testlogin`) was already flagged in a prior internal audit and is **still present, unfixed**.

Beyond those two issues, the codebase's biggest structural risk is scale: a single 11,472-line template and a single 9,920-line route file are approaching the point where they actively work against the "premium, polished" product goal stated in the brief — not because the code is wrong, but because consistency (visual, behavioral, architectural) gets harder to maintain by hand at this size. The feature set itself is broad and mostly real: of ~25 claimed features, the audit found all but the dead `blueprints/` scaffolding genuinely implemented, with only a few (Strava CSV import, offline-sync conflict handling, Trail Story backend coverage) thinly tested.

**Bottom line:** RunRush is not a prototype — it's a real, fairly mature product with real users, real security hygiene in most places, and two must-fix-immediately holes. The roadmap below treats the P0 security fixes as a today-not-this-sprint item, separate from everything else.

---

## 2. Current Architecture

**Stack:** Flask (monolithic `app.py`, no blueprints registered — see §13), Jinja2 server-rendered templates, vanilla JavaScript (no frontend framework/bundler), SQLite for local dev / PostgreSQL for production via a hand-rolled compatibility shim in [db.py](db.py), Gunicorn for serving, Flask-Limiter for rate limiting, Flask-WTF for CSRF, Authlib for Google OAuth, bcrypt for password/PIN hashing, APScheduler-style cron-secret-protected endpoints for scheduled jobs (streaks, monthly summaries).

**Request flow:** The frontend is a hybrid — most pages are server-rendered Jinja (`/`, `/landing`, `/login`, `/settings`, etc.), with heavy client-side JS (`static/js/*.js`) calling a large family of `/api/*` JSON endpoints for anything interactive: live GPS tracking, challenges, goals, offline sync, voice logging, screenshot/AI import, push notifications, Rumi chat. Auth is a classic server-side session cookie (`session['user_id']`), not token-based; `utils/decorators.py` provides `login_required`/`admin_required`/`moderator_required`, which are applied consistently in the sampled routes.

**Database layer:** [db.py](db.py) is a custom abstraction so the same `?`-placeholder SQL runs against both SQLite (dev) and PostgreSQL (prod) — rewriting placeholders and using `RealDictCursor` for Postgres. The production pool is a `SimpleConnectionPool(1, 20, ...)` (see §7). `schema.sql` is a point-in-time snapshot; the authoritative schema is the cumulative result of `migrations/001`…`018` (21 files including rollbacks) — there is no migration-tracking table, so a fresh `schema.sql`-built DB and a long-lived migrated production DB are not guaranteed to be identical (**Confirmed** by diffing; not verified against a live deployment).

**PWA layer:** `static/manifest.json` + `static/sw.js` (service worker) + `static/js/offline-storage.js` + `static/js/sync-engine.js` implement installability and an offline-run-logging-then-sync flow (detail in §4/§9).

**Config & secrets:** [config.py](config.py) reads all secrets from environment variables (`SECRET_KEY`, `CRON_SECRET`, `CARTO_API_KEY`, `RESEND_API_KEY`, etc. — see `.env.example`), and the app refuses to boot in production with the dev-default `SECRET_KEY` ([config.py:84-91](config.py#L84)). No hardcoded secret *values* were found anywhere in the sampled code.

---

## 3. Existing Features and Their Health

Status legend: ✅ Implemented · 🟡 Partial/thin coverage · 🔴 Broken · ⚪ Missing/dead

| Feature | Status | Evidence | Notes |
|---|---|---|---|
| Registration / PIN auth | ✅ | `services/auth_service.py`, `tests/test_auth.py` | bcrypt-hashed PIN despite column name `pin` |
| Google OAuth login | ✅ | `tests/test_google_auth.py`, Authlib wiring in `app.py` | — |
| **`/testlogin` debug backdoor** | 🔴 **Critical** | [app.py:1834-1841](app.py#L1834) | See §8 F-1 |
| **`/api/admin/clean-spam`** | 🔴 **Critical** | [app.py:1813-1831](app.py#L1813) | See §8 F-2 |
| Manual run logging | ✅ | `/add` route, `tests/test_api_runs.py` | — |
| Live GPS run tracking | ✅ | `static/js/live_run_tracker.js`, `tests/test_live_run_routes.py`, `test_live_run_splits.py`, `test_live_run_ble_heart_rate.py` | Timer intervals correctly paired with `clearInterval` — not a leak |
| Strava CSV import | ✅ (thin tests) | `parse_strava_csv` at `app.py:4220-4338` | 🟡 No dedicated test file found |
| Screenshot/AI run import | ✅ | `/api/parse-screenshot`, `tests/test_screenshot_import.py` | Degrades silently (log-only) if `GEMINI_API_KEY` unset |
| Voice quick log | ✅ | `/api/voice-quick-log`, `tests/test_voice_quick_log.py`, `test_voice_coach.py` | — |
| Run history, distance/pace calc | ✅ | `services/run_service.py`, `tests/test_insights.py`, `test_run_card_insights.py` | — |
| Personal bests / stats | ✅ | `tests/test_user_stats_sync.py`, `test_public_profile_stats.py` | — |
| Goals & progress tracking | ✅ | `services/goal_service.py`, `tests/test_goals.py`, `test_weekly_goal.py`, `test_monthly_goals.py` | — |
| Achievements / badges / levels | ✅ | `services/badge_service.py`, `services/level_service.py`, `tests/test_levels.py` | — |
| Leaderboards | ✅ | `tests/test_leaderboard_qualification.py` | Query uses a correlated subquery, not a loop — no N+1 found here |
| Following / followers | 🟡 | referenced in `test_levels.py`, `test_public_profile.py`, `test_social_feed.py` | No standalone follow/unfollow test file — coverage is incidental |
| Likes / community feed | ✅ | `services/social_service.py`, `tests/test_social_feed.py` | One unescaped-innerHTML risk, see §8 F-5 |
| Safety beacons | ✅ (auth gap) | 7 routes `app.py:9765-9878`, `tests/test_safety_beacon.py` | 🔴 See §8 F-3 |
| Challenges (solo/friendly/group) | ✅ heavily tested | 11 dedicated test files, incl. 2 concurrency-specific files | Most-tested feature area; concurrency tests suggest past race-condition bugs that were fixed |
| Monthly reports | ✅ | `services/monthly_report_service.py` + 5 related test files | — |
| AI running plan | ✅ | `tests/test_ai_running_plan.py`, `services/training_load.py` | — |
| Rumi chat assistant | ✅ | `services/rumi_service.py`, `tests/test_rumi.py` | — |
| Push notifications | ✅ | `services/push_service.py`, `tests/test_push_notifications.py`, `test_notifications.py` | — |
| PWA install / offline sync | ✅ (gaps) | `static/sw.js`, `offline-storage.js`, `sync-engine.js` | 🟡 No retry backoff; no JS unit tests at all |
| Share Trail Story | ✅ frontend-only | `live_run_tracker.js:2880,3591` (`openRunTrailStory`, `downloadTrailStoryPng`) | 🟡 Zero backend/pytest coverage — purely client-side canvas rendering |
| Admin panel | ✅ | `templates/admin.html`, `tests/test_admin_enhancements.py` | — |
| Dead `blueprints/` package | ⚪ | directory exists only as `__pycache__` (no `.py` source tracked in git), zero `register_blueprint` calls | Confirmed dead, see §13 |

**Summary:** of the ~25 claimed features, essentially all are genuinely implemented (not vaporware) — the product is honestly represented. The real problems are two unauthenticated routes (critical, unrelated to any "claimed feature" — they're leftover debug tooling) and uneven test depth on a handful of features (Strava import, offline sync, Trail Story, follow/unfollow).

---

## 4. UI/UX Audit

*(Static code reading only — no rendered-browser verification was performed in this pass; render-dependent claims are marked Potential.)*

- **Design-system fragmentation (Medium, Confirmed).** [static/css/design-system/tokens.css:231-252](static/css/design-system/tokens.css#L231) explicitly carries a block of "LEGACY ALIASES" mapping old names (`--primary`, `--bg-dark`, `--premium-bg`) onto new tokens, specifically so `admin.html`/`settings.html`/`index.html` don't need rewriting. That's a reasonable migration strategy, but it means **four different naming conventions for the same colors currently coexist** (canonical tokens, settings' own names, admin's own names, index.html's "premium sidebar" names). A new contributor has no single correct name to reach for.
- **Duplicated theme source of truth (Medium, Confirmed).** `templates/index.html` (around line 135) carries its own `[data-theme="dark"] { --premium-bg: #07090C; ... }` block with hardcoded hex values instead of consuming `tokens.css` directly — two places that must be kept in sync by hand.
- **`settings.html` has 24 raw hex literals (Low/Medium, Confirmed)** outside the token system — same drift risk.
- **Reduced-motion support is a genuine positive (Confirmed).** `tokens.css:220-226` correctly zeroes animation durations under `prefers-reduced-motion: reduce` — worth keeping, and worth calling out since the brief asks for balance, not just criticism.
- **Loading/error/empty states are inconsistent (Medium, Confirmed in the sampled files).** Some flows (challenges) handle errors carefully; others interpolate raw error text into the DOM (see §8 F-5). A systematic empty/loading/error-state audit per screen was out of scope for static reading alone and should be done with a rendered pass.
- **Accessibility (Potential, partially Confirmed).** `index.html` has 68 `aria-label`/`role` attributes — present but sparse for an 11,472-line file; most interactive surfaces (modals, FABs, chart controls) were not individually verified for labels. Color contrast could not be numerically checked without rendering.
- **The 11,472-line monolithic `index.html` is itself a design-quality risk (High, Confirmed), not just a technical one.** Every feature's markup, modal definitions, and inline logic hooks live in one page. At this scale, keeping visual and interaction consistency "by eye" across the whole product — the brief's explicit ask — is very difficult; drift (like the hex-literal and token issues above) is a predictable consequence of this structure, not a one-off mistake.

**Recommendation for the next audit pass:** a rendered-browser pass (screenshots + DOM/console inspection at 360px/412px/768px/1280px, light and dark) is needed to turn the "Potential" items above into "Confirmed," and to catch anything only visible at runtime (horizontal overflow, actual contrast failures, broken chart rendering). This document deliberately does not claim those as confirmed since the task was read-only code inspection.

---

## 5. Mobile Responsiveness Audit

- Viewport meta tag is correct and modern: `viewport-fit=cover` present (`index.html:18`) — good baseline for notch/safe-area handling.
- `index.html` contains **43 occurrences** of fixed 3–4-digit pixel widths (`width:`/`min-width:` in `px`). Some are legitimate (modal `max-width`), but at this volume — in a single-template, 11k-line file — **some are probable horizontal-overflow risks on 360px-class devices** (Medium, Potential — needs a rendered check to confirm which specific rules are the actual offenders; the project's own `docs/screenshots/` directory shows prior before/after responsive-fix work at 360/412px, suggesting this is a known recurring problem area, not a one-off).
- No project-wide audit of touch-target sizing (44×44px minimum) was performed; this requires a rendered pass.
- `live_run_tracker.js` has a single unthrottled `resize` listener (line 3886) driving map invalidation — low risk on its own (one listener, not a hot path), but worth debouncing if map re-layout is expensive.

**Honest gap:** this section is the weakest-verified part of the audit because it genuinely requires a running browser at multiple breakpoints, which was intentionally not done in this inspection-only pass (no dev server was started; one Browser-pane tool pass was reserved for a future verification task if you want it run).

---

## 6. Backend Audit

- **Monolith scale (High, Confirmed).** `app.py` is 9,920 lines with ~139 routes and no blueprints registered, despite a `blueprints/` package existing (see §13 — it's dead code, not in use). All request handling, including large amounts of inline SQL, lives in one file. This isn't a correctness bug, but it is the single biggest contributor to future bug risk and onboarding cost.
- **Authorization spot-check (mostly good, one gap).** Run-ownership checks sampled at `app.py:2612, 2674, 2725, 2960, 4059` all correctly scope by `WHERE id=? AND user_id=?` — no IDOR found in that sample. The one confirmed gap is the safety-beacon endpoints (§8 F-3).
- **CSRF exemptions are mostly justified, one is not (Low/Medium, Confirmed).** 7 routes carry `@csrf.exempt` — cron endpoints (protected by HMAC shared secret), offline background-sync, and unauthenticated beacon pings are reasonable exemptions. `/api/monthly-goals` POST ([app.py:3711-3713](app.py#L3711)) requires a login session but is CSRF-exempt with no comment explaining why; mitigated by `SESSION_COOKIE_SAMESITE='Lax'`, but inconsistent with the rest of the authenticated API surface.
- **`/login` is rate-limited (Confirmed, resolving a question the sub-audits raised): `@limiter.limit("20 per hour")`** ([app.py:5954](app.py#L5954)). This is adequate brute-force mitigation.
- **File uploads are re-encoded via PIL** before storage (avatar, screenshot-import at `app.py:4461, 5021, 9202`), which strips embedded payloads/EXIF and prevents polyglot-file attacks — good practice. Upload size/type validation *before* the PIL decode step was not traced in this pass (**Potential** decompression-bomb risk, unverified).
- **DNS fallback oddity (Medium, Confirmed, fragility not a security hole).** [db.py:69-93](db.py#L69) contains a DNS-over-HTTPS fallback that falls back to a **hardcoded IP** (`3.141.122.14`) if Google/Cloudflare DoH both fail, on the production database connection path. This is brittle: if that IP ever stops being the right one, the failure mode is a silent connection to the wrong host rather than a clear DNS error. Worth replacing with a documented, reviewed resolver strategy or removing if it was a one-time workaround.
- **Timezone handling** (`utils/dates.py`) is UTC-consistent in the sampled code, and the most recent commit on `main` (`dc04d7d`) is itself a timezone-buffer fix to offline sync — indicating this is an active, recurring pain point rather than a one-off bug, consistent with timezone bugs being the kind of thing that resurfaces across an app with both live GPS tracking and offline queued writes.

---

## 7. Database Audit

- **Schema quality is good.** [schema.sql](schema.sql) is well-normalized, uses `ON DELETE CASCADE` consistently on foreign keys, and has real indexing: `idx_runs_user_date`, `idx_friends_follower/followed`, a partial index `idx_user_notifications_unread`, etc. ([schema.sql:324-353](schema.sql#L324)).
- **No single source of truth for the live schema (Medium, Confirmed).** `schema.sql` is a point-in-time snapshot; the real schema is the cumulative effect of 18 numbered migrations (21 files counting rollbacks/seeds) with **no migration-tracking table**. A fresh database built from `schema.sql` is not guaranteed to match a long-running production database that has had migrations applied incrementally. Recommend either generating `schema.sql` from the migration chain automatically, or adopting a migration-tracking table (e.g., `schema_migrations`) so drift is at least detectable.
- **`users.pin` stores a bcrypt hash**, not a raw PIN, despite the misleading column name — correct implementation, confusing naming.
- **Connection pool sizing (Medium, Confirmed).** [db.py:59](db.py#L59) sets `SimpleConnectionPool(1, 20, ...)` per process. Under Gunicorn with multiple worker processes (each importing `db.py` independently), the effective ceiling is `20 × worker_count`, which can exceed the connection limits of smaller hosted Postgres tiers (Neon/Render free/starter tiers commonly cap around 20-100 total). `gunicorn.conf.py` does not pin an explicit worker count, so this depends on `WEB_CONCURRENCY`/CPU count at deploy time — worth sizing deliberately rather than leaving implicit.
- **No N+1 pattern found** in the leaderboard or social-feed code sampled (`app.py:7683` uses a correlated subquery rather than a per-row loop). This was not exhaustively checked across every service.

---

## 8. Security Findings

Ordered by severity. Secret *values* are never shown — only variable/file names, per the brief's instruction.

### F-1 — `/testlogin` unauthenticated account takeover — **Critical**
**File:** [app.py:1834-1841](app.py#L1834)
```
@app.route('/testlogin')
def testlogin():
    session['user_id'] = 3
    session['username'] = 'Himanshu'
    ...
    return redirect(url_for('index'))
```
No decorator, no `app.debug` guard, no environment check. **Any unauthenticated visitor who requests `GET /testlogin` is logged in as user id 3** on whatever deployment this route is reachable on — including production, since nothing in the route or its registration gates it behind debug/testing mode.
**Why it matters:** full account takeover of a specific real user (id 3), with zero authentication required. This is as severe as a security finding gets.
**Status:** this exact issue was flagged in a prior internal audit (`docs/archive/`, dated 2026-09-22 per that document) and **is still present, unfixed**, in current `app.py`.
**Fix:** delete the route entirely. If it's needed for local dev/test convenience, gate it explicitly: `if not app.debug: abort(404)` and add a CI check (or a unit test) that fails the build if the route is reachable with `TESTING`/`DEBUG` unset.
**Complexity:** trivial (delete 8 lines), but do it immediately — this is not a "next sprint" item.

### F-2 — `/api/admin/clean-spam` unauthenticated destructive endpoint — **Critical**
**File:** [app.py:1813-1831](app.py#L1813)
```
@app.route('/api/admin/clean-spam')
def clean_spam():
    conn = get_db()
    spam_users = ['asdfgvbnm', 'Mihikaaaaa', 'Mike', ...]
    for u in spam_users:
        ... conn.execute('DELETE FROM runs WHERE user_id = ?', (uid,))
        ... conn.execute('DELETE FROM users WHERE id = ?', (uid,))
```
No `login_required`, no `admin_required`, not even a POST-only restriction — a plain `GET` with no body or auth header permanently deletes the listed users and all of their runs. The only thing standing between anyone on the internet and running this is that it's unlinked — i.e., security by obscurity.
**Why it matters:** this is a live, unauthenticated, irreversible data-deletion endpoint. Even though the current user list is hardcoded (so its *current* blast radius is 6 named accounts), anyone who finds the URL (search engines, browser history, a leaked link, a casual `curl` of common admin-sounding paths) can trigger it, and the pattern itself — ungated destructive admin tooling left in the main route file — is a template for worse mistakes later (e.g., someone copy-pastes this pattern for a route with a less narrow blast radius).
**Fix:** delete the route (it looks like one-off cleanup tooling), or at minimum wrap it in `@admin_required` and change it to `POST` with CSRF protection. If recurring spam cleanup is genuinely needed, build it as an authenticated admin-panel action, not a bare GET route.
**Complexity:** trivial.

### F-3 — Safety-beacon ping/finish/cancel authorization bypass for unauthenticated callers — **High**
**Files:** [services/safety_beacon_service.py:237](services/safety_beacon_service.py#L237), [app.py:9796-9834](app.py#L9796)
The ownership check in `record_beacon_ping`/`finish_beacon`/`cancel_beacon` is:
```
if user_id is not None and row["user_id"] != user_id:
    raise PermissionError(...)
```
The routes compute `user = get_current_user() if require_login() else None`, so an **unauthenticated caller passes `user_id=None`**, and the ownership check is skipped entirely (the `and` short-circuits). Anyone who has — or guesses/replays — a beacon's share token (designed to be shareable, e.g. pasted into a text message, so it may appear in browser history, link previews, or referrer headers) can POST fabricated GPS pings, or prematurely finish/cancel, someone else's **live personal-safety beacon**, with no rate limiting on either route.
**Why it matters:** this is explicitly a personal-safety feature (the brief lists "safety beacons" as a feature to audit). Spoofed telemetry or a maliciously "finished" beacon directly undermines the safety guarantee the feature exists to provide.
**Fix:** either require the token owner's own session for all mutating beacon actions (dropping anonymous ping support), or — if anonymous companion-viewer pings are an intentional design (e.g. a trusted contact pinging on the runner's behalf) — require a second, separate companion secret rather than relying on the token alone, and add rate limiting (`@limiter.limit`) to both routes regardless.
**Complexity:** small (tighten one conditional + add limiter decorator), but needs a product decision about whether anonymous pinging is intentional.

### F-4 — `blueprints/` dead code left in the repository — **Medium (confusion/maintenance risk, not directly exploitable)**
Only compiled `__pycache__` files exist for `blueprints/auth.py`, `blueprints/dashboard.py`, `blueprints/runs.py`, `blueprints/social.py`, `blueprints/admin.py`, and `blueprints/api/v1/{runs,sync,users}.py` — no `.py` source is tracked in git, and `grep register_blueprint app.py` returns zero hits. This matches a finding already present in the project's own archived audit. **Confirmed unchanged.** A future contributor could waste real time editing code in `blueprints/` believing it's live.
**Fix:** delete the stale `__pycache__` directories (and the `blueprints/` folder itself if genuinely unused) or finish the blueprint migration if it was in progress.

### F-5 — Unescaped error/user-content interpolation into `innerHTML` — **Medium-High (frontend), contingent on backend input validation**
**Files:** `static/js/challenges.js:2022, 886, 1584`
`challenges.js:2022` writes `opp.display_name || opp.username` directly into `innerHTML` with no escaping; two error-display call sites (`:886`, `:1584`) interpolate `err.message` raw into `innerHTML`. Across `static/js/*`, roughly 123 total `innerHTML`/`insertAdjacentHTML` call sites exist; only this handful were individually confirmed as risky in this pass.
**Why it matters:** if a username/display name or a server error message can ever contain `<`/`>` characters (i.e., if backend validation doesn't already strip them — this needs to be checked against whatever validates `display_name`/`username` at registration/profile-edit time), this is a stored or reflected XSS vector.
**Fix:** use `textContent` or an escaping helper for any value that isn't already known-safe HTML; audit the remaining ~120 `innerHTML` sites opportunistically as files are touched.
**Complexity:** small per-site; a full sweep of 123 sites is a half-day task.

### Lower-severity / positive findings
- No SQL injection found in the sampled f-string-built queries (`app.py:7256, 7344, 7414-7428, 7551, 7677, 7841, 8709`) — all interpolate only placeholder characters or fixed clause literals; actual values always go through parameterized `execute(sql, params)`.
- `sanitize_notes` runs run notes through `bleach.clean` with zero allowed tags ([utils/validators.py:178](utils/validators.py#L178)) — correct.
- The three `|safe` uses in `templates/index.html:5773-5780` are all `|tojson|safe`, the standard safe pattern for embedding JSON into a `<script>` tag — not a raw-HTML injection risk.
- CRON endpoints use `hmac.compare_digest` for shared-secret comparison ([app.py:6912](app.py#L6912)) — correct, constant-time.
- PIN-reset codes (`secrets.randbelow` + bcrypt storage, `services/pin_recovery_service.py:117-121`) and beacon tokens (`secrets.token_urlsafe(18)`, `services/safety_beacon_service.py:183`) are both cryptographically sound.
- `/login` is rate-limited at 20/hour ([app.py:5954](app.py#L5954)) — adequate.
- Production boot refuses the dev-default `SECRET_KEY` ([config.py:84-91](config.py#L84)) — good.

---

## 9. Performance Findings

- **Connection pool ceiling** (`db.py:59`, `SimpleConnectionPool(1,20,...)` × Gunicorn worker count) — see §7. Worth deliberately sizing `WEB_CONCURRENCY`/pool max together rather than leaving the interaction implicit.
- **No exponential backoff in offline sync (Medium, Confirmed).** `static/js/sync-engine.js` retries failed syncs only on manual "tap to retry" (`sync-engine.js:76`), with a fixed 200ms inter-run delay regardless of server load or failure reason. Fine at low volume; will not degrade gracefully for users with many queued offline runs on a flaky connection.
- **Service worker background sync silently no-ops with no open client (Medium, Confirmed, but self-documented).** `sw.js:186-197`'s `sync` event handler only `postMessage`s open clients to trigger a sync — if the app isn't open, nothing happens. The code comment at `sw.js:183-185` already labels this a known future-enhancement gap, so it's a documented limitation rather than a hidden bug.
- **Monolithic template payload (High, Confirmed, perf-adjacent).** `templates/index.html` at 11,472 lines is parsed/rendered on every load of the main page — a real payload-size and maintainability cost even before counting partials.
- **Large single-file JS modules** (`live_run_tracker.js` 3,897 lines, `challenges.js` 2,792 lines, `running_plan.js` 1,280 lines) with no module splitting or bundler — not a runtime performance bug per se, but it means the browser downloads/parses the whole module even for users who never touch most of its code paths.
- Positive: `live_run_tracker.js`'s three `setInterval` call sites are correctly paired with matching `clearInterval` calls — initial grep-based suspicion of a timer leak did **not** hold up under closer reading; this is competently handled. One `simInterval` (likely a dev/GPS-simulation path, line ~2467) was not cross-checked for a matching clear — **Low, unverified**.

---

## 10. Bugs and Broken Functionality

| # | Severity | Location | Issue |
|---|---|---|---|
| 1 | Critical | [app.py:1834](app.py#L1834) | `/testlogin` unauthenticated login-as-user-3 — see §8 F-1 |
| 2 | Critical | [app.py:1813](app.py#L1813) | `/api/admin/clean-spam` unauthenticated destructive delete — see §8 F-2 |
| 3 | High | [services/safety_beacon_service.py:237](services/safety_beacon_service.py#L237) | Beacon ownership check skipped for anonymous callers — see §8 F-3 |
| 4 | Medium-High | `static/js/challenges.js:2022,886,1584` | Unescaped `innerHTML` interpolation — see §8 F-5 |
| 5 | Medium | [app.py:3711](app.py#L3711) | `/api/monthly-goals` CSRF-exempt without justification |
| 6 | Medium | [db.py:69-93](db.py#L69) | Hardcoded DNS fallback IP on the DB connection path |
| 7 | Low | `static/js/live_run_tracker.js` (~line 2467) | One `simInterval` not confirmed to have a matching `clearInterval` |

No other functional "broken feature" was confirmed; the dead `blueprints/` package (§8 F-4) is unused code, not a broken live feature.

---

## 11. Missing Features

Nothing in the brief's feature list was found entirely missing from the codebase — RunRush's claimed feature set is honestly represented. The closest things to "missing" are:
- **Offline-sync conflict resolution / retry backoff** — present but minimal (see §9).
- **Background sync while the app is fully closed** — explicitly not implemented (self-documented gap in `sw.js`).
- **A real admin "spam cleanup" UI** — the current implementation is the unauthenticated route in F-2; the *feature* (removing spam accounts) is reasonable, the *implementation* is the problem.

---

## 12. Product Innovation Opportunities

Separating genuinely useful ideas from feature bloat, as requested:

**Worth pursuing:**
- **Smarter dashboard recommendations** — the AI running-plan and training-load services already exist (`services/training_load.py`); surfacing a "based on your last 7 days, here's today's suggested effort" card on the dashboard would make existing backend intelligence visible, rather than requiring users to dig into a separate plan screen.
- **Richer Trail Story sharing** — it's currently client-side-only canvas rendering with zero backend involvement; adding a lightweight backend-rendered share-image endpoint would let shared trail stories work reliably across platforms (e.g., link unfurls in messaging apps) rather than depending on the recipient's browser.
- **Follow/follower-driven feed ranking** — likes/feed exist but follow-graph-aware ranking isn't confirmed; this is a natural, low-complexity next step given the social graph already exists.
- **Surfacing the AI import/voice-log degradation gracefully** — screenshot import currently silently logs (not user-facing-fails) when `GEMINI_API_KEY` is unset; turning this into a clear in-product "AI import temporarily unavailable" state would be both better UX and easier to debug in production.

**Likely bloat / lower priority:**
- Additional gamification layers beyond the existing badges/levels/leaderboards/challenges stack — the current system is already extensive; more layers risk complexity without clear retention payoff until the existing ones are proven out with usage data.
- New third-party import sources beyond Strava/screenshot/voice — each adds real maintenance surface (see Strava's own thin test coverage) for likely diminishing audience reach.

---

## 13. Technical Debt

1. **Monolithic `app.py` (9,920 lines, ~139 routes, no blueprints)** — High. The `blueprints/` package exists as dead `__pycache__`-only code, suggesting a blueprint migration was started and abandoned. Finishing that migration (or formally deleting the remnants) would meaningfully reduce future-bug risk.
2. **Monolithic `templates/index.html` (11,472 lines)** — High, as discussed in §4/§9.
3. **Design-token fragmentation** (§4) — Medium.
4. **No migration-tracking table** (§7) — Medium.
5. **Thin/absent test coverage** for Strava CSV import, offline-storage/sync-engine JS logic, and Trail Story backend behavior (§3) — Medium.
6. **`tests/js/` has only 2 files** and no evidence either is wired into CI (`.github/workflows/*.yml` shows only Python `pytest` execution) — Medium.

---

## 14. Recommended Improvements

Immediate (today, not this sprint):
- Remove or properly gate `/testlogin` and `/api/admin/clean-spam` (§8 F-1, F-2).
- Fix the safety-beacon authorization bypass (§8 F-3).

Near-term:
- Escape user-controlled values before `innerHTML` writes, starting with the confirmed sites in `challenges.js` (§8 F-5).
- Add a documented reason or remove the `@csrf.exempt` on `/api/monthly-goals`.
- Replace or remove the hardcoded DNS fallback IP in `db.py`.
- Decide the fate of `blueprints/` — finish the migration or delete it.
- Add test coverage for Strava CSV import and offline-sync/conflict logic.

Medium-term:
- Begin splitting `index.html` and `app.py` by feature area (even without a full blueprint rewrite, extracting the largest self-contained sections — e.g., challenges, live-run, admin — into separate templates/route modules would materially help maintainability).
- Consolidate the four color-token naming systems into one, removing the legacy-alias layer once templates are migrated.
- Add exponential backoff to `sync-engine.js`.

Longer-term / product:
- Dashboard AI recommendations surfaced from existing `training_load.py` data.
- Backend-rendered Trail Story share images.
- A rendered-browser follow-up pass (360/412/768/1280px, light/dark) to convert this audit's "Potential" UI/mobile findings into confirmed, actionable bugs.

---

## 15. Prioritized Development Roadmap

**P0 — Critical, fix immediately:**
- Remove/gate `/testlogin` (§8 F-1).
- Remove/gate `/api/admin/clean-spam` (§8 F-2).
- Fix safety-beacon anonymous-caller authorization bypass (§8 F-3).

**P1 — Important, next sprint:**
- Escape `innerHTML` interpolation sites in `challenges.js` and audit the remaining ~120 sites opportunistically.
- Justify or remove the `/api/monthly-goals` CSRF exemption.
- Replace the hardcoded DNS fallback IP in `db.py`.
- Resolve `blueprints/` dead code (finish migration or delete).
- Add tests for Strava CSV import and offline-sync logic.
- Size the Postgres connection pool deliberately against Gunicorn worker count.

**P2 — UX and product enhancements:**
- Run a rendered-browser mobile/accessibility pass (360/412/768/1280px, light/dark) to confirm and fix real overflow/contrast/touch-target issues.
- Consolidate design tokens; remove legacy color aliases once callers migrate.
- Add exponential backoff + better failure UX to offline sync.
- Clearer in-product messaging when AI import is unavailable.

**P3 — Long-term innovations:**
- Split `index.html`/`app.py` by feature area.
- Dashboard AI recommendations surfaced from training-load data.
- Backend-rendered Trail Story sharing.
- Follow-graph-aware feed ranking.

---

## Appendix: What could not be verified in this pass

- Rendered-browser layout behavior (horizontal overflow, numeric color contrast, touch-target sizing) — requires a live dev-server + browser pass, intentionally not performed here.
- Full coverage of all ~123 `innerHTML`/`insertAdjacentHTML` call sites across `static/js/*` — only a handful were individually confirmed.
- Whether `schema.sql` and the live production database (built via cumulative migrations) have actually diverged — confirmed as a *structural risk*, not confirmed as an *active* drift.
- Upload size/type validation ordering relative to PIL decode (potential decompression-bomb risk) — plausible, not traced end-to-end.
- Whether the `simInterval` in `live_run_tracker.js` (~line 2467) has a matching `clearInterval` elsewhere in the file.
- Several claims in `docs/archive/*.md` (prior internal audits) beyond the two independently re-confirmed in this pass (`/testlogin`, dead `blueprints/`) — treat other archived claims as historical hypotheses, not current-state fact, until re-checked.
