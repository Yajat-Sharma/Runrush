# Bottom Tab Bar Consistency Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `templates/index.html`'s mobile `.bottom-tab-nav` render as one consistent iOS-style frosted-glass tab bar — single source of truth per theme for its background/blur/border, blur actually visible on mobile, and a Challenges icon that matches the other four tabs' style.

**Architecture:** Pure template change in a single file (`templates/index.html`): consolidate three overlapping CSS rule-sets for `.bottom-tab-nav` into one per theme, carve the bar out of the blanket mobile `backdrop-filter: none` rule, and replace the Challenges tab's emoji `<span>` with an inline SVG matching the existing Feather-style icons. No JS logic changes (`switchTab()` already toggles `.active` by CSS selector, not by icon markup type) and no server/Python changes.

**Tech Stack:** Flask/Jinja templates, plain CSS, inline SVG. Verification is manual via the built-in browser preview (no visual-regression test suite exists in this repo), screenshotted at the mobile viewport in both themes.

**Spec:** [docs/superpowers/specs/2026-12-07-bottom-tab-bar-consistency-design.md](../specs/2026-12-07-bottom-tab-bar-consistency-design.md)

## Global Constraints

- Keep working in both light and dark themes.
- Preserve existing `env(safe-area-inset-bottom)` positioning of the bar.
- Don't shift `.nav-hint` coachmark (assumes current bar height/position).
- Don't regress the mobile perf optimization for `.glass`, `.mention-dropdown`, `.drawer-overlay` — remove only `.bottom-tab-nav` from that shared selector, not the rule itself.
- No new tabs, no reordering, no `switchTab()` logic changes.

## Review Focus

- **Theme switching at runtime:** toggling `data-theme="light"` on/off (via the existing theme toggle) must still produce the correct bar background/border immediately — a leftover duplicate rule with different specificity could make one direction "stick" from a stale value.
- **Active tab = Challenges:** since its icon markup changes from `<span class="icon">⚔️</span>` (text) to `<span class="icon"><svg>...</svg></span>`, the `.active` state (color + `scale(1.12)` on `.icon`) must visibly apply the same as it does to Home/Runs/Leaderboard/Analytics.
- **Mobile viewport blur actually renders:** at ≤768px width, `backdrop-filter: blur(24px)` must be visibly applied to `.bottom-tab-nav` (not the flat color it renders today), while `.glass`/`.mention-dropdown`/`.drawer-overlay` must still have blur disabled there (perf optimization intact).
- **No stray duplicate rule left behind:** after consolidation, exactly one dark-mode and one light-mode rule-set should define `.bottom-tab-nav`'s background/border (grep confirms no orphaned declarations with conflicting values remain).
- **Icon visual parity:** the new crossed-swords SVG must match the other four icons' render size (20×20), stroke-width (1.75), and inherit `currentColor` (not a hardcoded fill), so inactive/active/theme color changes apply uniformly.

---

### Task 1: Consolidate `.bottom-tab-nav` styling and fix the Challenges icon

**Files:**
- Modify: `templates/index.html:1621-1715` (base `.bottom-tab-nav` rules + light-theme override)
- Modify: `templates/index.html:2026-2045` (mobile-perf `backdrop-filter: none` block)
- Modify: `templates/index.html:2276-2280` (dark-theme-v3 `.bottom-tab-nav` override)
- Modify: `templates/index.html:9528-9557` (bottom nav markup — Challenges icon)

**Interfaces:**
- Consumes: existing `--text-tertiary`, `--accent` CSS custom properties (unchanged); existing `.tab-nav-item` / `data-tab="challenges"` selectors used by `switchTab()` in `templates/index.html:9919` (unchanged — no JS edits).
- Produces: a single consolidated `.bottom-tab-nav` dark rule-set and a single `[data-theme="light"] .bottom-tab-nav` rule-set, both living at the current base-rule location (`~1622`); the mobile-perf block no longer flattens this bar's blur; the Challenges `<a>` in the nav markup now contains an `<svg>` icon instead of an emoji `<span>`.

- [ ] **Step 1: Read the three current rule-sets side by side and pick the single values to keep**

