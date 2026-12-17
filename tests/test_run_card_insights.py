"""Unit tests for the run card details (splits, route trail) on the Runs page.

Verifies:
1. Run cards use a quiet "Details" toggle (no glowing pill / emoji label).
2. Expanded details show one stats row, a splits table and a route preview.
3. Splits are real: parsed from the live tracker's notes line, never invented.
4. The fastest kilometre is painted red on the route, the rest green.
5. window.RR_ACTIONS.openRunTrailStory is properly registered and wired.
"""

import re
from pathlib import Path

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
STATIC_JS_DIR = Path(__file__).resolve().parent.parent / "static" / "js"


def test_index_template_has_details_toggle():
    """Verify that run cards have the plain Details toggle instead of the glowing pill."""
    content = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")

    assert "run-insights-pill-btn" in content, "Missing .run-insights-pill-btn class in index.html"
    assert "pill-chevron" in content, "Missing .pill-chevron in index.html"
    assert '<span class="pill-text">Details</span>' in content, "Missing 'Details' toggle label"
    assert "live-pulse-dot" not in content, "Glowing pulse dot should be gone from run cards"
    assert "⚡ Splits & Trail" not in content, "Old emoji pill label still present"


def test_index_template_has_stats_row_and_splits_section():
    """Verify that index.html run card details include the stats row and Splits section."""
    content = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")

    assert "run-totals-grid" in content, "Missing .run-totals-grid in index.html"
    for label in ("Distance", "Avg pace", "Calories"):
        assert f'<span class="rc-stat-label">{label}</span>' in content, f"Missing {label} stat"

    assert "run-splits-section" in content, "Missing .run-splits-section in index.html"
    assert "splitsBadge-{{ r['id'] }}" in content, "Missing splits badge element in index.html"
    assert "splitsList-{{ r['id'] }}" in content, "Missing splits list element in index.html"
    # Hidden until the JS finds real splits in the run's notes
    assert 'id="runSplitsContainer-{{ r[\'id\'] }}" style="display: none;"' in content


def test_index_template_has_trail_preview_and_story_action():
    """Verify that index.html includes the route preview, its legend and the Share trail button."""
    content = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")

    assert "run-trail-preview-section" in content, "Missing .run-trail-preview-section in index.html"
    assert "trailSvgContainer-{{ r['id'] }}" in content, "Missing trailSvgContainer in index.html"
    assert "trailLegendFast-{{ r['id'] }}" in content, "Missing fastest-km legend in index.html"
    assert "Share trail" in content, "Missing Share trail button in index.html"
    assert "openRunTrailStory" in content, "Missing openRunTrailStory action in index.html"


def test_live_run_tracker_js_defines_insights_and_story_functions():
    """Verify that live_run_tracker.js exports renderRunCardInsights and openRunTrailStory."""
    js_content = (STATIC_JS_DIR / "live_run_tracker.js").read_text(encoding="utf-8")
    
    assert "window.renderRunCardInsights =" in js_content, "Missing window.renderRunCardInsights in live_run_tracker.js"
    assert "window.openRunTrailStory =" in js_content, "Missing window.openRunTrailStory in live_run_tracker.js"
    assert "renderMiniTrailSvg" in js_content, "Missing renderMiniTrailSvg in live_run_tracker.js"
    assert "renderMiniAthleticSilhouetteSvg" not in js_content, "Placeholder trail for runs without a route should be gone"
    assert "window.RR_ACTIONS.openRunTrailStory =" in js_content, "Missing RR_ACTIONS.openRunTrailStory registration"


