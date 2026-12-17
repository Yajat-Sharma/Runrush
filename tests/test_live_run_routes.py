import json
import re
from html import unescape

import pytest
from models.user import User
from app import get_db

def test_run_route_requires_auth(client):
    """Route endpoints require authentication."""
    resp = client.get('/api/run/1/route')
    assert resp.status_code == 401

    resp = client.post('/api/run/1/route', json={'route': [{'lat': 20, 'lng': 77}]})
    assert resp.status_code == 401

def test_save_and_get_run_route(client, app):
    """User can save and retrieve a GPS route for their run."""
    with app.app_context():
        conn = get_db()
        hashed_pin = User.hash_pin('1234')
        conn.execute("INSERT INTO users (username, pin, display_name) VALUES ('routeRunner', ?, 'routeRunner')", (hashed_pin,))
        user_id = conn.execute("SELECT id FROM users WHERE username='routeRunner'").fetchone()['id']
        conn.execute(
            "INSERT INTO runs (user_id, distance_km, time_min, pace, calories, date) VALUES (?, 5.0, 30.0, 6.0, 300, '2026-09-01')",
            (user_id,)
        )
        run_id = conn.execute("SELECT id FROM runs WHERE user_id = ?", (user_id,)).fetchone()['id']
        conn.commit()

    client.post('/login', data={'username': 'routeRunner', 'pin': '1234'})

    sample_route = [
        {'lat': 28.6139, 'lng': 77.2090, 'ts': 1690000000000},
        {'lat': 28.6145, 'lng': 77.2095, 'ts': 1690000010000},
    ]

    # Save route
    post_resp = client.post(f'/api/run/{run_id}/route', json={
        'route': sample_route,
        'total_distance_km': 5.0
    })
    assert post_resp.status_code == 200
    assert post_resp.json['ok'] is True

    # Retrieve route
    get_resp = client.get(f'/api/run/{run_id}/route')
    assert get_resp.status_code == 200
    data = get_resp.json
    assert len(data['route']) == 2
    assert data['total_distance_km'] == 5.0
    assert data['route'][0]['lat'] == 28.6139

def test_route_isolation_between_users(client, app):
    """User B cannot fetch User A's route."""
    with app.app_context():
        conn = get_db()
        hashed_pin = User.hash_pin('1234')
        conn.execute("INSERT INTO users (username, pin, display_name) VALUES ('runnerA', ?, 'runnerA'), ('runnerB', ?, 'runnerB')", (hashed_pin, hashed_pin))
        user_a = conn.execute("SELECT id FROM users WHERE username='runnerA'").fetchone()['id']
        user_b = conn.execute("SELECT id FROM users WHERE username='runnerB'").fetchone()['id']
        conn.execute(
            "INSERT INTO runs (user_id, distance_km, time_min, pace, calories, date) VALUES (?, 3.0, 20.0, 6.6, 200, '2026-09-02')",
            (user_a,)
        )
        run_a = conn.execute("SELECT id FROM runs WHERE user_id = ?", (user_a,)).fetchone()['id']
        conn.commit()

    # User A saves route
    client.post('/login', data={'username': 'runnerA', 'pin': '1234'})
    client.post(f'/api/run/{run_a}/route', json={'route': [{'lat': 10, 'lng': 10}], 'total_distance_km': 3.0})

    # User B logs in and tries to access User A's route
    client.post('/login', data={'username': 'runnerB', 'pin': '1234'})
    resp = client.get(f'/api/run/{run_a}/route')
    assert resp.status_code == 404

