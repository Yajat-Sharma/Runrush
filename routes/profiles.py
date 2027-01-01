"""Public profiles and avatars."""

from datetime import date, timedelta

from flask import jsonify, render_template, request

from core import app, get_current_user
from db import get_db
from extensions import limiter
from routes.badges import get_badges_status_for_user
from services.privacy_service import profile_hidden_from, profile_private_for, PUBLIC_RUNS_ONLY
from services.run_service import pick_personal_bests


# Older accounts can differ only by letter case; the exact spelling wins.
EXACT_USERNAME_FIRST = " ORDER BY CASE WHEN username = ? THEN 0 ELSE 1 END, id LIMIT 1"


MAX_AVATAR_SIZE = 5 * 1024 * 1024  # 5 MB


ALLOWED_AVATAR_TYPES = {"image/jpeg", "image/png", "image/webp"}


ALLOWED_AVATAR_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


@app.route("/api/profile/avatar", methods=["POST", "DELETE"])
@limiter.limit("10 per hour")
def upload_avatar():
    """Upload or remove an avatar for the current user."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    if request.method == "DELETE":
        conn = get_db()
        conn.execute(
            "UPDATE users SET avatar_image = NULL, avatar_mime_type = NULL WHERE id = ?",
            (user["id"],)
        )
        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "Avatar removed"}), 200

    if "avatar" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400

    f = request.files["avatar"]
    if not f or not f.filename:
        return jsonify({"error": "No file selected"}), 400

    import os as _os
    ext = _os.path.splitext(f.filename.lower())[1]
    if ext not in ALLOWED_AVATAR_EXTENSIONS:
        return jsonify({"error": "Only JPG, PNG and WebP images are allowed"}), 400

    # Read into memory and check size before touching Pillow
    raw_bytes = f.read()
    if len(raw_bytes) > MAX_AVATAR_SIZE:
        return jsonify({"error": "File too large (max 5 MB)"}), 400

    # Resize / re-compress with Pillow
    try:
        from PIL import Image
        import io as _io
        img = Image.open(_io.BytesIO(raw_bytes))
        img = img.convert("RGB")          # strip EXIF alpha / CMYK
        img.thumbnail((400, 400), Image.LANCZOS)
        out = _io.BytesIO()
        img.save(out, format="JPEG", quality=85, optimize=True)
        compressed = out.getvalue()
    except Exception:
        return jsonify({"error": "Invalid image file. Please upload a valid JPG, PNG, or WebP image."}), 400

    conn = get_db()
    conn.execute(
        "UPDATE users SET avatar_image = ?, avatar_mime_type = ? WHERE id = ?",
        (compressed, "image/jpeg", user["id"])
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "Avatar updated"}), 200


@app.route("/avatar/<username>")
def serve_avatar(username):
    """Serve a user's avatar image. Returns 404 if no avatar set."""
    conn = get_db()
    row = conn.execute(
        "SELECT avatar_image, avatar_mime_type FROM users WHERE LOWER(username) = LOWER(?) AND COALESCE(status, 'active') != 'blocked'"
        + EXACT_USERNAME_FIRST,
        (username, username)
    ).fetchone()
    conn.close()

    if not row or not row["avatar_image"]:
        return jsonify({"error": "No avatar"}), 404

    from flask import Response
    mime = row["avatar_mime_type"] or "image/jpeg"
    return Response(
        bytes(row["avatar_image"]),
        status=200,
        mimetype=mime,
        headers={"Cache-Control": "public, max-age=3600"}
    )


