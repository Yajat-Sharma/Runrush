-- 022: columns the app has always used but no migration created.
-- Without them nobody can sign in to a database built from this folder.
-- The live database already has them, so this changes nothing there.
ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_login_attempts INTEGER DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS google_avatar_url TEXT;

CREATE TABLE IF NOT EXISTS user_dashboard_layout (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    layout_json TEXT NOT NULL
);
