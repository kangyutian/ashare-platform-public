from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import fetch_all, fetch_one
from .services.market_intelligence import (
    get_sector_market,
    get_sector_stocks,
    get_stock_live_intelligence,
    normalize_code,
)
from .services.stock_outlook import analyze_stock_outlook


settings = get_settings()
app = FastAPI(
    title="A股全球智能投研平台 API",
    version="0.1.0",
    docs_url="/api/docs" if settings.ashare_environment != "production" else None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)


def envelope(data: Any, quality_status: str = "valid") -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    return {
        "as_of": now,
        "generated_at": now,
        "quality_status": quality_status,
        "data": data,
    }


def _latest_candidates(limit: int = 20) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    run = fetch_one(
        """
        SELECT *
        FROM prediction_runs
        WHERE status = 'completed'
        ORDER BY frozen_at DESC
        LIMIT 1
        """
    )
    if not run:
        return None, []
    rows = fetch_all(
        """
        SELECT
            cp.*, s.code, s.exchange, s.name, s.is_st,
            t.title AS event_title, t.summary AS event_summary,
            t.china_relevance_score, t.importance_score
        FROM candidate_predictions cp
        JOIN securities s ON s.id = cp.security_id
        LEFT JOIN trend_events t ON t.id = cp.primary_trend_id
        WHERE cp.run_id = %s
        ORDER BY cp.rank
        LIMIT %s
        """,
        (run["id"], limit),
    )
    return run, rows


@app.get("/api/v1/system/health")
def health() -> dict[str, Any]:
    try:
        db = fetch_one("SELECT NOW() AS now, current_database() AS database")
        sources = fetch_all(
            """
            SELECT
                s.name, s.region, s.language, s.authority_level, s.enabled,
                s.health_status, s.last_success_at, s.last_error,
                COUNT(d.id)::INTEGER AS document_count,
                MAX(COALESCE(d.published_at, d.fetched_at)) AS latest_document_at
            FROM global_sources s
            LEFT JOIN documents d ON d.source_id = s.id
            GROUP BY s.id
            ORDER BY s.authority_level DESC, s.name
            """
        )
        model_health = fetch_all(
            """
            SELECT model, available, checked_at, error_summary
            FROM ai_model_health
            ORDER BY model
            """
        )
        pipeline_counts = fetch_one(
            """
            SELECT
                (SELECT COUNT(*) FROM documents) AS documents,
                (SELECT COUNT(*) FROM event_clusters) AS event_clusters,
                (SELECT COUNT(*) FROM event_clusters WHERE status = 'pending_ai') AS pending_ai,
                (SELECT COUNT(*) FROM trend_events WHERE status = 'analyzed') AS analyzed_trends
            """
        )
        recent_ai_errors = fetch_one(
            """
            SELECT COUNT(*)::INTEGER AS error_count
            FROM ai_runs
            WHERE status = 'error' AND started_at >= NOW() - INTERVAL '1 hour'
            """
        )
        alerts: list[dict[str, str]] = []
        pending_count = int(pipeline_counts["pending_ai"])
        error_count = int(recent_ai_errors["error_count"])
        unhealthy_sources = [source for source in sources if source["enabled"] and source["health_status"] == "error"]
        if pending_count >= 100:
            alerts.append(
                {
                    "level": "warning",
                    "title": "自动分析队列积压",
                    "message": f"当前有 {pending_count} 个事件等待分析，系统正在自动消化。",
                }
            )
        if error_count:
            alerts.append(
                {
                    "level": "error",
                    "title": "DeepSeek 输出或调用异常",
                    "message": f"最近一小时有 {error_count} 次失败；系统会在下一增量周期重试，请检查模型可用性、API 余额和输出格式。",
                }
            )
        if unhealthy_sources:
            alerts.append(
                {
                    "level": "error",
                    "title": "信息源异常",
                    "message": f"{len(unhealthy_sources)} 个启用的信息源当前不可用，请检查来源覆盖。",
                }
            )
        return envelope(
            {
                "status": "ok",
                "database": db,
                "deepseek_configured": bool(settings.deepseek_api_key),
                "deepseek_models": model_health,
                "global_sources": sources,
                "pipeline_counts": pipeline_counts,
                "alerts": alerts,
            }
        )
    except Exception as exc:
        return envelope({"status": "degraded", "error": str(exc)}, "degraded")


