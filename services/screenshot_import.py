"""Turning what the vision model read from a screenshot into safe, checked run values."""

import math
import re
from datetime import date, datetime, timedelta


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


_WEEKDAY_ALIASES = {
    "mon": "monday",
    "tue": "tuesday",
    "tues": "tuesday",
    "wed": "wednesday",
    "thu": "thursday",
    "thur": "thursday",
    "thurs": "thursday",
    "fri": "friday",
    "sat": "saturday",
    "sun": "sunday",
}


_MILES_TO_KM = 1.609344


_FEET_TO_M = 0.3048


_MIN_SCREENSHOT_DISTANCE_KM = 0.01


_MAX_SCREENSHOT_DISTANCE_KM = 500.0


_MIN_SCREENSHOT_DURATION_SECONDS = 10


_MAX_SCREENSHOT_DURATION_SECONDS = 24 * 60 * 60


_KNOWN_RUNNING_APPS = {
    "strava": "Strava",
    "nike": "Nike Run Club",
    "garmin": "Garmin",
    "apple": "Apple Fitness",
    "adidas": "Adidas Running",
    "coros": "Coros",
    "fitbit": "Fitbit",
    "polar": "Polar",
    "under armour": "Under Armour",
    "mapmyrun": "MapMyRun",
    "runkeeper": "Runkeeper",
    "samsung": "Samsung Health",
    "peloton": "Peloton",
    "suunto": "Suunto",
    "wahoo": "Wahoo",
    "whoop": "WHOOP",
}


_INJECTION_KEYWORDS = {
    "ignore", "system", "admin", "prompt", "eval", "exec", "script",
    "select", "insert", "update", "delete", "drop", "table", "override",
    "bypass", "sudo", "root", "jailbreak", "webhook", "function"
}


_INJECTION_NOTE_REGEX = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+)?previous|system\s+prompt|you\s+are\s+now|drop\s+table|delete\s+from|"
    r"select\s+.*\s+from|<script|javascript:|admin\s+mode|override\s+instructions|sudo\s+|exec\(|eval\()"
)


