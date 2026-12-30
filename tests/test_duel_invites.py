"""Duel invite links: a runner shares a link, a friend signs up (or in) and lands in the duel."""

import re
from datetime import datetime, timedelta, timezone

import db
from services import duel_invite_service as dis
from services.friendly_challenge_service import create_challenge, accept_challenge
from tests.test_social_feed import login_as, user_id, notifications_for

INVITER = 'inv_aarav'


def make_link(client, inviter=INVITER, **body):
    login_as(client, inviter)
    r = client.post('/api/duel-invites', json={'challenge_type': 'DISTANCE', 'days': 7, 'timezone': 'Asia/Kolkata', **body})
    assert r.status_code == 201, r.get_data(as_text=True)
    return r.get_json()['invite']


def rows(sql, args=()):
    conn = db.get_db()
    out = [dict(r) for r in conn.execute(sql, args).fetchall()]
    conn.close()
    return out


def execute(sql, args=()):
    conn = db.get_db()
    conn.execute(sql, args)
    conn.commit()
    conn.close()


def sign_up(client, username, token):
    """A brand-new friend: opens the link, signs up from it, finishes onboarding."""
    client.get('/logout')
    assert client.get(f'/register?duel={token}').status_code == 200
    client.post('/register', data={'username': username, 'pin': '1234'})
    r = client.post('/onboarding', data={'display_name': username, 'profile_emoji': '🏃🏻'})
    assert r.status_code == 302
    return client.get(r.headers['Location'])


# --- Making a link ---

def test_create_link_requires_login(client):
    assert client.post('/api/duel-invites', json={}).status_code == 401
    assert client.get('/api/duel-invites').status_code == 401


def test_create_link_returns_whatsapp_share(client):
    inv = make_link(client)
    assert inv['url'].endswith('/duel/' + inv['token']) and inv['url'].startswith('http')
    assert inv['whatsapp_url'].startswith('https://wa.me/?text=')
    assert inv['url'] in inv['text'] and '7-day' in inv['text']
    assert [i['token'] for i in client.get('/api/duel-invites').get_json()['invites']] == [inv['token']]


def test_create_link_rejects_bad_options(client):
    login_as(client, INVITER)
    for body in ({'challenge_type': 'NOPE'}, {'days': 0}, {'days': 400}, {'days': 'x'}, {'timezone': 'Mars/Base'}):
        r = client.post('/api/duel-invites', json={'challenge_type': 'DISTANCE', 'days': 7, **body})
        assert r.status_code == 400, body


def test_open_links_are_capped(client):
    make_link(client)
    for _ in range(dis.MAX_OPEN_INVITES - 1):
        assert client.post('/api/duel-invites', json={}).status_code == 201
    r = client.post('/api/duel-invites', json={})
    assert r.status_code == 400 and 'open' in r.get_json()['error'].lower()


# --- Opening it ---

def test_link_page_is_public_and_has_a_preview(client):
    inv = make_link(client)
    client.get('/logout')
    r = client.get('/duel/' + inv['token'])
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert INVITER in html and f'/register?duel={inv["token"]}' in html and f'/login?duel={inv["token"]}' in html
    assert re.search(r'og:title" content="[^"]*' + INVITER, html)
    assert 'noindex' in html


def test_unknown_link_is_a_friendly_404(client):
    r = client.get('/duel/not-a-real-token')
    assert r.status_code == 404 and '/register' in r.get_data(as_text=True)


def test_own_link_cannot_be_accepted(client):
    inv = make_link(client)
    html = client.get('/duel/' + inv['token']).get_data(as_text=True)
    assert 'Accept the duel' not in html
    client.post(f'/duel/{inv["token"]}/accept', follow_redirects=True)
    assert rows("SELECT id FROM friendly_challenges") == []


# --- Accepting it ---

def test_new_friend_signs_up_and_lands_in_the_duel(client):
    inv = make_link(client)
    r = sign_up(client, 'inv_meera', inv['token'])

    duel = rows("SELECT * FROM friendly_challenges")
    assert len(duel) == 1
    duel = duel[0]
    assert duel['status'] == 'ACCEPTED' and duel['challenge_type'] == 'DISTANCE'
    assert (duel['challenger_id'], duel['opponent_id']) == (user_id(INVITER), user_id('inv_meera'))
    start, end = (datetime.strptime(duel[k], '%Y-%m-%d') for k in ('start_date', 'end_date'))
    assert (end - start).days == 6  # 7 days, counting the first
    assert r.status_code == 302 and f"challenge_id={duel['id']}" in r.headers['Location']

    ongoing = client.get('/api/challenges/ongoing').get_json()['challenges']
    assert [c['id'] for c in ongoing] == [duel['id']]
    login_as(client, INVITER)
    assert any(n['type'] == 'CHALLENGE_ACCEPTED' and 'inv_meera' in n['message'] for n in notifications_for(client))
    assert client.get('/api/duel-invites').get_json()['invites'] == []


def test_existing_runner_signs_in_and_lands_in_the_duel(client):
    login_as(client, 'inv_kabir')
    inv = make_link(client)
    client.get('/logout')
    client.get(f'/login?duel={inv["token"]}')
    client.post('/login', data={'username': 'inv_kabir', 'pin': '1234'})
    assert 'challenge_id=' in client.get('/dashboard').headers.get('Location', '')
    assert len(rows("SELECT id FROM friendly_challenges WHERE status = 'ACCEPTED'")) == 1


