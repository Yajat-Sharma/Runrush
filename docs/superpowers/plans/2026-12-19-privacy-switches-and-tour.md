# Privacy switches and first-run tour: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a profile-wide Private switch, a per-run Public/Private switch in Log Run and the live-run save screen, and a spotlight tour after the 10 intro slides.

**Architecture:** The new column `users.profile_private` is read through one helper, which stays safe when the migration hasn't run yet. Every query that shows runs to *other* people adds "the owner's profile is public". The tour is one self-contained script plus a stylesheet, started from the last intro slide.

**Tech Stack:** Flask/Jinja, SQLite and Postgres via `db.py`, vanilla JS, strict CSP (nonces, `data-action`, no inline handlers).

**Spec:** `docs/superpowers/specs/2026-12-19-privacy-switches-and-tour-design.md`

## Global constraints

- **Visible to others** only when the profile is public AND the run is public. The owner always sees their own runs.
- **Defaults:** new profiles are public. New runs follow the profile: public if the profile is public, private if it's private.
- **Existing data:** runs keep their current `is_private` value. No data migration.
- **Before the migration:** the app must work when `users.profile_private` doesn't exist yet, treating every profile as public.
- **Static files:** every changed or added file under `static/` gets a new `v=` tag. Versioned files are cached for a year.
- **Copy:** labels are "Private profile", "Public run" / "Private run", and "Show me around". No ALL-CAPS button text.

## Review focus

1. **Missing column:** live Postgres before migration 020 is run. Feed, cheers, profile and add-run must all still work. *Test in Task 1.*
2. **Following a private runner:** a follower still sees none of their runs, cheers or "friend ran" notifications. *Task 1.*
3. **Cheer by run id:** cheering or listing likers of a run that belongs to a private profile must return 404 or 403, even when the run itself is public. *Task 1.*
4. **Clients that send no privacy field:** offline sync, screenshot import and old cached pages must get the profile-following default, not "always private". *Task 2.*
5. **Tour target missing:** for example, the bell is hidden on some layout. The tour skips that stop instead of breaking. *Task 3.*

---

### Task 1: Private profile switch and privacy rules

**Files:**
- Create: `migrations/020_add_profile_private.sql`
- Modify:
  - `app.py`: `init_db` (both engines), the new helper, `/settings/privacy`, `_notify_followers_of_run`, `api_public_profile`, `api_user_heatmap`, `public_profile`, `settings`
  - `services/social_service.py`: feed query, like check, likers check
  - `templates/settings.html`: switch in the Profile section
  - `templates/public_profile.html`: private notice
- Test: `tests/test_privacy_switches.py`

**Interfaces (produces):**
- `profile_privacy_supported() -> bool` in `db.py`: cached per process. Checks whether the column exists (`information_schema` on Postgres, `PRAGMA` on SQLite).
- `public_owner_sql(alias: str) -> str` in `db.py`: returns `" AND COALESCE({alias}.profile_private, 0) = 0"` when supported, else `""`.
- `is_profile_private(user_row) -> bool` in `db.py`: `False` when unsupported or the key is missing.
- `POST /settings/privacy`: JSON `{"profile_private": bool}` → `{"success": true, "profile_private": bool}`. CSRF-protected, login required.

- [ ] **Step 1: Write the failing tests** in `tests/test_privacy_switches.py`. They use the existing `client` fixture and follow `tests/test_social_feed.py` for creating users and runs.
  - `test_private_profile_hides_public_runs_from_feed`: B follows A; A posts a public run; A switches to a private profile; B's `/api/feed` does not include A's run, and A's own feed still does.
  - `test_private_profile_blocks_cheer_and_likers`: B's `POST /api/runs/<id>/like` returns 403 or 404, and `GET /api/runs/<id>/likers` returns 404.
  - `test_private_profile_no_follower_notification`: no `user_notifications` row for B after A logs a public run while private.
  - `test_private_profile_public_page`: `/api/user/A/public-profile` for B has `profile_private: true` and `run_count == 0`; `/api/user/A/heatmap` returns all-zero days. A viewing themselves gets real numbers.
  - `test_settings_privacy_toggle`: POST `true`, then `false`, round-trips, and `/settings` renders the `#privateProfileToggle` checkbox checked or unchecked.
  - `test_works_without_profile_private_column`: monkeypatch `db.profile_privacy_supported` to return `False`; the feed and `/add` still return 200 or 302.

- [ ] **Step 2: Run the tests and confirm they fail:** `python -m pytest tests/test_privacy_switches.py -q`. Expected: FAIL (route missing, column missing).

- [ ] **Step 3: Implement.**
  - **Migration:** `ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_private INTEGER DEFAULT 0;`.
  - **`init_db`:** add the column in the Postgres branch (`IF NOT EXISTS`) and the SQLite branch (`try`/`except`).
  - **Helpers:** add the three helpers to `db.py`.
  - **Feed:** append `public_owner_sql("u")` inside the `(... = 0 OR r.user_id = ?)` clause, so it reads `((COALESCE(r.is_private,1)=0 <owner public>) OR r.user_id = ?)`.
  - **Like and likers:** extend both checks by joining `users` with the same rule.
  - **`_notify_followers_of_run`:** return early when `is_profile_private(user)`.
  - **Public profile API and heatmap, for non-owners of a private profile:**
    - `api_public_profile` keeps `username`, `display_name`, `profile_emoji`, `has_avatar`, follower and following counts, `is_own_profile` and `is_following`. It zeroes the run stats, empties badges and personal bests, and adds `profile_private: true`.
    - The heatmap returns 365 zero days.
  - **`public_profile` page:** pass `profile_private`; the template shows "This profile is private" in place of the stats.
  - **Settings:** pass `profile_private` to `settings.html`. Add a toggle row in the Profile form section using the existing `.toggle-input` markup with id `privateProfileToggle`. A change posts JSON to `/settings/privacy` through a new `RR_ACTIONS.savePrivacy` handler in the settings page's nonce'd script, then shows a toast.

