"""The signed-in runner's notifications."""

from datetime import datetime

from flask import jsonify, request

from core import app, get_current_user, require_login
from db import get_db


@app.route("/api/notifications", methods=["GET"])
def get_user_notifications():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    
    user = get_current_user()
    limit = min(100, max(1, request.args.get("limit", 20, type=int)))
    
    conn = get_db()
    rows = conn.execute(
        "SELECT n.id, n.title, n.message, n.type, n.created_at, un.read_at "
        "FROM user_notifications un "
        "JOIN notifications n ON un.notification_id = n.id "
        "WHERE un.user_id = ? "
        "ORDER BY n.created_at DESC LIMIT ?",
        (user["id"], limit)
    ).fetchall()
    conn.close()
    
    return jsonify({"notifications": [dict(r) for r in rows]})


@app.route("/api/notifications/unread-count", methods=["GET"])
def get_unread_count():
    if not require_login():
        return jsonify({"count": 0})
        
    user = get_current_user()
    conn = get_db()
    row = conn.execute(
        "SELECT COUNT(*) as count FROM user_notifications "
        "WHERE user_id = ? AND read_at IS NULL",
        (user["id"],)
    ).fetchone()
    conn.close()
    
    return jsonify({"count": row["count"] if row else 0})


@app.route("/api/notifications/<int:notif_id>/read", methods=["POST"])
def mark_notification_read(notif_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
        
    user = get_current_user()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    conn = get_db()
    conn.execute(
        "UPDATE user_notifications SET read_at = ? "
        "WHERE notification_id = ? AND user_id = ? AND read_at IS NULL",
        (now_str, notif_id, user["id"])
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True})


@app.route("/api/notifications/read-all", methods=["POST"])
def mark_all_notifications_read():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
        
    user = get_current_user()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    conn = get_db()
    conn.execute(
        "UPDATE user_notifications SET read_at = ? "
        "WHERE user_id = ? AND read_at IS NULL",
        (now_str, user["id"])
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True})
