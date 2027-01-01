"""Sessions, sign-up, run limits, opt-outs and what other people can see."""

import os
import re
from datetime import date, datetime, timedelta, timezone

import pytest

import app as app_module
from db import get_db


def sign_up(client, username, pin='1234', display_name=None):
    client.get('/logout')
    client.post('/register', data={'username': username, 'pin': pin})
    client.post('/onboarding', data={'display_name': display_name or username, 'profile_emoji': '🏃🏻'})


def sign_in(client, username, pin='1234'):
    client.get('/logout')
    return client.post('/login', data={'username': username, 'pin': pin})


def rows(sql, params=()):
    return get_db().execute(sql, params).fetchall()


def execute(sql, params=()):
    conn = get_db()
    conn.execute(sql, params)
    conn.commit()


# ---------- Runner-written text on the admin page ----------

def test_admin_notifications_page_escapes_every_value(admin_client):
    admin_client.post('/onboarding', data={'display_name': 'Admin', 'profile_emoji': '🏃🏻'})
    page = admin_client.get('/admin/notifications').get_data(as_text=True)
    table = page[page.index('data.notifications.forEach'):]
    for field in ('n.title', 'n.message', 'n.type', 'n.audience_type', 'n.creator_username'):
        assert '${' + field + '}' not in table
        assert '${escapeHtml(' + field + ')}' in table


def test_emails_escape_the_runners_name(client, monkeypatch):
    sent = []
    from services import pin_recovery_service as recovery
    monkeypatch.setattr(recovery, '_send_via_resend', lambda to, subject, html: sent.append(html) or True)
    sign_up(client, 'mailer')
    uid = rows("SELECT id FROM users")[0]['id']
    recovery.generate_and_send_recovery_code(uid, 'a@example.com', '<a href="x">win</a>')
    recovery.generate_and_send_verification_email(uid, 'a@example.com', '<a href="x">win</a>')
    assert len(sent) == 2
    assert all('<a href="x">' not in html and '&lt;a href' in html for html in sent)


# ---------- Usernames ----------

@pytest.mark.parametrize('name', ['<img src=x>', 'a/b', 'ab', 'x' * 31, 'two words'])
def test_sign_up_rejects_unsafe_usernames(client, name):
    client.post('/register', data={'username': name, 'pin': '1234'})
    assert rows("SELECT COUNT(*) AS n FROM users")[0]['n'] == 0


def test_usernames_are_unique_whatever_the_letter_case(client):
    sign_up(client, 'Victim')
    client.get('/logout')
    page = client.post('/register', data={'username': 'victim', 'pin': '1234'}).get_data(as_text=True)
    assert 'already taken' in page
    assert rows("SELECT COUNT(*) AS n FROM users")[0]['n'] == 1


def test_body_metrics_stay_private_from_a_lookalike_username(client):
    sign_up(client, 'Victim')
    execute("UPDATE users SET weight = 61.5, height = 171")
    # Accounts like this can exist from before sign-up compared letter case
    sign_up(client, 'temp_name')
    execute("UPDATE users SET username = 'victim' WHERE username = 'temp_name'")
    sign_in(client, 'victim')
    own = client.get('/u/victim').get_data(as_text=True)
    theirs = client.get('/u/Victim').get_data(as_text=True)
    assert '61.5' not in own and '61.5' not in theirs
    assert client.get('/api/user/victim/public-profile').json['is_own_profile'] is True
    assert client.get('/api/user/Victim/public-profile').json['is_own_profile'] is False


# ---------- Sessions ----------

def test_blocking_signs_the_person_out_everywhere(client):
    sign_up(client, 'blockme')
    assert client.get('/api/runs').status_code == 200
    execute("UPDATE users SET status = 'blocked'")
    assert client.get('/api/runs').status_code == 401
    client.post('/add', data={'distance': '5', 'time': '30'})
    assert rows("SELECT COUNT(*) AS n FROM runs")[0]['n'] == 0


def test_changing_the_pin_signs_out_other_devices_only(app):
    here, elsewhere = app.test_client(), app.test_client()
    sign_up(here, 'mover')
    sign_in(elsewhere, 'mover')
    assert elsewhere.get('/api/runs').status_code == 200
    here.post('/settings/change-pin', data={'current_pin': '1234', 'new_pin': '5678', 'confirm_pin': '5678'})
    assert here.get('/api/runs').status_code == 200
    assert elsewhere.get('/api/runs').status_code == 401


