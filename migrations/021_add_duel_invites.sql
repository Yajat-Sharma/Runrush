-- Duel invite links: a runner shares /duel/<token>, and the first friend who accepts gets a 1v1 duel with them.
CREATE TABLE IF NOT EXISTS duel_invites (
    id SERIAL PRIMARY KEY,
    token TEXT NOT NULL UNIQUE,
    inviter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    challenge_type TEXT NOT NULL,
    duration_days INTEGER NOT NULL,
    challenge_timezone TEXT NOT NULL DEFAULT 'UTC',
    status TEXT NOT NULL DEFAULT 'OPEN',
    accepted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    challenge_id INTEGER REFERENCES friendly_challenges(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    accepted_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_duel_invites_inviter ON duel_invites(inviter_id, status);
