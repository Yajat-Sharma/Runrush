"""Settings: profile, location, theme, privacy, email, PIN and account removal."""

from flask import flash, jsonify, redirect, render_template, request, session, url_for

import db
from core import app, get_current_user, log_activity, require_login
from db import get_db
from extensions import bcrypt
from services.streak_service import recalculate_user_stats


@app.route("/settings", methods=["GET"])
def settings():
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()

    # Safely read new columns that may not exist in older DB schemas
    user_email = (user["email"] if "email" in user.keys() else None) or (user["google_email"] if "google_email" in user.keys() else None)
    user_email_pref = user["email_weekly_summary"] if "email_weekly_summary" in user.keys() else 1
    user_monthly_email_pref = user["email_monthly_summary"] if "email_monthly_summary" in user.keys() else 1
    try:
        pref_conn = get_db()
        monthly_report_pref = pref_conn.execute(
            "SELECT popup_enabled FROM monthly_report_preferences WHERE user_id = ?", (user["id"],)
        ).fetchone()
        pref_conn.close()
    except Exception:
        monthly_report_pref = None
    home_city = user["home_city"] if "home_city" in user.keys() else None
    google_id = user["google_id"] if "google_id" in user.keys() else None
    recovery_email = user["recovery_email"] if "recovery_email" in user.keys() else None
    recovery_email_verified = user["recovery_email_verified"] if "recovery_email_verified" in user.keys() else 0

    weight_val = user["weight"] if "weight" in user.keys() else None
    height_val = user["height"] if "height" in user.keys() else None
    bmi = None
    if weight_val and height_val and float(height_val) > 0:
        bmi = round(float(weight_val) / ((float(height_val) / 100) ** 2), 1)

    return render_template(
        "settings.html",
        display_name=user["display_name"] or user["username"],
        username=user["username"],
        profile_emoji=(user["profile_emoji"] if "profile_emoji" in user.keys() and user["profile_emoji"] else "🏃🏻"),
        has_avatar=bool(user["avatar_image"]) if "avatar_image" in user.keys() else False,
        weight=weight_val,
        height=height_val,
        bmi=bmi,
        theme=user["theme"] or "system",
        email=user_email,
        email_weekly_summary=user_email_pref if user_email_pref is not None else 1,
        email_monthly_summary=user_monthly_email_pref if user_monthly_email_pref is not None else 1,
        monthly_report_popup_enabled=monthly_report_pref["popup_enabled"] if monthly_report_pref else 1,
        profile_private=db.is_profile_private(user),
        profile_privacy_available=db.profile_privacy_supported(),
        home_city=home_city,
        google_id=google_id,
        recovery_email=recovery_email,
        recovery_email_verified=recovery_email_verified,
        emergency_contact_name=user["emergency_contact_name"] if "emergency_contact_name" in user.keys() else "",
        emergency_contact_phone=user["emergency_contact_phone"] if "emergency_contact_phone" in user.keys() else "",
        beacon_auto_enable=bool(user["beacon_auto_enable"]) if "beacon_auto_enable" in user.keys() else False,
    )


@app.route("/settings/location", methods=["POST"])
def update_location():
    """Save user's home city and resolve it to lat/lng for weather fetching."""
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    city = request.form.get("home_city", "").strip()

    if not city:
        # Clear location
        conn = get_db()
        conn.execute(
            "UPDATE users SET home_city = NULL, home_latitude = NULL, home_longitude = NULL WHERE id = ?",
            (user["id"],)
        )
        conn.commit()
        conn.close()
        flash("Location cleared.", "info")
        return redirect(url_for("settings"))

    # Geocode the city via Open-Meteo (no API key needed)
    from services.weather_service import geocode_city
    lat, lng, resolved_name = geocode_city(city)

    if lat is None:
        flash(f"Could not find '{city}'. Try a larger nearby city or use format 'City, Country'.", "warning")
        return redirect(url_for("settings"))

    conn = get_db()
    conn.execute(
        "UPDATE users SET home_city = ?, home_latitude = ?, home_longitude = ? WHERE id = ?",
        (resolved_name, lat, lng, user["id"])
    )
    conn.commit()
    conn.close()

    flash(f"📍 Location set to {resolved_name} ({lat}, {lng}). Weather will now be auto-logged with your runs!", "success")
    return redirect(url_for("settings"))


@app.route("/profile", methods=["POST"])
def update_profile():
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    display_name = request.form.get("display_name")
    _height, weight, metrics_error = _check_body_metrics(None, request.form.get("weight"))
    if metrics_error:
        flash(metrics_error, "danger")
        return redirect(url_for("index"))

    conn = get_db()
    conn.execute("""
        UPDATE users SET display_name = ?, weight = ?
        WHERE id = ?
    """, (display_name, weight, user["id"]))
    conn.commit()
    conn.close()

    return redirect(url_for("index"))


