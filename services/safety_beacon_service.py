"""
Live Safety Beacon Service
Provides real-time, read-only location tracking and emergency contact features
for runners during live runs.
"""

import json
import secrets
from datetime import datetime, timedelta, timezone

from db import get_db, USE_PG


def _utcnow_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def create_beacon_tables(conn):
    """
    Creates safety_beacons table and ensures users table has emergency contact columns.
    Safe for both SQLite and PostgreSQL.
    """
    if USE_PG:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS safety_beacons (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                runner_name TEXT,
                emergency_name TEXT,
                emergency_phone TEXT,
                current_lat REAL,
                current_lng REAL,
                current_accuracy REAL,
                current_speed_kmh REAL,
                current_pace TEXT,
                distance_km REAL DEFAULT 0.0,
                elapsed_seconds INTEGER DEFAULT 0,
                battery_level INTEGER,
                battery_charging INTEGER,
                trail_json TEXT DEFAULT '[]',
                last_ping_at TIMESTAMP,
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                finished_at TIMESTAMP,
                expires_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        try:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_safety_beacons_token ON safety_beacons(token)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_safety_beacons_user_status ON safety_beacons(user_id, status)")
        except Exception:
            pass

        for col_def in [
            "emergency_contact_name TEXT",
            "emergency_contact_phone TEXT",
            "beacon_auto_enable INTEGER DEFAULT 0",
        ]:
            try:
                conn.execute(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {col_def}")
            except Exception:
                pass
    else:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS safety_beacons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                token TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                runner_name TEXT,
                emergency_name TEXT,
                emergency_phone TEXT,
                current_lat REAL,
                current_lng REAL,
                current_accuracy REAL,
                current_speed_kmh REAL,
                current_pace TEXT,
                distance_km REAL DEFAULT 0.0,
                elapsed_seconds INTEGER DEFAULT 0,
                battery_level INTEGER,
                battery_charging INTEGER,
                trail_json TEXT DEFAULT '[]',
                last_ping_at TEXT,
                started_at TEXT DEFAULT CURRENT_TIMESTAMP,
                finished_at TEXT,
                expires_at TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        try:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_safety_beacons_token ON safety_beacons(token)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_safety_beacons_user_status ON safety_beacons(user_id, status)")
        except Exception:
            pass

        for col_name, col_type in [
            ("emergency_contact_name", "TEXT"),
            ("emergency_contact_phone", "TEXT"),
            ("beacon_auto_enable", "INTEGER DEFAULT 0"),
        ]:
            try:
                conn.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_type}")
            except Exception:
                pass
    conn.commit()


def get_user_safety_settings(user_id):
    """Fetches emergency contact and safety preferences for a user."""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT emergency_contact_name, emergency_contact_phone, beacon_auto_enable "
            "FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()
        if not row:
            return {"emergency_name": "", "emergency_phone": "", "auto_enable": False}
        return {
            "emergency_name": row["emergency_contact_name"] or "",
            "emergency_phone": row["emergency_contact_phone"] or "",
            "auto_enable": bool(row["beacon_auto_enable"])
        }
    finally:
        conn.close()


def update_user_safety_settings(user_id, emergency_name=None, emergency_phone=None, auto_enable=None):
    """Updates emergency contact and safety preferences."""
    conn = get_db()
    try:
        emergency_name = (emergency_name or "").strip()[:80]
        emergency_phone = (emergency_phone or "").strip()[:30]
        auto_enable_val = 1 if auto_enable else 0

        conn.execute(
            "UPDATE users SET emergency_contact_name = ?, emergency_contact_phone = ?, "
            "beacon_auto_enable = ? WHERE id = ?",
            (emergency_name, emergency_phone, auto_enable_val, user_id)
        )
        conn.commit()
        return {
            "emergency_name": emergency_name,
            "emergency_phone": emergency_phone,
            "auto_enable": bool(auto_enable_val)
        }
    finally:
        conn.close()


def create_beacon(user_id, emergency_name=None, emergency_phone=None, base_url=""):
    """
    Creates a new safety beacon for the user, expiring previous active ones.
    Returns beacon dictionary with shareable URL.
    """
    conn = get_db()
    try:
        # Fetch user info for defaults
        user = conn.execute(
            "SELECT id, username, display_name, emergency_contact_name, emergency_contact_phone "
            "FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()
        if not user:
            raise ValueError("User not found")

        runner_name = (user["display_name"] or user["username"] or "RunRush Runner").strip()
        final_em_name = (emergency_name if emergency_name is not None else user["emergency_contact_name"]) or ""
        final_em_phone = (emergency_phone if emergency_phone is not None else user["emergency_contact_phone"]) or ""

        # Expire any currently active beacon for this user
        conn.execute(
            "UPDATE safety_beacons SET status = 'expired', updated_at = ? "
            "WHERE user_id = ? AND status IN ('active', 'paused')",
            (_utcnow_iso(), user_id)
        )

        token = secrets.token_urlsafe(18)
        now_dt = datetime.now(timezone.utc)
        expires_dt = now_dt + timedelta(hours=24)
        now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
        expires_str = expires_dt.strftime("%Y-%m-%d %H:%M:%S")

        conn.execute("""
            INSERT INTO safety_beacons (
                user_id, token, status, runner_name, emergency_name, emergency_phone,
                started_at, expires_at, created_at, updated_at
            ) VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id, token, runner_name, final_em_name.strip()[:80], final_em_phone.strip()[:30],
            now_str, expires_str, now_str, now_str
        ))
        conn.commit()

        share_path = f"/live/{token}"
        share_url = f"{base_url.rstrip('/')}{share_path}" if base_url else share_path

        return {
            "token": token,
            "share_path": share_path,
            "share_url": share_url,
            "status": "active",
            "runner_name": runner_name,
            "emergency_name": final_em_name,
            "emergency_phone": final_em_phone,
            "started_at": now_str,
            "expires_at": expires_str,
        }
    finally:
        conn.close()


def record_beacon_ping(token, user_id=None, lat=None, lng=None, accuracy=None,
                       speed_kmh=None, pace=None, distance_km=0.0, elapsed_seconds=0,
                       battery_level=None, battery_charging=None, status="active"):
    """
    Updates live telemetry and appends current position to the trail breadcrumbs.
    """
    if lat is None or lng is None:
        raise ValueError("Latitude and longitude are required for beacon ping")

    conn = get_db()
    try:
        row = conn.execute(
            "SELECT id, user_id, status, trail_json FROM safety_beacons WHERE token = ?",
            (token,)
        ).fetchone()

        if not row:
            raise KeyError("Beacon not found")

        if row["user_id"] != user_id:
            raise PermissionError("Unauthorized to update this beacon")

        if row["status"] in ("finished", "expired"):
            return {
                "success": False,
                "message": f"Beacon is already {row['status']}",
                "status": row["status"]
            }

        # Parse and append to trail_json
        try:
            trail = json.loads(row["trail_json"] or "[]")
        except Exception:
            trail = []

        # Coordinate round to 6 decimal places (~0.1m precision)
        r_lat = round(float(lat), 6)
        r_lng = round(float(lng), 6)

        # Append new point if distant enough from last point (avoid duplicate piling)
        should_append = True
        if trail:
            last_pt = trail[-1]
            if len(last_pt) >= 2:
                # Approximate degree distance threshold ~5 meters (~0.000045 deg)
                d_lat = abs(last_pt[0] - r_lat)
                d_lng = abs(last_pt[1] - r_lng)
                if d_lat < 0.00003 and d_lng < 0.00003:
                    should_append = False

        if should_append:
            trail.append([r_lat, r_lng])
            # Cap maximum trail points to prevent unbound memory (keep every Nth if > 4000)
            if len(trail) > 4000:
                trail = trail[::2]

        trail_str = json.dumps(trail)
        now_str = _utcnow_iso()

        # Sanitize status (allow active or paused)
        valid_status = status if status in ("active", "paused") else "active"

        conn.execute("""
            UPDATE safety_beacons SET
                current_lat = ?,
                current_lng = ?,
                current_accuracy = ?,
                current_speed_kmh = ?,
                current_pace = ?,
                distance_km = ?,
                elapsed_seconds = ?,
                battery_level = ?,
                battery_charging = ?,
                trail_json = ?,
                status = ?,
                last_ping_at = ?,
                updated_at = ?
            WHERE token = ?
        """, (
            r_lat, r_lng,
            float(accuracy) if accuracy is not None else None,
            float(speed_kmh) if speed_kmh is not None else None,
            str(pace)[:15] if pace else None,
            round(float(distance_km or 0.0), 2),
            int(elapsed_seconds or 0),
            int(battery_level) if battery_level is not None else None,
            1 if battery_charging else (0 if battery_charging is not None else None),
            trail_str,
            valid_status,
            now_str,
            now_str,
            token
        ))
        conn.commit()

        return {
            "success": True,
            "status": valid_status,
            "last_ping_at": now_str,
            "points_count": len(trail)
        }
    finally:
        conn.close()


def finish_beacon(token, user_id=None, distance_km=None, elapsed_seconds=None):
    """
    Marks the safety beacon as safely finished.
    Viewers will see 'Run Completed Safely'.
    """
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT id, user_id, status FROM safety_beacons WHERE token = ?",
            (token,)
        ).fetchone()

        if not row:
            raise KeyError("Beacon not found")

        if row["user_id"] != user_id:
            raise PermissionError("Unauthorized to finish this beacon")

        now_str = _utcnow_iso()
        params = [now_str, now_str]
        dist_clause = ""
        time_clause = ""

        if distance_km is not None:
            dist_clause = ", distance_km = ?"
            params.append(round(float(distance_km), 2))
        if elapsed_seconds is not None:
            time_clause = ", elapsed_seconds = ?"
            params.append(int(elapsed_seconds))

        params.append(token)

        conn.execute(f"""
            UPDATE safety_beacons SET
                status = 'finished',
                finished_at = ?,
                updated_at = ?
                {dist_clause}
                {time_clause}
            WHERE token = ?
        """, tuple(params))
        conn.commit()

        return {
            "success": True,
            "status": "finished",
            "finished_at": now_str,
            "message": "Run marked safe and completed"
        }
    finally:
        conn.close()


def cancel_beacon(token, user_id=None):
    """Explicitly revokes or expires a beacon link."""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT id, user_id FROM safety_beacons WHERE token = ?",
            (token,)
        ).fetchone()

        if not row:
            raise KeyError("Beacon not found")

        if row["user_id"] != user_id:
            raise PermissionError("Unauthorized to cancel this beacon")

        now_str = _utcnow_iso()
        conn.execute(
            "UPDATE safety_beacons SET status = 'expired', updated_at = ? WHERE token = ?",
            (now_str, token)
        )
        conn.commit()
        return {"success": True, "status": "expired"}
    finally:
        conn.close()


def get_beacon_by_token(token):
    """
    Public lookup for live beacon tracking.
    Returns dictionary with runner telemetry and safety status.
    No authentication required.
    """
    conn = get_db()
    try:
        row = conn.execute("""
            SELECT b.*, u.profile_emoji, u.display_name as user_display_name, u.username as user_username
            FROM safety_beacons b
            LEFT JOIN users u ON b.user_id = u.id
            WHERE b.token = ?
        """, (token,)).fetchone()

        if not row:
            return None

        # Check expiration
        status = row["status"]
        now_dt = datetime.now(timezone.utc)
        past_expiry = False
        expires_str = row["expires_at"]
        if expires_str:
            try:
                # Handle ISO string with or without Z/offset
                clean_exp = str(expires_str).replace("Z", "+00:00")
                if "+" not in clean_exp and "-" in clean_exp:
                    exp_dt = datetime.fromisoformat(clean_exp).replace(tzinfo=timezone.utc)
                else:
                    exp_dt = datetime.fromisoformat(clean_exp)
                past_expiry = now_dt > exp_dt
                if past_expiry and status in ("active", "paused"):
                    status = "expired"
                    conn.execute("UPDATE safety_beacons SET status = 'expired' WHERE id = ?", (row["id"],))
                    conn.commit()
            except Exception:
                pass

        try:
            trail = json.loads(row["trail_json"] or "[]")
        except Exception:
            trail = []

        runner_name = (row["runner_name"] or row["user_display_name"] or row["user_username"] or "RunRush Runner").strip()
        emoji = row["profile_emoji"] or "🏃🏻"

        # Calculate time since last ping
        last_ping_seconds_ago = None
        if row["last_ping_at"]:
            try:
                clean_ping = str(row["last_ping_at"]).replace("Z", "+00:00")
                if "+" not in clean_ping:
                    ping_dt = datetime.fromisoformat(clean_ping).replace(tzinfo=timezone.utc)
                else:
                    ping_dt = datetime.fromisoformat(clean_ping)
                last_ping_seconds_ago = max(0, int((now_dt - ping_dt).total_seconds()))
            except Exception:
                last_ping_seconds_ago = None

        # Once the link is cancelled or a day old, it stops giving away where the
        # runner was and who to call.
        over = past_expiry or status == "expired"
        if over:
            trail = []

        return {
            "token": row["token"],
            "status": status,
            "runner_name": runner_name,
            "profile_emoji": emoji,
            "emergency_name": "" if over else (row["emergency_name"] or ""),
            "emergency_phone": "" if over else (row["emergency_phone"] or ""),
            "current_lat": None if over else row["current_lat"],
            "current_lng": None if over else row["current_lng"],
            "current_accuracy": None if over else row["current_accuracy"],
            "current_speed_kmh": row["current_speed_kmh"],
            "current_pace": row["current_pace"] or "--:--",
            "distance_km": row["distance_km"] or 0.0,
            "elapsed_seconds": row["elapsed_seconds"] or 0,
            "battery_level": row["battery_level"],
            "battery_charging": bool(row["battery_charging"]) if row["battery_charging"] is not None else None,
            "trail": trail,
            "last_ping_at": row["last_ping_at"],
            "last_ping_seconds_ago": last_ping_seconds_ago,
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "expires_at": row["expires_at"]
        }
    finally:
        conn.close()


def get_active_beacon_for_user(user_id):
    """Returns the current active safety beacon for a user if one exists."""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT token, status, emergency_name, emergency_phone, distance_km, elapsed_seconds, last_ping_at "
            "FROM safety_beacons "
            "WHERE user_id = ? AND status IN ('active', 'paused') "
            "ORDER BY id DESC LIMIT 1",
            (user_id,)
        ).fetchone()
        if not row:
            return None
        return dict(row)
    finally:
        conn.close()
