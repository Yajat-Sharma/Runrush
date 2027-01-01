"""Reading a Strava CSV export into runs to preview."""

import csv
import io
import re
from datetime import date, datetime

from db import get_db
from services.run_service import calc_stats
from services.streak_service import parse_date_val


def parse_duration_str(dur_str):
    if not dur_str:
        return None
    dur_str = str(dur_str).strip()
    if ':' in dur_str:
        parts = dur_str.split(':')
        try:
            if len(parts) == 3:
                h, m, s = float(parts[0]), float(parts[1]), float(parts[2])
                return round(h * 60.0 + m + s / 60.0, 2)
            elif len(parts) == 2:
                m, s = float(parts[0]), float(parts[1])
                return round(m + s / 60.0, 2)
        except ValueError:
            return None
    try:
        val = float(dur_str.replace(',', ''))
        if val <= 0:
            return None
        if val > 300: # given in seconds
            return round(val / 60.0, 2)
        return round(val, 2)
    except ValueError:
        return None


def parse_distance_str(dist_str):
    if not dist_str:
        return None
    dist_str_clean = str(dist_str).strip().lower()
    is_miles = 'mi' in dist_str_clean or 'mile' in dist_str_clean
    num_str = re.sub(r'[^\d\.]', '', dist_str_clean)
    try:
        val = float(num_str)
        if val <= 0:
            return None
        if is_miles:
            return round(val * 1.60934, 2)
        if val > 150: # distance given in meters
            return round(val / 1000.0, 2)
        return round(val, 2)
    except ValueError:
        return None


