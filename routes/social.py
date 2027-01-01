"""Finding, following and cheering other runners."""

from datetime import datetime

from flask import jsonify, request

from core import app, get_current_user, log_activity, require_login
from db import get_db, IntegrityError
from extensions import limiter


@app.route("/api/users/search")
def api_user_search():
    """
    Returns a list of usernames matching the query string.
    Used by the @mention autocomplete in the run notes field.
    Limits to 8 results. Excludes the current user.
    """
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    q = request.args.get("q", "").strip()
    if not q or len(q) < 1:
        return jsonify({"users": []})

    # Sanitise: only allow alphanumeric + underscore queries
    import re
    if not re.match(r'^[\w]+$', q):
        return jsonify({"users": []})

    user = get_current_user()
    conn = get_db()
    rows = conn.execute(
        """
        SELECT username, display_name
        FROM users
        WHERE username LIKE ?
          AND id != ?
          AND COALESCE(status, 'active') = 'active'
        ORDER BY username ASC
        LIMIT 8
        """,
        (q + "%", user["id"])
    ).fetchall()
    conn.close()

    return jsonify({
        "users": [
            {
                "username": row["username"],
                "display_name": row["display_name"] or row["username"]
            }
            for row in rows
        ]
    })


@app.route("/follow/<username>", methods=["POST"])
def follow_user(username):
    """Follow another runner."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    target = conn.execute(
        "SELECT id, username, display_name FROM users WHERE username = ? AND COALESCE(status, 'active') = 'active'",
        (username,)
    ).fetchone()

    if not target:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    if target["id"] == user["id"]:
        conn.close()
        return jsonify({"error": "Cannot follow yourself"}), 400

    try:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO friends (follower_id, followed_id, created_at) VALUES (?, ?, ?)",
            (user["id"], target["id"], now_str)
        )
        conn.commit()
        conn.close()
        log_activity(user["id"], "FOLLOW", f"Followed {username}")
        try:
            from services.social_service import notify_new_follower
            notify_new_follower(user, target["id"])
        except Exception as notif_err:
            print(f"Follow notification warning: {notif_err}")
        return jsonify({"success": True, "following": True}), 200
    except IntegrityError:
        conn.close()
        return jsonify({"success": True, "following": True, "note": "Already following"}), 200


@app.route("/unfollow/<username>", methods=["POST"])
def unfollow_user(username):
    """Unfollow a runner."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401

    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    target = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if not target:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    conn.execute(
        "DELETE FROM friends WHERE follower_id = ? AND followed_id = ?",
        (user["id"], target["id"])
    )
    conn.commit()
    conn.close()
    log_activity(user["id"], "UNFOLLOW", f"Unfollowed {username}")
    return jsonify({"success": True, "following": False}), 200


@app.route("/api/feed")
def api_activity_feed():
    """Everyone's runs from the last 24 hours, plus the top performances."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    from services.social_service import get_activity_feed
    return jsonify(get_activity_feed(user["id"])), 200


@app.route("/api/runs/<int:run_id>/like", methods=["POST", "DELETE"])
@limiter.limit("60 per minute")
def api_like_run(run_id):
    """POST likes a run, DELETE removes the like. Both are idempotent."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    from services.social_service import set_run_like
    result = set_run_like(user, run_id, liked=request.method == "POST")
    if result is None:
        return jsonify({"error": "Run not found"}), 404
    like_count, liked = result
    return jsonify({"success": True, "liked": liked, "like_count": like_count}), 200


@app.route("/api/runs/<int:run_id>/likers")
def api_run_likers(run_id):
    """Who liked a run (newest first), with follow state for the viewer."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    from services.social_service import get_run_likers
    likers = get_run_likers(run_id, user["id"])
    if likers is None:
        return jsonify({"error": "Run not found"}), 404
    return jsonify({"likers": likers, "like_count": len(likers)}), 200


@app.route("/api/user/<username>/<any(followers, following):which>")
def api_follow_list(username, which):
    """Followers of a runner, or the runners they follow."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    viewer = get_current_user()
    from services.social_service import get_follow_list
    people = get_follow_list(username, which, viewer["id"] if viewer else None)
    if people is None:
        return jsonify({"error": "User not found"}), 404
    return jsonify({"people": people}), 200


@app.route("/api/social/suggested")
def api_suggested_runners():
    """Active runners the current user doesn't follow yet."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    from services.social_service import get_suggested_runners
    return jsonify({"runners": get_suggested_runners(user["id"])}), 200


@app.route("/api/social/runners")
def api_all_runners():
    """Every active runner (except you) with follow state — the "show more" list on Home."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    from services.social_service import get_all_runners
    return jsonify({"runners": get_all_runners(user["id"])}), 200
