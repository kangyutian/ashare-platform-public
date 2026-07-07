from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .config import get_settings


@contextmanager
def connection() -> Iterator[psycopg.Connection[dict[str, Any]]]:
    settings = get_settings()
    with psycopg.connect(settings.ashare_database_url, row_factory=dict_row) as conn:
        yield conn


def fetch_all(query: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(query, params)
        return list(cursor.fetchall())


def fetch_one(query: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(query, params)
        return cursor.fetchone()


def execute(query: str, params: Sequence[Any] | None = None) -> None:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(query, params)
        conn.commit()


def execute_returning(
    query: str, params: Sequence[Any] | None = None
) -> dict[str, Any] | None:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(query, params)
        row = cursor.fetchone()
        conn.commit()
        return row


def apply_sql_file(path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    with connection() as conn:
        conn.execute(sql)
        conn.commit()
