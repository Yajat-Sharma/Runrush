"""
Duel invite links.

A runner makes a link and sends it to a friend, who may not have an account
yet. Whoever accepts it first gets a normal 1v1 duel with the runner, starting
that day. One link is for one friend.

The table comes from migrations/021_add_duel_invites.sql. Until that has been
run on a database, duel_invites_supported() is False and the feature is hidden.
"""

import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import db
from db import get_db
from services.friendly_challenge_service import accept_challenge, create_challenge, validate_timezone
from utils.public_url import public_base_url

INVITE_TYPES = {
    "DISTANCE": {"label": "distance", "rule": "Whoever runs further wins."},
    "CONSISTENCY": {"label": "consistency", "rule": "Whoever runs on more days wins."},
    "LONGEST": {"label": "longest run", "rule": "Whoever has the longest single run wins."},
}
MAX_DAYS = 30
MAX_OPEN_INVITES = 10
INVITE_VALID_DAYS = 14

# Why a link can't be accepted -> what to tell the person who opened it
REASONS = {
    "not_found": "This duel link isn't valid. Ask your friend for a new one.",
    "used": "This duel has already been accepted by someone else. Ask your friend for a new link.",
    "cancelled": "Your friend cancelled this duel link.",
    "expired": "This duel link has expired. Ask your friend for a new one.",
    "own": "This is your own duel link. Send it to a friend.",
    "failed": "The duel couldn't be started. Open the link again to retry.",
}


class InviteError(Exception):
    def __init__(self, reason):
        super().__init__(REASONS[reason])
        self.reason = reason


# ---------- Schema ----------

def create_duel_invite_tables(conn):
    """Create the table if it's missing. Same shape as migration 021."""
    from db import USE_PG
    key, stamp = ("SERIAL PRIMARY KEY", "TIMESTAMP") if USE_PG else ("INTEGER PRIMARY KEY AUTOINCREMENT", "TEXT")
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS duel_invites (
            id {key},
            token TEXT NOT NULL UNIQUE,
            inviter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            challenge_type TEXT NOT NULL,
            duration_days INTEGER NOT NULL,
            challenge_timezone TEXT NOT NULL DEFAULT 'UTC',
            status TEXT NOT NULL DEFAULT 'OPEN',
            accepted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            challenge_id INTEGER REFERENCES friendly_challenges(id) ON DELETE SET NULL,
            created_at {stamp} NOT NULL,
            expires_at {stamp} NOT NULL,
            accepted_at {stamp}
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_duel_invites_inviter ON duel_invites(inviter_id, status)")


_SUPPORT = {"supported": False, "checked_at": 0.0}
_RECHECK_SECONDS = 300


def duel_invites_supported():
    """True once the table exists. A "no" is re-checked every few minutes, so no restart is needed."""
    if _SUPPORT["supported"]:
        return True
    now = time.monotonic()
    if _SUPPORT["checked_at"] and now - _SUPPORT["checked_at"] < _RECHECK_SECONDS:
        return False
    _SUPPORT["checked_at"] = now
    conn = get_db()
    if db.USE_PG:
        row = conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'duel_invites'"
        ).fetchone()
    else:
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'duel_invites'").fetchone()
    conn.close()
    _SUPPORT["supported"] = row is not None
    return _SUPPORT["supported"]


# ---------- Links ----------

def _utc_now():
    return datetime.now(timezone.utc)


def _stamp(moment):
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def present(invite):
    """The invite as the inviter's screen needs it."""
    kind = INVITE_TYPES[invite["challenge_type"]]
    days = invite["duration_days"]
    url = f"{public_base_url()}/duel/{invite['token']}"
    text = f"I challenge you to a {days}-day {kind['label']} duel on RunRush. {kind['rule']} Accept here: {url}"
    return {
        "token": invite["token"],
        "url": url,
        "text": text,
        "whatsapp_url": "https://wa.me/?text=" + quote(text, safe=""),
        "summary": f"{days}-day {kind['label']} duel",
        "expires_on": str(invite["expires_at"])[:10],
    }


