"""Signing up, in and out, onboarding, and Google sign-in."""

import os
from datetime import date, datetime, timedelta, timezone

from flask import flash, redirect, render_template, request, session, url_for

from core import (
    app, get_current_user, is_onboarding_complete, log_activity, oauth, require_login,
    sign_in_session,
)
from db import get_db, IntegrityError
from extensions import bcrypt, limiter
from routes.duel_invites import _remember_duel_invite
from routes.settings import _check_body_metrics
from utils.validators import finite_number, validate_username, ValidationError


# Temporary announcement banner — auto-expires server-side after this date.
# Remove this constant (and the template logic) once the date has passed.
ANNOUNCEMENT_EXPIRES = date(2026, 9, 20)


@app.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per hour")
def register():
    _remember_duel_invite()
    if request.method == "POST":
        username = request.form["username"].strip()
        pin = request.form["pin"].strip()

        if not username or not pin:
            return render_template("register.html", error="Username and PIN are required.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)

        if len(pin) < 4 or not pin.isdigit():
            return render_template("register.html", error="Use a 4+ digit numeric PIN.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)

        try:
            username = validate_username(username)
        except ValidationError as err:
            return render_template("register.html", error=str(err), show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)

        hashed_pin = bcrypt.generate_password_hash(pin)
        conn = get_db()
        if conn.execute("SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone():
            conn.close()
            return render_template("register.html", error="Username already taken.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)
        try:
            conn.execute(
                "INSERT INTO users (username, pin) VALUES (?, ?)",
                (username, hashed_pin)
            )
            conn.commit()
        except IntegrityError:
            conn.close()
            return render_template("register.html", error="Username already taken.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)
        user = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()

        session.pop("guest", None)
        sign_in_session(user["id"], username)
        session["pending_onboarding"] = True
        return redirect(url_for("onboarding"))

    return render_template("register.html", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)


@app.route("/onboarding", methods=["GET", "POST"])
def onboarding():
    if not require_login():
        return redirect(url_for("login"))

    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    if request.method == "GET":
        if is_onboarding_complete(user):
            return redirect(url_for("index"))

        return render_template(
            "onboarding.html",
            username=user["username"],
            profile_emoji=user["profile_emoji"] if "profile_emoji" in user.keys() else "🏃🏻"
        )

    # POST: save onboarding data
    display_name = request.form.get("display_name", "").strip()
    profile_emoji = request.form.get("profile_emoji", "").strip()
    
    # Enforce mandatory fields
    if not display_name or not profile_emoji:
        return render_template(
            "onboarding.html",
            username=user["username"],
            error="Display Name and Profile Icon are required."
        )

    allowed_emojis = ["🏃🏻", "🏃🏻‍♀️", "🏃🏻‍♂️", "👟", "🥇", "🏅", "🎽", "💪", "🔥", "⚡", "🚀", "🤖", "🦾", "🐺", "🦅", "🐉", "🏃🏻♀️", "🏃🏻♂️"]
    if profile_emoji not in allowed_emojis:
        return render_template(
            "onboarding.html",
            username=user["username"],
            error="Invalid Profile Icon selected."
        )

    weight_raw = request.form.get("weight", "").strip()
    height_raw = request.form.get("height", "").strip()
    weekly_goal_raw = request.form.get("weekly_goal", "").strip()
    experience = request.form.get("experience", "").strip() or None
    primary_goal = request.form.get("primary_goal", "").strip() or None
    frequency = request.form.get("frequency", "").strip() or None

    # Optional at onboarding: unrealistic values are dropped rather than saved
    height, weight, metrics_error = _check_body_metrics(height_raw, weight_raw)
    if metrics_error:
        height, weight = None, None

    try:
        weekly_goal = finite_number(weekly_goal_raw) if weekly_goal_raw else None
    except ValidationError:
        weekly_goal = None

    conn = get_db()
    
    # Check if user already has a weekly goal in user_weekly_goals
    existing_wg = conn.execute("SELECT goal_km FROM user_weekly_goals WHERE user_id = ?", (user['id'],)).fetchone()
    
    # If user provided a new weekly goal, upsert it.
    if weekly_goal is not None:
        now = datetime.now(timezone.utc).isoformat()
        if existing_wg:
            conn.execute("UPDATE user_weekly_goals SET goal_km = ?, updated_at = ? WHERE user_id = ?", 
                         (weekly_goal, now, user["id"]))
        else:
            conn.execute("INSERT INTO user_weekly_goals (user_id, goal_km, created_at, updated_at) VALUES (?, ?, ?, ?)", 
                         (user["id"], weekly_goal, now, now))
    else:
        # If they skipped it during onboarding, let's keep existing if available.
        if existing_wg:
            weekly_goal = existing_wg["goal_km"]

    conn.execute("""
        UPDATE users
        SET display_name = ?, profile_emoji = ?, weight = ?, height = ?, experience = ?, primary_goal = ?, frequency = ?
        WHERE id = ?
    """, (display_name, profile_emoji, weight, height, experience, primary_goal, frequency, user["id"]))
    
    conn.commit()
    conn.close()

    session.pop("pending_onboarding", None)
    return redirect(url_for("index", tour="1"))


@app.route("/dev-login", methods=["POST"])
def dev_login():
    if not app.config.get('DEV_LOGIN_ENABLED'):
        return render_template("login.html", error="Dev login is disabled.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES), 403
    
    conn = get_db()
    # Find the developer account "Yajat" or ADMIN_USER_ID fallback
    dev_username = "Yajat"
    user = conn.execute("SELECT * FROM users WHERE username = ?", (dev_username,)).fetchone()
    
    if not user:
        # Fallback to ADMIN_USER_ID if present
        admin_id = os.environ.get("ADMIN_USER_ID")
        if admin_id:
            user = conn.execute("SELECT * FROM users WHERE id = ?", (admin_id,)).fetchone()
    
    conn.close()

    if not user:
        return render_template("login.html", error="Dev account not found in database.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)
    
    session.permanent = True
    sign_in_session(user["id"], user["username"])
    session["just_logged_in"] = True
    
    if user["status"] == "blocked":
        session.clear()
        return render_template("login.html", error="Account is blocked.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)
        
    return redirect(url_for("admin_dashboard"))


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("20 per hour")
def login():
    _remember_duel_invite()
    if request.method == "POST":
        username = request.form["username"].strip()
        pin = request.form["pin"].strip()

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if user:
            # Check if locked
            if user["locked_until"]:
                try:
                    locked_until = datetime.strptime(user["locked_until"], "%Y-%m-%d %H:%M:%S")
                    if datetime.now() < locked_until:
                        conn.close()
                        time_left = max(1, (locked_until - datetime.now()).seconds // 60)
                        return render_template("login.html", error=f"Account locked. Try again in {time_left} minutes.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)
                    else:
                        # Lock expired, reset attempts
                        conn.execute("UPDATE users SET failed_login_attempts = 0, locked_until = NULL WHERE id = ?", (user["id"],))
                        conn.commit()
                except ValueError:
                    pass

        # Verify PIN using bcrypt. All PINs have been migrated to bcrypt hashes
        # via `flask migrate-pins` — plaintext fallback has been removed.
        # A user who registered via Google and hasn't finished `set_pin` yet
        # has pin == "" (not a bcrypt hash) — bcrypt.check_password_hash raises
        # ValueError("Invalid salt") on that, so guard it the same way
        # change_pin() already does, instead of letting it 500.
        if user:
            stored_pin = user["pin"] or ""
            pin_ok = stored_pin.startswith("$2") and bcrypt.check_password_hash(stored_pin, pin)
        else:
            pin_ok = False

        if not user or not pin_ok:
            if user:
                # Atomically increment failed attempts to prevent race conditions
                conn.execute("UPDATE users SET failed_login_attempts = COALESCE(failed_login_attempts, 0) + 1 WHERE id = ?", (user["id"],))
                conn.commit()
                # Fetch updated attempts
                updated_user = conn.execute("SELECT failed_login_attempts FROM users WHERE id = ?", (user["id"],)).fetchone()
                attempts = updated_user["failed_login_attempts"]
                
                if attempts >= app.config.get("MAX_LOGIN_ATTEMPTS", 5):
                    lock_time = datetime.now() + timedelta(seconds=app.config.get("LOGIN_ATTEMPT_WINDOW", 300))
                    conn.execute("UPDATE users SET locked_until = ? WHERE id = ?", (lock_time.strftime("%Y-%m-%d %H:%M:%S"), user["id"]))
                    conn.commit()
                    conn.close()
                    return render_template("login.html", error="Too many failed attempts. Account locked for 5 minutes.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)
            conn.close()
            return render_template("login.html", error="Invalid username or PIN.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)
            
        # Reset on successful login
        conn.execute("UPDATE users SET failed_login_attempts = 0, locked_until = NULL WHERE id = ?", (user["id"],))
        conn.commit()
        conn.close()

        session.pop("guest", None)
        session.permanent = True
        sign_in_session(user["id"], user["username"])
        session["just_logged_in"] = True

        # Check if blocked
        if user["status"] == "blocked":
            session.clear()
            return render_template("login.html", error="Your account has been blocked.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)

        # Update last_login
        try:
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn = get_db()
            conn.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_str, user["id"]))
            conn.commit()
            conn.close()
            
            log_activity(user["id"], "LOGIN", "User logged in")
        except Exception:
            pass # Non-critical if fails

        # An existing account that never finished onboarding (e.g. abandoned
        # it after registering) must still finish it before using the app.
        # Deliberately not is_onboarding_complete() here: that also requires
        # experience/primary_goal, which the onboarding form itself treats
        # as optional, so using it would re-prompt an already-onboarded user
        # forever. display_name + profile_emoji is exactly what the
        # onboarding POST enforces before it clears this same gate.
        # Setting the session flag (not just a one-time redirect) means the
        # gate holds even if the user navigates straight to another URL
        # instead of following this redirect.
        if not (user["display_name"] and user["profile_emoji"]):
            session["pending_onboarding"] = True
            return redirect(url_for("onboarding"))

        return redirect(url_for("index"))

    if request.args.get("prompt") == "log_run":
        flash("Sign in to log your run.", "info")
    return render_template("login.html", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)


@app.route("/auth/google/login")
def google_login():
    if not os.environ.get("GOOGLE_CLIENT_ID"):
        flash("Google Login is not configured on this server.", "danger")
        return redirect(url_for("login"))
    
    redirect_uri = url_for('google_auth', _external=True)
    session['linking'] = request.args.get('link') == 'true'
    session['intent'] = request.args.get('intent', 'login')
    if session['linking']:
        session['oauth_redirect_to'] = request.referrer
    return oauth.google.authorize_redirect(redirect_uri)


@app.route("/auth/google/callback")
@limiter.limit("20 per hour")
def google_auth():
    if not os.environ.get("GOOGLE_CLIENT_ID"):
        flash("Google Login is not configured.", "danger")
        return redirect(url_for("login"))
        
    try:
        token = oauth.google.authorize_access_token()
        userinfo = token.get('userinfo')
        if not userinfo:
            userinfo = oauth.google.userinfo()
    except Exception as e:
        app.logger.warning("Google sign-in failed: %s", type(e).__name__)
        flash("Google sign-in didn't work. Please try again.", "danger")
        return redirect(url_for("login"))
        
    google_id = userinfo.get('sub')
    email = userinfo.get('email')
    intent = session.pop('intent', 'login')
    
    if not google_id or not email:
        flash("Incomplete information received from Google.", "danger")
        return redirect(url_for("login"))
        
    conn = get_db()
    
    # 1. Check if google_id already exists
    user = conn.execute("SELECT * FROM users WHERE google_id = ?", (google_id,)).fetchone()
    
    if user:
        # ---- GOOGLE RECOVERY FLOW: must check BEFORE any login logic ----
        # intent is consumed from session (server-side) to prevent tampering
        if intent == 'recover':
            recovery_uid = session.get('recovery_user_id')
            session.pop('recovery_user_id', None)  # consume
            if not recovery_uid or user['id'] != recovery_uid:
                # Wrong Google account or stale session
                conn.close()
                flash("Recovery failed. The Google account you used does not match the account's linked Google identity.", "danger")
                return redirect(url_for('forgot_pin'))
            # Valid — grant access to reset
            conn.close()
            session['recovery_verified']    = True
            session['recovery_user_id']     = recovery_uid
            session['recovery_method']      = 'google'
            session['recovery_expires_at']  = (
                datetime.now(timezone.utc) + timedelta(minutes=15)
            ).strftime("%Y-%m-%d %H:%M:%S")
            return redirect(url_for('forgot_pin_reset'))

        if session.get('linking'):
            if user['id'] != session.get('user_id'):
                flash("This Google account is already linked to another user.", "danger")
                conn.close()
                return redirect(session.pop('oauth_redirect_to', url_for("settings")))
            else:
                flash("This Google account is already linked to your account.", "info")
                conn.close()
                return redirect(session.pop('oauth_redirect_to', url_for("settings")))
        
        # Log them in
        session.permanent = True
        sign_in_session(user["id"], user["username"])
        session["just_logged_in"] = True
        if user["status"] == "blocked":
            session.clear()
            conn.close()
            return render_template("login.html", error="Your account has been blocked.", show_db_notice=date.today() < ANNOUNCEMENT_EXPIRES)
        
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE users SET last_login = ?, "
            "email = COALESCE(NULLIF(email, ''), ?), "
            "google_email = ? "
            "WHERE id = ?",
            (now_str, email, email, user["id"])
        )
        conn.commit()
        conn.close()
        log_activity(user["id"], "LOGIN", "User logged in via Google")
        
        if not user['pin']:
            return redirect(url_for('set_pin'))
            
        if not is_onboarding_complete(user):
            return redirect(url_for("onboarding"))
            
        return redirect(url_for("index"))
        
    # 2. Check if we are linking to a current session
    if session.get('linking') and session.get('user_id'):
        user_id = session['user_id']
        conn.execute(
            "UPDATE users SET google_id = ?, google_email = ?, "
            "email = COALESCE(NULLIF(email, ''), ?) "
            "WHERE id = ?",
            (google_id, email, email, user_id)
        )
        conn.commit()
        conn.close()
        session.pop('linking', None)
        flash("Google account successfully linked!", "success")
        log_activity(user_id, "LINK_GOOGLE", "Linked Google account")
        return redirect(session.pop('oauth_redirect_to', url_for("settings")))
        
    # 3. Check for email collision with existing account
    existing_email_user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if existing_email_user:
        conn.close()
        flash("An account already exists with this email. Please log in with your existing username and PIN, then link your Google account from your Profile.", "warning")
        return redirect(url_for("login"))
        
    # 4. Handle based on intent
    if intent == 'login':
        conn.close()
        flash("No RunRush account found for this Google account. Please create an account first.", "warning")
        return redirect(url_for("login"))

    # Brand new registration (intent == 'register')
    base_username = email.split('@')[0]
    username = base_username
    counter = 2
    while conn.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone():
        username = f"{base_username}{counter}"
        counter += 1
        
    try:
        conn.execute(
            "INSERT INTO users (username, pin, email, google_id, google_email, email_monthly_summary, email_weekly_summary) "
            "VALUES (?, ?, ?, ?, ?, 1, 1)",
            (username, "", email, google_id, email)
        )
        conn.commit()
        new_user = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        
        session.permanent = True
        sign_in_session(new_user["id"], username)
        session["just_logged_in"] = True
        session["pending_onboarding"] = True
        log_activity(new_user["id"], "REGISTER", "User registered via Google")
        conn.close()

        return redirect(url_for("set_pin"))
        
    except IntegrityError:
        conn.close()
        flash("Error creating account.", "danger")
        return redirect(url_for("login"))


@app.route("/auth/google/disconnect", methods=["POST"])
def google_disconnect():
    if not require_login():
        return redirect(url_for("login"))
        
    user = get_current_user()
    if not user:
        return redirect(url_for("login"))
        
    if not user['pin']:
        flash("You cannot disconnect your Google account because you don't have a backup PIN set. Please change your PIN first.", "danger")
        return redirect(request.referrer or url_for("settings"))
        
    conn = get_db()
    conn.execute("UPDATE users SET google_id = NULL, google_email = NULL WHERE id = ?", (user['id'],))
    conn.commit()
    conn.close()
    
    log_activity(user['id'], "UNLINK_GOOGLE", "Disconnected Google account")
    flash("Google account disconnected.", "success")
    return redirect(request.referrer or url_for("settings"))


@app.route("/auth/set-pin", methods=["GET", "POST"])
def set_pin():
    if not require_login():
        return redirect(url_for("login"))
        
    user = get_current_user()
    if user['pin']:
        return redirect(url_for("index"))
        
    if request.method == "POST":
        pin = request.form.get("pin", "").strip()
        if len(pin) < 4 or not pin.isdigit():
            return render_template("set_pin.html", error="Use a 4+ digit numeric PIN.", username=user['username'])
            
        hashed_pin = bcrypt.generate_password_hash(pin)
        conn = get_db()
        conn.execute("UPDATE users SET pin = ? WHERE id = ?", (hashed_pin, user['id']))
        conn.commit()
        conn.close()
        
        session.pop("account_stamp", None)
        flash("PIN successfully set! Welcome to RunRush.", "success")
        if not is_onboarding_complete(user):
            return redirect(url_for("onboarding"))
        return redirect(url_for("index"))
        
    return render_template("set_pin.html", username=user['username'])


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))
