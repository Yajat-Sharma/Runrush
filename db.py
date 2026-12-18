"""
Database abstraction layer for RunRush.
Supports both SQLite (local dev) and PostgreSQL (production).
Controlled by the DATABASE_URL environment variable.

Design: wraps the psycopg2 connection/cursor to behave like sqlite3,
so all existing conn.execute() / cursor.fetchone() calls in app.py
work without modification.
"""

import os
import time
import sqlite3
from flask import g, current_app

# --------------- Configuration ---------------

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///runs.db")

# Render sometimes provides postgres:// instead of postgresql://
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# Clean up malformed query parameters with extra '=' (e.g., ?sslmode=require=)
if "?" in DATABASE_URL:
    base, query = DATABASE_URL.split("?", 1)
    new_query_parts = []
    for part in query.split("&"):
        if part.count("=") > 1:
            key, val = part.split("=", 1)
            val = val.replace("=", "")
            new_query_parts.append(f"{key}={val}")
        else:
            new_query_parts.append(part)
    DATABASE_URL = f"{base}?{'&'.join(new_query_parts)}"

USE_PG = DATABASE_URL.startswith("postgresql")

# Safe boot logging (Phase 4)
print(f"[RunRush DB] Engine: {'PostgreSQL' if USE_PG else 'SQLite'}")
print(f"[RunRush DB] Environment: {os.environ.get('FLASK_ENV', 'development')}")

if USE_PG:
    import psycopg2
    import psycopg2.extras
    from psycopg2 import pool
    from psycopg2.extensions import register_type, new_type
    
    # Force PostgreSQL to return TIMESTAMP (1114) and TIMESTAMPTZ (1184) as string 
    # to maintain SQLite compatibility for dates
    def _cast_timestamp_to_str(val, cursor):
        return val

    TIMESTAMP_OID = 1114
    TIMESTAMPTZ_OID = 1184
    STRING_TIMESTAMP = new_type((TIMESTAMP_OID, TIMESTAMPTZ_OID), 'STRING_TIMESTAMP', _cast_timestamp_to_str)
    register_type(STRING_TIMESTAMP)

    try:
        pg_pool = psycopg2.pool.ThreadedConnectionPool(1, 20, DATABASE_URL)
        print("[RunRush DB] Initialized PostgreSQL connection pool.")
    except Exception as e:
        print(f"[RunRush DB] Primary connection pool attempt failed: {e}")
        pg_pool = None
        # DNS fallback for ISPs (such as JioFiber) blocking .tech or Neon domains:
        # resolve the host ourselves via DNS-over-HTTPS and connect by IP.
        # There is deliberately no hardcoded fallback IP here — if neither
        # DoH provider resolves the host, we fail closed (pg_pool stays None)
        # rather than silently connecting to a guessed, possibly stale/wrong IP.
        if "could not translate host name" in str(e).lower() or "name or service not known" in str(e).lower() or "unknown host" in str(e).lower():
            try:
                import json
                import urllib.request
                host = DATABASE_URL.split('@')[1].split('/')[0].split(':')[0]
                resolved_ip = None
                for dns_url in [
                    f"https://dns.google/resolve?name={host}&type=A",
                    f"https://cloudflare-dns.com/dns-query?name={host}&type=A"
                ]:
                    try:
                        req = urllib.request.Request(dns_url, headers={"User-Agent": "RunRush/1.0", "Accept": "application/dns-json"})
                        with urllib.request.urlopen(req, timeout=4) as resp:
                            ans_data = json.loads(resp.read().decode())
                            for ans in ans_data.get("Answer", []):
                                if ans.get("type") == 1 and ans.get("data"):
                                    resolved_ip = ans["data"]
                                    break
                        if resolved_ip:
                            break
                    except Exception:
                        pass

                if not resolved_ip:
                    raise RuntimeError(f"DoH DNS fallback could not resolve host '{host}' via Google or Cloudflare")

                endpoint = host.split('.')[0]
                fallback_url = DATABASE_URL.replace(f"@{host}", f"@{resolved_ip}")
                sep = "&" if "?" in fallback_url else "?"
                fallback_url += f"{sep}options=endpoint%3D{endpoint}"
                pg_pool = psycopg2.pool.ThreadedConnectionPool(1, 20, fallback_url)
                print(f"[RunRush DB] Initialized PostgreSQL connection pool via DoH DNS fallback ({resolved_ip}).")
            except Exception as fb_err:
                print(f"[RunRush DB ERROR] Failed fallback connection pool: {fb_err}")
                pg_pool = None


