"""Push notification subscriptions."""

import os

from flask import jsonify, request

from core import app, get_current_user
from db import get_db
from services.push_service import is_push_service


def _push_auth_user():
    """Return the current user for JSON push endpoints, or a safe 401."""
    user = get_current_user()
    if not user:
        return None, (jsonify({"error": "Authentication required."}), 401)
    return user, None


def _valid_push_subscription(data):
    if not isinstance(data, dict):
        return None
    endpoint = data.get("endpoint")
    keys = data.get("keys")
    if (
        not isinstance(endpoint, str)
        or not is_push_service(endpoint)
        or len(endpoint) > 2048
        or not isinstance(keys, dict)
    ):
        return None
    p256dh = keys.get("p256dh")
    auth = keys.get("auth")
    if (
        not isinstance(p256dh, str)
        or not isinstance(auth, str)
        or not 16 <= len(p256dh) <= 256
        or not 8 <= len(auth) <= 256
    ):
        return None
    expiration = data.get("expirationTime")
    if expiration is not None and (
        not isinstance(expiration, (int, float)) or expiration < 0
    ):
        return None
    return endpoint, p256dh, auth, expiration


@app.route("/api/push/config", methods=["GET"])
def push_config():
    public_key = os.environ.get("VAPID_PUBLIC_KEY", "").strip()
    return jsonify({
        "supported": bool(public_key),
        "publicKey": public_key or None,
    })


@app.route("/api/push/status", methods=["GET"])
def push_status():
    user, error = _push_auth_user()
    if error:
        return error
    conn = get_db()
    count = conn.execute(
        "SELECT COUNT(*) AS count FROM web_push_subscriptions WHERE user_id = ?",
        (user["id"],),
    ).fetchone()["count"]
    conn.close()
    return jsonify({"subscribed": count > 0})


@app.route("/api/push/subscribe", methods=["POST"])
def push_subscribe():
    user, error = _push_auth_user()
    if error:
        return error
    subscription = _valid_push_subscription(request.get_json(silent=True))
    if not subscription:
        return jsonify({"error": "Invalid push subscription payload."}), 400

    endpoint, p256dh, auth, expiration = subscription
    conn = get_db()
    existing = conn.execute(
        "SELECT id, user_id FROM web_push_subscriptions WHERE endpoint = ?",
        (endpoint,),
    ).fetchone()
    if existing and existing["user_id"] != user["id"]:
        conn.close()
        return jsonify({"error": "This push subscription belongs to another user."}), 409

    if existing:
        conn.execute(
            """UPDATE web_push_subscriptions
               SET p256dh = ?, auth = ?, expiration_time = ?,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ?""",
            (p256dh, auth, expiration, existing["id"]),
        )
    else:
        conn.execute(
            """INSERT INTO web_push_subscriptions
               (user_id, endpoint, p256dh, auth, expiration_time)
               VALUES (?, ?, ?, ?, ?)""",
            (user["id"], endpoint, p256dh, auth, expiration),
        )
    conn.commit()
    conn.close()
    return jsonify({"subscribed": True}), 201 if not existing else 200


@app.route("/api/push/unsubscribe", methods=["POST"])
def push_unsubscribe():
    user, error = _push_auth_user()
    if error:
        return error
    data = request.get_json(silent=True)
    endpoint = data.get("endpoint") if isinstance(data, dict) else None
    if not isinstance(endpoint, str) or not endpoint.startswith(("https://", "http://localhost")):
        return jsonify({"error": "A valid subscription endpoint is required."}), 400

    conn = get_db()
    conn.execute(
        "DELETE FROM web_push_subscriptions WHERE user_id = ? AND endpoint = ?",
        (user["id"], endpoint),
    )
    conn.commit()
    conn.close()
    return jsonify({"subscribed": False})


@app.route("/api/push/test", methods=["POST"])
def push_test():
    user, error = _push_auth_user()
    if error:
        return error

    from services.push_service import PushConfigurationError, send_push

    conn = get_db()
    subscriptions = conn.execute(
        """SELECT endpoint, p256dh, auth, expiration_time
           FROM web_push_subscriptions WHERE user_id = ?""",
        (user["id"],),
    ).fetchall()
    delivered = 0
    removed = 0
    failed = 0
    payload = {
        "title": "RunRush test notification",
        "body": "Push notifications are working.",
        "url": "/dashboard",
        "tag": "runrush-test",
    }
    for row in subscriptions:
        subscription = {
            "endpoint": row["endpoint"],
            "keys": {"p256dh": row["p256dh"], "auth": row["auth"]},
        }
        if row["expiration_time"] is not None:
            subscription["expirationTime"] = row["expiration_time"]
        try:
            send_push(subscription, payload)
            delivered += 1
        except PushConfigurationError as exc:
            conn.close()
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (404, 410):
                conn.execute(
                    "DELETE FROM web_push_subscriptions WHERE endpoint = ?",
                    (row["endpoint"],),
                )
                removed += 1
            else:
                failed += 1
                app.logger.warning("Push delivery failed for current user: %s", type(exc).__name__)
    conn.commit()
    conn.close()
    if not subscriptions:
        return jsonify({"error": "Enable push notifications before sending a test."}), 400
    if not delivered:
        return jsonify({"error": "The test notification could not be delivered.", "removed": removed}), 502
    return jsonify({"sent": delivered, "removed": removed, "failed": failed})
