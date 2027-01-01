"""Live safety links for sharing your location during a run."""

from flask import flash, jsonify, redirect, render_template, request, url_for

from core import app, get_current_user, require_login
from extensions import csrf, limiter
from services.safety_beacon_service import (
    cancel_beacon, create_beacon, finish_beacon, get_active_beacon_for_user, get_beacon_by_token,
    get_user_safety_settings, record_beacon_ping, update_user_safety_settings,
)


@app.route("/api/beacon/create", methods=["POST"])
def api_beacon_create():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        beacon = create_beacon(
            user["id"],
            emergency_name=data.get("emergency_name"),
            emergency_phone=data.get("emergency_phone"),
            base_url=request.host_url
        )
        return jsonify({"success": True, "beacon": beacon})
    except (TypeError, ValueError):
        return jsonify({"error": "That beacon update could not be read."}), 400


@app.route("/api/beacon/active", methods=["GET"])
def api_beacon_active():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    beacon = get_active_beacon_for_user(user["id"])
    if beacon:
        share_path = f"/live/{beacon['token']}"
        beacon["share_path"] = share_path
        beacon["share_url"] = f"{request.host_url.rstrip('/')}{share_path}"
    return jsonify({"active": bool(beacon), "beacon": beacon})


@app.route("/api/beacon/<token>/ping", methods=["POST"])
@csrf.exempt
@limiter.limit("120/minute")
def api_beacon_ping(token):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    data = request.get_json(silent=True) or {}

    lat = data.get("lat")
    lng = data.get("lng")
    if lat is None or lng is None:
        return jsonify({"error": "Missing coordinates"}), 400

    try:
        res = record_beacon_ping(
            token,
            user_id=user["id"],
            lat=lat,
            lng=lng,
            accuracy=data.get("accuracy"),
            speed_kmh=data.get("speed_kmh"),
            pace=data.get("pace"),
            distance_km=data.get("distance_km", 0.0),
            elapsed_seconds=data.get("elapsed_seconds", 0),
            battery_level=data.get("battery_level"),
            battery_charging=data.get("battery_charging"),
            status=data.get("status", "active")
        )
        return jsonify(res)
    except KeyError:
        return jsonify({"error": "Beacon not found"}), 404
    except PermissionError:
        return jsonify({"error": "Forbidden"}), 403
    except (TypeError, ValueError):
        return jsonify({"error": "That beacon update could not be read."}), 400


@app.route("/api/beacon/<token>/finish", methods=["POST"])
@csrf.exempt
@limiter.limit("30/minute")
def api_beacon_finish(token):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        res = finish_beacon(
            token,
            user_id=user["id"],
            distance_km=data.get("distance_km"),
            elapsed_seconds=data.get("elapsed_seconds")
        )
        return jsonify(res)
    except KeyError:
        return jsonify({"error": "Beacon not found"}), 404
    except PermissionError:
        return jsonify({"error": "Forbidden"}), 403
    except (TypeError, ValueError):
        return jsonify({"error": "That beacon update could not be read."}), 400


@app.route("/api/beacon/<token>/cancel", methods=["POST"])
def api_beacon_cancel(token):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    try:
        res = cancel_beacon(token, user_id=user["id"])
        return jsonify(res)
    except KeyError:
        return jsonify({"error": "Beacon not found"}), 404
    except PermissionError:
        return jsonify({"error": "Forbidden"}), 403
    except (TypeError, ValueError):
        return jsonify({"error": "That beacon update could not be read."}), 400


@app.route("/api/beacon/<token>/status", methods=["GET"])
@limiter.limit("120/minute")
def api_beacon_status(token):
    beacon = get_beacon_by_token(token)
    if not beacon:
        return jsonify({"error": "Beacon not found"}), 404
    return jsonify({"success": True, "beacon": beacon})


@app.route("/live/<token>", methods=["GET"])
@app.route("/beacon/<token>", methods=["GET"])
def live_beacon_view(token):
    beacon = get_beacon_by_token(token)
    if not beacon:
        return render_template("live_beacon_not_found.html", token=token), 404
    return render_template("live_beacon.html", beacon=beacon, token=token)


@app.route("/settings/safety", methods=["GET", "POST"])
def settings_safety():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if request.method == "POST":
        data = request.get_json(silent=True) or request.form
        name = data.get("emergency_name") or data.get("emergency_contact_name")
        phone = data.get("emergency_phone") or data.get("emergency_contact_phone")
        auto_enable = data.get("auto_enable") or data.get("beacon_auto_enable")
        if isinstance(auto_enable, str):
            auto_enable = auto_enable.lower() in ("1", "true", "on", "yes")
        res = update_user_safety_settings(
            user["id"],
            emergency_name=name,
            emergency_phone=phone,
            auto_enable=bool(auto_enable)
        )
        if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest" or "application/json" in request.headers.get("Accept", ""):
            return jsonify({"success": True, "settings": res})
        flash("Safety and emergency contact preferences updated successfully.", "success")
        return redirect(url_for("settings"))
    else:
        settings = get_user_safety_settings(user["id"])
        return jsonify(settings)
