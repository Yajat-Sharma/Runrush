"""Apply the runs.verification_status column migration to the configured database."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import app
import db


def main():
    with app.app_context():
        conn = db.get_db()
        script = (ROOT / "migrations" / "019_add_run_verification_status.sql").read_text(encoding="utf-8")
        for statement in script.split(";"):
            statement = statement.strip()
            if statement:
                conn.execute(statement)
        conn.commit()
        print("Migration 019 applied successfully! (runs.verification_status is ready)")


if __name__ == "__main__":
    main()
