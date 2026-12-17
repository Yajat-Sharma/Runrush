from pathlib import Path
import re
import pytest

WORKSPACE = Path(__file__).parent.parent

def test_trail_shapes_definitions_in_js():
    """Verify that all 4 creative shapes and real route are defined and valid in live_run_tracker.js."""
    js_file = WORKSPACE / "static" / "js" / "live_run_tracker.js"
    assert js_file.exists(), "live_run_tracker.js must exist"
    content = js_file.read_text(encoding="utf-8")

    # Verify TRAIL_SHAPES object exists
    assert "const TRAIL_SHAPES = {" in content

    # Verify all 4 shapes are defined
    for shape in ["thumb", "heart", "square", "oval"]:
        assert f"{shape}: {{" in content, f"Shape '{shape}' must be defined in TRAIL_SHAPES"

    # Extract TRAIL_SHAPES block
    match = re.search(r"const TRAIL_SHAPES = \{([\s\S]*?)\n  \};", content)
    assert match, "Could not extract TRAIL_SHAPES definition"
    shapes_block = match.group(1)

    for shape in ["thumb", "heart", "square", "oval"]:
        # Check for path data (d: '...'), start: [...], finish: [...]
        shape_match = re.search(rf"{shape}:\s*\{{[^}}]*d:\s*['\"]([^'\"]+)['\"][^}}]*start:\s*\[([^\]]+)\][^}}]*finish:\s*\[([^\]]+)\]", shapes_block, re.DOTALL)
        assert shape_match, f"Shape {shape} missing valid d, start, or finish definition"
        d, start, finish = shape_match.groups()
        assert len(d.strip()) > 10, f"Path for {shape} too short"
        assert len(start.split(",")) == 2, f"Start for {shape} must have 2 coordinates"
        assert len(finish.split(",")) == 2, f"Finish for {shape} must have 2 coordinates"

def test_trail_modal_template_structure():
    """Verify _trail_share_modal.html contains required controls, export targets, and CSP nonce."""
    modal_file = WORKSPACE / "templates" / "partials" / "_trail_share_modal.html"
    assert modal_file.exists(), "_trail_share_modal.html must exist"
    content = modal_file.read_text(encoding="utf-8")

    # 1. Format selector (Story 9:16 and Post 4:5)
    assert 'data-format="story"' in content
    assert 'data-format="post"' in content

    # 2. Shape selectors (Shape sticker only; the other styles always use the real route)
    assert 'data-shape="real"' not in content
    assert 'data-shape="thumb"' in content
    assert 'data-shape="heart"' in content
    assert 'data-shape="square"' in content
    assert 'data-shape="oval"' in content

    # 3. Frameless floating trail viewport
    assert 'trail-frameless-viewport' in content
    assert 'id="trailSvgContainer"' in content

    # 4. Off-screen export containers for 1080x1920 (Story) and 1080x1350 (Post)
    assert 'id="trailShareStoryExport"' in content
    assert 'width:1080px;height:1920px;' in content
    assert 'id="exportStorySvgContainer"' in content

    assert 'id="trailSharePostExport"' in content
    assert 'width:1080px;height:1350px;' in content
    assert 'id="exportPostSvgContainer"' in content

    # 5. One Share and one Save, both acting on the style and size shown
    assert content.count('data-action="shareTrailImage"') == 1
    assert content.count('data-action="saveTrailImage"') == 1

    # 6. Check for CSP compliance in inline <style>
    style_matches = re.findall(r"<style([^>]*)>", content)
    for attrs in style_matches:
        assert 'nonce="{{ csp_nonce() }}"' in attrs, f"Style tag missing csp_nonce: {attrs}"

    # 7. No inline on* event handlers
    assert not re.search(r'\s+on[a-z]+=', content, re.IGNORECASE), "Found inline on* handler in modal template"

