"""SQLite connection + schema for vitals.

One DB at $VITALS_DB (default data/health.db). Tables follow Oura v2 endpoint
shapes; Renpho body comp gets a normalized table. All upserts are idempotent
on natural keys (day, or document_id from Oura).
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB = PROJECT_ROOT / "data" / "health.db"


def db_path() -> Path:
    return Path(os.environ.get("VITALS_DB", DEFAULT_DB))


@contextmanager
def connect(readonly: bool = False) -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if readonly:
        uri = f"file:{path}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    else:
        conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS oura_daily_sleep (
    day TEXT PRIMARY KEY,
    score INTEGER,
    total_sleep_duration INTEGER,
    rem_sleep_duration INTEGER,
    deep_sleep_duration INTEGER,
    light_sleep_duration INTEGER,
    awake_time INTEGER,
    efficiency INTEGER,
    latency INTEGER,
    average_hrv REAL,
    lowest_heart_rate INTEGER,
    average_heart_rate REAL,
    average_breath REAL,
    restless_periods INTEGER,
    contributors_json TEXT,
    raw_json TEXT,
    synced_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS oura_daily_readiness (
    day TEXT PRIMARY KEY,
    score INTEGER,
    temperature_deviation REAL,
    temperature_trend_deviation REAL,
    contributors_json TEXT,
    raw_json TEXT,
    synced_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS oura_daily_activity (
    day TEXT PRIMARY KEY,
    score INTEGER,
    active_calories INTEGER,
    total_calories INTEGER,
    steps INTEGER,
    equivalent_walking_distance INTEGER,
    high_activity_minutes INTEGER,
    medium_activity_minutes INTEGER,
    low_activity_minutes INTEGER,
    sedentary_minutes INTEGER,
    non_wear_minutes INTEGER,
    resting_time INTEGER,
    inactivity_alerts INTEGER,
    average_met_minutes REAL,
    target_calories INTEGER,
    target_meters INTEGER,
    meters_to_target INTEGER,
    contributors_json TEXT,
    raw_json TEXT,
    synced_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS oura_sleep_period (
    id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    bedtime_start TEXT,
    bedtime_end TEXT,
    type TEXT,
    total_sleep_duration INTEGER,
    rem_sleep_duration INTEGER,
    deep_sleep_duration INTEGER,
    light_sleep_duration INTEGER,
    awake_time INTEGER,
    efficiency INTEGER,
    latency INTEGER,
    average_hrv REAL,
    lowest_heart_rate INTEGER,
    average_heart_rate REAL,
    average_breath REAL,
    restless_periods INTEGER,
    raw_json TEXT,
    synced_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_sleep_period_day ON oura_sleep_period(day);

CREATE TABLE IF NOT EXISTS oura_heart_rate (
    timestamp TEXT NOT NULL,
    bpm INTEGER,
    source TEXT,
    PRIMARY KEY (timestamp, source)
);
CREATE INDEX IF NOT EXISTS idx_hr_timestamp ON oura_heart_rate(timestamp);

CREATE TABLE IF NOT EXISTS oura_workout (
    id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    activity TEXT,
    start_datetime TEXT,
    end_datetime TEXT,
    intensity TEXT,
    load REAL,
    calories REAL,
    distance REAL,
    source TEXT,
    raw_json TEXT,
    synced_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_workout_day ON oura_workout(day);

-- Body composition rollup (one row per measurement).
CREATE TABLE IF NOT EXISTS body_composition (
    timestamp TEXT NOT NULL,
    source TEXT NOT NULL,
    weight_kg REAL,
    body_fat_pct REAL,
    muscle_mass_kg REAL,
    body_water_pct REAL,
    bone_mass_kg REAL,
    bmr_kcal REAL,
    visceral_fat REAL,
    protein_pct REAL,
    bmi REAL,
    PRIMARY KEY (timestamp, source)
);

-- Sync log: when did we last pull what, with what cursor.
CREATE TABLE IF NOT EXISTS sync_state (
    source TEXT PRIMARY KEY,
    last_synced_at TEXT,
    last_data_through TEXT,
    last_status TEXT,
    last_error TEXT
);

-- OAuth tokens for Oura. Single-row table keyed by 'oura'.
CREATE TABLE IF NOT EXISTS oauth_token (
    provider TEXT PRIMARY KEY,
    access_token TEXT NOT NULL,
    refresh_token TEXT,
    expires_at TEXT NOT NULL,
    scope TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- iMessage per-day behavioral aggregates. One row per local day, joinable to
-- oura_daily_* on `day`. Lexicon counts live in *_sent / *_received columns.
CREATE TABLE IF NOT EXISTS imessage_daily (
    day TEXT PRIMARY KEY,
    sent_count INTEGER, received_count INTEGER,
    unique_contacts INTEGER, unique_contacts_sent INTEGER,
    group_msgs INTEGER, onetoone_msgs INTEGER,
    late_night_sent INTEGER, late_night_received INTEGER,
    first_sent_local REAL, last_sent_local REAL, median_sent_local REAL,
    avg_sent_chars REAL, total_sent_chars INTEGER,
    exclaim_count_sent INTEGER, question_count_sent INTEGER,
    attachments_sent INTEGER, max_burst_5min REAL,
    reply_latency_p50 REAL, reply_latency_p90 REAL,
    alcohol_sent INTEGER, alcohol_received INTEGER,
    conflict_sent INTEGER, conflict_received INTEGER,
    positive_sent INTEGER, positive_received INTEGER,
    intimacy_sent INTEGER, intimacy_received INTEGER,
    sleep_mention_sent INTEGER, sleep_mention_received INTEGER,
    work_late_sent INTEGER, work_late_received INTEGER,
    synced_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS imessage_contact_daily (
    day TEXT NOT NULL,
    contact_id TEXT NOT NULL,
    sent_count INTEGER,
    received_count INTEGER,
    alcohol_in_thread INTEGER,
    conflict_in_thread INTEGER,
    PRIMARY KEY (day, contact_id)
);
CREATE INDEX IF NOT EXISTS idx_imsg_contact_day ON imessage_contact_daily(day);
CREATE INDEX IF NOT EXISTS idx_imsg_contact_id ON imessage_contact_daily(contact_id);
"""


def init_db() -> Path:
    """Create the DB file + tables if absent. Idempotent."""
    with connect() as conn:
        conn.executescript(SCHEMA)
    return db_path()


def update_sync_state(
    conn: sqlite3.Connection,
    source: str,
    last_data_through: str | None,
    status: str = "ok",
    error: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO sync_state(source, last_synced_at, last_data_through, last_status, last_error)
        VALUES (?, CURRENT_TIMESTAMP, ?, ?, ?)
        ON CONFLICT(source) DO UPDATE SET
            last_synced_at=CURRENT_TIMESTAMP,
            last_data_through=excluded.last_data_through,
            last_status=excluded.last_status,
            last_error=excluded.last_error
        """,
        (source, last_data_through, status, error),
    )


def get_last_data_through(conn: sqlite3.Connection, source: str) -> str | None:
    row = conn.execute(
        "SELECT last_data_through FROM sync_state WHERE source = ?", (source,)
    ).fetchone()
    return row["last_data_through"] if row else None
