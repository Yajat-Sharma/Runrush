"""The Track redesign: the parts that can break quietly."""

import re
from pathlib import Path

import pytest

from utils.formatting import format_run_day
from tests.page_source import page_source

ROOT = Path(__file__).resolve().parent.parent


def read(path):
    return page_source(ROOT / path)


def test_live_maps_do_not_use_tiles_that_need_a_key():
    """CARTO's keyless tiles come back stamped "API KEY REQUIRED"."""
    for path in ("static/js/live_run_tracker.js", "templates/live_beacon.html"):
        src = read(path)
        assert "cartocdn" not in src, path
        assert "tile.openstreetmap.org" in src, path
        assert "openstreetmap.org/copyright" in src, f"{path} must credit OpenStreetMap"


def test_load_more_cards_link_to_routes_that_exist(client):
    """Cards added by Load more pointed at /run/<id>/edit and /run/<id>/delete, which 404."""
    src = read("templates/index.html")
    assert "/run/${r.id}/edit" not in src and "/run/${r.id}/delete" not in src
    rules = {str(r) for r in client.application.url_map.iter_rules()}
    assert "/edit/<int:run_id>" in rules and "/delete/<int:run_id>" in rules
    assert 'href="/edit/${r.id}"' in src and 'action="/delete/${r.id}"' in src


def test_duel_runner_links_open_a_profile_page(client):
    """They pointed at /profile/<name>, which 404s."""
    src = read("static/js/challenges.js")
    assert 'href="/profile/' not in src
    assert "/u/<username>" in {str(r) for r in client.application.url_map.iter_rules()}


@pytest.mark.parametrize("value, shown", [("2020-03-01", "1 Mar 2020"), ("2020-03-01 10:00:00", "1 Mar 2020"), ("", ""), (None, "")])
def test_run_day_keeps_the_year_for_older_runs(value, shown):
    assert format_run_day(value) == shown


def test_phone_tabs_are_today_runs_duels_progress():
    src = read("templates/index.html")
    nav = re.search(r'<nav class="bottom-tab-nav.*?</nav>', src, re.DOTALL).group(0)
    assert re.findall(r'data-tab="(\w+)"', nav) == ["home", "runs", "challenges", "analytics"]
    # The leaderboard has no tab of its own on phones, so Duels has to lead to it
    assert '''data-action="switchTab" data-args='["leaderboard"]''' in read("templates/components/challenges_section.html")


def test_every_theme_defines_the_track_colours():
    css = read("static/css/design-system/tokens.css")
    for token in ("--lane:", "--rival:", "--accent:", "--text-on-accent:"):
        assert css.count(token) == 2, token


def test_offline_shell_includes_the_new_look():
    sw = read("static/sw.js")
    for asset in ("css/design-system/tokens.css", "css/track.css", "js/track.js", "js/format.js"):
        assert f"/static/{asset}" in sw, asset


def test_dashboard_defines_the_toast_its_scripts_call():
    """saveWeeklyGoal() and the duel actions call showToast(), which was never defined on this page."""
    assert "showToast('Goal saved!'" in read("templates/index.html")
    assert "window.showToast = showToast" in read("static/js/track.js")


def test_first_visit_is_not_told_there_is_a_new_version():
    """The service worker claims the page on first install, which used to look like an update."""
    js = read("static/js/pwa-register.js")
    assert "const hadVersion = !!navigator.serviceWorker.controller;" in js
    assert js.index("const hadVersion") < js.index("serviceWorker.register('/sw.js'")
    assert "newWorker.state === 'activated' && hadVersion" in js
