# Privacy switches and the first-run tour (approved 2026-12-19)

## Intent

Runners choose who sees their running, in the simplest way possible: one switch for the whole profile and one switch per run. New runners also get a short guided tour of the real app after the 10 intro slides, so they learn where everything is, rather than being dropped into Add Run.

Every run is currently saved private, with no switch in Log Run. Because of that, 142 of the 143 live runs are private and the feed is nearly empty.

## Goals

1. **Settings → Profile gets a "Private profile" switch.** It is off by default.
   - When it is on, none of the runner's runs show to anyone else: no feed, no cheers, no "friend just ran" notifications.
   - Their public page `/u/<name>` shows only the name, the avatar and "This profile is private".
   - They stay on the leaderboard (name and km), and duels work as before.
2. **Log Run step 4 (time) gets a small Public/Private switch** under "Your pace".
   - It starts on Public, or on Private when the profile is private.
   - The run saves with that choice.
   - The live-run save screen gets the same switch.
   - The existing switch on the run's Edit page stays.
3. **A run is visible to other people only when the profile is public AND the run is public.**
4. **The last intro slide button becomes "Show me around".** It starts a spotlight tour over the real app:
   - The tour stops are: Start run, + button, Runs, Duels, Progress, Leaderboard, Notifications, and Profile & privacy.
   - Each stop shows Next, Skip and "n of 8".
   - The tour works on both phone (bottom tabs) and laptop (side menu).
   - It ends on "You're all set" and does not open Add Run.
   - It is shown once after onboarding and can be replayed from the menu (Help).

## Non-goals and anti-goals

- No follow requests or approvals.
- No privacy question in sign-up.
- Existing runs keep their current private flag. The app never makes a run public on a runner's behalf.
- `feat/all-runs-public` stays unmerged; this design replaces it.
- No third-party tour library. Everything must work under the strict CSP (nonces, `data-action`, no inline handlers).

## Approaches considered

- **Profile-only privacy:** simpler, but the user explicitly wants a per-run choice. Rejected.
- **Follow-request private accounts (Instagram-style):** the user asked for "as simple as that". Rejected.
- **Chosen: profile switch plus per-run switch**, reusing the existing `runs.is_private` column. Profile privacy is a new `users.profile_private` column.

## How (decided)

- **Migration:** `migrations/020_add_profile_private.sql` adds `users.profile_private INTEGER DEFAULT 0`. `init_db` adds the column for SQLite and Postgres. The code must still work before the migration is applied, so profile reads fall back to "public" when the column is missing.
- **Where privacy is enforced** (other people's view): every place that currently filters on `is_private` also excludes runs from runners whose profile is private.
  - the feed (`services/social_service.py`)
  - cheers / likes
  - likers
  - follower run notifications
  - the public profile
- **Settings:** the switch saves through the existing settings flow, or a small JSON endpoint, with CSRF.
- **Tour:** a spotlight overlay in `static/js`, with styles in track CSS. A `localStorage` flag marks it as seen. The `tour=1` redirect after onboarding stays as the trigger for the slides.

## Left to the builder

- Copy wording and icons, within the Track design system.
- Choosing the exact tour targets per layout.
