from __future__ import annotations

import asyncio
import math
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from ..db import connection
from .feed_collector import USER_AGENT
from .market_intelligence import exchange_for_code


BASE_URL = "https://push2delay.eastmoney.com/api/qt/clist/get"
PAGE_SIZE = 100
UNIVERSE_FILTER = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
CODE_RE = re.compile(r"^\d{6}$")


def page_url(page: int) -> str:
    return (
        f"{BASE_URL}?pn={page}&pz={PAGE_SIZE}&po=1&np=1"
        "&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2"
        f"&fid=f3&fs={UNIVERSE_FILTER}&fields=f12,f14,f100"
    )


def parse_security_row(row: dict[str, Any]) -> dict[str, Any] | None:
    code = str(row.get("f12") or "").strip()
    name = str(row.get("f14") or "").strip()
    industry = str(row.get("f100") or "").strip()
    if industry in {"-", "--"}:
        industry = ""
    if not CODE_RE.match(code) or not name:
        return None
    return {
        "code": code,
        "name": name,
        "exchange": exchange_for_code(code),
        "industry": industry,
        "is_st": "ST" in name.upper(),
    }


async def fetch_page(client: httpx.AsyncClient, page: int) -> tuple[int, list[dict[str, Any]]]:
    for attempt in range(3):
        try:
            response = await client.get(page_url(page))
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data")
            if not isinstance(data, dict):
                raise ValueError(f"A-share universe page {page} returned no data")
            rows = data.get("diff") if isinstance(data.get("diff"), list) else []
            return int(data.get("total") or 0), [
                parsed
                for row in rows
                if isinstance(row, dict) and (parsed := parse_security_row(row))
            ]
        except (httpx.HTTPError, ValueError):
            if attempt == 2:
                raise
            await asyncio.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"A-share universe page {page} could not be fetched")


async def fetch_universe() -> list[dict[str, Any]]:
    limits = httpx.Limits(max_connections=4, max_keepalive_connections=2)
    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
        limits=limits,
    ) as client:
        total, first_page = await fetch_page(client, 1)
        page_count = max(1, math.ceil(total / PAGE_SIZE))
        remaining: list[tuple[int, list[dict[str, Any]]]] = []
        for start_page in range(2, page_count + 1, 4):
            remaining.extend(
                await asyncio.gather(
                    *(
                        fetch_page(client, page)
                        for page in range(start_page, min(start_page + 4, page_count + 1))
                    )
                )
            )
    rows = first_page + [item for _, page_rows in remaining for item in page_rows]
    return list({item["code"]: item for item in rows}.values())


def persist_universe(rows: list[dict[str, Any]]) -> dict[str, int]:
    known_at = datetime.now(timezone.utc)
    securities_updated = 0
    relations_updated = 0
    sector_ids: dict[str, int] = {}
    with connection() as conn, conn.cursor() as cursor:
        for row in rows:
            cursor.execute(
                """
                INSERT INTO securities (code, exchange, name, status, is_st, updated_at)
                VALUES (%s, %s, %s, 'active', %s, %s)
                ON CONFLICT (code) DO UPDATE SET
                    exchange = EXCLUDED.exchange,
                    name = EXCLUDED.name,
                    status = EXCLUDED.status,
                    is_st = EXCLUDED.is_st,
                    updated_at = EXCLUDED.updated_at
                RETURNING id
                """,
                (row["code"], row["exchange"], row["name"], row["is_st"], known_at),
            )
            security_id = cursor.fetchone()["id"]
            securities_updated += 1
            if not row["industry"]:
                continue
            if row["industry"] not in sector_ids:
                cursor.execute(
                    """
                    INSERT INTO sectors (
                        name, sector_type, classification_source, description
                    )
                    VALUES (%s, 'industry', 'eastmoney_quote', '行情分类中的当前行业归属')
                    ON CONFLICT (name, sector_type, classification_source) DO UPDATE SET
                        description = EXCLUDED.description
                    RETURNING id
                    """,
                    (row["industry"],),
                )
                sector_ids[row["industry"]] = cursor.fetchone()["id"]
            cursor.execute(
                """
                INSERT INTO security_sector_relations (
                    security_id, sector_id, relation_type, relation_strength,
                    verification_status, known_at
                )
                VALUES (%s, %s, 'market_classification', 100, 'verified', %s)
                ON CONFLICT (security_id, sector_id, relation_type) DO UPDATE SET
                    relation_strength = EXCLUDED.relation_strength,
                    verification_status = EXCLUDED.verification_status,
                    known_at = EXCLUDED.known_at
                """,
                (security_id, sector_ids[row["industry"]], known_at),
            )
            relations_updated += 1
        conn.commit()
    return {
        "securities_updated": securities_updated,
        "sectors_updated": len(sector_ids),
        "relations_updated": relations_updated,
    }


def sync_a_share_master() -> dict[str, int]:
    return persist_universe(asyncio.run(fetch_universe()))
