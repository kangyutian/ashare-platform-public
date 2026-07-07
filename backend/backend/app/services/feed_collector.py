from __future__ import annotations

import hashlib
import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from psycopg.types.json import Jsonb

from ..config import get_settings
from ..db import connection


USER_AGENT = "AshareGlobalIntelligence/0.1 (+personal research)"
TAG_RE = re.compile(r"<[^>]+>")
X_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
STOCK_CODE_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
MATERIAL_ANNOUNCEMENT_RE = re.compile(
    r"重大|中标|合同|订单|重组|收购|并购|增持|减持|回购|业绩预告|业绩快报|"
    r"风险提示|处罚|立案|诉讼|仲裁|停产|复产|涨价|投资|融资|募投|"
    r"控制权|股权激励|分红|退市|停牌|复牌"
)
HIGH_VALUE_INFORMATION_RE = re.compile(
    r"降息|加息|利率|降准|准备金|流动性|逆回购|量化宽松|货币政策|财政政策|"
    r"监管|新规|禁令|制裁|关税|贸易战|出口管制|反倾销|调查|处罚|立案|"
    r"战争|冲突|袭击|停火|地缘|供应中断|停产|复产|短缺|涨价|限产|"
    r"重大合同|中标|订单|重组|收购|并购|回购|业绩预告|业绩快报|控制权|"
    r"芯片|半导体|人工智能|算力|机器人|新能源|核电|稀土|锂|铜|黄金|"
    r"原油|天然气|航运|港口|医药|创新药|"
    r"rate cut|rate hike|interest rate|reserve requirement|liquidity|"
    r"monetary policy|fiscal policy|regulation|rule|ban|sanction|tariff|"
    r"export control|investigation|enforcement|penalty|war|conflict|attack|"
    r"ceasefire|supply disruption|shortage|production cut|merger|acquisition|"
    r"earnings|semiconductor|chip|artificial intelligence|nuclear|oil|gas|"
    r"gold|copper|shipping|financial stability",
    re.IGNORECASE,
)
MACRO_DATA_RE = re.compile(
    r"GDP|CPI|PPI|PMI|非农|就业|失业|通胀|通缩|进出口|社融|M1|M2|"
    r"gross domestic product|inflation|employment|unemployment|payroll|"
    r"purchasing managers|retail sales|industrial production",
    re.IGNORECASE,
)
ROUTINE_MARKET_NOISE_RE = re.compile(
    r"开盘|收盘|午盘|盘中|涨幅扩大|跌幅扩大|报\d|主连|夜盘|期货.*(?:涨|跌)|"
    r"现货.*(?:涨|跌)|指数.*(?:涨|跌)|个股异动|快速拉升|快速下跌|"
    r"opens? (?:higher|lower)|closes? (?:higher|lower)|trading at|"
    r"market update|weekly balance sheet",
    re.IGNORECASE,
)
PERCENT_MOVE_RE = re.compile(
    r"(?:涨|跌|上涨|下跌|升|降|surge|jump|rise|fall|drop|plunge)"
    r"[^%\d]{0,12}([+-]?\d+(?:\.\d+)?)%",
    re.IGNORECASE,
)
SOURCE_SECTION_DEFAULTS = {
    "eastmoney_fast_news": "domestic_policy_market_industry",
    "eastmoney_announcement": "a_share_material_announcements",
    "x_account": "configured_opinion_source",
    "official_rss": "global_official_information",
}
SECTION_BASE_SCORES = {
    "a_share_material_announcements": 55,
    "monetary_policy_and_financial_stability": 35,
    "market_regulation": 32,
    "energy_supply_and_demand": 30,
    "nuclear_energy_and_geopolitics": 30,
    "global_official_information": 28,
    "domestic_policy_market_industry": 12,
    "configured_opinion_source": 8,
}
CONTENT_CATEGORY_THRESHOLDS = {
    "a_share_material_announcement": 50,
    "global_official_information": 55,
    "domestic_market_news": 45,
    "configured_opinion_source": 40,
}
CHINA_TZ = ZoneInfo("Asia/Shanghai")
INFORMATION_RETENTION_DAYS = 7


@dataclass
class FeedItem:
    title: str
    summary: str
    source_url: str
    published_at: datetime | None
    entities: list[dict[str, str]] = field(default_factory=list)

    @property
    def content_hash(self) -> str:
        value = f"{self.title.strip()}|{self.source_url.strip()}"
        return hashlib.sha256(value.encode("utf-8")).hexdigest()


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", value))).strip()


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except ValueError:
            return None


