"""Public pages: landing, guest mode, legal, offline and health check."""

from flask import jsonify, make_response, redirect, render_template, request, session, url_for

from core import app, get_current_user, get_user_role, require_login
from db import get_db
from extensions import limiter


@app.route("/")
@app.route("/landing")
def home_redirect():
    if request.path != "/landing" and not require_login() and session.get("guest"):
        return redirect(url_for("index"))
    if request.path == "/landing" or not require_login():
        return render_template("landing.html")
    return redirect(url_for("index"))


@app.route("/guest")
def guest_mode():
    """Let a visitor browse RunRush without an account. No user_id is ever
    set, so every existing @require_login()-gated route (including /add)
    still redirects a guest to /login untouched — this only has to get them
    past the landing page into a read-only view of the app."""
    if require_login():
        # A plain link must not sign a runner out of their own account.
        return redirect(url_for("index"))
    session.clear()
    session["guest"] = True
    return redirect(url_for("index"))


@app.route("/healthz")
@limiter.exempt
def healthz():
    """Is the app up and can it reach the database? Read by scripts/check_site.py."""
    try:
        conn = get_db()
        conn.execute("SELECT 1").fetchone()
        conn.close()
        body, status = {"ok": True}, 200
    except Exception as err:
        print(f"[healthz] database check failed: {err}")
        body, status = {"ok": False, "reason": "database"}, 503
    response = make_response(jsonify(body), status)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/offline")
def offline():
    """PWA offline fallback page — served from Service Worker cache."""
    return render_template("offline.html")


@app.route("/sw.js")
def serve_sw():
    response = make_response(app.send_static_file("sw.js"))
    response.headers["Content-Type"] = "application/javascript"
    response.headers["Service-Worker-Allowed"] = "/"
    return response


def render_guest_dashboard():
    """Read-only preview of the app for a visitor with no account. Deliberately
    a separate, self-contained template rather than reusing index.html: that
    view is built entirely around a real logged-in user (streaks, personal
    goals, weight/height, per-user queries throughout), and threading a guest
    fallback through all of it would risk breaking it for real users for
    comparatively little benefit here.

    Everything shown is sample data: strangers never see real runners' names."""
    return render_template("guest_dashboard.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/dev/design-system")
def dev_design_system():
    """
    Phase 1 design-system visual QA surface (UI redesign project). Not
    linked from any nav, not a production feature — admin/moderator-only,
    same auth pattern as /admin, so it can be reached directly by URL
    without exposing it to regular users.
    """
    if not require_login():
        return redirect(url_for("login"))
    user = get_current_user()
    if get_user_role(user) not in ["admin", "moderator"]:
        return render_template("403.html"), 403
    return render_template("dev_design_system.html", theme=user["theme"] or "system")
