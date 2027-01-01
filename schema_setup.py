"""Creating and topping up database tables. Production changes go through migrations/."""

import os

from db import get_db, USE_PG


def _apply_startup_schema_updates():
    """Ensure essential tables and defaults exist in production without requiring manual shell access."""
    if os.environ.get("TESTING"):
        return
    try:
        conn = get_db()
        # 1. monthly_report_preferences
        conn.execute("""
            CREATE TABLE IF NOT EXISTS monthly_report_preferences (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                popup_enabled INTEGER NOT NULL DEFAULT 1,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # 2. monthly_summary_deliveries
        if USE_PG:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS monthly_summary_deliveries (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    year INTEGER NOT NULL,
                    month INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    error TEXT,
                    sent_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, year, month)
                )
            """)
        else:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS monthly_summary_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    year INTEGER NOT NULL,
                    month INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    error TEXT,
                    sent_at TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, year, month),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            """)
        # 3. Ensure indexes
        try:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_msd_user ON monthly_summary_deliveries(user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_msd_status ON monthly_summary_deliveries(status)")
        except Exception:
            pass
        # 5. run_routes — GPS route storage for Live Run Tracker
        if USE_PG:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS run_routes (
                    id SERIAL PRIMARY KEY,
                    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    route_json TEXT NOT NULL,
                    total_distance_km REAL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
        else:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS run_routes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL,
                    route_json TEXT NOT NULL,
                    total_distance_km REAL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
                )
            """)
        try:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_run_routes_run_id ON run_routes(run_id)")
        except Exception:
            pass

        # 6. Ensure runs default to private (is_private: 1 = private, 0 = public)
        if USE_PG:
            try:
                conn.execute("ALTER TABLE runs ADD COLUMN IF NOT EXISTS is_private INTEGER DEFAULT 1")
            except Exception:
                pass
        else:
            try:
                conn.execute("ALTER TABLE runs ADD COLUMN is_private INTEGER DEFAULT 1")
            except Exception:
                pass
        try:
            conn.execute("UPDATE runs SET is_private = 1 WHERE is_private IS NULL")
            conn.commit()
        except Exception:
            pass
        try:
            from services.friendly_challenge_service import create_friendly_challenge_tables
            create_friendly_challenge_tables(conn)
        except Exception as fce:
            print(f"[RunRush DB] Friendly challenges startup schema warning: {fce}", flush=True)
        try:
            from services.duel_invite_service import create_duel_invite_tables
            create_duel_invite_tables(conn)
            conn.commit()
        except Exception as die:
            print(f"[RunRush DB] Duel invites startup schema warning: {die}", flush=True)
        try:
            from services.safety_beacon_service import create_beacon_tables
            create_beacon_tables(conn)
        except Exception as sbe:
            print(f"[RunRush DB] Safety beacon startup schema warning: {sbe}", flush=True)
        conn.close()
    except Exception as e:
        print(f"[RunRush DB] Startup schema check warning: {e}", flush=True)


