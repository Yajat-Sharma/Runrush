-- schema.sql
-- Target PostgreSQL schema for RunRush Phase A Implementation

CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    pin TEXT NOT NULL,
    display_name TEXT,
    profile_emoji TEXT DEFAULT '🏃🏻',
    weight REAL,
    height REAL,
    theme TEXT,
    role TEXT DEFAULT 'user',
    status TEXT DEFAULT 'active',
    email TEXT,
    home_city TEXT,
    home_latitude REAL,
    home_longitude REAL,
    google_id TEXT UNIQUE,
    google_email TEXT,
    recovery_email TEXT,
    recovery_email_verified BOOLEAN DEFAULT FALSE,
    bio TEXT,
    experience TEXT,
    primary_goal TEXT,
    frequency TEXT,
    next_race TEXT,
    avatar_image BYTEA,
    avatar_mime_type TEXT,
    emergency_contact_name TEXT,
    emergency_contact_phone TEXT,
    beacon_auto_enable INTEGER DEFAULT 0,
    last_login TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE runs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    date TIMESTAMP NOT NULL,
    distance_km REAL NOT NULL,
    time_min REAL NOT NULL,
    pace REAL NOT NULL,
    calories REAL NOT NULL,
    run_type TEXT DEFAULT 'easy',
    notes TEXT,
    insight TEXT,
    weather_temp REAL,
    weather_wind_kph REAL,
    weather_humidity INTEGER,
    weather_condition TEXT,
    weather_emoji TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE user_stats (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    total_distance_km REAL DEFAULT 0.0,
    current_streak INTEGER DEFAULT 0,
    best_streak INTEGER DEFAULT 0,
    last_activity_date TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE user_weekly_goals (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    goal_km REAL NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE monthly_goals (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    year INTEGER NOT NULL,
    month INTEGER NOT NULL,
    target_km REAL NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, year, month)
);

CREATE TABLE user_goals (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    goal_type TEXT NOT NULL,
    target_distance_km REAL NOT NULL,
    target_date TIMESTAMP NOT NULL,
    days_per_week INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    dashboard_pinned BOOLEAN DEFAULT FALSE,
    race_name TEXT,
    ai_plan_json TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE badges (
    id SERIAL PRIMARY KEY,
    key TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    criteria_type TEXT NOT NULL,
    criteria_value REAL NOT NULL,
    icon_url TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE user_badges (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    badge_id INTEGER NOT NULL REFERENCES badges(id) ON DELETE RESTRICT,
    run_id INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, badge_id)
);

CREATE TABLE challenges (
    id SERIAL PRIMARY KEY,
    key TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    target_value REAL NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE user_challenge_progress (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    challenge_id INTEGER NOT NULL REFERENCES challenges(id) ON DELETE RESTRICT,
    current_progress REAL DEFAULT 0.0,
    completed_at TIMESTAMP,
    UNIQUE(user_id, challenge_id)
);

CREATE TABLE friends (
    id SERIAL PRIMARY KEY,
    follower_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    followed_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(follower_id, followed_id)
);

CREATE TABLE edit_history (
    id SERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    field_name TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    edited_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE activity_logs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    details TEXT,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE admin_notes (
    id SERIAL PRIMARY KEY,
    target_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    note TEXT NOT NULL,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE pin_resets (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    attempts INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    used_at TIMESTAMP
);

CREATE TABLE notifications (
    id SERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    type TEXT NOT NULL,
    created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP,
    audience_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'SENT'
);

CREATE TABLE user_notifications (
    id SERIAL PRIMARY KEY,
    notification_id INTEGER NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    delivered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    read_at TIMESTAMP,
    UNIQUE(notification_id, user_id)
);

CREATE TABLE web_push_subscriptions (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    expiration_time DOUBLE PRECISION,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE monthly_summary_deliveries (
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
);

CREATE TABLE monthly_report_views (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    year INTEGER NOT NULL,
    month INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'DISMISSED_DAY_1',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, year, month)
);

CREATE TABLE monthly_report_preferences (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    popup_enabled INTEGER NOT NULL DEFAULT 1,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE friendly_challenges (
    id SERIAL PRIMARY KEY,
    challenger_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    opponent_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    challenge_type TEXT NOT NULL,
    challenge_mode TEXT NOT NULL DEFAULT '1V1',
    max_participants INTEGER NOT NULL DEFAULT 2,
    title TEXT,
    message TEXT,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    challenge_timezone TEXT NOT NULL DEFAULT 'UTC',
    status TEXT NOT NULL DEFAULT 'INVITED',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    responded_at TIMESTAMP,
    expires_at TIMESTAMP,
    completed_at TIMESTAMP,
    winner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    result_type TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CHECK (opponent_id IS NULL OR challenger_id != opponent_id)
);

CREATE TABLE challenge_participants (
    id SERIAL PRIMARY KEY,
    challenge_id INTEGER NOT NULL REFERENCES friendly_challenges(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    invitation_status TEXT NOT NULL DEFAULT 'ACCEPTED',
    final_score REAL DEFAULT 0.0,
    score_unit TEXT NOT NULL,
    result TEXT DEFAULT 'PENDING',
    rank INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(challenge_id, user_id)
);

CREATE TABLE challenge_awards (
    id SERIAL PRIMARY KEY,
    challenge_id INTEGER NOT NULL REFERENCES friendly_challenges(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    award_type TEXT NOT NULL DEFAULT 'FRIENDLY_CHALLENGE_WIN',
    rank INTEGER DEFAULT 1,
    awarded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(challenge_id, user_id)
);

CREATE TABLE challenge_activity (
    id SERIAL PRIMARY KEY,
    challenge_id INTEGER NOT NULL REFERENCES friendly_challenges(id) ON DELETE CASCADE,
    actor_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    activity_type TEXT NOT NULL,
    metadata TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE safety_beacons (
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
);

-- Target Indexes
CREATE INDEX idx_safety_beacons_token ON safety_beacons(token);
CREATE INDEX idx_safety_beacons_user_status ON safety_beacons(user_id, status);
CREATE INDEX idx_runs_user_date ON runs(user_id, date DESC);
CREATE INDEX idx_runs_date ON runs(date DESC);
CREATE INDEX idx_friends_follower ON friends(follower_id);
CREATE INDEX idx_friends_followed ON friends(followed_id);
CREATE INDEX idx_user_badges_user_id ON user_badges(user_id);
CREATE INDEX idx_edit_history_run_id ON edit_history(run_id);
CREATE INDEX idx_user_goals_user_id ON user_goals(user_id);
CREATE INDEX idx_activity_logs_user_id ON activity_logs(user_id);
CREATE INDEX idx_pin_resets_user_id ON pin_resets(user_id);
CREATE INDEX idx_user_notifications_user_id ON user_notifications(user_id);
CREATE INDEX idx_user_notifications_notification_id ON user_notifications(notification_id);
CREATE INDEX idx_user_notifications_unread ON user_notifications(user_id) WHERE read_at IS NULL;
CREATE INDEX idx_web_push_subscriptions_user_id ON web_push_subscriptions(user_id);
CREATE INDEX idx_notifications_created_at ON notifications(created_at DESC);
CREATE INDEX idx_monthly_summary_deliveries_user ON monthly_summary_deliveries(user_id);
CREATE INDEX idx_monthly_summary_deliveries_status ON monthly_summary_deliveries(status);
CREATE INDEX idx_monthly_report_views_user ON monthly_report_views(user_id);
CREATE INDEX idx_friendly_challenges_status ON friendly_challenges(status);
CREATE INDEX idx_friendly_challenges_challenger ON friendly_challenges(challenger_id);
CREATE INDEX idx_friendly_challenges_opponent ON friendly_challenges(opponent_id);
CREATE INDEX idx_friendly_challenges_dates ON friendly_challenges(start_date, end_date);
CREATE INDEX idx_challenge_participants_user ON challenge_participants(user_id);
CREATE INDEX idx_challenge_participants_challenge ON challenge_participants(challenge_id);
CREATE INDEX idx_challenge_awards_user ON challenge_awards(user_id);
CREATE INDEX idx_challenge_awards_challenge ON challenge_awards(challenge_id);
CREATE INDEX idx_challenge_activity_challenge ON challenge_activity(challenge_id);
CREATE INDEX idx_friendly_challenges_mode ON friendly_challenges(challenge_mode);
CREATE INDEX idx_challenge_participants_invitation_status ON challenge_participants(invitation_status);
