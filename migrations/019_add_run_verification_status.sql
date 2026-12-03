-- Migration 019: Add verification_status column to runs
--
-- app.py's add_run(), the live-GPS run endpoints, and services/run_service.py
-- all insert a `verification_status` value ('verified' | 'unverified') on every
-- new run, but this column was only ever added to app.py's init_db()
-- bootstrap (never run automatically, per this folder's Production Safety
-- Rules) and was missing from this migrations/ folder. Any environment whose
-- database was never patched with the matching ALTER TABLE has every INSERT
-- INTO runs fail with `psycopg2.errors.UndefinedColumn: column
-- "verification_status" of relation "runs" does not exist` -- silently,
-- because the route's blanket try/except turns it into a generic
-- "Something went wrong" flash and a 302 redirect, so runs never save but
-- look like they did.

ALTER TABLE runs ADD COLUMN IF NOT EXISTS verification_status TEXT DEFAULT 'unverified';
