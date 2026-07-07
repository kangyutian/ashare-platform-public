from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from .feed_collector import USER_AGENT, clean_text


CODE_RE = re.compile(r"^\d{6}$")
EASTMONEY_QUOTE_BASE = "https://push2delay.eastmoney.com"
EASTMONEY_F10_BASE = "https://emweb.securities.eastmoney.com"
EASTMONEY_ANNOUNCEMENT_BASE = "https://np-anotice-stock.eastmoney.com"
EASTMONEY_NEWS_BASE = "https://np-listapi.eastmoney.com"
SINA_KLINE_BASE = "https://money.finance.sina.com.cn"
EASTMONEY_STOCK_NEWS_BASE = "https://search-api-web.eastmoney.com/search/jsonp"
QUOTE_FIELDS = (
    "f43,f44,f45,f46,f48,f50,f51,f52,f57,f58,f60,f71,f84,f85,"
    "f116,f117,f127,f128,f129,f162,f167,f168,f173"
)


def normalize_code(code: str) -> str:
    return re.sub(r"^(sh|sz|bj)", "", code.strip().lower())


def exchange_for_code(code: str) -> str:
    if code.startswith("6"):
        return "SH"
    if code.startswith(("4", "8", "9")):
        return "BJ"
    return "SZ"


def secid_for_code(code: str) -> str:
    return f"{'1' if exchange_for_code(code) == 'SH' else '0'}.{code}"


def sina_symbol_for_code(code: str) -> str:
    return f"{exchange_for_code(code).lower()}{code}"


def number(value: Any, divisor: float = 1) -> float:
    try:
        return float(value) / divisor
    except (TypeError, ValueError, ZeroDivisionError):
        return 0


async def get_json(
    client: httpx.AsyncClient,
    url: str,
) -> tuple[dict[str, Any], str | None]:
    try:
        response = await client.get(url)
        response.raise_for_status()
        payload = response.json()
        return payload if isinstance(payload, dict) else {"data": payload}, None
    except Exception as exc:
        return {}, str(exc)[:500]


def parse_quote(payload: dict[str, Any]) -> dict[str, Any] | None:
    data = payload.get("data")
    if not isinstance(data, dict) or not data.get("f57") or not data.get("f58"):
        return None
    return {
        "code": str(data["f57"]),
        "name": str(data["f58"]),
        "price": number(data.get("f43"), 100),
        "open": number(data.get("f46"), 100),
        "high": number(data.get("f44"), 100),
        "low": number(data.get("f45"), 100),
        "previous_close": number(data.get("f60"), 100),
        "average_price": number(data.get("f71"), 100),
        "limit_up": number(data.get("f51"), 100),
        "limit_down": number(data.get("f52"), 100),
        "amount": number(data.get("f48")),
        "volume_ratio": number(data.get("f50"), 100),
        "turnover_rate": number(data.get("f168"), 100),
        "market_cap": number(data.get("f116")),
        "float_market_cap": number(data.get("f117")),
        "total_shares": number(data.get("f84")),
        "float_shares": number(data.get("f85")),
        "pe": number(data.get("f162"), 100),
        "pb": number(data.get("f167"), 100),
        "roe": number(data.get("f173")),
        "industry": str(data.get("f127") or ""),
        "region": str(data.get("f128") or ""),
        "concepts": [
            item.strip()
            for item in str(data.get("f129") or "").split(",")
            if item.strip()
        ],
    }


def parse_company(payload: dict[str, Any]) -> dict[str, Any] | None:
    base = payload.get("jbzl")
    if not isinstance(base, dict) or not base.get("gsmc"):
        return None
    business_rows = payload.get("jyfw") if isinstance(payload.get("jyfw"), list) else []
    business = "；".join(
        str(item.get("jyfw"))
        for item in business_rows
        if isinstance(item, dict) and item.get("jyfw")
    )
    return {
        "company_name": str(base.get("gsmc") or ""),
        "company_name_en": str(base.get("ywmc") or ""),
        "listing_exchange": str(base.get("ssjys") or ""),
        "industry": str(base.get("sshy") or base.get("sszjhhy") or ""),
        "company_summary": str(base.get("gsjj") or "").strip(),
        "business": business or str(base.get("gsjj") or "").strip(),
        "legal_representative": str(base.get("frdb") or ""),
        "manager": str(base.get("zjl") or ""),
        "registered_capital": str(base.get("zczb") or ""),
        "employees": str(base.get("gyrs") or ""),
        "controller": str(base.get("sjfzr") or base.get("kggd") or ""),
        "website": str(base.get("gswz") or ""),
        "address": str(base.get("bgdz") or base.get("zcdz") or ""),
    }


