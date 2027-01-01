"""Maintenance commands: run `flask --app app <command>`."""

import click
import os

from core import app
from db import get_db
from extensions import bcrypt
from schema_setup import init_db
from services.streak_service import calculate_streak_for_user, recalculate_user_stats


@app.cli.command("init-db")
def init_db_command():
    """Initialize the database (create tables)."""
    init_db()


@app.cli.command("migrate-pins")
@click.option("--dry-run", is_flag=True, default=False, help="Preview changes without writing to DB.")
def migrate_pins(dry_run):
    """
    Hash all plaintext PINs in the users table using bcrypt.

    Run ONLY against a local copy / backup of the database, never production.
    Idempotent: already-hashed PINs (starting with '$2') are skipped.
    """
    conn = get_db()
    users = conn.execute("SELECT id, username, pin FROM users").fetchall()
    updated = 0
    skipped = 0
    for u in users:
        raw_pin = u["pin"] or ""
        if raw_pin.startswith("$2"):  # already a bcrypt hash
            click.echo(f"  SKIP  user={u['username']} (already hashed)")
            skipped += 1
            continue
        hashed = bcrypt.generate_password_hash(raw_pin)
        if not dry_run:
            conn.execute("UPDATE users SET pin = ? WHERE id = ?", (hashed, u["id"]))
        click.echo(f"  {'DRY ' if dry_run else ''}HASH  user={u['username']}")
        updated += 1
    if not dry_run:
        conn.commit()
    conn.close()
    click.echo(f"\nDone. Updated={updated}, Skipped={skipped}" + (" (dry-run, no changes written)" if dry_run else ""))


@app.cli.command("preview-monthly-summary")
@click.option("--user-id", type=int, required=True, help="User ID to build the summary for.")
@click.option("--year", type=int, required=True, help="Calendar year, e.g. 2026.")
@click.option("--month", type=int, required=True, help="Calendar month, 1-12.")
@click.option("--output", type=str, default=None,
              help="Path to write the rendered HTML. Defaults to "
                   "dev_previews/monthly_summary_<user_id>_<year>_<month>.html")
def preview_monthly_summary(user_id, year, month, output):
    """
    Render a specific user's monthly summary email locally and save it to
    disk. Does NOT send anything — no Resend call is made here at all.

    Example:
        flask preview-monthly-summary --user-id 3 --year 2026 --month 9
    """
    from services.monthly_summary_service import build_monthly_summary
    from services.monthly_summary_renderer import render_html, render_subject

    if not (1 <= month <= 12):
        click.echo(f"Error: --month must be 1-12, got {month}", err=True)
        raise SystemExit(1)

    try:
        summary = build_monthly_summary(user_id, year, month)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)

    subject = render_subject(summary)
    html_out = render_html(summary)

    if not output:
        output = os.path.join("dev_previews", f"monthly_summary_{user_id}_{year}_{month:02d}.html")
    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    with open(output, "w", encoding="utf-8") as f:
        f.write(html_out)

    def _safe_echo(text):
        # Some terminals (notably the default Windows console codepage) can't
        # encode emoji/non-ASCII — never let a print crash the command after
        # the file has already been written successfully. click's own stream
        # wrapper doesn't reliably reflect the real console codepage, so we
        # go straight for the lowest common denominator: ASCII, with
        # unsupported characters replaced rather than raising.
        try:
            click.echo(text)
        except UnicodeEncodeError:
            click.echo(text.encode("ascii", errors="replace").decode("ascii"))

    _safe_echo(f"User:          {summary.display_name} (id={user_id})")
    _safe_echo(f"Month:         {summary.month_label}")
    _safe_echo(f"Has activity:  {summary.has_activity}")
    if summary.has_activity:
        _safe_echo(f"Total km:      {summary.total_distance_km}")
        _safe_echo(f"Total runs:    {summary.total_runs}")
        _safe_echo(f"New PBs:       {[pb.metric for pb in summary.personal_bests]}")
        _safe_echo(f"Achievements:  {[a.badge_key for a in summary.achievements]}")
    _safe_echo(f"Subject:       {subject}")
    _safe_echo(f"Saved to:      {output}")
    _safe_echo("\n(No email was sent — this command never calls the email provider.)")


@app.cli.command("resync-user-stats")
@click.option("--apply", "apply_changes", is_flag=True, default=False,
              help="Write the repairs. Without it, only report which users are out of sync.")
def resync_user_stats_command(apply_changes):
    """
    Report (and with --apply, repair) users whose cached user_stats disagree
    with their runs. Compares total distance and best streak; current streak
    is not compared because it legitimately goes stale as days pass without a
    run, but --apply refreshes it for every user it repairs.

    Back up first and review the report before using --apply on a real
    database.
    """
    conn = get_db()
    rows = conn.execute(
        """
        SELECT u.id, u.username,
               us.total_distance_km AS cached_total, us.best_streak AS cached_best,
               COALESCE(r.total, 0) AS actual_total
        FROM users u
        LEFT JOIN user_stats us ON us.user_id = u.id
        LEFT JOIN (SELECT user_id, SUM(distance_km) AS total FROM runs GROUP BY user_id) r
               ON r.user_id = u.id
        ORDER BY u.id
        """
    ).fetchall()
    conn.close()

    drifted = []
    for row in rows:
        _, actual_best = calculate_streak_for_user(row["id"])
        missing = row["cached_total"] is None
        total_off = (not missing) and abs(row["cached_total"] - row["actual_total"]) > 0.005
        best_off = (not missing) and (row["cached_best"] or 0) != actual_best
        if (missing and row["actual_total"] > 0) or total_off or best_off:
            drifted.append(row)
            cached = "none" if missing else f"{row['cached_total']:.2f} km / best {row['cached_best']}"
            click.echo(f"  {row['username']} (id {row['id']}): cached {cached} -> actual "
                       f"{row['actual_total']:.2f} km / best {actual_best}")

    click.echo(f"{len(drifted)} user(s) out of sync.")
    if apply_changes:
        for row in drifted:
            recalculate_user_stats(row["id"])
        click.echo(f"Repaired {len(drifted)} user(s).")
    elif drifted:
        click.echo("Dry run -- re-run with --apply to write these repairs.")
