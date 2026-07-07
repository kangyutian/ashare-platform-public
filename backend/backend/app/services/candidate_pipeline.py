from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from ..db import connection
from .market_intelligence import get_stock_live_intelligence


MODEL_VERSION = "event-impact-heuristic-v0.1"
SHANGHAI = ZoneInfo("Asia/Shanghai")


def clamp(value: float, lower: float = 0, upper: float = 100) -> float:
    return max(lower, min(upper, value))


def quote_change_percent(quote: dict[str, Any]) -> float:
    price = float(quote.get("price") or 0)
    previous = float(quote.get("previous_close") or 0)
    return ((price - previous) / previous) * 100 if previous > 0 else 0


def business_relevance(
    company: dict[str, Any] | None,
    quote: dict[str, Any],
    context: str,
) -> float:
    if not company:
        return 20
    searchable = " ".join(
        [
            str(company.get("business") or ""),
            str(company.get("company_summary") or ""),
            str(quote.get("industry") or ""),
            " ".join(quote.get("concepts") or []),
        ]
    ).lower()
    tokens = {
        token.lower()
        for token in context.replace("，", " ").replace("、", " ").replace("/", " ").split()
        if len(token.strip()) >= 2
    }
    for phrase in re.findall(r"[\u4e00-\u9fff]{2,}", context):
        tokens.update(
            phrase[index : index + width]
            for width in (2, 3, 4)
            for index in range(max(0, len(phrase) - width + 1))
        )
    matches = sum(1 for token in tokens if token in searchable)
    concept_matches = sum(
        1 for concept in quote.get("concepts") or [] if str(concept).lower() in context.lower()
    )
    return clamp(45 + matches * 6 + concept_matches * 8, 0, 90)


def financial_quality(quote: dict[str, Any], financials: list[dict[str, Any]]) -> float:
    score = 45.0
    roe = float(quote.get("roe") or 0)
    if roe > 15:
        score += 20
    elif roe > 8:
        score += 12
    elif roe < 0:
        score -= 20
    if financials:
        latest = financials[0]
        revenue_yoy = float(latest.get("operating_revenue_yoy") or 0)
        profit_yoy = float(latest.get("net_profit_yoy") or 0)
        score += clamp(revenue_yoy, -20, 20) * 0.35
        score += clamp(profit_yoy, -30, 30) * 0.45
    return clamp(score)


def market_validation(quote: dict[str, Any]) -> float:
    change = quote_change_percent(quote)
    turnover = float(quote.get("turnover_rate") or 0)
    amount = float(quote.get("amount") or 0)
    liquidity_bonus = 12 if amount >= 500_000_000 else 6 if amount >= 100_000_000 else 0
    return clamp(50 + clamp(change, -8, 8) * 4 + min(turnover, 8) * 1.5 + liquidity_bonus)


def risk_penalty(security: dict[str, Any], quote: dict[str, Any], company: dict[str, Any] | None) -> float:
    penalty = 0.0
    pe = float(quote.get("pe") or 0)
    pb = float(quote.get("pb") or 0)
    change = quote_change_percent(quote)
    amount = float(quote.get("amount") or 0)
    if security.get("is_st"):
        penalty += 100
    if not company:
        penalty += 15
    if pe < 0:
        penalty += 18
    elif pe > 100:
        penalty += 15
    elif pe > 60:
        penalty += 8
    if pb > 10:
        penalty += 8
    if change >= 9.5:
        penalty += 15
    if amount < 30_000_000:
        penalty += 20
    return clamp(penalty)