BODY_METRIC_LIMITS = {"min_cm": 100, "max_cm": 250, "min_kg": 25, "max_kg": 300, "min_bmi": 10, "max_bmi": 70}


BODY_METRICS_ERROR = "These numbers don't look right. Please check your height and weight and enter the correct values."


def _check_body_metrics(height_raw, weight_raw):
    """
    Parse height (cm) / weight (kg). Returns (height, weight, error); blanks become None.
    Mirrors static/js/body-metrics.js so impossible values are rejected even without JS.
    """
    try:
        height = float(height_raw) if str(height_raw or "").strip() else None
        weight = float(weight_raw) if str(weight_raw or "").strip() else None
    except ValueError:
        return None, None, BODY_METRICS_ERROR
    lim = BODY_METRIC_LIMITS
    if height is not None and not (lim["min_cm"] <= height <= lim["max_cm"]):
        return height, weight, BODY_METRICS_ERROR
    if weight is not None and not (lim["min_kg"] <= weight <= lim["max_kg"]):
        return height, weight, BODY_METRICS_ERROR
    if height and weight and not (lim["min_bmi"] <= weight / (height / 100) ** 2 <= lim["max_bmi"]):
        return height, weight, BODY_METRICS_ERROR
    return height, weight, None


@app.route("/settings/update", methods=["POST"])
def update_settings():
    if not require_login():
        return redirect(url_for("login"))

    theme = request.form.get("theme")
    display_name = request.form.get("display_name")
    weight = request.form.get("weight")
    height = request.form.get("height")   # always centimetres (the form converts ft/in)
    profile_emoji = request.form.get("profile_emoji")

    height, weight, metrics_error = _check_body_metrics(height, weight)
    if metrics_error:
        return jsonify({"error": metrics_error}), 400

    user = get_current_user()

    conn = get_db()
    
    emoji_changed = request.form.get("emoji_changed") == "1"
    if profile_emoji:
        allowed_emojis = ["🏃🏻", "🏃🏻‍♀️", "🏃🏻‍♂️", "👟", "🥇", "🏅", "🎽", "💪", "🔥", "⚡", "🚀", "🤖", "🦾", "🐺", "🦅", "🐉", "🏃🏻♀️", "🏃🏻♂️"]
        if profile_emoji in allowed_emojis:
            if emoji_changed:
                conn.execute("""
                    UPDATE users
                    SET theme = ?, display_name = ?, weight = ?, height = ?, profile_emoji = ?, avatar_image = NULL, avatar_mime_type = NULL
                    WHERE id = ?
                """, (theme, display_name, weight, height, profile_emoji, user["id"]))
            else:
                conn.execute("""
                    UPDATE users
                    SET theme = ?, display_name = ?, weight = ?, height = ?, profile_emoji = ?
                    WHERE id = ?
                """, (theme, display_name, weight, height, profile_emoji, user["id"]))
        else:
            flash("Invalid Profile Icon selected.", "danger")
            conn.execute("""
                UPDATE users
                SET theme = ?, display_name = ?, weight = ?, height = ?
                WHERE id = ?
            """, (theme, display_name, weight, height, user["id"]))
    else:
        conn.execute("""
            UPDATE users
            SET theme = ?, display_name = ?, weight = ?, height = ?
            WHERE id = ?
        """, (theme, display_name, weight, height, user["id"]))
        
    conn.commit()
    conn.close()

    flash("Settings updated successfully.", "success")
    return redirect(url_for("settings"))


@app.route("/settings/theme", methods=["POST"])
def update_theme_preference():
    """
    Lightweight endpoint for the unified theme system (static/js/theme.js)
    to persist a user's theme preference (system/light/dark) without
    touching the rest of their profile fields -- deliberately separate
    from /settings/update, which expects display_name/weight/height and
    would overwrite them with blanks if called from this narrower fetch.
    No-ops silently for logged-out visitors (their preference still lives
    in localStorage on this device).
    """
    if not require_login():
        return jsonify({"success": False}), 401

    theme = request.form.get("theme", "")
    if theme not in ("system", "light", "dark"):
        return jsonify({"success": False, "error": "invalid theme"}), 400

    user = get_current_user()
    conn = get_db()
    conn.execute("UPDATE users SET theme = ? WHERE id = ?", (theme, user["id"]))
    conn.commit()
    conn.close()

    return jsonify({"success": True, "theme": theme})


@app.route("/settings/privacy", methods=["POST"])
def update_privacy_settings():
    """Private profile switch: while on, none of your runs are shown to anyone else."""
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not db.profile_privacy_supported():
        return jsonify({"error": "Private profiles aren't available yet. Please try again later."}), 503
    data = request.get_json(silent=True) or {}
    value = 1 if data.get("profile_private") in (True, 1, "1", "true", "on") else 0
    conn = get_db()
    conn.execute("UPDATE users SET profile_private = ? WHERE id = ?", (value, user["id"]))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "profile_private": bool(value)}), 200


