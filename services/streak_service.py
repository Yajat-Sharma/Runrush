"""A runner's cached totals and streaks (the user_stats table), always worked out from their runs."""

from datetime import date, datetime, timedelta, timezone

from db import get_db


def parse_date_val(val):
    if not val:
        return None
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, str):
        val_str = val.strip()
        for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d"):
            try:
                return datetime.strptime(val_str, fmt).date()
            except ValueError:
                pass
    return None


def streaks(days):
    """(current, best) run of consecutive days among these dates."""
    days = set(days)
    current, day = 0, date.today()
    while day in days:
        current += 1
        day -= timedelta(days=1)
    best = streak = 0
    previous = None
    for day in sorted(days):
        streak = streak + 1 if previous and day - previous == timedelta(days=1) else 1
        best = max(best, streak)
        previous = day
    return current, best


def _run_days(rows):
    return [day for day in (parse_date_val(r["date"]) for r in rows) if day]


def calculate_streak_for_user(user_id):
    """(current_streak, best_streak) from the runner's history."""
    conn = get_db()
    rows = conn.execute("SELECT DISTINCT date FROM runs WHERE user_id = ?", (user_id,)).fetchall()
    conn.close()
    return streaks(_run_days(rows))


def recalculate_user_stats(user_id):
    """
    Bring the user_stats row in line with the runs: total distance, streaks and
    last activity. Call it after runs are added, edited or removed. It starts
    from the runs every time, so it can't drift, and creates a missing row.
    """
    conn = get_db()
    rows = conn.execute("SELECT date, distance_km FROM runs WHERE user_id = ?", (user_id,)).fetchall()
    days = _run_days(rows)
    current, best = streaks(days)
    conn.execute(
        """
        INSERT INTO user_stats (user_id, total_distance_km, current_streak, best_streak, last_activity_date, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (user_id) DO UPDATE SET
            total_distance_km = excluded.total_distance_km,
            current_streak = excluded.current_streak,
            best_streak = excluded.best_streak,
            last_activity_date = excluded.last_activity_date,
            updated_at = excluded.updated_at
        """,
        (user_id, sum(r["distance_km"] for r in rows), current, best,
         max(days).isoformat() if days else None,
         datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
    )
    conn.commit()
    conn.close()
