"""The dashboard and the leaderboard page."""

from datetime import datetime, timedelta

from flask import redirect, render_template, request, session, url_for

from core import app, get_current_user, require_login
from db import get_db, USE_PG
from routes.duel_invites import _accept_pending_duel_invite
from routes.pages import render_guest_dashboard
from routes.runs import _run_ids_with_route
from services.run_service import DEFAULT_WEIGHT, pick_personal_bests
from utils.dates import get_current_day_range, get_current_month_range, get_current_week_range, get_today


# What's New release popup — auto-expires after release window (active through Nov 30, 2026, expires Dec 1, 2026 UTC)
WHATS_NEW_EXPIRES = datetime(2026, 12, 1, 0, 0, 0)


def format_time_min(minutes):
    total_seconds = int(round(minutes * 60))
    m = total_seconds // 60
    s = total_seconds % 60
    return f"{m}m {s:02d}s"


QUALIFY_KM = 1.0  # less than this and a runner is listed, but not ranked


def _dashboard_leaderboards(conn, week, month):
    """(ranked, unranked) runners for this week, this month and all time, from one query."""
    from services.level_service import rank_payload
    rows = conn.execute(
        """
        SELECT u.username, u.display_name,
               CASE WHEN u.avatar_image IS NOT NULL THEN 1 ELSE 0 END AS has_avatar,
               COALESCE(MAX(us.current_streak), 0) AS current_streak,
               COALESCE(SUM(CASE WHEN r.date BETWEEN ? AND ? THEN r.distance_km END), 0) AS week_km,
               COALESCE(SUM(CASE WHEN r.date BETWEEN ? AND ? THEN r.distance_km END), 0) AS month_km,
               COALESCE(SUM(r.distance_km), 0) AS total_km,
               COALESCE(SUM(r.time_min), 0) AS total_time,
               COUNT(r.id) AS run_count
        FROM users u
        LEFT JOIN user_stats us ON u.id = us.user_id
        LEFT JOIN runs r ON u.id = r.user_id
        WHERE COALESCE(u.status, 'active') != 'blocked'
        GROUP BY u.id, u.username, u.display_name, u.avatar_image
        """,
        tuple(day.strftime("%Y-%m-%d") for day in (*week, *month)),
    ).fetchall()

    def board(column, everyone=False):
        ranked, unranked = [], []
        for row in sorted(rows, key=lambda r: (-r[column], r["username"].lower())):
            km = row[column]
            if km <= 0 and not everyone:
                continue
            entry = {
                "username": row["username"],
                "display_name": row["display_name"] or row["username"],
                "has_avatar": bool(row["has_avatar"]),
                "current_streak": row["current_streak"],
                "total_dist": round(km, 2),
                "rank": rank_payload(row["total_km"]),
            }
            if everyone:
                entry["total_time"] = round(row["total_time"], 1)
                entry["run_count"] = row["run_count"]
                entry["avg_pace"] = round(row["total_time"] / km, 2) if km > 0 else 0
            if km >= QUALIFY_KM:
                ranked.append(entry)
            else:
                remaining = round(QUALIFY_KM - km, 2)
                entry["remaining"] = remaining
                entry["motivational"] = ("Run 1 KM to enter the leaderboard" if km == 0
                                         else f"{remaining:.2f} KM to qualify")
                unranked.append(entry)
        return ranked, unranked

    return board("week_km"), board("month_km"), board("total_km", everyone=True)


