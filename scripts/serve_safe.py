"""
Run RunRush locally with made-up runners and a temporary database:

    python scripts/serve_safe.py        then open http://localhost:5050

Unlike `python app.py`, this never reads DATABASE_URL from .env, so it can't
touch the live site's data. Sign in as demo (or boss, an admin) with PIN 1234.
"""

import os
import random
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

PORT = int(os.environ.get("PORT", "5050"))
FOLDER = tempfile.TemporaryDirectory(prefix="runrush-safe-", ignore_cleanup_errors=True)
URL = f"sqlite:///{(Path(FOLDER.name) / 'safe.db').as_posix()}"
# TESTING keeps https redirects off; the empty keys keep real services out of reach
os.environ.update(DATABASE_URL=URL, TESTING="1", FLASK_ENV="development", SECRET_KEY="local-only", ADMIN_USER_ID="0",
                  GEMINI_API_KEY="", RESEND_API_KEY="", VAPID_PRIVATE_KEY="", VAPID_PUBLIC_KEY="",
                  GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
from app import app, init_db  # noqa: E402
from extensions import bcrypt  # noqa: E402
from services.streak_service import recalculate_user_stats  # noqa: E402


def seed():
    random.seed(7)
    conn = db.get_db()
    pin = bcrypt.generate_password_hash("1234")
    people = [("demo", "Demo Runner"), ("boss", "Boss"), ("asha", "Asha"), ("ben", "Ben"), ("chen", "Chen"), ("dee", "Dee")]
    for username, name in people:
        conn.execute(
            "INSERT INTO users (username, pin, display_name, profile_emoji, weight, height, role) VALUES (?, ?, ?, '👟', 65, 172, ?)",
            (username, pin, name, "admin" if username == "boss" else "user"))
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ids = [r["id"] for r in conn.execute("SELECT id FROM users ORDER BY id").fetchall()]
    for uid in ids:
        for back in random.sample(range(60), 18):
            km = round(random.uniform(2, 14), 2)
            pace = round(random.uniform(4.8, 7), 2)
            conn.execute(
                "INSERT INTO runs (user_id, date, distance_km, time_min, pace, calories, created_at, run_type, is_private) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'easy', 0)",
                (uid, (date.today() - timedelta(days=back)).isoformat(), km, round(km * pace, 1), pace, int(km * 62), now))
    conn.commit()
    for uid in ids:
        recalculate_user_stats(uid)


if __name__ == "__main__":
    assert db.DATABASE_URL == URL, "Refusing to start: this must only use its own temporary database."
    with app.app_context():
        init_db()
        seed()
    print(f"\nRunRush (temporary data) on http://localhost:{PORT} - sign in as demo, PIN 1234\n", flush=True)
    app.run(host="127.0.0.1", port=PORT, threaded=True)
