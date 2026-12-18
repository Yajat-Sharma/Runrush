-- Private profile switch (Settings -> Profile). 0 = public profile (default), 1 = private.
-- While a profile is private, none of that runner's runs are shown to anyone else.
ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_private INTEGER DEFAULT 0;