def parse_china_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=CHINA_TZ)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return parse_datetime(value)


def stock_entities(values: list[Any]) -> list[dict[str, str]]:
    codes: list[str] = []
    for value in values:
        codes.extend(STOCK_CODE_RE.findall(str(value)))
    return [
        {
            "type": "a_share_code",
            "value": code,
            "relation": "source_provided_related_stock",
        }
        for code in dict.fromkeys(codes)
    ]


def within_retention_window(item: FeedItem, fetched_at: datetime) -> bool:
    if item.published_at is None:
        return True
    return item.published_at >= fetched_at - timedelta(days=INFORMATION_RETENTION_DAYS)


def source_section(source: dict[str, Any]) -> str:
    config = dict(source.get("source_config") or {})
    return str(
        config.get("source_section")
        or SOURCE_SECTION_DEFAULTS.get(str(source.get("source_type")), "global_official_information")
    )


def has_material_market_move(text: str, threshold: float = 5.0) -> bool:
    return any(abs(float(value)) >= threshold for value in PERCENT_MOVE_RE.findall(text))


def information_value_score(
    item: FeedItem,
    source: dict[str, Any],
) -> tuple[int, list[str]]:
    section = source_section(source)
    score = SECTION_BASE_SCORES.get(section, 15)
    reasons = [f"source_section:{section}"]
    text = f"{item.title} {item.summary}"

    authority_bonus = max(0, min(10, (int(source.get("authority_level") or 50) - 50) // 5))
    if authority_bonus:
        score += authority_bonus
        reasons.append("authoritative_source")
    if HIGH_VALUE_INFORMATION_RE.search(text):
        score += 30
        reasons.append("material_event_signal")
    if MACRO_DATA_RE.search(text):
        score += 22
        reasons.append("macro_data_signal")
    if item.entities:
        score += 20
        reasons.append("a_share_entity")
    if MATERIAL_ANNOUNCEMENT_RE.search(text):
        score += 25
        reasons.append("material_announcement")
    material_market_move = has_material_market_move(text)
    if material_market_move:
        score += 20
        reasons.append("material_market_move")
    if ROUTINE_MARKET_NOISE_RE.search(text) and not material_market_move:
        score -= 70
        reasons.append("routine_market_noise")

    threshold = information_value_threshold(source)
    reasons.append(f"threshold:{threshold}")
    return score, reasons


def information_value_threshold(source: dict[str, Any]) -> int:
    config = dict(source.get("source_config") or {})
    content_category = str(
        config.get("content_category")
        or {
            "eastmoney_fast_news": "domestic_market_news",
            "eastmoney_announcement": "a_share_material_announcement",
            "x_account": "configured_opinion_source",
        }.get(str(source.get("source_type")), "global_official_information")
    )
    return int(
        config.get(
            "min_value_score",
            CONTENT_CATEGORY_THRESHOLDS.get(content_category, 55),
        )
    )


def select_valuable_items(
    items: list[FeedItem],
    source: dict[str, Any],
) -> tuple[list[FeedItem], list[FeedItem]]:
    config = dict(source.get("source_config") or {})
    analysis_max_items = max(
        1,
        min(100, int(config.get("analysis_max_items", config.get("max_items", 50)))),
    )
    threshold = information_value_threshold(source)
    scored = [(information_value_score(item, source)[0], item) for item in items]
    selected_scored = [entry for entry in scored if entry[0] >= threshold]
    selected_scored.sort(
        key=lambda entry: (
            entry[0],
            entry[1].published_at or datetime.min.replace(tzinfo=timezone.utc),
        ),
        reverse=True,
    )
    selected = [item for _, item in selected_scored[:analysis_max_items]]
    selected_hashes = {item.content_hash for item in selected}
    filtered = [item for _, item in scored if item.content_hash not in selected_hashes]
    return selected, filtered


def parse_eastmoney_fast_news(payload: dict[str, Any]) -> list[FeedItem]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    rows = data.get("fastNewsList") if isinstance(data.get("fastNewsList"), list) else []
    items: list[FeedItem] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = clean_text(str(row.get("code") or ""))
        title = clean_text(str(row.get("title") or ""))
        if not code or not title:
            continue
        items.append(
            FeedItem(
                title=title,
                summary=clean_text(str(row.get("summary") or "")),
                source_url=f"https://finance.eastmoney.com/a/{code}.html",
                published_at=parse_china_datetime(str(row.get("showTime") or "")),
                entities=stock_entities(list(row.get("stockList") or [])),
            )
        )
    return items


def parse_eastmoney_announcements(payload: dict[str, Any]) -> list[FeedItem]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    rows = data.get("list") if isinstance(data.get("list"), list) else []
    items: list[FeedItem] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        article_code = clean_text(str(row.get("art_code") or ""))
        title = clean_text(str(row.get("title_ch") or row.get("title") or ""))
        if not article_code or not title or not MATERIAL_ANNOUNCEMENT_RE.search(title):
            continue
        codes = row.get("codes") if isinstance(row.get("codes"), list) else []
        stock_codes = [
            str(item.get("stock_code") or "")
            for item in codes
            if isinstance(item, dict)
        ]
        primary_code = next((code for code in stock_codes if STOCK_CODE_RE.fullmatch(code)), "")
        source_url = (
            f"https://data.eastmoney.com/notices/detail/{primary_code}/{article_code}.html"
            if primary_code
            else f"https://pdf.dfcfw.com/pdf/H2_{article_code}_1.pdf"
        )
        items.append(
            FeedItem(
                title=title,
                summary="重大公告线索，需结合公告原文和公司资料验证。",
                source_url=source_url,
                published_at=parse_china_datetime(
                    str(row.get("display_time") or row.get("notice_date") or "")
                ),
                entities=stock_entities(stock_codes),
            )
        )
    return items


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def first_text(node: ET.Element, names: list[str]) -> str:
    expected = {local_name(name) for name in names}
    for child in node:
        if local_name(child.tag) in expected and child.text:
            return child.text
    return ""


def parse_feed(payload: bytes) -> list[FeedItem]:
    root = ET.fromstring(payload)
    items: list[FeedItem] = []

    rss_items = [node for node in root.iter() if local_name(node.tag) == "item"]
    if rss_items:
        for item in rss_items:
            link = first_text(item, ["link"])
            guid = first_text(item, ["guid"])
            items.append(
                FeedItem(
                    title=clean_text(first_text(item, ["title"])),
                    summary=clean_text(first_text(item, ["description", "summary"])),
                    source_url=clean_text(link or guid),
                    published_at=parse_datetime(
                        first_text(item, ["pubDate", "published", "updated", "date"])
                    ),
                )
            )
        return [item for item in items if item.title and item.source_url]

    for entry in [node for node in root.iter() if local_name(node.tag) == "entry"]:
        link_node = next(
            (child for child in entry if local_name(child.tag) == "link"),
            None,
        )
        link = link_node.attrib.get("href", "") if link_node is not None else ""
        items.append(
            FeedItem(
                title=clean_text(first_text(entry, ["title"])),
                summary=clean_text(
                    first_text(entry, ["summary", "content"])
                ),
                source_url=clean_text(link),
                published_at=parse_datetime(first_text(entry, ["published", "updated"])),
            )
        )
    return [item for item in items if item.title and item.source_url]


def configured_x_accounts() -> list[str]:
    values = [item.strip().lstrip("@") for item in get_settings().x_accounts.split(",")]
    return list(dict.fromkeys(item for item in values if X_HANDLE_RE.fullmatch(item)))


def sync_configured_x_sources() -> None:
    accounts = configured_x_accounts()
    if not accounts:
        return
    with connection() as conn, conn.cursor() as cursor:
        for username in accounts:
            cursor.execute(
                """
                INSERT INTO global_sources (
                    name, source_type, feed_url, region, language,
                    authority_level, update_frequency, source_config
                )
                VALUES (%s, 'x_account', %s, 'global', 'multi', 80, 'every 30 minutes', %s)
                ON CONFLICT (feed_url) DO UPDATE SET
                    enabled = TRUE,
                    source_config = global_sources.source_config || EXCLUDED.source_config
                """,
                (
                    f"X @{username}",
                    f"https://x.com/{username}",
                    Jsonb(
                        {
                            "username": username,
                            "max_items": 10,
                            "analysis_max_items": 7,
                            "content_category": "configured_opinion_source",
                            "source_section": "configured_opinion_source",
                            "analysis_policy": "source-section-value-filter-then-flash",
                        }
                    ),
                ),
            )
        conn.commit()


def x_username(source: dict[str, Any]) -> str:
    configured = source.get("source_config") or {}
    username = str(configured.get("username") or source["feed_url"].rstrip("/").rsplit("/", 1)[-1])
    if not X_HANDLE_RE.fullmatch(username):
        raise ValueError(f"Invalid X username: {username}")
    return username


def collect_x_source(source: dict[str, Any]) -> tuple[list[FeedItem], str | None, dict[str, Any]]:
    settings = get_settings()
    if not settings.x_bearer_token:
        raise RuntimeError("X_BEARER_TOKEN is not configured")

    username = x_username(source)
    headers = {
        "Authorization": f"Bearer {settings.x_bearer_token}",
        "User-Agent": USER_AGENT,
    }
    base_url = settings.x_api_base_url.rstrip("/")
    source_config = dict(source.get("source_config") or {})
    user_id = source_config.get("user_id")
    with httpx.Client(timeout=30, follow_redirects=True, headers=headers) as client:
        if not user_id:
            response = client.get(
                f"{base_url}/users/by/username/{username}",
                params={"user.fields": "id,name,username"},
            )
            response.raise_for_status()
            user = response.json()["data"]
            user_id = user["id"]
            source_config.update(
                {"user_id": user_id, "username": user["username"], "display_name": user.get("name", "")}
            )

        requested_posts = int(source_config.get("max_items", settings.x_posts_per_account))
        params: dict[str, Any] = {
            "max_results": max(5, min(100, requested_posts)),
            "exclude": "retweets,replies",
            "tweet.fields": "created_at,lang",
        }
        if source.get("last_cursor"):
            params["since_id"] = source["last_cursor"]
        response = client.get(f"{base_url}/users/{user_id}/tweets", params=params)
        response.raise_for_status()
        posts = response.json().get("data", [])

    items: list[FeedItem] = []
    for post in posts:
        text = clean_text(post.get("text"))
        if not text:
            continue
        items.append(
            FeedItem(
                title=text[:160],
                summary=text,
                source_url=f"https://x.com/{username}/status/{post['id']}",
                published_at=parse_datetime(post.get("created_at")),
            )
        )
    cursor = max((str(post["id"]) for post in posts), key=int, default=source.get("last_cursor"))
    return items, cursor, source_config


def collect_rss_source(source: dict[str, Any]) -> tuple[list[FeedItem], None, dict[str, Any]]:
    config = dict(source.get("source_config") or {})
    max_items = max(10, min(100, int(config.get("max_items", 50))))
    with httpx.Client(timeout=25, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        response = client.get(source["feed_url"])
        response.raise_for_status()
        return parse_feed(response.content)[:max_items], None, config


def collect_eastmoney_source(
    source: dict[str, Any],
) -> tuple[list[FeedItem], None, dict[str, Any]]:
    config = dict(source.get("source_config") or {})
    default_page_size = 50 if source["source_type"] == "eastmoney_announcement" else 25
    page_size = max(10, min(100, int(config.get("page_size", default_page_size))))
    if source["source_type"] == "eastmoney_fast_news":
        params = {
            "client": "web",
            "biz": "web_724",
            "fastColumn": "102",
            "sortEnd": "",
            "pageSize": page_size,
            "req_trace": str(int(datetime.now(timezone.utc).timestamp() * 1000)),
        }
        parser = parse_eastmoney_fast_news
    else:
        params = {
            "sr": "-1",
            "page_size": page_size,
            "page_index": "1",
            "ann_type": "A",
            "client_source": "web",
        }
        parser = parse_eastmoney_announcements
    with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        response = client.get(source["feed_url"], params=params)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError(f"{source['name']} returned a non-object payload")
    return parser(payload), None, config


def collect_source(source: dict[str, Any]) -> dict[str, Any]:
    fetched_at = datetime.now(timezone.utc)
    if source["source_type"] == "x_account":
        items, cursor_value, source_config = collect_x_source(source)
        document_type = "x_post"
    elif source["source_type"] == "eastmoney_fast_news":
        items, cursor_value, source_config = collect_eastmoney_source(source)
        document_type = "domestic_news"
    elif source["source_type"] == "eastmoney_announcement":
        items, cursor_value, source_config = collect_eastmoney_source(source)
        document_type = "announcement"
    else:
        items, cursor_value, source_config = collect_rss_source(source)
        document_type = "global_news"

    fetched = len(items)
    items, filtered_items = select_valuable_items(items, source)
    inserted = 0
    eligible = 0
    with connection() as conn, conn.cursor() as cursor:
        for item in items:
            if not within_retention_window(item, fetched_at):
                continue
            eligible += 1
            known_at = max(
                [value for value in [item.published_at, fetched_at] if value is not None]
            )
            cursor.execute(
                """
                INSERT INTO documents (
                    document_type, source_id, title, summary, content_hash,
                    source_url, published_at, fetched_at, known_at, language,
                    region, entities, quality_status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'valid')
                ON CONFLICT (content_hash) DO NOTHING
                """,
                (
                    document_type,
                    source["id"],
                    item.title,
                    item.summary,
                    item.content_hash,
                    item.source_url,
                    item.published_at,
                    fetched_at,
                    known_at,
                    source["language"],
                    source["region"],
                    Jsonb(item.entities),
                ),
            )
            inserted += cursor.rowcount

        cursor.execute(
            """
            UPDATE global_sources
            SET last_success_at = %s, health_status = 'healthy', last_error = NULL,
                last_cursor = COALESCE(%s, last_cursor), source_config = %s
            WHERE id = %s
            """,
            (fetched_at, cursor_value, Jsonb(source_config), source["id"]),
        )
        conn.commit()

    return {
        "source": source["name"],
        "fetched": fetched,
        "selected": len(items),
        "filtered_low_value": len(filtered_items),
        "eligible": eligible,
        "inserted": inserted,
    }


def filter_existing_pending_information() -> dict[str, int]:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT d.*, s.source_type, s.authority_level, s.source_config
            FROM documents d
            JOIN global_sources s ON s.id = d.source_id
            JOIN event_cluster_documents ecd ON ecd.document_id = d.id
            JOIN event_clusters ec ON ec.id = ecd.cluster_id
            WHERE ec.status = 'pending_ai'
              AND d.quality_status = 'valid'
            ORDER BY d.id
            """
        )
        rows = list(cursor.fetchall())
        filtered_ids: list[int] = []
        for row in rows:
            item = FeedItem(
                title=row["title"],
                summary=row.get("summary") or "",
                source_url=row["source_url"],
                published_at=row.get("published_at"),
                entities=list(row.get("entities") or []),
            )
            source = {
                "source_type": row["source_type"],
                "authority_level": row["authority_level"],
                "source_config": row.get("source_config") or {},
            }
            selected, _ = select_valuable_items([item], source)
            if not selected:
                filtered_ids.append(int(row["id"]))

        if filtered_ids:
            cursor.execute(
                """
                UPDATE documents
                SET quality_status = 'filtered_low_value'
                WHERE id = ANY(%s::bigint[])
                """,
                (filtered_ids,),
            )
        cursor.execute(
            """
            UPDATE event_clusters ec
            SET status = 'archived', document_count = 0, updated_at = NOW()
            WHERE ec.status = 'pending_ai'
              AND NOT EXISTS (
                  SELECT 1
                  FROM event_cluster_documents ecd
                  JOIN documents d ON d.id = ecd.document_id
                  WHERE ecd.cluster_id = ec.id
                    AND d.quality_status = 'valid'
              )
            """
        )
        archived = cursor.rowcount
        conn.commit()
    return {
        "reviewed_documents": len(rows),
        "filtered_documents": len(filtered_ids),
        "archived_clusters": archived,
    }


def source_due(source: dict[str, Any], now: datetime | None = None) -> bool:
    last_success = source.get("last_success_at")
    if not last_success:
        return True
    current = now or datetime.now(timezone.utc)
    frequency = str(source.get("update_frequency") or "hourly").lower()
    if "10 minute" in frequency:
        interval = timedelta(minutes=10)
    elif "30 minute" in frequency:
        interval = timedelta(minutes=30)
    elif "daily" in frequency:
        interval = timedelta(days=1)
    else:
        interval = timedelta(hours=1)
    return current - last_success >= interval


def collect_all_sources(*, force: bool = False) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    sync_configured_x_sources()
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT * FROM global_sources WHERE enabled = TRUE ORDER BY authority_level DESC, id"
        )
        sources = list(cursor.fetchall())

    for source in sources:
        if not force and not source_due(source):
            continue
        try:
            results.append(collect_source(source))
        except Exception as exc:
            with connection() as conn, conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE global_sources
                    SET health_status = 'error', last_error = %s
                    WHERE id = %s
                    """,
                    (str(exc)[:500], source["id"]),
                )
                conn.commit()
            results.append({"source": source["name"], "error": str(exc)})
    return results