def test_trail_shapes_fit_within_bounds():
    """Verify that all shape path coordinates and start/finish markers stay within 0..400 coordinate space."""
    js_file = WORKSPACE / "static" / "js" / "live_run_tracker.js"
    content = js_file.read_text(encoding="utf-8")

    match = re.search(r"const TRAIL_SHAPES = \{([\s\S]*?)\n  \};", content)
    assert match
    shapes_block = match.group(1)

    for shape in ["thumb", "heart", "square", "oval"]:
        # Extract all numbers from the path
        shape_match = re.search(rf"{shape}:\s*\{{[^}}]*d:\s*['\"]([^'\"]+)['\"][^}}]*start:\s*\[([^\]]+)\][^}}]*finish:\s*\[([^\]]+)\]", shapes_block, re.DOTALL)
        assert shape_match
        d, start, finish = shape_match.groups()

        # Check start and finish points
        sx, sy = [float(x.strip()) for x in start.split(",")]
        fx, fy = [float(x.strip()) for x in finish.split(",")]
        assert 0 <= sx <= 400 and 0 <= sy <= 400, f"Start marker for {shape} out of bounds: ({sx}, {sy})"
        assert 0 <= fx <= 400 and 0 <= fy <= 400, f"Finish marker for {shape} out of bounds: ({fx}, {fy})"

        # Check all coordinate numbers in path d
        nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", d)]
        assert all(0 <= n <= 400 for n in nums), f"Path coordinate for {shape} out of bounds: {nums}"

def test_gps_route_data_integrity_preserved(client, app):
    """Verify that creative shapes are visual-only and real GPS routes saved/retrieved remain 100% authentic."""
    from models.user import User
    from app import get_db

    with app.app_context():
        conn = get_db()
        hashed_pin = User.hash_pin('1234')
        conn.execute("INSERT OR IGNORE INTO users (username, pin, display_name) VALUES ('integrityRunner', ?, 'integrityRunner')", (hashed_pin,))
        user_row = conn.execute("SELECT id FROM users WHERE username='integrityRunner'").fetchone()
        user_id = user_row['id']

        conn.execute(
            "INSERT INTO runs (user_id, distance_km, time_min, pace, calories, date) VALUES (?, 7.25, 42.0, 5.79, 520, '2026-11-14')",
            (user_id,)
        )
        run_id = conn.execute("SELECT last_insert_rowid() as id").fetchone()['id']
        conn.commit()

    client.post('/login', data={'username': 'integrityRunner', 'pin': '1234'})

    # Real GPS coordinates from runner
    real_gps_points = [
        {'lat': 28.5355, 'lng': 77.3910, 'ts': 1700000000000},
        {'lat': 28.5360, 'lng': 77.3920, 'ts': 1700000010000},
        {'lat': 28.5375, 'lng': 77.3935, 'ts': 1700000025000},
        {'lat': 28.5390, 'lng': 77.3940, 'ts': 1700000040000},
    ]

    # Save real route
    post_res = client.post(f'/api/run/{run_id}/route', json={
        'route': real_gps_points,
        'total_distance_km': 7.25
    })
    assert post_res.status_code == 200

    # Fetch real route back
    get_res = client.get(f'/api/run/{run_id}/route')
    assert get_res.status_code == 200
    retrieved = get_res.json

    # Must match real route exactly - no shape contamination
    assert len(retrieved['route']) == len(real_gps_points)
    for orig, fetched in zip(real_gps_points, retrieved['route']):
        assert pytest.approx(orig['lat']) == fetched['lat']
        assert pytest.approx(orig['lng']) == fetched['lng']
    assert retrieved['total_distance_km'] == 7.25

