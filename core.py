"""The Flask app itself: security headers, sessions, sign-in state and helpers every page uses."""

try:
    from dotenv import load_dotenv
    load_dotenv()  # before anything reads the environment
except ImportError:
    pass

import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse

from authlib.integrations.flask_client import OAuth
from flask import flash, Flask, g, jsonify, redirect, request, session, url_for
from flask_talisman import Talisman
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix

from db import close_db, get_db
from extensions import bcrypt, csrf, limiter
from services.privacy_service import default_run_private
from utils.formatting import format_duration, format_pace, format_run_day, format_run_pace
from utils.public_url import public_base_url, public_host


app = Flask(__name__)


app.teardown_appcontext(close_db)


# Render proxy support: trust reverse proxy headers BEFORE enabling HTTPS enforcement
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


# Keep users logged in for a full year — no surprise sign-outs on mobile PWA
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=365)


app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'


app.config['SESSION_COOKIE_HTTPONLY'] = True


# Secure cookies are only ever sent back by the browser over HTTPS (localhost
# is exempted as a "secure context", but a phone reached over plain HTTP via
# a LAN IP like http://192.168.x.x is not). Forcing this True unconditionally
# meant the session cookie set on /login was silently dropped by the browser
# on every later request when testing over plain HTTP from another device —
# login appeared to work once, then every subsequent request looked logged
# out, and a POST to /add from such a session never reached a logged-in user.
# Only require Secure outside explicit local development.
app.config['SESSION_COOKIE_SECURE'] = os.environ.get("FLASK_ENV") != "development"


app.config['WTF_CSRF_TIME_LIMIT'] = None  # No expiration for CSRF tokens; tied to session lifetime


# Content Security Policy (Report-Only) inventory
CSP_POLICY = {
    'default-src': "'self'",
    'script-src': [
        "'self'",
        "https://cdn.jsdelivr.net",
        "https://cdnjs.cloudflare.com",
    ],
    'style-src': [
        "'self'",
        "https://cdn.jsdelivr.net",
        "https://cdnjs.cloudflare.com",
        "https://fonts.googleapis.com",
        "'unsafe-inline'",
    ],
    'style-src-attr': [
        "'unsafe-inline'",
    ],
    'font-src': [
        "'self'",
        "https://fonts.gstatic.com",
        "https://cdnjs.cloudflare.com",
        "https://cdn.jsdelivr.net",
        "data:",
    ],
    'img-src': [
        "'self'",
        "data:",
        "blob:",
        "https:",
        "https://*.tile.openstreetmap.org",
        "https://*.basemaps.cartocdn.com",
        "https://basemaps.cartocdn.com",
    ],
    'connect-src': [
        "'self'",
        "https:",
        "wss:",
        "ws:",
    ],
    'worker-src': "'self'",
    'manifest-src': "'self'",
    'object-src': "'none'",
    'base-uri': "'self'",
    'form-action': "'self'",
    'frame-ancestors': "'none'",
    'report-to': 'csp-endpoint',
}


class RunRushTalisman(Talisman):
    @property
    def force_https(self):
        app_obj = getattr(self, 'app', None)
        if app_obj and 'FORCE_HTTPS' in app_obj.config:
            return bool(app_obj.config['FORCE_HTTPS'])
        if 'FORCE_HTTPS' in os.environ:
            return os.environ.get('FORCE_HTTPS', '1').lower() in ('1', 'true', 'yes')
        if app_obj:
            return not (app_obj.debug or app_obj.testing or os.environ.get('TESTING') == '1')
        return os.environ.get('TESTING') != '1'

    @force_https.setter
    def force_https(self, value):
        self._force_https_val = value

    @property
    def content_security_policy_report_only(self):
        app_obj = getattr(self, 'app', None)
        if app_obj and 'CSP_ENFORCE' in app_obj.config:
            return not bool(app_obj.config['CSP_ENFORCE'])
        return os.environ.get("CSP_ENFORCE", "0").lower() not in ("1", "true", "yes")

    @content_security_policy_report_only.setter
    def content_security_policy_report_only(self, value):
        self._csp_report_only_val = value


