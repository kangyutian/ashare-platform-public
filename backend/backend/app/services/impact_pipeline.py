from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from psycopg.types.json import Jsonb

from ..config import get_settings
from ..db import connection
from .deepseek_client import (
    DeepSeekResult,
    DeepSeekUnavailable,
    analyze_event,
    validate_configured_models,
)
from .feed_collector import filter_existing_pending_information


PROMPT_VERSION = "impact-v4-flash-important-only"
STOCK_CODE_RE = re.compile(r"\d{6}")
BLOCKING_PROVIDER_STATUS_CODES = {401, 402, 403, 429}


def blocking_provider_error(error: Exception) -> bool:
    response = getattr(error, "response", None)
    return getattr(response, "status_code", None) in BLOCKING_PROVIDER_STATUS_CODES


def remaining_daily_calls() -> int:
    settings = get_settings()
    daily_limit = max(0, settings.deepseek_daily_call_limit)
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT COUNT(*) AS call_count
            FROM ai_runs
            WHERE task_type = 'global_event_impact'
              AND started_at >= date_trunc('day', NOW())
              AND status IN ('completed', 'error', 'pending_ai')
            """
        )
        used = int(cursor.fetchone()["call_count"])
    return max(0, daily_limit - used)


def recover_stale_ai_runs() -> int:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE ai_runs
            SET status = 'error',
                finished_at = NOW(),
                error_summary = 'Recovered stale running analysis; event remains queued for retry'
            WHERE status = 'running'
              AND started_at < NOW() - INTERVAL '5 minutes'
            """
        )
        recovered = cursor.rowcount
        conn.commit()
    return recovered


def pending_clusters(
    limit: int = 10,
    exclude_cluster_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    excluded = sorted(exclude_cluster_ids or set())
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT *
            FROM event_clusters
            WHERE status = 'pending_ai'
              AND document_count > 0
              AND EXISTS (
                  SELECT 1
                  FROM event_cluster_documents ecd
                  JOIN documents d ON d.id = ecd.document_id
                  WHERE ecd.cluster_id = event_clusters.id
                    AND d.quality_status = 'valid'
              )
              AND NOT (id = ANY(%s::bigint[]))
            ORDER BY last_published_at DESC NULLS LAST, id DESC
            LIMIT %s
            """,
            (excluded, limit),
        )
        return list(cursor.fetchall())


def cluster_documents(cluster_id: int, limit: int = 8) -> list[dict[str, Any]]:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT d.*, s.name AS source_name, ecd.relation_type, ecd.similarity_score
            FROM event_cluster_documents ecd
            JOIN documents d ON d.id = ecd.document_id
            JOIN global_sources s ON s.id = d.source_id
            WHERE ecd.cluster_id = %s
              AND d.quality_status = 'valid'
            ORDER BY
                CASE WHEN ecd.relation_type = 'primary' THEN 0 ELSE 1 END,
                COALESCE(d.published_at, d.fetched_at) DESC
            LIMIT %s
            """,
            (cluster_id, limit),
        )
        return list(cursor.fetchall())


def start_ai_run(cluster: dict[str, Any], documents: list[dict[str, Any]]) -> int:
    settings = get_settings()
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO ai_runs (
                task_type, model, prompt_version, input_document_ids, cluster_id
            )
            VALUES ('global_event_impact', %s, %s, %s, %s)
            RETURNING id
            """,
            (
                settings.deepseek_reasoning_model,
                PROMPT_VERSION,
                Jsonb([item["id"] for item in documents]),
                cluster["id"],
            ),
        )
        run_id = cursor.fetchone()["id"]
        conn.commit()
    return run_id


def finish_ai_run(
    run_id: int,
    status: str,
    *,
    result: DeepSeekResult | None = None,
    trend_id: int | None = None,
    error_summary: str | None = None,
) -> None:
    usage = result.usage if result else {}
    output_json = Jsonb(result.analysis.model_dump(mode="json")) if result else None
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE ai_runs
            SET
                finished_at = NOW(),
                status = %s,
                model = COALESCE(%s, model),
                trend_id = %s,
                prompt_tokens = %s,
                completion_tokens = %s,
                total_tokens = %s,
                error_summary = %s,
                output_json = %s
            WHERE id = %s
            """,
            (
                status,
                result.model if result else None,
                trend_id,
                usage.get("prompt_tokens"),
                usage.get("completion_tokens"),
                usage.get("total_tokens"),
                error_summary[:500] if error_summary else None,
                output_json,
                run_id,
            ),
        )
        conn.commit()


