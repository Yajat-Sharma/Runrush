"""
Tests for Live Safety Beacon (Real-Time Location Sharing) feature.
Covers backend services, REST API endpoints, public viewer routes,
security authorization, and telemetry updating.
"""

import json
import pytest
from models.user import User
from app import get_db
from services.safety_beacon_service import (
    create_beacon,
    record_beacon_ping,
    finish_beacon,
    cancel_beacon,
    get_beacon_by_token,
    get_active_beacon_for_user,
    get_user_safety_settings,
    update_user_safety_settings
)


@pytest.fixture
def test_user(app):
    """Creates a standard test runner."""
    with app.app_context():
        conn = get_db()
        hashed_pin = User.hash_pin("1234")
        conn.execute(
            "INSERT INTO users (username, display_name, pin, emergency_contact_name, emergency_contact_phone, beacon_auto_enable) "
            "VALUES ('safetyRunner', 'Alex Runner', ?, 'Sarah Connor', '+1 555-0199', 1)",
            (hashed_pin,)
        )
        user_id = conn.execute("SELECT id FROM users WHERE username = 'safetyRunner'").fetchone()["id"]
        conn.commit()
    return {"id": user_id, "username": "safetyRunner", "pin": "1234"}


@pytest.fixture
def second_user(app):
    """Creates a second test runner to test authorization isolation."""
    with app.app_context():
        conn = get_db()
        hashed_pin = User.hash_pin("4321")
        conn.execute(
            "INSERT INTO users (username, display_name, pin) VALUES ('otherRunner', 'Other Runner', ?)",
            (hashed_pin,)
        )
        user_id = conn.execute("SELECT id FROM users WHERE username = 'otherRunner'").fetchone()["id"]
        conn.commit()
    return {"id": user_id, "username": "otherRunner", "pin": "4321"}


def test_safety_settings_endpoints(client, test_user):
    """Tests GET and POST /settings/safety endpoints for emergency preferences."""
    # 1. Unauthenticated access fails
    resp = client.get("/settings/safety")
    assert resp.status_code == 401

    # 2. Login as test_user
    client.post("/login", data={"username": test_user["username"], "pin": test_user["pin"]})

    # 3. GET preferences
    resp = client.get("/settings/safety")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["emergency_name"] == "Sarah Connor"
    assert data["emergency_phone"] == "+1 555-0199"
    assert data["auto_enable"] is True

    # 4. POST update via JSON
    update_resp = client.post("/settings/safety", json={
        "emergency_name": "John Connor",
        "emergency_phone": "+1 555-9999",
        "auto_enable": False
    })
    assert update_resp.status_code == 200
    update_data = update_resp.get_json()
    assert update_data["success"] is True
    assert update_data["settings"]["emergency_name"] == "John Connor"
    assert update_data["settings"]["emergency_phone"] == "+1 555-9999"
    assert update_data["settings"]["auto_enable"] is False

    # 5. GET /settings HTML page renders the safety section and populated inputs
    settings_page_resp = client.get("/settings")
    assert settings_page_resp.status_code == 200
    settings_html = settings_page_resp.get_data(as_text=True)
    assert 'id="sec-safety"' in settings_html
    assert 'name="emergency_contact_name"' in settings_html
    assert 'name="emergency_contact_phone"' in settings_html
    assert 'name="beacon_auto_enable"' in settings_html
    assert 'data-target="safety"' in settings_html


def test_beacon_create_and_active_api(client, test_user):
    """Tests /api/beacon/create and /api/beacon/active endpoints."""
    # Must be logged in
    resp = client.post("/api/beacon/create")
    assert resp.status_code == 401

    client.post("/login", data={"username": test_user["username"], "pin": test_user["pin"]})

    # Create beacon
    resp = client.post("/api/beacon/create", json={
        "emergency_name": "Mom",
        "emergency_phone": "+1 800-SAFE-RUN"
    })
    assert resp.status_code == 200
    res = resp.get_json()
    assert res["success"] is True
    beacon = res["beacon"]
    token = beacon["token"]
    assert len(token) >= 16
    assert beacon["status"] == "active"
    assert beacon["emergency_name"] == "Mom"
    assert beacon["emergency_phone"] == "+1 800-SAFE-RUN"
    assert f"/live/{token}" in beacon["share_url"]

    # Check /api/beacon/active
    active_resp = client.get("/api/beacon/active")
    assert active_resp.status_code == 200
    act_data = active_resp.get_json()
    assert act_data["active"] is True
    assert act_data["beacon"]["token"] == token

    # Creating a second beacon expires the previous one
    resp2 = client.post("/api/beacon/create", json={"emergency_name": "Dad"})
    assert resp2.status_code == 200
    new_token = resp2.get_json()["beacon"]["token"]
    assert new_token != token

    old_b = get_beacon_by_token(token)
    assert old_b["status"] == "expired"