talisman = RunRushTalisman(
    app,
    strict_transport_security=True,
    strict_transport_security_preload=False,
    strict_transport_security_max_age=31536000,
    strict_transport_security_include_subdomains=True,
    x_content_type_options=True,
    referrer_policy='strict-origin-when-cross-origin',
    frame_options='DENY',
    permissions_policy='geolocation=(self), microphone=(self), bluetooth=(self), camera=(), payment=(), usb=()',
    content_security_policy=CSP_POLICY,
    content_security_policy_report_uri='/csp-report',
    content_security_policy_report_only=True,
    content_security_policy_nonce_in=['script-src', 'style-src'],
    session_cookie_secure=False,
)


_ASSET_VERSIONS = {}


@app.template_global()
def asset(filename):
    """URL of a static file with a version that changes only when the file does.

    Browsers keep versioned files for a year (see set_reporting_endpoints_header).
    """
    path = os.path.join(app.static_folder, filename)
    modified = os.path.getmtime(path)
    cached = _ASSET_VERSIONS.get(filename)
    if cached is None or cached[0] != modified:
        with open(path, "rb") as fh:
            cached = (modified, hashlib.sha256(fh.read()).hexdigest()[:10])
        _ASSET_VERSIONS[filename] = cached
    return url_for("static", filename=filename, v=cached[1])


@app.before_request
def _start_request_timer():
    # Registered before the other before_request hooks, so it runs first.
    # Reset per-request state too, in case the app context outlives one request.
    g._rr_started = time.perf_counter()
    g._rr_queries = 0
    g.pop("_rr_current_user", None)


@app.after_request
def set_reporting_endpoints_header(response):
    """Pair with the CSP 'report-to' directive (report-uri is deprecated)."""
    response.headers['Reporting-Endpoints'] = 'csp-endpoint="/csp-report"'
    # How long the server spent, and how many database queries it made:
    # visible in the browser's network panel, useful for spotting slow pages.
    started = g.get("_rr_started")
    if started is not None:
        response.headers["Server-Timing"] = (
            f'app;dur={(time.perf_counter() - started) * 1000:.0f}, db;desc="queries {g.get("_rr_queries", 0)}"'
        )
    # A file requested with ?v=... changes its URL whenever it changes, so the
    # browser can keep it for a year instead of re-checking it on every visit.
    if request.path.startswith("/static/") and request.args.get("v") and response.status_code == 200:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


MAX_CSP_REPORT_SIZE = 10 * 1024  # 10 KB limit


@app.route('/csp-report', methods=['POST'])
@csrf.exempt
@limiter.limit('60/minute')
def csp_report():
    """Accept and log Content Security Policy violation reports."""
    if request.content_length and request.content_length > MAX_CSP_REPORT_SIZE:
        return jsonify({'error': 'Payload too large'}), 413

    raw_data = request.get_data(cache=False, as_text=False)
    if len(raw_data) > MAX_CSP_REPORT_SIZE:
        return jsonify({'error': 'Payload too large'}), 413

    try:
        report_data = json.loads(raw_data.decode('utf-8', errors='replace')) if raw_data else {}
    except Exception:
        report_data = {}

    # Legacy 'report-uri' sends a single {"csp-report": {...}} object; the
    # Reporting API ('report-to') sends a batch: [{"type": "csp-violation", "body": {...}}, ...].
    if isinstance(report_data, list):
        reports = [r.get('body', {}) for r in report_data if isinstance(r, dict)]
    elif isinstance(report_data, dict):
        reports = [report_data.get('csp-report', report_data)]
    else:
        reports = []

    for csp_rep in reports:
        if not isinstance(csp_rep, dict):
            continue

        document_uri = str(csp_rep.get('document-uri', csp_rep.get('documentURL', ''))).split('?')[0][:200]
        violated_directive = str(csp_rep.get('violated-directive', csp_rep.get('violatedDirective', '')))[:100]
        blocked_uri = str(csp_rep.get('blocked-uri', csp_rep.get('blockedURL', ''))).split('?')[0][:200]

        if violated_directive or blocked_uri:
            app.logger.info(
                '[CSP Violation Report] directive=%s blocked=%s document=%s',
                violated_directive, blocked_uri, document_uri
            )

    return jsonify({'status': 'received'}), 200


@app.before_request
def check_session_timeout():
    """Sessions are permanent (365 days). No inactivity timeout — mobile PWA users
    should never be surprised by a sign-out. The cookie expiry handles cleanup."""
    if "user_id" in session:
        # Ensure every session is flagged as permanent so the browser keeps the
        # cookie across restarts (especially important for Android/iOS PWA installs).
        session.permanent = True


