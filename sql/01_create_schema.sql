CREATE TABLE IF NOT EXISTS dim_date (
    date_key INTEGER PRIMARY KEY,
    full_date TEXT NOT NULL UNIQUE,
    day INTEGER NOT NULL,
    month INTEGER NOT NULL,
    quarter INTEGER NOT NULL,
    year INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_time (
    time_key INTEGER PRIMARY KEY,
    hour INTEGER NOT NULL,
    minute INTEGER NOT NULL,
    time_period TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_station (
    station_key INTEGER PRIMARY KEY,
    station_id TEXT NOT NULL,
    station_name TEXT,
    station_type TEXT,
    location_key INTEGER,
    valid_from TEXT NOT NULL,
    valid_to TEXT NOT NULL,
    is_current INTEGER NOT NULL,
    FOREIGN KEY (location_key) REFERENCES dim_location(location_key)
);

CREATE TABLE IF NOT EXISTS dim_location (
    location_key INTEGER PRIMARY KEY,
    province TEXT NOT NULL,
    district TEXT NOT NULL,
    latitude REAL,
    longitude REAL
);

CREATE TABLE IF NOT EXISTS dim_weather (
    weather_key INTEGER PRIMARY KEY,
    temperature REAL,
    humidity REAL,
    wind_speed REAL,
    rainfall REAL
);

CREATE TABLE IF NOT EXISTS dim_source (
    source_key INTEGER PRIMARY KEY,
    source_name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    unit TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_air_quality (
    fact_id INTEGER PRIMARY KEY,
    date_key INTEGER NOT NULL,
    time_key INTEGER NOT NULL,
    station_key INTEGER NOT NULL,
    location_key INTEGER NOT NULL,
    weather_key INTEGER NOT NULL,
    source_key INTEGER NOT NULL,
    pm25_value REAL NOT NULL,
    aqi_value REAL,
    measurement_count INTEGER NOT NULL DEFAULT 1,
    load_timestamp TEXT NOT NULL,
    FOREIGN KEY (date_key) REFERENCES dim_date(date_key),
    FOREIGN KEY (time_key) REFERENCES dim_time(time_key),
    FOREIGN KEY (station_key) REFERENCES dim_station(station_key),
    FOREIGN KEY (location_key) REFERENCES dim_location(location_key),
    FOREIGN KEY (weather_key) REFERENCES dim_weather(weather_key),
    FOREIGN KEY (source_key) REFERENCES dim_source(source_key)
);

CREATE TABLE IF NOT EXISTS dq_log (
    dq_id INTEGER PRIMARY KEY,
    rule_id TEXT NOT NULL,
    source_rows INTEGER NOT NULL,
    failed_rows INTEGER NOT NULL,
    action TEXT NOT NULL,
    checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quarantine (
    quarantine_id INTEGER PRIMARY KEY,
    rule_id TEXT NOT NULL,
    source_name TEXT,
    source_record_id TEXT,
    station_id TEXT,
    measurement_timestamp TEXT,
    raw_record TEXT,
    reason TEXT,
    quarantined_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stg_openaq (
    staging_id INTEGER PRIMARY KEY,
    source_system TEXT NOT NULL,
    sensor_id TEXT,
    timestamp_utc TEXT,
    timestamp_local TEXT,
    pm25_value REAL,
    source_unit TEXT,
    raw_record TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stg_weather (
    staging_id INTEGER PRIMARY KEY,
    source_system TEXT NOT NULL,
    station_id TEXT NOT NULL,
    local_timestamp TEXT NOT NULL,
    temperature REAL,
    humidity REAL,
    wind_speed REAL,
    rainfall REAL,
    raw_record TEXT
);

CREATE TABLE IF NOT EXISTS stg_airthai (
    staging_id INTEGER PRIMARY KEY,
    source_system TEXT NOT NULL,
    station_id TEXT,
    province TEXT,
    observed_at TEXT,
    pm25_value REAL,
    raw_record TEXT
);

CREATE TABLE IF NOT EXISTS stg_airthai_csv (
    staging_id INTEGER PRIMARY KEY,
    source_system TEXT NOT NULL,
    fiscal_year INTEGER,
    report_date_text TEXT,
    report_date TEXT,
    pm25_value REAL,
    aqi_value REAL,
    unit TEXT,
    raw_record TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stg_gistda (
    staging_id INTEGER PRIMARY KEY,
    source_system TEXT NOT NULL,
    province_id TEXT,
    province TEXT,
    observed_at TEXT,
    pm25_value REAL,
    pm25_avg_24h REAL,
    raw_record TEXT
);

INSERT OR IGNORE INTO dim_station
(station_key, station_id, station_name, station_type, valid_from, valid_to, is_current)
VALUES (0, 'UNKNOWN', 'Unknown Station', 'Unknown', '1900-01-01', '9999-12-31', 1);