def parse_financials(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = payload.get("data") if isinstance(payload.get("data"), list) else []
    return [
        {
            "report_date": str(item.get("REPORT_DATE") or "")[:10],
            "report_name": str(item.get("REPORT_DATE_NAME") or item.get("REPORT_TYPE") or ""),
            "notice_date": str(item.get("NOTICE_DATE") or "")[:10],
            "eps": number(item.get("EPSJB")),
            "bps": number(item.get("BPS")),
            "operating_revenue": number(item.get("TOTALOPERATEREVE")),
            "operating_revenue_yoy": number(item.get("TOTALOPERATEREVETZ")),
            "net_profit": number(item.get("PARENTNETPROFIT")),
            "net_profit_yoy": number(item.get("PARENTNETPROFITTZ")),
        }
        for item in rows[:8]
        if isinstance(item, dict)
    ]


def parse_announcements(payload: dict[str, Any]) -> list[dict[str, Any]]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    rows = data.get("list") if isinstance(data.get("list"), list) else []
    results: list[dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        code = str(item.get("art_code") or "")
        stocks = item.get("codes") if isinstance(item.get("codes"), list) else []
        stock = stocks[0] if stocks and isinstance(stocks[0], dict) else {}
        columns = item.get("columns") if isinstance(item.get("columns"), list) else []
        column = columns[0] if columns and isinstance(columns[0], dict) else {}
        stock_code = str(stock.get("stock_code") or "")
        results.append(
            {
                "id": code,
                "title": str(item.get("title_ch") or item.get("title") or ""),
                "category": str(column.get("column_name") or "公告"),
                "stock_code": stock_code,
                "stock_name": str(stock.get("short_name") or ""),
                "published_at": str(item.get("display_time") or item.get("notice_date") or ""),
                "source_url": (
                    f"https://data.eastmoney.com/notices/detail/{stock_code}/{code}.html"
                ),
                "pdf_url": f"https://pdf.dfcfw.com/pdf/H2_{code}_1.pdf",
            }
        )
    return [item for item in results if item["id"] and item["title"]]


def parse_related_news(payload: dict[str, Any], code: str) -> list[dict[str, Any]]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    rows = data.get("fastNewsList") if isinstance(data.get("fastNewsList"), list) else []
    results: list[dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        related = [str(value) for value in item.get("stockList") or []]
        if code not in " ".join(related):
            continue
        news_code = str(item.get("code") or "")
        results.append(
            {
                "id": news_code,
                "title": str(item.get("title") or ""),
                "summary": str(item.get("summary") or ""),
                "published_at": str(item.get("showTime") or ""),
                "related_stocks": related,
                "source_url": f"https://finance.eastmoney.com/a/{news_code}.html",
            }
        )
    return [item for item in results if item["id"] and item["title"]]


def parse_stock_news_jsonp(payload: str) -> list[dict[str, Any]]:
    start = payload.find("(")
    end = payload.rfind(")")
    if start < 0 or end <= start:
        return []
    data = json.loads(payload[start + 1 : end])
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    articles = result.get("cmsArticleWebOld") if isinstance(result.get("cmsArticleWebOld"), list) else []
    return [
        {
            "id": str(article.get("url") or article.get("date") or article.get("title") or ""),
            "title": clean_text(str(article.get("title") or "")),
            "summary": clean_text(str(article.get("content") or ""))[:300],
            "published_at": str(article.get("date") or ""),
            "related_stocks": [],
            "source_name": str(article.get("mediaName") or "东方财富"),
            "source_url": str(article.get("url") or ""),
        }
        for article in articles
        if isinstance(article, dict) and article.get("title") and article.get("url")
    ]


async def get_eastmoney_stock_news(
    client: httpx.AsyncClient,
    code: str,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], str | None]:
    param = json.dumps(
        {
            "uid": "",
            "keyword": code,
            "type": ["cmsArticleWebOld"],
            "client": "web",
            "clientType": "web",
            "clientVersion": "curr",
            "param": {
                "cmsArticleWebOld": {
                    "searchScope": "default",
                    "sort": "default",
                    "pageIndex": 1,
                    "pageSize": page_size,
                    "preTag": "",
                    "postTag": "",
                }
            },
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    try:
        response = await client.get(
            EASTMONEY_STOCK_NEWS_BASE,
            params={"cb": "jQuery_stock_news", "param": param},
            headers={"Referer": "https://so.eastmoney.com/"},
        )
        response.raise_for_status()
        return parse_stock_news_jsonp(response.text), None
    except Exception as exc:
        return [], str(exc)[:500]


def parse_price_history(payload: Any) -> list[dict[str, Any]]:
    rows = payload if isinstance(payload, list) else []
    return [
        {
            "date": str(item.get("day") or item.get("date") or ""),
            "open": number(item.get("open")),
            "high": number(item.get("high")),
            "low": number(item.get("low")),
            "close": number(item.get("close")),
            "volume": number(item.get("volume")),
        }
        for item in rows
        if isinstance(item, dict) and item.get("day") and number(item.get("close")) > 0
    ]


async def get_stock_live_intelligence(
    code: str,
    *,
    include_documents: bool = True,
) -> dict[str, Any]:
    normalized = normalize_code(code)
    if not CODE_RE.match(normalized):
        raise ValueError("Stock code must contain exactly six digits")

    secid = secid_for_code(normalized)
    f10_code = f"{exchange_for_code(normalized)}{normalized}"
    req_trace = str(int(datetime.now(timezone.utc).timestamp() * 1000))
    urls = {
        "quote": f"{EASTMONEY_QUOTE_BASE}/api/qt/stock/get?secid={secid}&fields={QUOTE_FIELDS}",
        "company": (
            f"{EASTMONEY_F10_BASE}/PC_HSF10/CompanySurvey/CompanySurveyAjax?code={f10_code}"
        ),
        "financials": (
            f"{EASTMONEY_F10_BASE}/PC_HSF10/NewFinanceAnalysis/ZYZBAjaxNew"
            f"?type=1&code={f10_code}"
        ),
        "price_history": (
            f"{SINA_KLINE_BASE}/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
            f"?symbol={sina_symbol_for_code(normalized)}&scale=240&ma=no&datalen=120"
        ),
    }
    if include_documents:
        urls.update(
            {
                "announcements": (
                    f"{EASTMONEY_ANNOUNCEMENT_BASE}/api/security/ann"
                    f"?sr=-1&page_size=12&page_index=1&ann_type=A&client_source=web&stock_list={normalized}"
                ),
                "news": (
                    f"{EASTMONEY_NEWS_BASE}/comm/web/getFastNewsList"
                    f"?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize=100&req_trace={req_trace}"
                ),
            }
        )
    async with httpx.AsyncClient(
        timeout=25,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        results = await asyncio.gather(*(get_json(client, url) for url in urls.values()))
        stock_news, stock_news_error = (
            await get_eastmoney_stock_news(client, normalized)
            if include_documents
            else ([], None)
        )

    payloads = {name: result[0] for name, result in zip(urls, results)}
    errors = {name: result[1] for name, result in zip(urls, results) if result[1]}
    fast_news = parse_related_news(payloads.get("news", {}), normalized)
    combined_news = list(
        {
            item["source_url"]: item
            for item in [*stock_news, *fast_news]
            if item.get("source_url")
        }.values()
    )
    modules = {
        "quote": parse_quote(payloads["quote"]),
        "company": parse_company(payloads["company"]),
        "financials": parse_financials(payloads["financials"]),
        "announcements": parse_announcements(payloads.get("announcements", {})),
        "news": combined_news,
        "price_history": parse_price_history(payloads["price_history"].get("data")),
    }
    critical_modules_available = bool(modules["quote"]) and bool(modules["company"])
    if stock_news_error:
        errors["stock_news"] = stock_news_error
    return {
        "code": normalized,
        "exchange": exchange_for_code(normalized),
        "fetched_at": datetime.now(timezone.utc),
        "quality_status": "valid" if critical_modules_available and not errors else "degraded",
        "modules": modules,
        "module_errors": errors,
        "sources": urls,
    }


async def get_sector_market(limit: int = 30) -> dict[str, Any]:
    url = (
        f"{EASTMONEY_QUOTE_BASE}/api/qt/clist/get"
        f"?pn=1&pz={limit}&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281"
        "&fltt=2&invt=2&fid=f3&fs=m:90+t:2&fields=f12,f14,f2,f3,f20,f62"
    )
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}) as client:
        payload, error = await get_json(client, url)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    rows = data.get("diff") if isinstance(data.get("diff"), list) else []
    sectors = [
        {
            "code": str(item.get("f12") or ""),
            "name": str(item.get("f14") or ""),
            "price": number(item.get("f2")),
            "percent": number(item.get("f3")),
            "market_cap": number(item.get("f20")),
            "main_net_inflow": number(item.get("f62")),
        }
        for item in rows
        if isinstance(item, dict) and item.get("f12") and item.get("f14")
    ]
    return {"fetched_at": datetime.now(timezone.utc), "source_url": url, "error": error, "sectors": sectors}


async def get_sector_stocks(sector_code: str, limit: int = 50) -> dict[str, Any]:
    if not re.match(r"^BK\d+$", sector_code, re.IGNORECASE):
        raise ValueError("Sector code must use Eastmoney BK format")
    normalized = sector_code.upper()
    url = (
        f"{EASTMONEY_QUOTE_BASE}/api/qt/clist/get"
        f"?pn=1&pz={limit}&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281"
        f"&fltt=2&invt=2&fid=f3&fs=b:{normalized}&fields=f12,f14,f2,f3,f6,f20,f62,f100"
    )
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}) as client:
        payload, error = await get_json(client, url)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    rows = data.get("diff") if isinstance(data.get("diff"), list) else []
    stocks = [
        {
            "code": str(item.get("f12") or ""),
            "name": str(item.get("f14") or ""),
            "industry": str(item.get("f100") or ""),
            "price": number(item.get("f2")),
            "percent": number(item.get("f3")),
            "amount": number(item.get("f6")),
            "market_cap": number(item.get("f20")),
            "main_net_inflow": number(item.get("f62")),
        }
        for item in rows
        if isinstance(item, dict) and item.get("f12") and item.get("f14")
    ]
    return {
        "sector_code": normalized,
        "fetched_at": datetime.now(timezone.utc),
        "source_url": url,
        "error": error,
        "stocks": stocks,
    }