def persist_analysis(
    cluster: dict[str, Any],
    documents: list[dict[str, Any]],
    result: DeepSeekResult,
) -> int:
    analysis = result.analysis
    now = datetime.now(timezone.utc)
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO trend_events (
                title, summary, importance_score, confidence_score,
                expected_horizon, status, first_detected_at, last_updated_at,
                invalidation_conditions, ai_model, prompt_version,
                origin_regions, event_category, china_relevance_score
            )
            VALUES (%s, %s, %s, %s, %s, 'analyzed', %s, %s, %s, %s, %s,
                    %s, 'global_event', %s)
            RETURNING id
            """,
            (
                analysis.event_title,
                analysis.event_summary_zh,
                analysis.importance_score,
                max((item.confidence_score for item in analysis.targets), default=0),
                analysis.expected_horizon,
                cluster.get("first_published_at") or now,
                now,
                Jsonb(analysis.counter_evidence),
                result.model,
                PROMPT_VERSION,
                Jsonb(cluster.get("regions", [])),
                analysis.china_relevance_score,
            ),
        )
        trend_id = cursor.fetchone()["id"]
        for document in documents:
            cursor.execute(
                """
                INSERT INTO trend_documents (
                    trend_id, document_id, relation_type, relevance_score
                )
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (trend_id, document_id) DO NOTHING
                """,
                (
                    trend_id,
                    document["id"],
                    document.get("relation_type", "supporting"),
                    float(document.get("similarity_score", 1)) * 100,
                ),
            )
        for target in analysis.targets:
            resolved_security = None
            resolved_sector = None
            if target.target_type == "security":
                code_match = STOCK_CODE_RE.search(f"{target.target_id} {target.target_name}")
                if code_match:
                    cursor.execute(
                        "SELECT * FROM securities WHERE code = %s",
                        (code_match.group(0),),
                    )
                    resolved_security = cursor.fetchone()
                if not resolved_security:
                    cursor.execute(
                        "SELECT * FROM securities WHERE name = %s LIMIT 1",
                        (target.target_name,),
                    )
                    resolved_security = cursor.fetchone()
            elif target.target_type == "sector":
                cursor.execute(
                    """
                    SELECT *
                    FROM sectors
                    WHERE name = %s OR code = %s
                    ORDER BY
                        CASE WHEN name = %s THEN 0 ELSE 1 END,
                        id
                    LIMIT 1
                    """,
                    (target.target_name, target.target_id, target.target_name),
                )
                resolved_sector = cursor.fetchone()

            verification_status = (
                "partial"
                if resolved_security or resolved_sector
                else "pending"
            )
            cursor.execute(
                """
                INSERT INTO impact_hypotheses (
                    trend_id, target_type, target_id, target_name, impact_direction,
                    transmission_channel, time_horizon, ai_impact_score,
                    confidence_score, reasoning_summary, supporting_evidence_ids,
                    verification_status, invalidation_conditions
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    trend_id,
                    target.target_type,
                    target.target_id,
                    target.target_name,
                    target.impact_direction,
                    target.transmission_channel,
                    target.time_horizon,
                    target.ai_impact_score,
                    target.confidence_score,
                    target.reasoning_summary,
                    Jsonb([document["id"] for document in documents]),
                    verification_status,
                    Jsonb(target.invalidation_conditions),
                ),
            )
            if resolved_security:
                cursor.execute(
                    """
                    INSERT INTO trend_security_relations (
                        trend_id, security_id, relation_type, transmission_channel,
                        ai_impact_score, relation_strength, business_relevance_score,
                        market_validation_score, crowding_score, verification_status,
                        evidence_document_id, invalidation_conditions
                    )
                    VALUES (%s, %s, 'ai_inferred', %s, %s, %s, 0, 0, 0,
                            'pending', %s, %s)
                    ON CONFLICT (trend_id, security_id, relation_type) DO UPDATE SET
                        transmission_channel = EXCLUDED.transmission_channel,
                        ai_impact_score = EXCLUDED.ai_impact_score,
                        relation_strength = EXCLUDED.relation_strength,
                        evidence_document_id = EXCLUDED.evidence_document_id,
                        invalidation_conditions = EXCLUDED.invalidation_conditions
                    """,
                    (
                        trend_id,
                        resolved_security["id"],
                        target.transmission_channel,
                        target.ai_impact_score,
                        target.confidence_score,
                        documents[0]["id"],
                        Jsonb(target.invalidation_conditions),
                    ),
                )
        cursor.execute(
            """
            UPDATE event_clusters
            SET title = %s, summary = %s, status = 'analyzed', trend_id = %s, updated_at = NOW()
            WHERE id = %s
            """,
            (analysis.event_title, analysis.event_summary_zh, trend_id, cluster["id"]),
        )
        conn.commit()
    return trend_id


