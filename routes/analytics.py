"""Charts and insights: progress, comparisons, pace, training load and predictions."""

from datetime import date, datetime, timedelta

from flask import jsonify, request

from core import app, get_current_user, require_login
from db import get_db, USE_PG
from extensions import limiter
from services.run_service import pick_personal_bests
from utils.dates import get_current_month_range, get_current_week_range, get_today


@app.route("/api/heatmap-data")
def api_heatmap_data():
    """Returns daily run distances for the past 365 days for the heatmap calendar."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    user = get_current_user()
    conn = get_db()

    today = date.today()
    start_date = today - timedelta(days=364)  # 52 weeks

    runs = conn.execute(
        """
        SELECT date, SUM(distance_km) as total
        FROM runs
        WHERE user_id = ? AND date >= ?
        GROUP BY date
        ORDER BY date ASC
        """,
        (user["id"], start_date.strftime("%Y-%m-%d"))
    ).fetchall()
    conn.close()

    run_map = {str(r["date"])[:10]: round(r["total"], 2) for r in runs}

    # Build a list of {date, km} for each of the 365 days
    days = []
    for i in range(365):
        d = start_date + timedelta(days=i)
        d_str = d.strftime("%Y-%m-%d")
        days.append({"date": d_str, "km": run_map.get(d_str, 0)})

    return jsonify({"days": days})


@app.route("/api/run-type-stats")
def api_run_type_stats():
    """Returns a breakdown of run types for the pie chart."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    user = get_current_user()
    conn = get_db()

    rows = conn.execute(
        """
        SELECT COALESCE(run_type, 'easy') as run_type, COUNT(*) as count, SUM(distance_km) as total_km
        FROM runs
        WHERE user_id = ?
        GROUP BY run_type
        """,
        (user["id"],)
    ).fetchall()
    conn.close()

    result = {r["run_type"]: {"count": r["count"], "total_km": round(r["total_km"], 2)} for r in rows}
    return jsonify(result)


def get_predictions_for_user(user_id, connect):
    # Loading scikit-learn and pandas takes seconds: wait until someone needs them
    from ml_predictor import get_predictions_for_user as predict
    return predict(user_id, connect)


# user id -> (runs signature, prediction). Training the model takes seconds on
# the server; the answer only changes when the runner's runs (or the day) do.
_PREDICTION_CACHE = {}


@app.route("/api/predict-next-run")
def api_predict_next_run():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    
    user = get_current_user()
    try:
        conn = get_db()
        sig = conn.execute(
            "SELECT COUNT(*) AS n, MAX(id) AS last_id, COALESCE(SUM(distance_km), 0) AS km FROM runs WHERE user_id = ?",
            (user["id"],)
        ).fetchone()
        key = (user["id"], get_today().isoformat(), sig["n"], sig["last_id"], round(float(sig["km"]), 3))
        cached = _PREDICTION_CACHE.get(user["id"])
        if cached and cached[0] == key:
            return jsonify(cached[1])
        result = get_predictions_for_user(user["id"], get_db)
        # Estimated duration for the Home header, from the runner's recent average pace
        result["predicted_time_min"] = None
        if result.get("prediction_km"):
            conn = get_db()
            recent = conn.execute(
                "SELECT pace FROM runs WHERE user_id = ? AND pace > 0 ORDER BY date DESC, id DESC LIMIT 10",
                (user["id"],)
            ).fetchall()
            conn.close()
            if recent:
                avg_pace = sum(float(r["pace"]) for r in recent) / len(recent)
                result["predicted_time_min"] = round(result["prediction_km"] * avg_pace)
        if len(_PREDICTION_CACHE) > 5000:
            _PREDICTION_CACHE.clear()
        _PREDICTION_CACHE[user["id"]] = (key, result)
        return jsonify(result)
    except Exception as e:
        app.logger.error(f"Error predicting next run: {e}")
        return jsonify({"error": "Failed to predict next run"}), 500


