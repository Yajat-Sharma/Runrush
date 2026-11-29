-- Migration 018: Add Live Safety Beacons & Emergency Contact Fields
-- Enables real-time read-only safety tracking link for runners.

CREATE TABLE IF NOT EXISTS safety_beacons (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL DEFAULT 'active', -- 'active', 'paused', 'finished', 'expired'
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

CREATE INDEX IF NOT EXISTS idx_safety_beacons_token ON safety_beacons(token);
CREATE INDEX IF NOT EXISTS idx_safety_beacons_user_status ON safety_beacons(user_id, status);

-- Add emergency contact and auto-enable preferences to users table
ALTER TABLE users ADD COLUMN IF NOT EXISTS emergency_contact_name TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS emergency_contact_phone TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS beacon_auto_enable INTEGER DEFAULT 0;
