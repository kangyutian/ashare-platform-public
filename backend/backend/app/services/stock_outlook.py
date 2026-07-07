from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from statistics import pstdev
from typing import Any

import httpx
from psycopg.types.json import Jsonb

from ..config import get_settings
from ..db import connection
from ..schemas import StockOutlookPayload


PROMPT_VERSION = "stock-outlook-v1-on-demand"
SYSTEM_PROMPT = """
你是中国A股个股走势研判助手。请只使用输入中的三类数据：
1. 全球市场最新快照；
2. 股票基础信息、估值和公司简介；
3. 股票历史走势与已计算的技术指标。
不得使用新闻、公告、事件影响结论或输入以外的信息。
目标是研判未来五个交易日更可能上涨、下跌、横盘或不确定，并说明依据与风险。
这不是确定性预测，不得承诺收益，不得给出目标价格、价格区间或实盘下单指令。
输出严格JSON，中文摘要不超过180字，每类依据最多4条，每条不超过80字。
""".strip()


def percent_change(start: float, end: float) -> float:
    return round((end / start - 1) * 100, 4) if start else 0


def moving_average(values: list[float], period: int) -> float | None:
    return round(sum(values[-period:]) / period, 4) if len(values) >= period else None


def build_trend_metrics(history: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [row for row in history if float(row.get("close") or 0) > 0]
    closes = [float(row["close"]) for row in rows]
    returns = [
        (closes[index] / closes[index - 1] - 1) * 100
        for index in range(1, len(closes))
        if closes[index - 1]
    ]

    def period_return(period: int) -> float | None:
        if len(closes) <= period:
            return None
        return percent_change(closes[-period - 1], closes[-1])

    recent = rows[-20:]
    latest = closes[-1] if closes else 0
    return {
        "latest_close": latest,
        "return_5d": period_return(5),
        "return_20d": period_return(20),
        "return_60d": period_return(60),
        "ma5": moving_average(closes, 5),
        "ma20": moving_average(closes, 20),
        "ma60": moving_average(closes, 60),
        "volatility_20d": round(pstdev(returns[-20:]), 4) if len(returns) >= 2 else None,
        "high_20d": max((float(row["high"]) for row in recent), default=None),
        "low_20d": min((float(row["low"]) for row in recent), default=None),
        "distance_to_ma20_pct": (
            percent_change(moving_average(closes, 20) or 0, latest)
            if moving_average(closes, 20)
            else None
        ),
        "observations": len(rows),
        "latest_date": rows[-1]["date"] if rows else None,
    }


def normalize_outlook(payload: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(payload)
    confidence = normalized.get("confidence_score")
    if isinstance(confidence, (int, float)) and math.isfinite(confidence):
        normalized["confidence_score"] = max(0, min(100, confidence))
    for key in ("global_market_basis", "stock_basis", "trend_basis", "risk_conditions"):
        values = normalized.get(key)
        if isinstance(values, list):
            normalized[key] = [str(value)[:160] for value in values[:4]]
    return normalized


def start_audit(code: str) -> int:
    settings = get_settings()
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO ai_runs (task_type, model, prompt_version, input_document_ids)
            VALUES ('stock_outlook_on_demand', %s, %s, %s)
            RETURNING id
            """,
            (settings.deepseek_reasoning_model, PROMPT_VERSION, Jsonb([])),
        )
        run_id = cursor.fetchone()["id"]
        conn.commit()
    return run_id


def finish_audit(
    run_id: int,
    *,
    status: str,
    output: dict[str, Any] | None = None,
    usage: dict[str, int] | None = None,
    error: str | None = None,
) -> None:
    usage = usage or {}
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE ai_runs
            SET finished_at = NOW(), status = %s,
                prompt_tokens = %s, completion_tokens = %s, total_tokens = %s,
                output_json = %s, error_summary = %s
            WHERE id = %s
            """,
            (
                status,
                usage.get("prompt_tokens"),
                usage.get("completion_tokens"),
                usage.get("total_tokens"),
                Jsonb(output) if output else None,
                error[:500] if error else None,
                run_id,
            ),
        )
        conn.commit()


def analyze_stock_outlook(
    code: str,
    live: dict[str, Any],
    global_market_context: list[dict[str, Any]],
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.deepseek_api_key:
        raise RuntimeError("DEEPSEEK_API_KEY is not configured")
    modules = live.get("modules", {})
    history = modules.get("price_history") or []
    trend_metrics = build_trend_metrics(history)
    analysis_input = {
        "as_of": datetime.now(timezone.utc),
        "stock_code": code,
        "global_market_context": global_market_context,
        "stock_base_information": {
            "quote": modules.get("quote"),
            "company": modules.get("company"),
            "latest_financial_period": (modules.get("financials") or [None])[0],
        },
        "stock_trend_information": {
            "metrics": trend_metrics,
            "recent_daily_bars": history[-60:],
        },
        "excluded_inputs": ["news", "announcements", "event impact conclusions"],
        "required_schema": StockOutlookPayload.model_json_schema(),
    }
    payload = {
        "model": settings.deepseek_reasoning_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(analysis_input, ensure_ascii=False, default=str),
            },
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
        "max_tokens": 2500,
    }
    run_id = start_audit(code)
    try:
        with httpx.Client(timeout=150) as client:
            response = client.post(
                f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.deepseek_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
            body = response.json()
        normalized = normalize_outlook(json.loads(body["choices"][0]["message"]["content"]))
        analysis = StockOutlookPayload.model_validate(normalized)
        usage = {
            key: int(value)
            for key, value in body.get("usage", {}).items()
            if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
            and isinstance(value, int)
        }
        result = {
            "stock_code": code,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "model": body.get("model", settings.deepseek_reasoning_model),
            "prompt_version": PROMPT_VERSION,
            "trend_metrics": trend_metrics,
            "analysis": analysis.model_dump(mode="json"),
        }
        finish_audit(run_id, status="completed", output=result, usage=usage)
        return result
    except Exception as exc:
        finish_audit(run_id, status="error", error=str(exc))
        raise