def init_db():
    conn = get_db()

    if USE_PG:
        print("[RunRush DB] Connected to PostgreSQL. Persistent storage is ACTIVE.")
        # ---- PostgreSQL DDL (all columns from the start) ----
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                pin TEXT NOT NULL,
                display_name TEXT,
                profile_emoji TEXT DEFAULT '🏃🏻',
                weight REAL,
                theme TEXT,
                height REAL,
                last_login TEXT,
                role TEXT DEFAULT 'user',
                status TEXT DEFAULT 'active',
                google_id TEXT UNIQUE,
                google_avatar_url TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS runs (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                date TEXT NOT NULL,
                distance_km REAL NOT NULL,
                time_min REAL NOT NULL,
                pace REAL NOT NULL,
                calories REAL NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                insight TEXT,
                is_private INTEGER DEFAULT 1,
                verification_status TEXT DEFAULT 'unverified'
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS edit_history (
                id SERIAL PRIMARY KEY,
                run_id INTEGER NOT NULL REFERENCES runs(id),
                user_id INTEGER NOT NULL REFERENCES users(id),
                field_name TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT,
                edited_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS activity_logs (
                id SERIAL PRIMARY KEY,
                user_id INTEGER REFERENCES users(id),
                action TEXT NOT NULL,
                details TEXT,
                timestamp TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS admin_notes (
                id SERIAL PRIMARY KEY,
                target_user_id INTEGER NOT NULL REFERENCES users(id),
                author_id INTEGER NOT NULL REFERENCES users(id),
                note TEXT NOT NULL,
                timestamp TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS badges (
                id SERIAL PRIMARY KEY,
                key TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                icon_url TEXT,
                criteria_type TEXT NOT NULL,
                criteria_value REAL NOT NULL
            )
        """)

        conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS google_id TEXT UNIQUE")
        conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS google_avatar_url TEXT")
        conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_emoji TEXT DEFAULT '🏃🏻'")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_google_id ON users(google_id)")

        # PIN recovery token table (PG)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pin_resets (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                code_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                attempts INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                used_at TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_badges (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                badge_id INTEGER NOT NULL REFERENCES badges(id) ON DELETE RESTRICT,
                run_id INTEGER REFERENCES runs(id) ON DELETE SET NULL,
                unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, badge_id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_stats (
                id SERIAL PRIMARY KEY,
                user_id INTEGER UNIQUE NOT NULL REFERENCES users(id),
                total_distance_km REAL DEFAULT 0.0,
                current_streak INTEGER DEFAULT 0,
                best_streak INTEGER DEFAULT 0,
                last_activity_date TEXT,
                updated_at TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS friends (
                id SERIAL PRIMARY KEY,
                follower_id INTEGER NOT NULL REFERENCES users(id),
                followed_id INTEGER NOT NULL REFERENCES users(id),
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (follower_id, followed_id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS run_likes (
                id SERIAL PRIMARY KEY,
                run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (run_id, user_id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_run_likes_run_id ON run_likes(run_id)")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_weekly_goals (
                user_id INTEGER PRIMARY KEY REFERENCES users(id),
                goal_km REAL NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS monthly_goals (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                year INTEGER NOT NULL,
                month INTEGER NOT NULL,
                target_km REAL NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, year, month)
            )
        """)

        # Notifications (migration 006)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                type TEXT NOT NULL,
                created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP,
                audience_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'SENT'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_notifications (
                id SERIAL PRIMARY KEY,
                notification_id INTEGER NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                delivered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                read_at TIMESTAMP,
                UNIQUE(notification_id, user_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS web_push_subscriptions (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                expiration_time DOUBLE PRECISION,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_web_push_subscriptions_user_id "
            "ON web_push_subscriptions(user_id)"
        )

        conn.execute("""
            CREATE TABLE IF NOT EXISTS monthly_summary_deliveries (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                year INTEGER NOT NULL,
                month INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                error TEXT,
                sent_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, year, month)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS monthly_report_views (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                year INTEGER NOT NULL,
                month INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'DISMISSED_DAY_1',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, year, month)
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_monthly_report_views_user "
            "ON monthly_report_views(user_id)"
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS monthly_report_preferences (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                popup_enabled INTEGER NOT NULL DEFAULT 1,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_dashboard_layout (
                user_id INTEGER PRIMARY KEY REFERENCES users(id),
                layout_json TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS challenges (
                id SERIAL PRIMARY KEY,
                key TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                target_value REAL NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_challenge_progress (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                challenge_id INTEGER NOT NULL REFERENCES challenges(id) ON DELETE RESTRICT,
                current_progress REAL DEFAULT 0.0,
                completed_at TIMESTAMP,
                UNIQUE(user_id, challenge_id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_goals (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                goal_type TEXT NOT NULL,
                target_distance_km REAL NOT NULL,
                target_date TEXT NOT NULL,
                days_per_week INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                dashboard_pinned BOOLEAN DEFAULT false,
                race_name TEXT,
                ai_plan_json TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS run_routes (
                id SERIAL PRIMARY KEY,
                run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                route_json TEXT NOT NULL,
                total_distance_km REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        try:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_run_routes_run_id ON run_routes(run_id)")
        except Exception:
            pass

        # Add columns that may not exist (PG migration — uses IF NOT EXISTS, safe to re-run)
        for pg_migration in [
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS run_type TEXT DEFAULT 'easy'",
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS notes TEXT",
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS is_private INTEGER DEFAULT 1",
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS verification_status TEXT DEFAULT 'unverified'",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_private INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS email_weekly_summary INTEGER DEFAULT 1",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS email_monthly_summary INTEGER DEFAULT 1",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS google_id TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS google_email TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS height REAL",
            # Weather / location columns
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS home_city TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS home_latitude REAL",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS home_longitude REAL",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_login_attempts INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TEXT",
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS weather_temp REAL",
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS weather_humidity INTEGER",
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS weather_wind_kph REAL",
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS weather_condition TEXT",
            "ALTER TABLE runs ADD COLUMN IF NOT EXISTS weather_emoji TEXT",
            # PIN recovery columns
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS recovery_email TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS recovery_email_verified INTEGER DEFAULT 0",
            # Public profile columns
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS bio TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS next_race TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_image BYTEA",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_mime_type TEXT",
            # Onboarding redesign columns
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS experience TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS primary_goal TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS frequency TEXT",
            # AI plan columns
            "ALTER TABLE user_goals ADD COLUMN IF NOT EXISTS race_name TEXT",
            "ALTER TABLE user_goals ADD COLUMN IF NOT EXISTS ai_plan_json TEXT",
        ]:
            try:
                conn.execute(pg_migration)
            except Exception:
                pass


    else:
        print(f"DEBUG: init_db using conn {conn._conn}", flush=True)
        print("[RunRush DB WARNING] Connected to SQLite (runs.db). Data is EPHEMERAL on Render/cloud hosting. To persist profiles across deploys, set DATABASE_URL in Render environment variables.")
        # ---- SQLite DDL (with ALTER TABLE migrations) ----
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                pin TEXT NOT NULL
            )
        """)

        # add new columns if they don't exist (SQLite migration style)
        import sqlite3 as _sqlite3
        _alter_columns = [
            "ALTER TABLE users ADD COLUMN display_name TEXT",
            "ALTER TABLE users ADD COLUMN weight REAL",
            "ALTER TABLE users ADD COLUMN theme TEXT",
            "ALTER TABLE users ADD COLUMN height REAL",
            "ALTER TABLE users ADD COLUMN last_login TEXT",
            "ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'user'",
            "ALTER TABLE users ADD COLUMN status TEXT DEFAULT 'active'",
            "ALTER TABLE users ADD COLUMN email TEXT",
            "ALTER TABLE users ADD COLUMN email_weekly_summary INTEGER DEFAULT 1",
            "ALTER TABLE users ADD COLUMN email_monthly_summary INTEGER DEFAULT 1",
            "ALTER TABLE users ADD COLUMN google_id TEXT",
            "ALTER TABLE users ADD COLUMN google_email TEXT",
            # Weather / location columns
            "ALTER TABLE users ADD COLUMN home_city TEXT",
            "ALTER TABLE users ADD COLUMN home_latitude REAL",
            "ALTER TABLE users ADD COLUMN home_longitude REAL",
            "ALTER TABLE users ADD COLUMN failed_login_attempts INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN locked_until TEXT",
            # PIN recovery columns
            "ALTER TABLE users ADD COLUMN recovery_email TEXT",
            "ALTER TABLE users ADD COLUMN recovery_email_verified INTEGER DEFAULT 0",
            # Onboarding redesign columns
            "ALTER TABLE users ADD COLUMN experience TEXT",
            "ALTER TABLE users ADD COLUMN primary_goal TEXT",
            "ALTER TABLE users ADD COLUMN frequency TEXT",
            "ALTER TABLE users ADD COLUMN profile_emoji TEXT DEFAULT '🏃🏻'",
        ]
        for sql in _alter_columns + [
            "ALTER TABLE users ADD COLUMN bio TEXT",
            "ALTER TABLE users ADD COLUMN next_race TEXT",
            "ALTER TABLE users ADD COLUMN avatar_image BLOB",
            "ALTER TABLE users ADD COLUMN avatar_mime_type TEXT",
        ]:
            try:
                conn.execute(sql)
            except _sqlite3.OperationalError:
                pass

        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_google_id ON users(google_id)")

        # PIN recovery token table (SQLite)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pin_resets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                code_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                attempts INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                used_at TEXT,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # runs table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                distance_km REAL NOT NULL,
                time_min REAL NOT NULL,
                pace REAL NOT NULL,
                calories REAL NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # Add columns to runs if missing (SQLite migration — safe to re-run)
        for sql in [
            "ALTER TABLE runs ADD COLUMN created_at TEXT DEFAULT CURRENT_TIMESTAMP",
            "ALTER TABLE runs ADD COLUMN insight TEXT",
            "ALTER TABLE runs ADD COLUMN run_type TEXT DEFAULT 'easy'",
            "ALTER TABLE runs ADD COLUMN notes TEXT",  # Feature: friend mentions
            "ALTER TABLE runs ADD COLUMN verification_status TEXT DEFAULT 'unverified'",
            # Weather columns
            "ALTER TABLE runs ADD COLUMN weather_temp REAL",
            "ALTER TABLE runs ADD COLUMN weather_humidity INTEGER",
            "ALTER TABLE runs ADD COLUMN weather_wind_kph REAL",
            "ALTER TABLE runs ADD COLUMN weather_condition TEXT",
            "ALTER TABLE runs ADD COLUMN weather_emoji TEXT",
            "ALTER TABLE runs ADD COLUMN is_private INTEGER DEFAULT 1",
            "ALTER TABLE users ADD COLUMN profile_private INTEGER DEFAULT 0",
            "ALTER TABLE user_goals ADD COLUMN race_name TEXT",
            "ALTER TABLE user_goals ADD COLUMN ai_plan_json TEXT",
        ]:
            try:
                conn.execute(sql)
            except _sqlite3.OperationalError:
                pass

        # edit_history table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS edit_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                field_name TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT,
                edited_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (run_id) REFERENCES runs(id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # activity logs
        conn.execute("""
            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                action TEXT NOT NULL,
                details TEXT,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # admin notes
        conn.execute("""
            CREATE TABLE IF NOT EXISTS admin_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target_user_id INTEGER NOT NULL,
                author_id INTEGER NOT NULL,
                note TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (target_user_id) REFERENCES users(id),
                FOREIGN KEY (author_id) REFERENCES users(id)
            )
        """)

        # badges table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS badges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                icon_url TEXT,
                criteria_type TEXT NOT NULL,
                criteria_value REAL NOT NULL
            )
        """)

        # user_badges table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_badges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                badge_id INTEGER NOT NULL,
                unlocked_at TEXT DEFAULT CURRENT_TIMESTAMP,
                run_id INTEGER,
                UNIQUE (user_id, badge_id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # user_stats table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER UNIQUE NOT NULL,
                total_distance_km REAL DEFAULT 0.0,
                current_streak INTEGER DEFAULT 0,
                best_streak INTEGER DEFAULT 0,
                last_activity_date TEXT,
                updated_at TEXT,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # friends / follow system
        conn.execute("""
            CREATE TABLE IF NOT EXISTS friends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                follower_id INTEGER NOT NULL,
                followed_id INTEGER NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (follower_id, followed_id),
                FOREIGN KEY (follower_id) REFERENCES users(id),
                FOREIGN KEY (followed_id) REFERENCES users(id)
            )
        """)

        # likes on runs (activity feed)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS run_likes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (run_id, user_id),
                FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_run_likes_run_id ON run_likes(run_id)")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_weekly_goals (
                user_id INTEGER PRIMARY KEY,
                goal_km REAL NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS monthly_goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                year INTEGER NOT NULL,
                month INTEGER NOT NULL,
                target_km REAL NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, year, month)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS monthly_summary_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                year INTEGER NOT NULL,
                month INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                error TEXT,
                sent_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, year, month)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS monthly_report_views (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                year INTEGER NOT NULL,
                month INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'DISMISSED_DAY_1',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, year, month)
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_monthly_report_views_user "
            "ON monthly_report_views(user_id)"
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS monthly_report_preferences (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                popup_enabled INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_dashboard_layout (
                user_id INTEGER PRIMARY KEY,
                layout_json TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS challenges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                target_value REAL NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_challenge_progress (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                challenge_id INTEGER NOT NULL,
                current_progress REAL DEFAULT 0.0,
                completed_at TEXT,
                UNIQUE (user_id, challenge_id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                goal_type TEXT NOT NULL,
                target_distance_km REAL NOT NULL,
                target_date TEXT NOT NULL,
                days_per_week INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                dashboard_pinned BOOLEAN DEFAULT false,
                race_name TEXT,
                ai_plan_json TEXT,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)


        conn.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                type TEXT NOT NULL,
                created_by INTEGER NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                expires_at TEXT,
                audience_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'SENT',
                FOREIGN KEY (created_by) REFERENCES users(id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                notification_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                delivered_at TEXT DEFAULT CURRENT_TIMESTAMP,
                read_at TEXT,
                UNIQUE(notification_id, user_id),
                FOREIGN KEY (notification_id) REFERENCES notifications(id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS run_routes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                route_json TEXT NOT NULL,
                total_distance_km REAL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
            )
        """)
        try:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_run_routes_run_id ON run_routes(run_id)")
        except Exception:
            pass

        conn.execute("""
            CREATE TABLE IF NOT EXISTS web_push_subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                expiration_time REAL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_web_push_subscriptions_user_id "
            "ON web_push_subscriptions(user_id)"
        )

        conn.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                type TEXT NOT NULL,
                created_by INTEGER NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                expires_at TEXT,
                audience_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'SENT',
                FOREIGN KEY (created_by) REFERENCES users(id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                notification_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                delivered_at TEXT DEFAULT CURRENT_TIMESTAMP,
                read_at TEXT,
                UNIQUE(notification_id, user_id),
                FOREIGN KEY (notification_id) REFERENCES notifications(id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS run_routes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                route_json TEXT NOT NULL,
                total_distance_km REAL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
            )
        """)
        try:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_run_routes_run_id ON run_routes(run_id)")
        except Exception:
            pass
    conn.commit()
    
    # Friendly Challenges V1 tables
    try:
        from services.friendly_challenge_service import create_friendly_challenge_tables
        create_friendly_challenge_tables(conn)
    except Exception as fce:
        print(f"[RunRush DB] Friendly challenges init_db warning: {fce}", flush=True)
    try:
        from services.duel_invite_service import create_duel_invite_tables
        create_duel_invite_tables(conn)
        conn.commit()
    except Exception as die:
        print(f"[RunRush DB] Duel invites init_db warning: {die}", flush=True)

    # Live Safety Beacons table
    try:
        from services.safety_beacon_service import create_beacon_tables
        create_beacon_tables(conn)
    except Exception as sbe:
        print(f"[RunRush DB] Safety beacon init_db warning: {sbe}", flush=True)

    # Seed badges and challenges
    import os
    seed_path = os.path.join(os.path.dirname(__file__), 'migrations', '002_seed_badges_challenges.sql')
    if os.path.exists(seed_path):
        with open(seed_path, 'r', encoding='utf-8') as f:
            seed_sql = f.read()
        try:
            db_url = os.environ.get("DATABASE_URL", "")
            is_postgres = db_url.startswith("postgres")
            if is_postgres:
                conn.execute(seed_sql)
            else:
                conn.executescript(seed_sql)
            conn.commit()
        except Exception as e:
            print(f"Warning: Failed to seed DB (it may already be seeded): {e}")
