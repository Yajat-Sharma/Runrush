"""
RunRush. `gunicorn app:app` serves it; `python app.py` runs it locally.

core.py builds the Flask app, routes/ holds the pages and endpoints by feature,
and services/ holds the logic behind them.
"""

import os

from core import app, asset, oauth  # noqa: F401  (core comes first: it loads .env)
from schema_setup import _apply_startup_schema_updates, init_db  # noqa: F401

import cli  # noqa: F401
import routes  # noqa: F401

with app.app_context():
    _apply_startup_schema_updates()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0").lower() in ("1", "true", "yes")
    app.run(debug=debug_mode, host="0.0.0.0", port=5000)
