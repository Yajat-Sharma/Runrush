"""
Saving runs. Every way a run gets in (the form, live tracking, offline sync,
voice, CSV and screenshot import) goes through save_run and after_run_saved.
"""

import json
import random
from datetime import datetime, timedelta

from flask import current_app, session

from db import get_db, is_profile_private
from services.badge_service import evaluate_badges_for_user
from services.challenge_service import evaluate_challenges_for_user
from services.friendly_challenge_service import recalibrate_user_challenges_on_run_change
from services.goal_service import evaluate_goals_for_user
from services.level_service import detect_level_up, get_total_km
from services.social_service import notify_followers_of_run, notify_level_up
from services.streak_service import recalculate_user_stats

DEFAULT_WEIGHT = 0.0   # used if the runner hasn't set a weight yet
RUN_TYPES = ("easy", "tempo", "long", "interval", "race")


def clean_run_type(value):
    value = str(value or "").strip().lower()
    return value if value in RUN_TYPES else "easy"


def runner_weight(user):
    return user["weight"] if user["weight"] is not None else DEFAULT_WEIGHT


def calc_stats(distance_km, time_min, weight_kg):
    if distance_km <= 0 or time_min <= 0:
        return 0.0, 0.0
    
    pace = time_min / distance_km
    speed_kmh = (distance_km / time_min) * 60
    
    if speed_kmh < 6.0:
        mets = 2.0 + (speed_kmh - 2.0) * 0.75
    elif speed_kmh < 10.0:
        mets = 5.0 + (speed_kmh - 6.0) * (5.5 / 4.0)
    else:
        mets = 0.952 * speed_kmh + 1.0
        
    calories = mets * weight_kg * (time_min / 60.0)
    return round(pace, 2), round(calories, 0)


def generate_run_insight(user_id, distance, pace, calories):
    """
    Generate a friendly, motivational 1-2 line insight about the run.
    Analyzes performance vs user's history and provides encouraging feedback.
    """
    conn = get_db()
    
    # Get user's recent stats (last 30 days)
    cutoff_date = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    recent_runs = conn.execute("""
        SELECT distance_km, pace, calories 
        FROM runs 
        WHERE user_id = ? 
        AND date >= ?
        ORDER BY date DESC
        LIMIT 10
    """, (user_id, cutoff_date)).fetchall()
    
    conn.close()
    
    # If this is first run or very few runs
    if len(recent_runs) <= 1:
        return random.choice([
            "Great start! Every journey begins with a single step 🏃",
            "Welcome to your running journey! Keep it up 💪",
            "First run logged! This is just the beginning 🔥",
            "Awesome! You've taken the first step toward your goals 🎯"
        ])
    
    # Calculate averages from recent runs (excluding current one)
    avg_pace = sum(r["pace"] for r in recent_runs[1:]) / len(recent_runs[1:])
    avg_distance = sum(r["distance_km"] for r in recent_runs[1:]) / len(recent_runs[1:])
    
    insights = []
    
    # Pace analysis
    if pace < avg_pace * 0.95:  # 5% faster
        insights.append("You beat your average pace! 🔥")
    elif pace < avg_pace:
        insights.append("Solid pace today! 👏")
    elif pace > avg_pace * 1.1:  # 10% slower
        insights.append("Pace was slower today — try starting easier next time 🏃")
    
    # Distance milestones
    if distance >= 5 and distance < 5.5:
        insights.append("You hit 5K! Great milestone 🎉")
    elif distance >= 10 and distance < 10.5:
        insights.append("Double digits! 10K completed 🏆")
    elif distance > avg_distance * 1.2:  # 20% longer
        insights.append("Longest run in a while! Keep pushing 💪")
    elif distance > avg_distance:
        insights.append("You went further than usual today!")
    
    # Consistency praise
    if len(recent_runs) >= 5:
        insights.append("Great consistency this month!")
    
    # Return insight or default
    if insights:
        return " ".join(insights[:2])  # Max 2 insights
    
    # Default encouraging messages
    return random.choice([
        "Another run in the books! Keep it up 🏃",
        "Consistent effort pays off. Well done! 💪",
        "Every run counts. Great work today! 🔥",
        "You showed up and that's what matters! 👏"
    ])