Re-read `templates/index.html:1622-1715`, `:2026-2045`, and `:2276-2280`. Keep the base rule's dark-mode blur/shadow/border values (the intended frosted-pill look) as the one surviving dark rule-set; keep the base rule's light-mode values (`:1698-1714`) as the one surviving light rule-set. Note every value the mobile-perf block (`rgba(8,10,15,0.98)` dark / `rgba(250,250,250,0.98)` light) and the dark-theme-v3 block (`rgba(8,10,16,0.88)` / border `rgba(255,255,255,0.08)`) currently override, so step 3 can decide whether anything from them is still needed (it isn't — they exist purely to defeat the base rule's blur).

- [ ] **Step 2: Remove `.bottom-tab-nav` from the mobile-perf blanket `backdrop-filter: none` selector**

In `templates/index.html:2027`, change:
```css
.glass, .bottom-tab-nav, .mention-dropdown, .drawer-overlay {
  backdrop-filter: none !important;
  -webkit-backdrop-filter: none !important;
}
```
to drop `.bottom-tab-nav` from that selector list (keep the rule for the other three). Delete the now-redundant `.bottom-tab-nav { background: rgba(8, 10, 15, 0.98) !important; }` and `[data-theme="light"] .bottom-tab-nav { background: rgba(250, 250, 250, 0.98) !important; }` blocks at `templates/index.html:2039-2044` entirely.

- [ ] **Step 3: Remove the duplicate dark-theme-v3 override**

Delete the `html:not([data-theme="light"]) body .bottom-tab-nav { background: rgba(8, 10, 16, 0.88); border: 1px solid rgba(255,255,255,0.08); }` block at `templates/index.html:2276-2280` (its values are superseded by the base rule kept in Step 1; leaving it in would be the second source of truth the design explicitly rules out).

- [ ] **Step 4: Confirm exactly one rule-set per theme remains**

Run: `grep -n "\.bottom-tab-nav" templates/index.html`
Expected: only the base rule (`templates/index.html:1622` area) and its `[data-theme="light"]` counterpart define background/border/blur for `.bottom-tab-nav`; no other block sets those properties for it.

- [ ] **Step 5: Add a crossed-swords SVG icon matching the existing Feather icons**

In `templates/index.html`, inside the bottom nav markup (`~9553-9556`), replace:
```html
<a href="#" class="nav-item tab-nav-item" data-tab="challenges" data-action="switchTab" data-args='["challenges"]'>
  <span class="icon" style="font-size: 1.25rem; line-height: 1;">⚔️</span>
  Challenges
</a>
```
with the same structure as the other tabs — `<span class="icon"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" class="feather feather-swords">...</svg></span>` — using a crossed-swords path (two crossed blade lines with hilt/guard strokes), no inline `font-size` style, so it inherits the same `.bottom-tab-nav .nav-item .icon svg` sizing (20×20, stroke-width 1.75px) as Home/Runs/Leaderboard/Analytics.

- [ ] **Step 6: Visual verification — dark mode, mobile viewport**

Start the `runrush` dev server (`preview_start` with `name: "runrush"`), open the app logged in (or guest) so the bottom nav renders, set the browser viewport to the `mobile` preset, and reload. Screenshot the bar. Expected: visibly blurred/translucent frosted background (not a flat color), all 5 icons the same visual weight/style (no emoji), Challenges tab shows the new outline icon.

- [ ] **Step 7: Visual verification — light mode + active-state parity**

Toggle the theme to light (existing in-app theme toggle) and tap the Challenges tab. Screenshot. Expected: light-mode frosted background matches the pre-existing light styling intent (translucent white blur, not flat), and the Challenges tab's active state shows the same accent color + `scale(1.12)` icon treatment the other tabs get when active.

- [ ] **Step 8: Confirm the perf exemption didn't leak**

With the mobile viewport still active, inspect `.glass`, `.mention-dropdown` or `.drawer-overlay` elements (e.g. open a modal that uses `.glass`) and confirm they still render without blur (perf optimization intact) while `.bottom-tab-nav` still shows blur.

- [ ] **Step 9: Commit**

```bash
git add templates/index.html docs/superpowers/specs/2026-12-07-bottom-tab-bar-consistency-design.md docs/superpowers/plans/2026-12-07-bottom-tab-bar-consistency.md
git commit -m "fix(nav): consolidate bottom tab bar styling and fix Challenges icon"
```
