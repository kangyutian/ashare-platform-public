from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..db import connection


RAW_DIR = Path("/var/lib/a-share-platform/raw")


def retention_cutoff(days: int = 7, now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return current - timedelta(days=max(1, days))


def cleanup_raw_files(cutoff: datetime) -> int:
    if not RAW_DIR.exists():
        return 0
    removed = 0
    cutoff_timestamp = cutoff.timestamp()
    for path in RAW_DIR.rglob("*"):
        try:
            if path.is_file() and path.stat().st_mtime < cutoff_timestamp:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed


def cleanup_expired_information(days: int = 7) -> dict[str, Any]:
    cutoff = retention_cutoff(days)
    counts: dict[str, int] = {}

    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            DELETE FROM event_clusters
            WHERE COALESCE(last_published_at, updated_at) < %s
            """,
            (cutoff,),
        )
        counts["event_clusters"] = cursor.rowcount

        cursor.execute(
            "DELETE FROM trend_events WHERE last_updated_at < %s",
            (cutoff,),
        )
        counts["trend_events"] = cursor.rowcount

        cursor.execute(
            """
            UPDATE security_sector_relations
            SET business_evidence_document_id = NULL
            WHERE business_evidence_document_id IN (
                SELECT id FROM documents
                WHERE COALESCE(published_at, fetched_at) < %s
            )
            """,
            (cutoff,),
        )
        counts["security_sector_evidence_released"] = cursor.rowcount

        cursor.execute(
            """
            UPDATE trend_security_relations
            SET evidence_document_id = NULL
            WHERE evidence_document_id IN (
                SELECT id FROM documents
                WHERE COALESCE(published_at, fetched_at) < %s
            )
            """,
            (cutoff,),
        )
        counts["trend_security_evidence_released"] = cursor.rowcount

        cursor.execute(
            """
            DELETE FROM documents
            WHERE COALESCE(published_at, fetched_at) < %s
            """,
            (cutoff,),
        )
        counts["documents"] = cursor.rowcount

        cursor.execute(
            """
            DELETE FROM event_clusters ec
            WHERE NOT EXISTS (
                SELECT 1
                FROM event_cluster_documents ecd
                WHERE ecd.cluster_id = ec.id
            )
            """
        )
        counts["empty_event_clusters"] = cursor.rowcount

        cursor.execute(
            """
            UPDATE event_clusters ec
            SET
                document_count = aggregate.document_count,
                regions = aggregate.regions,
                source_names = aggregate.source_names,
                first_published_at = aggregate.first_published_at,
                last_published_at = aggregate.last_published_at
            FROM (
                SELECT
                    ecd.cluster_id,
                    COUNT(*)::INTEGER AS document_count,
                    jsonb_agg(DISTINCT d.region) AS regions,
                    jsonb_agg(DISTINCT s.name) AS source_names,
                    MIN(COALESCE(d.published_at, d.fetched_at)) AS first_published_at,
                    MAX(COALESCE(d.published_at, d.fetched_at)) AS last_published_at
                FROM event_cluster_documents ecd
                JOIN documents d ON d.id = ecd.document_id
                JOIN global_sources s ON s.id = d.source_id
                GROUP BY ecd.cluster_id
            ) aggregate
            WHERE ec.id = aggregate.cluster_id
            """
        )
        counts["event_clusters_recounted"] = cursor.rowcount

        cursor.execute("DELETE FROM market_snapshots WHERE fetched_at < %s", (cutoff,))
        counts["market_snapshots"] = cursor.rowcount

        cursor.execute("DELETE FROM ai_runs WHERE started_at < %s", (cutoff,))
        counts["ai_runs"] = cursor.rowcount

        cursor.execute("DELETE FROM job_runs WHERE started_at < %s", (cutoff,))
        counts["job_runs"] = cursor.rowcount
        conn.commit()

    counts["raw_files"] = cleanup_raw_files(cutoff)
    return {"retention_days": days, "cutoff": cutoff, "deleted": counts}
