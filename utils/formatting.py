"""How runs are written for people: pace and time as minutes:seconds, never decimals."""

from datetime import date, datetime

BLANK = "--:--"


def _total_seconds(minutes):
    try:
        minutes = float(minutes)
    except (TypeError, ValueError):
        return None
    if not 0 < minutes < float("inf"):
        return None
    return int(minutes * 60 + 0.5)


def format_pace(min_per_km):
    """6.358 -> '6:21'"""
    total = _total_seconds(min_per_km)
    if total is None:
        return BLANK
    return f"{total // 60}:{total % 60:02d}"


def format_duration(minutes):
    """40.69 -> '40:41', 125.5 -> '2:05:30'"""
    total = _total_seconds(minutes)
    if total is None:
        return BLANK
    hours, rest = divmod(total, 3600)
    if hours:
        return f"{hours}:{rest // 60:02d}:{rest % 60:02d}"
    return f"{rest // 60}:{rest % 60:02d}"


def format_run_day(value):
    """'2026-12-17' -> 'Thu, 17 Dec'; other years keep the year: '17 Dec 2025'"""
    try:
        day = datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return str(value or "")
    if day.year == date.today().year:
        return f"{day:%a}, {day.day} {day:%b}"
    return f"{day.day} {day:%b} {day.year}"


def format_run_pace(run):
    """Pace from the run's own time and distance; the stored pace is already rounded."""
    try:
        return format_pace(float(run["time_min"]) / float(run["distance_km"]))
    except (TypeError, ValueError, ZeroDivisionError):
        return BLANK
