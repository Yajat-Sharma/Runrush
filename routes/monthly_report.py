"""The monthly report page and its popup."""

from calendar import monthrange
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import abort, jsonify, redirect, render_template, request, url_for

from core import app, get_current_user, require_login
from db import get_db
from utils.dates import get_today


def _monthly_report_user():
    user = get_current_user()
    if not user:
        return None, (jsonify({"error": "Authentication required."}), 401)
    return user, None


def _monthly_report_timezone(value):
    if not value or len(value) > 64:
        return None
    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _monthly_report_local_today(timezone_name=None, local_date=None):
    if local_date:
        try:
            return date.fromisoformat(local_date)
        except (TypeError, ValueError):
            pass
    zone = _monthly_report_timezone(timezone_name)
    return datetime.now(zone).date() if zone else get_today()


def _monthly_report_window(today=None):
    """Return (year, month, is_live) for the last two days and next two days."""
    today = today or get_today()
    last_day = monthrange(today.year, today.month)[1]
    if today.day >= last_day - 1:
        return today.year, today.month, True
    if today.day in (1, 2):
        previous = today.replace(day=1) - timedelta(days=1)
        return previous.year, previous.month, False
    return None


def _monthly_report_timezone_from_request():
    return request.args.get("timezone") or request.headers.get("X-User-Timezone")


def _monthly_report_today_from_request():
    return _monthly_report_local_today(
        _monthly_report_timezone_from_request(), request.args.get("local_date")
    )


@app.route("/api/monthly-report/prompt", methods=["GET"])
def monthly_report_prompt():
    user, error = _monthly_report_user()
    if error:
        return error
    today = _monthly_report_today_from_request()
    period = _monthly_report_window(today)
    if not period:
        return jsonify({"available": False})

    year, month, is_live = period
    conn = get_db()
    preference = conn.execute(
        "SELECT popup_enabled FROM monthly_report_preferences WHERE user_id = ?", (user["id"],)
    ).fetchone()
    # Someone who just signed up has nothing to report: let them meet the welcome slides instead
    has_run = conn.execute("SELECT 1 FROM runs WHERE user_id = ? LIMIT 1", (user["id"],)).fetchone()
    conn.close()
    if not has_run or (preference and not preference["popup_enabled"]):
        return jsonify({"available": False})

    from services.monthly_report_service import build_monthly_report
    report = build_monthly_report(
        user["id"], year, month,
        as_of_date=today if is_live else None,
        is_live=is_live,
    )
    return jsonify({"available": True, "report": report})


@app.route("/api/monthly-report/action", methods=["POST"])
def monthly_report_action():
    """Compatibility endpoint: only persistent opt-out writes a preference."""
    user, error = _monthly_report_user()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    if data.get("action") != "opt_out":
        return jsonify({"error": "Viewing or postponing a report does not change preferences."}), 400
    conn = get_db()
    conn.execute(
        "INSERT INTO monthly_report_preferences (user_id, popup_enabled) VALUES (?, 0) "
        "ON CONFLICT(user_id) DO UPDATE SET popup_enabled = 0, updated_at = CURRENT_TIMESTAMP",
        (user["id"],),
    )
    conn.commit()
    conn.close()
    return jsonify({"saved": True, "popup_enabled": False})


@app.route("/monthly-report", methods=["GET"])
def monthly_report_page():
    if not require_login():
        return redirect(url_for("login"))
    user = get_current_user()
    today = _monthly_report_today_from_request()
    try:
        year = int(request.args.get("year", ""))
        month = int(request.args.get("month", ""))
        date(year, month, 1)
    except (TypeError, ValueError):
        period = _monthly_report_window(today)
        if not period:
            abort(404)
        year, month, _ = period
    period = _monthly_report_window(today)
    is_live = bool(period and period[:2] == (year, month) and period[2])
    from services.monthly_report_service import build_monthly_report
    report = build_monthly_report(user["id"], year, month, as_of_date=today if is_live else None, is_live=is_live)
    return render_template("monthly_report.html", report=report)
