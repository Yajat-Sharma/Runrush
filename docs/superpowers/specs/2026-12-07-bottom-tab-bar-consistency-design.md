# Bottom Tab Bar Consistency — Design

**Intent/why:** The mobile bottom tab bar (`.bottom-tab-nav` in `templates/index.html`) is meant to be an iOS-style floating frosted-glass tab bar, but three separate CSS rule-sets fight over its background/blur/border across light/dark theme and the mobile-performance override, and one tab (Challenges) uses a mismatched emoji instead of a line icon. Net effect: it reads as inconsistent instead of a clean Apple-style tab bar.

**Goals:**
- One source of truth for the bar's background/border/blur per theme (dark, light).
- `backdrop-filter` blur actually renders on the real mobile viewport (currently killed by a blanket mobile-perf rule).
- Challenges tab gets a proper outline SVG icon in the same Feather style (24x24 viewBox, 20x20 render, stroke-width 1.75, `currentColor`) as Home/Runs/Leaderboard/Analytics, replacing the `⚔️` emoji.
- Identical active-state treatment (accent color + icon `scale(1.12)`) across all 5 tabs — already true for the 4 SVG tabs, must also hold for the new Challenges icon.

**Non-goals:**
- No new tabs or destinations (Settings stays reachable only via the avatar button).
- No reordering of the 5 existing tabs (Home, Runs, Leaderboard, Analytics, Challenges).
- No redesign of the floating-pill shape, position, or `env(safe-area-inset-*)` handling — already correct.
- No change to `switchTab()` JS logic beyond whatever the icon markup swap requires (none expected — it toggles `.active` by selector, not by icon type).

**Anti-goals:**
- Don't regress the mobile scroll-performance optimization for `.glass`, `.mention-dropdown`, `.drawer-overlay` — only remove `.bottom-tab-nav` from that shared selector list, not the whole rule.

**Constraints:**
- Must keep working in both light and dark themes.
- Must preserve existing `env(safe-area-inset-bottom)` positioning.
- Must not shift `.nav-hint` coachmark, which assumes the bar's current height/position.

**Approach chosen (of 2 considered):**
- **A (chosen):** Fix in place — consolidate the conflicting CSS, re-enable blur on mobile for this bar specifically, swap the icon, keep structure/tab count as-is.
- B (not chosen): same as A plus adding Settings as a 6th tab — rejected as a separate IA decision out of scope for this round.

**Decided specifics:**
- New inline SVG crossed-swords icon, stroke-based, `currentColor`, matching the other 4 icons' sizing/stroke-width exactly.
- Consolidate the 3 existing `.bottom-tab-nav` background/border rule-sets (base ~`index.html:1622`, mobile-perf override ~`index.html:2026-2045`, dark-theme-v3 override ~`index.html:2277`) into one rule per theme, keeping values consistent with current visual intent (not inventing new colors).
- Remove `.bottom-tab-nav` specifically from the `@media (max-width:768px) { .glass, .bottom-tab-nav, ... { backdrop-filter: none !important } }` selector list.

**Left to the builder:** exact crossed-swords path data; which of the 3 conflicting rgba values survives as the single source per theme (picking the one matching current intent).
