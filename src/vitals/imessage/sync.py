"""Ingest ~/Library/Messages/chat.db into vitals' SQLite.

Apple stores message.date as nanoseconds since 2001-01-01 UTC. We convert to
local-date buckets (default America/New_York; the Mac's local TZ) and compute
per-day behavioral features plus per-contact aggregates.

Read-only on chat.db. Full re-aggregation is cheap at this corpus size
(<500k rows), so we just rebuild the daily tables each run rather than maintain
incremental cursors. If chat.db ever exceeds a few million rows, swap to
cursor-based by max(date).

Requires Full Disk Access for the process reading chat.db
(System Settings → Privacy & Security → Full Disk Access).
"""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

import pandas as pd

from vitals.db import connect, update_sync_state
from vitals.imessage.lexicons import PATTERNS

CHAT_DB = Path(os.environ.get("IMESSAGE_DB_PATH", str(Path.home() / "Library" / "Messages" / "chat.db")))
LOCAL_TZ = os.environ.get("VITALS_TZ", "America/New_York")

# Apple epoch offset: 2001-01-01 UTC in unix seconds.
APPLE_EPOCH = 978307200

LATE_NIGHT_START = 22  # 22:00 local
LATE_NIGHT_END = 4     # to 04:00 local (next day)


def _open_chat_db() -> sqlite3.Connection:
    if not CHAT_DB.exists():
        raise FileNotFoundError(f"{CHAT_DB} not found — grant Full Disk Access to your terminal")
    conn = sqlite3.connect(f"file:{CHAT_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _load_messages(since_ns: int | None = None) -> pd.DataFrame:
    """Pull all messages (or since a cursor) with handle resolution and chat room."""
    conn = _open_chat_db()
    try:
        q = """
        SELECT
            m.ROWID            AS rowid,
            m.date             AS date_ns,
            m.is_from_me       AS is_from_me,
            m.text             AS text,
            m.cache_has_attachments AS has_attach,
            m.cache_roomnames  AS room,
            h.id               AS handle_id,
            h.service          AS service
        FROM message m
        LEFT JOIN handle h ON h.ROWID = m.handle_id
        WHERE m.item_type = 0
          AND (m.is_empty = 0 OR m.cache_has_attachments = 1)
        """
        params: tuple = ()
        if since_ns is not None:
            q += " AND m.date > ?"
            params = (since_ns,)
        df = pd.read_sql_query(q, conn, params=params)
    finally:
        conn.close()
    if df.empty:
        return df

    df["ts_utc"] = pd.to_datetime(
        df["date_ns"] / 1e9 + APPLE_EPOCH, unit="s", utc=True
    )
    df["ts_local"] = df["ts_utc"].dt.tz_convert(LOCAL_TZ)
    df["day"] = df["ts_local"].dt.strftime("%Y-%m-%d")
    df["hour"] = df["ts_local"].dt.hour + df["ts_local"].dt.minute / 60.0
    df["is_group"] = df["room"].notna() & (df["room"] != "")
    return df


def _tag_counts(text_series: pd.Series) -> pd.DataFrame:
    """Apply lexicons to each message text. Returns counts dataframe with one
    column per category."""
    out = {}
    for cat, pat in PATTERNS.items():
        out[cat] = text_series.fillna("").map(lambda s: len(pat.findall(s)) if s else 0)
    return pd.DataFrame(out)


def _per_day_aggregates(msgs: pd.DataFrame) -> pd.DataFrame:
    """Build the `imessage_daily` rows from a message dataframe."""
    if msgs.empty:
        return pd.DataFrame()

    tags = _tag_counts(msgs["text"])
    msgs = pd.concat([msgs.reset_index(drop=True), tags.reset_index(drop=True)], axis=1)

    msgs["char_len"] = msgs["text"].fillna("").str.len()
    msgs["exclaim"] = msgs["text"].fillna("").str.count(r"!")
    msgs["question"] = msgs["text"].fillna("").str.count(r"\?")

    is_late = (msgs["hour"] >= LATE_NIGHT_START) | (msgs["hour"] < LATE_NIGHT_END)
    msgs["is_late"] = is_late

    sent = msgs[msgs["is_from_me"] == 1]
    recv = msgs[msgs["is_from_me"] == 0]

    by_day = msgs.groupby("day")
    sent_by_day = sent.groupby("day")
    recv_by_day = recv.groupby("day")

    out = pd.DataFrame(index=sorted(msgs["day"].unique()))
    out.index.name = "day"

    out["sent_count"] = sent_by_day.size()
    out["received_count"] = recv_by_day.size()
    out["unique_contacts"] = by_day["handle_id"].nunique()
    out["unique_contacts_sent"] = sent_by_day["handle_id"].nunique()
    out["group_msgs"] = by_day["is_group"].sum()
    out["onetoone_msgs"] = by_day.size() - out["group_msgs"]

    out["late_night_sent"] = sent_by_day.apply(lambda g: int(g["is_late"].sum()))
    out["late_night_received"] = recv_by_day.apply(lambda g: int(g["is_late"].sum()))

    out["first_sent_local"] = sent_by_day["hour"].min()
    out["last_sent_local"] = sent_by_day["hour"].max()
    out["median_sent_local"] = sent_by_day["hour"].median()

    out["avg_sent_chars"] = sent_by_day["char_len"].mean()
    out["total_sent_chars"] = sent_by_day["char_len"].sum()
    out["exclaim_count_sent"] = sent_by_day["exclaim"].sum()
    out["question_count_sent"] = sent_by_day["question"].sum()
    out["attachments_sent"] = sent_by_day["has_attach"].sum()

    for cat in PATTERNS.keys():
        out[f"{cat}_sent"] = sent_by_day[cat].sum()
        out[f"{cat}_received"] = recv_by_day[cat].sum()

    # Burstiness: max sent messages in any rolling 5-minute window per day.
    if not sent.empty:
        sent_sorted = sent.sort_values(["day", "ts_utc"]).copy()
        sent_sorted = sent_sorted.set_index("ts_utc")
        bursts = (
            sent_sorted.groupby("day")
            .apply(lambda g: g.assign(c=1)["c"].rolling("5min").sum().max())
        )
        out["max_burst_5min"] = bursts
    else:
        out["max_burst_5min"] = 0

    # Response latency: when a received message is followed by a sent message
    # within 4h, record the gap. Median and p90 per day.
    msgs_sorted = msgs.sort_values("ts_utc").reset_index(drop=True)
    msgs_sorted["is_send_after_recv"] = (
        (msgs_sorted["is_from_me"] == 1)
        & (msgs_sorted["is_from_me"].shift(1) == 0)
        & (msgs_sorted["handle_id"] == msgs_sorted["handle_id"].shift(1))
    )
    msgs_sorted["latency_sec"] = (
        msgs_sorted["ts_utc"] - msgs_sorted["ts_utc"].shift(1)
    ).dt.total_seconds()
    reps = msgs_sorted[
        msgs_sorted["is_send_after_recv"] & (msgs_sorted["latency_sec"] <= 4 * 3600)
    ]
    if not reps.empty:
        lat = reps.groupby("day")["latency_sec"]
        out["reply_latency_p50"] = lat.median()
        out["reply_latency_p90"] = lat.quantile(0.9)
    else:
        out["reply_latency_p50"] = None
        out["reply_latency_p90"] = None

    out = out.fillna({
        "sent_count": 0, "received_count": 0, "unique_contacts": 0,
        "unique_contacts_sent": 0, "group_msgs": 0, "onetoone_msgs": 0,
        "late_night_sent": 0, "late_night_received": 0,
        "exclaim_count_sent": 0, "question_count_sent": 0,
        "attachments_sent": 0, "max_burst_5min": 0,
        **{f"{c}_sent": 0 for c in PATTERNS},
        **{f"{c}_received": 0 for c in PATTERNS},
    })
    out = out.reset_index()
    return out


def _per_contact_day(msgs: pd.DataFrame, top_n: int = 50) -> pd.DataFrame:
    """Aggregate per (day, contact). Limited to top-N contacts by lifetime volume
    to keep the table manageable. handle_id is phone/email; without a
    Contacts.app join, the display name stays as the handle for v1."""
    if msgs.empty:
        return pd.DataFrame()
    ranking = (
        msgs.groupby("handle_id").size().sort_values(ascending=False).head(top_n).index
    )
    sub = msgs[msgs["handle_id"].isin(ranking)].copy()
    sub["alcohol"] = _tag_counts(sub["text"])["alcohol"]
    sub["conflict"] = _tag_counts(sub["text"])["conflict"]

    grp = sub.groupby(["day", "handle_id"])
    out = pd.DataFrame({
        "sent_count": grp.apply(lambda g: int((g["is_from_me"] == 1).sum())),
        "received_count": grp.apply(lambda g: int((g["is_from_me"] == 0).sum())),
        "alcohol_in_thread": grp["alcohol"].sum(),
        "conflict_in_thread": grp["conflict"].sum(),
    }).reset_index()
    return out


def _write_daily(conn: sqlite3.Connection, daily: pd.DataFrame) -> int:
    if daily.empty:
        return 0
    cols = list(daily.columns)
    placeholders = ",".join(["?"] * len(cols))
    col_list = ",".join(cols)
    updates = ",".join(f"{c}=excluded.{c}" for c in cols if c != "day")
    sql = (
        f"INSERT INTO imessage_daily ({col_list}) VALUES ({placeholders}) "
        f"ON CONFLICT(day) DO UPDATE SET {updates}"
    )
    rows = [tuple(None if pd.isna(v) else v for v in r) for r in daily.itertuples(index=False, name=None)]
    conn.executemany(sql, rows)
    return len(rows)


def _write_contact_daily(conn: sqlite3.Connection, contact_daily: pd.DataFrame) -> int:
    if contact_daily.empty:
        return 0
    conn.execute("DELETE FROM imessage_contact_daily")
    rows = [
        (
            r.day, r.handle_id,
            int(r.sent_count), int(r.received_count),
            int(r.alcohol_in_thread), int(r.conflict_in_thread),
        )
        for r in contact_daily.itertuples(index=False)
    ]
    conn.executemany(
        "INSERT INTO imessage_contact_daily "
        "(day, contact_id, sent_count, received_count, alcohol_in_thread, conflict_in_thread) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    return len(rows)


def sync_imessages(top_contacts: int = 50) -> dict:
    """Full re-aggregation pass. Returns counts dict."""
    t0 = time.time()
    msgs = _load_messages()
    if msgs.empty:
        with connect() as conn:
            update_sync_state(conn, "imessage", None, status="empty")
        return {"messages": 0, "days": 0, "contact_days": 0}

    daily = _per_day_aggregates(msgs)
    contact_daily = _per_contact_day(msgs, top_n=top_contacts)

    with connect() as conn:
        n_days = _write_daily(conn, daily)
        n_contact_days = _write_contact_daily(conn, contact_daily)
        last_through = daily["day"].max() if not daily.empty else None
        update_sync_state(conn, "imessage", last_through, status="ok")

    return {
        "messages": len(msgs),
        "days": len(daily),
        "contact_days": len(contact_daily),
        "elapsed_sec": round(time.time() - t0, 2),
        "through": daily["day"].max() if not daily.empty else None,
    }
