"""Pull Oura v2 data and upsert into the local DB. Idempotent on natural keys."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from rich.console import Console

from vitals.db import connect, update_sync_state, get_last_data_through
from vitals.oura.client import OuraClient

console = Console()


def _default_start(conn, source: str, lookback_days: int) -> str:
    """Resume from last successful sync, else lookback_days ago."""
    last = get_last_data_through(conn, source)
    if last:
        try:
            d = date.fromisoformat(last[:10])
            return (d - timedelta(days=2)).isoformat()  # 2-day overlap for late updates
        except ValueError:
            pass
    return (date.today() - timedelta(days=lookback_days)).isoformat()


def _today() -> str:
    return date.today().isoformat()


def _dump(d: dict) -> str:
    return json.dumps(d, separators=(",", ":"))


def sync_daily_sleep(client: OuraClient, lookback_days: int = 90) -> int:
    with connect() as conn:
        start = _default_start(conn, "oura_daily_sleep", lookback_days)
        end = _today()
        n = 0
        last_day: str | None = None
        for row in client.daily_sleep(start, end):
            contribs = row.get("contributors", {}) or {}
            conn.execute(
                """
                INSERT INTO oura_daily_sleep(day, score, total_sleep_duration, rem_sleep_duration,
                    deep_sleep_duration, light_sleep_duration, awake_time, efficiency, latency,
                    average_hrv, lowest_heart_rate, average_heart_rate, average_breath,
                    restless_periods, contributors_json, raw_json, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(day) DO UPDATE SET
                    score=excluded.score,
                    total_sleep_duration=excluded.total_sleep_duration,
                    rem_sleep_duration=excluded.rem_sleep_duration,
                    deep_sleep_duration=excluded.deep_sleep_duration,
                    light_sleep_duration=excluded.light_sleep_duration,
                    awake_time=excluded.awake_time,
                    efficiency=excluded.efficiency,
                    latency=excluded.latency,
                    average_hrv=excluded.average_hrv,
                    lowest_heart_rate=excluded.lowest_heart_rate,
                    average_heart_rate=excluded.average_heart_rate,
                    average_breath=excluded.average_breath,
                    restless_periods=excluded.restless_periods,
                    contributors_json=excluded.contributors_json,
                    raw_json=excluded.raw_json,
                    synced_at=CURRENT_TIMESTAMP
                """,
                (
                    row["day"],
                    row.get("score"),
                    row.get("total_sleep_duration"),
                    row.get("rem_sleep_duration"),
                    row.get("deep_sleep_duration"),
                    row.get("light_sleep_duration"),
                    row.get("awake_time"),
                    row.get("efficiency"),
                    row.get("latency"),
                    row.get("average_hrv"),
                    row.get("lowest_heart_rate"),
                    row.get("average_heart_rate"),
                    row.get("average_breath"),
                    row.get("restless_periods"),
                    _dump(contribs),
                    _dump(row),
                ),
            )
            n += 1
            last_day = row["day"]
        update_sync_state(conn, "oura_daily_sleep", last_day, "ok")
    return n


def sync_daily_readiness(client: OuraClient, lookback_days: int = 90) -> int:
    with connect() as conn:
        start = _default_start(conn, "oura_daily_readiness", lookback_days)
        end = _today()
        n = 0
        last_day: str | None = None
        for row in client.daily_readiness(start, end):
            conn.execute(
                """
                INSERT INTO oura_daily_readiness(day, score, temperature_deviation,
                    temperature_trend_deviation, contributors_json, raw_json, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(day) DO UPDATE SET
                    score=excluded.score,
                    temperature_deviation=excluded.temperature_deviation,
                    temperature_trend_deviation=excluded.temperature_trend_deviation,
                    contributors_json=excluded.contributors_json,
                    raw_json=excluded.raw_json,
                    synced_at=CURRENT_TIMESTAMP
                """,
                (
                    row["day"],
                    row.get("score"),
                    row.get("temperature_deviation"),
                    row.get("temperature_trend_deviation"),
                    _dump(row.get("contributors", {}) or {}),
                    _dump(row),
                ),
            )
            n += 1
            last_day = row["day"]
        update_sync_state(conn, "oura_daily_readiness", last_day, "ok")
    return n


def sync_daily_activity(client: OuraClient, lookback_days: int = 90) -> int:
    with connect() as conn:
        start = _default_start(conn, "oura_daily_activity", lookback_days)
        end = _today()
        n = 0
        last_day: str | None = None
        for row in client.daily_activity(start, end):
            conn.execute(
                """
                INSERT INTO oura_daily_activity(day, score, active_calories, total_calories, steps,
                    equivalent_walking_distance, high_activity_minutes, medium_activity_minutes,
                    low_activity_minutes, sedentary_minutes, non_wear_minutes, resting_time,
                    inactivity_alerts, average_met_minutes, target_calories, target_meters,
                    meters_to_target, contributors_json, raw_json, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(day) DO UPDATE SET
                    score=excluded.score,
                    active_calories=excluded.active_calories,
                    total_calories=excluded.total_calories,
                    steps=excluded.steps,
                    equivalent_walking_distance=excluded.equivalent_walking_distance,
                    high_activity_minutes=excluded.high_activity_minutes,
                    medium_activity_minutes=excluded.medium_activity_minutes,
                    low_activity_minutes=excluded.low_activity_minutes,
                    sedentary_minutes=excluded.sedentary_minutes,
                    non_wear_minutes=excluded.non_wear_minutes,
                    resting_time=excluded.resting_time,
                    inactivity_alerts=excluded.inactivity_alerts,
                    average_met_minutes=excluded.average_met_minutes,
                    target_calories=excluded.target_calories,
                    target_meters=excluded.target_meters,
                    meters_to_target=excluded.meters_to_target,
                    contributors_json=excluded.contributors_json,
                    raw_json=excluded.raw_json,
                    synced_at=CURRENT_TIMESTAMP
                """,
                (
                    row["day"],
                    row.get("score"),
                    row.get("active_calories"),
                    row.get("total_calories"),
                    row.get("steps"),
                    row.get("equivalent_walking_distance"),
                    row.get("high_activity_minutes"),
                    row.get("medium_activity_minutes"),
                    row.get("low_activity_minutes"),
                    row.get("sedentary_minutes"),
                    row.get("non_wear_minutes"),
                    row.get("resting_time"),
                    row.get("inactivity_alerts"),
                    row.get("average_met_minutes"),
                    row.get("target_calories"),
                    row.get("target_meters"),
                    row.get("meters_to_target"),
                    _dump(row.get("contributors", {}) or {}),
                    _dump(row),
                ),
            )
            n += 1
            last_day = row["day"]
        update_sync_state(conn, "oura_daily_activity", last_day, "ok")
    return n


def sync_sleep_periods(client: OuraClient, lookback_days: int = 90) -> int:
    with connect() as conn:
        start = _default_start(conn, "oura_sleep_period", lookback_days)
        end = _today()
        n = 0
        last_day: str | None = None
        for row in client.sleep_periods(start, end):
            conn.execute(
                """
                INSERT INTO oura_sleep_period(id, day, bedtime_start, bedtime_end, type,
                    total_sleep_duration, rem_sleep_duration, deep_sleep_duration,
                    light_sleep_duration, awake_time, efficiency, latency, average_hrv,
                    lowest_heart_rate, average_heart_rate, average_breath, restless_periods,
                    raw_json, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET
                    raw_json=excluded.raw_json, synced_at=CURRENT_TIMESTAMP
                """,
                (
                    row["id"],
                    row.get("day"),
                    row.get("bedtime_start"),
                    row.get("bedtime_end"),
                    row.get("type"),
                    row.get("total_sleep_duration"),
                    row.get("rem_sleep_duration"),
                    row.get("deep_sleep_duration"),
                    row.get("light_sleep_duration"),
                    row.get("awake_time"),
                    row.get("efficiency"),
                    row.get("latency"),
                    row.get("average_hrv"),
                    row.get("lowest_heart_rate"),
                    row.get("average_heart_rate"),
                    row.get("average_breath"),
                    row.get("restless_periods"),
                    _dump(row),
                ),
            )
            n += 1
            last_day = row.get("day")
        update_sync_state(conn, "oura_sleep_period", last_day, "ok")
    return n


def sync_workouts(client: OuraClient, lookback_days: int = 90) -> int:
    with connect() as conn:
        start = _default_start(conn, "oura_workout", lookback_days)
        end = _today()
        n = 0
        last_day: str | None = None
        for row in client.workouts(start, end):
            conn.execute(
                """
                INSERT INTO oura_workout(id, day, activity, start_datetime, end_datetime,
                    intensity, load, calories, distance, source, raw_json, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET
                    raw_json=excluded.raw_json, synced_at=CURRENT_TIMESTAMP
                """,
                (
                    row["id"],
                    row.get("day"),
                    row.get("activity"),
                    row.get("start_datetime"),
                    row.get("end_datetime"),
                    row.get("intensity"),
                    row.get("load"),
                    row.get("calories"),
                    row.get("distance"),
                    row.get("source"),
                    _dump(row),
                ),
            )
            n += 1
            last_day = row.get("day")
        update_sync_state(conn, "oura_workout", last_day, "ok")
    return n


def sync_heart_rate(client: OuraClient, lookback_days: int = 7, chunk_days: int = 30) -> int:
    """Intraday HR — chunked because Oura caps the window. Default 7-day pull."""
    end = datetime.now(timezone.utc)
    n = 0
    last_ts: str | None = None
    with connect() as conn:
        for offset in range(0, lookback_days, chunk_days):
            s = (end - timedelta(days=min(offset + chunk_days, lookback_days))).isoformat()
            e = (end - timedelta(days=offset)).isoformat()
            for row in client.heart_rate(s, e):
                conn.execute(
                    """
                    INSERT OR REPLACE INTO oura_heart_rate(timestamp, bpm, source)
                    VALUES (?, ?, ?)
                    """,
                    (row["timestamp"], row.get("bpm"), row.get("source", "oura")),
                )
                n += 1
                last_ts = row["timestamp"]
        update_sync_state(conn, "oura_heart_rate", last_ts, "ok")
    return n


def backfill_daily_sleep_from_periods() -> int:
    """Oura's `daily_sleep` endpoint returns only {day, score, contributors} — the
    detailed metrics (HRV, total sleep, efficiency) live on `sleep_period`. Backfill
    the daily table from the longest long_sleep period per day, dropping HRV values
    outside [20, 110] ms (sensor artifacts from partial/interrupted sessions).
    """
    with connect() as conn:
        cur = conn.execute(
            """
            WITH primary_period AS (
                SELECT day, MAX(total_sleep_duration) AS max_dur
                FROM oura_sleep_period
                WHERE type='long_sleep' AND total_sleep_duration IS NOT NULL
                GROUP BY day
            ),
            picked AS (
                SELECT sp.*
                FROM oura_sleep_period sp
                JOIN primary_period pp ON pp.day=sp.day AND pp.max_dur=sp.total_sleep_duration
                WHERE sp.type='long_sleep'
                GROUP BY sp.day
            )
            UPDATE oura_daily_sleep AS d SET
                total_sleep_duration = (SELECT total_sleep_duration FROM picked p WHERE p.day=d.day),
                rem_sleep_duration   = (SELECT rem_sleep_duration   FROM picked p WHERE p.day=d.day),
                deep_sleep_duration  = (SELECT deep_sleep_duration  FROM picked p WHERE p.day=d.day),
                light_sleep_duration = (SELECT light_sleep_duration FROM picked p WHERE p.day=d.day),
                awake_time           = (SELECT awake_time           FROM picked p WHERE p.day=d.day),
                efficiency           = (SELECT efficiency           FROM picked p WHERE p.day=d.day),
                latency              = (SELECT latency              FROM picked p WHERE p.day=d.day),
                average_hrv          = (SELECT average_hrv          FROM picked p WHERE p.day=d.day AND average_hrv BETWEEN 20 AND 110),
                lowest_heart_rate    = (SELECT lowest_heart_rate    FROM picked p WHERE p.day=d.day),
                average_heart_rate   = (SELECT average_heart_rate   FROM picked p WHERE p.day=d.day),
                average_breath       = (SELECT average_breath       FROM picked p WHERE p.day=d.day),
                restless_periods     = (SELECT restless_periods     FROM picked p WHERE p.day=d.day)
            """
        )
        return cur.rowcount


def sync_all(lookback_days: int = 90, include_hr: bool = True) -> dict[str, int]:
    """Run every Oura sync. Returns counts per source."""
    client = OuraClient()
    counts: dict[str, int] = {}
    steps = [
        ("daily_sleep", lambda: sync_daily_sleep(client, lookback_days)),
        ("daily_readiness", lambda: sync_daily_readiness(client, lookback_days)),
        ("daily_activity", lambda: sync_daily_activity(client, lookback_days)),
        ("sleep_periods", lambda: sync_sleep_periods(client, lookback_days)),
        ("workouts", lambda: sync_workouts(client, lookback_days)),
    ]
    if include_hr:
        steps.append(("heart_rate", lambda: sync_heart_rate(client, lookback_days=7)))
    for name, fn in steps:
        try:
            counts[name] = fn()
            console.log(f"[green]{name}[/]: {counts[name]} rows")
        except Exception as e:
            counts[name] = -1
            console.log(f"[red]{name} failed[/]: {e}")
            with connect() as conn:
                update_sync_state(conn, f"oura_{name}", None, "error", str(e))
    # Always backfill: Oura's daily_sleep endpoint doesn't include duration/HRV/
    # efficiency. Without this step those columns stay NULL forever and every
    # downstream join silently produces NaN.
    try:
        counts["backfill_daily"] = backfill_daily_sleep_from_periods()
        console.log(f"[green]backfill_daily[/]: {counts['backfill_daily']} rows")
    except Exception as e:
        counts["backfill_daily"] = -1
        console.log(f"[red]backfill_daily failed[/]: {e}")
    return counts
