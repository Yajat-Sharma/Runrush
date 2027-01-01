"""The admin dashboard and admin notifications."""

import os
from datetime import date, datetime, timedelta

from flask import flash, jsonify, redirect, render_template, request, url_for

from core import app, get_current_user, get_user_role, log_activity, require_login
from db import get_db
from utils.decorators import admin_required, login_required


@app.route("/admin")
def admin_dashboard():
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    role = get_user_role(user)
    
    if role not in ["admin", "moderator"]:
         return render_template("403.html"), 403

    conn = get_db()
    
    # Get all users with aggregated statistics
    users_query = """
        WITH run_counts AS (
            SELECT user_id, COUNT(id) as total_runs
            FROM runs
            GROUP BY user_id
        )
        SELECT u.*, 
               COALESCE(rc.total_runs, 0) as total_runs,
               COALESCE(s.total_distance_km, 0.0) as total_km
        FROM users u
        LEFT JOIN run_counts rc ON u.id = rc.user_id
        LEFT JOIN user_stats s ON u.id = s.user_id
        ORDER BY u.last_login DESC
    """
    # Convert Row objects to dicts so they are mutable if needed, though jinja handles dict-like Rows.
    # In sqlite it returns sqlite3.Row, in psycopg it returns dict.
    users = conn.execute(users_query).fetchall()
    
    # Stats: Total Users
    total_users = len(users)
    
    # Stats: Active Users (last 7 days)
    cutoff = datetime.now() - timedelta(days=7)
    active_users = 0
    for u in users:
        if u["last_login"]:
            try:
                # Format match: YYYY-MM-DD HH:MM:SS
                if datetime.strptime(str(u["last_login"])[:19], "%Y-%m-%d %H:%M:%S") >= cutoff:
                    active_users += 1
            except:
                pass

    # Stats: Total KM (platform wide)
    total_km_row = conn.execute("SELECT SUM(distance_km) AS total_km FROM runs").fetchone()
    total_km = round(total_km_row["total_km"] or 0, 1)

    # Activity Logs (Limit 20)
    logs = conn.execute("""
        SELECT a.action, a.details, a.timestamp, u.username 
        FROM activity_logs a 
        LEFT JOIN users u ON a.user_id = u.id 
        ORDER BY a.id DESC LIMIT 20
    """).fetchall()

    conn.close()
    
    return render_template(
        "admin.html",
        users=users,
        role=role,
        total_users=total_users,
        active_users=active_users,
        total_km=total_km,
        logs=logs,
        theme=user["theme"] or "system"
    )