# --------------- Unified IntegrityError ---------------

if USE_PG:
    IntegrityError = psycopg2.IntegrityError
else:
    IntegrityError = sqlite3.IntegrityError


# --------------- PostgreSQL Wrappers ---------------

class PgCursorWrapper:
    """Wraps a psycopg2 RealDictCursor to behave like sqlite3.Cursor."""

    def __init__(self, cursor):
        self._cursor = cursor

    @property
    def lastrowid(self):
        # psycopg2 doesn't support lastrowid reliably
        # Use RETURNING id in your INSERT queries instead
        return None

    @property
    def rowcount(self):
        # Rows changed by the last UPDATE/DELETE, as sqlite3.Cursor.rowcount.
        # Duels read this to finish and accept challenges.
        return self._cursor.rowcount

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def close(self):
        self._cursor.close()


class PgConnectionWrapper:
    """
    Wraps a psycopg2 connection to behave like sqlite3.Connection.
    - Auto-converts ? placeholders to %s
    - Returns dict-like rows via RealDictCursor
    """

    def __init__(self, pg_conn, pool=None):
        self._conn = pg_conn
        self._pool = pool
        self._closed = False

    def execute(self, sql, params=None):
        """Execute SQL, auto-converting ? → %s for PostgreSQL."""
        _count_query()
        converted_sql = sql.replace("?", "%s")
        cursor = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(converted_sql, params or ())
        return PgCursorWrapper(cursor)

    def commit(self):
        self._conn.commit()
        _forget_current_user()

    def close(self, force=False):
        if not force:
            return
        if self._closed:
            return
        self._closed = True
        _mark_used(self._conn)
        if self._pool:
            try:
                # Defensively rollback any pending or aborted transactions
                # before returning the connection to the pool.
                self._conn.rollback()
            except Exception:
                pass
            self._pool.putconn(self._conn)
        else:
            self._conn.close()

    def rollback(self):
        self._conn.rollback()


class SqliteConnectionWrapper:
    """Wraps a sqlite3 connection to make close() idempotent."""
    def __init__(self, conn):
        self._conn = conn
        self._closed = False
        
    def execute(self, sql, params=None):
        _count_query()
        return self._conn.execute(sql, params or ())
        
    def executescript(self, sql):
        return self._conn.executescript(sql)
        
    def commit(self):
        self._conn.commit()
        _forget_current_user()
        
    def close(self, force=False):
        if not force:
            return
        if self._closed:
            return
        self._closed = True
        self._conn.close()
        
    def rollback(self):
        self._conn.rollback()


# --------------- Connection Factory ---------------

# --------------- Per-request bookkeeping ---------------

def _count_query():
    """Queries per request, reported in the Server-Timing header."""
    try:
        g._rr_queries = g.get("_rr_queries", 0) + 1
    except RuntimeError:  # outside a request or app context
        pass


def _forget_current_user():
    """A commit may have changed the signed-in user's row: drop app.py's per-request copy."""
    try:
        g.pop("_rr_current_user", None)
    except RuntimeError:
        pass


# A pooled connection used in the last few seconds is almost certainly still
# open. Pinging it costs two round trips to the database on every request, so
# only connections that sat idle long enough to have been dropped get checked.
_PING_AFTER_IDLE_SECONDS = 20
_last_used = {}


def _mark_used(raw_conn):
    _last_used[id(raw_conn)] = time.monotonic()


def _needs_ping(raw_conn):
    if raw_conn.closed:
        return False  # already known dead: the caller replaces it
    last = _last_used.get(id(raw_conn))
    return last is None or time.monotonic() - last > _PING_AFTER_IDLE_SECONDS


