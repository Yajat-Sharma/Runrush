"""Deleting an account means deleting everything that belongs to it.

The live database may have been created by migrations/ (foreign keys cascade) or by
init_db() in app.py (several don't), so nothing here relies on cascades.
"""

from db import USE_PG

# Rows that hang off one of the person's runs
_RUN_TABLES = ("run_routes", "run_likes", "edit_history")

# Rows that hang off a duel the person was in
_CHALLENGE_TABLES = ("challenge_participants", "challenge_awards", "challenge_activity")

# (table, column naming the person)
_USER_TABLES = (
    ("duel_invites", "inviter_id"),
    ("duel_invites", "accepted_by"),
    ("run_likes", "user_id"),
    ("edit_history", "user_id"),
    ("activity_logs", "user_id"),
    ("admin_notes", "target_user_id"),
    ("admin_notes", "author_id"),
    ("pin_resets", "user_id"),
    ("user_badges", "user_id"),
    ("user_stats", "user_id"),
    ("friends", "follower_id"),
    ("friends", "followed_id"),
    ("user_weekly_goals", "user_id"),
    ("monthly_goals", "user_id"),
    ("user_goals", "user_id"),
    ("web_push_subscriptions", "user_id"),
    ("monthly_summary_deliveries", "user_id"),
    ("monthly_report_views", "user_id"),
    ("monthly_report_preferences", "user_id"),
    ("user_dashboard_layout", "user_id"),
    ("user_challenge_progress", "user_id"),
    ("user_notifications", "user_id"),
    ("safety_beacons", "user_id"),
    ("challenge_participants", "user_id"),
    ("challenge_awards", "user_id"),
    ("challenge_activity", "actor_id"),
)


def _existing_tables(conn):
    if USE_PG:
        rows = conn.execute(
            "SELECT table_name AS name FROM information_schema.tables WHERE table_schema = current_schema()"
        ).fetchall()
    else:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {r["name"] for r in rows}


def delete_account_data(conn, user_id):
    """Remove the account and all its data. The caller commits."""
    tables = _existing_tables(conn)
    own_runs = "SELECT id FROM runs WHERE user_id = ?"
    own_duels = "SELECT id FROM friendly_challenges WHERE challenger_id = ? OR opponent_id = ?"

    for table in _RUN_TABLES:
        if table in tables:
            conn.execute(f"DELETE FROM {table} WHERE run_id IN ({own_runs})", (user_id,))  # nosec B608
    if "user_badges" in tables:
        conn.execute(f"UPDATE user_badges SET run_id = NULL WHERE run_id IN ({own_runs})", (user_id,))  # nosec B608

    if "friendly_challenges" in tables:
        for table in _CHALLENGE_TABLES:
            if table in tables:
                conn.execute(
                    f"DELETE FROM {table} WHERE challenge_id IN ({own_duels})", (user_id, user_id)  # nosec B608
                )
        conn.execute(
            "DELETE FROM friendly_challenges WHERE challenger_id = ? OR opponent_id = ?", (user_id, user_id)
        )
        conn.execute("UPDATE friendly_challenges SET winner_id = NULL WHERE winner_id = ?", (user_id,))

    # Notifications this person sent or triggered
    if "notifications" in tables:
        if "user_notifications" in tables:
            conn.execute(
                "DELETE FROM user_notifications WHERE notification_id IN "
                "(SELECT id FROM notifications WHERE created_by = ?)", (user_id,)
            )
        conn.execute("DELETE FROM notifications WHERE created_by = ?", (user_id,))

    for table, column in _USER_TABLES:
        if table in tables:
            conn.execute(f"DELETE FROM {table} WHERE {column} = ?", (user_id,))  # nosec B608

    conn.execute("DELETE FROM runs WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
