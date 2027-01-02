"""
Logging a run opens the Runs tab from a script, not from a menu click. The menu
used to keep "Today" highlighted there, because switchTab() only moved the
highlight when it was given the clicked button.

Runs the real switchTab() under Node with a stubbed DOM.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent / "js" / "tab_highlight.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


@pytest.fixture(scope="module")
def highlighted():
    out = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("tab", ["home", "runs", "challenges", "analytics"])
def test_menu_highlights_the_open_tab_without_a_click(highlighted, tab):
    assert highlighted[tab] == [f"side:{tab}", f"bottom:{tab}"]


def test_leaderboard_highlights_duels_on_phones(highlighted):
    assert highlighted["leaderboard"] == ["side:leaderboard", "bottom:challenges"]


def test_achievements_has_no_menu_button_so_nothing_is_highlighted(highlighted):
    assert highlighted["achievements"] == []