def test_live_run_modal_and_card_have_matching_sections():
    """Verify both Completed Run review drawer and Run Details card implement the 6-section hierarchy."""
    live_modal = (TEMPLATES_DIR / "partials" / "_live_run_modal.html").read_text(encoding="utf-8")
    index_html = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    
    # 1. RUN HEADER
    assert "lrtRevDateTime" in live_modal
    assert "lrtRevZoneBadge" in live_modal
    
    # 2. PERFORMANCE OVERVIEW
    assert "lrtReviewStatsGrid" in live_modal
    assert "run-totals-grid" in index_html
    
    # 3. KILOMETRE SPLITS
    assert "lrtSplitsContainer" in live_modal
    assert "run-splits-section" in index_html
    
    # 4. ROUTE TRAIL
    assert "lrtToggleMapBtn" in live_modal
    assert "run-trail-preview-section" in index_html
    
    # 5. SHARE YOUR RUN
    assert "lrtShareTrailCardBtn" in live_modal
    assert "Share Trail Story ✨" in live_modal
    assert "shareTrailBtn-{{ r['id'] }}" in index_html
    
    # 6. RUMI AI NOTES
    assert "lrtRumiNotesContainer" in live_modal
    assert "run-rumi-card" in index_html
    assert "Rumi notes" in index_html


def test_split_parser_regex_matches_live_tracker_splits():
    """Verify regex accurately parses the live run splits summary format."""
    notes = (
        "Recorded with Live GPS Trail Tracker 🗺️\n"
        "Splits: KM 1: 04:30 (4:30/km) | KM 2: 04:15 (4:15/km) | KM 2.45: 01:55 (4:18/km)"
    )
    
    splits_match = re.search(r"Splits:\s*(.+)$", notes, re.MULTILINE)
    assert splits_match is not None, "Failed to match Splits header in notes"
    
    tokens = [t.strip() for t in splits_match.group(1).split("|") if t.strip()]
    assert len(tokens) == 3, f"Expected 3 split tokens, got {len(tokens)}"
    
    parsed = []
    for tok in tokens:
        m = re.match(r"KM\s*([\d.]+):\s*([\d:]+)\s*\(([\d:]+)/km\)", tok, re.IGNORECASE)
        assert m is not None, f"Failed to parse token: {tok}"
        km_val = float(m.group(1))
        duration = m.group(2)
        pace = m.group(3)
        parsed.append({"km": km_val, "duration": duration, "pace": pace})
    
    assert parsed[0] == {"km": 1.0, "duration": "04:30", "pace": "4:30"}
    assert parsed[1] == {"km": 2.0, "duration": "04:15", "pace": "4:15"}
    assert parsed[2] == {"km": 2.45, "duration": "01:55", "pace": "4:18"}


def test_runs_view_tag_balance_and_containment():
    """Verify that runsCardContainer loop doesn't have extra closing divs that leak runsView."""
    index_path = Path(__file__).resolve().parent.parent / "templates" / "index.html"
    content = index_path.read_text(encoding="utf-8")
    
    # Check that runsCardContainer starts inside runsView
    runs_view_pos = content.find('id="runsView"')
    runs_container_pos = content.find('id="runsCardContainer"')
    runs_view_close_pos = content.find('<!-- /#runsView -->')
    
    assert runs_view_pos != -1, "runsView not found"
    assert runs_container_pos != -1, "runsCardContainer not found"
    assert runs_view_close_pos != -1, "<!-- /#runsView --> not found"
    assert runs_view_pos < runs_container_pos < runs_view_close_pos, "runsCardContainer must be inside runsView"
    
    # Extract the jinja loop for runs (matching the outer loop that ends before total_runs_count)
    loop_start = content.find('{% for r in runs[:15] %}')
    marker = '{% endfor %}\n      </div>\n      {% if total_runs_count > 15 %}'
    loop_end_pos = content.find(marker, loop_start)
    assert loop_start != -1 and loop_end_pos != -1, "run loop outer boundaries not found"
    
    loop_html = content[loop_start:loop_end_pos]
    open_divs = loop_html.count('<div')
    close_divs = loop_html.count('</div>')
    assert open_divs == close_divs, f"Unbalanced divs inside run loop: {open_divs} opened, {close_divs} closed"