@app.route("/dashboard", methods=["GET"])
def index():
    if not require_login():
        if session.get("guest"):
            return render_guest_dashboard()
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    # Every sign-in and sign-up ends here, so this is where a duel link is accepted
    duel_redirect = _accept_pending_duel_invite(user)
    if duel_redirect:
        return duel_redirect

    username = user["username"]
    display_name = user["display_name"] or username
    user_weight = user["weight"] if user["weight"] is not None else DEFAULT_WEIGHT

    # ---- BMI CALCULATION (uses actual stored weight + height) ----
    raw_weight = user["weight"]
    raw_height = user["height"] if "height" in user.keys() else None

    bmi_value = None
    bmi_status = None

    try:
        if raw_weight is not None and raw_height is not None:
            w = float(raw_weight)
            h_cm = float(raw_height)
            if h_cm > 0:
                h_m = h_cm / 100.0
                bmi_value = round(w / (h_m * h_m), 1)

                if bmi_value < 18.5:
                    bmi_status = "Underweight"
                elif bmi_value < 25:
                    bmi_status = "Normal"
                elif bmi_value < 30:
                    bmi_status = "Overweight"
                else:
                    bmi_status = "Obese"
    except (TypeError, ValueError):
        bmi_value = None
        bmi_status = None

    # theme from DB (fallback dark)
    theme = user["theme"] or "system"

    # --- read sort + filter from query params ---
    sort_by = request.args.get("sort", "date")      # date | distance | time
    filter_opt = request.args.get("filter", "all")  # all | last7 | month | 5k10k

    conn = get_db()

    # --- base query with sorting ---
    base_query = "SELECT * FROM runs WHERE user_id = ?"
    
    if sort_by == "distance_asc":
        order_clause = " ORDER BY distance_km ASC, date DESC"
    elif sort_by == "distance" or sort_by == "distance_desc":
        order_clause = " ORDER BY distance_km DESC, date DESC"
    elif sort_by == "time_asc":
        order_clause = " ORDER BY time_min ASC, date DESC"
    elif sort_by == "time" or sort_by == "time_desc":
        order_clause = " ORDER BY time_min DESC, date DESC"
    elif sort_by == "pace_asc":
        order_clause = " ORDER BY pace ASC, date DESC"
    elif sort_by == "pace" or sort_by == "pace_desc":
        order_clause = " ORDER BY pace DESC, date DESC"
    elif sort_by == "cal_asc":
        order_clause = " ORDER BY calories ASC, date DESC"
    elif sort_by == "cal" or sort_by == "cal_desc":
        order_clause = " ORDER BY calories DESC, date DESC"
    elif sort_by == "date_asc":
        order_clause = " ORDER BY date ASC, id ASC"
    else:  # default = date or date_desc
        order_clause = " ORDER BY date DESC, id DESC"

    runs = conn.execute(base_query + order_clause, (user["id"],)).fetchall()

    # ---- All-time stats (use ALL runs) ----
    total_km = sum(r["distance_km"] for r in runs) if runs else 0
    total_cal = sum(r["calories"] for r in runs) if runs else 0
    avg_pace = (sum(r["pace"] for r in runs) / len(runs)) if runs else 0

    # ---- This month stats (use ALL runs) ----
    today = get_today()
    current_year = today.year
    current_month = today.month

    month_runs = []
    for r in runs:
        try:
            d = datetime.strptime(str(r["date"])[:10], "%Y-%m-%d").date()
            if d.year == current_year and d.month == current_month:
                month_runs.append(r)
        except Exception:
            continue

    month_km = sum(r["distance_km"] for r in month_runs) if month_runs else 0
    month_cal = sum(r["calories"] for r in month_runs) if month_runs else 0
    month_avg_pace = (sum(r["pace"] for r in month_runs) / len(month_runs)) if month_runs else 0

    # ---- WEEKLY DISTANCE + GOAL PROGRESS ----
    week_start, week_end = get_current_week_range(today)

    week_runs = []
    for r in runs:
        try:
            d = datetime.strptime(str(r["date"])[:10], "%Y-%m-%d").date()
            if week_start <= d <= week_end:
                week_runs.append(r)
        except Exception:
            continue

    weekly_km = sum(r["distance_km"] for r in week_runs) if week_runs else 0.0

    conn = get_db()
    wg_row = conn.execute("SELECT goal_km FROM user_weekly_goals WHERE user_id = ?", (user['id'],)).fetchone()
    conn.close()
    weekly_goal = wg_row['goal_km'] if wg_row else None

    if weekly_goal and weekly_goal > 0:
        weekly_remaining = max(weekly_goal - weekly_km, 0)
        weekly_progress_percent = min(100.0 * weekly_km / weekly_goal, 100.0)
    else:
        weekly_remaining = None
        weekly_progress_percent = 0.0

    # ---- Personal bests (use ALL runs) ----
    pb_5k_time = None
    pb_5k_pace = None
    pb_10k_time = None
    pb_10k_pace = None

    for r in runs:
        dist = r["distance_km"]
        t = r["time_min"]
        pace = r["pace"]

        # treat 4.5–5.5 km as 5K
        if 4.5 <= dist <= 5.5:
            if pb_5k_time is None or t < pb_5k_time:
                pb_5k_time = t
                pb_5k_pace = pace

        # treat 9–11 km as 10K
        if 9.0 <= dist <= 11.0:
            if pb_10k_time is None or t < pb_10k_time:
                pb_10k_time = t
                pb_10k_pace = pace

    pb_5k_time_str = format_time_min(pb_5k_time) if pb_5k_time is not None else None
    pb_10k_time_str = format_time_min(pb_10k_time) if pb_10k_time is not None else None

    # ---- FILTER for history table (not stats) ----
    filtered_runs = list(runs)

    if filter_opt == "last7":
        cutoff = today - timedelta(days=7)
        temp = []
        for r in runs:
            try:
                d = datetime.strptime(str(r["date"])[:10], "%Y-%m-%d").date()
                if d >= cutoff:
                    temp.append(r)
            except Exception:
                continue
        filtered_runs = temp

    elif filter_opt == "month":
        filtered_runs = month_runs

    elif filter_opt == "5k10k":
        temp = []
        for r in runs:
            dist = r["distance_km"]
            if (4.5 <= dist <= 5.5) or (9.0 <= dist <= 11.0):
                temp.append(r)
        filtered_runs = temp

    # ---------- STREAK CALCULATION ----------
    all_dates = []
    for r in runs:
        try:
            d = datetime.strptime(str(r["date"])[:10], "%Y-%m-%d").date()
            all_dates.append(d)
        except Exception:
            pass

    if all_dates:
        all_dates = sorted(list(set(all_dates)))  # unique + sorted ASC

        # ---- CURRENT STREAK ----
        current_streak = 0
        day_pointer = today

        while day_pointer in all_dates:
            current_streak += 1
            day_pointer = day_pointer - timedelta(days=1)

        # ---- BEST STREAK ----
        best_streak = 0
        streak = 1
        for i in range(1, len(all_dates)):
            if all_dates[i] == all_dates[i-1] + timedelta(days=1):
                streak += 1
            else:
                best_streak = max(best_streak, streak)
                streak = 1
        best_streak = max(best_streak, streak)

        # ---- WEEKLY STREAK BAR (Mon–Sun) ----
        week_start, _ = get_current_week_range(today)
        week_days = [week_start + timedelta(days=i) for i in range(7)]

        streak_bar = []
        for d in week_days:
            if d in all_dates:
                streak_bar.append("🔥")
            else:
                streak_bar.append("—")
    else:
        current_streak = 0
        best_streak = 0
        streak_bar = ["—"] * 7

    # ---- WEEKLY LEADERBOARD — qualification threshold: >= 1.00 KM ----
    month_start, month_end = get_current_month_range(today)
    (weekly_leaderboard, weekly_leaderboard_unranked), (monthly_leaderboard, monthly_leaderboard_unranked), \
        (all_time_leaderboard, all_time_leaderboard_unranked) = _dashboard_leaderboards(
            conn, (week_start, week_end), (month_start, month_end))

    # ---- Feature: Streak Reminder — detect if user ran today ----
    today_str = today.strftime("%Y-%m-%d")
    ran_today = any(
        str(r["date"])[:10] == today_str for r in runs
    )

    # ---- "Personal best" tags on run cards ----
    pb_run_ids = {}
    pb_records = pick_personal_bests(runs)
    for kind, label in (("fastest_5k", "Fastest 5K"), ("fastest_10k", "Fastest 10K"),
                        ("longest_distance", "Longest Run"), ("best_pace", "Best Pace")):
        if pb_records[kind]:
            pb_run_ids.setdefault(pb_records[kind]["id"], []).append(label)

    conn.close()

    # Pop new_badges so confetti only fires once per badge earn
    new_badges = session.pop('new_badges', None)
    level_up = session.pop('level_up', None)

    # ---- Recent runs for goals.js (last 8 weeks) ----
    eight_weeks_ago = today - timedelta(days=56)
    recent_runs = []
    for r in runs:
        try:
            d = datetime.strptime(str(r["date"])[:10], "%Y-%m-%d").date()
            if d >= eight_weeks_ago:
                recent_runs.append({"date": r["date"], "distance_km": r["distance_km"], "pace": r["pace"]})
        except Exception:
            continue

    total_runs_count = len(filtered_runs)
    # Only pass the first 15 runs to the template to avoid HTML bloat
    filtered_runs = filtered_runs[:15]
    try:
        from services.social_service import get_like_counts
        run_like_counts = get_like_counts([r["id"] for r in filtered_runs])
    except Exception as like_err:
        print(f"Like counts warning: {like_err}")
        run_like_counts = {}

    _now = datetime.now()
    _now_naive = _now.replace(tzinfo=None) if getattr(_now, "tzinfo", None) is not None else _now
    show_whats_new = _now_naive < WHATS_NEW_EXPIRES
    just_logged_in = session.pop("just_logged_in", False)

    return render_template(
        "index.html",
        show_whats_new=show_whats_new,
        just_logged_in=just_logged_in,
        theme=theme,
        runs=filtered_runs,              # history table uses filtered list
        run_like_counts=run_like_counts,
        runs_with_route=_run_ids_with_route(r["id"] for r in filtered_runs),
        total_runs_count=total_runs_count, # total count of filtered runs
        recent_runs=recent_runs,         # minimal data for goals.js
        total_km=round(total_km, 2),
        total_cal=round(total_cal, 0),
        avg_pace=round(avg_pace, 2),
        month_km=round(month_km, 2),
        month_cal=round(month_cal, 0),
        month_avg_pace=round(month_avg_pace, 2),
        pb_5k_time=pb_5k_time_str,
        pb_5k_pace=round(pb_5k_pace, 2) if pb_5k_pace is not None else None,
        pb_10k_time=pb_10k_time_str,
        pb_10k_pace=round(pb_10k_pace, 2) if pb_10k_pace is not None else None,
        weight=user_weight,
        username=username,
        display_name=display_name,
        has_avatar=bool(user["avatar_image"]) if "avatar_image" in user.keys() else False,
        profile_emoji=(user["profile_emoji"] if "profile_emoji" in user.keys() and user["profile_emoji"] else "🏃🏻"),
        active_sort=sort_by,
        active_filter=filter_opt,
        current_streak=current_streak,
        best_streak=best_streak,
        streak_bar=streak_bar,
        weekly_km=round(weekly_km, 1),
        weekly_goal=weekly_goal,
        weekly_remaining=round(weekly_remaining, 1) if weekly_remaining is not None else None,
        weekly_progress_percent=round(weekly_progress_percent, 1),
        bmi_status=bmi_status,
        today=today_str,
        height=raw_height,
        profile_height=raw_height,
        profile_weight=raw_weight,
        profile_bmi=bmi_value,
        weekly_leaderboard=weekly_leaderboard,
        weekly_leaderboard_unranked=weekly_leaderboard_unranked,
        monthly_leaderboard=monthly_leaderboard,
        monthly_leaderboard_unranked=monthly_leaderboard_unranked,
        all_time_leaderboard=all_time_leaderboard,
        all_time_leaderboard_unranked=all_time_leaderboard_unranked,
        new_badges=new_badges or [],
        level_up=level_up,
        ran_today=ran_today,          # Feature: streak reminder
        pb_run_ids=pb_run_ids,
        google_id=user["google_id"] if "google_id" in user.keys() else None,
        google_email=user["google_email"] if "google_email" in user.keys() else None
    )


