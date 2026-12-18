"""Guards for the public-launch fixes: what strangers can see, and what the app promises."""

import re

import pytest

from db import get_db


def register(client, username, pin='1234'):
    client.post('/register', data={'username': username, 'pin': pin})
    client.post('/onboarding', data={'display_name': username, 'profile_emoji': '🏃🏻'})


def set_body(username, height=181, weight=77):
    conn = get_db()
    conn.execute("UPDATE users SET height = ?, weight = ? WHERE username = ?", (height, weight, username))
    conn.commit()
    conn.close()


def user_id(username):
    conn = get_db()
    row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return row["id"] if row else None


class TestBodyMetricsArePrivate:
    def test_signed_out_visitor_cannot_see_them(self, client):
        register(client, 'bodyowner')
        set_body('bodyowner')
        client.get('/logout')
        html = client.get('/u/bodyowner').get_data(as_text=True)
        assert 'profile-body-metrics' not in html
        assert '181' not in html and '77 kg' not in html

    def test_another_runner_cannot_see_them(self, client):
        register(client, 'bodyowner')
        set_body('bodyowner')
        client.get('/logout')
        register(client, 'nosy')
        html = client.get('/u/bodyowner').get_data(as_text=True)
        assert 'profile-body-metrics' not in html

    def test_owner_still_sees_them(self, client):
        register(client, 'bodyowner')
        set_body('bodyowner')
        html = client.get('/u/bodyowner').get_data(as_text=True)
        assert 'profile-body-metrics' in html
        assert '77' in html

    def test_dashboard_profile_still_shows_them(self, client):
        register(client, 'bodyowner')
        set_body('bodyowner')
        assert 'profile-body-metrics' in client.get('/dashboard').get_data(as_text=True)


class TestGuestMode:
    def test_guest_link_does_not_sign_a_runner_out(self, client):
        register(client, 'stayer')
        assert client.get('/guest').status_code == 302
        with client.session_transaction() as s:
            assert s.get('user_id') == user_id('stayer')

    def test_guest_preview_shows_no_real_accounts(self, client):
        register(client, 'realperson')
        conn = get_db()
        conn.execute(
            "INSERT INTO runs (user_id, date, distance_km, time_min, pace, calories) VALUES (?, '2026-12-01', 42, 240, 5.71, 900)",
            (user_id('realperson'),))
        conn.commit()
        conn.close()
        client.get('/logout')
        html = client.get('/guest', follow_redirects=True).get_data(as_text=True)
        assert 'realperson' not in html
        assert 'sample' in html.lower()


class TestPaceFormatting:
    @pytest.mark.parametrize('minutes,expected', [
        (6.358, '6:21'), (5.0, '5:00'), (5.999, '6:00'), (0, '--:--'), (None, '--:--'),
    ])
    def test_format_pace(self, minutes, expected):
        from utils.formatting import format_pace
        assert format_pace(minutes) == expected

    @pytest.mark.parametrize('minutes,expected', [
        (40.69, '40:41'), (59.999, '1:00:00'), (125.5, '2:05:30'), (0.5, '0:30'), (None, '--:--'),
    ])
    def test_format_duration(self, minutes, expected):
        from utils.formatting import format_duration
        assert format_duration(minutes) == expected

    def test_run_cards_show_minutes_and_seconds(self, client):
        register(client, 'pacer')
        conn = get_db()
        conn.execute(
            "INSERT INTO runs (user_id, date, distance_km, time_min, pace, calories) VALUES (?, '2026-12-01', 6.4, 40.69, 6.36, 448)",
            (user_id('pacer'),))
        conn.commit()
        conn.close()
        html = client.get('/dashboard').get_data(as_text=True)
        assert '<div class="rc-sub">40:41 at 6:21 per km</div>' in html
        assert 'data-date="2026-12-01"' in html


