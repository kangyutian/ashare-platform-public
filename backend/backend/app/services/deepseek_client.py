from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from ..config import get_settings
from ..db import connection
from ..schemas import ImpactAnalysisPayload


SYSTEM_PROMPT = """
你是全球与中国信息到中国A股影响传导分析器。只能基于输入证据进行推理。
目标是判断全球或中国事件如何通过需求、供给、成本、价格、政策、资金或情绪传导至中国，
再推导受益或受损的A股板块、产业链环节与上市公司候选。
必须区分事实、推断和未知；必须提供反方证据、失效条件和后续验证问题。
个股候选的target_id应尽可能填写六位A股代码；板块名称优先使用输入的有效A股行业名称。
输入中的source_provided_related_stock仅表示原始信息源提及的股票线索，不等于业务关联已验证或推荐。
targets最多输出8项，只保留对A股传导最明确、最需要后续验证的板块或个股。
所有score字段必须使用0到100之间的非负数；负面影响使用impact_direction表达，不能使用负分。
event_summary_zh不超过180个汉字；transmission_summary不超过180个汉字；
每个reasoning_summary不超过120个汉字；每项目标最多给出3条失效条件。
输出严格JSON，不要输出Markdown。
event_title和event_summary_zh必须使用简体中文；专有名词可在中文后保留英文缩写。
""".strip()


class DeepSeekUnavailable(RuntimeError):
    pass


@dataclass
class DeepSeekResult:
    analysis: ImpactAnalysisPayload
    model: str
    usage: dict[str, int]


SCORE_FIELDS = {
    "ai_impact_score",
    "confidence_score",
    "china_relevance_score",
    "importance_score",
}


def normalize_analysis_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(payload)
    for field in SCORE_FIELDS:
        if field in normalized and isinstance(normalized[field], (int, float)):
            normalized[field] = max(0, min(100, normalized[field]))
    targets = normalized.get("targets")
    if isinstance(targets, list):
        normalized["targets"] = [
            normalize_analysis_payload(item) if isinstance(item, dict) else item
            for item in targets[:8]
        ]
    return normalized


def request_analysis(
    *,
    settings: Any,
    evidence: list[dict[str, Any]],
    global_market_context: list[dict[str, Any]],
    valid_a_share_sectors: list[str],
    response_schema: dict[str, Any],
    compact: bool,
) -> tuple[dict[str, Any], str, dict[str, int]]:
    compact_instruction = (
        "上一次输出未通过结构校验。请极度精简：targets最多4项，"
        "摘要不超过120字，单条推理不超过80字，只输出完整JSON。"
        if compact
        else ""
    )
    payload = {
        "model": settings.deepseek_reasoning_model,
        "messages": [
            {"role": "system", "content": f"{SYSTEM_PROMPT}\n{compact_instruction}".strip()},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "evidence": evidence,
                        "global_market_context": global_market_context,
                        "valid_a_share_sectors": valid_a_share_sectors,
                        "required_schema": response_schema,
                    },
                    ensure_ascii=False,
                    default=str,
                ),
            },
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
        "max_tokens": 4500 if compact else 8000,
    }
    headers = {
        "Authorization": f"Bearer {settings.deepseek_api_key}",
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=120) as client:
        response = client.post(
            f"{settings.deepseek_base_url.rstrip('/')}/chat/completions",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
        body = response.json()
    usage = {
        key: int(value)
        for key, value in body.get("usage", {}).items()
        if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
        and isinstance(value, int)
    }
    return json.loads(body["choices"][0]["message"]["content"]), body.get(
        "model", settings.deepseek_reasoning_model
    ), usage


def validate_configured_models() -> dict[str, Any]:
    settings = get_settings()
    configured_models = {
        settings.deepseek_extraction_model,
        settings.deepseek_reasoning_model,
    }
    if not settings.deepseek_api_key:
        return {
            "configured": False,
            "available_models": [],
            "missing_models": sorted(configured_models),
        }

    headers = {"Authorization": f"Bearer {settings.deepseek_api_key}"}
    checked_at = datetime.now(timezone.utc)
    try:
        with httpx.Client(timeout=30) as client:
            response = client.get(
                f"{settings.deepseek_base_url.rstrip('/')}/models",
                headers=headers,
            )
            response.raise_for_status()
            available_models = {
                item["id"] for item in response.json().get("data", []) if item.get("id")
            }
        error_summary = None
    except Exception as exc:
        available_models = set()
        error_summary = str(exc)[:500]

    with connection() as conn, conn.cursor() as cursor:
        for model in configured_models:
            cursor.execute(
                """
                INSERT INTO ai_model_health (model, available, checked_at, error_summary)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (model) DO UPDATE SET
                    available = EXCLUDED.available,
                    checked_at = EXCLUDED.checked_at,
                    error_summary = EXCLUDED.error_summary
                """,
                (model, model in available_models, checked_at, error_summary),
            )
        cursor.execute(
            "DELETE FROM ai_model_health WHERE NOT (model = ANY(%s::text[]))",
            (sorted(configured_models),),
        )
        conn.commit()

    missing_models = sorted(configured_models - available_models)
    return {
        "configured": True,
        "available_models": sorted(available_models),
        "missing_models": missing_models,
        "error": error_summary,
    }


def analyze_event(documents: list[dict[str, Any]]) -> DeepSeekResult:
    settings = get_settings()
    if not settings.deepseek_api_key:
        raise DeepSeekUnavailable("DEEPSEEK_API_KEY is not configured")

    evidence = [
        {
            "document_id": item["id"],
            "title": item["title"],
            "summary": item.get("summary", ""),
            "source_url": item["source_url"],
            "published_at": item.get("published_at"),
            "fetched_at": item.get("fetched_at"),
            "known_at": item.get("known_at"),
            "source": item.get("source_name"),
            "entities": item.get("entities", []),
        }
        for item in documents
    ]
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT DISTINCT ON (mi.id)
                mi.code, mi.name, mi.asset_class, mi.region,
                ms.observed_at, ms.price, ms.previous_close, ms.change_percent,
                ms.known_at, ms.quality_status
            FROM market_instruments mi
            LEFT JOIN market_snapshots ms ON ms.instrument_id = mi.id
            WHERE mi.enabled = TRUE
            ORDER BY mi.id, ms.observed_at DESC NULLS LAST
            """
        )
        global_market_context = list(cursor.fetchall())
        cursor.execute(
            """
            SELECT name
            FROM sectors
            WHERE sector_type = 'industry'
            ORDER BY name
            """
        )
        valid_a_share_sectors = [row["name"] for row in cursor.fetchall()]

    response_schema = ImpactAnalysisPayload.model_json_schema()
    first_error: Exception | None = None
    for compact in (False, True):
        try:
            content, model, usage = request_analysis(
                settings=settings,
                evidence=evidence,
                global_market_context=global_market_context,
                valid_a_share_sectors=valid_a_share_sectors,
                response_schema=response_schema,
                compact=compact,
            )
            analysis = ImpactAnalysisPayload.model_validate(normalize_analysis_payload(content))
            break
        except (json.JSONDecodeError, ValueError) as exc:
            if compact:
                raise RuntimeError(
                    f"DeepSeek compact retry failed after initial validation error: {first_error}; {exc}"
                ) from exc
            first_error = exc
    else:
        raise RuntimeError("DeepSeek analysis failed without a result")
    return DeepSeekResult(
        analysis=analysis,
        model=model,
        usage=usage,
    )