def pick_personal_bests(runs):
    """The best run of each kind among these runs (earliest one wins a tie), or None."""
    def best(candidates, key):
        return min(candidates, key=lambda r: (key(r), str(r["date"])), default=None)

    def between(low, high):
        return [r for r in runs if low <= r["distance_km"] <= high]

    return {
        "fastest_5k": best(between(4.5, 5.5), lambda r: r["pace"]),
        "fastest_10k": best(between(9.5, 10.5), lambda r: r["pace"]),
        "longest_distance": best(runs, lambda r: -r["distance_km"]),
        "longest_duration": best(runs, lambda r: -r["time_min"]),
        "best_pace": best([r for r in runs if r["distance_km"] >= 1.0], lambda r: r["pace"]),
        "highest_calories": best(runs, lambda r: -(r["calories"] or 0)),
    }


def save_run(conn, user, date_str, distance, time_min, *, is_private, insight=None, run_type="easy",
             notes=None, weather=None, route=None, calories=None):
    """
    Add one run and return its id. The caller has already validated the numbers
    and commits. Only a run with a recorded GPS route counts as verified.
    """
    pace, estimated = calc_stats(distance, time_min, runner_weight(user))
    weather = weather or {}
    run_id = conn.execute(
        """
        INSERT INTO runs (
            user_id, date, distance_km, time_min, pace, calories, created_at,
            insight, run_type, notes,
            weather_temp, weather_humidity, weather_wind_kph, weather_condition, weather_emoji,
            is_private, verification_status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        RETURNING id
        """,
        (
            user["id"], date_str, distance, time_min, pace, estimated if calories is None else calories,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            insight, run_type, notes,
            weather.get("temp_c"), weather.get("humidity"), weather.get("wind_kph"),
            weather.get("condition"), weather.get("emoji"),
            is_private, "verified" if route else "unverified",
        ),
    ).fetchone()["id"]
    if route:
        conn.execute(
            "INSERT INTO run_routes (run_id, route_json, total_distance_km) VALUES (?, ?, ?)",
            (run_id, json.dumps(route), distance),
        )
    return run_id


def _step(name, work, default=None):
    """Nothing that follows a saved run may undo it or hide it from the runner."""
    try:
        return work()
    except Exception:
        current_app.logger.exception("After saving a run: %s failed", name)
        return default


def check_level_up(user, added_km):
    """
    The new level if the `added_km` just saved reached one, else None. Queues
    the celebration for the next Home load and sends a bell notification.
    """
    after = get_total_km(user["id"])
    level = detect_level_up(after - float(added_km), after)
    if level:
        session["level_up"] = level
        notify_level_up(user, level)
    return level


def after_run_saved(user, run_id, date_str, distance, is_private):
    """
    Everything a new run sets off: totals and streaks, badges, level, challenges,
    the training plan and followers' notifications. Returns what to tell the runner.
    """
    uid = user["id"]
    _step("stats", lambda: recalculate_user_stats(uid))
    badges = _step("badges", lambda: evaluate_badges_for_user(uid, run_id), [])
    level = _step("level", lambda: check_level_up(user, distance))
    _step("challenges", lambda: evaluate_challenges_for_user(uid, run_id))
    plan = _step("training plan", lambda: evaluate_goals_for_user(uid, run_id)) or {}
    if not is_private and not is_profile_private(user):
        _step("followers", lambda: notify_followers_of_run(user, distance, date_str))
    return {"new_badges": badges, "level_up": level, "matched_workout": plan.get("matched_workout")}


def after_runs_imported(user, run_ids, total_km):
    """The same for a batch of past runs, without telling followers. Returns the new badges."""
    uid = user["id"]
    _step("stats", lambda: recalculate_user_stats(uid))
    _step("level", lambda: check_level_up(user, total_km))
    badges = []
    for run_id in run_ids[:10]:
        badges += _step("badges", lambda: evaluate_badges_for_user(uid, run_id), [])
    _step("challenges", lambda: evaluate_challenges_for_user(uid))
    _step("training plan", lambda: evaluate_goals_for_user(uid))
    return sorted(set(badges))


def after_run_changed(user_id, dates, run_id=None):
    """Bring everything back in line after a run is edited or deleted. Badges are never taken away."""
    _step("stats", lambda: recalculate_user_stats(user_id))
    if run_id:
        _step("badges", lambda: evaluate_badges_for_user(user_id, run_id), [])
    _step("challenges", lambda: evaluate_challenges_for_user(user_id, run_id))
    _step("training plan", lambda: evaluate_goals_for_user(user_id, run_id))
    for day in {str(d)[:10] for d in dates}:
        _step("duels", lambda: recalibrate_user_challenges_on_run_change(user_id, day))
