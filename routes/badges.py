"""Badges and levels."""

from flask import jsonify

from core import app, get_current_user, require_login
from db import get_db


def get_badges_status_for_user(user_id):
    """
    Return full badge list with earned/locked status for any user.
    Reuses BADGE_METADATA from badge_service.
    """
    from services.badge_service import BADGE_METADATA, get_user_badges
    unlocked = get_user_badges(user_id)
    unlocked_keys = {b["badge_key"]: b["unlocked_at"] for b in unlocked}
    result = []
    for key, meta in BADGE_METADATA.items():
        result.append({
            "key": key,
            "name": meta["name"],
            "icon": meta["icon"],
            "description": meta["description"],
            "earned": key in unlocked_keys,
            "unlocked_at": unlocked_keys.get(key),
        })

    try:
        from services.friendly_challenge_service import get_friendly_challenge_medal
        medal = get_friendly_challenge_medal(user_id)
        if medal:
            result.append(medal)
    except Exception as e:
        app.logger.warning(f"Failed to get friendly challenge medal for user {user_id}: {e}")

    return result


@app.route("/api/badges", methods=["GET"])
def get_badges():
    """
    Returns all badges with unlock status for the current user.
    Uses the hardcoded BADGE_METADATA from badge_service.
    """
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    
    return jsonify({"status": "success", "badges": get_badges_status_for_user(user["id"])})


@app.route("/api/level", methods=["GET"])
def api_level():
    """Current rank, progress to the next rank, and the full ladder."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    from services.level_service import get_total_km, level_info, ladder
    info = level_info(get_total_km(user["id"]))
    info["ladder"] = ladder()
    return jsonify(info), 200


@app.route("/api/badges/progress", methods=["GET"])
def get_badge_progress():
    """
    Returns compact progress data for UI progress bars.
    """
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    conn = get_db()
    
    stats = conn.execute(
        "SELECT * FROM user_stats WHERE user_id = ?",
        (user["id"],)
    ).fetchone()
    
    conn.close()
    
    if not stats:
        return jsonify({
            'total_distance': 0,
            'current_streak': 0,
            'best_streak': 0
        }), 200
    
    return jsonify({
        'total_distance': stats['total_distance_km'],
        'current_streak': stats['current_streak'],
        'best_streak': stats['best_streak']
    }), 200
