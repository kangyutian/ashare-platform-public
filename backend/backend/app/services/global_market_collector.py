from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import httpx

from ..db import connection
from .feed_collector import USER_AGENT


FIELDS = "f43,f44,f45,f46,f57,f58,f60,f86,f170"
BASE_URL = "https://push2delay.eastmoney.com/api/qt/stock/get"


def scaled(value: Any, divisor: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) / Decimal(str(divisor))
    except Exception:
        return None


def observed_time(value: Any, fallback: datetime) -> datetime:
    try:
        timestamp = int(value)
        if timestamp > 0:
            return datetime.fromtimestamp(timestamp, timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    return fallback


async def fetch_instrument(
    client: httpx.AsyncClient,
    instrument: dict[str, Any],
) -> dict[str, Any]:
    fetched_at = datetime.now(timezone.utc)
    url = f"{BASE_URL}?secid={instrument['source_key']}&fields={FIELDS}"
    try:
        response = await client.get(url)
        response.raise_for_status()
        payload = response.json()
        data = payload.get("data")
        if not isinstance(data, dict) or data.get("f43") is None:
            raise ValueError("Global market source returned no quote data")
        divisor = instrument["price_divisor"]
        return {
            "instrument_id": instrument["id"],
            "code": instrument["code"],
            "status": "healthy",
            "observed_at": observed_time(data.get("f86"), fetched_at),
            "price": scaled(data.get("f43"), divisor),
            "open": scaled(data.get("f46"), divisor),
            "high": scaled(data.get("f44"), divisor),
            "low": scaled(data.get("f45"), divisor),
            "previous_close": scaled(data.get("f60"), divisor),
            "change_percent": scaled(data.get("f170"), 100),
            "fetched_at": fetched_at,
            "source_url": url,
        }
    except Exception as exc:
        return {
            "instrument_id": instrument["id"],
            "code": instrument["code"],
            "status": "error",
            "fetched_at": fetched_at,
            "error": str(exc)[:500],
        }


async def fetch_all(instruments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    limits = httpx.Limits(max_connections=4, max_keepalive_connections=2)
    async with httpx.AsyncClient(
        timeout=20,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
        limits=limits,
    ) as client:
        return await asyncio.gather(*(fetch_instrument(client, item) for item in instruments))


def collect_global_market() -> list[dict[str, Any]]:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT *
            FROM market_instruments
            WHERE enabled = TRUE
            ORDER BY asset_class, id
            """
        )
        instruments = list(cursor.fetchall())

    results = asyncio.run(fetch_all(instruments))
    with connection() as conn, conn.cursor() as cursor:
        for result in results:
            if result["status"] == "healthy":
                cursor.execute(
                    """
                    INSERT INTO market_snapshots (
                        instrument_id, observed_at, price, open, high, low,
                        previous_close, change_percent, fetched_at, known_at,
                        source, quality_status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            'eastmoney_global', 'valid')
                    ON CONFLICT (instrument_id, observed_at) DO UPDATE SET
                        price = EXCLUDED.price,
                        open = EXCLUDED.open,
                        high = EXCLUDED.high,
                        low = EXCLUDED.low,
                        previous_close = EXCLUDED.previous_close,
                        change_percent = EXCLUDED.change_percent,
                        fetched_at = EXCLUDED.fetched_at,
                        known_at = EXCLUDED.known_at,
                        quality_status = EXCLUDED.quality_status
                    """,
                    (
                        result["instrument_id"],
                        result["observed_at"],
                        result["price"],
                        result["open"],
                        result["high"],
                        result["low"],
                        result["previous_close"],
                        result["change_percent"],
                        result["fetched_at"],
                        result["fetched_at"],
                    ),
                )
                cursor.execute(
                    """
                    UPDATE market_instruments
                    SET health_status = 'healthy', last_success_at = %s, last_error = NULL
                    WHERE id = %s
                    """,
                    (result["fetched_at"], result["instrument_id"]),
                )
            else:
                cursor.execute(
                    """
                    UPDATE market_instruments
                    SET health_status = 'error', last_error = %s
                    WHERE id = %s
                    """,
                    (result["error"], result["instrument_id"]),
                )
        conn.commit()
    return results
