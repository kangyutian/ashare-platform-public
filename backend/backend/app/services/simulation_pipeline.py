from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from ..db import connection
from .candidate_pipeline import _persist_quote_snapshot
from .market_intelligence import get_stock_live_intelligence


SHANGHAI = ZoneInfo("Asia/Shanghai")
INITIAL_CAPITAL = Decimal("1000000")


def position_return(entry_price: float, current_price: float) -> float:
    return ((current_price - entry_price) / entry_price) * 100 if entry_price > 0 else 0


def open_latest_cohort() -> dict[str, Any]:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT *
            FROM prediction_runs
            WHERE status = 'completed'
            ORDER BY frozen_at DESC
            LIMIT 1
            """
        )
        run = cursor.fetchone()
        if not run:
            return {"status": "no_prediction_run"}
        cursor.execute("SELECT * FROM simulation_cohorts WHERE run_id = %s", (run["id"],))
        existing = cursor.fetchone()
        if existing:
            return {"status": "already_open", "cohort_id": existing["id"]}
        cursor.execute(
            """
            SELECT cp.*, s.code
            FROM candidate_predictions cp
            JOIN securities s ON s.id = cp.security_id
            WHERE cp.run_id = %s
            ORDER BY cp.rank
            LIMIT 10
            """,
            (run["id"],),
        )
        candidates = list(cursor.fetchall())
        if not candidates:
            return {"status": "no_candidates", "run_id": run["id"]}
        cursor.execute(
            """
            INSERT INTO simulation_cohorts (
                run_id, name, initial_capital, target_sessions, started_at, status
            )
            VALUES (%s, %s, %s, 5, %s, 'active')
            RETURNING id
            """,
            (
                run["id"],
                f"Top-10 {run['prediction_date']}",
                INITIAL_CAPITAL,
                run["frozen_at"],
            ),
        )
        cohort_id = cursor.fetchone()["id"]
        allocation = INITIAL_CAPITAL / Decimal(len(candidates))
        for candidate in candidates:
            entry_price = Decimal(str(candidate["price"]))
            cursor.execute(
                """
                INSERT INTO simulation_positions (
                    cohort_id, prediction_id, security_id, entry_date, entry_price,
                    allocation, shares, last_session_date, last_price, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'active')
                """,
                (
                    cohort_id,
                    candidate["id"],
                    candidate["security_id"],
                    run["prediction_date"],
                    entry_price,
                    allocation,
                    allocation / entry_price,
                    run["prediction_date"],
                    entry_price,
                ),
            )
        cursor.execute(
            """
            INSERT INTO simulation_valuations (
                cohort_id, session_date, observed_at, market_value,
                return_pct, active_positions
            )
            VALUES (%s, %s, %s, %s, 0, %s)
            ON CONFLICT (cohort_id, session_date) DO NOTHING
            """,
            (
                cohort_id,
                run["prediction_date"],
                run["frozen_at"],
                INITIAL_CAPITAL,
                len(candidates),
            ),
        )
        conn.commit()
    return {"status": "opened", "cohort_id": cohort_id, "positions": len(candidates)}


async def _fetch_quotes(rows: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    semaphore = asyncio.Semaphore(4)

    async def fetch(row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
        async with semaphore:
            live = await get_stock_live_intelligence(row["code"])
        quote = live["modules"]["quote"]
        return (row, live) if quote else None

    results = await asyncio.gather(*(fetch(row) for row in rows), return_exceptions=True)
    return [item for item in results if isinstance(item, tuple)]


async def update_simulation() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    session_date = now.astimezone(SHANGHAI).date()
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT sp.*, s.code, sc.initial_capital, sc.target_sessions
            FROM simulation_positions sp
            JOIN simulation_cohorts sc ON sc.id = sp.cohort_id
            JOIN securities s ON s.id = sp.security_id
            WHERE sp.status = 'active' AND sc.status = 'active'
            ORDER BY sp.cohort_id, sp.id
            """
        )
        active_rows = list(cursor.fetchall())
    if not active_rows:
        return {"status": "no_active_positions", "updated": 0}

    quotes = await _fetch_quotes(active_rows)
    cohort_values: dict[int, dict[str, Any]] = {}
    with connection() as conn, conn.cursor() as cursor:
        for row, live in quotes:
            quote = live["modules"]["quote"]
            price = float(quote["price"])
            entry_price = float(row["entry_price"])
            held_sessions = int(row["held_sessions"])
            if row["last_session_date"] != session_date:
                held_sessions += 1
            should_close = held_sessions >= int(row["target_sessions"])
            cursor.execute(
                """
                UPDATE simulation_positions
                SET held_sessions = %s, last_session_date = %s, last_price = %s,
                    return_pct = %s, status = %s, exit_date = %s, exit_price = %s
                WHERE id = %s
                """,
                (
                    held_sessions,
                    session_date,
                    price,
                    position_return(entry_price, price),
                    "closed" if should_close else "active",
                    session_date if should_close else None,
                    price if should_close else None,
                    row["id"],
                ),
            )
            _persist_quote_snapshot(
                cursor,
                row["security_id"],
                quote,
                session_date,
                "close",
                now,
                live["quality_status"],
            )
            values = cohort_values.setdefault(
                row["cohort_id"],
                {"market_value": 0.0, "active_positions": 0, "initial_capital": float(row["initial_capital"])},
            )
            values["market_value"] += float(row["shares"]) * price
            values["active_positions"] += 0 if should_close else 1

        for cohort_id, values in cohort_values.items():
            return_pct = ((values["market_value"] / values["initial_capital"]) - 1) * 100
            cursor.execute(
                """
                INSERT INTO simulation_valuations (
                    cohort_id, session_date, observed_at, market_value,
                    return_pct, active_positions
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (cohort_id, session_date) DO UPDATE SET
                    observed_at = EXCLUDED.observed_at,
                    market_value = EXCLUDED.market_value,
                    return_pct = EXCLUDED.return_pct,
                    active_positions = EXCLUDED.active_positions
                """,
                (
                    cohort_id,
                    session_date,
                    now,
                    values["market_value"],
                    return_pct,
                    values["active_positions"],
                ),
            )
            if values["active_positions"] == 0:
                cursor.execute(
                    """
                    UPDATE simulation_cohorts
                    SET status = 'closed', closed_at = %s, final_return = %s
                    WHERE id = %s
                    """,
                    (now, return_pct, cohort_id),
                )
        conn.commit()
    return {"status": "updated", "updated": len(quotes), "cohorts": len(cohort_values)}
