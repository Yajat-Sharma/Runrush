"""Keep database round trips and page weight down: each query costs about 70 ms on the live site."""

import re
from datetime import date, timedelta

import pytest

from db import get_db


def queries(resp):
    return int(re.search(r'queries (\d+)', resp.headers['Server-Timing'])[1])


@pytest.fixture
def busy_runner(auth_client):
    conn = get_db()
    for i in range(12):
        conn.execute("INSERT INTO users (username, pin, display_name) VALUES (?, 'x', ?)", (f'other{i}', f'Other {i}'))
    conn.commit()
    for i, km in enumerate((5, 10, 21, 3)):
        auth_client.post('/add', data={'distance': str(km), 'time': str(km * 6),
                                       'date': (date.today() - timedelta(days=i)).isoformat()})
    return auth_client


@pytest.mark.parametrize('path,limit', [
    ('/dashboard', 8), ('/leaderboard', 3), ('/api/challenges/players', 4), ('/api/personal-bests', 2),
    ('/api/user/testuser/public-profile', 8), ('/api/feed', 3),
])
def test_page_stays_within_its_query_budget(busy_runner, path, limit):
    busy_runner.get(path)
    resp = busy_runner.get(path)
    assert resp.status_code == 200
    assert queries(resp) <= limit


def test_saving_a_run_stays_within_its_query_budget(busy_runner):
    resp = busy_runner.post('/add', data={'distance': '6', 'time': '40'})
    assert queries(resp) <= 20


def test_dashboard_html_stays_light(busy_runner):
    page = busy_runner.get('/dashboard').get_data()
    assert len(page) < 560 * 1024


def test_personal_best_tags_show_on_run_cards(busy_runner):
    page = busy_runner.get('/dashboard').get_data(as_text=True)
    for label in ('Fastest 5K', 'Fastest 10K', 'Longest Run', 'Best Pace'):
        assert f'title="{label}">Personal best<' in page


def test_asset_links_change_only_with_the_file(app, tmp_path, monkeypatch):
    from app import asset
    monkeypatch.setattr(app, 'static_folder', str(tmp_path))
    monkeypatch.setattr(app, 'static_url_path', '/static')
    file = tmp_path / 'a.css'
    file.write_text('one')
    with app.test_request_context():
        first = asset('a.css')
        assert asset('a.css') == first
        file.write_text('two')
        import os
        os.utime(file, (1, 1))
        assert asset('a.css') != first


def test_monthly_challenges_follow_the_calendar(monkeypatch):
    from services import challenge_service as challenges

    class NextYear(date):
        @classmethod
        def today(cls):
            return cls(2031, 5, 9)

    before = (challenges.CHALLENGES, challenges._built_for)
    try:
        monkeypatch.setattr(challenges, 'date', NextYear)
        active = challenges.get_active_challenges()
        assert len(active) == 4 and active[0]['start_date'] == '2031-05-01'
    finally:
        challenges.CHALLENGES, challenges._built_for = before
