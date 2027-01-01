"""Template text together with the dashboard CSS and JS files it loads."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD = {
    "index.html": ("css/dashboard/*.css", "js/dashboard/*.js"),
    "_live_run_modal.html": ("css/dashboard/live-run.css",),
    "_trail_share_modal.html": ("css/dashboard/trail-share.css",),
}


def page_source(path):
    path = Path(path)
    parts = [path.read_text(encoding="utf-8", errors="replace")]
    for pattern in DASHBOARD.get(path.name, ()):
        parts += [f.read_text(encoding="utf-8") for f in sorted((ROOT / "static").glob(pattern))]
    return "\n".join(parts)
