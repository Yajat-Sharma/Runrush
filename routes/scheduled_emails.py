"""Endpoints the scheduler calls to send summary emails."""

import os

from flask import jsonify, request

from core import app, get_current_user, get_user_role, log_activity, require_login
from db import get_db
from extensions import csrf
from services.weekly_email import send_weekly_summary


@app.route("/api/trigger-weekly-emails", methods=["POST"])
@csrf.exempt  # Called by external cron scheduler; protected by CRON_SECRET shared-secret header
def trigger_weekly_emails():
    """
    Cron-triggered: send weekly summary emails to all opted-in users.

    Authentication: the caller must supply the CRON_SECRET value in the
    'Authorization: Bearer <secret>' header.  This replaces the previous
    admin-session check which is incompatible with automated cron jobs.
    """
    # Authenticate via either CRON_SECRET header or an admin session
    authenticated = False
    current_user = None

    cron_secret = os.environ.get("CRON_SECRET", "")
    auth_header = request.headers.get("Authorization", "")
    
    # 1. Check CRON_SECRET header
    if auth_header and cron_secret:
        provided = auth_header.removeprefix("Bearer ").strip()
        import hmac as _hmac
        if _hmac.compare_digest(provided, cron_secret):
            authenticated = True
            current_user = {"id": 0}  # Sentinel system user

    # 2. Check admin session (fallback)
    if not authenticated and require_login():
        current_user = get_current_user()
        role = get_user_role(current_user)
        if role in ["admin", "moderator"]:
            # Protect the admin session path from CSRF attacks
            from extensions import csrf
            csrf.protect()
            authenticated = True

    if not authenticated:
        if auth_header:
            return jsonify({"error": "Unauthorized"}), 401
        return jsonify({"error": "Forbidden"}), 403

    conn = get_db()
    users_to_email = conn.execute(
        "SELECT id FROM users WHERE ( (email IS NOT NULL AND email != '') OR (google_email IS NOT NULL AND google_email != '') ) AND COALESCE(email_weekly_summary, 1) = 1"
    ).fetchall()
    conn.close()

    sent = 0
    failed = 0
    for u in users_to_email:
        if send_weekly_summary(u["id"]):
            sent += 1
        else:
            failed += 1

    log_activity(current_user["id"], "WEEKLY_EMAILS", f"Sent: {sent}, Failed: {failed}")
    return jsonify({"success": True, "sent": sent, "failed": failed})


@app.route("/api/trigger-monthly-emails", methods=["POST"])
@csrf.exempt  # Called by external cron scheduler; protected by CRON_SECRET shared-secret header
def trigger_monthly_emails():
    """
    Cron-triggered: send monthly summary emails to all opted-in users for
    a given calendar month (default: the previous calendar month relative
    to now, e.g. run on Oct 1st it summarizes September).

    Same dual-auth pattern as /api/trigger-weekly-emails: CRON_SECRET
    header, or an authenticated admin/moderator session.

    NOTE: this endpoint exists and is testable, but nothing in this
    codebase currently calls it automatically — no Render cron job (or
    equivalent) has been configured to hit it. Activating that is a
    deliberate, separate step, not part of this endpoint's own rollout.
    """
    from services.monthly_summary_delivery import send_monthly_summaries_for_all_eligible_users
    from utils.dates import get_previous_month_range

    authenticated = False
    current_user = None

    cron_secret = os.environ.get("CRON_SECRET", "")
    auth_header = request.headers.get("Authorization", "")

    if auth_header and cron_secret:
        provided = auth_header.removeprefix("Bearer ").strip()
        import hmac as _hmac
        if _hmac.compare_digest(provided, cron_secret):
            authenticated = True
            current_user = {"id": 0}  # Sentinel system user

    if not authenticated and require_login():
        current_user = get_current_user()
        role = get_user_role(current_user)
        if role in ["admin", "moderator"]:
            csrf.protect()
            authenticated = True

    if not authenticated:
        if auth_header:
            return jsonify({"error": "Unauthorized"}), 401
        return jsonify({"error": "Forbidden"}), 403

    payload = request.get_json(silent=True) or {}
    try:
        year = int(payload["year"]) if "year" in payload else None
        month = int(payload["month"]) if "month" in payload else None
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid year or month"}), 400

    if year is None or month is None:
        prev_start, _prev_end = get_previous_month_range()
        year = year or prev_start.year
        month = month or prev_start.month

    if not (1 <= month <= 12):
        return jsonify({"error": "month must be 1-12"}), 400

    result = send_monthly_summaries_for_all_eligible_users(year, month)
    tally = result["tally"]
    details = result.get("details", [])

    log_activity(
        current_user["id"], "MONTHLY_EMAILS",
        f"year={year} month={month} sent={tally.get('sent', 0)} failed={tally.get('failed', 0)} "
        f"skipped={tally.get('skipped', 0)} ineligible={tally.get('ineligible', 0)}"
    )
    return jsonify({
        "success": True,
        "year": year,
        "month": month,
        "tally": tally,
        "details": details,
        "total_checked": len(details)
    })