def _is_conn_alive(conn):
    """Check if a psycopg2 connection is still usable."""
    try:
        conn.cursor().execute("SELECT 1")
        conn.rollback()  # Don't leave an open transaction from the ping
        return True
    except Exception:
        return False


def get_db():
    """
    Returns a database connection.
    - SQLite:  native sqlite3 connection with Row factory
    - PostgreSQL: PgConnectionWrapper (same API as sqlite3)

    For PostgreSQL, pooled connections are health-checked before being
    returned.  Dead connections (e.g. Neon idle-timeout, SSL drop) are
    discarded and replaced with a fresh connection.
    """
    if 'db' not in g or getattr(g.db, '_closed', False):
        if USE_PG:
            if current_app.config.get('TESTING'):
                approved_url = os.environ.get("APPROVED_TEST_DB_URL")
                if DATABASE_URL != approved_url:
                    raise RuntimeError(
                        f"Test database connection blocked! "
                        f"Production URL detected but not explicitly approved via APPROVED_TEST_DB_URL."
                    )
            
            # Ensure pg_pool exists in namespace even if USE_PG was False at import
            _pool = globals().get('pg_pool', None)
            if _pool:
                raw_conn = _pool.getconn()
                if raw_conn.closed or (_needs_ping(raw_conn) and not _is_conn_alive(raw_conn)):
                    # Connection is dead — discard it and open a fresh one
                    try:
                        _pool.putconn(raw_conn, close=True)
                    except Exception:
                        pass
                    raw_conn = psycopg2.connect(DATABASE_URL)
                    g.db = PgConnectionWrapper(raw_conn, pool=None)
                else:
                    g.db = PgConnectionWrapper(raw_conn, pool=_pool)
            else:
                raw_conn = psycopg2.connect(DATABASE_URL)
                g.db = PgConnectionWrapper(raw_conn)
        else:
            db_path = DATABASE_URL.replace("sqlite:///", "")
            conn = sqlite3.connect(db_path, uri=True)
            conn.row_factory = sqlite3.Row
            g.db = SqliteConnectionWrapper(conn)

    return g.db

def close_db(e=None):
    """Close the database connection at the end of the request."""
    db = g.pop('db', None)
    if db is not None:
        db.close(force=True)


# --------------- Profile privacy ---------------
# users.profile_private comes from migrations/020_add_profile_private.sql. Until
# that migration has been run on a database, every profile counts as public and
# no query mentions the column. A "no" answer is re-checked every few minutes so
# the switch starts working soon after the migration, without a restart.

_PROFILE_PRIVACY_CHECK = {"supported": False, "checked_at": 0.0}
_PROFILE_PRIVACY_RECHECK_SECONDS = 300


def profile_privacy_supported():
    """True when the users table has the profile_private column."""
    state = _PROFILE_PRIVACY_CHECK
    if state["supported"]:
        return True
    now = time.monotonic()
    if state["checked_at"] and now - state["checked_at"] < _PROFILE_PRIVACY_RECHECK_SECONDS:
        return False
    state["checked_at"] = now
    conn = get_db()
    try:
        if USE_PG:
            row = conn.execute(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = 'users' AND column_name = 'profile_private'"
            ).fetchone()
            found = row is not None
        else:
            found = any(r[1] == "profile_private" for r in conn.execute("PRAGMA table_info(users)").fetchall())
    except Exception:
        found = False
        try:
            conn.rollback()
        except Exception:
            pass
    finally:
        conn.close()
    state["supported"] = found
    return found


def public_owner_sql(alias):
    """SQL to add to a WHERE clause: the run's owner (alias = users table) has a public profile."""
    if not profile_privacy_supported():
        return ""
    return f" AND COALESCE({alias}.profile_private, 0) = 0"


def is_profile_private(user_row):
    """True when this user (a users row or dict) has switched on Private profile."""
    if user_row is None or not profile_privacy_supported():
        return False
    try:
        value = user_row["profile_private"]
    except (KeyError, IndexError, TypeError):
        return False
    return bool(value)
