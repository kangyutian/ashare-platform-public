from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.types.json import Jsonb

from ..db import connection


TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
STOPWORDS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "for",
    "from",
    "in",
    "is",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}


def title_tokens(title: str) -> set[str]:
    tokens = {
        token.lower()
        for token in TOKEN_RE.findall(title)
        if len(token) > 2 and token.lower() not in STOPWORDS
    }
    for phrase in CJK_RE.findall(title):
        tokens.update(phrase[index : index + 2] for index in range(len(phrase) - 1))
    return tokens


def title_similarity(left: str, right: str) -> float:
    left_tokens = title_tokens(left)
    right_tokens = title_tokens(right)
    if not left_tokens or not right_tokens:
        return 0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def cluster_key(title: str) -> str:
    normalized = " ".join(sorted(title_tokens(title)))
    value = normalized or title.strip().lower()
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def unclustered_documents(limit: int) -> list[dict[str, Any]]:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT d.*, s.name AS source_name
            FROM documents d
            JOIN global_sources s ON s.id = d.source_id
            LEFT JOIN event_cluster_documents ecd ON ecd.document_id = d.id
            WHERE d.document_type IN ('global_news', 'x_post', 'domestic_news', 'announcement')
              AND d.quality_status = 'valid'
              AND ecd.document_id IS NULL
            ORDER BY COALESCE(d.published_at, d.fetched_at), d.id
            LIMIT %s
            """,
            (limit,),
        )
        return list(cursor.fetchall())


def recent_clusters(days: int = 7) -> list[dict[str, Any]]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT *
            FROM event_clusters
            WHERE updated_at >= %s AND status <> 'archived'
            ORDER BY updated_at DESC
            LIMIT 500
            """,
            (since,),
        )
        return list(cursor.fetchall())


def best_cluster(
    document: dict[str, Any],
    clusters: list[dict[str, Any]],
    threshold: float,
) -> tuple[dict[str, Any] | None, float]:
    best: dict[str, Any] | None = None
    best_score = 0.0
    document_time = document.get("published_at") or document["fetched_at"]
    for candidate in clusters:
        candidate_time = candidate.get("last_published_at") or candidate["updated_at"]
        if abs((document_time - candidate_time).total_seconds()) > 7 * 86400:
            continue
        score = title_similarity(document["title"], candidate["title"])
        if score > best_score:
            best = candidate
            best_score = score
    if best_score < threshold:
        return None, best_score
    return best, best_score


def attach_document(
    document: dict[str, Any],
    matched_cluster: dict[str, Any] | None,
    similarity_score: float,
) -> dict[str, Any]:
    published_at = document.get("published_at") or document["fetched_at"]
    with connection() as conn, conn.cursor() as cursor:
        if matched_cluster:
            cluster_id = matched_cluster["id"]
        else:
            cursor.execute(
                """
                INSERT INTO event_clusters (
                    cluster_key, title, summary, document_count, regions,
                    source_names, first_published_at, last_published_at
                )
                VALUES (%s, %s, %s, 0, %s, %s, %s, %s)
                ON CONFLICT (cluster_key) DO UPDATE SET updated_at = NOW()
                RETURNING id
                """,
                (
                    cluster_key(document["title"]),
                    document["title"],
                    document.get("summary", ""),
                    Jsonb([document["region"]]),
                    Jsonb([document["source_name"]]),
                    published_at,
                    published_at,
                ),
            )
            cluster_id = cursor.fetchone()["id"]

        cursor.execute(
            """
            INSERT INTO event_cluster_documents (
                cluster_id, document_id, similarity_score, relation_type
            )
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (document_id) DO NOTHING
            """,
            (
                cluster_id,
                document["id"],
                max(similarity_score, 1.0 if not matched_cluster else 0.0),
                "primary" if not matched_cluster else "supporting",
            ),
        )
        inserted = cursor.rowcount
        cursor.execute(
            """
            UPDATE event_clusters ec
            SET
                document_count = aggregate.document_count,
                regions = aggregate.regions,
                source_names = aggregate.source_names,
                first_published_at = aggregate.first_published_at,
                last_published_at = aggregate.last_published_at,
                status = CASE WHEN %s THEN 'pending_ai' ELSE ec.status END,
                updated_at = NOW()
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
                WHERE ecd.cluster_id = %s
                GROUP BY ecd.cluster_id
            ) aggregate
            WHERE ec.id = aggregate.cluster_id
            """,
            (bool(inserted), cluster_id),
        )
        conn.commit()
    return {"document_id": document["id"], "cluster_id": cluster_id, "inserted": bool(inserted)}


def cluster_pending_documents(limit: int = 500, threshold: float = 0.56) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    clusters = recent_clusters()
    for document in unclustered_documents(limit):
        matched_cluster, score = best_cluster(document, clusters, threshold)
        result = attach_document(document, matched_cluster, score)
        results.append({**result, "similarity_score": score})
        if not matched_cluster:
            clusters = recent_clusters()
    return results


def cluster_all_pending_documents(
    batch_size: int = 500,
    threshold: float = 0.56,
) -> dict[str, int]:
    batches = 0
    clustered_documents = 0
    while True:
        batch = cluster_pending_documents(limit=batch_size, threshold=threshold)
        if not batch:
            break
        batches += 1
        clustered_documents += len(batch)
        if len(batch) < batch_size:
            break
    return {"batches": batches, "clustered_documents": clustered_documents}
