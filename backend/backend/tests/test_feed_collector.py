import unittest
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.services.feed_collector import (
    FeedItem,
    clean_text,
    has_material_market_move,
    information_value_score,
    parse_eastmoney_announcements,
    parse_eastmoney_fast_news,
    parse_feed,
    select_valuable_items,
    source_due,
    within_retention_window,
    x_username,
)


RSS = b"""<?xml version="1.0"?>
<rss version="2.0">
  <channel>
    <title>Example</title>
    <item>
      <title>Global energy supply changes</title>
      <link>https://example.com/event-1</link>
      <description><![CDATA[<p>Supply changed.</p>]]></description>
      <pubDate>Tue, 09 Jun 2026 18:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


class FeedCollectorTest(unittest.TestCase):
    def source(
        self,
        source_type: str,
        *,
        category: str,
        section: str,
        max_items: int = 25,
        analysis_max_items: Optional[int] = None,
        authority: int = 75,
    ) -> dict:
        source_config = {
            "content_category": category,
            "source_section": section,
            "max_items": max_items,
        }
        if analysis_max_items is not None:
            source_config["analysis_max_items"] = analysis_max_items
        return {
            "source_type": source_type,
            "authority_level": authority,
            "source_config": source_config,
        }

    def test_clean_text(self) -> None:
        self.assertEqual(clean_text("<p>A&nbsp;B</p>"), "A B")

    def test_parse_rss(self) -> None:
        items = parse_feed(RSS)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "Global energy supply changes")
        self.assertEqual(items[0].summary, "Supply changed.")
        self.assertEqual(items[0].source_url, "https://example.com/event-1")
        self.assertIsNotNone(items[0].published_at)

    def test_parse_rdf_rss(self) -> None:
        payload = b"""
        <rdf:RDF
          xmlns="http://purl.org/rss/1.0/"
          xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
          xmlns:dc="http://purl.org/dc/elements/1.1/">
          <item rdf:about="https://example.com/event-2">
            <title>Financial stability update</title>
            <link>https://example.com/event-2</link>
            <description>Policy evidence</description>
            <dc:date>2026-06-10T08:00:00Z</dc:date>
          </item>
        </rdf:RDF>
        """
        items = parse_feed(payload)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "Financial stability update")
        self.assertEqual(items[0].source_url, "https://example.com/event-2")
        self.assertIsNotNone(items[0].published_at)

    def test_x_username_from_source_config(self) -> None:
        self.assertEqual(
            x_username({"feed_url": "https://x.com/example", "source_config": {"username": "OpenAI"}}),
            "OpenAI",
        )

    def test_x_username_from_profile_url(self) -> None:
        self.assertEqual(
            x_username({"feed_url": "https://x.com/elonmusk", "source_config": {}}),
            "elonmusk",
        )

    def test_parse_eastmoney_fast_news_keeps_related_stocks(self) -> None:
        items = parse_eastmoney_fast_news(
            {
                "data": {
                    "fastNewsList": [
                        {
                            "code": "202606121234",
                            "title": "某产业订单增长",
                            "summary": "产业链需求提升",
                            "showTime": "2026-06-12 09:30:00",
                            "stockList": ["600519", "0.000001"],
                        }
                    ]
                }
            }
        )

        self.assertEqual(len(items), 1)
        self.assertEqual(
            [entity["value"] for entity in items[0].entities],
            ["600519", "000001"],
        )
        self.assertIsNotNone(items[0].published_at)

    def test_parse_eastmoney_announcements_filters_routine_items(self) -> None:
        items = parse_eastmoney_announcements(
            {
                "data": {
                    "list": [
                        {
                            "art_code": "AN1",
                            "title_ch": "关于签订重大合同的公告",
                            "display_time": "2026-06-12 08:00:00",
                            "codes": [{"stock_code": "600001"}],
                        },
                        {
                            "art_code": "AN2",
                            "title_ch": "董事会会议决议公告",
                            "display_time": "2026-06-12 08:00:00",
                            "codes": [{"stock_code": "600002"}],
                        },
                    ]
                }
            }
        )

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].entities[0]["value"], "600001")

    def test_source_due_respects_update_frequency(self) -> None:
        now = datetime(2026, 6, 12, 8, 0, tzinfo=timezone.utc)
        self.assertFalse(
            source_due(
                {
                    "last_success_at": now - timedelta(minutes=9),
                    "update_frequency": "every 10 minutes",
                },
                now,
            )
        )
        self.assertTrue(
            source_due(
                {
                    "last_success_at": now - timedelta(minutes=31),
                    "update_frequency": "every 30 minutes",
                },
                now,
            )
        )

    def test_retention_window_rejects_old_feed_items(self) -> None:
        now = datetime(2026, 6, 12, 8, 0, tzinfo=timezone.utc)
        old_item = FeedItem(
            title="old",
            summary="",
            source_url="https://example.com/old",
            published_at=now - timedelta(days=8),
        )
        recent_item = FeedItem(
            title="recent",
            summary="",
            source_url="https://example.com/recent",
            published_at=now - timedelta(days=6),
        )

        self.assertFalse(within_retention_window(old_item, now))
        self.assertTrue(within_retention_window(recent_item, now))

    def test_domestic_policy_news_is_selected(self) -> None:
        source = self.source(
            "eastmoney_fast_news",
            category="domestic_market_news",
            section="domestic_policy_market_industry",
        )
        item = FeedItem(
            title="中国人民银行开展6000亿元买断式逆回购操作",
            summary="将改善银行体系流动性并降低资金成本",
            source_url="https://example.com/policy",
            published_at=None,
        )

        selected, filtered = select_valuable_items([item], source)

        self.assertEqual(selected, [item])
        self.assertEqual(filtered, [])

    def test_routine_market_tick_is_filtered(self) -> None:
        source = self.source(
            "eastmoney_fast_news",
            category="domestic_market_news",
            section="domestic_policy_market_industry",
        )
        item = FeedItem(
            title="沪指盘中涨幅扩大至1%",
            summary="指数最新报点位",
            source_url="https://example.com/tick",
            published_at=None,
        )

        selected, filtered = select_valuable_items([item], source)

        self.assertEqual(selected, [])
        self.assertEqual(filtered, [item])

    def test_only_large_percentage_moves_count_as_material(self) -> None:
        self.assertFalse(has_material_market_move("沪锡夜盘收涨2.19%，沪铜收涨0.68%"))
        self.assertTrue(has_material_market_move("原油期货盘中上涨8.2%"))

    def test_material_announcement_source_section_has_priority(self) -> None:
        source = self.source(
            "eastmoney_announcement",
            category="a_share_material_announcement",
            section="a_share_material_announcements",
            authority=85,
        )
        item = FeedItem(
            title="某公司签订重大合同",
            summary="订单金额占上一年度营收30%",
            source_url="https://example.com/announcement",
            published_at=None,
            entities=[{"type": "a_share_code", "value": "600001"}],
        )

        score, reasons = information_value_score(item, source)
        selected, _ = select_valuable_items([item], source)

        self.assertGreaterEqual(score, 50)
        self.assertIn("source_section:a_share_material_announcements", reasons)
        self.assertEqual(selected, [item])

    def test_official_source_still_requires_material_content(self) -> None:
        source = self.source(
            "official_rss",
            category="global_official_information",
            section="monetary_policy_and_financial_stability",
            authority=100,
        )
        policy = FeedItem(
            title="Central bank announces interest rate cut",
            summary="Monetary policy will support liquidity",
            source_url="https://example.com/rate-cut",
            published_at=None,
        )
        routine = FeedItem(
            title="Weekly balance sheet update",
            summary="Routine publication",
            source_url="https://example.com/routine",
            published_at=None,
        )

        selected, filtered = select_valuable_items([policy, routine], source)

        self.assertEqual(selected, [policy])
        self.assertEqual(filtered, [routine])

    def test_value_ranking_honors_source_quota(self) -> None:
        source = self.source(
            "eastmoney_fast_news",
            category="domestic_market_news",
            section="domestic_policy_market_industry",
            max_items=1,
        )
        policy = FeedItem(
            title="监管发布半导体产业重大新规",
            summary="影响芯片产业链",
            source_url="https://example.com/policy-2",
            published_at=None,
        )
        policy_with_stock = FeedItem(
            title="监管发布半导体产业重大新规并影响上市公司",
            summary="影响芯片产业链",
            source_url="https://example.com/policy-3",
            published_at=None,
            entities=[{"type": "a_share_code", "value": "600001"}],
        )

        selected, filtered = select_valuable_items([policy, policy_with_stock], source)

        self.assertEqual(selected, [policy_with_stock])
        self.assertEqual(filtered, [policy])

    def test_dense_cycle_analysis_cap_keeps_highest_value_items(self) -> None:
        source = self.source(
            "eastmoney_fast_news",
            category="domestic_market_news",
            section="domestic_policy_market_industry",
            max_items=25,
            analysis_max_items=2,
        )
        items = [
            FeedItem(
                title=f"监管发布半导体产业重大新规第{index}项",
                summary="影响芯片产业链",
                source_url=f"https://example.com/dense-{index}",
                published_at=None,
                entities=(
                    [{"type": "a_share_code", "value": "600001"}]
                    if index == 3
                    else []
                ),
            )
            for index in range(4)
        ]

        selected, filtered = select_valuable_items(items, source)

        self.assertEqual(len(selected), 2)
        self.assertEqual(len(filtered), 2)
        self.assertIn(items[3], selected)


if __name__ == "__main__":
    unittest.main()
