"""Thin Oura v2 API client. Sync httpx, pagination handled."""
from __future__ import annotations

from typing import Any, Iterator

import httpx

from vitals.oura.auth import get_access_token

BASE = "https://api.ouraring.com/v2"


class OuraClient:
    def __init__(self, timeout: float = 30.0):
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {get_access_token()}"}

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict:
        with httpx.Client(timeout=self.timeout) as c:
            r = c.get(f"{BASE}{path}", headers=self._headers(), params=params or {})
            r.raise_for_status()
            return r.json()

    def _paginate(self, path: str, params: dict[str, Any]) -> Iterator[dict]:
        next_token: str | None = None
        while True:
            p = dict(params)
            if next_token:
                p["next_token"] = next_token
            page = self._get(path, p)
            for item in page.get("data", []):
                yield item
            next_token = page.get("next_token")
            if not next_token:
                return

    # ---- Daily summaries (date-based) ----

    def daily_sleep(self, start_date: str, end_date: str) -> Iterator[dict]:
        yield from self._paginate(
            "/usercollection/daily_sleep",
            {"start_date": start_date, "end_date": end_date},
        )

    def daily_readiness(self, start_date: str, end_date: str) -> Iterator[dict]:
        yield from self._paginate(
            "/usercollection/daily_readiness",
            {"start_date": start_date, "end_date": end_date},
        )

    def daily_activity(self, start_date: str, end_date: str) -> Iterator[dict]:
        yield from self._paginate(
            "/usercollection/daily_activity",
            {"start_date": start_date, "end_date": end_date},
        )

    # ---- Intraday / period (datetime-based) ----

    def sleep_periods(self, start_date: str, end_date: str) -> Iterator[dict]:
        yield from self._paginate(
            "/usercollection/sleep",
            {"start_date": start_date, "end_date": end_date},
        )

    def heart_rate(self, start_datetime: str, end_datetime: str) -> Iterator[dict]:
        yield from self._paginate(
            "/usercollection/heartrate",
            {"start_datetime": start_datetime, "end_datetime": end_datetime},
        )

    def workouts(self, start_date: str, end_date: str) -> Iterator[dict]:
        yield from self._paginate(
            "/usercollection/workout",
            {"start_date": start_date, "end_date": end_date},
        )

    def personal_info(self) -> dict:
        return self._get("/usercollection/personal_info")