- [ ] **Step 4: Run the tests and the full suite:** `python -m pytest -q`. Expected: the new tests pass, and only the known local cookie test fails.

- [ ] **Step 5: Commit** `feat(privacy): private profile switch`.

### Task 2: Public/Private switch on each run

**Files:**
- Modify:
  - `app.py`: `/add` default, offline-sync insert (~line 2999), screenshot import (~line 5480)
  - `templates/index.html`: Log Run step 4, replacing the hidden `is_private=1`
  - `static/js/live_run_tracker.js`: save sheet switch and `formData.append('is_private', …)`
  - `templates/index.html`: bump the script tag `v=` for `live_run_tracker.js`
- Test: `tests/test_privacy_switches.py`

**Interfaces (consumes):** `is_profile_private(user_row)` from Task 1.

**Interfaces (produces):** `default_run_private(user_row) -> int` in `app.py`, returning `1 if is_profile_private(user_row) else 0`.

- [ ] **Step 1: Write the failing tests.**
  - `test_add_run_without_field_follows_profile`: with a public profile, `/add` with no privacy fields stores `is_private == 0`; with a private profile, it stores 1.
  - `test_add_run_switch_respected`: `privacy_submitted=1` with `is_private` absent stores 0; with `is_private=1` it stores 1.
  - `test_offline_sync_and_import_default_follows_profile`: the sync JSON route and the screenshot import route, without `is_private`, store 0 for a public profile.
  - `test_log_run_step4_has_switch`: the rendered dashboard contains `id="runPrivacyToggle"`, has `name="privacy_submitted"`, and no longer contains `name="is_private" value="1"` as a hidden input.

- [ ] **Step 2: Run the tests and confirm they fail.**

- [ ] **Step 3: Implement.**
  - **Default:** in the three insert paths, replace the "missing means private" default with `default_run_private(user)`.
  - **Step 4 switch:** under "Your pace", add `<label class="rr-run-privacy">` holding a checkbox (`id="runPrivacyToggle"`, `name="is_private"`, `value="1"`), with its label text swapping between "Public run" and "Private run" (lock and unlock icons). It is pre-checked when `profile_private`, and keeps the hidden `privacy_submitted=1`.
  - **Live run:** the save sheet gets the same switch (`id="liveRunPrivacyToggle"`), and `saveLiveRun` appends `privacy_submitted=1` plus `is_private=1` when it's checked.
  - **Styles:** go in the existing nonce'd style block.

- [ ] **Step 4: Run the full suite.** Expected: pass.

- [ ] **Step 5: Commit** `feat(runs): public or private switch when logging a run`.

### Task 3: Spotlight tour after the intro slides

**Files:**
- Create: `static/js/tour.js` (`window.RR_TOUR = { start(), stops }`) and `static/css/tour.css`
- Modify: `templates/index.html`
  - The last slide's button becomes "Show me around" with `data-action="startTour"`, which closes `#helpModal` and then calls `RR_TOUR.start()`.
  - Add `<link>` and `<script>` tags with `v=tour-v1`.
- Test: `tests/test_privacy_switches.py` (markup), plus a Playwright check in the scratchpad QA.

**Interfaces (produces):** `RR_TOUR.start(): void` and `RR_TOUR.stops: Array<{selectors: string[], title: string, text: string}>`.

- [ ] **Step 1: Write the failing markup test** `test_intro_ends_with_show_me_around`. The dashboard HTML contains `Show me around` and `js/tour.js`, and no longer contains `LOG YOUR FIRST RUN`.

- [ ] **Step 2: Implement `tour.js`.**
  - **Stops, in order:** Start run, + button, Runs tab, Duels tab, Progress tab, Leaderboard, Notifications bell, Profile & privacy.
  - **Selectors:** each stop lists candidate selectors for the phone bottom tabs and the laptop side menu. The first *visible* one is used; if none is visible, the stop is skipped.
  - **Overlay:** a full-screen layer with a cut-out ring around the target, sized from `getBoundingClientRect` after `scrollIntoView`.
  - **Card:** title, one line of text, "n of N", and Skip / Next buttons (Back from stop 2). It sits below the target, or above when there's no room.
  - **Last card:** "You're all set", with a single button, "Start exploring", that closes the tour.
  - **Keys and resizing:** Esc skips, the arrow keys move, and the ring re-positions on resize and scroll.
  - **Seen flag:** set `localStorage['rr_tour_done']='1'` when the tour finishes or is skipped.
  - **Motion:** respect `prefers-reduced-motion`.
  - **No inline styles in the markup:** position is set via `element.style` (CSSOM, allowed by CSP).

- [ ] **Step 3: Run the tests**, then the Playwright check at 390×844 and 1280×800. Start the tour from the last slide, step through all stops with no page errors, and confirm the overlay is gone at the end.

- [ ] **Step 4: Commit** `feat(onboarding): guided tour after the intro slides`.

### Task 4: Verify everything

- [ ] Run `python -m pytest -q`, the scratchpad `flows.py` (20 steps) and `duelcard.py`. All must pass, apart from the known local cookie test.
- [ ] Manually check, as two seeded runners in the browser, that a private profile and a private run are hidden from the other runner and still visible to the owner.
