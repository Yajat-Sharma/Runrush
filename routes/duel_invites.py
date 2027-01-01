"""Duel invite links. Signing up or in through one starts the duel."""

from flask import flash, jsonify, make_response, redirect, render_template, request, session, url_for

from core import app, get_current_user, require_login
from db import get_db
from extensions import limiter
from routes.challenges import _send_challenge_notification


# The link's page sends people to sign up or sign in with ?duel=<token>. The
# token waits in the session until they reach the dashboard, then the duel starts.
def _remember_duel_invite():
    token = request.args.get("duel", "")
    if token and len(token) <= 64:
        session["duel_invite"] = token


def _accept_pending_duel_invite(user):
    """Start the duel this person came for. Returns a redirect to it, or None."""
    token = session.pop("duel_invite", None)
    if not token:
        return None
    from services import duel_invite_service as invites
    invite = invites.get_invite(token)
    already_mine = bool(invite and invite["accepted_by"] == user["id"])
    try:
        challenge_id = invites.accept_invite(token, user["id"])
    except invites.InviteError as err:
        flash(str(err), "info")
        return None
    if not already_mine:
        conn = get_db()
        _send_challenge_notification(
            conn,
            sender_id=user["id"],
            recipient_id=invite["inviter_id"],
            notif_type="CHALLENGE_ACCEPTED",
            title="Duel accepted! \u2694\ufe0f",
            message=f"{user['display_name'] or user['username']} accepted your duel link. The duel has started.",
        )
        conn.close()
    return redirect(url_for("index", tab="challenges", challenge_id=challenge_id))


@app.context_processor
def inject_duel_invites():
    from services import duel_invite_service as invites

    def pending_duel_invite():
        """The duel someone is signing up or in for, shown on those pages."""
        invite = invites.get_invite(session.get("duel_invite"))
        return invite if invite and invites.problem_with(invite) is None else None

    return {"duel_invites_available": invites.duel_invites_supported, "pending_duel_invite": pending_duel_invite}


@app.route("/duel/<token>")
@limiter.limit("120 per hour")
def duel_invite_page(token):
    """Where a duel link opens. Public, so a friend without an account can see it."""
    from services import duel_invite_service as invites
    user = get_current_user() if require_login() else None
    invite = invites.get_invite(token)
    if user and invite and invite["accepted_by"] == user["id"] and invite["challenge_id"]:
        return redirect(url_for("index", tab="challenges", challenge_id=invite["challenge_id"]))
    reason = invites.problem_with(invite, user["id"] if user else None)
    response = make_response(render_template(
        "duel_invite.html",
        invite=invite,
        token=token,
        signed_in=user is not None,
        reason=reason,
        reason_text=invites.REASONS.get(reason, ""),
        share=invites.present(invite) if reason == "own" else None,
    ), 404 if reason == "not_found" else 200)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/duel/<token>/accept", methods=["POST"])
@limiter.limit("60 per hour")
def duel_invite_accept(token):
    if not require_login():
        return redirect(url_for("login", duel=token))
    session["duel_invite"] = token[:64]
    return redirect(url_for("index"))


@app.route("/api/duel-invites", methods=["GET", "POST"])
@limiter.limit("30 per hour", methods=["POST"])
def api_duel_invites():
    user = get_current_user() if require_login() else None
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    from services import duel_invite_service as invites
    if not invites.duel_invites_supported():
        return jsonify({"error": "Duel links aren't available yet. Try again later."}), 503
    if request.method == "GET":
        return jsonify({"invites": [invites.present(i) for i in invites.list_open_invites(user["id"])]})
    data = request.get_json(silent=True) or {}
    try:
        invite = invites.create_invite(
            user["id"], data.get("challenge_type", "DISTANCE"), data.get("days", 7), data.get("timezone")
        )
    except ValueError as err:
        return jsonify({"error": str(err)}), 400
    return jsonify({"invite": invites.present(invite)}), 201


@app.route("/api/duel-invites/<token>/cancel", methods=["POST"])
def api_cancel_duel_invite(token):
    user = get_current_user() if require_login() else None
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    from services import duel_invite_service as invites
    if not invites.duel_invites_supported() or not invites.cancel_invite(token, user["id"]):
        return jsonify({"error": "That link is no longer open."}), 404
    return jsonify({"success": True})
