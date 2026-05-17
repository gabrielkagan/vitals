"""Daily briefing: a markdown rollup of where you are today.

Read-only queries against the local DB. Surfaces last night's sleep, today's
readiness, 7d trends, body-comp deltas, and any signal worth a coaching note.
Designed to be (a) printed to stdout, (b) saved to briefings/YYYY-MM-DD.md,
and (c) used as context when you ask the LLM coach questions.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from vitals.db import connect, db_path


def _df(query: str, params: tuple = ()) -> pd.DataFrame:
    with connect(readonly=True) as conn:
        return pd.read_sql_query(query, conn, params=params)


def _fmt(v, spec: str = "", default: str = "—") -> str:
    """Format a value, returning default for None/NaN."""
    if v is None:
        return default
    try:
        if isinstance(v, float) and (v != v):  # NaN check
            return default
    except Exception:
        pass
    try:
        return format(v, spec)
    except (TypeError, ValueError):
        return str(v)


def _arrow(latest: float | None, baseline: float | None, higher_is_better: bool = True) -> str:
    if latest is None or baseline is None or baseline == 0:
        return "—"
    delta = latest - baseline
    pct = (delta / baseline) * 100
    sign = "+" if delta >= 0 else ""
    good = (delta >= 0) == higher_is_better
    glyph = "↑" if delta >= 0 else "↓"
    color = "🟢" if good else "🔴"
    return f"{glyph} {sign}{pct:.1f}% {color}"


def build_briefing() -> str:
    today = date.today()
    week_ago = today - timedelta(days=7)
    month_ago = today - timedelta(days=30)

    sleep = _df(
        "SELECT * FROM oura_daily_sleep WHERE day >= ? ORDER BY day DESC",
        (month_ago.isoformat(),),
    )
    readiness = _df(
        "SELECT * FROM oura_daily_readiness WHERE day >= ? ORDER BY day DESC",
        (month_ago.isoformat(),),
    )
    activity = _df(
        "SELECT * FROM oura_daily_activity WHERE day >= ? ORDER BY day DESC",
        (month_ago.isoformat(),),
    )
    workouts = _df(
        "SELECT * FROM oura_workout WHERE day >= ? ORDER BY start_datetime DESC",
        (week_ago.isoformat(),),
    )
    body = _df(
        "SELECT * FROM body_composition WHERE timestamp >= ? ORDER BY timestamp DESC",
        (month_ago.isoformat(),),
    )

    lines: list[str] = []
    lines.append(f"# Vitals briefing — {today.isoformat()}\n")
    lines.append(f"_Source: `{db_path()}`_\n")

    # --- Last night's sleep ---
    lines.append("## Last night's sleep")
    if sleep.empty:
        lines.append("_No sleep data yet. Run `vitals sync`._\n")
    else:
        last = sleep.iloc[0]
        wk = sleep.head(7)
        lines.append(
            f"- **Day:** {last['day']}  \n"
            f"- **Score:** {_fmt(last['score'])} ({_arrow(last['score'], wk['score'].mean())} vs 7d avg {_fmt(wk['score'].mean(), '.0f')})  \n"
            f"- **Total:** {_fmt((last['total_sleep_duration'] or 0)/3600, '.1f')}h "
            f"(REM {_fmt((last['rem_sleep_duration'] or 0)/3600, '.1f')}h, "
            f"deep {_fmt((last['deep_sleep_duration'] or 0)/3600, '.1f')}h)  \n"
            f"- **HRV avg:** {_fmt(last['average_hrv'], '.0f')}ms "
            f"({_arrow(last['average_hrv'], wk['average_hrv'].mean())} vs 7d avg)  \n"
            f"- **Resting HR:** {_fmt(last['lowest_heart_rate'])} "
            f"({_arrow(last['lowest_heart_rate'], wk['lowest_heart_rate'].mean(), higher_is_better=False)} vs 7d avg)  \n"
            f"- **Efficiency:** {_fmt(last['efficiency'])}%\n"
        )

    # --- Readiness today ---
    lines.append("## Readiness today")
    if readiness.empty:
        lines.append("_No readiness data yet._\n")
    else:
        last = readiness.iloc[0]
        wk = readiness.head(7)
        lines.append(
            f"- **Score:** {_fmt(last['score'])} ({_arrow(last['score'], wk['score'].mean())} vs 7d avg {_fmt(wk['score'].mean(), '.0f')})  \n"
            f"- **Temp deviation:** {_fmt(last['temperature_deviation'], '+.2f')}°C "
            f"(trend {_fmt(last['temperature_trend_deviation'], '+.2f')}°C)\n"
        )

    # --- Activity yesterday ---
    lines.append("## Activity")
    if activity.empty:
        lines.append("_No activity data yet._\n")
    else:
        last = activity.iloc[0]
        wk = activity.head(7)
        lines.append(
            f"- **Score:** {_fmt(last['score'])} ({_arrow(last['score'], wk['score'].mean())} vs 7d avg)  \n"
            f"- **Steps:** {_fmt(last['steps'], ',')} (7d avg {_fmt(wk['steps'].mean(), ',.0f')})  \n"
            f"- **Active cal:** {_fmt(last['active_calories'])} kcal  \n"
            f"- **High-intensity min:** {_fmt(last['high_activity_minutes'])}\n"
        )

    # --- Workouts ---
    if not workouts.empty:
        lines.append("## Workouts (last 7d)")
        for _, w in workouts.iterrows():
            lines.append(
                f"- {w['day']} · {w['activity']} · intensity={w['intensity']} · load={w['load']}"
            )
        lines.append("")

    # --- Body composition ---
    if not body.empty:
        latest = body.iloc[0]
        baseline = body.iloc[min(len(body) - 1, 14)] if len(body) > 1 else latest
        lines.append("## Body composition")
        lines.append(
            f"- **Weight:** {_fmt(latest['weight_kg'], '.1f')} kg "
            f"({_arrow(latest['weight_kg'], baseline['weight_kg'], higher_is_better=False)} vs ~2 weeks ago)  \n"
            f"- **Body fat:** {_fmt(latest['body_fat_pct'], '.1f')}%  \n"
            f"- **Muscle mass:** {_fmt(latest['muscle_mass_kg'], '.1f')} kg  \n"
            f"- **Measured:** {str(latest['timestamp'])[:10]}\n"
        )

    # --- Coaching cues ---
    lines.append("## Coaching cues")
    cues = _coaching_cues(sleep, readiness, activity)
    if cues:
        lines.extend(f"- {c}" for c in cues)
    else:
        lines.append("_Nothing screaming for attention. Steady state._")
    lines.append("")

    lines.append("---")
    lines.append("_Open this directory in Claude Code (or load `personas/coach.md` into your LLM of choice) — the agent reads the DB directly._")

    return "\n".join(lines)


def _coaching_cues(sleep: pd.DataFrame, readiness: pd.DataFrame, activity: pd.DataFrame) -> list[str]:
    cues: list[str] = []
    if not sleep.empty:
        wk = sleep.head(7)
        last = sleep.iloc[0]
        if last["score"] is not None and wk["score"].mean() and last["score"] < wk["score"].mean() - 10:
            cues.append("**Sleep score >10 points below 7d avg** — consider an easy day.")
        if last["average_hrv"] is not None and wk["average_hrv"].mean() and last["average_hrv"] < wk["average_hrv"].mean() * 0.85:
            cues.append("**HRV is >15% below 7d baseline** — recovery signal, dial back intensity.")
    if not readiness.empty:
        last = readiness.iloc[0]
        if last["score"] is not None and last["score"] < 70:
            cues.append(f"**Readiness <70 (today: {last['score']})** — favor mobility/zone-2 over hard sessions.")
        if last["temperature_deviation"] is not None and abs(last["temperature_deviation"]) > 0.4:
            cues.append(
                f"**Temp deviation {last['temperature_deviation']:+.2f}°C** — possible illness onset or cycle/strain effect."
            )
    if not activity.empty:
        last = activity.iloc[0]
        if last["high_activity_minutes"] == 0 and last["medium_activity_minutes"] < 10:
            cues.append("**Near-zero MVPA yesterday** — even a 20-min walk counts.")
    return cues


def save_briefing(text: str) -> Path:
    out_dir = Path(__file__).resolve().parent.parent.parent.parent / "briefings"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{date.today().isoformat()}.md"
    out.write_text(text)
    return out


def render_today() -> str:
    """Convenience: build today's briefing as a string."""
    return build_briefing()
