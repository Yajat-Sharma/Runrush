-- Undo 020: drop the private profile switch.
ALTER TABLE users DROP COLUMN IF EXISTS profile_private;