def calculate_scores(
    relation: dict[str, Any],
    security: dict[str, Any],
    live: dict[str, Any],
) -> dict[str, float]:
    quote = live["modules"]["quote"]
    company = live["modules"]["company"]
    financials = live["modules"]["financials"]
    event_score = clamp(
        float(relation["ai_impact_score"]) * 0.5
        + float(relation["relation_strength"]) * 0.2
        + float(relation["china_relevance_score"]) * 0.18
        + float(relation["importance_score"]) * 0.12
    )
    context = " ".join(
        [
            str(relation.get("event_title") or ""),
            str(relation.get("event_summary") or ""),
            str(relation.get("transmission_channel") or ""),
        ]
    )
    business = business_relevance(company, quote, context)
    market = market_validation(quote)
    financial = financial_quality(quote, financials)
    risk = risk_penalty(security, quote, company)
    final = clamp(
        event_score * 0.45
        + business * 0.20
        + market * 0.20
        + financial * 0.15
        - risk * 0.25
    )
    return {
        "event_score": event_score,
        "business_relevance_score": business,
        "market_validation_score": market,
        "financial_quality_score": financial,
        "risk_penalty": risk,
        "final_score": final,
        "upside_probability": clamp(45 + (final - 50) * 0.55, 20, 78),
        "expected_excess_return": clamp((final - 50) * 0.08, -3, 4.5),
    }