@app.route("/admin/user/<int:user_id>/<action>", methods=["POST"])
def admin_user_action(user_id, action):
    if not require_login():
        return redirect(url_for("login"))
        
    current_user = get_current_user()
    current_role = get_user_role(current_user)
    
    # Permissions
    if current_role not in ["admin", "moderator"]:
         return render_template("403.html"), 403
         
    # Moderators cannot delete
    if action == "delete" and current_role != "admin":
         return render_template("403.html"), 403

    conn = get_db()
    
    # Protect Super Admin from being touched
    target_user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if target_user:
        target_role = get_user_role(target_user)
        # Cannot modify admins unless you are an admin
        # Ideally, Super Admin (ENV) shouldn't be touched by DB admins either, but simple logic for now:
        # Don't let moderators touch admins
        if target_role == "admin" and current_role != "admin":
             conn.close()
             return render_template("403.html"), 403
        
        # Super Admin Env Check (Immutable)
        admin_id_env = os.environ.get("ADMIN_USER_ID")
        if str(user_id) == str(admin_id_env):
             conn.close()
             # Flash message ideal here, but simpler to just redirect
             return redirect(url_for("admin_dashboard"))

        if action == "block":
            conn.execute("UPDATE users SET status = 'blocked' WHERE id = ?", (user_id,))
            log_activity(current_user["id"], "BLOCK_USER", f"Blocked user {target_user['username']}")
            flash(f"User {target_user['username']} has been blocked.", "warning")

        elif action == "unblock":
            conn.execute("UPDATE users SET status = 'active' WHERE id = ?", (user_id,))
            log_activity(current_user["id"], "UNBLOCK_USER", f"Unblocked user {target_user['username']}")
            flash(f"User {target_user['username']} has been unblocked.", "success")

        elif action == "promote":
            # Only Admin can promote
            if current_role == "admin":
                conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
                log_activity(current_user["id"], "PROMOTE_USER", f"Promoted {target_user['username']} to admin")
                flash(f"User {target_user['username']} promoted to Admin.", "success")

        elif action == "demote":
            # Only Admin can demote
            if current_role == "admin":
                conn.execute("UPDATE users SET role = 'user' WHERE id = ?", (user_id,))
                log_activity(current_user["id"], "DEMOTE_USER", f"Demoted {target_user['username']} to user")
                flash(f"User {target_user['username']} demoted to User.", "info")
        
        elif action == "delete":
            from services.account_service import delete_account_data
            delete_account_data(conn, user_id)
            log_activity(current_user["id"], "DELETE_USER", f"Deleted user {target_user['username']}")
            flash(f"User {target_user['username']} deleted permanently.", "danger")

        conn.commit()
    
    conn.close()
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/user/<int:target_user_id>/analytics")
def admin_user_analytics(target_user_id):
    """Admin-only: returns full stats, charts, badges for a specific user as JSON."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    current_user = get_current_user()
    role = get_user_role(current_user)
    if role not in ["admin", "moderator"]:
        return jsonify({"error": "Forbidden"}), 403

    conn = get_db()
    target = conn.execute("SELECT * FROM users WHERE id = ?", (target_user_id,)).fetchone()
    if not target:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    stats = conn.execute("SELECT * FROM user_stats WHERE user_id = ?", (target_user_id,)).fetchone()
    runs  = conn.execute(
        "SELECT * FROM runs WHERE user_id = ? ORDER BY date DESC", (target_user_id,)
    ).fetchall()

    total_runs = len(runs)
    total_km   = sum(r["distance_km"] for r in runs)
    total_cal  = sum(r["calories"]    for r in runs)
    avg_pace   = (sum(r["pace"] for r in runs) / total_runs) if total_runs > 0 else 0

    # Monthly breakdown – last 6 months (no external deps needed)
    today      = date.today()
    month_names = ["Jan","Feb","Mar","Apr","May","Jun",
                   "Jul","Aug","Sep","Oct","Nov","Dec"]
    monthly_data   = {}
    monthly_ordered = []
    for i in range(5, -1, -1):
        total_months = today.year * 12 + today.month - 1 - i
        y = total_months // 12
        m = total_months % 12 + 1
        key = f"{y}-{m:02d}"
        monthly_data[key]    = 0.0
        monthly_ordered.append((key, f"{month_names[m-1]} '{str(y)[2:]}"))

    for r in runs:
        try:
            key = r["date"][:7]   # "YYYY-MM"
            if key in monthly_data:
                monthly_data[key] += r["distance_km"]
        except Exception:
            pass

    monthly_labels = [lbl  for _, lbl in monthly_ordered]
    monthly_values = [round(monthly_data[key], 2) for key, _ in monthly_ordered]

    # Run-type breakdown
    run_type_breakdown = {}
    for r in runs:
        rt = r["run_type"] or "easy"
        run_type_breakdown[rt] = run_type_breakdown.get(rt, 0) + 1

    # Badges
    badges = conn.execute(
        """
        SELECT b.key as badge_key, ub.unlocked_at 
        FROM user_badges ub 
        JOIN badges b ON ub.badge_id = b.id 
        WHERE ub.user_id = ? 
        ORDER BY ub.unlocked_at ASC
        """,
        (target_user_id,)
    ).fetchall()

    conn.close()

    recent_runs = [
        {
            "date":        r["date"],
            "distance_km": round(r["distance_km"], 2),
            "time_min":    round(r["time_min"], 1),
            "pace":        round(r["pace"], 2),
            "calories":    round(r["calories"], 0),
            "run_type":    r["run_type"] or "easy"
        }
        for r in runs[:10]
    ]

    return jsonify({
        "user": {
            "id":           target["id"],
            "username":     target["username"],
            "display_name": target["display_name"] or target["username"],
            "role":         get_user_role(target),
            "status":       target["status"] or "active",
            "last_login":   target["last_login"],
        },
        "stats": {
            "total_runs":     total_runs,
            "total_km":       round(total_km, 2),
            "total_cal":      round(total_cal, 0),
            "avg_pace":       round(avg_pace, 2),
            "current_streak": stats["current_streak"] if stats else 0,
            "best_streak":    stats["best_streak"]    if stats else 0,
        },
        "monthly_chart": {"labels": monthly_labels, "values": monthly_values},
        "run_type_breakdown": run_type_breakdown,
        "badges":      [{"key": b["badge_key"], "unlocked_at": b["unlocked_at"]} for b in badges],
        "recent_runs": recent_runs
    })


@app.route("/admin/notifications")
@login_required
@admin_required
def admin_notifications_page():
    user = get_current_user()
    return render_template("admin_notifications.html", user=user, theme=user["theme"] or "system")


@app.route("/api/admin/notifications", methods=["GET"])
@login_required
@admin_required
def get_admin_notifications():
    conn = get_db()
    rows = conn.execute(
        "SELECT n.*, u.username as creator_username FROM notifications n "
        "LEFT JOIN users u ON n.created_by = u.id ORDER BY n.created_at DESC LIMIT 100"
    ).fetchall()
    conn.close()
    return jsonify({"notifications": [dict(r) for r in rows]})


@app.route("/api/admin/notifications", methods=["POST"])
@login_required
@admin_required
def create_admin_notification():
    user = get_current_user()
    data = request.json
    title = data.get("title", "").strip()
    message = data.get("message", "").strip()
    notif_type = data.get("type", "SYSTEM")
    audience_type = data.get("audience_type", "EVERYONE")
    target_username = data.get("target_username")

    if not title or not message:
        return jsonify({"error": "Title and message are required"}), 400

    conn = get_db()
    from db import USE_PG
    try:
        if USE_PG:
            cur = conn.execute(
                "INSERT INTO notifications (title, message, type, created_by, audience_type) "
                "VALUES (?, ?, ?, ?, ?) RETURNING id",
                (title, message, notif_type, user["id"], audience_type)
            )
            notif_id = cur.fetchone()["id"]
        else:
            cur = conn.execute(
                "INSERT INTO notifications (title, message, type, created_by, audience_type) "
                "VALUES (?, ?, ?, ?, ?)",
                (title, message, notif_type, user["id"], audience_type)
            )
            notif_id = cur._cursor.lastrowid if hasattr(cur, '_cursor') else cur.lastrowid
            
        if audience_type == "SPECIFIC_USER" and target_username:
            conn.execute(
                "INSERT INTO user_notifications (notification_id, user_id) "
                "SELECT ?, id FROM users WHERE username = ?",
                (notif_id, target_username)
            )
        else:
            conn.execute(
                "INSERT INTO user_notifications (notification_id, user_id) "
                "SELECT ?, id FROM users WHERE COALESCE(status, 'active') = 'active'",
                (notif_id,)
            )
        conn.commit()
    except Exception:
        conn.rollback()
        app.logger.exception("Request failed")
        return jsonify({"error": "Something went wrong. Please try again."}), 500
    finally:
        conn.close()
        
    return jsonify({"success": True, "message": "Notification sent successfully"})