def test_splits_only_come_from_live_tracker_notes():
    """Manual runs must not get made-up splits: the JS may only parse the notes line."""
    js = (STATIC_JS_DIR / "live_run_tracker.js").read_text(encoding="utf-8")

    assert "function parseSavedSplits(" in js
    # The old fallback invented per-km paces with a sine wave when no splits were saved
    assert "Math.sin(i * 1.7)" not in js, "Fake split generator is back"
    assert "calculate realistic kilometre splits" not in js


def test_fastest_stretch_is_red_and_route_is_green():
    """The mini trail, full map and review map all colour the fastest km red, the rest green."""
    js = (STATIC_JS_DIR / "live_run_tracker.js").read_text(encoding="utf-8")

    assert "function splitRouteByFastest(" in js
    assert "function fastestRangeFromSplits(" in js
    assert "function drawFastestStretch(" in js
    assert "'#EF4444'" in js and "'#22C55E'" in js
    # The live trail line itself is green, not the theme accent
    assert "color: '#22C55E',   // green trail" in js


# ─── SHARE CARD ───────────────────────────────────────────────────────────────

def test_share_card_handler_reads_run_data_from_the_button():
    """The action dispatcher passes the click Event first when a button has no
    data-args. The handler must read the run from data-share, otherwise the
    card renders blank (this was a real bug)."""
    content = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    handler = content[content.index("window.RR_ACTIONS.openShareCard"):]
    handler = handler[:handler.index("};")]
    assert "this.dataset.share" in handler
    assert "data.distance_km !== undefined" in handler  # an Event is never mistaken for run data


def test_share_card_is_the_flat_run_card_with_real_splits_only():
    content = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    js = (STATIC_JS_DIR / "live_run_tracker.js").read_text(encoding="utf-8")
    render = content[content.index('id="shareCardRender"'):content.index("Notification Mobile Backdrop")]

    # Same pieces as the run card: type dot + zone, stats, splits, Rumi note.
    for marker in ('id="sc-runtype-dot"', 'id="sc-zone"', 'Avg pace', 'id="sc-splits"', 'Rumi notes'):
        assert marker in render, marker
    # The old neon look is gone.
    assert "radial-gradient" not in render
    assert "drop-shadow" not in render
    assert "rgba(0,242,255" not in render

    # Splits come from the live tracker's notes line, never invented.
    assert "window.RRParseSavedSplits = parseSavedSplits" in js
    assert "window.RRParseSavedSplits" in content
    assert '"notes": r["notes"]' in content      # server-rendered cards
    assert 'notes: r.notes || ""' in content     # "Load more" cards


def test_share_card_always_shows_the_fastest_split_in_red():
    content = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    fn = content[content.index("function renderShareSplits"):content.index("function openShareCard")]
    assert "#EF4444" in fn
    assert "keep.add(f)" in fn  # a truncated table still includes the fastest km


def test_share_card_has_three_swipeable_formats():
    content = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    render = content[content.index('id="shareCardRender"'):content.index("Notification Mobile Backdrop")]

    # One off-screen 1080x1920 root per format: Card, Poster, Stack.
    assert render.count("width:1080px; height:1920px;") == 3
    for label in ("Format 2: Poster", "Format 3: Stack"):
        assert label in render
    # The new formats keep clear of the old neon look as well.
    assert "radial-gradient" not in render and "drop-shadow" not in render

    # Picker: tabs + scroll-snap carousel, wired through the CSP-safe dispatcher.
    assert content.count('data-action="pickShareStyle"') == 3
    assert "window.RR_ACTIONS.pickShareStyle" in content
    assert "scroll-snap-type: x mandatory" in content
    assert "const SHARE_STYLES = [" in content
    for key in ("'card'", "'poster'", "'stack'"):
        assert key in content

    # Download/Share act on the format on screen, and the choice is remembered.
    assert "_shareCardBlobs[currentShareIndex()]" in content
    assert "rr_share_style" in content
    assert "_shareCardBlob " not in content and "_shareCardBlob;" not in content  # old single-blob state is gone