def create_invite(inviter_id, challenge_type="DISTANCE", days=7, tz_name="UTC"):
    kind = str(challenge_type or "DISTANCE").upper()
    if kind not in INVITE_TYPES:
        raise ValueError("Choose distance, consistency or longest run.")
    try:
        days = int(days)
    except (TypeError, ValueError):
        raise ValueError("Choose how many days the duel lasts.")
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f"A duel can last 1 to {MAX_DAYS} days.")
    tz_name = validate_timezone(tz_name or "UTC")

    if len(list_open_invites(inviter_id)) >= MAX_OPEN_INVITES:
        raise ValueError(f"You already have {MAX_OPEN_INVITES} open links. Cancel one first.")

    now = _utc_now()
    invite = {
        "token": secrets.token_urlsafe(9),
        "challenge_type": kind,
        "duration_days": days,
        "expires_at": _stamp(now + timedelta(days=INVITE_VALID_DAYS)),
    }
    conn = get_db()
    conn.execute(
        "INSERT INTO duel_invites (token, inviter_id, challenge_type, duration_days, challenge_timezone, created_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (invite["token"], inviter_id, kind, days, tz_name, _stamp(now), invite["expires_at"]),
    )
    conn.commit()
    conn.close()
    return invite


def list_open_invites(inviter_id):
    conn = get_db()
    rows = conn.execute(
        "SELECT token, challenge_type, duration_days, expires_at FROM duel_invites "
        "WHERE inviter_id = ? AND status = 'OPEN' AND expires_at > ? ORDER BY id DESC",
        (inviter_id, _stamp(_utc_now())),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def cancel_invite(token, inviter_id):
    conn = get_db()
    cur = conn.execute(
        "UPDATE duel_invites SET status = 'CANCELLED' WHERE token = ? AND inviter_id = ? AND status = 'OPEN'",
        (token, inviter_id),
    )
    cancelled = cur.rowcount == 1
    conn.commit()
    conn.close()
    return cancelled


def get_invite(token):
    """The invite with its inviter's name, or None. A blocked inviter's link doesn't exist."""
    if not token or not duel_invites_supported():
        return None
    conn = get_db()
    row = conn.execute(
        "SELECT i.*, u.username, u.display_name, u.profile_emoji FROM duel_invites i "
        "JOIN users u ON u.id = i.inviter_id WHERE i.token = ? AND COALESCE(u.status, 'active') != 'blocked'",
        (token,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    invite = dict(row)
    invite["inviter_name"] = invite["display_name"] or invite["username"]
    invite.update({k: INVITE_TYPES[invite["challenge_type"]][k] for k in ("label", "rule")})
    return invite


def problem_with(invite, viewer_id=None):
    """Why this viewer can't accept the invite (a REASONS key), or None if they can."""
    if not invite:
        return "not_found"
    if viewer_id is not None and invite["inviter_id"] == viewer_id:
        return "own"
    if invite["status"] == "ACCEPTED":
        return "used"
    if invite["status"] == "CANCELLED":
        return "cancelled"
    if str(invite["expires_at"])[:19] <= _stamp(_utc_now()):
        return "expired"
    return None


def accept_invite(token, user_id):
    """
    Start the duel and return its id. Opening an invite you already accepted
    returns the same duel. Raises InviteError when it can't be accepted.
    """
    invite = get_invite(token)
    if invite and invite["accepted_by"] == user_id and invite["challenge_id"]:
        return invite["challenge_id"]
    reason = problem_with(invite, user_id)
    if reason:
        raise InviteError(reason)

    conn = get_db()
    try:
        # Claim the link first, so two friends tapping together can't both get
        # it. create_challenge commits the claim with the duel, or undoes both.
        claimed = conn.execute(
            "UPDATE duel_invites SET status = 'ACCEPTED', accepted_by = ?, accepted_at = ? WHERE token = ? AND status = 'OPEN'",
            (user_id, _stamp(_utc_now()), token),
        ).rowcount == 1
        if not claimed:
            conn.rollback()
            raise InviteError("used")

        start = datetime.now(ZoneInfo(invite["challenge_timezone"])).date()
        end = start + timedelta(days=invite["duration_days"] - 1)
        challenge_id = create_challenge(
            invite["inviter_id"], user_id, invite["challenge_type"],
            start.isoformat(), end.isoformat(), invite["challenge_timezone"], conn=conn,
        )
        conn.execute("UPDATE duel_invites SET challenge_id = ? WHERE token = ?", (challenge_id, token))
        conn.commit()
        accept_challenge(challenge_id, user_id, conn=conn)
        return challenge_id
    except InviteError:
        raise
    except Exception as exc:
        conn.rollback()
        print(f"[duel invite] could not start the duel: {exc}")
        raise InviteError("failed")
    finally:
        conn.close()