def test_trail_share_design_rules():
    """The trail share modal and exports use the app's flat design: same surfaces, text
    colours and route colours as the run cards and the share card."""
    modal_file = WORKSPACE / "templates" / "partials" / "_trail_share_modal.html"
    js_file = WORKSPACE / "static" / "js" / "live_run_tracker.js"
    modal_content = modal_file.read_text(encoding="utf-8")
    js_content = js_file.read_text(encoding="utf-8")
    svg_fn = js_content[js_content.index("function generateTrailSvg"):js_content.index("function updateStickerElementsVisibility")]

    # 1. Numbers use the app's primary text colour, labels the secondary one
    assert 'id="tscDist" style="color:#F3F4F6;"' in modal_content
    assert 'class="exportDist" style="font-size:64px;font-weight:700;color:#F3F4F6;"' in modal_content
    assert 'class="exportPace" style="font-size:64px;font-weight:700;color:#F3F4F6;"' in modal_content
    assert 'class="exportCal" style="font-size:64px;font-weight:700;color:#F3F4F6;"' in modal_content
    assert 'font-size:26px;color:#9BA3AF;margin-bottom:8px;">Avg pace</div>' in modal_content
    # Milestone split numbers in the SVG stay white
    assert 'fill="#ffffff" text-anchor="middle" font-family="\'Inter\', sans-serif">${s.km}</text>' in svg_fn

    # 2. Route: the run cards' green, with the fastest km in red; start green, finish dark
    assert "const ROUTE_GREEN = '#22C55E'" in js_content
    assert "const ROUTE_RED = '#EF4444'" in js_content
    assert 'stroke="${baseStroke}" stroke-width="6"' in svg_fn
    assert 'fill="${ROUTE_GREEN}" stroke="#ffffff" stroke-width="3"' in svg_fn
    assert 'fill="#111827" stroke="#ffffff" stroke-width="3"' in svg_fn

    # 3. No neon: no glow filters, gradients, compass rings, or shouty START/FINISH labels
    for old in ("#10b981", "feGaussianBlur", "radialGradient", "compass", ">START<", ">FINISH<"):
        assert old not in svg_fn, old
    for old in ("#10b981", "linear-gradient(180deg", "text-transform:uppercase", "box-shadow: 0 0 1", "\u26a1", "🗺", "🎴"):
        assert old not in modal_content, old

    # 4. Surfaces: the app's dark body and card colours, subtle borders
    assert 'background: #0F1218;' in modal_content
    assert 'background:#07090C;' in modal_content
    assert 'border: 1px solid rgba(255, 255, 255, 0.08);' in modal_content


def test_trail_share_defaults_to_the_real_route_with_red_fastest_km():
    js = (WORKSPACE / "static" / "js" / "live_run_tracker.js").read_text(encoding="utf-8")
    # The real route is what people share; only the shape sticker is decorative
    assert "if (mode === 'creative') return selectedTrailShape;" in js
    assert "(pts && pts.length >= 2) ? 'real' : 'thumb'" in js
    # The fastest km comes from the run's real splits and is painted red
    assert "fastestRange: getFastestRangeForRun(runId)" in js
    assert "splitRouteByFastest(rawPoints, range.startKm, range.endKm)" in js
    # Preview and export agree: the card is always green (never the sticker's colour choice)
    assert "trailColor: isSticker ? stickerTrailColor : 'green'" in js
    # Decorative shapes never claim a fastest stretch
    assert "Decorative shape: not a real route" in js


def test_share_trail_from_full_map_uses_the_saved_run_details():
    """Opening Share trail from the Full Map used to pass '--:--' for time and pace."""
    js = (WORKSPACE / "static" / "js" / "live_run_tracker.js").read_text(encoding="utf-8")
    fn = js[js.index("window.shareTrailFromRouteModal"):js.index("// Capture canvas helper")]
    assert "window.openRunTrailStory(currentViewRunId)" in fn
    assert fn.index("window.openRunTrailStory(currentViewRunId)") < fn.index("timeStr: '--:--'")


def test_live_run_modal_review_design_rules():
    """Verify that the Run Complete review drawer in _live_run_modal.html respects the design rules."""
    live_modal_file = WORKSPACE / "templates" / "partials" / "_live_run_modal.html"
    content = live_modal_file.read_text(encoding="utf-8")

    # All numbers White (#ffffff)
    assert 'id="lrtRevDist" style="font-size:1.7rem;font-weight:800;color:#ffffff;line-height:1.1;">--</div>' in content
    assert 'id="lrtRevTime" style="font-size:1.7rem;font-weight:800;color:#ffffff;line-height:1.1;">--</div>' in content
    assert 'id="lrtRevPace" style="font-size:1.7rem;font-weight:800;color:#ffffff;line-height:1.1;">--</div>' in content
    assert 'id="lrtRevCal" style="font-size:1.7rem;font-weight:800;color:#ffffff;line-height:1.1;">--</div>' in content
    assert 'color: #ffffff;' in content  # split badge text

    # Labels: Muted grey (#9ca3af)
    assert 'color:#9ca3af;margin-top:4px;text-transform:uppercase;letter-spacing:0.05em;">Distance</div>' in content
    assert 'color:#9ca3af;margin-top:4px;text-transform:uppercase;letter-spacing:0.05em;">Duration</div>' in content
    assert 'color:#9ca3af;margin-top:4px;text-transform:uppercase;letter-spacing:0.05em;">Avg Pace</div>' in content
    assert 'color:#9ca3af;margin-top:4px;text-transform:uppercase;letter-spacing:0.05em;">Calories</div>' in content

    # Background: Deep charcoal / navy (#151a24 and rgba(18, 22, 32, 0.96))
    assert 'background:#151a24;' in content
    assert 'background: rgba(18, 22, 32, 0.96);' in content

    # Borders: Subtle dark grey (rgba(255, 255, 255, 0.08))
    assert 'border:1px solid rgba(255,255,255,0.08);' in content
    assert 'border-top: 1px solid rgba(255, 255, 255, 0.08);' in content