# SECRET_KEY must come from the environment in production.
# Fail loudly at startup if it is missing or still set to the known placeholder.
_KNOWN_INSECURE_KEYS = {
    "super-secret-key-change-this",
    "dev-secret-key-change-in-production",
    "changeme",
    "",
}


_secret = os.environ.get("SECRET_KEY", "")


if not _secret or _secret in _KNOWN_INSECURE_KEYS:
    # Allow insecure key only in explicit testing/dev modes
    if os.environ.get("FLASK_ENV") in ("production", None) and not os.environ.get("TESTING"):
        raise RuntimeError(
            "[RunRush] SECRET_KEY is missing or is a known insecure placeholder. "
            "Set a strong SECRET_KEY environment variable before starting the app."
        )
    # Fallback for local dev / test runs
    _secret = _secret or "dev-secret-key-change-in-production"


app.secret_key = _secret


app.config['DEV_LOGIN_ENABLED'] = (
    os.environ.get("FLASK_ENV") == "development" and 
    os.environ.get("DEV_LOGIN_ENABLED", "false").lower() == "true"
)


# Wire up Flask extensions
csrf.init_app(app)


limiter.init_app(app)


@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    # fetch()/XHR callers parse this JSON and refresh their token (e.g. challenges.js).
    # Compare qualities rather than using accept_mimetypes.best: Chrome's navigation
    # header lists "application/signed-exchange;v=b3", which Werkzeug ranks as "best".
    accept = request.accept_mimetypes
    is_page_navigation = (
        accept["text/html"] > accept["application/json"]
        and not request.is_json
        and request.headers.get("X-Requested-With") != "XMLHttpRequest"
        and not request.path.startswith("/api/")
    )
    if not is_page_navigation:
        return jsonify({"error": e.description}), 400

    # A full-page form POST (Log Run, Edit Run, Settings...) carrying a token from an
    # older session. Returning JSON here replaced the whole app with a bare error page
    # that has no navigation — on the installed mobile app the user was stuck on a
    # blank screen. Send them back into the app instead; the reloaded page carries a
    # fresh token, so trying again works.
    flash("Your session was refreshed, so that wasn't saved. Please try again.", "warning")
    back = request.referrer
    if back:
        ref = urlparse(back)
        if ref.netloc == request.host and ref.scheme in ("http", "https"):
            return redirect(back)
    return redirect(url_for("index"))


@app.route("/api/csrf-token", methods=["GET"])
@limiter.limit("120 per minute")
def api_csrf_token():
    """Return a fresh CSRF token for SPAs, PWAs, and long-lived client tabs."""
    from flask_wtf.csrf import generate_csrf
    return jsonify({
        "status": "success",
        "csrf_token": generate_csrf()
    }), 200


bcrypt.init_app(app)


oauth = OAuth(app)


if os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET"):
    oauth.register(
        name='google',
        server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
        client_id=os.environ.get("GOOGLE_CLIENT_ID"),
        client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
        client_kwargs={
            'scope': 'openid email profile'
        }
    )


def require_login():
    return "user_id" in session


def _account_stamp(user):
    """Changes whenever the PIN does, so a session can tell it is out of date."""
    return hmac.new(
        app.secret_key.encode(), f"{user['id']}:{user['pin']}".encode(), hashlib.sha256
    ).hexdigest()[:32]


def sign_in_session(user_id, username):
    """Point this browser's session at an account."""
    session["user_id"] = user_id
    session["username"] = username
    session.pop("account_stamp", None)  # set again on the next request


@app.before_request
def end_stale_sessions():
    """Sign out blocked accounts, and devices signed in before the PIN changed."""
    if "user_id" not in session or request.endpoint in ("static", "serve_sw", "logout"):
        return
    user = get_current_user()
    if not user:
        return  # check_pin_setup clears sessions of deleted accounts
    stamp = [user["id"], _account_stamp(user)]
    saved = session.get("account_stamp") or [None]
    if user["status"] == "blocked" or (saved[0] == user["id"] and saved != stamp):
        session.clear()
    elif saved != stamp:
        session["account_stamp"] = stamp