@app.get("/api/v1/daily-brief")
def daily_brief() -> dict[str, Any]:
    run, candidates = _latest_candidates(20)
    trends = fetch_all(
        """
        SELECT id, title, summary, china_relevance_score, importance_score,
               confidence_score, expected_horizon, first_detected_at
        FROM trend_events
        WHERE status = 'analyzed'
        ORDER BY
            china_relevance_score DESC,
            importance_score DESC,
            first_detected_at DESC
        LIMIT 6
        """
    )
    simulation = fetch_one(
        """
        SELECT
            COUNT(*)::INTEGER AS cohort_count,
            COUNT(*) FILTER (WHERE status = 'active')::INTEGER AS active_cohorts,
            AVG(final_return) FILTER (WHERE status = 'closed') AS average_closed_return
        FROM simulation_cohorts
        """
    )
    quality = "valid" if run else "pending"
    return envelope(
        {
            "prediction_run": run,
            "candidates": candidates,
            "core_trends": trends,
            "simulation_summary": simulation,
            "methodology_notice": (
                "当前候选使用可审计事件驱动启发式基线，不是已经完成统计验证的上涨预测模型。"
            ),
        },
        quality,
    )


@app.get("/api/v1/candidates")
def candidates(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    run, rows = _latest_candidates(limit)
    return envelope({"prediction_run": run, "candidates": rows}, "valid" if run else "pending")


@app.get("/api/v1/simulation/performance")
def simulation_performance() -> dict[str, Any]:
    cohorts = fetch_all(
        """
        SELECT
            sc.*, pr.prediction_date, pr.model_version,
            latest.session_date AS latest_session_date,
            latest.market_value, latest.return_pct, latest.active_positions
        FROM simulation_cohorts sc
        JOIN prediction_runs pr ON pr.id = sc.run_id
        LEFT JOIN LATERAL (
            SELECT session_date, market_value, return_pct, active_positions
            FROM simulation_valuations sv
            WHERE sv.cohort_id = sc.id
            ORDER BY session_date DESC
            LIMIT 1
        ) latest ON TRUE
        ORDER BY sc.started_at DESC
        LIMIT 60
        """
    )
    positions = fetch_all(
        """
        SELECT
            sp.*, s.code, s.exchange, s.name,
            cp.rank, cp.final_score, cp.transmission_channel,
            pr.prediction_date
        FROM simulation_positions sp
        JOIN simulation_cohorts sc ON sc.id = sp.cohort_id
        JOIN prediction_runs pr ON pr.id = sc.run_id
        JOIN candidate_predictions cp ON cp.id = sp.prediction_id
        JOIN securities s ON s.id = sp.security_id
        WHERE sc.status = 'active'
        ORDER BY sc.started_at DESC, cp.rank
        LIMIT 200
        """
    )
    valuations = fetch_all(
        """
        SELECT sv.*, sc.name
        FROM simulation_valuations sv
        JOIN simulation_cohorts sc ON sc.id = sv.cohort_id
        ORDER BY sv.session_date DESC, sv.cohort_id DESC
        LIMIT 300
        """
    )
    summary = fetch_one(
        """
        SELECT
            COUNT(*)::INTEGER AS total_cohorts,
            COUNT(*) FILTER (WHERE status = 'active')::INTEGER AS active_cohorts,
            COUNT(*) FILTER (WHERE status = 'closed')::INTEGER AS closed_cohorts,
            AVG(final_return) FILTER (WHERE status = 'closed') AS average_return,
            AVG(final_excess_return) FILTER (WHERE status = 'closed') AS average_excess_return,
            COUNT(*) FILTER (WHERE final_return > 0)::INTEGER AS profitable_cohorts
        FROM simulation_cohorts
        """
    )
    return envelope(
        {
            "summary": summary,
            "cohorts": cohorts,
            "active_positions": positions,
            "valuations": valuations,
        }
    )


@app.get("/api/v1/global-events")
def global_events(
    limit: int = Query(default=30, ge=1, le=100),
) -> dict[str, Any]:
    rows = fetch_all(
        """
        SELECT
            ec.id,
            ec.title,
            ec.summary,
            ec.status AS analysis_status,
            ec.document_count,
            ec.regions,
            ec.source_names,
            ec.first_published_at,
            ec.last_published_at,
            ec.updated_at,
            ec.trend_id,
            t.china_relevance_score,
            t.importance_score,
            t.confidence_score,
            t.expected_horizon,
            primary_document.source_url AS primary_source_url
        FROM event_clusters ec
        LEFT JOIN trend_events t ON t.id = ec.trend_id
        LEFT JOIN LATERAL (
            SELECT d.source_url
            FROM event_cluster_documents ecd
            JOIN documents d ON d.id = ecd.document_id
            WHERE ecd.cluster_id = ec.id
            ORDER BY
                CASE WHEN ecd.relation_type = 'primary' THEN 0 ELSE 1 END,
                COALESCE(d.published_at, d.fetched_at) DESC
            LIMIT 1
        ) primary_document ON TRUE
        WHERE ec.status = 'analyzed'
        ORDER BY ec.last_published_at DESC NULLS LAST, ec.id DESC
        LIMIT %s
        """,
        (limit,),
    )
    return envelope(rows)


@app.get("/api/v1/global-information")
def global_information(
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rows = fetch_all(
        """
        SELECT
            d.id,
            COALESCE(d.translated_title, d.title) AS title,
            COALESCE(d.translated_summary, d.summary) AS summary,
            d.title AS original_title,
            d.summary AS original_summary,
            d.source_url,
            d.published_at,
            d.fetched_at,
            d.known_at,
            d.region,
            d.language,
            d.quality_status,
            s.name AS source_name,
            ecd.cluster_id
        FROM documents d
        JOIN global_sources s ON s.id = d.source_id
        LEFT JOIN event_cluster_documents ecd ON ecd.document_id = d.id
        WHERE d.document_type IN ('global_news', 'x_post', 'domestic_news', 'announcement')
        ORDER BY COALESCE(d.published_at, d.fetched_at) DESC
        LIMIT %s
        """,
        (limit,),
    )
    return envelope(rows)


@app.get("/api/v1/global-market/snapshot")
def global_market_snapshot() -> dict[str, Any]:
    rows = fetch_all(
        """
        SELECT DISTINCT ON (mi.id)
            mi.code, mi.name, mi.asset_class, mi.region, mi.currency,
            mi.health_status, mi.last_success_at, mi.last_error,
            ms.observed_at, ms.price, ms.open, ms.high, ms.low,
            ms.previous_close, ms.change_percent, ms.fetched_at,
            ms.known_at, ms.source, ms.quality_status
        FROM market_instruments mi
        LEFT JOIN market_snapshots ms ON ms.instrument_id = mi.id
        WHERE mi.enabled = TRUE
        ORDER BY mi.id, ms.observed_at DESC NULLS LAST
        """
    )
    return envelope(rows)


@app.get("/api/v1/global-market/{instrument_code}/history")
def global_market_history(
    instrument_code: str,
    limit: int = Query(default=100, ge=1, le=1000),
) -> dict[str, Any]:
    instrument = fetch_one(
        "SELECT * FROM market_instruments WHERE code = %s",
        (instrument_code.upper(),),
    )
    if not instrument:
        raise HTTPException(status_code=404, detail="Global market instrument not found")
    rows = fetch_all(
        """
        SELECT
            observed_at, price, open, high, low, previous_close,
            change_percent, fetched_at, known_at, source, quality_status
        FROM market_snapshots
        WHERE instrument_id = %s
        ORDER BY observed_at DESC
        LIMIT %s
        """,
        (instrument["id"], limit),
    )
    return envelope({"instrument": instrument, "snapshots": rows})


@app.get("/api/v1/global-events/{event_id}/impact")
def global_event_impact(event_id: int) -> dict[str, Any]:
    event = fetch_one("SELECT * FROM event_clusters WHERE id = %s", (event_id,))
    if not event:
        raise HTTPException(status_code=404, detail="Global event not found")

    trend_id = event.get("trend_id")
    if not trend_id:
        return envelope(
            {
                "event": event,
                "analysis_status": "pending_ai",
                "trend": None,
                "impact_hypotheses": [],
                "evidence": _event_evidence(event_id),
            },
            "pending",
        )

    hypotheses = fetch_all(
        """
        SELECT *
        FROM impact_hypotheses
        WHERE trend_id = %s
        ORDER BY ai_impact_score DESC, confidence_score DESC
        """,
        (trend_id,),
    )
    trend = fetch_one("SELECT * FROM trend_events WHERE id = %s", (trend_id,))
    return envelope(
        {
            "event": event,
            "analysis_status": "analyzed",
            "trend": trend,
            "impact_hypotheses": hypotheses,
            "evidence": _event_evidence(event_id),
        }
    )


def _event_evidence(event_id: int) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT
            d.id, d.title, d.summary, d.source_url, d.published_at,
            d.fetched_at, d.known_at, s.name AS source_name,
            ecd.relation_type, ecd.similarity_score
        FROM event_cluster_documents ecd
        JOIN documents d ON d.id = ecd.document_id
        JOIN global_sources s ON s.id = d.source_id
        WHERE ecd.cluster_id = %s
        ORDER BY
            CASE WHEN ecd.relation_type = 'primary' THEN 0 ELSE 1 END,
            d.published_at DESC NULLS LAST
        """,
        (event_id,),
    )


@app.get("/api/v1/global-events/{event_id}/sectors")
def global_event_sectors(event_id: int) -> dict[str, Any]:
    event = fetch_one("SELECT * FROM event_clusters WHERE id = %s", (event_id,))
    if not event:
        raise HTTPException(status_code=404, detail="Global event not found")
    if not event.get("trend_id"):
        return envelope([], "pending")
    rows = fetch_all(
        """
        SELECT *
        FROM impact_hypotheses
        WHERE trend_id = %s AND target_type = 'sector'
        ORDER BY ai_impact_score DESC, confidence_score DESC
        """,
        (event["trend_id"],),
    )
    return envelope(rows)


@app.get("/api/v1/global-events/{event_id}/stocks")
def global_event_stocks(event_id: int) -> dict[str, Any]:
    event = fetch_one("SELECT * FROM event_clusters WHERE id = %s", (event_id,))
    if not event:
        raise HTTPException(status_code=404, detail="Global event not found")
    if not event.get("trend_id"):
        return envelope([], "pending")
    rows = fetch_all(
        """
        SELECT *
        FROM impact_hypotheses
        WHERE trend_id = %s AND target_type = 'security'
        ORDER BY ai_impact_score DESC, confidence_score DESC
        """,
        (event["trend_id"],),
    )
    return envelope(rows)


@app.get("/api/v1/stocks/{code}/intelligence")
async def stock_intelligence(code: str) -> dict[str, Any]:
    normalized_code = normalize_code(code)
    security = fetch_one("SELECT * FROM securities WHERE code = %s", (normalized_code,))
    company = None
    impacts: list[dict[str, Any]] = []
    sectors: list[dict[str, Any]] = []
    if security:
        company = fetch_one(
            "SELECT * FROM company_profiles WHERE security_id = %s ORDER BY known_at DESC LIMIT 1",
            (security["id"],),
        )
        impacts = fetch_all(
            """
            SELECT tsr.*, t.title AS event_title, t.summary AS event_summary
            FROM trend_security_relations tsr
            JOIN trend_events t ON t.id = tsr.trend_id
            WHERE tsr.security_id = %s
            ORDER BY tsr.ai_impact_score DESC
            """,
            (security["id"],),
        )
        sectors = fetch_all(
            """
            SELECT s.*, ssr.relation_type, ssr.relation_strength, ssr.verification_status
            FROM security_sector_relations ssr
            JOIN sectors s ON s.id = ssr.sector_id
            WHERE ssr.security_id = %s
            ORDER BY ssr.relation_strength DESC
            """,
            (security["id"],),
        )
    try:
        live = await get_stock_live_intelligence(normalized_code)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return envelope(
        {
            "security": security,
            "company": company,
            "global_impacts": impacts,
            "verified_sectors": sectors,
            "live_intelligence": live,
        },
        live["quality_status"],
    )


@app.post("/api/v1/stocks/{code}/outlook-analysis")
async def stock_outlook_analysis(code: str) -> dict[str, Any]:
    normalized_code = normalize_code(code)
    try:
        live = await get_stock_live_intelligence(normalized_code, include_documents=False)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    global_market = fetch_all(
        """
        SELECT DISTINCT ON (mi.id)
            mi.code, mi.name, mi.asset_class, mi.region,
            ms.observed_at, ms.price, ms.previous_close, ms.change_percent,
            ms.quality_status
        FROM market_instruments mi
        LEFT JOIN market_snapshots ms ON ms.instrument_id = mi.id
        WHERE mi.enabled = TRUE
        ORDER BY mi.id, ms.observed_at DESC NULLS LAST
        """
    )
    try:
        result = await asyncio.to_thread(analyze_stock_outlook, normalized_code, live, global_market)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"DeepSeek 个股走势分析失败：{str(exc)[:300]}") from exc
    return envelope(result)


@app.get("/api/v1/sectors/market")
async def sector_market(limit: int = Query(default=30, ge=1, le=100)) -> dict[str, Any]:
    return envelope(await get_sector_market(limit))


@app.get("/api/v1/securities/search")
def security_search(
    q: str = Query(min_length=1, max_length=30),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    normalized = normalize_code(q)
    pattern = f"%{q.strip()}%"
    rows = fetch_all(
        """
        SELECT
            s.id, s.code, s.exchange, s.name, s.list_date, s.status, s.is_st,
            ARRAY_REMOVE(ARRAY_AGG(DISTINCT sec.name), NULL) AS industries
        FROM securities s
        LEFT JOIN security_sector_relations ssr ON ssr.security_id = s.id
        LEFT JOIN sectors sec ON sec.id = ssr.sector_id
        WHERE s.code LIKE %s OR s.name ILIKE %s
        GROUP BY s.id
        ORDER BY
            CASE WHEN s.code = %s THEN 0 ELSE 1 END,
            s.code
        LIMIT %s
        """,
        (f"{normalized}%", pattern, normalized, limit),
    )
    return envelope(rows)


@app.get("/api/v1/sectors/catalog")
def sector_catalog(limit: int = Query(default=200, ge=1, le=1000)) -> dict[str, Any]:
    rows = fetch_all(
        """
        SELECT
            sec.id, sec.code, sec.name, sec.sector_type,
            sec.classification_source, COUNT(ssr.security_id)::INTEGER AS stock_count
        FROM sectors sec
        LEFT JOIN security_sector_relations ssr ON ssr.sector_id = sec.id
        GROUP BY sec.id
        ORDER BY stock_count DESC, sec.name
        LIMIT %s
        """,
        (limit,),
    )
    return envelope(rows)


@app.get("/api/v1/sectors/{sector_code}/stocks")
async def sector_stocks(
    sector_code: str,
    limit: int = Query(default=50, ge=1, le=100),
) -> dict[str, Any]:
    try:
        data = await get_sector_stocks(sector_code, limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return envelope(data)


@app.get("/api/v1/data-capabilities")
def data_capabilities() -> dict[str, Any]:
    capabilities = fetch_all(
        """
        SELECT domain, capability_name, source_priority, update_frequency,
               quality_status, last_success_at
        FROM data_capabilities
        ORDER BY domain, capability_name
        """
    )
    return envelope(capabilities)


@app.get("/api/v1/system/ai-runs")
def ai_runs(limit: int = Query(default=30, ge=1, le=100)) -> dict[str, Any]:
    rows = fetch_all(
        """
        SELECT
            id, task_type, model, prompt_version, cluster_id, trend_id,
            started_at, finished_at, status, prompt_tokens,
            completion_tokens, total_tokens, estimated_cost, error_summary
        FROM ai_runs
        ORDER BY started_at DESC
        LIMIT %s
        """,
        (limit,),
    )
    return envelope(rows)


@app.get("/api/v1/system/source-coverage")
def source_coverage() -> dict[str, Any]:
    rows = fetch_all(
        """
        SELECT
            s.id, s.name, s.source_type, s.feed_url, s.region, s.language,
            s.authority_level, s.update_frequency, s.source_config, s.enabled, s.health_status,
            s.last_success_at, s.last_error,
            COUNT(d.id)::INTEGER AS document_count,
            MAX(COALESCE(d.published_at, d.fetched_at)) AS latest_document_at
        FROM global_sources s
        LEFT JOIN documents d ON d.source_id = s.id
        GROUP BY s.id
        ORDER BY s.enabled DESC, s.authority_level DESC, s.name
        """
    )
    return envelope(rows)


@app.get("/api/v1/system/jobs")
def jobs(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
    rows = fetch_all(
        """
        SELECT
            id, job_name, scheduled_at, started_at, finished_at, status,
            attempt, rows_processed, error_summary, metrics
        FROM job_runs
        ORDER BY started_at DESC
        LIMIT %s
        """,
        (limit,),
    )
    return envelope(rows)
