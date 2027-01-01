"""Who may see a runner's runs: the profile switch and the per-run switch."""

import db

# What other people may see of someone's runs (added to a WHERE clause)
PUBLIC_RUNS_ONLY = " AND COALESCE(is_private, 1) = 0"


def default_run_private(user_row):
    """A run saved without a Public/Private choice follows the profile."""
    return 1 if db.is_profile_private(user_row) else 0


def privacy_choice(value, default):
    """Read a Public/Private choice from JSON or a form; missing means the default."""
    if value is None or value == "":
        return default
    return 1 if value in (True, 1, "1", "true", "True", "on") else 0


def profile_private_for(user_id):
    """True when this runner has switched on Private profile (False before migration 020)."""
    if not user_id or not db.profile_privacy_supported():
        return False
    conn = db.get_db()
    row = conn.execute("SELECT COALESCE(profile_private, 0) AS p FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return bool(row and row["p"])


def profile_hidden_from(target_id, viewer):
    """A private profile shows its runs only to its owner."""
    is_owner = viewer is not None and viewer["id"] == target_id
    return not is_owner and profile_private_for(target_id)