def candidate_relations(limit: int = 40) -> list[dict[str, Any]]:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT DISTINCT ON (s.id)
                s.id AS security_id, s.code, s.exchange, s.name, s.is_st,
                tsr.trend_id, tsr.transmission_channel, tsr.ai_impact_score,
                tsr.relation_strength, tsr.invalidation_conditions,
                t.title AS event_title, t.summary AS event_summary,
                t.china_relevance_score, t.importance_score, t.confidence_score,
                t.first_detected_at,
                d.source_url AS evidence_url, d.title AS evidence_title
            FROM trend_security_relations tsr
            JOIN securities s ON s.id = tsr.security_id
            JOIN trend_events t ON t.id = tsr.trend_id
            LEFT JOIN documents d ON d.id = tsr.evidence_document_id
            WHERE s.status = 'active'
              AND s.is_st = FALSE
              AND t.status = 'analyzed'
              AND t.first_detected_at >= NOW() - INTERVAL '45 days'
            ORDER BY
                s.id,
                (tsr.ai_impact_score * 0.55
                 + tsr.relation_strength * 0.20
                 + t.china_relevance_score * 0.15
                 + t.importance_score * 0.10) DESC
            LIMIT %s
            """,
            (limit,),
        )
        return list(cursor.fetchall())


async def _fetch_live_candidates(relations: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    semaphore = asyncio.Semaphore(3)

    async def fetch(relation: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
        async with semaphore:
            live = await get_stock_live_intelligence(relation["code"])
        if not live["modules"]["quote"]:
            return None
        return relation, live

    results = await asyncio.gather(*(fetch(relation) for relation in relations), return_exceptions=True)
    return [item for item in results if isinstance(item, tuple)]


def _persist_quote_snapshot(
    cursor: Any,
    security_id: int,
    quote: dict[str, Any],
    session_date: Any,
    snapshot_type: str,
    observed_at: datetime,
    quality_status: str,
) -> None:
    cursor.execute(
        """
        INSERT INTO security_quote_snapshots (
            security_id, session_date, snapshot_type, observed_at, price,
            previous_close, change_percent, amount, turnover_rate, market_cap,
            pe, pb, roe, source, known_at, quality_status
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                'eastmoney_delayed_quote', %s, %s)
        ON CONFLICT (security_id, session_date, snapshot_type) DO UPDATE SET
            observed_at = EXCLUDED.observed_at,
            price = EXCLUDED.price,
            previous_close = EXCLUDED.previous_close,
            change_percent = EXCLUDED.change_percent,
            amount = EXCLUDED.amount,
            turnover_rate = EXCLUDED.turnover_rate,
            market_cap = EXCLUDED.market_cap,
            pe = EXCLUDED.pe,
            pb = EXCLUDED.pb,
            roe = EXCLUDED.roe,
            known_at = EXCLUDED.known_at,
            quality_status = EXCLUDED.quality_status
        """,
        (
            security_id,
            session_date,
            snapshot_type,
            observed_at,
            quote["price"],
            quote["previous_close"],
            quote_change_percent(quote),
            quote["amount"],
            quote["turnover_rate"],
            quote["market_cap"],
            quote["pe"],
            quote["pb"],
            quote["roe"],
            observed_at,
            quality_status,
        ),
    )


def persist_candidate_run(
    ranked: list[dict[str, Any]],
    frozen_at: datetime,
) -> dict[str, Any]:
    prediction_date = frozen_at.astimezone(SHANGHAI).date()
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT *
            FROM prediction_runs
            WHERE prediction_date = %s AND model_version = %s
            """,
            (prediction_date, MODEL_VERSION),
        )
        existing = cursor.fetchone()
        if existing:
            return {
                "run_id": existing["id"],
                "prediction_date": existing["prediction_date"],
                "candidate_count": existing["candidate_count"],
                "status": "already_frozen",
            }
        cursor.execute(
            """
            INSERT INTO prediction_runs (
                prediction_date, frozen_at, status, model_version,
                universe_type, candidate_count, source_trend_count, notes
            )
            VALUES (%s, %s, 'completed', %s, 'event_driven_verified', %s, %s, %s)
            RETURNING id
            """,
            (
                prediction_date,
                frozen_at,
                MODEL_VERSION,
                len(ranked),
                len({item["relation"]["trend_id"] for item in ranked}),
                "可审计事件驱动排序基线，不是已训练的上涨预测模型。",
            ),
        )
        run_id = cursor.fetchone()["id"]
        for rank, item in enumerate(ranked, start=1):
            relation = item["relation"]
            live = item["live"]
            quote = live["modules"]["quote"]
            scores = item["scores"]
            evidence = [
                {
                    "trend_id": relation["trend_id"],
                    "title": relation["event_title"],
                    "source_url": relation.get("evidence_url"),
                }
            ]
            cursor.execute(
                """
                INSERT INTO candidate_predictions (
                    run_id, rank, security_id, primary_trend_id, final_score,
                    event_score, business_relevance_score, market_validation_score,
                    financial_quality_score, risk_penalty, upside_probability,
                    expected_excess_return, price, previous_close, industry,
                    transmission_channel, thesis, risk_summary, evidence,
                    invalidation_conditions, known_at, quality_status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    run_id,
                    rank,
                    relation["security_id"],
                    relation["trend_id"],
                    scores["final_score"],
                    scores["event_score"],
                    scores["business_relevance_score"],
                    scores["market_validation_score"],
                    scores["financial_quality_score"],
                    scores["risk_penalty"],
                    scores["upside_probability"],
                    scores["expected_excess_return"],
                    quote["price"],
                    quote["previous_close"],
                    quote["industry"],
                    relation["transmission_channel"],
                    relation["event_summary"],
                    "；".join(relation["invalidation_conditions"] or []) or "等待后续市场与公司证据验证",
                    Jsonb(evidence),
                    Jsonb(relation["invalidation_conditions"] or []),
                    frozen_at,
                    live["quality_status"],
                ),
            )
            _persist_quote_snapshot(
                cursor,
                relation["security_id"],
                quote,
                prediction_date,
                "prediction",
                frozen_at,
                live["quality_status"],
            )
        conn.commit()
    return {"run_id": run_id, "prediction_date": prediction_date, "candidate_count": len(ranked)}


async def generate_candidates() -> dict[str, Any]:
    relations = candidate_relations()
    live_rows = await _fetch_live_candidates(relations)
    ranked: list[dict[str, Any]] = []
    for relation, live in live_rows:
        scores = calculate_scores(relation, relation, live)
        if scores["risk_penalty"] >= 100 or float(live["modules"]["quote"]["price"]) <= 0:
            continue
        ranked.append({"relation": relation, "live": live, "scores": scores})
    ranked.sort(key=lambda item: item["scores"]["final_score"], reverse=True)
    return persist_candidate_run(ranked[:20], datetime.now(timezone.utc))