def parse_strava_date(date_raw):
    if not date_raw:
        return None
    date_raw = str(date_raw).strip()
    d = parse_date_val(date_raw)
    if d:
        return d.strftime("%Y-%m-%d")
    
    strava_formats = [
        "%b %d, %Y, %I:%M:%S %p",
        "%b %d, %Y, %I:%M %p",
        "%b %d, %Y",
        "%d %b %Y, %H:%M:%S",
        "%d %b %Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d"
    ]
    for fmt in strava_formats:
        try:
            dt = datetime.strptime(date_raw, fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def parse_strava_csv(csv_text, user_id, user_weight):
    si = io.StringIO(csv_text)
    try:
        reader = csv.DictReader(si)
    except Exception:
        raise ValueError("Invalid CSV file structure")

    if not reader.fieldnames:
        raise ValueError("CSV file is empty or has no header row")

    def _norm_col(name):
        # Normalize header names so both "activity date" (spaces) and
        # "activity_date" (underscores, as in real Strava exports) match.
        return name.strip().lower().replace("_", " ")

    headers_lower = {_norm_col(fn): fn for fn in reader.fieldnames if fn}

    def find_col(candidates):
        for c in candidates:
            key = _norm_col(c)
            if key in headers_lower:
                return headers_lower[key]
        return None

    date_col = find_col(["activity date", "date", "start time", "activity date/time"])
    dist_col = find_col(["distance", "distance (km)", "distance (m)", "distance_km"])
    time_col = find_col(["moving time", "elapsed time", "time (min)", "duration", "time", "time_min"])
    type_col = find_col(["activity type", "type", "sport", "run_type"])
    name_col = find_col(["activity name", "title", "name"])
    desc_col = find_col(["activity description", "description", "notes"])

    if not date_col or not dist_col or not time_col:
        cols_summary = ", ".join(reader.fieldnames[:6]) if reader.fieldnames else "none"
        raise ValueError(
            "Missing required columns in CSV. File must contain Date, Distance, and Duration/Time columns. "
            f"Found columns: {cols_summary}"
        )

    valid_runs = []
    duplicates = []
    skipped_non_run = []
    invalids = []
    seen_in_import = set()

    conn = get_db()
    existing_rows = conn.execute(
        "SELECT date, distance_km, time_min FROM runs WHERE user_id = ?",
        (user_id,)
    ).fetchall()
    conn.close()

    existing_runs_list = []
    for er in existing_rows:
        existing_runs_list.append((
            str(er['date'])[:10],
            float(er['distance_km']),
            float(er['time_min'])
        ))

    row_index = 0
    running_activities = {"run", "trail run", "virtual run", "treadmill", "race", "running"}

    for raw_row in reader:
        row_index += 1
        
        act_name = (raw_row.get(name_col) or "").strip() if name_col else ""
        act_desc = (raw_row.get(desc_col) or "").strip() if desc_col else ""
        act_type_raw = (raw_row.get(type_col) or "").strip() if type_col else ""
        act_type_clean = act_type_raw.lower()

        notes_parts = [p for p in [act_name, act_desc] if p]
        notes = " - ".join(notes_parts)[:500] or "Imported from Strava"

        is_run = False
        if act_type_clean in running_activities:
            is_run = True
        elif not act_type_raw and ("run" in act_name.lower() or "jog" in act_name.lower()):
            is_run = True
        elif not type_col:
            is_run = True

        if not is_run:
            skipped_non_run.append({
                "row": row_index,
                "name": act_name or f"Row {row_index}",
                "type": act_type_raw or "Non-run",
                "reason": f"Non-running activity ({act_type_raw or 'Other'})"
            })
            continue

        date_str = parse_strava_date(raw_row.get(date_col))
        if not date_str:
            invalids.append({
                "row": row_index,
                "name": act_name or f"Row {row_index}",
                "reason": f"Invalid date: '{raw_row.get(date_col)}'"
            })
            continue

        try:
            r_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            if r_date > date.today():
                invalids.append({
                    "row": row_index,
                    "name": act_name or f"Row {row_index}",
                    "reason": f"Future date not allowed: '{date_str}'"
                })
                continue
        except ValueError:
            invalids.append({
                "row": row_index,
                "name": act_name or f"Row {row_index}",
                "reason": f"Invalid date format: '{date_str}'"
            })
            continue

        distance_km = parse_distance_str(raw_row.get(dist_col))
        if not distance_km or distance_km <= 0:
            invalids.append({
                "row": row_index,
                "name": act_name or f"Row {row_index}",
                "reason": f"Invalid distance: '{raw_row.get(dist_col)}'"
            })
            continue
        if distance_km > 1000:
            invalids.append({
                "row": row_index,
                "name": act_name or f"Row {row_index}",
                "reason": f"Distance cannot exceed 1000 km (Found: {distance_km} km)"
            })
            continue

        time_min = parse_duration_str(raw_row.get(time_col))
        if not time_min or time_min <= 0:
            invalids.append({
                "row": row_index,
                "name": act_name or f"Row {row_index}",
                "reason": f"Invalid duration: '{raw_row.get(time_col)}'"
            })
            continue

        pace_val = time_min / distance_km
        if pace_val < 2.0 or pace_val > 30.0:
            invalids.append({
                "row": row_index,
                "name": act_name or f"Row {row_index}",
                "reason": f"Unrealistic pace ({pace_val:.2f} min/km)"
            })
            continue

        pace, calories = calc_stats(distance_km, time_min, user_weight)

        lower_notes = notes.lower()
        if "race" in lower_notes or "marathon" in lower_notes:
            run_type = "race"
        elif "interval" in lower_notes or "workout" in lower_notes or "reps" in lower_notes:
            run_type = "interval"
        elif "tempo" in lower_notes or "threshold" in lower_notes:
            run_type = "tempo"
        elif "long" in lower_notes or distance_km >= 15.0:
            run_type = "long"
        else:
            run_type = "easy"

        is_dup = False
        for ex_date, ex_dist, ex_time in existing_runs_list:
            if ex_date == date_str and abs(ex_dist - distance_km) < 0.05 and abs(ex_time - time_min) < 0.5:
                is_dup = True
                break

        dup_key = (date_str, round(distance_km, 2), round(time_min, 1))
        if dup_key in seen_in_import:
            is_dup = True

        run_item = {
            "date": date_str,
            "distance": distance_km,
            "time": time_min,
            "pace": pace,
            "calories": calories,
            "run_type": run_type,
            "notes": notes,
            "name": act_name or f"{distance_km} km Run"
        }

        if is_dup:
            duplicates.append(run_item)
        else:
            seen_in_import.add(dup_key)
            valid_runs.append(run_item)

    return {
        "total_rows": row_index,
        "valid_count": len(valid_runs),
        "skipped_non_run_count": len(skipped_non_run),
        "duplicate_count": len(duplicates),
        "invalid_count": len(invalids),
        "valid_runs": valid_runs,
        "duplicates": duplicates,
        "skipped": skipped_non_run,
        "invalids": invalids
    }
