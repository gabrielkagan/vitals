"""Direct Renpho cloud pull via the `renpho` package.

Uses `renpho.RenphoClient(email, password)` → `.login()` → `.get_all_measurements()`.
Required env: RENPHO_EMAIL, RENPHO_PASSWORD.

The underlying endpoints are reverse-engineered (Renpho doesn't publish an
official API). Swap implementation if the `renpho` package surface changes;
fallback is to parse Apple Health `export.zip` for Renpho records.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from dotenv import load_dotenv
from rich.console import Console

from vitals.db import connect, update_sync_state

console = Console()


def _creds() -> tuple[str, str]:
    load_dotenv()
    e = os.environ.get("RENPHO_EMAIL")
    p = os.environ.get("RENPHO_PASSWORD")
    if not e or not p:
        raise RuntimeError("RENPHO_EMAIL and RENPHO_PASSWORD must be set in .env")
    return e, p


def _fetch_measurements() -> list[dict[str, Any]]:
    """Return raw measurement dicts from Renpho cloud."""
    try:
        import renpho  # noqa: F401
    except ImportError as e:
        raise RuntimeError(
            "`renpho` package not installed. `pip install renpho-api` "
            "(imports as `renpho`, not `renpho_api`)."
        ) from e

    email, password = _creds()
    client = renpho.RenphoClient(email, password)
    client.login()
    data = client.get_all_measurements()
    return list(data) if data else []


def _normalize(m: dict[str, Any]) -> dict[str, Any] | None:
    """Map a Renpho measurement to body_composition columns."""
    ts_raw = m.get("timeStamp") or m.get("localCreatedAt")
    if ts_raw is None:
        return None
    if isinstance(ts_raw, (int, float)):
        ts = datetime.fromtimestamp(int(ts_raw), tz=timezone.utc).isoformat()
    else:
        ts = str(ts_raw)

    # Renpho stores weight in kg (weightUnit=0). If a user has it in lb (unit=1),
    # the API still typically returns kg; convert if needed.
    weight = m.get("weight")
    if weight is not None:
        weight = float(weight)
        if m.get("weightUnit") == 1:  # lb → kg
            weight *= 0.45359237

    return {
        "timestamp": ts,
        "source": "renpho",
        "weight_kg": weight,
        "body_fat_pct": m.get("bodyfat"),
        "muscle_mass_kg": m.get("muscle"),
        "body_water_pct": m.get("water"),
        "bone_mass_kg": m.get("bone"),
        "bmr_kcal": m.get("bmr"),
        "visceral_fat": m.get("visfat"),
        "protein_pct": m.get("protein"),
        "bmi": m.get("bmi"),
    }


def sync_renpho() -> int:
    """Pull all available Renpho measurements, upsert into body_composition."""
    raw = _fetch_measurements()
    n = 0
    last_ts: str | None = None
    with connect() as conn:
        for m in raw:
            norm = _normalize(m)
            if norm is None:
                continue
            conn.execute(
                """
                INSERT INTO body_composition(timestamp, source, weight_kg, body_fat_pct,
                    muscle_mass_kg, body_water_pct, bone_mass_kg, bmr_kcal, visceral_fat,
                    protein_pct, bmi)
                VALUES (:timestamp, :source, :weight_kg, :body_fat_pct, :muscle_mass_kg,
                    :body_water_pct, :bone_mass_kg, :bmr_kcal, :visceral_fat, :protein_pct, :bmi)
                ON CONFLICT(timestamp, source) DO UPDATE SET
                    weight_kg=excluded.weight_kg,
                    body_fat_pct=excluded.body_fat_pct,
                    muscle_mass_kg=excluded.muscle_mass_kg,
                    body_water_pct=excluded.body_water_pct,
                    bone_mass_kg=excluded.bone_mass_kg,
                    bmr_kcal=excluded.bmr_kcal,
                    visceral_fat=excluded.visceral_fat,
                    protein_pct=excluded.protein_pct,
                    bmi=excluded.bmi
                """,
                norm,
            )
            n += 1
            last_ts = norm["timestamp"]
        update_sync_state(conn, "renpho", last_ts, "ok")
    console.log(f"[green]renpho[/]: {n} measurements")
    return n
