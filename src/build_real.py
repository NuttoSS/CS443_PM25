import argparse
import csv
import json
import math
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, time as datetime_time, timedelta, timezone
from pathlib import Path
import time
from time import monotonic
from zoneinfo import ZoneInfo

from scd import apply_station_snapshot

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "real"
WAREHOUSE = ROOT / "data" / "warehouse"
PROFILE_OUTPUT = Path(
    os.environ.get(
        "CS443_PROFILE_OUTPUT",
        str(ROOT / "data" / "processed" / "metadata"),
    )
)
DB_PATH = Path(
    os.environ.get("PM25_DB_PATH", str(WAREHOUSE / "pm25_real.db"))
).resolve()
LAST_OPENAQ_REQUEST = 0.0
for directory in (RAW, WAREHOUSE, PROFILE_OUTPUT):
    directory.mkdir(parents=True, exist_ok=True)


def load_env():
    import os

    env = dict(os.environ)
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env.setdefault(key.strip(), value.strip())
    return env


def get_json(url, headers=None, timeout=60):
    global LAST_OPENAQ_REQUEST
    request = urllib.request.Request(url, headers=headers or {})
    for attempt in range(4):
        if "api.openaq.org" in url:
            elapsed = monotonic() - LAST_OPENAQ_REQUEST
            if elapsed < 1.05:
                time.sleep(1.05 - elapsed)
            LAST_OPENAQ_REQUEST = monotonic()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and exc.code < 500 or attempt == 3:
                body = exc.read(500).decode("utf-8", "replace")
                raise RuntimeError(
                    f"GET {url} returned HTTP {exc.code}: {body}"
                ) from exc
            retry_after = exc.headers.get("Retry-After")
            delay = float(retry_after) if retry_after and retry_after.isdigit() else 10 * (2 ** attempt)
            time.sleep(delay)
        except urllib.error.URLError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def load_or_fetch_json(path, url, headers=None):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    payload = get_json(url, headers)
    save_json(path, payload)
    return payload


def chunks(start, end, days=30):
    current = datetime.strptime(start, "%Y-%m-%d").date()
    final = datetime.strptime(end, "%Y-%m-%d").date()
    while current <= final:
        chunk_end = min(current + timedelta(days=days - 1), final)
        yield current.isoformat(), chunk_end.isoformat()
        current = chunk_end + timedelta(days=1)


def time_period(hour):
    if 6 <= hour <= 11:
        return "Morning"
    if 12 <= hour <= 17:
        return "Afternoon"
    if 18 <= hour <= 23:
        return "Evening"
    return "Night"


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def append_csv(path, rows, fieldnames):
    exists = path.exists()
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        if not exists:
            writer.writeheader()
        writer.writerows(rows)


def write_csv(path, rows, fieldnames):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def source_file_dates(pattern):
    paths = list(RAW.glob(pattern))
    if not paths:
        return "Unavailable"
    dates = sorted(
        datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
        for path in paths
    )
    return dates[0] if dates[0] == dates[-1] else f"{dates[0]} to {dates[-1]}"


def save_gistda_province_snapshot(payload):
    observed_at = datetime.now().astimezone().isoformat(timespec="seconds")
    snapshot_path = RAW / f"gistda_pm25_by_province_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    save_json(snapshot_path, payload)

    data = payload.get("data", []) if isinstance(payload, dict) else []
    rows = []
    for province in data:
        value = province.get("pm25")
        if value is None:
            continue
        rows.append({
            "fetched_at": observed_at,
            "source_datetime": province.get("dt"),
            "province": province.get("pv_en") or province.get("pv_tn") or "Unknown",
            "province_th": province.get("pv_tn") or "",
            "pm25": value,
            "pm25_avg_24h": province.get("pm25Avg24hr"),
            "province_id": province.get("pv_idn"),
        })

    history_path = RAW / "gistda_province_history.csv"
    append_csv(
        history_path,
        rows,
        ["fetched_at", "source_datetime", "province", "province_th",
         "pm25", "pm25_avg_24h", "province_id"],
    )
    return len(rows), observed_at


def fetch_locations(headers, max_locations):
    locations = []
    page = 1
    while True:
        url = "https://api.openaq.org/v3/locations?" + urllib.parse.urlencode({
            "iso": "TH",
            "parameters_id": 2,
            "limit": 100,
            "page": page,
        })
        payload = get_json(url, headers)
        rows = payload.get("results", [])
        if not rows:
            break
        locations.extend(rows)
        if max_locations and len(locations) >= max_locations:
            locations = locations[:max_locations]
            break
        if len(rows) < 100:
            break
        page += 1
    return locations


def parse_measurement_time(record, timezone_name):
    period = record.get("period") or {}
    datetime_from = period.get("datetimeFrom") or {}
    local_value = datetime_from.get("local")
    if local_value:
        return datetime.fromisoformat(local_value)
    utc_value = datetime_from.get("utc") or (record.get("datetime") or {}).get("utc")
    if not utc_value:
        raise ValueError("Missing measurement timestamp")
    utc_time = datetime.fromisoformat(utc_value.replace("Z", "+00:00"))
    return utc_time.astimezone(ZoneInfo(timezone_name)).replace(tzinfo=None)