def test_signing_in_over_another_account_keeps_the_new_session(client):
    sign_up(client, 'first_one')
    client.get('/api/runs')
    sign_up(client, 'second_one')
    sign_in(client, 'first_one')
    client.get('/api/runs')
    client.post('/login', data={'username': 'second_one', 'pin': '1234'})  # no logout in between
    assert client.get('/api/runs').status_code == 200


def test_forgot_pin_reset_works_and_signs_out_old_devices(app):
    browser, old_device = app.test_client(), app.test_client()
    sign_up(old_device, 'forgetful')
    old_device.get('/api/runs')
    uid = rows("SELECT id FROM users")[0]['id']

    def recovery_session(minutes):
        with browser.session_transaction() as s:
            s['recovery_user_id'] = uid
            s['recovery_verified'] = True
            s['recovery_expires_at'] = (
                datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M:%S')

    recovery_session(-1)
    assert browser.get('/forgot-pin/reset').status_code == 302
    recovery_session(10)
    assert browser.get('/forgot-pin/reset').status_code == 200
    browser.post('/forgot-pin/reset', data={'new_pin': '9876', 'confirm_pin': '9876'})
    assert sign_in(browser, 'forgetful', '9876').headers['Location'].endswith('/dashboard')
    assert old_device.get('/api/runs').status_code == 401


# ---------- Run limits ----------

def _saves(client):
    today = date.today().isoformat()
    return {
        '/add': lambda d, t, day=today: client.post('/add', data={'distance': d, 'time': t, 'date': day}),
        '/api/sync-run': lambda d, t, day=today: client.post(
            '/api/sync-run', json={'tempId': 'x', 'date': day, 'distance': d, 'time': t}),
        '/api/confirm-import': lambda d, t, day=today: client.post(
            '/api/confirm-import', json={'runs': [{'date': day, 'distance': d, 'time': t}]}),
        '/api/confirm-screenshot-import': lambda d, t, day=today: client.post(
            '/api/confirm-screenshot-import', json={'date': day, 'distance_km': d, 'time_min': t}),
        '/api/voice-quick-log': lambda d, t, day=today: client.post(
            '/api/voice-quick-log', json={'distance': d, 'time_minutes': t}),
    }


@pytest.mark.parametrize('path', ['/add', '/api/sync-run', '/api/confirm-import',
                                  '/api/confirm-screenshot-import', '/api/voice-quick-log'])
@pytest.mark.parametrize('distance,minutes', [('nan', '30'), ('5', 'nan'), ('inf', '30'), ('5', 'inf'),
                                              ('1001', '6000'), ('100', '1'), ('1', '100'), ('-5', '30')])
def test_every_way_to_save_a_run_refuses_impossible_numbers(client, path, distance, minutes):
    sign_up(client, 'limits')
    resp = _saves(client)[path](distance, minutes)
    assert resp.status_code in (302, 400)
    assert rows("SELECT COUNT(*) AS n FROM runs")[0]['n'] == 0


@pytest.mark.parametrize('path', ['/add', '/api/sync-run', '/api/confirm-import', '/api/confirm-screenshot-import'])
@pytest.mark.parametrize('day', ['<img src=x>', '2999-01-01'])
def test_every_way_to_save_a_run_refuses_impossible_dates(client, path, day):
    sign_up(client, 'limits')
    assert _saves(client)[path]('5', '30', day).status_code in (302, 400)
    assert rows("SELECT COUNT(*) AS n FROM runs")[0]['n'] == 0


@pytest.mark.parametrize('change', [{'distance': 'nan'}, {'distance': '900'}, {'time': 'inf'},
                                    {'date': 'not-a-date'}, {'date': '2999-01-01'}])
def test_editing_a_run_keeps_the_same_limits(client, change):
    sign_up(client, 'editor')
    today = date.today().isoformat()
    client.post('/add', data={'distance': '5', 'time': '30', 'date': today})
    run = rows("SELECT id, distance_km, time_min, date FROM runs")[0]
    client.post(f"/edit/{run['id']}", data={'distance': '6', 'time': '36', 'date': today, **change})
    assert tuple(rows("SELECT id, distance_km, time_min, date FROM runs")[0]) == tuple(run)


def test_one_bad_row_stops_the_whole_import(client):
    sign_up(client, 'importer')
    good = {'date': date.today().isoformat(), 'distance': 5, 'time': 30}
    assert client.post('/api/confirm-import', json={'runs': [good, {**good, 'distance': 99999}]}).status_code == 400
    assert rows("SELECT COUNT(*) AS n FROM runs")[0]['n'] == 0


def test_only_real_coordinates_verify_a_run(client):
    sign_up(client, 'gps')
    client.post('/add', data={'distance': '5', 'time': '30', 'route_json': '[1, 2]'})
    assert rows("SELECT verification_status AS v FROM runs")[0]['v'] == 'unverified'
    run_id = rows("SELECT id FROM runs")[0]['id']
    assert client.post(f'/api/run/{run_id}/route', json={'route': ['x', 'y']}).status_code == 400


# ---------- Email opt-outs ----------

def test_restart_keeps_email_opt_outs(client, monkeypatch):
    sign_up(client, 'quiet')
    execute("UPDATE users SET google_id = 'g', google_email = 'q@example.com', "
            "email_weekly_summary = 0, email_monthly_summary = 0")
    monkeypatch.delenv('TESTING')
    app_module._apply_startup_schema_updates()
    user = rows("SELECT email_weekly_summary AS w, email_monthly_summary AS m FROM users")[0]
    assert (user['w'], user['m']) == (0, 0)


def test_google_sign_in_keeps_email_opt_outs(client, monkeypatch):
    sign_up(client, 'quiet')
    execute("UPDATE users SET google_id = 'g', email_weekly_summary = 0, email_monthly_summary = 0")
    client.get('/logout')
    monkeypatch.setattr(app_module.oauth.google, 'authorize_access_token',
                        lambda: {'userinfo': {'sub': 'g', 'email': 'q@example.com'}})
    client.get('/auth/google/callback')
    user = rows("SELECT email_weekly_summary AS w, email_monthly_summary AS m, google_email FROM users")[0]
    assert (user['w'], user['m'], user['google_email']) == (0, 0, 'q@example.com')


# ---------- Private runs on a public profile ----------

def test_private_runs_give_no_details_to_other_people(client):
    sign_up(client, 'mixed')
    today, yesterday = date.today(), date.today() - timedelta(days=1)
    client.post('/add', data={'distance': '12', 'time': '70', 'date': today.isoformat(),
                              'privacy_submitted': '1', 'is_private': '1'})
    client.post('/add', data={'distance': '5', 'time': '30', 'date': yesterday.isoformat(), 'privacy_submitted': '1'})

    def profile():
        data = client.get('/api/user/mixed/public-profile').json
        days = {d['date']: d['km'] for d in client.get('/api/user/mixed/heatmap').json['days'] if d['km']}
        return data, days

    own, own_days = profile()
    assert own['longest_run_km'] == 12 and len(own_days) == 2
    client.get('/logout')
    theirs, their_days = profile()
    assert theirs['longest_run_km'] == 5
    assert theirs['personal_bests']['longest_distance']['distance_km'] == 5
    assert their_days == {yesterday.isoformat(): 5}
    # Totals match the leaderboard, which counts every run
    assert theirs['run_count'] == 2 and theirs['total_distance_km'] == 17


# ---------- Safety links ----------

def _beacon(client):
    token = client.post('/api/beacon/create', json={
        'emergency_name': 'Mum', 'emergency_phone': '+911234'}).json['beacon']['token']
    client.post(f'/api/beacon/{token}/ping', json={'lat': 12.34, 'lng': 56.78})
    return token


def _assert_nothing_personal(client, token):
    b = client.get(f'/api/beacon/{token}/status').json['beacon']
    assert b['trail'] == [] and b['current_lat'] is None and b['current_lng'] is None
    assert b['emergency_phone'] == '' and b['emergency_name'] == ''
    page = client.get(f'/live/{token}').get_data(as_text=True)
    assert '+911234' not in page and '56.78' not in page


def test_cancelled_safety_link_shows_nothing_personal(client):
    sign_up(client, 'walker')
    token = _beacon(client)
    assert client.get(f'/api/beacon/{token}/status').json['beacon']['trail'] == [[12.34, 56.78]]
    client.post(f'/api/beacon/{token}/cancel')
    _assert_nothing_personal(client, token)


def test_finished_safety_link_is_cleared_once_it_expires(client):
    sign_up(client, 'walker')
    token = _beacon(client)
    client.post(f'/api/beacon/{token}/finish', json={})
    assert client.get(f'/api/beacon/{token}/status').json['beacon']['trail']
    execute("UPDATE safety_beacons SET expires_at = '2020-01-01 00:00:00'")
    _assert_nothing_personal(client, token)
    assert client.get(f'/api/beacon/{token}/status').json['beacon']['status'] == 'finished'


# ---------- Push addresses ----------

KEYS = {'p256dh': 'a' * 40, 'auth': 'b' * 20}


@pytest.mark.parametrize('endpoint', [
    'http://localhost:5432/x', 'https://169.254.169.254/latest', 'https://10.0.0.5/x',
    'https://fcm.googleapis.com.evil.example/x', 'https://fcm.googleapis.com@10.0.0.5/x',
    'https://fcm.googleapis.com:8443/x', 'http://fcm.googleapis.com/x', 'https://[bad',
])
def test_push_refuses_addresses_that_are_not_push_services(client, endpoint):
    sign_up(client, 'pusher')
    assert client.post('/api/push/subscribe', json={'endpoint': endpoint, 'keys': KEYS}).status_code == 400


@pytest.mark.parametrize('endpoint', [
    'https://fcm.googleapis.com/fcm/send/abc', 'https://updates.push.services.mozilla.com/wpush/v2/abc',
    'https://web.push.apple.com/abc', 'https://wns2-par02p.notify.windows.com/w/?token=abc',
])
def test_push_accepts_browser_push_services(client, endpoint):
    sign_up(client, 'pusher')
    assert client.post('/api/push/subscribe', json={'endpoint': endpoint, 'keys': KEYS}).status_code == 201


def test_push_never_sends_to_an_address_saved_before_the_check(monkeypatch):
    from services import push_service
    monkeypatch.setenv('VAPID_PRIVATE_KEY', 'k')
    monkeypatch.setenv('VAPID_SUBJECT', 'mailto:a@example.com')
    with pytest.raises(ValueError):
        push_service.send_push({'endpoint': 'https://10.0.0.5/x', 'keys': KEYS}, {})


# ---------- Bad input gets an answer, not a crash ----------

def test_bad_input_is_a_400(client, app):
    sign_up(client, 'typo')
    app.config['PROPAGATE_EXCEPTIONS'] = False
    try:
        assert client.get('/api/notifications?limit=abc').status_code == 200
        for path, body in [
            ('/api/goals', {'target_distance_km': 'x', 'target_date': '2030-01-01'}),
            ('/api/goals', {'target_distance_km': 'nan', 'target_date': '2030-01-01'}),
            ('/api/goals', {'target_distance_km': 5, 'target_date': 'soon'}),
            ('/api/goals/1/extend', []),
            ('/api/goals/1/extend', {'new_date': 'soon'}),
            ('/api/monthly-goals', {'year': 2026, 'month': 1, 'target_km': 'x'}),
            ('/api/monthly-goals', {'year': 2026, 'month': 1, 'target_km': 'nan'}),
            ('/api/weekly-goal', {'goal_km': 'nan'}),
        ]:
            assert client.post(path, json=body).status_code == 400, (path, body)
        assert client.post('/api/profile/details', json={'bio': None, 'next_race': None}).status_code == 200
        monkey = 'services.friendly_challenge_service.get_friendly_challenge_medal'
        from unittest.mock import patch
        with patch(monkey, side_effect=RuntimeError('x')):
            assert client.get('/api/badges').status_code == 200
            assert client.get('/api/user/typo/public-profile').status_code == 200
    finally:
        app.config['PROPAGATE_EXCEPTIONS'] = None


def test_server_errors_do_not_describe_the_database(client):
    sign_up(client, 'curious')
    from unittest.mock import patch
    with patch('services.run_service.calc_stats', side_effect=RuntimeError('relation "runs" secret detail')):
        resp = client.post('/api/sync-run', json={
            'tempId': 'x', 'date': date.today().isoformat(), 'distance': 5, 'time': 30})
    assert resp.status_code == 500
    assert not re.search('secret detail|relation', resp.get_data(as_text=True))
