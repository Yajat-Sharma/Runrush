"""Monthly challenges and duels between runners."""

from flask import jsonify, redirect, request, url_for

from core import app, get_current_user, require_login
from db import get_db
from extensions import limiter


@app.route("/api/challenges", methods=["GET"])
def api_challenges():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    from services.challenge_service import get_user_challenges
    challenges = get_user_challenges(user["id"])
    return jsonify({"status": "success", "challenges": challenges})


@app.route("/api/challenges/players", methods=["GET"])
@limiter.limit("60 per minute")
def api_challenge_players():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    q = request.args.get("q", "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    try:
        limit = min(30, max(1, int(request.args.get("limit", 10))))
    except (ValueError, TypeError):
        limit = 10
    offset = (page - 1) * limit

    conn = get_db()
    params = [user["id"]]
    where_clauses = [
        "u.id != ?",
        "COALESCE(u.status, 'active') != 'blocked'"
    ]

    if q:
        where_clauses.append("(LOWER(u.username) LIKE ? OR LOWER(u.display_name) LIKE ?)")
        search_term = f"%{q.lower()}%"
        params.extend([search_term, search_term])

    where_sql = " AND ".join(where_clauses)

    count_row = conn.execute(
        f"SELECT COUNT(*) AS cnt FROM users u WHERE {where_sql}",
        params
    ).fetchone()
    total = int(count_row["cnt"]) if count_row else 0

    players_rows = conn.execute(f"""
        SELECT u.id, u.username, u.display_name, u.profile_emoji,
               COALESCE((SELECT SUM(distance_km) FROM runs r WHERE r.user_id = u.id), 0) AS total_distance_km,
               (SELECT COUNT(*) FROM friends f WHERE f.follower_id = ? AND f.followed_id = u.id) AS is_following,
               (SELECT MIN(fc.id) FROM friendly_challenges fc
                WHERE fc.status = 'INVITED'
                  AND ((fc.challenger_id = ? AND fc.opponent_id = u.id)
                    OR (fc.challenger_id = u.id AND fc.opponent_id = ?))) AS pending_id
        FROM users u
        WHERE {where_sql}
        ORDER BY total_distance_km DESC, u.username ASC
        LIMIT ? OFFSET ?
    """, [user["id"]] * 3 + params + [limit, offset]).fetchall()

    players = [
        {
            "id": r["id"],
            "username": r["username"],
            "display_name": r["display_name"] or r["username"],
            "profile_emoji": r["profile_emoji"] or "🏃",
            "total_distance_km": round(float(r["total_distance_km"]), 1),
            "is_following": bool(r["is_following"]),
            "has_pending_challenge": r["pending_id"] is not None,
            "pending_challenge_id": r["pending_id"],
        }
        for r in players_rows
    ]

    conn.close()
    total_pages = max(1, (total + limit - 1) // limit)
    return jsonify({
        "status": "success",
        "players": players,
        "pagination": {
            "page": page,
            "limit": limit,
            "total": total,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_prev": page > 1,
        }
    })


def _send_challenge_notification(conn, sender_id, recipient_id, notif_type, title, message):
    try:
        from db import USE_PG
        if USE_PG:
            n_cur = conn.execute(
                "INSERT INTO notifications (title, message, type, created_by, audience_type) "
                "VALUES (?, ?, ?, ?, 'SPECIFIC_USER') RETURNING id",
                (title, message, notif_type, sender_id)
            )
            n_id = n_cur.fetchone()["id"]
        else:
            n_cur = conn.execute(
                "INSERT INTO notifications (title, message, type, created_by, audience_type) "
                "VALUES (?, ?, ?, ?, 'SPECIFIC_USER')",
                (title, message, notif_type, sender_id)
            )
            n_id = n_cur._cursor.lastrowid if hasattr(n_cur, '_cursor') else n_cur.lastrowid

        conn.execute(
            "INSERT INTO user_notifications (notification_id, user_id) VALUES (?, ?)",
            (n_id, recipient_id)
        )
        conn.commit()
    except Exception as notif_err:
        print(f"[RunRush] Challenge notification warning: {notif_err}")


@app.route("/api/challenges", methods=["POST"])
@limiter.limit("30 per hour")
def api_create_challenge():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}
    opponent_id = data.get("opponent_id")
    participant_ids = data.get("participant_ids") or data.get("invitee_ids")
    challenge_type = data.get("challenge_type")
    start_date = data.get("start_date")
    end_date = data.get("end_date")
    tz_name = data.get("challenge_timezone") or "UTC"
    title = data.get("title")
    message = data.get("message")

    type_display = {
        "DISTANCE": "Total Distance",
        "CONSISTENCY": "Consistency",
        "LONGEST": "Longest Run",
        "DAILY": "Daily Showdown"
    }.get(str(challenge_type).upper(), challenge_type)

    conn = get_db()

    creator_row = conn.execute("SELECT status FROM users WHERE id = ?", (user["id"],)).fetchone()
    if creator_row and creator_row["status"] == "blocked":
        conn.close()
        return jsonify({"error": "Your account is suspended."}), 403

    # --- Mode: Free-For-All Group Challenge (3-10 participants) ---
    if participant_ids:
        if not isinstance(participant_ids, (list, tuple)):
            conn.close()
            return jsonify({"error": "participant_ids must be a list of user IDs."}), 400
        try:
            raw_invitees = [int(p) for p in participant_ids]
        except (ValueError, TypeError):
            conn.close()
            return jsonify({"error": "Invalid participant IDs in list."}), 400

        seen = set()
        clean_invitees = []
        for inv in raw_invitees:
            if inv not in seen:
                seen.add(inv)
                clean_invitees.append(inv)

        if user["id"] in seen:
            conn.close()
            return jsonify({"error": "You cannot invite yourself to the challenge."}), 400

        total_cnt = len(clean_invitees) + 1
        if total_cnt < 3:
            conn.close()
            return jsonify({"error": f"Group challenges require at least 3 total participants (you selected {total_cnt})."}), 400
        if total_cnt > 10:
            conn.close()
            return jsonify({"error": f"Group challenges support at most 10 total participants (you selected {total_cnt})."}), 400

        # Prevent duplicate pending group invitations from this creator with identical invitees
        pending_chals = conn.execute(
            "SELECT id FROM friendly_challenges WHERE challenger_id = ? AND status = 'INVITED' AND challenge_mode = 'GROUP'",
            (user["id"],)
        ).fetchall()
        for pc in pending_chals:
            pc_parts = conn.execute(
                "SELECT user_id FROM challenge_participants WHERE challenge_id = ? AND user_id != ?",
                (pc["id"], user["id"])
            ).fetchall()
            if {r["user_id"] for r in pc_parts} == set(clean_invitees):
                conn.close()
                return jsonify({"error": "You already have a pending group challenge invitation with these runners."}), 409

        # Validate that all invited users exist and are active
        placeholders = ",".join("?" for _ in clean_invitees)
        active_users = conn.execute(
            f"SELECT id, username FROM users WHERE id IN ({placeholders}) AND COALESCE(status, 'active') != 'blocked'",
            clean_invitees
        ).fetchall()
        found_map = {u["id"]: u["username"] for u in active_users}
        missing = [i for i in clean_invitees if i not in found_map]
        if missing:
            conn.close()
            return jsonify({"error": "One or more invited runners were not found or their account is inactive."}), 404

        from services.friendly_challenge_service import create_group_challenge
        try:
            challenge_id = create_group_challenge(
                challenger_id=user["id"],
                invitee_ids=clean_invitees,
                challenge_type=challenge_type,
                start_date_str=start_date,
                end_date_str=end_date,
                tz_name=tz_name,
                title=title,
                message=message,
                conn=conn
            )
        except ValueError as val_err:
            conn.close()
            return jsonify({"error": str(val_err)}), 400
        except Exception:
            conn.close()
            app.logger.exception("Failed to create group challenge.")
            return jsonify({"error": "Failed to create group challenge."}), 500

        # Send in-app notification to each invited runner
        challenger_name = user["display_name"] or user["username"]
        notif_title = "Group Challenge Invitation! ⚔️"
        notif_msg = f"{challenger_name} invited you to a {total_cnt}-runner {type_display} showdown!"
        for inv_id in clean_invitees:
            _send_challenge_notification(
                conn,
                sender_id=user["id"],
                recipient_id=inv_id,
                notif_type="CHALLENGE_INVITATION",
                title=notif_title,
                message=notif_msg
            )

        conn.close()
        return jsonify({
            "status": "success",
            "challenge_id": challenge_id,
            "challenge_mode": "GROUP",
            "message": f"Group challenge invitation sent to {len(clean_invitees)} runners!"
        }), 201

    # --- Mode: 1v1 Duel ---
    if not opponent_id:
        conn.close()
        return jsonify({"error": "Opponent ID is required."}), 400

    try:
        opp_id = int(opponent_id)
    except (ValueError, TypeError):
        conn.close()
        return jsonify({"error": "Invalid opponent ID."}), 400

    if opp_id == user["id"]:
        conn.close()
        return jsonify({"error": "You cannot challenge yourself."}), 400

    opponent = conn.execute(
        "SELECT id, username, display_name FROM users WHERE id = ? AND COALESCE(status, 'active') != 'blocked'",
        (opp_id,)
    ).fetchone()
    if not opponent:
        conn.close()
        return jsonify({"error": "Opponent not found or account is not active."}), 404

    # Prevent duplicate pending invitations for 1v1
    existing_pending = conn.execute("""
        SELECT id FROM friendly_challenges
        WHERE ((challenger_id = ? AND opponent_id = ?) OR (challenger_id = ? AND opponent_id = ?))
          AND status = 'INVITED' AND COALESCE(challenge_mode, '1V1') = '1V1'
    """, (user["id"], opp_id, opp_id, user["id"])).fetchone()

    if existing_pending:
        conn.close()
        return jsonify({"error": "You already have a pending challenge invitation with this runner."}), 409

    from services.friendly_challenge_service import create_challenge
    try:
        challenge_id = create_challenge(
            challenger_id=user["id"],
            opponent_id=opp_id,
            challenge_type=challenge_type,
            start_date_str=start_date,
            end_date_str=end_date,
            tz_name=tz_name,
            title=title,
            message=message,
            conn=conn
        )
    except ValueError as val_err:
        conn.close()
        return jsonify({"error": str(val_err)}), 400
    except Exception:
        conn.close()
        app.logger.exception("Failed to create challenge.")
        return jsonify({"error": "Failed to create challenge."}), 500

    # Notification for opponent
    challenger_name = user["display_name"] or user["username"]

    notif_title = "New Challenge! ⚔️"
    notif_msg = f"{challenger_name} challenged you to a {type_display} duel!"
    _send_challenge_notification(
        conn,
        sender_id=user["id"],
        recipient_id=opp_id,
        notif_type="CHALLENGE_INVITATION",
        title=notif_title,
        message=notif_msg
    )

    conn.close()
    return jsonify({
        "status": "success",
        "challenge_id": challenge_id,
        "challenge_mode": "1V1",
        "message": f"Challenge sent to @{opponent['username']}!"
    }), 201


@app.route("/api/challenges/stats", methods=["GET"])
def api_challenge_stats():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    from services.friendly_challenge_service import get_user_friendly_challenge_stats
    conn = get_db()
    stats = get_user_friendly_challenge_stats(user["id"], conn=conn)
    conn.close()
    return jsonify({"status": "success", "stats": stats})


@app.route("/api/challenges/invitations", methods=["GET"])
def api_challenge_invitations():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    from services.friendly_challenge_service import check_and_update_expiry, get_challenge_display_status

    # Find challenges where user is creator OR has a participant record
    rows = conn.execute("""
        SELECT DISTINCT fc.*,
               cu.username AS challenger_username, cu.display_name AS challenger_display_name, cu.profile_emoji AS challenger_emoji
        FROM friendly_challenges fc
        JOIN users cu ON fc.challenger_id = cu.id
        LEFT JOIN challenge_participants cp ON fc.id = cp.challenge_id AND cp.user_id = ?
        WHERE (fc.challenger_id = ? OR cp.user_id = ? OR fc.opponent_id = ?)
          AND fc.status = 'INVITED'
        ORDER BY fc.created_at DESC
    """, (user["id"], user["id"], user["id"], user["id"])).fetchall()

    incoming = []
    outgoing = []

    for r in rows:
        chal_dict = dict(r)
        if check_and_update_expiry(chal_dict, conn=conn):
            continue

        cid = chal_dict["id"]
        is_group = (chal_dict.get("challenge_mode") == "GROUP")

        # Fetch all participants for this challenge
        part_rows = [dict(pr) for pr in conn.execute("""
            SELECT cp.user_id, cp.invitation_status, cp.rank, cp.final_score,
                   u.username, u.display_name, u.profile_emoji
            FROM challenge_participants cp
            JOIN users u ON cp.user_id = u.id
            WHERE cp.challenge_id = ?
        """, (cid,)).fetchall()]

        user_part = next((p for p in part_rows if p["user_id"] == user["id"]), None)
        other_parts = [p for p in part_rows if p["user_id"] != chal_dict["challenger_id"]]

        participants_list = [
            {
                "id": p["user_id"],
                "user_id": p["user_id"],
                "username": p["username"],
                "display_name": p["display_name"] or p["username"],
                "profile_emoji": p["profile_emoji"] or "🏃",
                "invitation_status": p["invitation_status"] or "ACCEPTED",
                "role": "CHALLENGER" if p["user_id"] == chal_dict["challenger_id"] else "INVITEE"
            }
            for p in part_rows
        ]

        # Determine opponent object for fallback display
        if is_group:
            if other_parts:
                first_other = other_parts[0]
                opp_obj = {
                    "id": first_other["user_id"],
                    "username": first_other["username"],
                    "display_name": first_other["display_name"] or first_other["username"],
                    "profile_emoji": first_other["profile_emoji"] or "👥"
                }
            else:
                opp_obj = {
                    "id": 0,
                    "username": "group",
                    "display_name": f"Group ({len(part_rows)} runners)",
                    "profile_emoji": "👥"
                }
        else:
            opp_id = chal_dict.get("opponent_id")
            opp_user = next((p for p in part_rows if p["user_id"] == opp_id), None)
            if not opp_user and opp_id:
                u_row = conn.execute("SELECT id, username, display_name, profile_emoji FROM users WHERE id = ?", (opp_id,)).fetchone()
                opp_user = dict(u_row) if u_row else None
            opp_uid = opp_user.get("user_id", opp_user.get("id", opp_id)) if opp_user else opp_id
            opp_obj = {
                "id": opp_uid,
                "username": opp_user["username"] if opp_user else "Runner",
                "display_name": (opp_user["display_name"] or opp_user["username"]) if opp_user else "Runner",
                "profile_emoji": (opp_user["profile_emoji"] or "🏃") if opp_user else "🏃"
            }

        item = {
            "id": chal_dict["id"],
            "challenge_mode": chal_dict.get("challenge_mode") or "1V1",
            "max_participants": chal_dict.get("max_participants") or 2,
            "total_participants": len(part_rows) if part_rows else (chal_dict.get("max_participants") or 2),
            "accepted_count": sum(1 for p in part_rows if p["invitation_status"] == "ACCEPTED"),
            "challenger_id": chal_dict["challenger_id"],
            "opponent_id": chal_dict.get("opponent_id"),
            "challenge_type": chal_dict["challenge_type"],
            "title": chal_dict["title"],
            "message": chal_dict["message"],
            "start_date": chal_dict["start_date"],
            "end_date": chal_dict["end_date"],
            "challenge_timezone": chal_dict["challenge_timezone"],
            "status": chal_dict["status"],
            "display_status": get_challenge_display_status(chal_dict),
            "created_at": chal_dict["created_at"],
            "expires_at": chal_dict["expires_at"],
            "challenger": {
                "id": chal_dict["challenger_id"],
                "username": chal_dict["challenger_username"],
                "display_name": chal_dict["challenger_display_name"] or chal_dict["challenger_username"],
                "profile_emoji": chal_dict["challenger_emoji"] or "🏃"
            },
            "opponent": opp_obj,
            "participants": participants_list
        }

        if chal_dict["challenger_id"] == user["id"]:
            outgoing.append(item)
        elif is_group:
            if user_part and user_part.get("invitation_status") == "INVITED":
                incoming.append(item)
        else:
            if chal_dict.get("opponent_id") == user["id"]:
                incoming.append(item)

    conn.close()
    return jsonify({
        "status": "success",
        "invitations": incoming,
        "incoming": incoming,
        "outgoing": outgoing,
        "pending_count": len(incoming)
    })


@app.route("/api/challenges/<int:challenge_id>", methods=["GET"])
def api_challenge_details(challenge_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    from services.friendly_challenge_service import check_and_update_expiry, get_challenge_display_status

    chal = conn.execute("""
        SELECT fc.*,
               cu.username AS challenger_username, cu.display_name AS challenger_display_name, cu.profile_emoji AS challenger_emoji,
               ou.username AS opponent_username, ou.display_name AS opponent_display_name, ou.profile_emoji AS opponent_emoji
        FROM friendly_challenges fc
        JOIN users cu ON fc.challenger_id = cu.id
        LEFT JOIN users ou ON fc.opponent_id = ou.id
        WHERE fc.id = ?
    """, (challenge_id,)).fetchone()

    if not chal:
        conn.close()
        return jsonify({"error": "Challenge not found."}), 404

    chal_dict = dict(chal)

    part_rows = conn.execute("""
        SELECT cp.user_id, cp.invitation_status, cp.final_score, cp.score_unit, cp.rank, cp.result,
               u.username, u.display_name, u.profile_emoji
        FROM challenge_participants cp
        JOIN users u ON cp.user_id = u.id
        WHERE cp.challenge_id = ?
    """, (challenge_id,)).fetchall()

    participant_ids = {p["user_id"] for p in part_rows}
    if chal_dict.get("challenger_id"):
        participant_ids.add(chal_dict["challenger_id"])
    if chal_dict.get("opponent_id"):
        participant_ids.add(chal_dict["opponent_id"])

    if user["id"] not in participant_ids:
        conn.close()
        return jsonify({"error": "You are not a participant in this challenge."}), 403

    check_and_update_expiry(chal_dict, conn=conn)
    disp_status = get_challenge_display_status(chal_dict)

    is_group = (chal_dict.get("challenge_mode") == "GROUP")
    other_parts = [dict(p) for p in part_rows if p["user_id"] != chal_dict["challenger_id"]]

    if is_group:
        if other_parts:
            opp_first = other_parts[0]
            opp_obj = {
                "id": opp_first["user_id"],
                "username": opp_first["username"],
                "display_name": opp_first["display_name"] or opp_first["username"],
                "profile_emoji": opp_first["profile_emoji"] or "👥"
            }
        else:
            opp_obj = None
    else:
        opp_obj = {
            "id": chal_dict.get("opponent_id"),
            "username": chal_dict.get("opponent_username") or "Runner",
            "display_name": (chal_dict.get("opponent_display_name") or chal_dict.get("opponent_username")) or "Runner",
            "profile_emoji": chal_dict.get("opponent_emoji") or "🏃"
        }

    participants_list = [
        {
            "id": p["user_id"],
            "user_id": p["user_id"],
            "username": p["username"],
            "display_name": p["display_name"] or p["username"],
            "profile_emoji": p["profile_emoji"] or "🏃",
            "invitation_status": p["invitation_status"] or "ACCEPTED",
            "rank": p["rank"],
            "final_score": p["final_score"],
            "score_unit": p["score_unit"],
            "result": p["result"],
            "role": "CHALLENGER" if p["user_id"] == chal_dict["challenger_id"] else "INVITEE"
        }
        for p in part_rows
    ]

    res_data = {
        "id": chal_dict["id"],
        "challenge_mode": chal_dict.get("challenge_mode") or "1V1",
        "max_participants": chal_dict.get("max_participants") or 2,
        "total_participants": len(part_rows) if part_rows else (chal_dict.get("max_participants") or 2),
        "accepted_count": sum(1 for p in part_rows if p["invitation_status"] == "ACCEPTED"),
        "challenger_id": chal_dict["challenger_id"],
        "opponent_id": chal_dict["opponent_id"],
        "challenge_type": chal_dict["challenge_type"],
        "title": chal_dict["title"],
        "message": chal_dict["message"],
        "start_date": chal_dict["start_date"],
        "end_date": chal_dict["end_date"],
        "challenge_timezone": chal_dict["challenge_timezone"],
        "status": chal_dict["status"],
        "display_status": disp_status,
        "created_at": chal_dict["created_at"],
        "responded_at": chal_dict["responded_at"],
        "expires_at": chal_dict["expires_at"],
        "completed_at": chal_dict["completed_at"],
        "winner_id": chal_dict["winner_id"],
        "result_type": chal_dict["result_type"],
        "challenger": {
            "id": chal_dict["challenger_id"],
            "username": chal_dict["challenger_username"],
            "display_name": chal_dict["challenger_display_name"] or chal_dict["challenger_username"],
            "profile_emoji": chal_dict["challenger_emoji"] or "🏃"
        },
        "opponent": opp_obj,
        "participants": participants_list
    }
    conn.close()
    return jsonify({"status": "success", "challenge": res_data})


@app.route("/api/challenges/<int:challenge_id>/accept", methods=["POST"])
@limiter.limit("60 per minute")
def api_challenge_accept(challenge_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    from services.friendly_challenge_service import accept_challenge, get_challenge_display_status

    try:
        accept_challenge(challenge_id, user["id"], conn=conn)
        chal = conn.execute("SELECT * FROM friendly_challenges WHERE id = ?", (challenge_id,)).fetchone()
        chal_dict = dict(chal)
        disp_status = get_challenge_display_status(chal_dict)

        # Notify challenger
        opp_name = user["display_name"] or user["username"]
        _send_challenge_notification(
            conn,
            sender_id=user["id"],
            recipient_id=chal_dict["challenger_id"],
            notif_type="CHALLENGE_ACCEPTED",
            title="Challenge Accepted! ⚔️",
            message=f"{opp_name} accepted your challenge duel! Challenge is now {disp_status.lower()}."
        )

        conn.close()
        return jsonify({
            "status": "success",
            "message": f"Challenge accepted! Status: {disp_status.lower()}",
            "display_status": disp_status,
            "challenge_id": challenge_id
        })
    except PermissionError as pe:
        conn.close()
        return jsonify({"error": str(pe)}), 403
    except ValueError as ve:
        conn.close()
        msg = str(ve)
        status_code = 404 if "not found" in msg.lower() else 400
        return jsonify({"error": msg}), status_code
    except Exception:
        conn.close()
        app.logger.exception("Failed to accept challenge.")
        return jsonify({"error": "Failed to accept challenge."}), 500


@app.route("/api/challenges/<int:challenge_id>/reject", methods=["POST"])
@limiter.limit("60 per minute")
def api_challenge_reject(challenge_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    from services.friendly_challenge_service import reject_challenge

    try:
        chal = conn.execute("SELECT challenger_id FROM friendly_challenges WHERE id = ?", (challenge_id,)).fetchone()
        challenger_id = chal["challenger_id"] if chal else None

        reject_challenge(challenge_id, user["id"], conn=conn)

        if challenger_id:
            opp_name = user["display_name"] or user["username"]
            _send_challenge_notification(
                conn,
                sender_id=user["id"],
                recipient_id=challenger_id,
                notif_type="CHALLENGE_REJECTED",
                title="Challenge Declined",
                message=f"{opp_name} declined your challenge invitation."
            )

        conn.close()
        return jsonify({
            "status": "success",
            "message": "Challenge invitation declined.",
            "challenge_id": challenge_id
        })
    except PermissionError as pe:
        conn.close()
        return jsonify({"error": str(pe)}), 403
    except ValueError as ve:
        conn.close()
        msg = str(ve)
        status_code = 404 if "not found" in msg.lower() else 400
        return jsonify({"error": msg}), status_code
    except Exception:
        conn.close()
        app.logger.exception("Failed to reject challenge.")
        return jsonify({"error": "Failed to reject challenge."}), 500


@app.route("/api/challenges/<int:challenge_id>/cancel", methods=["POST"])
@limiter.limit("60 per minute")
def api_challenge_cancel(challenge_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}
    target_user_id = data.get("user_id") or data.get("participant_id")
    if target_user_id is not None:
        try:
            target_user_id = int(target_user_id)
        except (ValueError, TypeError):
            return jsonify({"error": "Invalid user ID"}), 400

    conn = get_db()
    from services.friendly_challenge_service import cancel_challenge

    try:
        cancel_challenge(challenge_id, user["id"], target_user_id=target_user_id, conn=conn)
        conn.close()
        return jsonify({
            "status": "success",
            "message": "Challenge invitation cancelled.",
            "challenge_id": challenge_id,
            "target_user_id": target_user_id
        })
    except PermissionError as pe:
        conn.close()
        return jsonify({"error": str(pe)}), 403
    except ValueError as ve:
        conn.close()
        msg = str(ve)
        status_code = 404 if "not found" in msg.lower() else 400
        return jsonify({"error": msg}), status_code
    except Exception:
        conn.close()
        app.logger.exception("Failed to cancel challenge.")
        return jsonify({"error": "Failed to cancel challenge."}), 500


@app.route("/api/challenges/<int:challenge_id>/participants/<int:participant_id>/cancel", methods=["POST"])
@limiter.limit("60 per minute")
def api_challenge_cancel_participant(challenge_id, participant_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    from services.friendly_challenge_service import cancel_challenge

    try:
        cancel_challenge(challenge_id, user["id"], target_user_id=participant_id, conn=conn)
        conn.close()
        return jsonify({
            "status": "success",
            "message": "Participant invitation cancelled.",
            "challenge_id": challenge_id,
            "participant_id": participant_id
        })
    except PermissionError as pe:
        conn.close()
        return jsonify({"error": str(pe)}), 403
    except ValueError as ve:
        conn.close()
        msg = str(ve)
        status_code = 404 if "not found" in msg.lower() else 400
        return jsonify({"error": msg}), status_code
    except Exception:
        conn.close()
        app.logger.exception("Failed to cancel participant invitation.")
        return jsonify({"error": "Failed to cancel participant invitation."}), 500


@app.route("/api/challenges/ongoing", methods=["GET"])
def api_challenges_ongoing():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    from services.friendly_challenge_service import (
        get_challenge_progress,
        finalize_challenge_if_due,
        get_challenge_display_status,
    )

    format_filter = request.args.get("format", "all").strip().lower()
    mode_condition = ""
    if format_filter in ("1v1", "duel"):
        mode_condition = "AND (fc.challenge_mode = '1V1' OR fc.challenge_mode IS NULL)"
    elif format_filter in ("group", "showdown"):
        mode_condition = "AND fc.challenge_mode = 'GROUP'"

    rows = conn.execute(f"""
        SELECT DISTINCT fc.id, fc.start_date
        FROM friendly_challenges fc
        JOIN challenge_participants cp ON fc.id = cp.challenge_id
        WHERE cp.user_id = ?
          AND cp.invitation_status = 'ACCEPTED'
          AND fc.status = 'ACCEPTED'
          {mode_condition}
        ORDER BY fc.start_date ASC, fc.id DESC
    """, (user["id"],)).fetchall()

    ongoing_list = []
    for r in rows:
        cid = r["id"]
        finalize_challenge_if_due(cid, conn=conn)

        progress = get_challenge_progress(cid, conn=conn)
        if not progress:
            continue

        chal = progress["challenge"]
        if chal["status"] != "ACCEPTED":
            continue

        disp_status = get_challenge_display_status(chal)
        unit = progress["score_unit"]
        is_group = (chal.get("challenge_mode") == "GROUP")

        if is_group:
            leaderboard = progress.get("leaderboard", [])
            my_entry = next((p for p in leaderboard if p["user_id"] == user["id"]), None)
            my_score = my_entry["score"] if my_entry else 0.0
            my_display = my_entry["display_score"] if my_entry else 0
            my_rank = my_entry.get("rank") if my_entry else None
            my_ratio = my_entry.get("ratio", 0.0) if my_entry else 0.0

            if progress.get("is_tied"):
                leader = "tied"
                score_diff = 0.0
            elif progress.get("leader_id") == user["id"]:
                leader = "you"
                second = next((p for p in leaderboard if p.get("rank") == 2), None)
                score_diff = round(abs(my_score - (second["score"] if second else 0.0)), 2)
            else:
                leader = "opponent"
                top = next((p for p in leaderboard if p.get("rank") == 1), None)
                score_diff = round(abs((top["score"] if top else 0.0) - my_score), 2)

            other_runners = [p for p in leaderboard if p["user_id"] != user["id"]]
            if other_runners:
                top_other = other_runners[0]
                opp_obj = {
                    "id": top_other["user_id"],
                    "username": top_other["username"],
                    "display_name": top_other["display_name"],
                    "profile_emoji": top_other["profile_emoji"]
                }
                opp_display = top_other["display_score"]
                opp_ratio = top_other.get("ratio", 0.0)
            else:
                opp_obj = {"id": 0, "username": "runners", "display_name": "Group", "profile_emoji": "👥"}
                opp_display = 0
                opp_ratio = 0.0

            ongoing_list.append({
                "id": chal["id"],
                "title": chal["title"],
                "challenge_mode": "GROUP",
                "challenge_type": chal["challenge_type"],
                "start_date": chal["start_date"],
                "end_date": chal["end_date"],
                "challenge_timezone": chal["challenge_timezone"],
                "status": chal["status"],
                "display_status": disp_status,
                "score_unit": unit,
                "time_remaining": progress.get("time_remaining", ""),
                "opponent": opp_obj,
                "my_score": my_display,
                "opponent_score": opp_display,
                "my_rank": my_rank,
                "my_ratio": my_ratio,
                "opponent_ratio": opp_ratio,
                "leader": leader,
                "score_diff": score_diff,
                "is_tied": progress["is_tied"],
                "leaderboard": leaderboard,
                "total_participants": progress.get("total_participants", len(leaderboard)),
                "accepted_count": progress.get("accepted_count", len(leaderboard))
            })
        else:
            if chal["challenger_id"] == user["id"]:
                my_data = progress["challenger"]
                opp_data = progress["opponent"]
                my_ratio = progress["ratio_challenger"]
                opp_ratio = progress["ratio_opponent"]
            else:
                my_data = progress["opponent"]
                opp_data = progress["challenger"]
                my_ratio = progress["ratio_opponent"]
                opp_ratio = progress["ratio_challenger"]

            my_score = my_data["score"]
            opp_score = opp_data["score"]

            if progress["is_tied"]:
                leader = "tied"
                score_diff = 0.0
            elif progress["leader_id"] == user["id"]:
                leader = "you"
                score_diff = round(abs(my_score - opp_score), 2)
            else:
                leader = "opponent"
                score_diff = round(abs(my_score - opp_score), 2)

            ongoing_list.append({
                "id": chal["id"],
                "title": chal["title"],
                "challenge_mode": "1V1",
                "challenge_type": chal["challenge_type"],
                "start_date": chal["start_date"],
                "end_date": chal["end_date"],
                "challenge_timezone": chal["challenge_timezone"],
                "status": chal["status"],
                "display_status": disp_status,
                "score_unit": unit,
                "time_remaining": progress.get("time_remaining", ""),
                "opponent": {
                    "id": opp_data["user_id"],
                    "username": opp_data["username"],
                    "display_name": opp_data["display_name"],
                    "profile_emoji": opp_data["profile_emoji"]
                },
                "my_score": my_data["display_score"],
                "opponent_score": opp_data["display_score"],
                "my_ratio": my_ratio,
                "opponent_ratio": opp_ratio,
                "leader": leader,
                "score_diff": score_diff,
                "is_tied": progress["is_tied"]
            })

    conn.close()
    return jsonify({
        "status": "success",
        "challenges": ongoing_list,
        "count": len(ongoing_list)
    })


@app.route("/api/challenges/<int:challenge_id>/progress", methods=["GET"])
def api_challenge_progress(challenge_id):
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    from services.friendly_challenge_service import (
        get_challenge_progress,
        finalize_challenge_if_due,
        get_challenge_display_status,
    )

    chal = conn.execute("SELECT * FROM friendly_challenges WHERE id = ?", (challenge_id,)).fetchone()
    if not chal:
        conn.close()
        return jsonify({"error": "Challenge not found."}), 404

    chal_dict = dict(chal)
    part_check = conn.execute(
        "SELECT 1 FROM challenge_participants WHERE challenge_id = ? AND user_id = ?",
        (challenge_id, user["id"])
    ).fetchone()

    if not part_check and user["id"] not in (chal_dict.get("challenger_id"), chal_dict.get("opponent_id")):
        conn.close()
        return jsonify({"error": "You are not a participant in this challenge."}), 403

    finalize_challenge_if_due(challenge_id, conn=conn)
    progress = get_challenge_progress(challenge_id, conn=conn)
    if not progress:
        conn.close()
        return jsonify({"error": "Unable to calculate challenge progress."}), 500

    disp_status = get_challenge_display_status(progress["challenge"])
    progress["display_status"] = disp_status
    progress["current_user_id"] = user["id"]

    activities = conn.execute("""
        SELECT ca.*, u.username, u.display_name, u.profile_emoji
        FROM challenge_activity ca
        LEFT JOIN users u ON ca.actor_id = u.id
        WHERE ca.challenge_id = ?
        ORDER BY ca.created_at ASC
    """, (challenge_id,)).fetchall()

    progress["activity"] = [
        {
            "id": a["id"],
            "actor_id": a["actor_id"],
            "actor_name": a["display_name"] or a["username"] if a["username"] else "System",
            "actor_emoji": a["profile_emoji"] or "🏃" if a["profile_emoji"] else "⚡",
            "activity_type": a["activity_type"],
            "created_at": a["created_at"],
            "metadata": a["metadata"]
        }
        for a in activities
    ]

    conn.close()
    return jsonify({
        "status": "success",
        "progress": progress
    })


@app.route("/api/challenges/history", methods=["GET"])
def api_challenges_history():
    if not require_login():
        return jsonify({"error": "Unauthorized"}), 401
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    try:
        limit = min(30, max(1, int(request.args.get("limit", 10))))
    except (ValueError, TypeError):
        limit = 10
    offset = (page - 1) * limit

    filter_status = request.args.get("filter", "all").strip().lower()
    format_filter = request.args.get("format", "all").strip().lower()

    conn = get_db()
    from services.friendly_challenge_service import finalize_challenge_if_due

    due_rows = conn.execute("""
        SELECT DISTINCT fc.id FROM friendly_challenges fc
        JOIN challenge_participants cp ON fc.id = cp.challenge_id
        WHERE cp.user_id = ? AND fc.status = 'ACCEPTED'
    """, (user["id"],)).fetchall()
    for dr in due_rows:
        finalize_challenge_if_due(dr["id"], conn=conn)

    where_clauses = [
        "EXISTS (SELECT 1 FROM challenge_participants cp WHERE cp.challenge_id = fc.id AND cp.user_id = ?)",
        "fc.status IN ('COMPLETED', 'REJECTED', 'CANCELLED', 'EXPIRED')"
    ]
    params = [user["id"]]

    if filter_status == "completed":
        where_clauses.append("fc.status = 'COMPLETED'")
    elif filter_status == "declined":
        where_clauses.append("fc.status = 'REJECTED'")
    elif filter_status == "expired":
        where_clauses.append("fc.status = 'EXPIRED'")
    elif filter_status == "cancelled":
        where_clauses.append("fc.status = 'CANCELLED'")

    if format_filter in ("1v1", "duel"):
        where_clauses.append("(fc.challenge_mode = '1V1' OR fc.challenge_mode IS NULL)")
    elif format_filter in ("group", "showdown"):
        where_clauses.append("fc.challenge_mode = 'GROUP'")

    where_sql = " AND ".join(where_clauses)

    count_row = conn.execute(f"SELECT COUNT(*) AS cnt FROM friendly_challenges fc WHERE {where_sql}", params).fetchone()
    total = int(count_row["cnt"]) if count_row else 0

    query_params = list(params) + [limit, offset]
    history_rows = conn.execute(f"""
        SELECT fc.*,
               cu.username AS challenger_username, cu.display_name AS challenger_display_name, cu.profile_emoji AS challenger_emoji,
               ou.username AS opponent_username, ou.display_name AS opponent_display_name, ou.profile_emoji AS opponent_emoji,
               wu.username AS winner_username, wu.display_name AS winner_display_name
        FROM friendly_challenges fc
        JOIN users cu ON fc.challenger_id = cu.id
        LEFT JOIN users ou ON fc.opponent_id = ou.id
        LEFT JOIN users wu ON fc.winner_id = wu.id
        WHERE {where_sql}
        ORDER BY COALESCE(fc.completed_at, fc.responded_at, fc.updated_at, fc.created_at) DESC
        LIMIT ? OFFSET ?
    """, query_params).fetchall()

    history_items = []
    for r in history_rows:
        h = dict(r)
        is_group = (h.get("challenge_mode") == "GROUP")

        part_rows = conn.execute("""
            SELECT cp.user_id, cp.final_score, cp.score_unit, cp.result, cp.rank,
                   u.username, u.display_name, u.profile_emoji
            FROM challenge_participants cp
            JOIN users u ON cp.user_id = u.id
            WHERE cp.challenge_id = ?
            ORDER BY COALESCE(cp.rank, 999), cp.final_score DESC
        """, (h["id"],)).fetchall()

        my_part = next((dict(pr) for pr in part_rows if pr["user_id"] == user["id"]), None)
        other_parts = [dict(pr) for pr in part_rows if pr["user_id"] != user["id"]]

        if is_group:
            my_rank = my_part.get("rank") if my_part else None
            if h["status"] == "COMPLETED":
                if my_rank == 1:
                    outcome = "DRAW" if h.get("result_type") == "DRAW" else "WIN"
                else:
                    outcome = "LOSS"
            elif h["status"] == "REJECTED":
                outcome = "DECLINED"
            elif h["status"] == "CANCELLED":
                outcome = "CANCELLED"
            elif h["status"] == "EXPIRED":
                outcome = "EXPIRED"
            else:
                outcome = h["status"]

            if other_parts:
                top_rival = other_parts[0]
                opp = {
                    "id": top_rival["user_id"],
                    "username": top_rival["username"],
                    "display_name": top_rival["display_name"] or top_rival["username"],
                    "profile_emoji": top_rival["profile_emoji"] or "👥"
                }
                opp_score = top_rival["final_score"]
            else:
                opp = {"id": 0, "username": "group", "display_name": "Group", "profile_emoji": "👥"}
                opp_score = 0.0

            leaderboard_data = [
                {
                    "user_id": pr["user_id"],
                    "username": pr["username"],
                    "display_name": pr["display_name"] or pr["username"],
                    "profile_emoji": pr["profile_emoji"] or "🏃",
                    "final_score": pr["final_score"],
                    "score_unit": pr["score_unit"],
                    "rank": pr["rank"],
                    "result": pr["result"]
                }
                for pr in part_rows
            ]

            history_items.append({
                "id": h["id"],
                "challenge_mode": "GROUP",
                "title": h["title"],
                "challenge_type": h["challenge_type"],
                "start_date": h["start_date"],
                "end_date": h["end_date"],
                "challenge_timezone": h["challenge_timezone"],
                "status": h["status"],
                "result_type": h["result_type"],
                "outcome": outcome,
                "winner_id": h["winner_id"],
                "winner_name": h["winner_display_name"] or h["winner_username"],
                "opponent": opp,
                "completed_at": h["completed_at"],
                "created_at": h["created_at"],
                "my_rank": my_rank,
                "my_final_score": my_part["final_score"] if my_part else 0.0,
                "opponent_final_score": opp_score,
                "leaderboard": leaderboard_data,
                "total_participants": len(part_rows)
            })
        else:
            is_challenger = (h["challenger_id"] == user["id"])
            opp = {
                "id": h["opponent_id"] if is_challenger else h["challenger_id"],
                "username": h["opponent_username"] if is_challenger else h["challenger_username"],
                "display_name": (h["opponent_display_name"] or h["opponent_username"]) if is_challenger else (h["challenger_display_name"] or h["challenger_username"]),
                "profile_emoji": h["opponent_emoji"] if is_challenger else h["challenger_emoji"]
            }

            if h["status"] == "COMPLETED":
                if h["result_type"] == "DRAW" or not h["winner_id"]:
                    outcome = "DRAW"
                elif h["winner_id"] == user["id"]:
                    outcome = "WIN"
                else:
                    outcome = "LOSS"
            elif h["status"] == "REJECTED":
                outcome = "DECLINED"
            elif h["status"] == "CANCELLED":
                outcome = "CANCELLED"
            elif h["status"] == "EXPIRED":
                outcome = "EXPIRED"
            else:
                outcome = h["status"]

            participants_scores = {pr["user_id"]: {"score": pr["final_score"], "result": pr["result"]} for pr in part_rows}

            history_items.append({
                "id": h["id"],
                "challenge_mode": "1V1",
                "title": h["title"],
                "challenge_type": h["challenge_type"],
                "start_date": h["start_date"],
                "end_date": h["end_date"],
                "challenge_timezone": h["challenge_timezone"],
                "status": h["status"],
                "result_type": h["result_type"],
                "outcome": outcome,
                "winner_id": h["winner_id"],
                "winner_name": h["winner_display_name"] or h["winner_username"],
                "opponent": opp,
                "completed_at": h["completed_at"],
                "created_at": h["created_at"],
                "my_final_score": participants_scores.get(user["id"], {}).get("score"),
                "opponent_final_score": participants_scores.get(opp["id"], {}).get("score")
            })

    conn.close()
    total_pages = max(1, (total + limit - 1) // limit)
    return jsonify({
        "status": "success",
        "challenges": history_items,
        "pagination": {
            "page": page,
            "limit": limit,
            "total": total,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_prev": page > 1,
        }
    })


@app.route("/challenges/<int:challenge_id>")
def challenge_page(challenge_id):
    if not require_login():
        return redirect(url_for("login"))
    return redirect(url_for("index", tab="challenges", challenge_id=challenge_id))
