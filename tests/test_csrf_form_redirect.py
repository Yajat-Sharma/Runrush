"""
A browser form POST rejected by CSRF (e.g. the Log Run form submitted with a
token from an older session) must land back inside the app with a message.

It used to get the raw JSON error body as a full page — a blank screen with no
navigation, which on the installed mobile app left the user stuck.
"""

# Chrome's real navigation Accept header (signed-exchange entry included on purpose:
# Werkzeug's accept_mimetypes.best picks it over text/html).
HTML_ACCEPT = (
    "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,"
    "image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"
)
SAFARI_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

RUN_FORM = {
    "csrf_token": "stale-token-from-an-old-session",
    "date": "2026-12-01",
    "distance": "5",
    "time": "30",
    "run_type": "easy",
}


def _run_count(app):
    from db import get_db
    with app.app_context():
        conn = get_db()
        n = conn.execute("SELECT COUNT(*) AS n FROM runs").fetchone()["n"]
        conn.close()
        return n


def test_stale_csrf_on_log_run_form_redirects_back_with_message(app, auth_client):
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        before = _run_count(app)
        res = auth_client.post("/add", data=RUN_FORM, headers={"Accept": HTML_ACCEPT})

        assert res.status_code == 302, res.get_data(as_text=True)
        assert res.headers["Location"].endswith("/dashboard") or res.headers["Location"].endswith("/")
        assert not res.is_json

        with auth_client.session_transaction() as sess:
            flashes = sess.get("_flashes", [])
        assert any("try again" in msg.lower() for _cat, msg in flashes), flashes

        # Nothing was saved from the rejected request
        assert _run_count(app) == before
    finally:
        app.config["WTF_CSRF_ENABLED"] = False


def test_stale_csrf_redirects_for_safari_accept_header(app, auth_client):
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        res = auth_client.post("/add", data=RUN_FORM, headers={"Accept": SAFARI_ACCEPT})
        assert res.status_code == 302
    finally:
        app.config["WTF_CSRF_ENABLED"] = False


def test_stale_csrf_redirect_ignores_offsite_referrer(app, auth_client):
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        res = auth_client.post(
            "/add",
            data=RUN_FORM,
            headers={"Accept": HTML_ACCEPT, "Referer": "https://evil.example/phish"},
        )
        assert res.status_code == 302
        assert "evil.example" not in res.headers["Location"]
    finally:
        app.config["WTF_CSRF_ENABLED"] = False


def test_stale_csrf_on_fetch_request_still_returns_json(app, auth_client):
    """fetch()/XHR callers (e.g. challenges.js) parse the JSON error and refresh their token."""
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        res = auth_client.post("/add", data=RUN_FORM)  # no HTML Accept header, like fetch()
        assert res.status_code == 400
        assert "CSRF" in res.get_json()["error"]

        res = auth_client.post(
            "/add",
            data=RUN_FORM,
            headers={"Accept": HTML_ACCEPT, "X-Requested-With": "XMLHttpRequest"},
        )
        assert res.status_code == 400
        assert res.is_json
    finally:
        app.config["WTF_CSRF_ENABLED"] = False