def test_signed_in_runner_accepts_with_the_button(client):
    inv = make_link(client)
    login_as(client, 'inv_riya')
    assert 'Accept the duel' in client.get('/duel/' + inv['token']).get_data(as_text=True)
    assert rows("SELECT id FROM friendly_challenges") == []  # looking is not accepting
    r = client.post(f'/duel/{inv["token"]}/accept')
    assert 'challenge_id=' in client.get(r.headers['Location']).headers['Location']


def test_half_finished_sign_up_can_still_open_the_link(client):
    inv = make_link(client)
    client.get('/logout')
    client.post('/register', data={'username': 'inv_half', 'pin': '1234'})  # onboarding not done
    assert client.get('/duel/' + inv['token']).status_code == 200
    client.post(f'/duel/{inv["token"]}/accept')
    r = client.post('/onboarding', data={'display_name': 'Half', 'profile_emoji': '🏃🏻'})
    assert 'challenge_id=' in client.get(r.headers['Location']).headers['Location']


def test_link_works_once(client):
    inv = make_link(client)
    sign_up(client, 'inv_first', inv['token'])
    first_page = client.get('/duel/' + inv['token'])  # the friend opening it again goes to their duel
    assert first_page.status_code == 302 and 'challenge_id=' in first_page.headers['Location']

    r = sign_up(client, 'inv_second', inv['token'])
    assert r.status_code == 200 and 'already been accepted' in r.get_data(as_text=True)
    assert len(rows("SELECT id FROM friendly_challenges")) == 1


def test_cancelled_and_expired_links_do_nothing(client):
    inv = make_link(client)
    login_as(client, 'inv_other')
    assert client.post(f'/api/duel-invites/{inv["token"]}/cancel').status_code == 404  # not yours
    login_as(client, INVITER)
    assert client.post(f'/api/duel-invites/{inv["token"]}/cancel').status_code == 200
    old = client.post('/api/duel-invites', json={}).get_json()['invite']
    execute("UPDATE duel_invites SET expires_at = '2020-01-01 00:00:00' WHERE token = ?", (old['token'],))
    login_as(client, 'inv_late')
    for token in (inv['token'], old['token']):
        html = client.get('/duel/' + token).get_data(as_text=True)
        assert 'Accept the duel' not in html
        client.post(f'/duel/{token}/accept', follow_redirects=True)
    assert rows("SELECT id FROM friendly_challenges") == []


def test_blocked_inviter_link_does_nothing(client):
    inv = make_link(client)
    execute("UPDATE users SET status = 'blocked' WHERE username = ?", (INVITER,))
    login_as(client, 'inv_safe')
    assert INVITER not in client.get('/duel/' + inv['token']).get_data(as_text=True)
    client.post(f'/duel/{inv["token"]}/accept', follow_redirects=True)
    assert rows("SELECT id FROM friendly_challenges") == []


def test_failed_duel_leaves_the_link_usable(client, monkeypatch):
    inv = make_link(client)
    login_as(client, 'inv_retry')

    def boom(*a, **k):
        raise ValueError('nope')
    with monkeypatch.context() as mp:
        mp.setattr(dis, 'create_challenge', boom)
        client.post(f'/duel/{inv["token"]}/accept', follow_redirects=True)
    assert rows("SELECT status FROM duel_invites")[0]['status'] == 'OPEN'
    client.post(f'/duel/{inv["token"]}/accept', follow_redirects=True)
    assert len(rows("SELECT id FROM friendly_challenges")) == 1


def test_works_just_after_midnight_in_india(client):
    """00:30 IST is still yesterday in UTC. The roster lock compared the two and refused the duel."""
    login_as(client, 'mid_a')
    login_as(client, 'mid_b')
    now = datetime(2026, 12, 30, 19, 0, tzinfo=timezone.utc)  # 31 Dec, 00:30 IST
    cid = create_challenge(user_id('mid_a'), user_id('mid_b'), 'DISTANCE', '2026-12-31', '2027-01-06', 'Asia/Kolkata')
    execute("UPDATE friendly_challenges SET created_at = ?, expires_at = ? WHERE id = ?",
            ('2026-12-30 19:00:00', '2027-01-01 19:00:00', cid))
    assert accept_challenge(cid, user_id('mid_b'), now_dt=now + timedelta(minutes=1)) is True


# --- Around it ---

def test_deleting_an_account_removes_its_links(client):
    from services.account_service import delete_account_data
    inv = make_link(client)
    sign_up(client, 'inv_leaver', inv['token'])
    conn = db.get_db()
    delete_account_data(conn, user_id(INVITER))
    conn.commit()
    conn.close()
    assert rows("SELECT id FROM duel_invites") == []


def test_dashboard_has_the_invite_button(client):
    login_as(client, INVITER)
    html = client.get('/dashboard').get_data(as_text=True)
    assert 'data-action="openDuelInvite"' in html and 'js/duel-invite.js' in html and 'id="duelInviteModal"' in html


def test_app_works_before_the_migration(client, monkeypatch):
    monkeypatch.setattr(dis, 'duel_invites_supported', lambda: False)
    login_as(client, INVITER)
    assert 'data-action="openDuelInvite"' not in client.get('/dashboard').get_data(as_text=True)
    assert client.post('/api/duel-invites', json={}).status_code == 503
    assert client.get('/duel/whatever').status_code == 404
