"""Logging, listing, editing, deleting and exporting runs, and their GPS routes."""

import csv
import hashlib
import io
import json
from datetime import datetime, timedelta

from flask import flash, jsonify, make_response, redirect, render_template, request, session, url_for

from core import app, get_current_user, log_activity, require_login
from db import get_db
from extensions import csrf
from services.privacy_service import default_run_private, privacy_choice
from services.run_service import (
    after_run_changed, after_run_saved, calc_stats, clean_run_type, DEFAULT_WEIGHT,
    generate_run_insight, runner_weight, save_run,
)
from utils.dates import get_today
from utils.validators import gps_points, validate_run, validate_run_date, ValidationError


@app.route("/add", methods=["POST"])
def add_run():
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    try:
        # Demo Mode Enforcement:
        # Demo runs are simulated and must NEVER be stored in the database or ranked.
        is_demo = (
            request.form.get("is_demo") in ("1", "true", "True", True)
            or request.form.get("demo") in ("1", "true", "True", True)
            or request.form.get("demo_mode") in ("1", "true", "True", True)
        )
        if is_demo:
            log_activity(user["id"], "DEMO_RUN_REJECTED", "Rejected attempt to save demo run on server")
            if (
                request.headers.get("X-Requested-With") == "XMLHttpRequest"
                or request.is_json
                or "application/json" in request.headers.get("Accept", "")
            ):
                return jsonify({"error": "Demo runs are simulated and cannot be saved or ranked.", "saved": False}), 400
            flash("Demo runs cannot be saved to history.", "warning")
            return redirect(url_for("index"))

        date_str = request.form.get("date", "").strip()
        distance_str = request.form.get("distance", "").strip()
        time_str = request.form.get("time", "").strip()
        # Feature: Friend Mentions — truncate notes to 500 chars to prevent abuse
        notes = request.form.get("notes", "").strip()[:500]
        run_type = clean_run_type(request.form.get("run_type"))

        try:
            date_str = validate_run_date(date_str) if date_str else datetime.now().strftime("%Y-%m-%d")
            distance, time_min = validate_run(distance_str, time_str)
        except ValidationError as err:
            log_activity(user["id"], "VALIDATION_FAIL", f"{err} ({date_str[:20]}, {distance_str[:20]} km, {time_str[:20]} min)")
            flash(str(err), "danger")
            return redirect(url_for("index"))

        # Double-tap guard: the same run submitted again within 2 minutes is the
        # same run (slow saves make people press "Log Run" twice) — don't store it twice
        recent_cutoff = (datetime.now() - timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M:%S")
        dup_conn = get_db()
        duplicate = dup_conn.execute(
            """
            SELECT id FROM runs
            WHERE user_id = ? AND substr(CAST(date AS TEXT), 1, 10) = ? AND ABS(distance_km - ?) < 0.001 AND ABS(time_min - ?) < 0.001
              AND created_at >= ?
            ORDER BY id DESC LIMIT 1
            """,
            (user["id"], date_str[:10], distance, time_min, recent_cutoff),
        ).fetchone()
        dup_conn.close()
        if duplicate:
            log_activity(user["id"], "RUN_DUPLICATE_SKIPPED", f"Ignored repeat submit of run {duplicate['id']}")
            flash("Run logged! 🎉", "success")
            return redirect(url_for("index", open=duplicate["id"]))

        pace, calories = calc_stats(distance, time_min, runner_weight(user))
        try:
            insight = generate_run_insight(user["id"], distance, pace, calories)
        except Exception:
            insight = "Great run logged! Keep up the effort! 🏃"

        # ── Auto-fetch weather for this run ─────────────────────────────────────
        weather = None
        if "home_latitude" in user.keys() and "home_longitude" in user.keys() and user["home_latitude"] and user["home_longitude"]:
            try:
                from services.weather_service import fetch_weather
                weather = fetch_weather(
                    run_date_str=date_str,
                    latitude=user["home_latitude"],
                    longitude=user["home_longitude"],
                )
            except Exception:
                weather = None  # Weather is non-critical — never block a run save
        # ─────────────────────────────────────────────────────────────────────────

        # Public/Private switch (Log Run step 4). With no choice sent, the run follows the profile.
        if "privacy_submitted" in request.form:
            is_private = 1 if request.form.get("is_private") in ("1", "true", "on") else 0
        elif "is_private" in request.form:
            is_private = 1 if str(request.form.get("is_private")).strip() in ("1", "true", "on") else 0
        else:
            is_private = default_run_private(user)

        # A run is verified only when it comes with a recorded GPS route; anything
        # the client claims about verification is ignored.
        route = None
        if request.form.get("route_json"):
            try:
                route = gps_points(json.loads(request.form["route_json"]))
            except ValueError:
                app.logger.warning("A run was saved without its route: the route could not be read")
        if not route or len(route) < 2:
            route = None

        conn = get_db()
        run_id = save_run(
            conn, user, date_str, distance, time_min, is_private=is_private, insight=insight,
            run_type=run_type, notes=notes or None, weather=weather, route=route,
        )
        conn.commit()
        conn.close()

        outcome = after_run_saved(user, run_id, date_str, distance, is_private)
        if outcome["new_badges"]:
            session['new_badges'] = outcome["new_badges"]
        matched_info = outcome["matched_workout"]
        log_activity(user["id"], "RUN_ADDED", f"Added run: {distance}km in {time_min}min")
        if matched_info:
            flash(f"Run logged! Matched with {matched_info.get('workout_day')} {matched_info.get('workout_type')} [COMPLETED]!", "success")
        else:
            flash("Run logged! 🎉", "success")

    except Exception:
        import traceback
        print("CRITICAL ERROR IN /add:", traceback.format_exc())
        flash("Something went wrong while saving your run. Please try again.", "danger")

    return redirect(url_for("index", open=run_id)) if 'run_id' in locals() and run_id else redirect(url_for("index"))


@app.route("/api/run/<int:run_id>/route", methods=["POST"])
def save_run_route(run_id):
    """Save GPS route coordinates for a live-tracked run."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    try:
        data = request.get_json(silent=True) or {}
        route = gps_points(data.get("route"))
        total_distance_km = data.get("total_distance_km")
        if not route:
            return jsonify({"error": "No route data"}), 400
        # Verify run belongs to this user
        conn = get_db()
        run = conn.execute(
            "SELECT id FROM runs WHERE id = ? AND user_id = ?", (run_id, user["id"])
        ).fetchone()
        if not run:
            conn.close()
            return jsonify({"error": "Run not found"}), 404
        import json as _json
        conn.execute("DELETE FROM run_routes WHERE run_id = ?", (run_id,))
        conn.execute(
            "INSERT INTO run_routes (run_id, route_json, total_distance_km) VALUES (?, ?, ?)",
            (run_id, _json.dumps(route), total_distance_km)
        )
        if len(route) >= 2:
            conn.execute("UPDATE runs SET verification_status = 'verified' WHERE id = ? AND user_id = ?", (run_id, user["id"]))
        conn.commit()
        conn.close()
        return jsonify({"ok": True})
    except Exception:
        import traceback
        print("[route save error]", traceback.format_exc())
        return jsonify({"error": "Server error"}), 500


@app.route("/api/run/<int:run_id>/route", methods=["GET"])
def get_run_route(run_id):
    """Return stored GPS route for a run."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    try:
        import json as _json
        conn = get_db()
        row = conn.execute(
            """SELECT rr.route_json, rr.total_distance_km
               FROM run_routes rr
               JOIN runs r ON r.id = rr.run_id
               WHERE rr.run_id = ? AND r.user_id = ?""",
            (run_id, user["id"])
        ).fetchone()
        conn.close()
        if not row:
            return jsonify({"error": "No route found"}), 404
        route = _json.loads(row["route_json"]) if isinstance(row["route_json"], str) else row["route_json"]
        return jsonify({"route": route, "total_distance_km": row["total_distance_km"]})
    except Exception:
        import traceback
        print("[route get error]", traceback.format_exc())
        return jsonify({"error": "Server error"}), 500


@app.route("/api/run/<int:run_id>/route", methods=["DELETE"])
def delete_run_route(run_id):
    """Delete stored GPS route coordinates for a specific run while keeping run metrics intact."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    try:
        conn = get_db()
        run = conn.execute(
            "SELECT id FROM runs WHERE id = ? AND user_id = ?", (run_id, user["id"])
        ).fetchone()
        if not run:
            conn.close()
            return jsonify({"error": "Run not found"}), 404
        conn.execute("DELETE FROM run_routes WHERE run_id = ?", (run_id,))
        conn.commit()
        conn.close()
        log_activity(user["id"], "DELETE_ROUTE", f"Deleted GPS route for run #{run_id}")
        return jsonify({"success": True, "message": "GPS route data deleted successfully."}), 200
    except Exception:
        app.logger.exception("Failed to delete route.")
        return jsonify({"error": "Failed to delete route."}), 500


@app.route("/api/user/delete-gps-data", methods=["POST", "DELETE"])
def delete_all_user_gps_data():
    """Delete all stored GPS route coordinates across all runs for the authenticated user and clear home coordinates."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    try:
        conn = get_db()
        conn.execute(
            "DELETE FROM run_routes WHERE run_id IN (SELECT id FROM runs WHERE user_id = ?)",
            (user["id"],)
        )
        conn.execute(
            "UPDATE users SET home_latitude = NULL, home_longitude = NULL, home_city = NULL WHERE id = ?",
            (user["id"],)
        )
        conn.commit()
        conn.close()
        log_activity(user["id"], "DELETE_ALL_GPS", "User deleted all GPS route and location history")
        return jsonify({"success": True, "message": "All GPS route data and location history have been deleted."}), 200
    except Exception:
        app.logger.exception("Failed to delete GPS data.")
        return jsonify({"error": "Failed to delete GPS data."}), 500


@app.route("/api/run/<int:run_id>/privacy", methods=["POST"])
def toggle_run_privacy(run_id):
    """Toggle or set privacy on a run (is_private: 1 = private, 0 = public). Runs default to private."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    conn = get_db()
    run = conn.execute(
        "SELECT id, is_private FROM runs WHERE id = ? AND user_id = ?",
        (run_id, user["id"])
    ).fetchone()
    if not run:
        conn.close()
        return jsonify({"error": "Run not found"}), 404

    if "is_private" in data:
        new_val = 1 if data["is_private"] else 0
    else:
        current_val = run["is_private"] if run["is_private"] is not None else 1
        new_val = 0 if current_val == 1 else 1

    conn.execute(
        "UPDATE runs SET is_private = ? WHERE id = ? AND user_id = ?",
        (new_val, run_id, user["id"])
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True, "run_id": run_id, "is_private": new_val}), 200


@app.route("/api/voice-quick-log", methods=["POST"])
def voice_quick_log():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "No user"}), 401
    try:
        data = request.get_json(silent=True) or {}
        try:
            distance, time_min = validate_run(data.get("distance"), data.get("time_minutes"))
        except ValidationError as err:
            return jsonify({"error": str(err)}), 400
        pace = round(time_min / distance, 2)
        weight = user["weight"] or 70.0
        calories = round(0.7 * weight * distance, 0)
        conn = get_db()
        today = datetime.now().strftime("%Y-%m-%d")
        is_private = default_run_private(user)
        run_id = save_run(conn, user, today, distance, time_min, is_private=is_private,
                          notes="Voice quick log", calories=int(calories))
        conn.commit()
        conn.close()
        outcome = after_run_saved(user, run_id, today, distance, is_private)
        if outcome["new_badges"]:
            session['new_badges'] = outcome["new_badges"]
        return jsonify({"success": True, "run_id": run_id, "pace": pace, "calories": int(calories)})
    except Exception:
        app.logger.exception("Request failed")
        return jsonify({"error": "Something went wrong. Please try again."}), 500


@app.route("/api/sync-run", methods=["POST"])
@csrf.exempt  # Called by the Service Worker offline background-sync queue; cannot carry a CSRF token
def sync_offline_run():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    
    try:
        data = request.get_json()
        
        # Extract data
        temp_id = data.get('tempId')
        date_str = data.get('date', '').strip()
        distance_str = str(data.get('distance', ''))
        time_str = str(data.get('time', ''))
        notes = data.get('notes', '').strip()
        client_hash = data.get('hash', '')
        
        # Reject demo runs
        if (
            data.get("is_demo") in ("1", "true", "True", True)
            or data.get("demo") in ("1", "true", "True", True)
            or data.get("demo_mode") in ("1", "true", "True", True)
        ):
            log_activity(user["id"], "DEMO_RUN_REJECTED", f"Rejected offline sync demo run {temp_id}")
            return jsonify({"error": "Demo runs are simulated and cannot be saved.", "saved": False}), 400
        
        # Validate required fields
        if not all([temp_id, date_str, distance_str, time_str]):
            return jsonify({"error": "Missing required fields"}), 400
        
        # Hash verification for data integrity
        server_hash_data = f"{date_str}{distance_str}{time_str}"
        server_hash = hashlib.sha256(server_hash_data.encode()).hexdigest()
        
        if client_hash and client_hash != server_hash:
            log_activity(user["id"], "SYNC_FAIL", f"Hash mismatch for {temp_id}")
            return jsonify({"error": "Data integrity check failed"}), 400
        
        try:
            date_str = validate_run_date(date_str)
            distance, time_min = validate_run(distance_str, time_str)
        except ValidationError as err:
            log_activity(user["id"], "SYNC_FAIL", f"{err} ({temp_id})"[:200])
            return jsonify({"error": str(err)}), 400

        # Check for duplicate run
        conn = get_db()
        existing = conn.execute(
            "SELECT id FROM runs WHERE user_id = ? AND date = ? AND distance_km = ? AND time_min = ?",
            (user["id"], date_str, distance, time_min)
        ).fetchone()
        
        if existing:
            conn.close()
            log_activity(user["id"], "SYNC_DUPLICATE", f"Duplicate run detected: {temp_id}")
            return jsonify({"error": "Duplicate run detected"}), 409
        
        
        pace, calories = calc_stats(distance, time_min, runner_weight(user))
        
        # Generate AI insight for this run
        insight = generate_run_insight(user["id"], distance, pace, calories)

        # Feature: Friend Mentions — save notes from offline sync payload too
        notes = data.get('notes', '').strip()[:500] or None
        is_private = privacy_choice(data.get("is_private"), default_run_private(user))
        
        run_id = save_run(conn, user, date_str, distance, time_min,
                          is_private=is_private, insight=insight, notes=notes)
        conn.commit()
        conn.close()
        outcome = after_run_saved(user, run_id, date_str, distance, is_private)

        # Log successful sync
        log_activity(user["id"], "SYNC_SUCCESS", f"Synced offline run: {temp_id} -> {run_id}")
        
        return jsonify({
            "success": True,
            "runId": run_id,
            "insight": insight,
            "newBadges": outcome["new_badges"],
            "levelUp": outcome["level_up"],
            "matchedWorkout": outcome["matched_workout"],
            "message": "Run synced successfully"
        }), 200

        
    except Exception as e:
        log_activity(user["id"], "SYNC_ERROR", f"Sync exception: {str(e)}")
        app.logger.exception("Something went wrong while saving this run.")
        return jsonify({"error": "Something went wrong while saving this run."}), 500


@app.route("/delete/<int:run_id>", methods=["POST"])
def delete_run(run_id):
    if not require_login():
        return redirect(url_for("login"))

    conn = get_db()
    
    # Get run details before deletion
    run = conn.execute(
        "SELECT * FROM runs WHERE id = ? AND user_id = ?",
        (run_id, session["user_id"])
    ).fetchone()
    
    if run:
        conn.execute("DELETE FROM run_routes WHERE run_id = ?", (run_id,))
        conn.execute(
            "DELETE FROM runs WHERE id = ? AND user_id = ?",
            (run_id, session["user_id"]),
        )
        conn.commit()

        after_run_changed(session["user_id"], [run["date"]])

    conn.close()
    return redirect(url_for("index"))


def _run_ids_with_route(run_ids):
    """Which of these runs have a saved GPS route.

    Lets a run card leave the Route section out from the start, instead of
    opening with an empty one and removing it once the browser has asked.
    """
    run_ids = list(run_ids)
    if not run_ids:
        return set()
    try:
        conn = get_db()
        placeholders = ",".join("?" for _ in run_ids)
        rows = conn.execute(
            f"SELECT DISTINCT run_id FROM run_routes WHERE run_id IN ({placeholders})",
            tuple(run_ids)
        ).fetchall()
        conn.close()
        return {r["run_id"] for r in rows}
    except Exception as route_err:
        # Can't tell: keep the section, and the card checks for itself on opening
        print(f"Route lookup warning: {route_err}")
        return set(run_ids)


def _with_route_flags(run_dicts):
    """Add has_route to serialized runs (Runs tab "Load More")."""
    with_route = _run_ids_with_route(r["id"] for r in run_dicts)
    for r in run_dicts:
        r["has_route"] = r["id"] in with_route
    return run_dicts


def _with_like_counts(run_dicts):
    """Add like_count to serialized runs (Runs tab "Load More")."""
    try:
        from services.social_service import get_like_counts
        counts = get_like_counts([r["id"] for r in run_dicts])
    except Exception as like_err:
        print(f"Like counts warning: {like_err}")
        counts = {}
    for r in run_dicts:
        r["like_count"] = counts.get(r["id"], 0)
    return run_dicts


@app.route("/api/runs")
def api_runs():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()

    sort_by = request.args.get("sort", "date")
    filter_opt = request.args.get("filter", "all")
    try:
        offset = int(request.args.get("offset", 0))
        limit = int(request.args.get("limit", 15))
        if offset < 0 or limit < 0:
            raise ValueError()
        limit = min(limit, 50) # safe upper bound
    except ValueError:
        return jsonify({"error": "Invalid offset or limit"}), 400

    conn = get_db()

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
    
    # Filtering (Must match main route logic)
    filtered_runs = list(runs)
    today = get_today()
    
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
        filtered_runs = month_runs

    elif filter_opt == "5k10k":
        temp = []
        for r in runs:
            dist = r["distance_km"]
            if (4.5 <= dist <= 5.5) or (9.0 <= dist <= 11.0):
                temp.append(r)
        filtered_runs = temp
    
    conn.close()

    # Pagination
    total_count = len(filtered_runs)
    paginated = [dict(r) for r in filtered_runs[offset : offset + limit]]
    for r in paginated:
        r["date"] = str(r["date"])[:10]  # Postgres adds " 00:00:00"

    return jsonify({
        "status": "success",
        "runs": _with_route_flags(_with_like_counts(paginated)),
        "total": total_count,
        "offset": offset,
        "limit": limit
    })


@app.route("/edit/<int:run_id>", methods=["GET", "POST"])
def edit_run(run_id):
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    conn = get_db()
    run = conn.execute(
        "SELECT * FROM runs WHERE id = ? AND user_id = ?",
        (run_id, session["user_id"])
    ).fetchone()
    
    if not run:
        conn.close()
        return redirect(url_for("index"))
    
    # Handle POST request (update)
    if request.method == "POST":
        try:
            try:
                distance, time_min = validate_run(request.form.get("distance"), request.form.get("time"))
                run_date = validate_run_date(request.form.get("date"))
            except ValidationError as err:
                conn.close()
                flash(str(err), "danger")
                return redirect(url_for("edit_run", run_id=run_id))

            user_weight = user["weight"] if user["weight"] is not None else DEFAULT_WEIGHT
            pace, calories = calc_stats(distance, time_min, user_weight)
            
            # Regenerate insight with updated data
            insight = generate_run_insight(user["id"], distance, pace, calories)

            raw_private = request.form.get("is_private")
            is_private = 1 if raw_private in ("1", "true", "on") else 0

            conn.execute("""
                UPDATE runs
                SET date = ?, distance_km = ?, time_min = ?, pace = ?, calories = ?, insight = ?, is_private = ?
                WHERE id = ? AND user_id = ?
            """, (run_date, distance, time_min, pace, calories, insight, is_private, run_id, session["user_id"]))
            conn.commit()
            conn.close()

            after_run_changed(user["id"], [run["date"], run_date], run_id)

            flash("Run updated successfully!", "success")
            return redirect(url_for("index"))

        except (ValueError, TypeError):
            conn.close()
            flash("Invalid distance or time.", "danger")
            return redirect(url_for("edit_run", run_id=run_id))

    # Handle GET request (show form)
    conn.close()
    display_name = user["display_name"] or user["username"]
    user_weight = user["weight"] if user["weight"] is not None else DEFAULT_WEIGHT

    return render_template(
        "edit.html",
        run=run,
        weight=user_weight,
        username=user["username"],
        display_name=display_name,
        theme=user["theme"] or "system"
    )


@app.route("/export")
def export_runs():
    if not require_login():
        return redirect(url_for("login"))
    
    user = get_current_user()
    conn = get_db()
    runs = conn.execute(
        "SELECT date, distance_km, time_min, pace, calories, run_type FROM runs WHERE user_id = ? ORDER BY date DESC",
        (user["id"],)
    ).fetchall()
    conn.close()

    # Create CSV in memory
    si = io.StringIO()
    cw = csv.writer(si)
    cw.writerow(["Date", "Distance (km)", "Time (min)", "Pace (min/km)", "Calories", "Run Type"])
    for r in runs:
        cw.writerow([r["date"], r["distance_km"], r["time_min"], r["pace"], r["calories"], r["run_type"] or "easy"])
    
    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = "attachment; filename=runrush_history.csv"
    output.headers["Content-type"] = "text/csv"
    return output