@app.route("/leaderboard")
def leaderboard():
    """Leaderboard: users ranked by total km logged (>= 1 KM to qualify)."""
    if not require_login():
        return redirect(url_for("login"))
    
    user = get_current_user()
    
    tab = request.args.get("tab", "all-time").lower()
    if tab not in ["daily", "weekly", "monthly", "all-time"]:
        tab = "all-time"

    today = get_today()
    if tab == "daily":
        start_date, end_date = get_current_day_range(today)
    elif tab == "weekly":
        start_date, end_date = get_current_week_range(today)
    elif tab == "monthly":
        start_date, end_date = get_current_month_range(today)
    else:
        start_date, end_date = None, None

    conn = get_db()
    param = "%s" if USE_PG else "?"
    
    if start_date and end_date:
        start_str = f"{start_date} 00:00:00"
        end_str = f"{end_date} 23:59:59"
        date_join = f"AND r.date >= {param} AND r.date <= {param}"
        params = (start_str, end_str)
    else:
        date_join = ""
        params = ()

    query = f"""
        SELECT 
            u.username, 
            u.display_name, 
            CASE WHEN u.avatar_image IS NOT NULL THEN 1 ELSE 0 END as has_avatar,
            COALESCE(us.current_streak, 0) as current_streak,
            COALESCE(SUM(r.distance_km), 0)  AS total_dist, 
            COALESCE(SUM(r.time_min), 0)     AS total_time,
            COUNT(r.id)                      AS run_count
        FROM users u
        LEFT JOIN user_stats us ON u.id = us.user_id
        LEFT JOIN runs r ON u.id = r.user_id {date_join}
        WHERE COALESCE(u.status, 'active') != 'blocked'
        GROUP BY u.id, us.current_streak
        ORDER BY total_dist DESC
    """
    rows = conn.execute(query, params).fetchall()
    conn.close()

    QUALIFY_KM = 1.0
    leaderboard_qualified = []
    leaderboard_unranked = []
    for row in rows:
        total_dist = row["total_dist"]
        total_time = row["total_time"]
        entry = {
            "username": row["username"],
            "display_name": row["display_name"] or row["username"],
            "has_avatar": bool(row["has_avatar"]),
            "current_streak": row["current_streak"],
            "total_dist": round(total_dist, 2),
            "total_time": round(total_time, 1),
            "run_count": row["run_count"],
            # avg_pace in min/km; 0 if no runs
            "avg_pace": round(total_time / total_dist, 2) if total_dist > 0 else 0
        }
        if total_dist >= QUALIFY_KM:
            leaderboard_qualified.append(entry)
        else:
            remaining = round(QUALIFY_KM - total_dist, 2)
            entry["remaining"] = remaining
            entry["motivational"] = ("Run 1 KM to enter the leaderboard"
                                     if total_dist == 0
                                     else f"{remaining:.2f} KM to qualify")
            leaderboard_unranked.append(entry)

    return render_template(
        "leaderboard.html",
        leaderboard=leaderboard_qualified,
        leaderboard_unranked=leaderboard_unranked,
        username=user["username"],
        display_name=user["display_name"] or user["username"],
        theme=user["theme"] or "system",
        active_tab=tab
    )
