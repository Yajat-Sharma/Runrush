<div align="center">
  <img src="static/icons/icon-512.png" alt="RunRush logo" width="96" height="96" />

  # RunRush

  **Track. Improve. Repeat.**

  An offline-first running PWA with live GPS tracking, in-ear voice coaching, an AI running companion, and 1v1 / group challenges — built solo, end to end, with production-grade security.

  [![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](#-tech-stack)
  [![Flask](https://img.shields.io/badge/Flask-3.1-000000?style=flat-square&logo=flask&logoColor=white)](#-tech-stack)
  [![PWA](https://img.shields.io/badge/PWA-installable-5A0FC8?style=flat-square&logo=pwa&logoColor=white)](#-pwa-installation)
  [![Tests](https://img.shields.io/badge/tests-690%2B_passing-2ea44f?style=flat-square&logo=pytest&logoColor=white)](#-testing)
  [![CSP](https://img.shields.io/badge/CSP-strict-00f2fe?style=flat-square)](docs/deployment.md)
  [![License](https://img.shields.io/badge/license-MIT-lightgrey?style=flat-square)](LICENSE)

  [**Live demo →**](https://runrush.onrender.com/login)

</div>

<br>

<p align="center">
  <img src="docs/screenshots/mobile_iphone_15_pro_dashboard.png" alt="RunRush dashboard" width="260" />
  &nbsp;&nbsp;
  <img src="docs/screenshots/after_360_dark.png" alt="RunRush live GPS tracking" width="260" />
</p>

## What it does

RunRush is a running tracker that works like a native app without needing an app store. It records runs over GPS even when the network drops, talks to you mid-run with live pace splits, and turns every route into shareable trail art. On top of tracking, it layers training-load analytics, an AI coach grounded in your own run history, and head-to-head challenges against friends.

## Highlights

| | |
|---|---|
| 📍 **Live GPS + Voice Coach** | Real-time route map, live pace splits spoken through your headphones, and a wake-lock so the screen stays on mid-run. |
| ⚔️ **Challenges** | 1v1 duels and up to 10-player FFA showdowns on distance, pace, or elevation — with a live scoreboard and anti-cheat concurrency guards. |
| 🤖 **Rumi, the AI coach** | A conversational companion grounded in your actual PRs, streaks, and training load — plus AI screenshot import from Garmin/Strava/Apple Fitness/Nike. |
| 📊 **Training analytics** | ACWR workload ratio with injury-risk zones, adaptive AI training plans, streaks, badges, and leaderboards. |
| 🆘 **Safety beacons** | Share a live, no-account-required link so someone can follow your run in real time. |
| 📱 **Offline-first PWA** | Installable on iOS/Android/Desktop; runs queue in IndexedDB offline and sync automatically with duplicate-safe hashing. |
| 🔒 **Hardened by default** | Strict CSP with zero inline handlers, cryptographic nonces, self-hosted vendor assets with SRI, bcrypt + CSRF + rate limiting. |

## Architecture

```mermaid
flowchart LR
    subgraph Client [Browser / PWA]
        UI[Dashboard UI]
        SW[Service Worker]
        IDB[(IndexedDB queue)]
        GPS[Live GPS + Voice Coach]
    end

    subgraph Server [Flask App]
        Flask[Routes + Talisman CSP]
        Rumi[Rumi AI Service]
        ML[Run-distance ML model]
        Challenges[Challenges Engine]
    end

    subgraph External [External]
        Gemini[Google Gemini]
        Tiles[OpenStreetMap]
    end

    DB[(PostgreSQL / SQLite)]

    UI <--> GPS
    UI <--> SW
    SW -.offline sync.-> IDB
    SW <--> Flask
    Flask <--> Rumi <--> Gemini
    Flask <--> ML
    Flask <--> Challenges
    Flask <--> DB
    GPS <--> Tiles
```

## Tech stack

Python · Flask · PostgreSQL / SQLite · vanilla JS (no SPA framework) · Leaflet · Chart.js · scikit-learn · Google Gemini · Service Workers / IndexedDB · Flask-Talisman · pytest + GitHub Actions

## Quick start

```bash
git clone https://github.com/Yajat-Sharma/Runrush.git
cd Runrush
python -m venv .venv && .venv\Scripts\activate   # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env                           # macOS/Linux: cp .env.example .env
python app.py
```

To try the app with made-up runners and a temporary database instead, run `python scripts/serve_safe.py` and open `http://localhost:5050`.

Open `http://localhost:5000`. SQLite is used by default — no database setup required for local dev. See [`.env.example`](.env.example) for optional keys (Gemini AI, Web Push, PostgreSQL).

## Testing

```bash
python scripts/check.py              # tests, lint and security scan
python scripts/check.py --postgres   # the same, plus tests on a temporary local Postgres
```

900+ tests cover unit logic, migrations, challenge concurrency, CSP template compliance, and AI retrieval, all against an isolated in-memory database.

## Deployment

Zero-config deploy to Render, Railway, or Fly.io with Gunicorn + managed PostgreSQL — see the [deployment guide](docs/deployment.md).

## Documentation

- [Deployment Guide](docs/deployment.md)
- [Developer Guide](docs/developer-guide.md)
- [CSP Hardening Report](REPORT.md)
- [Project Summary](docs/project-summary.md)

## Contributing

Fork the repo, create a feature branch, make sure `pytest` passes, and open a PR.

<div align="center">
  <sub>Built solo by <a href="https://github.com/Yajat-Sharma">Yajat Sharma</a></sub>
</div>
