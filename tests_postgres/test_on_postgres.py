"""What SQLite can't show: type rules, grouping rules, NaN and timestamps on the live database engine."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest

TODAY = date.today()


def day(n):
    return (TODAY - timedelta(days=n)).isoformat()


def add(client, km, minutes, when=0, **extra):
    return client.post("/add", data={"distance": str(km), "time": str(minutes), "date": day(when), **extra})


@pytest.fixture(scope="session")
def _world():
    return {}


@pytest.fixture
def world(app, sql, sign_up, _world):
    """Two runners with runs, a live duel, a goal and a safety link, plus an admin."""
    if _world:
        return _world
    ana = sign_up("ana", weight="60", height="170")
    ben, boss = sign_up("ben"), sign_up("boss")
    sql("UPDATE users SET role = 'admin' WHERE username = 'boss'")
    for i, km in enumerate((5, 10, 21, 3)):
        add(ana, km, km * 6, i)
        add(ben, km + 1, km * 6.5, i)
    ben.post("/follow/ana")
    ids = {r["username"]: r["id"] for r in sql("SELECT id, username FROM users")}
    made = ana.post("/api/challenges", json={
        "opponent_id": ids["ben"], "challenge_type": "DISTANCE",
        "start_date": (TODAY + timedelta(days=1)).isoformat(), "end_date": (TODAY + timedelta(days=8)).isoformat()})
    assert made.status_code == 201, made.get_data(as_text=True)
    duel = made.json["challenge_id"]
    assert ben.post(f"/api/challenges/{duel}/accept").status_code == 200
    sql("UPDATE friendly_challenges SET start_date = ? WHERE id = ?", (day(2), duel))
    ana.post("/api/goals", json={"target_distance_km": 10, "days_per_week": 3,
                                 "target_date": (TODAY + timedelta(days=70)).isoformat()})
    ana.post("/api/weekly-goal", json={"goal_km": 30})
    beacon = ana.post("/api/beacon/create", json={"emergency_phone": "+10000"}).json["beacon"]["token"]
    run = sql("SELECT MIN(id) AS id FROM runs WHERE user_id = ?", (ids["ana"],))[0]["id"]
    _world.update(ana=ana, ben=ben, boss=boss, ids=ids, duel=duel, beacon=beacon, run=run)
    return _world


@pytest.mark.parametrize("who", ["visitor", "ana", "boss"])
def test_every_page_and_endpoint_answers(app, world, who):
    client = app.test_client() if who == "visitor" else world[who]
    values = {"run_id": world["run"], "challenge_id": world["duel"], "target_user_id": world["ids"]["ana"],
              "username": "ana", "token": world["beacon"], "which": "followers"}
    broken = []
    with app.test_request_context():
        for rule in app.url_map.iter_rules():
            if "GET" not in rule.methods or rule.endpoint in ("static", "logout", "google_login", "google_auth"):
                continue
            url = rule.build({a: values[a] for a in rule.arguments})[1]
            status = client.get(url).status_code
            if status >= 500:
                broken.append((url, status))
    assert broken == []


@pytest.mark.parametrize("url", ["/leaderboard?tab=daily", "/leaderboard?tab=weekly", "/leaderboard?tab=monthly",
                                 "/dashboard?sort=pace_asc&filter=5k10k", "/api/runs?sort=distance&page=2",
                                 "/api/challenges/players?q=be"])
def test_sorted_and_filtered_views(world, url):
    assert world["ana"].get(url).status_code == 200


def test_every_way_to_save_a_run(sign_up, sql):
    eve = sign_up("eve")
    count = lambda: sql("SELECT COUNT(*) AS n FROM runs r JOIN users u ON u.id = r.user_id WHERE username = 'eve'")[0]["n"]  # noqa: E731
    route = json.dumps([{"lat": 1, "lng": 2}, {"lat": 1.01, "lng": 2.01}])
    add(eve, 5, 30, route_json=route)
    assert eve.post("/api/sync-run", json={"tempId": "a", "date": day(1), "distance": 6, "time": 36}).status_code == 200
    assert eve.post("/api/voice-quick-log", json={"distance": 4, "time_minutes": 25}).status_code == 200
    rows = [{"date": day(40), "distance": 10, "time": 60}, {"date": day(41), "distance": 11, "time": 66}]
    assert eve.post("/api/confirm-import", json={"runs": rows}).status_code == 200
    assert eve.post("/api/confirm-screenshot-import",
                    json={"date": day(2), "distance_km": 7, "time_min": 42}).status_code == 200
    assert count() == 6
    stats = sql("SELECT s.* FROM user_stats s JOIN users u ON u.id = s.user_id WHERE username = 'eve'")[0]
    assert round(stats["total_distance_km"]) == 43 and stats["best_streak"] == 3
    run = sql("SELECT MIN(r.id) AS id FROM runs r JOIN users u ON u.id = r.user_id WHERE username = 'eve'")[0]["id"]
    eve.post(f"/edit/{run}", data={"distance": "8", "time": "48", "date": day(0)})
    eve.post(f"/delete/{run}")
    assert count() == 5


def test_impossible_runs_never_reach_the_database(sign_up, sql):
    nan = sign_up("nan_runner")
    add(nan, "nan", 30)
    nan.post("/api/sync-run", json={"tempId": "a", "date": day(0), "distance": "nan", "time": 30})
    nan.post("/api/confirm-import", json={"runs": [{"date": day(0), "distance": "nan", "time": 30}]})
    assert sql("SELECT COUNT(*) AS n FROM runs WHERE distance_km = 'NaN'")[0]["n"] == 0


def test_importing_the_same_csv_twice_finds_duplicates(sign_up):
    import io
    sam = sign_up("sam")
    text = f"Activity Date,Activity Name,Activity Type,Distance,Moving Time\n{day(5)},Morning,Run,10,3600\n"
    parse = lambda: sam.post("/api/parse-import", data={"file": (io.BytesIO(text.encode()), "a.csv")},  # noqa: E731
                             content_type="multipart/form-data").json["data"]
    sam.post("/api/confirm-import", json={"runs": parse()["valid_runs"]})
    assert parse()["duplicate_count"] == 1


def test_duel_runs_from_start_to_finish(world, sql):
    ana, duel = world["ana"], world["duel"]
    assert ana.get("/api/challenges/ongoing").status_code == 200
    sql("UPDATE friendly_challenges SET start_date = ?, end_date = ? WHERE id = ?", (day(5), day(2), duel))
    ana.get("/api/challenges/ongoing")
    assert sql("SELECT status FROM friendly_challenges WHERE id = ?", (duel,))[0]["status"] == "COMPLETED"
    assert ana.get("/api/challenges/history").status_code == 200


def test_sessions_end_when_they_should(app, sign_up, sql):
    here, there = sign_up("mia"), app.test_client()
    there.post("/login", data={"username": "mia", "pin": "1234"})
    assert there.get("/api/runs").status_code == 200
    here.post("/settings/change-pin", data={"current_pin": "1234", "new_pin": "5678", "confirm_pin": "5678"})
    assert (here.get("/api/runs").status_code, there.get("/api/runs").status_code) == (200, 401)

    uid = sql("SELECT id FROM users WHERE username = 'mia'")[0]["id"]
    with there.session_transaction() as s:
        s.update(recovery_user_id=uid, recovery_verified=True, recovery_expires_at=(
            datetime.now(timezone.utc) + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S"))
    there.post("/forgot-pin/reset", data={"new_pin": "9999", "confirm_pin": "9999"})
    assert there.post("/login", data={"username": "mia", "pin": "9999"}).headers["Location"].endswith("/dashboard")
    sql("UPDATE users SET status = 'blocked' WHERE id = ?", (uid,))
    assert there.get("/api/runs").status_code == 401


def test_private_runs_and_old_safety_links_stay_private(app, sign_up, sql):
    kim, visitor = sign_up("kim"), app.test_client()
    add(kim, 12, 70, privacy_submitted="1", is_private="1")
    profile = visitor.get("/api/user/kim/public-profile").json
    assert profile["longest_run_km"] == 0 and profile["personal_bests"]["best_pace"] is None
    assert not any(d["km"] for d in visitor.get("/api/user/kim/heatmap").json["days"])

    token = kim.post("/api/beacon/create", json={"emergency_phone": "+10000"}).json["beacon"]["token"]
    kim.post(f"/api/beacon/{token}/ping", json={"lat": 1.5, "lng": 2.5})
    status = lambda: visitor.get(f"/api/beacon/{token}/status").json["beacon"]  # noqa: E731
    assert status()["trail"] == [[1.5, 2.5]]
    sql("UPDATE safety_beacons SET expires_at = '2020-01-01 00:00:00' WHERE token = ?", (token,))
    assert status()["trail"] == [] and status()["emergency_phone"] == ""


def test_deleting_an_account_removes_everything(sign_up, sql):
    zoe = sign_up("zoe")
    add(zoe, 5, 30)
    zoe.post("/delete-account")
    assert sql("SELECT COUNT(*) AS n FROM users WHERE username = 'zoe'")[0]["n"] == 0


def test_connections_come_from_the_pool(app):
    """Without it every request opens its own connection, which takes far longer than the queries."""
    import db
    assert db.pg_pool is not None