@app.route("/api/profile/details", methods=["POST"])
def update_profile_details():
    """Update bio and next_race for the logged-in user."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    import bleach
    data = request.get_json() or {}

    bio = str(data.get("bio") or "")
    next_race = str(data.get("next_race") or "")

    # Length validation
    if len(bio) > 200:
        return jsonify({"error": "Bio must be 200 characters or fewer"}), 400
    if len(next_race) > 100:
        return jsonify({"error": "Next race must be 100 characters or fewer"}), 400

    # Strip all HTML/script tags to prevent XSS
    bio = bleach.clean(bio, tags=[], strip=True).strip()
    next_race = bleach.clean(next_race, tags=[], strip=True).strip()

    conn = get_db()
    conn.execute(
        "UPDATE users SET bio = ?, next_race = ? WHERE id = ?",
        (bio, next_race, user["id"])
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True}), 200


@app.route("/api/user/<username>/public-profile")
def api_public_profile(username):
    """
    Return ONLY public-safe data for a user profile page.
    No authentication required — profile URLs are publicly shareable.
    NEVER returns: email, weight, height, google_id, google_email,
                   home_city, home_latitude, home_longitude,
                   recovery_email, pin, bmi, or any internal fields.
    """
    conn = get_db()
    target = conn.execute(
        "SELECT id, username, display_name, profile_emoji, bio, next_race, avatar_image, avatar_mime_type "
        "FROM users WHERE LOWER(username) = LOWER(?) AND COALESCE(status, 'active') != 'blocked'"
        + EXACT_USERNAME_FIRST,
        (username, username)
    ).fetchone()

    if not target:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    target_id = target["id"]

    viewer = get_current_user()
    is_own_profile = viewer is not None and viewer["id"] == target_id

    # Totals count every run, as the leaderboard does. Single runs (longest,
    # bests, heatmap days) come only from runs the viewer is allowed to see.
    runs = conn.execute(
        "SELECT date, distance_km, time_min, pace, calories, COALESCE(is_private, 1) AS is_private "
        "FROM runs WHERE user_id = ?",
        (target_id,)
    ).fetchall()
    run_count         = len(runs)
    total_distance_km = round(sum(r["distance_km"] for r in runs), 2)
    total_time_min    = round(sum(r["time_min"] for r in runs), 1)
    avg_pace          = round(total_time_min / total_distance_km, 2) if total_distance_km > 0 else 0.0

    bests = pick_personal_bests([r for r in runs if is_own_profile or not r["is_private"]])
    personal_bests = {
        kind: {k: bests[kind][k] for k in ("distance_km", "time_min", "pace", "date")} if bests[kind] else None
        for kind in ("fastest_5k", "fastest_10k", "longest_distance", "best_pace")
    }
    longest = personal_bests["longest_distance"]
    longest_run_km = round(longest["distance_km"], 2) if longest else 0.0

    # --- Social counts, and whether the viewer follows this runner ---
    counts = conn.execute(
        "SELECT (SELECT COUNT(*) FROM friends WHERE followed_id = ?) AS followers, "
        "(SELECT COUNT(*) FROM friends WHERE follower_id = ?) AS following, "
        "(SELECT COUNT(*) FROM user_challenge_progress WHERE user_id = ? AND completed_at IS NOT NULL) AS challenges, "
        "(SELECT COUNT(*) FROM friends WHERE follower_id = ? AND followed_id = ?) AS viewer_follows",
        (target_id, target_id, target_id, viewer["id"] if viewer else 0, target_id)
    ).fetchone()
    follower_count = counts["followers"]
    following_count = counts["following"]
    challenges_completed = counts["challenges"]
    is_following = bool(counts["viewer_follows"]) and not is_own_profile
    conn.close()

    # --- Badges (reuse helper) ---
    badges = get_badges_status_for_user(target_id)

    # --- Distance progress for numeric badges (TOTAL_50KM, TOTAL_100KM) ---
    for badge in badges:
        if badge["key"] == "TOTAL_50KM" and not badge["earned"]:
            badge["progress"] = min(total_distance_km, 50.0)
            badge["progress_target"] = 50.0
        elif badge["key"] == "TOTAL_100KM" and not badge["earned"]:
            badge["progress"] = min(total_distance_km, 100.0)
            badge["progress_target"] = 100.0

    from services.level_service import level_info
    hidden = profile_hidden_from(target_id, viewer)
    if hidden:
        run_count = 0
        total_distance_km = total_time_min = avg_pace = longest_run_km = 0
        challenges_completed = 0
        badges = []
        personal_bests = type(personal_bests)()
    return jsonify({
        "profile_private": profile_private_for(target_id) if is_own_profile else hidden,
        "username": target["username"],
        "display_name": target["display_name"] or target["username"],
        "profile_emoji": target["profile_emoji"],
        "bio": target["bio"] or "",
        "next_race": target["next_race"] or "",
        "has_avatar": bool(target["avatar_image"]),
        "run_count": run_count,
        "total_distance_km": total_distance_km,
        "total_time_min": total_time_min,
        "avg_pace_min_per_km": avg_pace,
        "longest_run_km": longest_run_km,
        "follower_count": follower_count,
        "following_count": following_count,
        "challenges_completed": challenges_completed,
        "badges": badges,
        "personal_bests": personal_bests,
        "is_own_profile": is_own_profile,
        "is_following": is_following,
        "rank": None if hidden else level_info(total_distance_km),
    }), 200


@app.route("/api/user/<username>/heatmap")
def api_user_heatmap(username):
    """Public heatmap data for a specific user (past 365 days)."""
    conn = get_db()
    target = conn.execute(
        "SELECT id FROM users WHERE LOWER(username) = LOWER(?) AND COALESCE(status, 'active') != 'blocked'"
        + EXACT_USERNAME_FIRST,
        (username, username)
    ).fetchone()

    if not target:
        conn.close()
        return jsonify({"error": "User not found"}), 404

    today = date.today()
    start_date = today - timedelta(days=364)
    viewer = get_current_user()
    only_public = "" if viewer and viewer["id"] == target["id"] else PUBLIC_RUNS_ONLY
    if profile_hidden_from(target["id"], viewer):
        conn.close()
        return jsonify({"days": [
            {"date": (start_date + timedelta(days=i)).strftime("%Y-%m-%d"), "km": 0} for i in range(365)
        ]}), 200

    runs = conn.execute(
        "SELECT date, SUM(distance_km) as total FROM runs "
        "WHERE user_id = ? AND date >= ?" + only_public + " GROUP BY date ORDER BY date ASC",
        (target["id"], start_date.strftime("%Y-%m-%d"))
    ).fetchall()
    conn.close()

    run_map = {str(r["date"])[:10]: round(r["total"], 2) for r in runs}
    days = []
    for i in range(365):
        d = start_date + timedelta(days=i)
        d_str = d.strftime("%Y-%m-%d")
        days.append({"date": d_str, "km": run_map.get(d_str, 0)})

    return jsonify({"days": days}), 200


@app.route("/u/<username>")
def public_profile(username):
    """
    Public profile page for any user.
    No login required — profile is publicly viewable.
    """
    conn = get_db()
    target = conn.execute(
        "SELECT id, username, display_name, profile_emoji, height, weight FROM users WHERE LOWER(username) = LOWER(?) AND COALESCE(status, 'active') != 'blocked'"
        + EXACT_USERNAME_FIRST,
        (username, username)
    ).fetchone()
    conn.close()

    if not target:
        from flask import abort
        abort(404)

    viewer = get_current_user()
    viewer_username = viewer["username"] if viewer else None
    is_own_profile = viewer is not None and viewer["id"] == target["id"]

    # Is the viewer already following this profile?
    is_following = False
    if viewer and not is_own_profile:
        conn = get_db()
        row = conn.execute(
            "SELECT 1 FROM friends WHERE follower_id = ? AND followed_id = ?",
            (viewer["id"], target["id"])
        ).fetchone()
        conn.close()
        is_following = row is not None

    theme = viewer["theme"] if viewer and viewer["theme"] else "system"

    # Body metrics are the owner's alone: nobody else's page even receives them.
    weight_val = target["weight"] if is_own_profile else None
    height_val = target["height"] if is_own_profile else None
    bmi = None
    if weight_val and height_val and float(height_val) > 0:
        bmi = round(float(weight_val) / ((float(height_val) / 100) ** 2), 1)

    return render_template(
        "public_profile.html",
        profile_username=username,
        viewer_username=viewer_username,
        is_own_profile=is_own_profile,
        is_following=is_following,
        theme=theme,
        profile_height=height_val,
        profile_weight=weight_val,
        profile_bmi=bmi,
        profile_private_view=profile_hidden_from(target["id"], viewer),
    )