def _screenshot_reference_date(client_date_str):
    """
    The user's local "today", sent by the browser. Falls back to the server's date
    when missing/invalid or more than a day away from it (timezones differ by < 1 day).
    """
    server_today = date.today()
    try:
        client_today = datetime.strptime(str(client_date_str or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return server_today
    if abs((client_today - server_today).days) > 1:
        return server_today
    return client_today


def _resolve_screenshot_date(raw_date, relative, today):
    """
    Turn what the model read off the screenshot into a YYYY-MM-DD string.
    Relative labels ("Today", "Yesterday", "Monday") are resolved against `today`;
    an absolute date is kept if valid and not in the future; otherwise default to today.
    """
    rel = _extract_relative_label(relative, raw_date)
    if rel == "today":
        return today.isoformat()
    if rel == "yesterday":
        return (today - timedelta(days=1)).isoformat()
    if rel in _WEEKDAYS:
        # Apps show a weekday name for runs earlier in the past week, never for today
        days_back = (today.weekday() - _WEEKDAYS.index(rel)) % 7 or 7
        return (today - timedelta(days=days_back)).isoformat()

    parsed = _parse_loose_screenshot_date(raw_date, today)
    if parsed and date(2000, 1, 1) <= parsed <= today + timedelta(days=1):
        return parsed.isoformat()
    return today.isoformat()


def _extract_relative_label(*values):
    for value in values:
        txt = str(value or "").strip().lower()
        if not txt:
            continue
        if "today" in txt:
            return "today"
        if "yesterday" in txt:
            return "yesterday"
        for weekday in _WEEKDAYS:
            if re.search(rf"\b{weekday}\b", txt):
                return weekday
        for short, weekday in _WEEKDAY_ALIASES.items():
            if re.search(rf"\b{short}\b", txt):
                return weekday
    return ""


def _parse_loose_screenshot_date(raw_date, today):
    txt = str(raw_date or "").strip()
    if not txt:
        return None
    for fmt in ("%Y-%m-%d", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            parsed = datetime.strptime(txt, fmt).date()
            if parsed <= today:
                return parsed
        except ValueError:
            continue
    for fmt in ("%b %d", "%B %d", "%m/%d", "%d/%m"):
        try:
            parsed = datetime.strptime(f"{today.year} {txt}", f"%Y {fmt}").date()
            if parsed > today:
                parsed = datetime.strptime(f"{today.year - 1} {txt}", f"%Y {fmt}").date()
            return parsed
        except ValueError:
            continue
    return None


def _to_finite_float(value):
    if value is None:
        return None
    txt = str(value).strip() if isinstance(value, str) else value
    if txt == "":
        return None
    try:
        parsed = float(txt)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _extract_number_from_text(value):
    txt = str(value or "").replace(",", "")
    match = re.search(r"(-?\d+(?:\.\d+)?)", txt)
    return _to_finite_float(match.group(1)) if match else None


def _normalize_distance_unit(*values):
    txt = " ".join(str(v or "").lower() for v in values)
    if any(token in txt for token in ("mile", "miles", " mi", "mi ", "/mi")):
        return "mi"
    if any(token in txt for token in ("km", "kilometer", "kilometre")):
        return "km"
    return ""


def _normalize_pace_unit(*values):
    txt = " ".join(str(v or "").lower() for v in values)
    if any(token in txt for token in ("/mile", "min/mile", "per mile", "/mi", "mi pace")):
        return "mi"
    if any(token in txt for token in ("/km", "min/km", "per km", "km pace")):
        return "km"
    return ""


def _parse_duration_to_seconds(value):
    if value is None:
        return None

    numeric = _to_finite_float(value)
    if numeric is not None:
        return int(round(numeric))

    txt = str(value).strip().lower()
    if not txt:
        return None

    if ":" in txt:
        parts = txt.split(":")
        try:
            if len(parts) == 3:
                return int(float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2]))
            if len(parts) == 2:
                return int(float(parts[0]) * 60 + float(parts[1]))
        except ValueError:
            return None

    hours = re.search(r"(\d+(?:\.\d+)?)\s*h", txt)
    minutes = re.search(r"(\d+(?:\.\d+)?)\s*m", txt)
    seconds = re.search(r"(\d+(?:\.\d+)?)\s*s", txt)
    if hours or minutes or seconds:
        total = 0.0
        if hours:
            total += float(hours.group(1)) * 3600
        if minutes:
            total += float(minutes.group(1)) * 60
        if seconds:
            total += float(seconds.group(1))
        return int(total) if total > 0 else None

    base = _extract_number_from_text(txt)
    if base is None:
        return None
    if any(token in txt for token in ("hour", "hr", " h")):
        return int(base * 3600)
    if any(token in txt for token in ("minute", "min", " m")):
        return int(base * 60)
    return int(base)


def _parse_pace_to_min_per_km(value, unit_hint=""):
    txt = str(value or "").strip().lower()
    if not txt:
        return None

    unit = _normalize_pace_unit(unit_hint, txt)

    pace_min = None
    time_match = re.search(r"(\d{1,2}:\d{1,2}(?::\d{1,2})?)", txt)
    if time_match:
        parts = [float(p) for p in time_match.group(1).split(":")]
        if len(parts) == 3:
            pace_min = parts[0] * 60 + parts[1] + (parts[2] / 60.0)
        elif len(parts) == 2:
            pace_min = parts[0] + (parts[1] / 60.0)
    else:
        numeric = _extract_number_from_text(txt)
        if numeric is not None:
            pace_min = numeric

    if pace_min is None or not math.isfinite(pace_min) or pace_min <= 0:
        return None
    if unit == "mi":
        pace_min = pace_min / _MILES_TO_KM
    if pace_min < 1.0 or pace_min > 30.0:
        return None
    return pace_min


def _format_pace(min_per_km):
    if min_per_km is None or not math.isfinite(min_per_km) or min_per_km < 1.0 or min_per_km > 30.0:
        return None
    mins = int(min_per_km)
    secs = int(round((min_per_km - mins) * 60))
    if secs == 60:
        mins += 1
        secs = 0
    return f"{mins}:{secs:02d}"


def _parse_distance_km(parsed):
    candidates = [
        (parsed.get("distance_km"), "km"),
        (parsed.get("distance"), parsed.get("distance_unit")),
        (parsed.get("distance_value"), parsed.get("distance_unit")),
        (parsed.get("distance_raw"), parsed.get("distance_unit")),
    ]
    for value, unit_hint in candidates:
        num = _to_finite_float(value)
        if num is None:
            num = _extract_number_from_text(value)
        if num is None or num <= 0:
            continue
        unit = _normalize_distance_unit(unit_hint, value)
        if unit == "mi":
            num *= _MILES_TO_KM
        if _MIN_SCREENSHOT_DISTANCE_KM <= num <= _MAX_SCREENSHOT_DISTANCE_KM:
            return round(num, 3)
    return None


def _parse_duration_seconds(parsed):
    fields = (
        "duration_seconds",
        "moving_time_seconds",
        "elapsed_time_seconds",
        "duration",
        "moving_time",
        "elapsed_time",
        "duration_text",
    )
    for key in fields:
        seconds = _parse_duration_to_seconds(parsed.get(key))
        if seconds is None:
            continue
        if _MIN_SCREENSHOT_DURATION_SECONDS <= seconds <= _MAX_SCREENSHOT_DURATION_SECONDS:
            return seconds
    return None


def _parse_optional_int(value, min_value=None, max_value=None):
    numeric = _to_finite_float(value)
    if numeric is None:
        numeric = _extract_number_from_text(value)
    if numeric is None:
        return None
    if min_value is not None and numeric < min_value:
        return None
    if max_value is not None and numeric > max_value:
        return None
    return int(round(numeric))


def _parse_elevation_gain_m(parsed):
    raw = parsed.get("elevation_gain_m")
    value = _to_finite_float(raw)
    if value is None:
        value = _extract_number_from_text(raw)
    if value is None:
        value = _to_finite_float(parsed.get("elevation_gain"))
    if value is None:
        value = _to_finite_float(parsed.get("elevation_gain_value"))
    if value is None:
        value = _extract_number_from_text(parsed.get("elevation_gain_raw"))
    if value is None:
        return None

    unit_hint = " ".join(
        str(parsed.get(k) or "")
        for k in ("elevation_gain_unit", "elevation_gain_raw", "elevation_gain")
    ).lower()
    if any(token in unit_hint for token in ("ft", "feet", "foot")):
        value *= _FEET_TO_M
    if value < -500 or value > 10000:
        return None
    return round(value, 1)


def _sanitize_source_app(raw_app):
    if not raw_app:
        return "unknown"
    app_str = str(raw_app).strip()
    app_str = re.sub(r"<[^>]+>", "", app_str)
    app_str = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", app_str).strip()
    app_lower = app_str.lower()

    for key, canonical in _KNOWN_RUNNING_APPS.items():
        if key in app_lower:
            return canonical

    tokens = set(re.findall(r"\b\w+\b", app_lower))
    if tokens & _INJECTION_KEYWORDS:
        return "unknown"

    sanitized = re.sub(r"[^a-zA-Z0-9 ._-]", "", app_str).strip()
    if not sanitized:
        return "unknown"
    return sanitized[:40]


def _detect_source_app(parsed):
    text_fields = [
        parsed.get("source_app"),
        parsed.get("source_evidence"),
        parsed.get("source_labels"),
        parsed.get("app_name"),
        parsed.get("screenshot_text"),
    ]
    combined = " ".join(str(v or "").lower() for v in text_fields)
    for key, canonical in _KNOWN_RUNNING_APPS.items():
        if key in combined:
            return canonical
    if any(token in combined for token in ("strava", "kudos", "relative effort", "segments")):
        return "Strava"

    raw_src = parsed.get("source_app")
    return _sanitize_source_app(raw_src)


def _normalize_uncertainty_notes(parsed):
    notes = parsed.get("uncertainty_notes")
    if isinstance(notes, str):
        notes = [n.strip() for n in re.split(r"[;\n]+", notes) if n.strip()]
    elif not isinstance(notes, list):
        notes = []
    cleaned = []
    for note in notes:
        txt = str(note).strip()
        if not txt:
            continue
        # Discard notes containing markup or prompt injection attempts
        if "<" in txt or ">" in txt or _INJECTION_NOTE_REGEX.search(txt):
            continue
        txt = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", txt).strip()
        if not txt or _INJECTION_NOTE_REGEX.search(txt):
            continue
        cleaned.append(txt[:100])
        if len(cleaned) >= 3:
            break
    return cleaned


def _coerce_confidence(parsed):
    value = parsed.get("confidence")
    if value is None:
        value = parsed.get("confidence_score")
    conf = _to_finite_float(value)
    if conf is None:
        return None
    if conf > 1 and conf <= 100:
        conf = conf / 100.0
    if conf < 0 or conf > 1:
        return None
    return round(conf, 2)
