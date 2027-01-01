---
name: release-check
description: Run every RunRush check before merging or deploying - tests, lint, security scan and a real Postgres - and say plainly what passed. Use when asked to check, verify, merge, release, ship or deploy RunRush, or after any change to Python, templates, CSS or JavaScript.
---

# Release check

1. Run `python scripts/check.py --postgres`. It takes about half a minute. Without a local Postgres, leave out `--postgres`; CI runs that part on the pull request.
2. If a check fails, read its output and fix the cause. Never skip or loosen a test to get a pass. A failure that also happens on `main` is still worth reporting.
3. If anything visible changed, look at it with the `try-it-safely` skill, at phone (390px) and laptop (1280px) width, light and dark.
4. If a file in `migrations/` is new, follow the "Before deploying" part of the `database-change` skill.
5. Report: what passed, with the numbers from the output; what was not checked; anything the owner must do.

## Rules for this project

- Merging to `main` does not deploy. The owner presses deploy in Render.
- Merge only the pull request the owner names. Others stay open on purpose.
- The repository is public. Do not describe an unfixed security hole in a commit, pull request or issue; fix it first.
- A page cached by the service worker (such as `/offline`) needs `CACHE_VERSION` in `static/sw.js` raised when it changes.
