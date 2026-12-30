"""
Is the live site up? Run by .github/workflows/site-monitor.yml.

Exit code 0 means up. Exit code 1 means down, with the reason on stdout.

    python scripts/check_site.py https://runrush.onrender.com
"""

import json
import sys
import time
import urllib.error
import urllib.request

ATTEMPTS = 3
TIMEOUT_SECONDS = 100  # a sleeping free Render service takes about a minute to wake
PAUSE_SECONDS = 20


def _fetch(url):
    """(status, lower-case headers, body). Raises OSError when nothing answers."""
    request = urllib.request.Request(url, headers={"User-Agent": "RunRush-site-monitor"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as reply:  # nosec B310 (fixed https address)
            status, headers, body = reply.status, reply.headers, reply.read(20000)
    except urllib.error.HTTPError as err:
        status, headers, body = err.code, err.headers, err.read(20000)
    return status, {k.lower(): v for k, v in headers.items()}, body.decode("utf-8", "replace")


def _problem(status, headers, body):
    """What's wrong with this reply, or None when the site is up."""
    if headers.get("x-render-routing") == "suspend":
        return ("Render has suspended the service. On the free plan that usually means the 750 free hours "
                "for this month ran out. They reset on the 1st. Check Billing in the Render dashboard.")
    try:
        health = json.loads(body)
    except ValueError:
        health = None
    if isinstance(health, dict) and "ok" in health:
        if health["ok"] is True and status == 200:
            return None
        return "The app is running but can't reach its database. Check the project in the Neon console."
    if status == 404 and "x-render-origin-server" in headers:
        return None  # our own app answered: it's up, but on a version from before /healthz
    if status >= 400:
        return f"The site answered with an error (HTTP {status}). Check the logs in the Render dashboard."
    return "Something answered, but it isn't RunRush. Check the service in the Render dashboard."


def check(base_url, fetch=_fetch, wait=time.sleep):
    """None if the site is up, otherwise the reason it isn't. One good answer in ATTEMPTS is enough."""
    problem = None
    for attempt in range(ATTEMPTS):
        if attempt:
            wait(PAUSE_SECONDS)
        try:
            problem = _problem(*fetch(base_url.rstrip("/") + "/healthz"))
        except OSError as err:
            problem = f"The site didn't answer ({err}). Check the service in the Render dashboard."
        if problem is None:
            return None
    return problem


if __name__ == "__main__":
    reason = check(sys.argv[1])
    print(reason or "The site is up.")
    sys.exit(1 if reason else 0)