@app.before_request
def check_pin_setup():
    from flask import request, redirect, url_for, session
    if "user_id" in session:
        allowed_endpoints = [
            'set_pin', 'logout', 'static', 'google_disconnect',
            'google_login', 'google_auth',
            'auth.login', 'auth.register', 'auth.logout',
            # PIN recovery flow (unauthenticated)
            'forgot_pin', 'forgot_pin_methods', 'forgot_pin_send_email',
            'forgot_pin_verify', 'forgot_pin_reset',
            # Duel links open for anyone; accepting still waits for PIN and onboarding
            'duel_invite_page', 'duel_invite_accept',
        ]
        if request.endpoint and request.endpoint not in allowed_endpoints:
            user = get_current_user()
            if not user:
                # The session's user_id no longer exists (account deleted —
                # self-service /delete-account, admin removal, or a stale
                # dev/test session). Every route assumes get_current_user()
                # returns a real row once require_login() is true; routes
                # that skip the `if not user` guard (api/notifications,
                # api/beacon/active, settings/safety, ...) crashed with
                # "'NoneType' object is not subscriptable". Clearing the
                # session here makes require_login() correctly report "not
                # logged in" for the rest of this request, so each route's
                # own existing not-logged-in handling (JSON 401 vs redirect)
                # runs normally instead of 500ing.
                session.clear()
            elif not user['pin']:
                return redirect(url_for('set_pin'))

        # A freshly-registered account (manual or Google) must finish /onboarding
        # before reaching any other page. The flag is set only at the moment of
        # registration, so existing users' sessions are never affected by this.
        onboarding_exempt = allowed_endpoints + ['onboarding', 'register', 'login', 'privacy', 'terms']
        if session.get("pending_onboarding") and request.endpoint not in onboarding_exempt:
            return redirect(url_for('onboarding'))


def is_onboarding_complete(user):
    """Check if the user has completed mandatory onboarding fields."""
    if not user:
        return False
    return bool(user['display_name'] and user['profile_emoji'] and user['experience'] and user['primary_goal'])


def get_current_user():
    """The signed-in user's row, read once per request (a commit clears the copy, see db.py)."""
    if "user_id" not in session:
        return None
    cached = g.get("_rr_current_user")
    if cached is not None and cached[0] == session["user_id"]:
        return cached[1]
    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()
    conn.close()
    g._rr_current_user = (session["user_id"], user)
    return user


def get_user_role(user):
    """
    Returns 'admin', 'moderator', or 'user'.
    Checks ENV variable for Super Admin first.
    """
    if not user:
        return None
    
    # Super Admin Check
    admin_id = os.environ.get("ADMIN_USER_ID")
    if str(user["id"]) == str(admin_id):
        return "admin"
    
    # DB Role Check
    return user["role"] if user["role"] in ["admin", "moderator"] else "user"


def log_activity(user_id, action, details=None):
    try:
        conn = get_db()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO activity_logs (user_id, action, details, timestamp) VALUES (?, ?, ?, ?)",
            (user_id, action, details, now_str)
        )
        conn.commit()
    except Exception:
        pass
    finally:
        if 'conn' in locals():
            conn.close()


app.add_template_filter(format_pace, "pace")


app.add_template_filter(format_duration, "duration")


app.add_template_filter(format_run_pace, "run_pace")


app.add_template_filter(format_run_day, "run_day")


@app.context_processor
def inject_public_address():
    return {"public_base_url": public_base_url(), "public_host": public_host()}


@app.context_processor
def inject_run_privacy_default():
    """Where the Public/Private run switches start: on Private only for private profiles."""
    if not session.get("user_id"):
        return {"run_private_default": 0}
    try:
        return {"run_private_default": default_run_private(get_current_user())}
    except Exception:
        return {"run_private_default": 0}


@app.context_processor
def inject_account_theme():
    """
    The logged-in user's saved theme (or None), for partials/_theme_init.html.
    The account setting beats each device's local copy, so choosing Light in
    Settings changes the app on every device, not just the one you used.
    """
    if "user_id" not in session:
        return {"account_theme": None}
    try:
        row = get_current_user()
        theme = row["theme"] if row and "theme" in row.keys() else None
    except Exception:
        theme = None
    return {"account_theme": theme if theme in ("system", "light", "dark") else None}