def test_add_run_saves_route_json_directly(client, app):
    """Submitting route_json to /add saves the route in run_routes automatically."""
    import json
    with app.app_context():
        conn = get_db()
        hashed_pin = User.hash_pin('1234')
        conn.execute("INSERT INTO users (username, pin, display_name) VALUES ('autoRouteRunner', ?, 'autoRouteRunner')", (hashed_pin,))
        conn.commit()

    client.post('/login', data={'username': 'autoRouteRunner', 'pin': '1234'})

    sample_route = [
        {'lat': 37.7749, 'lng': -122.4194, 'ts': 1690000000000},
        {'lat': 37.7752, 'lng': -122.4180, 'ts': 1690000010000},
    ]

    resp = client.post('/add', data={
        'date': '2026-09-05',
        'distance': '2.5',
        'time': '15.0',
        'run_type': 'easy',
        'notes': 'Test trail run',
        'route_json': json.dumps(sample_route)
    }, follow_redirects=True)
    assert resp.status_code == 200

    with app.app_context():
        conn = get_db()
        user_id = conn.execute("SELECT id FROM users WHERE username='autoRouteRunner'").fetchone()['id']
        run_row = conn.execute("SELECT id FROM runs WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
        assert run_row is not None
        run_id = run_row['id']
        route_row = conn.execute("SELECT route_json, total_distance_km FROM run_routes WHERE run_id = ?", (run_id,)).fetchone()
        assert route_row is not None
        saved_route = json.loads(route_row['route_json'])
        assert len(saved_route) == 2
        assert saved_route[0]['lat'] == 37.7749


def _user_with_manual_and_live_run(app, client, username):
    with app.app_context():
        conn = get_db()
        conn.execute("INSERT INTO users (username, pin, display_name) VALUES (?, ?, ?)",
                     (username, User.hash_pin('1234'), username))
        user_id = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()['id']
        for day in ('2026-09-01', '2026-09-02'):
            conn.execute(
                "INSERT INTO runs (user_id, distance_km, time_min, pace, calories, date) VALUES (?, 5.0, 30.0, 6.0, 300, ?)",
                (user_id, day)
            )
        manual_id, live_id = [r['id'] for r in conn.execute(
            "SELECT id FROM runs WHERE user_id = ? ORDER BY date", (user_id,)).fetchall()]
        conn.execute(
            "INSERT INTO run_routes (run_id, route_json, total_distance_km) VALUES (?, ?, 5.0)",
            (live_id, '[{"lat": 28.61, "lng": 77.20}, {"lat": 28.62, "lng": 77.21}]')
        )
        conn.commit()
    client.post('/login', data={'username': username, 'pin': '1234'})
    return manual_id, live_id


def test_run_card_has_no_route_section_without_a_route(client, app):
    """A manual run's card must not open with an empty Route panel that then vanishes."""
    manual_id, live_id = _user_with_manual_and_live_run(app, client, 'cardRunner')
    html = client.get('/dashboard').get_data(as_text=True)

    for part in ('runTrailContainer', 'shareTrailBtn', 'trailSvgContainer'):
        assert f'id="{part}-{live_id}"' in html, part
        assert f'id="{part}-{manual_id}"' not in html, part
    assert f'id="runCardDetails-{manual_id}"' in html


def test_api_runs_says_which_runs_have_a_route(client, app):
    """"Load more" cards get the same answer up front."""
    manual_id, live_id = _user_with_manual_and_live_run(app, client, 'moreRunner')
    runs = {r['id']: r['has_route'] for r in client.get('/api/runs').json['runs']}
    assert runs == {manual_id: False, live_id: True}


def test_run_dates_reach_the_page_without_a_time(client, app):
    """Postgres returns run dates as '2026-09-01 00:00:00'. The share card and
    "Load more" cards need the plain day, or they show "Invalid Date"."""
    _user_with_manual_and_live_run(app, client, 'dateRunner')
    with app.app_context():
        conn = get_db()
        conn.execute("UPDATE runs SET date = date || ' 00:00:00'")
        conn.commit()

    html = client.get('/dashboard').get_data(as_text=True)
    share_dates = [json.loads(unescape(s))['date'] for s in re.findall(r"data-share='(\{.*?\})'", html)]
    assert share_dates == ['2026-09-02', '2026-09-01']

    runs = client.get('/api/runs').json['runs']
    assert [r['date'] for r in runs] == ['2026-09-02', '2026-09-01']