def test_beacon_ping_and_telemetry(client, test_user, second_user):
    """Tests /api/beacon/<token>/ping for live telemetry updating and trail recording."""
    client.post("/login", data={"username": test_user["username"], "pin": test_user["pin"]})
    resp = client.post("/api/beacon/create", json={})
    token = resp.get_json()["beacon"]["token"]

    # First GPS telemetry ping
    ping1 = client.post(f"/api/beacon/{token}/ping", json={
        "lat": 28.6139,
        "lng": 77.2090,
        "accuracy": 4.5,
        "speed_kmh": 10.2,
        "pace": "5:53",
        "distance_km": 0.05,
        "elapsed_seconds": 18,
        "battery_level": 88,
        "battery_charging": 0,
        "status": "active"
    })
    assert ping1.status_code == 200
    res1 = ping1.get_json()
    assert res1["success"] is True

    # Second ping further along trail
    ping2 = client.post(f"/api/beacon/{token}/ping", json={
        "lat": 28.6150,
        "lng": 77.2105,
        "accuracy": 3.8,
        "speed_kmh": 11.0,
        "pace": "5:27",
        "distance_km": 0.22,
        "elapsed_seconds": 72,
        "battery_level": 87,
        "battery_charging": 0
    })
    assert ping2.status_code == 200

    # Public check without auth: /api/beacon/<token>/status
    client.get("/logout")
    status_resp = client.get(f"/api/beacon/{token}/status")
    assert status_resp.status_code == 200
    b = status_resp.get_json()["beacon"]
    assert b["current_lat"] == 28.615
    assert b["current_lng"] == 77.2105
    assert b["current_pace"] == "5:27"
    assert b["distance_km"] == 0.22
    assert b["elapsed_seconds"] == 72
    assert b["battery_level"] == 87
    assert len(b["trail"]) == 2
    assert b["status"] == "active"

    # Security check: another logged-in user cannot update this runner's beacon
    client.post("/login", data={"username": second_user["username"], "pin": second_user["pin"]})
    hack_ping = client.post(f"/api/beacon/{token}/ping", json={
        "lat": 10.0,
        "lng": 10.0
    })
    assert hack_ping.status_code == 403


def test_beacon_ping_and_finish_require_authentication(client, test_user):
    """Tests that anonymous holders of a share token cannot ping or finish a beacon."""
    client.post("/login", data={"username": test_user["username"], "pin": test_user["pin"]})
    resp = client.post("/api/beacon/create", json={})
    token = resp.get_json()["beacon"]["token"]

    # Anonymous caller who only knows the shared token
    client.get("/logout")

    anon_ping = client.post(f"/api/beacon/{token}/ping", json={
        "lat": 10.0,
        "lng": 10.0
    })
    assert anon_ping.status_code == 401

    anon_finish = client.post(f"/api/beacon/{token}/finish", json={
        "distance_km": 1.0,
        "elapsed_seconds": 60
    })
    assert anon_finish.status_code == 401

    # Beacon must be untouched by the rejected requests
    b = get_beacon_by_token(token)
    assert b["status"] == "active"
    assert b["current_lat"] is None
    assert len(b["trail"]) == 0


def test_public_html_live_view(client, test_user):
    """Tests the public /live/<token> and /beacon/<token> viewer pages."""
    client.post("/login", data={"username": test_user["username"], "pin": test_user["pin"]})
    resp = client.post("/api/beacon/create", json={
        "emergency_name": "Sarah Connor",
        "emergency_phone": "+1 555-0199"
    })
    token = resp.get_json()["beacon"]["token"]

    # Send a ping so coordinates exist
    client.post(f"/api/beacon/{token}/ping", json={
        "lat": 51.505,
        "lng": -0.09,
        "distance_km": 2.5,
        "elapsed_seconds": 750,
        "pace": "5:00",
        "battery_level": 74
    })

    client.get("/logout")

    # Access /live/<token> as an anonymous viewer (e.g. family member)
    view_resp = client.get(f"/live/{token}")
    assert view_resp.status_code == 200
    html = view_resp.get_data(as_text=True)
    assert "Live location from RunRush" in html
    assert "Alex Runner" in html
    assert "tel:+1 555-0199" in html
    assert "Sarah Connor" in html
    assert "beaconMap" in html
    assert "btnWhatsAppShare" in html
    assert "btnCopyLink" in html

    # Access /beacon/<token> alternative alias route
    alias_resp = client.get(f"/beacon/{token}")
    assert alias_resp.status_code == 200

    # Non-existent token returns 404 with friendly not found template
    bad_resp = client.get("/live/nonexistent-token-12345")
    assert bad_resp.status_code == 404
    bad_html = bad_resp.get_data(as_text=True)
    assert "Beacon Not Available" in bad_html or "expired" in bad_html


def test_beacon_finish_and_cancel_lifecycle(client, test_user):
    """Tests the safe run completion and cancellation flows."""
    client.post("/login", data={"username": test_user["username"], "pin": test_user["pin"]})
    resp = client.post("/api/beacon/create", json={})
    token = resp.get_json()["beacon"]["token"]

    # Finish run
    fin_resp = client.post(f"/api/beacon/{token}/finish", json={
        "distance_km": 5.02,
        "elapsed_seconds": 1620
    })
    assert fin_resp.status_code == 200
    assert fin_resp.get_json()["status"] == "finished"

    # Verify status reflects finished
    status_resp = client.get(f"/api/beacon/{token}/status")
    assert status_resp.status_code == 200
    b = status_resp.get_json()["beacon"]
    assert b["status"] == "finished"
    assert b["distance_km"] == 5.02
    assert b["elapsed_seconds"] == 1620
    assert b["finished_at"] is not None

    # Cancel endpoint test on a new beacon
    resp2 = client.post("/api/beacon/create", json={})
    token2 = resp2.get_json()["beacon"]["token"]
    cancel_resp = client.post(f"/api/beacon/{token2}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.get_json()["status"] == "expired"
    b2 = get_beacon_by_token(token2)
    assert b2["status"] == "expired"