@app.route("/settings/email", methods=["POST"])
def update_email_settings():
    """Save user's email address and weekly summary email preference."""
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    import re as _re
    email = request.form.get("email", "").strip()
    email_weekly_summary = 1 if request.form.get("email_weekly_summary") else 0
    email_monthly_summary = 1 if request.form.get("email_monthly_summary") else 0

    if email and not _re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        flash("Please enter a valid email address.", "danger")
        return redirect(url_for("settings"))

    conn = get_db()
    conn.execute(
        "UPDATE users SET email = ?, email_weekly_summary = ?, email_monthly_summary = ? WHERE id = ?",
        (email or None, email_weekly_summary, email_monthly_summary, user["id"])
    )
    conn.commit()
    conn.close()

    log_activity(user["id"], "UPDATE_EMAIL", "User updated email preferences")
    flash("Email preferences saved! 📧", "success")
    return redirect(url_for("settings"))


@app.route("/settings/monthly-report-preferences", methods=["POST"])
def update_monthly_report_preferences():
    if not require_login():
        return redirect(url_for("login"))
    user = get_current_user()
    enabled = 1 if request.form.get("monthly_report_popup_enabled") else 0
    conn = get_db()
    conn.execute(
        "INSERT INTO monthly_report_preferences (user_id, popup_enabled) VALUES (?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET popup_enabled = excluded.popup_enabled, updated_at = CURRENT_TIMESTAMP",
        (user["id"], enabled),
    )
    conn.commit()
    conn.close()
    flash("Monthly report popup preference saved.", "success")
    return redirect(url_for("settings"))


@app.route("/settings/change-pin", methods=["POST"])
def change_pin():
    """
    Allows a logged-in user to change their numeric PIN.
    Validates current PIN, enforces 4+ digit numeric requirement,
    and checks new PIN confirmation matches.
    PINs are stored as bcrypt hashes; legacy plaintext PINs are also handled.
    """
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    current_pin = request.form.get("current_pin", "").strip()
    new_pin = request.form.get("new_pin", "").strip()
    confirm_pin = request.form.get("confirm_pin", "").strip()

    # ---- Validate current PIN (bcrypt-aware; constant-time for plaintext fallback) ----
    stored_pin = user["pin"] or ""
    if stored_pin.startswith("$2"):
        pins_match = bcrypt.check_password_hash(stored_pin, current_pin)
    else:
        import hmac as _hmac
        pins_match = _hmac.compare_digest(stored_pin.encode(), current_pin.encode())
    if not pins_match:
        flash("Current PIN is incorrect.", "danger")
        return redirect(url_for("settings"))

    # ---- Validate new PIN format ----
    if not new_pin.isdigit() or len(new_pin) < 4:
        flash("New PIN must be numeric and at least 4 digits.", "danger")
        return redirect(url_for("settings"))

    # ---- Validate confirmation ----
    if new_pin != confirm_pin:
        flash("New PIN and confirmation do not match.", "danger")
        return redirect(url_for("settings"))

    # ---- Prevent reusing the same PIN ----
    if new_pin == current_pin:
        flash("New PIN must be different from the current PIN.", "warning")
        return redirect(url_for("settings"))

    # ---- Update the PIN (stored as bcrypt hash) ----
    hashed_new_pin = bcrypt.generate_password_hash(new_pin)
    conn = get_db()
    conn.execute("UPDATE users SET pin = ? WHERE id = ?", (hashed_new_pin, user["id"]))
    conn.commit()
    conn.close()

    session.pop("account_stamp", None)  # keep this device signed in; the others are signed out
    log_activity(user["id"], "CHANGE_PIN", "User changed PIN")
    flash("PIN changed successfully! 🔒", "success")
    return redirect(url_for("settings"))


@app.route("/settings/clear-data", methods=["POST"])
def clear_data():
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    conn = get_db()
    # Delete all GPS routes and runs for this user
    conn.execute("DELETE FROM run_routes WHERE run_id IN (SELECT id FROM runs WHERE user_id = ?)", (user["id"],))
    conn.execute("DELETE FROM runs WHERE user_id = ?", (user["id"],))
    conn.commit()
    conn.close()

    # Zero the cached total and streaks to match the now-empty run history
    recalculate_user_stats(user["id"])

    # Reset challenge progress to 0 (runs gone, progress must reflect that)
    try:
        from services.challenge_service import reset_challenge_progress
        reset_challenge_progress(user["id"])
    except Exception as ch_err:
        print(f"Challenge reset warning after clear_data: {ch_err}")

    log_activity(user["id"], "CLEAR_DATA", "User cleared all their runs")
    flash("All your logged runs have been cleared! 🗑️", "success")
    return redirect(url_for("settings"))


@app.route("/delete-account", methods=["POST"])
def delete_account():
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    conn = get_db()

    from services.account_service import delete_account_data
    delete_account_data(conn, user["id"])
    conn.commit()
    conn.close()

    # Clear session and send back to login
    session.clear()
    return redirect(url_for("login"))
