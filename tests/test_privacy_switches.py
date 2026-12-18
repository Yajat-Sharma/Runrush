"""Private profile switch, the Public/Private switch on each run, and the first-run tour."""

from datetime import date

import db
from tests.test_social_feed import login_as, log_run, user_id, latest_run_id, notifications_for


def set_profile_private(client, value):
    r = client.post('/settings/privacy', json={'profile_private': value})
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def run_private_flag(run_id):
    conn = db.get_db()
    row = conn.execute("SELECT is_private FROM runs WHERE id = ?", (run_id,)).fetchone()
    conn.close()
    return row["is_private"]


# --- Task 1: private profile ---

def _toggle_tag(client):
    import re
    html = client.get('/settings').get_data(as_text=True)
    m = re.search(r'<input[^>]*id="privateProfileToggle"[^>]*>', html)
    assert m, 'private profile switch missing from Settings'
    return m.group(0)


def test_settings_privacy_toggle(client):
    login_as(client, 'pp_toggle')
    assert ' checked' not in _toggle_tag(client)
    assert set_profile_private(client, True) == {'success': True, 'profile_private': True}
    assert ' checked' in _toggle_tag(client)
    assert set_profile_private(client, False) == {'success': True, 'profile_private': False}
    assert ' checked' not in _toggle_tag(client)


def test_settings_privacy_requires_login(client):
    assert client.post('/settings/privacy', json={'profile_private': True}).status_code in (302, 401)


def test_private_profile_hides_public_runs_from_feed(client):
    login_as(client, 'pp_star')
    login_as(client, 'pp_fan')
    client.post('/follow/pp_star')
    login_as(client, 'pp_star')
    log_run(client, 5.0, 30, is_private='0')
    set_profile_private(client, True)
    own = [r['username'] for r in client.get('/api/feed').get_json()['runs']]
    assert 'pp_star' in own

    login_as(client, 'pp_fan')
    names = [r['username'] for r in client.get('/api/feed').get_json()['runs']]
    assert 'pp_star' not in names


def test_private_profile_blocks_cheer_and_likers(client):
    login_as(client, 'pp_cheer_star')
    log_run(client, 4.0, 24, is_private='0')
    run_id = latest_run_id('pp_cheer_star')
    set_profile_private(client, True)

    login_as(client, 'pp_cheer_fan')
    assert client.post(f'/api/runs/{run_id}/like').status_code in (403, 404)
    assert client.get(f'/api/runs/{run_id}/likers').status_code == 404


def test_private_profile_no_follower_notification(client):
    login_as(client, 'pp_note_star')
    login_as(client, 'pp_note_fan')
    client.post('/follow/pp_note_star')
    login_as(client, 'pp_note_star')
    set_profile_private(client, True)
    log_run(client, 5.0, 28, is_private='0')

    login_as(client, 'pp_note_fan')
    assert [n for n in notifications_for(client) if n['type'] == 'FRIEND_RUN'] == []


def test_private_profile_public_page(client):
    login_as(client, 'pp_page')
    log_run(client, 6.0, 33, is_private='0')
    set_profile_private(client, True)
    own = client.get('/api/user/pp_page/public-profile').get_json()
    assert own['run_count'] == 1
    assert sum(d['km'] for d in client.get('/api/user/pp_page/heatmap').get_json()['days']) > 0

    login_as(client, 'pp_page_viewer')
    other = client.get('/api/user/pp_page/public-profile').get_json()
    assert other['profile_private'] is True
    assert other['run_count'] == 0 and other['total_distance_km'] == 0
    assert other['badges'] == [] and other['personal_bests'] in ([], {})
    assert sum(d['km'] for d in client.get('/api/user/pp_page/heatmap').get_json()['days']) == 0
    page = client.get('/u/pp_page').get_data(as_text=True)
    assert 'This profile is private' in page and 'id="profile-run-sections" hidden' in page


def test_public_profile_still_shows_numbers(client):
    login_as(client, 'pp_open')
    log_run(client, 6.0, 33, is_private='0')
    login_as(client, 'pp_open_viewer')
    other = client.get('/api/user/pp_open/public-profile').get_json()
    assert other.get('profile_private') is False and other['run_count'] == 1
    page = client.get('/u/pp_open').get_data(as_text=True)
    assert 'id="profile-private-note" hidden' in page and 'id="profile-run-sections" hidden' not in page


def test_works_without_profile_private_column(client, monkeypatch):
    monkeypatch.setattr(db, 'profile_privacy_supported', lambda: False)
    login_as(client, 'pp_nocol')
    log_run(client, 3.0, 18, is_private='0')
    assert client.get('/api/feed').status_code == 200
    assert client.get('/api/user/pp_nocol/public-profile').status_code == 200
    assert db.public_owner_sql('u') == ''
