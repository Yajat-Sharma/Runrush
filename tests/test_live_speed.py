"""Fixes from testing the live site: duels crashing on Postgres, and slow pages."""

from pathlib import Path

import db
import app as app_module
from routes import analytics
from tests.page_source import page_source

ROOT = Path(__file__).resolve().parent.parent


class _FakeCursor:
    rowcount = 3


def test_postgres_cursor_wrapper_has_rowcount():
    """Finishing or accepting a duel reads cur.rowcount; on Postgres it raised AttributeError (HTTP 500)."""
    assert db.PgCursorWrapper(_FakeCursor()).rowcount == 3


def test_pool_is_thread_safe_and_server_uses_threads():
    src = (ROOT / "db.py").read_text(encoding="utf-8")
    assert "SimpleConnectionPool(" not in src and "ThreadedConnectionPool(1, 20" in src
    conf = (ROOT / "gunicorn.conf.py").read_text(encoding="utf-8")
    assert 'worker_class = "gthread"' in conf and "threads = " in conf


def _login(client, name):
    client.post("/register", data={"username": name, "pin": "1234"})
    client.post("/login", data={"username": name, "pin": "1234"})
    conn = db.get_db()
    conn.execute("UPDATE users SET display_name = ?, profile_emoji = 'x', experience = 'beginner', primary_goal = 'fitness' WHERE username = ?", (name, name))
    conn.commit()
    conn.close()
    with client.session_transaction() as sess:
        sess.pop("pending_onboarding", None)


def test_responses_report_server_time_and_query_count(client):
    _login(client, "timing_user")
    res = client.get("/api/level")
    assert res.status_code == 200
    timing = res.headers.get("Server-Timing", "")
    assert "app;dur=" in timing and 'db;desc="queries ' in timing


def test_user_row_is_read_once_per_request(client):
    """The PIN check, the theme and the page each read the users row: once is enough."""
    _login(client, "one_read")
    res = client.get("/api/level")
    queries = int(res.headers["Server-Timing"].split('queries ')[1].rstrip('"'))
    assert queries <= 2, res.headers["Server-Timing"]


def test_versioned_static_files_are_cached_for_a_year(client):
    res = client.get("/static/js/track.js?v=track-v1")
    assert res.status_code == 200
    assert "max-age=31536000" in res.headers["Cache-Control"] and "immutable" in res.headers["Cache-Control"]
    plain = client.get("/static/js/track.js")
    assert "max-age=31536000" not in plain.headers.get("Cache-Control", "")


def test_prediction_is_reused_until_runs_change(client, monkeypatch):
    _login(client, "predictor")
    calls = []
    real = analytics.get_predictions_for_user
    monkeypatch.setattr(analytics, "get_predictions_for_user", lambda uid, f: calls.append(uid) or real(uid, f))
    analytics._PREDICTION_CACHE.clear()
    for _ in range(3):
        client.post("/add", data={"date": "2026-12-01", "distance": "5", "time": "30", "run_type": "easy"})
    first = client.get("/api/predict-next-run").get_json()
    again = client.get("/api/predict-next-run").get_json()
    assert first == again and len(calls) == 1
    client.post("/add", data={"date": "2026-12-02", "distance": "8", "time": "48", "run_type": "easy"})
    client.get("/api/predict-next-run")
    assert len(calls) == 2


def test_saving_settings_is_seen_by_the_same_request():
    """A commit clears the per-request copy of the user row."""
    src = (ROOT / "db.py").read_text(encoding="utf-8")
    assert src.count("_forget_current_user()") >= 3  # definition + both commit() methods


def test_leaderboard_query_is_valid_on_postgres():
    """Postgres rejects a selected column that is neither grouped nor aggregated:
    /leaderboard returned HTTP 500 on the live site because of us.current_streak."""
    src = (ROOT / "routes" / "dashboard.py").read_text(encoding="utf-8")
    start = src.index('def leaderboard():')
    body = src[start:src.index("rows = conn.execute(query, params)", start)]
    assert "COALESCE(us.current_streak, 0)" in body
    assert "GROUP BY u.id, us.current_streak" in body


def test_leaderboard_page_loads(client):
    _login(client, "board_user")
    for tab in ("all-time", "weekly", "daily", "monthly"):
        assert client.get(f"/leaderboard?tab={tab}").status_code == 200


def test_goal_calendar_reads_runs_once(client, monkeypatch):
    """The running plan used to run one query per elapsed week."""
    from datetime import date, timedelta
    from services import goal_service

    _login(client, "plan_user")
    conn = db.get_db()
    uid = conn.execute("SELECT id FROM users WHERE username = 'plan_user'").fetchone()["id"]
    created = date.today() - timedelta(weeks=6)
    for d, km in ((created - timedelta(days=3), 4.0), (created + timedelta(days=8), 6.0), (created + timedelta(days=15), 7.5)):
        conn.execute("INSERT INTO runs (user_id, date, distance_km, time_min, pace, calories) VALUES (?, ?, ?, ?, ?, ?)", (uid, d.isoformat(), km, km * 6, 6.0, 300))
    conn.commit()
    conn.close()

    calls = []
    real_get_db = goal_service.get_db

    def counting_get_db():
        c = real_get_db()
        real_execute = c.execute
        c.execute = lambda sql, params=None: calls.append(sql) or real_execute(sql, params)
        return c

    monkeypatch.setattr(goal_service, "get_db", counting_get_db)
    cal = goal_service.generate_training_calendar(21.1, (date.today() + timedelta(weeks=6)).isoformat(), 3, uid, created.isoformat())
    assert len(calls) == 1
    weeks = cal["weeks"]
    assert weeks[1]["actual_long_run"] == 6.0 and weeks[2]["actual_long_run"] == 7.5


def test_today_duel_card_only_shows_a_running_duel():
    """Today hides the duel card when there is no duel going on, and never shows an error there."""
    html = page_source(ROOT / "templates" / "index.html")
    assert '<section class="tk-card tk-duel" id="duelCard" aria-live="polite" hidden>' in html
    assert "#duelCard[hidden] { display: none !important; }" in html
    js = (ROOT / "static" / "js" / "track.js").read_text(encoding="utf-8")
    start = js.index("async function loadDuel()")
    body = js[start:js.index("function openDuels", start)]
    assert "couldn" not in body and "Race a friend" not in body
    assert body.count("hide()") >= 2 and "card.hidden = false" in body


def test_accepting_a_duel_works_with_the_postgres_wrapper():
    """friendly_challenge_service reads cur.rowcount when accepting and settling duels."""
    src = (ROOT / "services" / "friendly_challenge_service.py").read_text(encoding="utf-8")
    assert "cur.rowcount" in src
    assert hasattr(db.PgCursorWrapper, "rowcount")