@app.route("/api/progress-data")
def api_progress_data():
    if not require_login():
        return {"error": "Unauthorized"}, 401
    
    user = get_current_user()
    range_type = request.args.get("range", "week")  # week, month, year
    
    conn = get_db()
    today = get_today()
    
    if range_type == "week":
        # Last 7 days (Mon-Sun) - only up to today
        start_date, _ = get_current_week_range(today)  # Current Monday
        labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        data = [0.0] * 7
        
        runs = conn.execute(
            "SELECT date, SUM(distance_km) as total FROM runs WHERE user_id = ? AND date >= ? AND date <= ? GROUP BY date",
            (user["id"], start_date.strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d"))
        ).fetchall()
        
        for run in runs:
            run_date = datetime.strptime(str(run["date"])[:10], "%Y-%m-%d")
            # Only include dates up to today
            if run_date.date() <= today:
                day_index = run_date.weekday()
                if 0 <= day_index < 7:
                    data[day_index] = round(run["total"], 2)
    
    elif range_type == "month":
        # Current month daily - only up to today
        start_date, end_date = get_current_month_range(today)
        num_days = end_date.day
        
        labels = [str(i) for i in range(1, num_days + 1)]
        data = [0.0] * num_days
        
        runs = conn.execute(
            "SELECT date, SUM(distance_km) as total FROM runs WHERE user_id = ? AND date >= ? AND date <= ? GROUP BY date",
            (user["id"], start_date.strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d"))
        ).fetchall()
        
        for run in runs:
            run_date = datetime.strptime(str(run["date"])[:10], "%Y-%m-%d")
            # Only include dates up to today
            if run_date.date() <= today:
                day_index = run_date.day - 1
                if 0 <= day_index < num_days:
                    data[day_index] = round(run["total"], 2)
    
    elif range_type == "year":
        # Current year monthly - only up to current month
        start_date = today.replace(month=1, day=1)
        labels = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        data = [0.0] * 12
        
        runs = conn.execute(
            "SELECT date, SUM(distance_km) as total FROM runs WHERE user_id = ? AND date >= ? AND date <= ? GROUP BY date",
            (user["id"], start_date.strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d"))
        ).fetchall()
        
        for run in runs:
            run_date = datetime.strptime(str(run["date"])[:10], "%Y-%m-%d")
            # Only include dates up to today
            if run_date.date() <= today:
                month_index = run_date.month - 1
                if 0 <= month_index < 12:
                    data[month_index] += run["total"]
        
        data = [round(d, 2) for d in data]
    
    else:
        conn.close()
        return {"error": "Invalid range"}, 400
    
    # Calculate stats
    total = sum(data)
    active_days = sum(1 for d in data if d > 0)
    average = round(total / active_days, 2) if active_days > 0 else 0
    best = max(data) if data else 0
    
    conn.close()
    
    return {
        "labels": labels,
        "data": data,
        "stats": {
            "total": round(total, 2),
            "average": average,
            "best": best,
            "active_days": active_days
        }
    }


@app.route("/api/analytics/monthly-comparison")
def api_monthly_comparison():
    """Weekly-bucketed distance for this month vs last month."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    user = get_current_user()
    conn = get_db()
    now = datetime.now()

    # --- Date ranges ---
    # This month: 1st of current month → today
    this_month_start = now.replace(day=1)
    this_month_end   = now

    # Last month: 1st of previous month → last day of previous month
    last_month_end   = this_month_start - timedelta(days=1)
    last_month_start = last_month_end.replace(day=1)

    param = "%s" if USE_PG else "?"

    def fetch_runs(start, end):
        return conn.execute(
            f"SELECT date, SUM(distance_km) as total FROM runs "
            f"WHERE user_id = {param} AND date >= {param} AND date <= {param} "
            f"GROUP BY date ORDER BY date",
            (user["id"], start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"))
        ).fetchall()

    def bucket_by_week(runs, month_start, num_days):
        """Aggregate runs into calendar-week buckets (days 1-7, 8-14, 15-21, 22-28, 29+)."""
        weeks = [0.0, 0.0, 0.0, 0.0, 0.0]
        for r in runs:
            d = datetime.strptime(str(r["date"])[:10], "%Y-%m-%d")
            week_idx = min((d.day - 1) // 7, 4)
            weeks[week_idx] += r["total"]
        # Only return buckets that fall within the month's days
        used = (num_days - 1) // 7 + 1
        return [round(w, 2) for w in weeks[:used]]

    def make_labels(month_start, month_abbr, num_days):
        """Generate 'Mon D1\u2013D2' labels for each week bucket."""
        labels = []
        starts = [1, 8, 15, 22, 29]
        for s in starts:
            if s > num_days:
                break
            e = min(s + 6, num_days)
            labels.append(f"{month_abbr} {s}\u2013{e}")
        return labels

    days_this = (now - this_month_start).days + 1
    days_last = last_month_end.day

    this_runs = fetch_runs(this_month_start, this_month_end)
    last_runs = fetch_runs(last_month_start, last_month_end)

    this_weeks = bucket_by_week(this_runs, this_month_start, days_this)
    last_weeks = bucket_by_week(last_runs, last_month_start, days_last)

    # Align lengths
    max_len = max(len(this_weeks), len(last_weeks))
    this_weeks += [0.0] * (max_len - len(this_weeks))
    last_weeks += [0.0] * (max_len - len(last_weeks))

    # Use current month's date-range labels (the x-axis represents calendar position)
    this_month_abbr = now.strftime("%b")
    labels = make_labels(this_month_start, this_month_abbr, days_this)
    # Pad labels if last month had more weeks
    while len(labels) < max_len:
        labels.append(f"Wk {len(labels)+1}")

    this_total = round(sum(this_weeks), 2)
    last_total = round(sum(last_weeks), 2)
    delta      = round(this_total - last_total, 2)

    this_month_name = now.strftime("%B")
    last_month_name = last_month_end.strftime("%B")

    conn.close()

    return jsonify({
        "labels":          labels,
        "this_month":      this_weeks,
        "last_month":      last_weeks,
        "this_month_name": this_month_name,
        "last_month_name": last_month_name,
        "this_total":      this_total,
        "last_total":      last_total,
        "delta":           delta,
    })


@app.route("/api/analytics/pace-trend")
def api_pace_trend():
    """Average pace per run for the last 90 days, for trend analysis."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    user = get_current_user()
    conn = get_db()
    now = datetime.now()
    since = (now - timedelta(days=90)).strftime("%Y-%m-%d")

    param = "%s" if USE_PG else "?"

    runs = conn.execute(
        f"SELECT date, AVG(pace) as avg_pace, SUM(distance_km) as total_km "
        f"FROM runs WHERE user_id = {param} AND date >= {param} "
        f"GROUP BY date ORDER BY date",
        (user["id"], since)
    ).fetchall()

    if not runs:
        conn.close()
        return jsonify({"labels": [], "paces": [], "trend": []})

    labels = []
    paces  = []
    for r in runs:
        d = datetime.strptime(str(r["date"])[:10], "%Y-%m-%d")
        labels.append(d.strftime("%d %b"))
        paces.append(round(float(r["avg_pace"]), 2))

    # Linear regression for trend line
    n = len(paces)
    if n >= 2:
        xs = list(range(n))
        mean_x = sum(xs) / n
        mean_y = sum(paces) / n
        num   = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, paces))
        denom = sum((x - mean_x) ** 2 for x in xs)
        slope     = num / denom if denom else 0
        intercept = mean_y - slope * mean_x
        trend = [round(slope * x + intercept, 2) for x in xs]
    else:
        slope = 0
        trend = paces[:]

    improving = (trend[-1] < trend[0]) if len(trend) >= 2 else True

    # Magnitude of the trend: slope in sec/km across the full date range
    # slope is in pace-units/run-index; convert to sec/km improvement over the span
    slope_sec_per_km = round(slope * 60, 2) if n >= 2 else 0  # negative = improving

    conn.close()

    return jsonify({
        "labels":           labels,
        "paces":            paces,
        "trend":            trend,
        "improving":        improving,
        "n":                n,
        "slope_sec_per_km": slope_sec_per_km,  # neg = faster per run, pos = slower
    })


@app.route("/api/analytics/insights")
def api_analytics_insights():
    """Generate personalized running insights from the user's existing run data."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    user = get_current_user()
    conn = get_db()
    param = "%s" if USE_PG else "?"

    from utils.dates import get_current_month_range, get_previous_month_range, get_today

    today = get_today()
    curr_start, curr_end = get_current_month_range(today)
    prev_start, prev_end = get_previous_month_range(today)

    # Fetch this month's runs
    this_month_runs = conn.execute(
        f"SELECT date, distance_km, pace, time_min FROM runs "
        f"WHERE user_id = {param} AND date >= {param} AND date <= {param}",
        (user["id"], curr_start.strftime("%Y-%m-%d"), curr_end.strftime("%Y-%m-%d"))
    ).fetchall()

    # Fetch previous month's runs
    prev_month_runs = conn.execute(
        f"SELECT date, distance_km, pace, time_min FROM runs "
        f"WHERE user_id = {param} AND date >= {param} AND date <= {param}",
        (user["id"], prev_start.strftime("%Y-%m-%d"), prev_end.strftime("%Y-%m-%d"))
    ).fetchall()

    # Fetch all-time runs
    all_runs = conn.execute(
        f"SELECT date, distance_km, pace, time_min FROM runs "
        f"WHERE user_id = {param}",
        (user["id"],)
    ).fetchall()

    conn.close()

    insights = []

    # --- INSIGHT: Getting Faster ---
    # Threshold: >=2 runs in BOTH current and previous month
    # Reuses: pace column (same as pace-trend endpoint AVG(pace))
    if len(this_month_runs) >= 2 and len(prev_month_runs) >= 2:
        curr_paces = [float(r["pace"]) for r in this_month_runs if r["pace"] and float(r["pace"]) > 0]
        prev_paces = [float(r["pace"]) for r in prev_month_runs if r["pace"] and float(r["pace"]) > 0]
        if len(curr_paces) >= 2 and len(prev_paces) >= 2:
            avg_curr_pace = sum(curr_paces) / len(curr_paces)
            avg_prev_pace = sum(prev_paces) / len(prev_paces)
            if avg_prev_pace > 0:
                pace_change_pct = ((avg_prev_pace - avg_curr_pace) / avg_prev_pace) * 100
                if pace_change_pct > 0:
                    insights.append({
                        "icon": "🔥",
                        "title": "Getting Faster",
                        "description": f"Your average pace has improved by {pace_change_pct:.1f}% compared with last month."
                    })
                elif pace_change_pct < -1:
                    insights.append({
                        "icon": "🐢",
                        "title": "Pace Change",
                        "description": f"Your average pace is {abs(pace_change_pct):.1f}% slower than last month. Recovery weeks are normal!"
                    })

    # --- INSIGHT: Distance Growth ---
    # Threshold: >=2 runs in BOTH current and previous month
    # Reuses: SUM(distance_km) — same aggregation as monthly-comparison endpoint
    if len(this_month_runs) >= 2 and len(prev_month_runs) >= 2:
        curr_total_km = sum(float(r["distance_km"]) for r in this_month_runs)
        prev_total_km = sum(float(r["distance_km"]) for r in prev_month_runs)
        delta_km = curr_total_km - prev_total_km
        if delta_km > 0:
            insights.append({
                "icon": "📈",
                "title": "Distance Growth",
                "description": f"You've run {delta_km:.1f} km more than last month so far."
            })
        elif delta_km < 0 and prev_total_km > 0:
            insights.append({
                "icon": "📉",
                "title": "Distance Change",
                "description": f"You've run {abs(delta_km):.1f} km less than last month so far."
            })

    # --- INSIGHT: Consistency (active days this month) ---
    # Threshold: >=1 run this month
    # Reuses: COUNT(DISTINCT date) — same as heatmap/progress active-days stat
    if len(this_month_runs) >= 1:
        active_days = len(set(r["date"] for r in this_month_runs))
        insights.append({
            "icon": "📅",
            "title": "Consistency",
            "description": f"You've been active on {active_days} day{'s' if active_days != 1 else ''} this month."
        })

    # --- INSIGHT: Typical Run ---
    # Threshold: >=1 run all-time
    # Reuses: AVG(distance_km) — same basis as progress stat-average
    if len(all_runs) >= 1:
        avg_distance = sum(float(r["distance_km"]) for r in all_runs) / len(all_runs)
        insights.append({
            "icon": "🏃",
            "title": "Your Typical Run",
            "description": f"Your average run distance is {avg_distance:.1f} km."
        })

    # --- INSIGHT: Favorite Running Day ---
    # Threshold: >=5 total logged runs
    # Reuses: date column — same as heatmap day-of-week distribution
    if len(all_runs) >= 5:
        from collections import Counter
        day_counts = Counter()
        day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        for r in all_runs:
            d = datetime.strptime(str(r["date"])[:10], "%Y-%m-%d")
            day_counts[d.weekday()] += 1
        most_common_day = day_counts.most_common(1)[0]
        insights.append({
            "icon": "🗓️",
            "title": "Favorite Running Day",
            "description": f"{day_names[most_common_day[0]]} is your most active running day."
        })

    # --- INSIGHT: Best Performance ---
    # Threshold: >=1 run with a valid pace
    # Reuses: MIN(pace) — same as pace-trend / personal-bests logic
    valid_paces = [float(r["pace"]) for r in all_runs if r["pace"] and float(r["pace"]) > 0]
    if len(valid_paces) >= 1:
        best_pace = min(valid_paces)
        pace_min = int(best_pace)
        pace_sec = int((best_pace - pace_min) * 60)
        insights.append({
            "icon": "⚡",
            "title": "Best Performance",
            "description": f"Your fastest recorded pace is {pace_min}:{pace_sec:02d} min/km."
        })

    return jsonify({"insights": insights})


@app.route("/api/training-load", methods=["GET"])
@limiter.limit("20 per hour")
def api_training_load():
    """Return the user's Acute:Chronic Workload Ratio (ACWR) and 8-week series."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    user = get_current_user()
    conn = get_db()
    param = "%s" if USE_PG else "?"

    rows = conn.execute(
        f"SELECT date, distance_km, time_min FROM runs WHERE user_id = {param}",
        (user["id"],),
    ).fetchall()
    conn.close()

    runs = [
        {"date": str(r["date"])[:10], "distance_km": r["distance_km"], "time_min": r["time_min"]}
        for r in rows
    ]

    from services.training_load import compute_training_load
    from datetime import date as _date

    result = compute_training_load(runs, _date.today())
    return jsonify(result), 200


@app.route("/api/personal-bests", methods=["GET"])
def api_personal_bests():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    
    user = get_current_user()
    conn = get_db()
    runs = conn.execute("SELECT * FROM runs WHERE user_id = ?", (user["id"],)).fetchall()
    conn.close()
    return jsonify({kind: dict(run) if run else None for kind, run in pick_personal_bests(runs).items()})
