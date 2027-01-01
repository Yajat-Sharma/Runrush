---
name: database-change
description: Add or change a RunRush database table or column safely, with a migration, a rollback and code that works before and after it runs. Use for any new column, table, index or constraint, or when a feature works locally but silently fails on the live site.
---

# Database change

Migrations do not run by themselves. Code that needs a column the live database lacks fails there, often silently, so every change needs all of these:

1. **Migration:** `migrations/NNN_short_name.sql`, with the next free number. Use `IF NOT EXISTS` so running it twice is harmless. Start with a comment saying what it is for.
2. **Rollback:** `migrations/NNN_short_name.rollback.sql`.
3. **Fresh databases:** make the same change in `init_db()` in `schema_setup.py`, in both the Postgres and the SQLite half.
4. **Code that survives both states:** it must still work if it is deployed before the migration runs. `profile_privacy_supported()` in `db.py` shows how.
5. **Account deletion:** add any table that holds someone's data to `_USER_TABLES` or `_RUN_TABLES` in `services/account_service.py`.
6. **Test:** run `python scripts/check.py --postgres`. It builds a database from `migrations/` the way the live one was built.

## SQL that runs on both engines

- Write `?` placeholders; `db.py` converts them. Never put a value into the SQL text.
- `runs.date` is a TIMESTAMP on Postgres and text on SQLite: use `CAST(date AS TEXT)` before `substr`, and `str(row["date"])[:10]` in Python.
- Postgres needs every selected column grouped or aggregated. SQLite does not complain.
- Get new ids with `RETURNING id`, not `lastrowid`.
- Use `ON CONFLICT (...) DO UPDATE` for "insert or update".

## Before deploying

Never run a migration on the live database yourself. Show the owner the SQL, say what it changes and whether it can be undone, and give them the command. It should run before the code that needs it is deployed, unless the code handles both states.

`.env` on the owner's computer points at the live database. Anything started without setting `DATABASE_URL` uses it.
