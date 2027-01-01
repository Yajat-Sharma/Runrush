"""Weekly and monthly targets, and race goals with training plans."""

from datetime import datetime, timezone

from flask import jsonify, request

from core import app, get_current_user, require_login
from db import get_db
from utils.dates import get_current_week_range, get_today
from utils.validators import finite_number, ValidationError


@app.route("/api/monthly-progress", methods=["GET"])
def api_monthly_progress():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    
    try:
        year = int(request.args.get("year", datetime.now().year))
        month = int(request.args.get("month", datetime.now().month))
    except ValueError:
        return jsonify({"error": "Invalid year or month"}), 400

    import calendar
    _, last_day = calendar.monthrange(year, month)
    start_date = f"{year}-{month:02d}-01"
    end_date = f"{year}-{month:02d}-{last_day} 23:59:59"

    conn = get_db()
    goal_row = conn.execute(
        "SELECT target_km FROM monthly_goals WHERE user_id = ? AND year = ? AND month = ?",
        (user["id"], year, month)
    ).fetchone()
    
    target_km = goal_row["target_km"] if goal_row else None
    
    stats = conn.execute("""
        SELECT 
            COUNT(id) as run_count,
            COALESCE(SUM(distance_km), 0) as total_distance,
            COALESCE(SUM(time_min), 0) as total_time
        FROM runs 
        WHERE user_id = ? AND date >= ? AND date <= ?
    """, (user["id"], start_date, end_date)).fetchone()
    conn.close()
    
    run_count = stats["run_count"]
    total_distance = stats["total_distance"]
    total_time = stats["total_time"]
    avg_pace = 0
    if total_distance > 0:
        avg_pace = total_time / total_distance
        
    pace_m = int(avg_pace)
    pace_s = int((avg_pace - pace_m) * 60)
    pace_str = f"{pace_m}:{pace_s:02d}" if avg_pace > 0 else "--:--"
    
    time_h = int(total_time // 60)
    time_m = int(total_time % 60)
    
    return jsonify({
        "year": year,
        "month": month,
        "target_km": target_km,
        "run_count": run_count,
        "total_distance": round(total_distance, 1),
        "time_str": f"{time_h}h {time_m}m",
        "pace_str": pace_str
    })


@app.route("/api/monthly-goals", methods=["POST"])
def api_set_monthly_goal():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    
    data = request.get_json() or {}
    try:
        year = int(data.get("year"))
        month = int(data.get("month"))
        target_km = data.get("target_km")
        if target_km is not None and str(target_km).strip() != "":
            target_km = finite_number(target_km)
    except (ValueError, TypeError, ValidationError):
        return jsonify({"error": "Invalid data"}), 400
        
    conn = get_db()
    if target_km is None or str(target_km).strip() == "" or float(target_km) <= 0:
        conn.execute("DELETE FROM monthly_goals WHERE user_id = ? AND year = ? AND month = ?", 
                     (user["id"], year, month))
    else:
        target_km = float(target_km)
        existing = conn.execute("SELECT id FROM monthly_goals WHERE user_id = ? AND year = ? AND month = ?",
                                (user["id"], year, month)).fetchone()
        if existing:
            conn.execute("UPDATE monthly_goals SET target_km = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                         (target_km, existing["id"]))
        else:
            conn.execute("INSERT INTO monthly_goals (user_id, year, month, target_km) VALUES (?, ?, ?, ?)",
                         (user["id"], year, month, target_km))
    conn.commit()
    conn.close()
    
    return jsonify({"success": True})


@app.route("/api/weekly-goal", methods=["POST"])
def set_weekly_goal():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
        
    user = get_current_user()
    data = request.get_json()
    
    if not data or 'goal_km' not in data:
        return jsonify({"error": "Missing goal_km"}), 400
        
    try:
        goal_km = finite_number(data['goal_km'])
    except ValidationError:
        return jsonify({"error": "Invalid goal_km"}), 400
        
    if goal_km <= 0 or goal_km > 500:
        return jsonify({"error": "Goal must be between 0.1 and 500 km"}), 400
        
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    
    # Upsert logic (compatible with both SQLite and Postgres)
    existing = conn.execute("SELECT user_id FROM user_weekly_goals WHERE user_id = ?", (user['id'],)).fetchone()
    
    if existing:
        conn.execute("UPDATE user_weekly_goals SET goal_km = ?, updated_at = ? WHERE user_id = ?", 
                     (goal_km, now, user['id']))
    else:
        conn.execute("INSERT INTO user_weekly_goals (user_id, goal_km, created_at, updated_at) VALUES (?, ?, ?, ?)", 
                     (user['id'], goal_km, now, now))
                     
    conn.commit()
    conn.close()
    
    return jsonify({"success": True, "goal_km": goal_km})


@app.route("/api/weekly-goal-progress", methods=["GET"])
def get_weekly_goal_progress():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
        
    user = get_current_user()
    conn = get_db()
    
    goal_row = conn.execute("SELECT goal_km FROM user_weekly_goals WHERE user_id = ?", (user['id'],)).fetchone()
    
    if not goal_row:
        conn.close()
        return jsonify({"goal_km": None})
        
    goal_km = goal_row['goal_km']
    
    # Exactly matching the week boundary calculation from Weekly Leaderboard
    today = get_today()
    week_start, week_end = get_current_week_range(today)
    
    lb_start_str = week_start.strftime("%Y-%m-%d")
    lb_end_str = week_end.strftime("%Y-%m-%d")
    
    res = conn.execute("""
        SELECT COALESCE(SUM(distance_km), 0) as current_km 
        FROM runs 
        WHERE user_id = ? AND date BETWEEN ? AND ?
    """, (user['id'], lb_start_str, lb_end_str)).fetchone()
    
    conn.close()
    
    current_km = res['current_km']
    percent_complete = min(100, (current_km / goal_km) * 100) if goal_km > 0 else 0
    days_remaining = (week_end - today).days
    
    return jsonify({
        "goal_km": goal_km,
        "current_km": round(current_km, 2),
        "percent_complete": round(percent_complete, 1),
        "days_remaining_in_week": days_remaining
    })


@app.route("/api/goals", methods=["GET"])
def api_goals_get():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    
    from services.goal_service import get_user_goals
    goals = get_user_goals(user["id"])
    return jsonify({"status": "success", "goals": goals})


@app.route("/api/goals/ai-generate", methods=["POST"])
def api_goals_ai_generate():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    
    # 1. Mandatory Race Distance (km)
    target_distance_raw = data.get("target_distance_km")
    if target_distance_raw is None or str(target_distance_raw).strip() == "":
        return jsonify({"error": "Target race distance in kilometres is mandatory."}), 400
    try:
        target_distance_km = finite_number(target_distance_raw)
        if target_distance_km <= 0 or target_distance_km > 300:
            return jsonify({"error": "Please provide a valid race distance between 1 and 300 km."}), 400
    except ValidationError:
        return jsonify({"error": "Invalid race distance format."}), 400

    # 2. Mandatory Target Race Date
    target_date_raw = data.get("target_date")
    if not target_date_raw or not str(target_date_raw).strip():
        return jsonify({"error": "Target race date is mandatory. Please select a future date."}), 400
    target_date_str = str(target_date_raw).strip()
    try:
        parsed_target_date = datetime.strptime(target_date_str, "%Y-%m-%d").date()
        today = datetime.now().date()
        if parsed_target_date <= today:
            return jsonify({"error": "Target race date must be in the future."}), 400
    except ValueError:
        return jsonify({"error": "Target race date must be in YYYY-MM-DD format."}), 400

    # 3. Days Per Week (defaults to 3 by default, clamped between 2 and 6)
    try:
        days_per_week = int(data.get("days_per_week", 3))
        if days_per_week < 2 or days_per_week > 6:
            days_per_week = 3
    except (ValueError, TypeError):
        days_per_week = 3

    # 4. Mandatory Preferred Long Run Day (must not be baseless default)
    long_run_day_raw = data.get("long_run_day")
    if not long_run_day_raw or not str(long_run_day_raw).strip():
        return jsonify({"error": "Preferred long run day is mandatory. Please select a day."}), 400
    valid_days = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}
    long_run_day = str(long_run_day_raw).strip().capitalize()
    if long_run_day not in valid_days:
        return jsonify({"error": f"Invalid long run day. Must be one of: {', '.join(sorted(valid_days))}."}), 400

    fitness_level = data.get("fitness_level", "intermediate")
    race_name = data.get("race_name", "").strip() or f"{target_distance_km:g} km Target Race"
    
    from services.goal_service import generate_ai_training_plan
    plan_data = generate_ai_training_plan(
        user["id"], target_distance_km, target_date_str, days_per_week,
        fitness_level=fitness_level, long_run_day=long_run_day, race_name=race_name
    )
    return jsonify(plan_data)


@app.route("/api/goals", methods=["POST"])
def api_goals_post():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
        
    user = get_current_user()
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    
    goal_type = data.get("goal_type", "race_plan")
    try:
        target_distance_km = finite_number(data.get("target_distance_km"), "Enter a distance in km.")
        days_per_week = int(finite_number(data.get("days_per_week", 3), "Choose how many days a week."))
        target_date = data.get("target_date")
        datetime.strptime(str(target_date), "%Y-%m-%d")
    except ValidationError as err:
        return jsonify({"status": "error", "error": str(err)}), 400
    except ValueError:
        return jsonify({"status": "error", "error": "Choose a target date."}), 400
    dashboard_pinned = bool(data.get("dashboard_pinned", False))
    race_name = data.get("race_name") or f"{target_distance_km:g} km Race Target"
    
    import json as _json
    ai_plan_raw = data.get("ai_plan_json") or data.get("ai_plan")
    ai_plan_json = _json.dumps(ai_plan_raw) if isinstance(ai_plan_raw, (dict, list)) else (ai_plan_raw or None)
    
    from services.goal_service import check_goal_feasibility
    
    is_feasible, reject_data = check_goal_feasibility(
        user["id"], target_distance_km, target_date, days_per_week
    )
    
    if not is_feasible and not data.get("force"):
        return jsonify({
            "status": "error", 
            "error": "infeasible",
            "message": reject_data["message"],
            "suggested_date": reject_data["suggested_date"]
        }), 400
        
    conn = get_db()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    if dashboard_pinned:
        conn.execute("UPDATE user_goals SET dashboard_pinned = ? WHERE user_id = ?", (False, user["id"]))
    
    cursor = conn.execute(
        """
        INSERT INTO user_goals 
        (user_id, goal_type, target_distance_km, target_date, days_per_week, status, created_at, dashboard_pinned, race_name, ai_plan_json)
        VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?, ?)
        """,
        (user["id"], goal_type, target_distance_km, target_date, days_per_week, now_str, dashboard_pinned, race_name, ai_plan_json)
    )
    goal_id = cursor.lastrowid if hasattr(cursor, 'lastrowid') else None
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success", "message": "Goal created", "goal_id": goal_id})


@app.route("/api/goals/<int:goal_id>/pin", methods=["POST"])
def api_goals_pin(goal_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    pinned = bool(data.get("pinned", True))
    
    conn = get_db()
    if pinned:
        conn.execute("UPDATE user_goals SET dashboard_pinned = ? WHERE user_id = ?", (False, user["id"]))
    conn.execute("UPDATE user_goals SET dashboard_pinned = ? WHERE id = ? AND user_id = ?", (pinned, goal_id, user["id"]))
    conn.commit()
    conn.close()
    return jsonify({"status": "success", "pinned": pinned})


@app.route("/api/goals/<int:goal_id>", methods=["DELETE"])
def api_goals_delete(goal_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    
    conn = get_db()
    conn.execute("DELETE FROM user_goals WHERE id = ? AND user_id = ?", (goal_id, user["id"]))
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success"})


@app.route("/api/goals/check-inactivity", methods=["POST"])
def api_goals_check_inactivity():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}
    inactivity_days = data.get("inactivity_days") or request.args.get("inactivity_days", type=int) or 14

    from services.goal_service import check_and_cancel_inactive_goals
    cancelled = check_and_cancel_inactive_goals(user_id=user["id"], inactivity_days=inactivity_days)
    return jsonify({
        "status": "success",
        "cancelled_count": len(cancelled),
        "cancelled_goals": cancelled
    })


@app.route("/api/goals/<int:goal_id>/extend", methods=["POST"])
def api_goals_extend(goal_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    
    data = request.get_json(silent=True)
    new_date = data.get("new_date") if isinstance(data, dict) else None
    try:
        datetime.strptime(str(new_date), "%Y-%m-%d")
    except ValueError:
        return jsonify({"status": "error", "message": "Choose a date (YYYY-MM-DD)."}), 400
        
    # Optional: could do validation that it's in the future
        
    conn = get_db()
    goal = conn.execute("SELECT id FROM user_goals WHERE id = ? AND user_id = ?", (goal_id, user["id"])).fetchone()
    if not goal:
        conn.close()
        return jsonify({"status": "error", "message": "Goal not found"}), 404
        
    conn.execute("UPDATE user_goals SET target_date = ? WHERE id = ?", (new_date, goal_id))
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success"})


@app.route("/api/goals/<int:goal_id>/toggle-workout", methods=["POST"])
def api_goals_toggle_workout(goal_id):
    """
    Disabled: Manual workout check-off is blocked.
    Workouts are strictly correlated and completed automatically when a runner registers a run.
    """
    return jsonify({
        "status": "error",
        "message": "Manual workout check-off is disabled. Scheduled workouts automatically update when you register or sync a run."
    }), 403