def utc_boundaries(start_date, end_date, timezone_name):
    zone = ZoneInfo(timezone_name)
    start = datetime.combine(
        datetime.strptime(start_date, "%Y-%m-%d").date(),
        datetime_time.min,
        tzinfo=zone,
    )
    end = datetime.combine(
        datetime.strptime(end_date, "%Y-%m-%d").date(),
        datetime_time(23, 59, 59),
        tzinfo=zone,
    )
    return (
        start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def location_admin(lat, lon, air_thai, fallback):
    closest = None
    closest_distance = float("inf")
    for row in air_thai.get("stations", []):
        try:
            station_lat = float(row["lat"])
            station_lon = float(row["long"])
        except (KeyError, TypeError, ValueError):
            continue
        mean_lat = math.radians((lat + station_lat) / 2)
        dx = (lon - station_lon) * math.cos(mean_lat) * 111.32
        dy = (lat - station_lat) * 111.32
        distance = math.sqrt(dx * dx + dy * dy)
        if distance < closest_distance:
            closest = row
            closest_distance = distance

    if closest and closest_distance <= 50:
        parts = [part.strip() for part in (closest.get("areaEN") or "").split(",")]
        if parts and parts[-1]:
            return parts[-1], parts[-2] if len(parts) > 1 else "Unknown"
    return fallback or "Unknown", "Unknown"


def parse_thai_date(value):
    day, month_name, year = [part.strip().replace(".", "") for part in value.split("-")]
    thai_months = {
        "มค": 1, "กพ": 2, "มีค": 3, "เมย": 4,
        "พค": 5, "มิย": 6, "กค": 7, "สค": 8,
        "กย": 9, "ตค": 10, "พย": 11, "ธค": 12,
    }
    year_number = int(year)
    if year_number < 100:
        year_number += 2500
    gregorian_year = year_number - 543
    month = thai_months.get(month_name)
    if month is None:
        raise ValueError(f"Unknown Thai month abbreviation: {month_name}")
    return datetime(gregorian_year, month, int(day)).date().isoformat()


def parse_optional_number(value):
    if value is None or not value.strip():
        return None
    try:
        return float(value)
    except ValueError:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", default="2025-12-31")
    parser.add_argument("--max-locations", type=int, default=50,
                        help="Maximum OpenAQ locations; 0 fetches all Thai locations")
    args = parser.parse_args()

    env = load_env()
    openaq_key = env.get("OPENAQ_API_KEY", "").strip()
    gistda_key = env.get("GISTDA_API_KEY", "").strip()
    if not openaq_key:
        raise SystemExit("Missing OPENAQ_API_KEY. Copy .env.example to .env and add the key.")

    openaq_headers = {"X-API-Key": openaq_key}
    locations = fetch_locations(openaq_headers, args.max_locations)

    profile = []
    for location in locations:
        sensors = [
            sensor for sensor in location.get("sensors", [])
            if sensor.get("parameter", {}).get("name") == "pm25"
        ]
        coordinates = location.get("coordinates") or {}
        profile.append({
            "location_id": location.get("id"),
            "name": location.get("name"),
            "locality": location.get("locality"),
            "timezone": location.get("timezone"),
            "latitude": coordinates.get("latitude"),
            "longitude": coordinates.get("longitude"),
            "pm25_sensor_ids": [sensor.get("id") for sensor in sensors],
        })
    profile_path = RAW / "openaq_location_profile.json"
    save_json(profile_path, {
        "period": [args.start, args.end],
        "location_count": len(locations),
        "locations": profile,
    })
    print(f"Found {len(locations)} Thai PM2.5 locations")
    print(f"Saved profile to {profile_path}")

    gistda_snapshot = {}
    gistda_headers = {}
    if gistda_key:
        gistda_headers = {
            "X-API-Key": gistda_key,
            "Authorization": f"Bearer {gistda_key}",
        }
    air_thai = {}
    try:
        gistda_snapshot = get_json(
            "https://pm25.gistda.or.th/rest/getPm25byProvince",
            gistda_headers,
        )
        save_json(RAW / "gistda_pm25_by_province.json", gistda_snapshot)
        province_count, fetched_at = save_gistda_province_snapshot(gistda_snapshot)
        print(f"Saved nationwide GISTDA snapshot: {province_count} provinces at {fetched_at}")
    except urllib.error.URLError as exc:
        print(f"GISTDA snapshot unavailable: {exc}")

    try:
        if locations:
            first = locations[0]
            coordinates = first.get("coordinates") or {}
            lat = coordinates.get("latitude")
            lon = coordinates.get("longitude")
            if lat is not None and lon is not None:
                air_thai = get_json(
                    "http://air4thai.pcd.go.th/forappV2/getAQI_JSON.php"
                )
                save_json(RAW / "air4thai_stations.json", air_thai)
    except urllib.error.URLError as exc:
        print(f"Air4Thai snapshot unavailable: {exc}")

    airthai_csv_path = RAW / "air4thai_pm25_aqi.csv"
    if not airthai_csv_path.exists():
        raise SystemExit(
            "Missing Air4Thai raw CSV. Download the listed CSV source to "
            "data/raw/real/air4thai_pm25_aqi.csv before running ETL."
        )
    with airthai_csv_path.open(encoding="utf-8-sig", newline="") as handle:
        airthai_csv_records = list(csv.DictReader(handle))

    if DB_PATH.exists():
        DB_PATH.unlink()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((ROOT / "sql" / "01_create_schema.sql").read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT INTO dim_source VALUES (?,?,?,?)",
        [
            (0, "Unknown", "Unknown", "ug/m3"),
            (1, "OpenAQ v3", "JSON API", "ug/m3"),
            (2, "Open-Meteo", "JSON API", "Metric"),
            (3, "Air4Thai", "JSON API", "ug/m3"),
            (4, "GISTDA", "JSON API", "ug/m3"),
        ],
    )
    conn.execute(
        "INSERT INTO dim_date VALUES (?,?,?,?,?,?)",
        (0, "1900-01-01", 1, 1, 1, 1900),
    )
    conn.execute(
        "INSERT INTO dim_time VALUES (?,?,?,?)",
        (-1, -1, -1, "Unknown"),
    )
    conn.execute(
        "INSERT INTO dim_location VALUES (?,?,?,?,?)",
        (0, "Unknown", "Unknown", None, None),
    )
    conn.execute(
        "INSERT INTO dim_weather VALUES (?,?,?,?,?)",
        (0, None, None, None, None),
    )
    for row_id, row in enumerate(gistda_snapshot.get("data", []), start=1):
        conn.execute(
            "INSERT INTO stg_gistda "
            "(staging_id,source_system,province_id,province,observed_at,pm25_value,pm25_avg_24h,raw_record) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (row_id, "GISTDA", str(row.get("pv_idn")),
             row.get("pv_en") or row.get("pv_tn"), row.get("dt"),
             row.get("pm25"), row.get("pm25Avg24hr"),
             json.dumps(row, ensure_ascii=False)),
        )
    for row_id, row in enumerate(air_thai.get("stations", []), start=1):
        last = row.get("AQILast") or {}
        pm25 = last.get("PM25") or {}
        province = (row.get("areaEN") or "").rsplit(",", 1)[-1].strip()
        observed_at = "T".join(
            part for part in (last.get("date"), last.get("time")) if part
        )
        conn.execute(
            "INSERT INTO stg_airthai "
            "(staging_id,source_system,station_id,province,observed_at,pm25_value,raw_record) "
            "VALUES (?,?,?,?,?,?,?)",
            (row_id, "Air4Thai", row.get("stationID"), province,
             observed_at, pm25.get("value"),
             json.dumps(row, ensure_ascii=False)),
        )
    for row_id, row in enumerate(airthai_csv_records, start=1):
        raw_date = row.get("วัน เดือน ปี") or ""
        report_date = None
        try:
            report_date = parse_thai_date(raw_date)
        except (TypeError, ValueError):
            pass

        conn.execute(
            "INSERT INTO stg_airthai_csv "
            "(staging_id,source_system,fiscal_year,report_date_text,report_date,"
            "pm25_value,aqi_value,unit,raw_record) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                row_id,
                "data.go.th Air4Thai CSV",
                parse_optional_number(row.get("ปีงบประมาณ")),
                raw_date,
                report_date,
                parse_optional_number(row.get("PM2_5")),
                parse_optional_number(row.get("AQI")),
                row.get("หน่วย PM2_5"),
                json.dumps(row, ensure_ascii=False),
            ),
        )

    for hour in range(24):
        conn.execute(
            "INSERT OR IGNORE INTO dim_time VALUES (?,?,?,?)",
            (hour, hour, 0, time_period(hour)),
        )
    date_cursor = datetime.strptime(args.start, "%Y-%m-%d").date()
    date_end = datetime.strptime(args.end, "%Y-%m-%d").date()
    while date_cursor <= date_end:
        date_key = int(date_cursor.strftime("%Y%m%d"))
        conn.execute(
            "INSERT OR IGNORE INTO dim_date VALUES (?,?,?,?,?,?)",
            (date_key, date_cursor.isoformat(), date_cursor.day, date_cursor.month,
             (date_cursor.month - 1) // 3 + 1, date_cursor.year),
        )
        date_cursor += timedelta(days=1)

    station_key = 1
    location_key = 1
    weather_key = 1
    fact_id = 1
    source_rows = 0
    loaded_rows = 0
    rejected_rows = 0
    source_pm25_total = 0.0
    weather_rows_seen = 0
    dq_failed = {f"DQ{i:02d}": 0 for i in range(1, 9)}
    dq_actions = {
        "DQ01": ("Completeness", "Quarantine PM2.5 NULL"),
        "DQ02": ("Validity", "Quarantine negative or nonnumeric PM2.5"),
        "DQ03": ("Uniqueness", "Keep first station-sensor-time record"),
        "DQ04": ("Validity", "Quarantine invalid or missing timestamp"),
        "DQ05": ("Consistency", "Convert supported units to ug/m3"),
        "DQ06": ("Accuracy", "Quarantine coordinates outside Thailand bounds"),
        "DQ07": ("Completeness", "Quarantine missing station or sensor ID"),
        "DQ08": ("Validity", "Quarantine out-of-range weather values"),
    }
    seen_measurements = set()
    normalized_csv = RAW / "openaq_pm25_normalized.csv"
    normalized_csv.unlink(missing_ok=True)

    try:
        for location in locations:
            coordinates = location.get("coordinates") or {}
            lat = coordinates.get("latitude")
            lon = coordinates.get("longitude")
            sensors = [
                sensor for sensor in location.get("sensors", [])
                if sensor.get("parameter", {}).get("name") == "pm25"
            ]
            if lat is None or lon is None or not sensors:
                continue

            sensor = sensors[0]
            sensor_id = sensor["id"]
            station_id = f"OA-{location['id']}-S{sensor_id}"
            province, district = location_admin(
                lat, lon, air_thai, location.get("locality")
            )
            timezone_name = location.get("timezone") or "Asia/Bangkok"
            ZoneInfo(timezone_name)
            conn.execute(
                "INSERT OR IGNORE INTO dim_location VALUES (?,?,?,?,?)",
                (location_key, province, district, lat, lon),
            )
            station_key = apply_station_snapshot(
                conn,
                station_id,
                location.get("name") or station_id,
                "Monitor",
                location_key,
                args.start,
            )

            weather_url = (
                "https://archive-api.open-meteo.com/v1/archive?"
                + urllib.parse.urlencode({
                    "latitude": lat,
                    "longitude": lon,
                    "start_date": args.start,
                    "end_date": args.end,
                    "hourly": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m",
                    "timezone": timezone_name,
                })
            )
            weather_payload = load_or_fetch_json(
                RAW / f"openmeteo_{station_id}_{args.start}_{args.end}.json",
                weather_url,
            )
            hourly = weather_payload.get("hourly", {})
            times = hourly.get("time", [])
            weather_keys = {}
            weather_indexes = {}
            weather_rows_seen += len(times)
            for index, weather_time in enumerate(times):
                values = (
                    hourly.get("temperature_2m", [None] * len(times))[index],
                    hourly.get("relative_humidity_2m", [None] * len(times))[index],
                    hourly.get("wind_speed_10m", [None] * len(times))[index],
                    hourly.get("precipitation", [None] * len(times))[index],
                )
                conn.execute(
                    "INSERT INTO dim_weather VALUES (?,?,?,?,?)",
                    (weather_key, *values),
                )
                conn.execute(
                    "INSERT INTO stg_weather "
                    "(staging_id,source_system,station_id,local_timestamp,temperature,humidity,"
                    "wind_speed,rainfall,raw_record) VALUES (?,?,?,?,?,?,?,?,?)",
                    (weather_key, "Open-Meteo", station_id, weather_time, *values,
                     json.dumps({
                         key: hourly.get(key, [None] * len(times))[index]
                         for key in ("temperature_2m", "relative_humidity_2m",
                                     "wind_speed_10m", "precipitation")
                     })),
                )
                weather_keys[weather_time] = weather_key
                weather_indexes[weather_time] = index
                weather_key += 1

            for chunk_start, chunk_end in chunks(args.start, args.end):
                datetime_from_utc, datetime_to_utc = utc_boundaries(
                    chunk_start, chunk_end, timezone_name
                )
                measurements_url = (
                    f"https://api.openaq.org/v3/sensors/{sensor_id}/hours?"
                    + urllib.parse.urlencode({
                        "datetime_from": datetime_from_utc,
                        "datetime_to": datetime_to_utc,
                        "limit": 1000,
                        "page": 1,
                    })
                )
                measurements_payload = load_or_fetch_json(
                    RAW / f"openaq_sensor_{sensor_id}_{chunk_start}_{chunk_end}_localday.json",
                    measurements_url,
                    openaq_headers,
                )
                normalized_rows = []
                for record in measurements_payload.get("results", []):
                    source_rows += 1
                    period = record.get("period") or {}
                    datetime_from = period.get("datetimeFrom") or {}
                    utc = datetime_from.get("utc") or (record.get("datetime") or {}).get("utc")
                    local = None
                    try:
                        local = parse_measurement_time(record, timezone_name)
                    except (TypeError, ValueError):
                        pass
                    parameter = record.get("parameter") or {}
                    raw_unit = parameter.get("units") or sensor.get("parameter", {}).get("units")
                    raw_value = record.get("value")
                    failures = []

                    try:
                        value = float(raw_value) if raw_value is not None else None
                    except (TypeError, ValueError):
                        value = None
                        failures.append("DQ02")
                    if value is None and "DQ02" not in failures:
                        failures.append("DQ01")
                    if value is not None and value < 0:
                        failures.append("DQ02")

                    unit = (raw_unit or "").strip().lower().replace("μ", "µ").replace("³", "3")
                    unit = unit.replace(" ", "")
                    if unit in ("µg/m3", "ug/m3"):
                        pass
                    elif unit in ("mg/m3",):
                        value = value * 1000 if value is not None else None
                    else:
                        failures.append("DQ05")

                    if local is None:
                        failures.append("DQ04")
                    if not location.get("id") or not sensor_id:
                        failures.append("DQ07")
                    if not (5.0 <= lat <= 21.5 and 97.0 <= lon <= 106.0):
                        failures.append("DQ06")

                    if local is not None:
                        unique_key = (sensor_id, local.isoformat())
                        if unique_key in seen_measurements:
                            failures.append("DQ03")
                        else:
                            seen_measurements.add(unique_key)

                    weather_time = local.strftime("%Y-%m-%dT%H:00") if local else None
                    weather_index = weather_indexes.get(weather_time)

                    def weather_value(key):
                        if weather_index is None:
                            return None
                        values = hourly.get(key, [])
                        return values[weather_index] if weather_index < len(values) else None

                    temperature = weather_value("temperature_2m")
                    humidity = weather_value("relative_humidity_2m")
                    wind_speed = weather_value("wind_speed_10m")
                    rainfall = weather_value("precipitation")
                    if ((temperature is not None and not -50 <= temperature <= 60)
                            or (humidity is not None and not 0 <= humidity <= 100)
                            or (wind_speed is not None and wind_speed < 0)
                            or (rainfall is not None and rainfall < 0)):
                        failures.append("DQ08")

                    staging_id = source_rows
                    conn.execute(
                        "INSERT INTO stg_openaq "
                        "(staging_id,source_system,sensor_id,timestamp_utc,timestamp_local,"
                        "pm25_value,source_unit,raw_record) VALUES (?,?,?,?,?,?,?,?)",
                        (staging_id, "OpenAQ", str(sensor_id), utc,
                         local.isoformat() if local else None, raw_value, raw_unit,
                         json.dumps(record, ensure_ascii=False)),
                    )

                    if failures:
                        rejected_rows += 1
                        for rule_id in set(failures):
                            dq_failed[rule_id] += 1
                            conn.execute(
                                "INSERT INTO quarantine "
                                "(quarantine_id,rule_id,source_name,source_record_id,station_id,"
                                "measurement_timestamp,raw_record,reason,quarantined_at) "
                                "VALUES (?,?,?,?,?,?,?,?,?)",
                                (rejected_rows * 10 + int(rule_id[-2:]), rule_id,
                                 "OpenAQ", str(staging_id), station_id,
                                 local.isoformat() if local else None,
                                 json.dumps(record, ensure_ascii=False),
                                 dq_actions[rule_id][1],
                                 datetime.now().isoformat(timespec="seconds")),
                            )
                        continue

                    date_key = int(local.strftime("%Y%m%d"))
                    conn.execute(
                        "INSERT OR IGNORE INTO dim_date VALUES (?,?,?,?,?,?)",
                        (date_key, local.date().isoformat(), local.day, local.month,
                         (local.month - 1) // 3 + 1, local.year),
                    )
                    matched_weather = weather_keys.get(weather_time, 0)
                    normalized_rows.append({
                        "station_id": station_id,
                        "station_name": location.get("name") or station_id,
                        "province": province,
                        "district": district,
                        "latitude": lat,
                        "longitude": lon,
                        "timestamp": local.isoformat(),
                        "pm25_value": float(value),
                        "temperature": temperature,
                        "humidity": humidity,
                        "wind_speed": wind_speed,
                        "rainfall": rainfall,
                        "unit": "ug/m3",
                    })
                    conn.execute(
                        "INSERT INTO fact_air_quality "
                        "(fact_id,date_key,time_key,station_key,location_key,weather_key,source_key,"
                        "pm25_value,aqi_value,measurement_count,load_timestamp) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (fact_id, date_key, local.hour, station_key,
                         location_key, matched_weather, 1, float(value), None, 1,
                         datetime.now().isoformat(timespec="seconds")),
                    )
                    source_pm25_total += float(value)
                    fact_id += 1
                    loaded_rows += 1
                append_csv(
                    normalized_csv,
                    normalized_rows,
                    [
                        "station_id", "station_name", "province", "district",
                        "latitude", "longitude", "timestamp", "pm25_value",
                        "temperature", "humidity", "wind_speed", "rainfall", "unit",
                    ],
                )

            location_key += 1

        for rule_number, (rule_id, (dimension, action)) in enumerate(dq_actions.items(), start=1):
            conn.execute(
                "INSERT INTO dq_log "
                "(dq_id,rule_id,source_rows,failed_rows,action,checked_at) "
                "VALUES (?,?,?,?,?,?)",
                (rule_number, rule_id, source_rows, dq_failed[rule_id],
                 f"OpenAQ {dimension}: {action}",
                 datetime.now().isoformat(timespec="seconds")),
            )

        airthai_csv_rules = [
            (
                "DQ09",
                "SELECT staging_id,report_date,raw_record FROM stg_airthai_csv "
                "WHERE pm25_value IS NULL",
                "Completeness: missing PM2.5; retained as source evidence",
            ),
            (
                "DQ10",
                "SELECT staging_id,report_date,raw_record FROM stg_airthai_csv "
                "WHERE aqi_value IS NULL",
                "Completeness: missing AQI; retained as source evidence",
            ),
            (
                "DQ11",
                "SELECT a.staging_id,a.report_date,a.raw_record FROM stg_airthai_csv a "
                "WHERE a.report_date IS NOT NULL AND EXISTS ("
                "SELECT 1 FROM stg_airthai_csv b WHERE b.report_date=a.report_date "
                "AND b.staging_id<a.staging_id)",
                "Uniqueness: duplicate report date; keep first staged row",
            ),
            (
                "DQ12",
                "SELECT staging_id,report_date,raw_record FROM stg_airthai_csv "
                "WHERE report_date IS NULL",
                "Validity: unparseable Thai/Buddhist date",
            ),
        ]
        next_quarantine_id = conn.execute(
            "SELECT COALESCE(MAX(quarantine_id),0)+1 FROM quarantine"
        ).fetchone()[0]
        csv_source_rows = conn.execute(
            "SELECT COUNT(*) FROM stg_airthai_csv"
        ).fetchone()[0]
        for rule_number, (rule_id, record_query, action) in enumerate(
            airthai_csv_rules, start=9
        ):
            failed_records = conn.execute(record_query).fetchall()
            conn.execute(
                "INSERT INTO dq_log "
                "(dq_id,rule_id,source_rows,failed_rows,action,checked_at) "
                "VALUES (?,?,?,?,?,?)",
                (rule_number, rule_id, csv_source_rows, len(failed_records),
                 f"Air4Thai CSV {action}",
                 datetime.now().isoformat(timespec="seconds")),
            )
            reason = action.split(": ", 1)[1]
            for staging_id, report_date, raw_record in failed_records:
                conn.execute(
                    "INSERT INTO quarantine "
                    "(quarantine_id,rule_id,source_name,source_record_id,"
                    "measurement_timestamp,raw_record,reason,quarantined_at) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (
                        next_quarantine_id,
                        rule_id,
                        "data.go.th Air4Thai CSV",
                        str(staging_id),
                        report_date,
                        raw_record,
                        reason,
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )
                next_quarantine_id += 1

        conn.executescript((ROOT / "sql" / "04_data_mart.sql").read_text(encoding="utf-8"))
        conn.commit()

        fact_count = conn.execute("SELECT COUNT(*) FROM fact_air_quality").fetchone()[0]
        fact_total = conn.execute(
            "SELECT COALESCE(SUM(pm25_value),0) FROM fact_air_quality"
        ).fetchone()[0]
        min_date, max_date = conn.execute(
            """
            SELECT MIN(d.full_date), MAX(d.full_date)
            FROM fact_air_quality f JOIN dim_date d ON f.date_key=d.date_key
            """
        ).fetchone()
        date_span = (
            (datetime.strptime(max_date, "%Y-%m-%d")
             - datetime.strptime(min_date, "%Y-%m-%d")).days + 1
            if min_date and max_date else 0
        )
        fk_errors = len(conn.execute("PRAGMA foreign_key_check").fetchall())
        duplicate_fact_keys = conn.execute(
            "SELECT COUNT(*) FROM (SELECT fact_id FROM fact_air_quality "
            "GROUP BY fact_id HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        required_nulls = conn.execute(
            """
            SELECT COUNT(*) FROM fact_air_quality
            WHERE date_key IS NULL OR time_key IS NULL OR station_key IS NULL
               OR location_key IS NULL OR weather_key IS NULL OR source_key IS NULL
               OR pm25_value IS NULL
            """
        ).fetchone()[0]
        dq_failure_count = conn.execute(
            "SELECT COALESCE(SUM(failed_rows),0) FROM dq_log"
        ).fetchone()[0]
        quarantine_count = conn.execute(
            "SELECT COUNT(*) FROM quarantine"
        ).fetchone()[0]
        balance_pass = source_rows == loaded_rows + rejected_rows
        checks = [
            ("Source rows balance", source_rows, loaded_rows + rejected_rows, balance_pass),
            ("Fact count", loaded_rows, fact_count, loaded_rows == fact_count),
            ("PM2.5 sum difference", 0, round(fact_total - source_pm25_total, 6),
             abs(fact_total - source_pm25_total) < 0.01),
            ("Duplicate Fact PKs", 0, duplicate_fact_keys, duplicate_fact_keys == 0),
            ("Foreign key violations", 0, fk_errors, fk_errors == 0),
            ("Required NULL values", 0, required_nulls, required_nulls == 0),
            ("Date coverage days", 365, date_span, date_span >= 365),
            ("Minimum Fact rows", 10000, fact_count, fact_count >= 10000),
            ("DQ failures equal quarantine rows", dq_failure_count, quarantine_count,
             dq_failure_count == quarantine_count),
        ]
        reconciliation = [
            {
                "check": name,
                "expected": expected,
                "actual": actual,
                "status": "PASS" if passed else "FAIL",
            }
            for name, expected, actual, passed in checks
        ]
        write_csv(
            PROFILE_OUTPUT / "reconciliation.csv",
            reconciliation,
            ["check", "expected", "actual", "status"],
        )

        source_inventory = [
            {
                "source": "OpenAQ",
                "format": "JSON API",
                "rows": source_rows,
                "columns": 8,
                "missing_values": conn.execute(
                    "SELECT COUNT(*) FROM stg_openaq WHERE pm25_value IS NULL"
                ).fetchone()[0] + conn.execute(
                    "SELECT COUNT(*) FROM stg_openaq WHERE timestamp_utc IS NULL"
                ).fetchone()[0],
                "duplicate_records": max(0, source_rows - conn.execute(
                    "SELECT COUNT(DISTINCT sensor_id || '|' || timestamp_utc) "
                    "FROM stg_openaq WHERE timestamp_utc IS NOT NULL"
                ).fetchone()[0]),
            },
            {
                "source": "Open-Meteo",
                "format": "JSON API",
                "rows": weather_rows_seen,
                "columns": 5,
                "missing_values": sum(
                    conn.execute(
                        f"SELECT COUNT(*) FROM stg_weather WHERE {column} IS NULL"
                    ).fetchone()[0]
                    for column in ("temperature", "humidity", "wind_speed", "rainfall")
                ),
                "duplicate_records": 0,
            },
            {
                "source": "Air4Thai",
                "format": "JSON API",
                "rows": len(air_thai.get("stations", [])),
                "columns": 7,
                "missing_values": sum(
                    1 for row in air_thai.get("stations", [])
                    if row.get("AQILast", {}).get("PM25", {}).get("value") is None
                ),
                "duplicate_records": 0,
            },
            {
                "source": "Air4Thai data.go.th CSV",
                "format": "CSV",
                "rows": conn.execute("SELECT COUNT(*) FROM stg_airthai_csv").fetchone()[0],
                "columns": 8,
                "missing_values": sum(
                    conn.execute(
                        f"SELECT COUNT(*) FROM stg_airthai_csv WHERE {column} IS NULL"
                    ).fetchone()[0]
                    for column in ("report_date", "pm25_value", "aqi_value")
                ),
                "duplicate_records": max(0, len(airthai_csv_records) - conn.execute(
                    "SELECT COUNT(DISTINCT report_date) FROM stg_airthai_csv "
                    "WHERE report_date IS NOT NULL"
                ).fetchone()[0]),
            },
            {
                "source": "GISTDA",
                "format": "JSON API",
                "rows": len(gistda_snapshot.get("data", [])),
                "columns": 7,
                "missing_values": sum(
                    1 for row in gistda_snapshot.get("data", [])
                    if row.get("pm25") is None
                ),
                "duplicate_records": 0,
            },
        ]
        write_csv(
            PROFILE_OUTPUT / "source_inventory.csv",
            source_inventory,
            ["source", "format", "rows", "columns", "missing_values", "duplicate_records"],
        )
        profile_specs = [
            ("OpenAQ", "stg_openaq", "sensor_id", "TEXT", "None detected"),
            ("OpenAQ", "stg_openaq", "timestamp_utc", "DATETIME", "UTC timestamp converted to Thailand local time"),
            ("OpenAQ", "stg_openaq", "timestamp_local", "DATETIME", "Local timestamps normalized to ISO 8601"),
            ("OpenAQ", "stg_openaq", "pm25_value", "REAL", "Units normalized to ug/m3"),
            ("OpenAQ", "stg_openaq", "source_unit", "TEXT", "Source unit retained; Fact unit normalized to ug/m3"),
            ("Open-Meteo", "stg_weather", "local_timestamp", "DATETIME", "Local time aligned to OpenAQ station time"),
            ("Open-Meteo", "stg_weather", "temperature", "REAL", "None detected"),
            ("Open-Meteo", "stg_weather", "humidity", "REAL", "None detected"),
            ("Open-Meteo", "stg_weather", "wind_speed", "REAL", "None detected"),
            ("Open-Meteo", "stg_weather", "rainfall", "REAL", "None detected"),
            ("Air4Thai API", "stg_airthai", "station_id", "TEXT", "None detected"),
            ("Air4Thai API", "stg_airthai", "province", "TEXT", "Province names extracted from areaEN"),
            ("Air4Thai API", "stg_airthai", "observed_at", "DATETIME", "Date and time combined"),
            ("Air4Thai API", "stg_airthai", "pm25_value", "REAL", "None detected"),
            ("Air4Thai CSV", "stg_airthai_csv", "fiscal_year", "INTEGER", "Buddhist Era year retained as source year"),
            ("Air4Thai CSV", "stg_airthai_csv", "report_date_text", "TEXT", "Thai month abbreviations and Buddhist Era dates"),
            ("Air4Thai CSV", "stg_airthai_csv", "report_date", "DATE", "Converted from Thai Buddhist Era to Gregorian date"),
            ("Air4Thai CSV", "stg_airthai_csv", "pm25_value", "REAL", "None detected"),
            ("Air4Thai CSV", "stg_airthai_csv", "aqi_value", "REAL", "None detected"),
            ("Air4Thai CSV", "stg_airthai_csv", "unit", "TEXT", "Source unit retained"),
            ("GISTDA", "stg_gistda", "province_id", "TEXT", "None detected"),
            ("GISTDA", "stg_gistda", "province", "TEXT", "English name preferred; Thai name fallback"),
            ("GISTDA", "stg_gistda", "observed_at", "DATETIME", "Source timestamp retained"),
            ("GISTDA", "stg_gistda", "pm25_value", "REAL", "None detected"),
            ("GISTDA", "stg_gistda", "pm25_avg_24h", "REAL", "None detected"),
        ]
        duplicate_queries = {
            "OpenAQ": (
                "SELECT COALESCE(SUM(n-1),0) FROM (SELECT COUNT(*) n FROM stg_openaq "
                "GROUP BY sensor_id,timestamp_utc HAVING n>1)"
            ),
            "Open-Meteo": (
                "SELECT COALESCE(SUM(n-1),0) FROM (SELECT COUNT(*) n FROM stg_weather "
                "GROUP BY station_id,local_timestamp HAVING n>1)"
            ),
            "Air4Thai API": (
                "SELECT COALESCE(SUM(n-1),0) FROM (SELECT COUNT(*) n FROM stg_airthai "
                "GROUP BY station_id,observed_at HAVING n>1)"
            ),
            "Air4Thai CSV": (
                "SELECT COALESCE(SUM(n-1),0) FROM (SELECT COUNT(*) n FROM stg_airthai_csv "
                "GROUP BY report_date HAVING n>1)"
            ),
            "GISTDA": (
                "SELECT COALESCE(SUM(n-1),0) FROM (SELECT COUNT(*) n FROM stg_gistda "
                "GROUP BY province_id,observed_at HAVING n>1)"
            ),
        }
        profile_rows = []
        for source, table, column, data_type, issue in profile_specs:
            row_count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            missing_count = conn.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE "{column}" IS NULL'
            ).fetchone()[0]
            duplicate_count = conn.execute(duplicate_queries[source]).fetchone()[0]
            profile_rows.append({
                "source": source,
                "column": column,
                "data_type": data_type,
                "row_count": row_count,
                "missing_count": missing_count,
                "duplicate_record_count": duplicate_count,
                "quality_notes": issue,
            })
        write_csv(
            PROFILE_OUTPUT / "source_profile.csv",
            profile_rows,
            ["source", "column", "data_type", "row_count", "missing_count",
             "duplicate_record_count", "quality_notes"],
        )
        source_catalog = [
            {
                "source": "OpenAQ",
                "url": "https://api.openaq.org/v3/",
                "downloaded_on": source_file_dates("openaq_sensor_*_localday.json"),
                "license_or_terms": (
                    "Sensor/location-specific license is not consistently declared in "
                    "the selected API metadata; check OpenAQ Terms and source attribution "
                    "before redistribution."
                ),
                "usage_and_integration": (
                    "Primary hourly PM2.5 Fact source; local station timestamps and "
                    "coordinates join to Open-Meteo weather."
                ),
            },
            {
                "source": "Open-Meteo Archive",
                "url": "https://archive-api.open-meteo.com/v1/archive",
                "downloaded_on": source_file_dates("openmeteo_*.json"),
                "license_or_terms": (
                    "CC BY 4.0 attribution required; free API use is subject to "
                    "Open-Meteo terms and non-commercial conditions."
                ),
                "usage_and_integration": (
                    "Hourly weather joined to OpenAQ by station coordinates and "
                    "local timestamp."
                ),
            },
            {
                "source": "Air4Thai live API",
                "url": "http://air4thai.pcd.go.th/forappV2/getAQI_JSON.php",
                "downloaded_on": source_file_dates("air4thai_stations.json"),
                "license_or_terms": (
                    "No explicit dataset license verified; use for station metadata "
                    "and verify redistribution terms with the Pollution Control Department."
                ),
                "usage_and_integration": (
                    "Station coordinates and province names are used to map OpenAQ "
                    "locations; current readings remain separate from the historical Fact."
                ),
            },
            {
                "source": "Air4Thai data.go.th CSV",
                "url": "https://data.go.th/dataset/pm2-5-aqi",
                "downloaded_on": source_file_dates("air4thai_pm25_aqi.csv"),
                "license_or_terms": (
                    "Open Data Common as declared in the data.go.th catalog."
                ),
                "usage_and_integration": (
                    "Daily Suphanburi data is staged and profiled; it is not joined to "
                    "the current Fact because the province is outside its station coverage."
                ),
            },
            {
                "source": "GISTDA PM2.5 by Province",
                "url": "https://pm25.gistda.or.th/rest/getPm25byProvince",
                "downloaded_on": source_file_dates("gistda_pm25_by_province_*.json"),
                "license_or_terms": (
                    "License not specified in the reviewed API metadata; confirm "
                    "permission before redistribution."
                ),
                "usage_and_integration": (
                    "Latest province-level snapshot is supplementary and separate from "
                    "the hourly station Fact."
                ),
            },
        ]
        write_csv(
            PROFILE_OUTPUT / "source_catalog.csv",
            source_catalog,
            ["source", "url", "downloaded_on", "license_or_terms", "usage_and_integration"],
        )

        print(f"Source rows seen: {source_rows}; rejected rows: {rejected_rows}")
        print(f"Valid fact rows loaded: {fact_count}")
        print(f"Fact coverage: {min_date} to {max_date} ({date_span} days)")
        print(f"Reconciliation: {sum(1 for row in reconciliation if row['status'] == 'PASS')}/{len(reconciliation)} checks passed")
    finally:
        conn.close()

    print(f"Warehouse: {DB_PATH}")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.URLError as exc:
        raise SystemExit(f"Network/API error: {exc}")