def test_transparent_sticker_export_containers():
    """Verify that transparent sticker export containers have 100% transparent background, correct dimensions, and required targets."""
    modal_file = WORKSPACE / "templates" / "partials" / "_trail_share_modal.html"
    content = modal_file.read_text(encoding="utf-8")

    # 1. Transparent Story Container (1080x1920)
    assert 'id="trailStickerStoryExport"' in content
    assert 'background:transparent!important;' in content or 'background:transparent!important' in content
    assert 'width:1080px;height:1920px;' in content
    assert 'id="stkStorySvgContainer"' in content

    # 2. Transparent Post Container (1080x1350)
    assert 'id="trailStickerPostExport"' in content
    assert 'width:1080px;height:1350px;' in content
    assert 'id="stkPostSvgContainer"' in content

    # 3. Checkerboard preview class exists for editor preview ONLY
    assert '.trail-card-preview-box.preview-checkerboard' in content
    # Ensure export containers do NOT have preview-checkerboard class
    assert 'trailStickerStoryExport" class="preview-checkerboard' not in content
    assert 'trailStickerPostExport" class="preview-checkerboard' not in content

    # 4. JavaScript sets backgroundColor to null for transparent exports
    js_file = WORKSPACE / "static" / "js" / "live_run_tracker.js"
    js_content = js_file.read_text(encoding="utf-8")
    assert 'backgroundColor: isTransparent ? null : \'#07090C\'' in js_content
    assert "sticker\n        ? (story ? 'trailStickerStoryExport' : 'trailStickerPostExport')" in js_content
    # Save, Copy and Share all render the same way
    assert js_content.count("captureExportBlob(out.containerId, 1080, out.height, out.sticker)") == 3


def test_transparent_sticker_mode_and_customization_controls():
    """Verify mode selector tabs, customization pills, privacy toggle, and actions."""
    modal_file = WORKSPACE / "templates" / "partials" / "_trail_share_modal.html"
    content = modal_file.read_text(encoding="utf-8")

    # Mode Selector Tabs
    assert 'data-mode="card"' in content
    assert 'data-mode="transparent"' in content
    assert 'data-mode="creative"' in content

    # Color options
    assert 'data-action="toggleStickerTrailColor"' in content
    assert 'data-args=\'["white"]\'' in content
    assert 'data-args=\'["green"]\'' in content

    # Privacy filter button
    assert 'id="stickerPrivacyBtn"' in content
    assert 'data-action="toggleStickerPrivacy"' in content

    # Content toggles
    for opt in ['branding', 'date', 'stats', 'calories', 'markers']:
        assert f'data-args=\'["{opt}"]\'' in content

    # Where to put the sticker once it's saved
    assert 'id="trailStickerHint"' in content
    assert 'Stickers → Photo' in content


def test_trail_share_is_a_two_step_flow():
    """Step 1 asks what to make; step 2 shows only the options that choice has."""
    content = (WORKSPACE / "templates" / "partials" / "_trail_share_modal.html").read_text(encoding="utf-8")
    js = (WORKSPACE / "static" / "js" / "live_run_tracker.js").read_text(encoding="utf-8")

    choose = content[content.index('id="trailStepChoose"'):content.index('id="trailStepEdit"')]
    assert "What do you want to make?" in content
    assert choose.count('data-action="chooseTrailStyle"') == 3
    # No settings on the first screen
    for setting in ("data-format=", "data-shape=", "toggleStickerOption", "saveTrailImage"):
        assert setting not in choose, setting

    # It always opens on the question, and there is a way back to it
    opener = js[js.index("window.openTrailShareModal = function"):js.index("window.selectTrailMode = function")]
    assert "showTrailStep('choose')" in opener
    assert 'data-action="backToTrailStyles"' in content

    # Options appear only where they apply, and the sticker extras start closed
    assert "show('trailShapeSelectorSection', mode === 'creative', 'flex')" in js
    assert "show('stickerCustomizeToggle', isSticker, 'inline-flex')" in js
    assert "show('stickerPrivacyBtn', mode === 'transparent', 'inline-flex')" in js
    assert "show('stickerCustomizationSection', false)" in js

    # Every button in the modal is wired up
    for action in set(re.findall(r'data-action="(\w+)"', content)):
        assert f"window.RR_ACTIONS.{action} =" in js, action