class TestDeleteAccount:
    def test_nothing_about_the_runner_is_left(self, client):
        register(client, 'keeper')
        keeper = user_id('keeper')
        client.get('/logout')
        register(client, 'leaver')
        leaver = user_id('leaver')

        conn = get_db()
        conn.execute("INSERT INTO runs (user_id, date, distance_km, time_min, pace, calories) VALUES (?, '2026-12-01', 5, 25, 5, 300)", (leaver,))
        run_id = conn.execute("SELECT id FROM runs WHERE user_id = ?", (leaver,)).fetchone()["id"]
        conn.execute("INSERT INTO run_routes (run_id, route_json, total_distance_km) VALUES (?, '[]', 5)", (run_id,))
        conn.execute("INSERT INTO run_likes (run_id, user_id) VALUES (?, ?)", (run_id, keeper))
        conn.execute("INSERT INTO friends (follower_id, followed_id) VALUES (?, ?)", (leaver, keeper))
        conn.execute("INSERT INTO friends (follower_id, followed_id) VALUES (?, ?)", (keeper, leaver))
        conn.execute("INSERT INTO user_weekly_goals (user_id, goal_km, created_at, updated_at) VALUES (?, 30, '2026-12-01', '2026-12-01')", (leaver,))
        conn.execute(
            "INSERT INTO friendly_challenges (challenger_id, opponent_id, winner_id, challenge_type, start_date, end_date, status, created_at) "
            "VALUES (?, ?, ?, 'DISTANCE', '2026-12-01', '2026-12-08', 'COMPLETED', '2026-12-01')", (keeper, leaver, leaver))
        conn.commit()
        conn.close()

        client.post('/delete-account')
        assert user_id('leaver') is None
        assert user_id('keeper') == keeper

        conn = get_db()
        leftovers = {}
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()]
        for table in tables:
            cols = [c[1] for c in conn.execute(f"PRAGMA table_info({table})").fetchall()]
            for col in ('user_id', 'follower_id', 'followed_id', 'target_user_id', 'author_id', 'actor_id',
                        'challenger_id', 'opponent_id', 'winner_id', 'created_by'):
                if col in cols:
                    n = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} = ?", (leaver,)).fetchone()[0]
                    if n:
                        leftovers[f'{table}.{col}'] = n
            if 'run_id' in cols:
                n = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id = ?", (run_id,)).fetchone()[0]
                if n:
                    leftovers[f'{table}.run_id'] = n
        conn.close()
        assert leftovers == {}


class TestLegalPages:
    @pytest.mark.parametrize('path,words', [('/privacy', 'location'), ('/terms', 'medical')])
    def test_open_to_everyone(self, client, path, words):
        res = client.get(path)
        assert res.status_code == 200
        assert words in res.get_data(as_text=True).lower()

    @pytest.mark.parametrize('path', ['/landing', '/login', '/register'])
    def test_linked_before_sign_up(self, client, path):
        html = client.get(path).get_data(as_text=True)
        assert 'href="/privacy"' in html and 'href="/terms"' in html

    def test_readable_during_onboarding(self, client):
        client.post('/register', data={'username': 'newbie', 'pin': '1234'})
        assert client.get('/privacy').status_code == 200


class TestLinkPreview:
    @pytest.mark.parametrize('path', ['/', '/login', '/register', '/guest'])
    def test_shared_links_have_title_text_and_image(self, client, path):
        html = client.get(path, follow_redirects=True).get_data(as_text=True)
        assert 'property="og:title"' in html
        assert 'property="og:description"' in html
        image = re.search(r'property="og:image" content="(https://[^"]+)"', html)
        assert image, 'og:image must be an absolute https URL'
        path_only = '/' + image.group(1).split('/', 3)[3]
        assert client.get(path_only).status_code == 200


class TestHonestLabels:
    @pytest.mark.parametrize('path', ['/login', '/register'])
    def test_no_fake_apple_button(self, client, path):
        html = client.get(path).get_data(as_text=True)
        assert 'Sign in with Apple' not in html
        assert 'Coming Soon' not in html

    def test_dashboard_prints_the_real_address(self, client, monkeypatch):
        monkeypatch.setenv('PUBLIC_BASE_URL', 'https://example-runs.test/')
        register(client, 'sharer')
        html = client.get('/dashboard').get_data(as_text=True)
        assert 'runrush.app' not in html
        assert 'example-runs.test' in html

    def test_import_tile_does_not_promise_a_sync(self, client):
        register(client, 'importer')
        html = client.get('/dashboard').get_data(as_text=True)
        assert '<span class="lar-lbl">Strava &amp; Garmin</span>' not in html
