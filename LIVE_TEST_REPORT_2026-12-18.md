# RunRush test report: 18 December 2026

Everything below was tested before pushing. Nothing in this report is live yet: it goes live once the commit on `main` is deployed in Render.

## What I tested

| Where | What | Result |
|---|---|---|
| Live site, your account | Settings → Appearance (Light, then back to Dark) | Works; your Dark setting is restored |
| Live site, phone / tablet / laptop size | Typed in a run on each, through the 4-step form | All three saved and showed at once |
| Live site | Delete a run (two taps) | Works, and unticks the workout in your running plan |
| Live site | Every page and data request (42 of them) | 39 fine; 3 failing (below) |
| Local copy on a real Postgres 16 | The 20-step click-through: cheer, weekly goal, duels, leaderboard, run boxes, add / edit / delete runs, live run with map, Rumi, theme, keyboard | 20 of 20 |
| Local copy on a real Postgres 16 | Duels from start to finish (29 checks) | 29 of 29 |
| Same duel test on the code that is live today | | Fails at the first "Accept" |
| Automated tests | 777 tests | 776 pass; the 1 failure is the old cookie check that only fails on your laptop's dev settings |

The test runs and the two "Workout Completed" notifications they created were deleted from the live database. Your real runs and plan are untouched.

## Duels: why they don't work on the live site

**Accepting a duel crashes.** When someone accepts, the server counts how many rows it changed. The live database layer (Postgres) didn't support that count, so every accept failed with "Failed to accept challenge". The same thing happens when a duel finishes, so a duel whose end date has passed can never be settled. Every load of the duel list then crashes, which is what showed "Your duel couldn't load" on Today and an error in the Duels tab. Your own account has one overdue duel stuck like this.

On your laptop's SQLite test database this count works, which is why the tests never caught it. I ran a real Postgres locally to reproduce it, and the same duel test on today's live code stops at "Accept the duel".

**Fixed.** The Postgres layer now passes the count through. On Postgres, these now work:
- Invite
- Decline
- Cancel
- Accept
- Runs counting toward the duel
- An edited run updating the score
- The duel finishing with the right winner
- The result notification sent once
- The award given once
- History
- Group duels with three runners

After you deploy, the first time the duel list loads, your overdue duel is settled and both runners get their result notification. That is the normal behaviour.

## Today: duel card

- With **no duel going on**, the card is no longer shown at all: no empty track, no "Start a duel" box.
- If the duel list **can't load**, the card stays hidden. "Your duel couldn't load. Check your connection…" is gone.
- With a duel running, it looks the same as before: the track, both scores, the end day, and "See all N duels" when there is more than one.
- An accepted duel that starts in a few days still shows, because both runners agreed to it. Starting a new duel lives in the Duels tab.

Checked in a real browser for a runner with no duels, one with two duels, and one whose duel list fails.

## Other things broken on the live site, now fixed

- **Leaderboard page:** it failed on every tab and has been broken since September. Its query worked on SQLite but Postgres rejected it.
- **Duel history:** it failed for the same reason as the duel list.

## Slow on the live site, now faster

| What | Before | After |
|---|---|---|
| Server | Answered one request at a time, so Today's six data requests queued behind each other (2–3 s each) | Handles 8 at once (gunicorn threads) |
| Every page | Read your user row up to 3 times per request | Once |
| Database connection check | On every request | Only after 20 s idle |
| CSS and JS files (~40) | Re-checked on every visit, ~250 ms each | Cached in the browser for a year (a file's version tag changes when the file does) |
| Running plan (Goals) | 32 database queries, ~2.5 s | 15 queries. All 18 goals in the database give exactly the same plan as before |
| Run prediction | ~3 s every time | Reused until you log or change a run |

Every response now carries a `Server-Timing` header with its time and query count, so the live speed can be measured after deploying.

## Still worth knowing

1. **Biggest remaining slowdown:** every database query from Render to Neon costs about 70 ms because the database is in Ohio (us-east-2) and the Render server isn't. Moving the Render service to the Ohio region would speed up every page. Only you can do that: it means a new service in that region.
2. **Run privacy:** run cards still show "Private run, visible only to you". Your all-runs-public change sits on its own branch (`feat/all-runs-public`) and was never merged into `main`.
3. **Offline mode:** the offline helper (service worker) didn't register in the in-app browser I used. The server sends it correctly, so it's likely a limit of that browser, but I couldn't confirm it there.
4. **If the deploy misbehaves:** setting `GUNICORN_THREADS=1` in Render goes back to one request at a time.
5. **Unused table:** migration `011_add_monthly_report_views` was never applied to the live database. Nothing uses that table, so it's harmless.

## Files changed

- `db.py`: Postgres cursor passes the changed-row count through; thread-safe connection pool; idle-only connection check; request query counter
- `app.py`: one user lookup per request; prediction reuse; leaderboard query fixed for Postgres; `Server-Timing` header; long caching for versioned static files
- `gunicorn.conf.py`: threaded workers
- `services/goal_service.py`: running plan reads runs once per goal; run matching skips runs already linked
- `static/js/track.js`, `templates/index.html`: duel card only while a duel is going on
- `tests/test_live_speed.py`: tests for all of the above
