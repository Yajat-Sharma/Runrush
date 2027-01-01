"""
How many database queries and kilobytes each page takes, slowest first:

    python scripts/speed_report.py

Runs the app against an in-memory database with made-up runners, so the numbers
compare one version of the code with another. On the live site, each query adds
about 70 ms.
"""

import gzip
import os
import random
import re
import sys
from datetime import date, timedelta
from pathlib import Path

URL = "sqlite:///file:speed_report?mode=memory&cache=shared"
os.environ.update(DATABASE_URL=URL, TESTING="1", FLASK_ENV="testing", SECRET_KEY="speed-report",
                  GEMINI_API_KEY="", RESEND_API_KEY="", VAPID_PRIVATE_KEY="")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
from app import app, init_db  # noqa: E402
from extensions import limiter  # noqa: E402

PAGES = ["/dashboard", "/leaderboard", "/settings", "/u/runner1", "/api/user/runner1/public-profile", "/api/feed",
         "/api/runs", "/api/social/suggested", "/api/social/runners", "/api/weekly-goal-progress",
         "/api/progress-data", "/api/analytics/insights", "/api/analytics/pace-trend",
         "/api/analytics/monthly-comparison", "/api/training-load", "/api/personal-bests", "/api/challenges",
         "/api/challenges/players", "/api/challenges/ongoing", "/api/challenges/history", "/api/goals",
         "/api/badges", "/api/level", "/api/heatmap-data", "/api/notifications"]


def seed(client):
    client.post("/register", data={"username": "me_runner", "pin": "1234"})
    client.post("/onboarding", data={"display_name": "Me", "profile_emoji": "🏃🏻"})
    random.seed(1)
    conn = db.get_db()
    for i in range(1, 41):
        conn.execute("INSERT INTO users (username, pin, display_name) VALUES (?, 'x', ?)", (f"runner{i}", f"Runner {i}"))
    for row in conn.execute("SELECT id, username FROM users").fetchall():
        for _ in range(200 if row["username"] == "me_runner" else 30):
            km = round(random.uniform(2, 15), 2)
            pace = round(random.uniform(5, 7), 2)
            conn.execute(
                "INSERT INTO runs (user_id, date, distance_km, time_min, pace, calories, is_private) "
                "VALUES (?, ?, ?, ?, ?, 300, 0)",
                (row["id"], (date.today() - timedelta(days=random.randint(0, 300))).isoformat(),
                 km, round(km * pace, 1), pace))
    conn.commit()


def measure(name, response):
    body = response.get_data()
    timing = response.headers.get("Server-Timing", "")
    found = [re.search(p, timing) for p in (r"queries (\d+)", r"dur=(\d+)")]
    queries, ms = (int(m[1]) if m else 0 for m in found)
    return queries, len(body) / 1024, len(gzip.compress(body)) / 1024, ms, response.status_code, name


def main():
    assert db.DATABASE_URL == URL, "This report only runs on its own in-memory database."
    app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    limiter.enabled = False
    with app.app_context():
        keep_open = db.get_db()  # the in-memory database lives as long as one connection does
        init_db()
        client = app.test_client()
        seed(client)
        found = []
        for page in PAGES:
            client.get(page)  # the first visit does one-time work
            found.append(measure(page, client.get(page)))
        found.append(measure("POST /add", client.post("/add", data={"distance": "6", "time": "36"})))
        keep_open.close()
    print(f"{'queries':>7} {'KB':>6} {'gzip':>6} {'ms':>5}  page")
    for queries, kb, zipped, ms, status, name in sorted(found, reverse=True):
        print(f"{queries:>7} {kb:>6.0f} {zipped:>6.0f} {ms:>5}  {name}{'' if status < 400 else f'  << HTTP {status}'}")


if __name__ == "__main__":
    main()
