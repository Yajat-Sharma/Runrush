---
name: try-it-safely
description: Open and click through RunRush locally with made-up runners and a temporary database, without any risk to the live site's data. Use to look at a change, take screenshots, reproduce a bug or test like a user.
---

# Try it safely

`python app.py` uses `.env`, which points at the **live** database. For trying things out, use this instead:

```
python scripts/serve_safe.py
```

It serves http://localhost:5050 from a temporary database that is deleted when it stops. Sign in as `demo` with PIN `1234`; the admin is `boss`, same PIN. In the Claude desktop app, start the `runrush-safe` preview.

## What to go through

- Sign up with a new name, finish onboarding, follow the tour.
- Log a run: the form, then a demo live run. Edit it, make it private, delete it.
- Runs: filters, sorting, details, share card.
- Duels: start one with another runner, open an invite link while signed out.
- Goals, leaderboard, notifications, profile popup, settings, light and dark.
- Phone width (390px) and laptop width (1280px).

Watch the browser console and the network panel for errors on every screen. A screen that looks right with an error in the console is not finished.

Email, push and AI features are switched off here, so say they were not tested.