def analyze_pending(
    limit: int | None = None,
    exclude_cluster_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    settings = get_settings()
    recover_stale_ai_runs()
    batch_size = limit if limit is not None else settings.deepseek_analysis_batch_size
    remaining = remaining_daily_calls()
    if remaining <= 0:
        return [
            {
                "status": "budget_exhausted",
                "reason": "Daily DeepSeek analysis budget reached",
            }
        ]

    clusters = pending_clusters(
        min(batch_size, remaining),
        exclude_cluster_ids=exclude_cluster_ids,
    )
    if not clusters:
        return []

    model_health = validate_configured_models()
    if not model_health["configured"]:
        return [
            {
                "cluster_id": clusters[0]["id"],
                "status": "pending_ai",
                "reason": "DEEPSEEK_API_KEY is not configured",
            }
        ]

    if settings.deepseek_reasoning_model in model_health["missing_models"]:
        return [
            {
                "cluster_id": clusters[0]["id"],
                "status": "pending_ai",
                "reason": (
                    "Configured reasoning model is unavailable: "
                    f"{settings.deepseek_reasoning_model}"
                ),
            }
        ]

    results: list[dict[str, Any]] = []
    for cluster in clusters:
        documents = cluster_documents(cluster["id"])
        run_id = start_ai_run(cluster, documents)
        try:
            result = analyze_event(documents)
            trend_id = persist_analysis(cluster, documents, result)
            finish_ai_run(run_id, "completed", result=result, trend_id=trend_id)
            results.append(
                {
                    "cluster_id": cluster["id"],
                    "trend_id": trend_id,
                    "ai_run_id": run_id,
                    "status": "analyzed",
                }
            )
        except DeepSeekUnavailable as exc:
            finish_ai_run(run_id, "pending_ai", error_summary=str(exc))
            results.append(
                {"cluster_id": cluster["id"], "status": "pending_ai", "reason": str(exc)}
            )
            break
        except Exception as exc:
            if blocking_provider_error(exc):
                finish_ai_run(run_id, "pending_ai", error_summary=str(exc))
                results.append(
                    {
                        "cluster_id": cluster["id"],
                        "status": "pending_ai",
                        "reason": str(exc),
                    }
                )
                break
            finish_ai_run(run_id, "error", error_summary=str(exc))
            results.append(
                {"cluster_id": cluster["id"], "status": "error", "reason": str(exc)}
            )
    return results


def analyze_all_pending() -> dict[str, Any]:
    value_filter = filter_existing_pending_information()
    attempted_cluster_ids: set[int] = set()
    status_counts: dict[str, int] = {}
    batches = 0
    stopped_reason: str | None = None

    while True:
        batch = analyze_pending(exclude_cluster_ids=attempted_cluster_ids)
        if not batch:
            break
        batches += 1

        made_progress = False
        for result in batch:
            status = str(result.get("status") or "unknown")
            status_counts[status] = status_counts.get(status, 0) + 1
            cluster_id = result.get("cluster_id")
            if cluster_id is not None:
                attempted_cluster_ids.add(int(cluster_id))
                made_progress = True

            if status == "budget_exhausted":
                stopped_reason = str(result.get("reason") or status)
            elif status == "pending_ai" and result.get("reason"):
                stopped_reason = str(result["reason"])

        if stopped_reason or not made_progress:
            break

    return {
        "batches": batches,
        "attempted_clusters": len(attempted_cluster_ids),
        "status_counts": status_counts,
        "stopped_reason": stopped_reason,
        "value_filter": value_filter,
    }
