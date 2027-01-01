"""The weekly summary email."""

import html
import os

from db import get_db
from utils.dates import get_current_week_range, get_today
from utils.formatting import format_pace
from utils.public_url import public_base_url


def send_weekly_summary(user_id):
    """
    Send a weekly run summary email to a user via the Resend API.
    Uses only stdlib (urllib) — no extra packages required.
    Returns True on success, False on any failure.
    """
    import json as _json
    import urllib.request as _url_req
    import urllib.error as _url_err

    api_key    = os.environ.get("RESEND_API_KEY", "")
    from_email = os.environ.get("RESEND_FROM_EMAIL", "RunRush <noreply@runrush.app>")

    if not api_key:
        return False

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        conn.close()
        return False

    user_email = (user["email"] if "email" in user.keys() else None) or (user["google_email"] if "google_email" in user.keys() else None)
    opt_in     = user["email_weekly_summary"] if "email_weekly_summary" in user.keys() else 1
    if not user_email or not opt_in:
        conn.close()
        return False

    today      = get_today()
    week_start, week_end = get_current_week_range(today)

    week_runs = conn.execute(
        "SELECT distance_km, time_min, pace, calories FROM runs WHERE user_id = ? AND date BETWEEN ? AND ?",
        (user_id, week_start.strftime("%Y-%m-%d"), week_end.strftime("%Y-%m-%d"))
    ).fetchall()

    stats_row = conn.execute(
        "SELECT current_streak FROM user_stats WHERE user_id = ?", (user_id,)
    ).fetchone()
    conn = get_db()
    wg_row = conn.execute("SELECT goal_km FROM user_weekly_goals WHERE user_id = ?", (user_id,)).fetchone()
    weekly_goal = wg_row["goal_km"] if wg_row else None

    name              = user["display_name"] or user["username"]
    safe_name         = html.escape(name)
    total_km          = sum(r["distance_km"] for r in week_runs)
    total_runs_count  = len(week_runs)
    avg_pace          = (sum(r["pace"] for r in week_runs) / total_runs_count) if total_runs_count > 0 else 0
    streak            = stats_row["current_streak"] if stats_row else 0
    
    conn.close()
    goal_html = ""
    if weekly_goal and weekly_goal > 0:
        pct = min(100, round(total_km / weekly_goal * 100))
        goal_html = f"<p style='text-align:center;color:#888;margin-top:0;'>Goal: <b style='color:#F5A623'>{total_km:.1f} / {weekly_goal:.0f} km</b> — {pct}%</p>"

    if total_runs_count == 0:
        motivation = "No runs this week — next week is a fresh start! 💪"
    elif weekly_goal and total_km >= weekly_goal:
        motivation = "🎉 You crushed your weekly goal! Amazing work!"
    elif streak >= 7:
        motivation = f"🔥 {streak}-day streak! You are on fire!"
    else:
        motivation = "Keep running — every step counts! 🏃"

    html_body = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"></head>
<body style="margin:0;padding:20px;background:#09090f;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
<div style="max-width:560px;margin:0 auto;background:#0d0d1a;border-radius:20px;overflow:hidden;">
  <div style="background:linear-gradient(135deg,#F5A623 0%,#ff6b35 100%);padding:32px;text-align:center;">
    <div style="font-size:2.5rem;">🏃</div>
    <h1 style="margin:8px 0 4px;color:#000;font-size:1.5rem;font-weight:800;">RunRush</h1>
    <p style="margin:0;color:rgba(0,0,0,0.65);font-size:0.9rem;">Weekly Summary for {safe_name}</p>
  </div>
  <div style="padding:28px 32px;">
    <p style="color:#ccc;margin-top:0;">{motivation}</p>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:20px;">
      <div style="background:#1a1a2e;border-radius:12px;padding:18px;text-align:center;">
        <div style="font-size:1.8rem;font-weight:800;color:#F5A623;">{total_km:.1f}</div>
        <div style="color:#666;font-size:0.78rem;margin-top:4px;">KM THIS WEEK</div>
      </div>
      <div style="background:#1a1a2e;border-radius:12px;padding:18px;text-align:center;">
        <div style="font-size:1.8rem;font-weight:800;color:#4dadff;">{total_runs_count}</div>
        <div style="color:#666;font-size:0.78rem;margin-top:4px;">RUNS LOGGED</div>
      </div>
      <div style="background:#1a1a2e;border-radius:12px;padding:18px;text-align:center;">
        <div style="font-size:1.8rem;font-weight:800;color:#b0ff4f;">{streak}</div>
        <div style="color:#666;font-size:0.78rem;margin-top:4px;">DAY STREAK 🔥</div>
      </div>
      <div style="background:#1a1a2e;border-radius:12px;padding:18px;text-align:center;">
        <div style="font-size:1.8rem;font-weight:800;color:#d988ff;">{format_pace(avg_pace)}</div>
        <div style="color:#666;font-size:0.78rem;margin-top:4px;">AVG MIN/KM</div>
      </div>
    </div>
    {goal_html}
    <div style="text-align:center;margin-top:24px;">
      <a href="{public_base_url()}/dashboard"
         style="background:#F5A623;color:#000;padding:13px 32px;border-radius:50px;text-decoration:none;font-weight:700;font-size:0.95rem;">Open Dashboard →</a>
    </div>
    <p style="color:#333;font-size:0.75rem;text-align:center;margin-top:24px;">You're receiving this because you opted in.
      <a href="{public_base_url()}/settings" style="color:#555;">Change preferences</a>
    </p>
  </div>
</div></body></html>"""

    payload = _json.dumps({
        "from":    from_email,
        "to":      [user_email],
        "subject": f"🏃 {name}'s Weekly Running Summary – RunRush",
        "html":    html_body
    }).encode("utf-8")

    req = _url_req.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type":  "application/json"
        }
    )
    try:
        with _url_req.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except (_url_err.URLError, Exception):
        return False