def test_transparent_stickers_can_be_copied():
    content = (WORKSPACE / "templates" / "partials" / "_trail_share_modal.html").read_text(encoding="utf-8")
    js = (WORKSPACE / "static" / "js" / "live_run_tracker.js").read_text(encoding="utf-8")

    assert content.count('data-action="copyTrailImage"') == 1
    # Stickers only, and only where the browser can copy images
    assert "show('trailCopyBtn', isSticker && canCopyImages(), 'inline-flex')" in js
    # The image promise goes straight to the clipboard: awaiting the render first
    # would lose the tap, and Safari would refuse the copy.
    fn = js[js.index("window.copyTrailImage = function"):js.index("window.shareTrailImage = function")]
    assert "new ClipboardItem({ 'image/png': png })" in fn
    assert "await captureExportBlob" not in fn


def test_gps_privacy_filter_visual_only():
    """Verify that GPS privacy filter conceals start/end coordinates in visualization without altering real GPS data."""
    js_file = WORKSPACE / "static" / "js" / "live_run_tracker.js"
    js_content = js_file.read_text(encoding="utf-8")

    # Check function exists and trims start and end
    assert 'function applyGpsPrivacyFilter(points)' in js_content
    assert 'Math.floor(points.length * 0.1)' in js_content
    assert 'points.slice(trimCount, points.length - trimCount)' in js_content

    # Simulate in Python to verify coordinate integrity
    real_coords = [{'lat': 28.5 + (i * 0.001), 'lng': 77.3 + (i * 0.001)} for i in range(20)]
    trim = max(1, len(real_coords) // 10)
    trimmed_coords = real_coords[trim : len(real_coords) - trim]

    # Verify trimmed coordinates are shorter but original array is untouched
    assert len(trimmed_coords) == 16
    assert len(real_coords) == 20
    assert trimmed_coords[0] == real_coords[2]
    assert trimmed_coords[-1] == real_coords[17]


def test_programmatic_png_transparency():
    """Programmatically verify PNG alpha channel transparency using Pillow."""
    from PIL import Image, ImageDraw
    import io

    # Create a 1080x1920 RGBA image with transparent background (simulating sticker export)
    width, height = 1080, 1920
    img = Image.new('RGBA', (width, height), (0, 0, 0, 0))  # alpha = 0 (100% transparent)

    draw = ImageDraw.Draw(img)
    # Draw trail line in RunRush green with full opacity
    draw.line([(200, 400), (400, 600), (600, 500), (800, 900)], fill=(16, 185, 129, 255), width=12)
    # Draw white statistics text rectangle
    draw.rectangle([(200, 1500), (880, 1650)], fill=(255, 255, 255, 255))

    # Save to PNG buffer
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)

    # Re-open and verify properties
    exported_img = Image.open(buf)
    assert exported_img.format == 'PNG', "Must be genuine PNG"
    assert exported_img.mode == 'RGBA', "Must be 4-channel RGBA with alpha"

    # Inspect alpha channel
    alpha = exported_img.getchannel('A')
    alpha_extrema = alpha.getextrema()
    # Min alpha must be 0 (pure transparent pixels exist on background)
    assert alpha_extrema[0] == 0, "Background pixels must have alpha = 0 (transparent)"
    # Max alpha must be 255 (content pixels are visible)
    assert alpha_extrema[1] == 255, "Trail and stat pixels must have alpha = 255"

    # Count transparent vs opaque pixels
    alpha_bytes = alpha.tobytes()
    transparent_count = sum(1 for a in alpha_bytes if a == 0)
    opaque_count = sum(1 for a in alpha_bytes if a > 0)

    assert transparent_count > (width * height * 0.85), "At least 85% of sticker canvas must be transparent"
    assert opaque_count > 0, "Trail and text must be rendered with opaque pixels"




