import unittest

from app.services.market_intelligence import (
    exchange_for_code,
    normalize_code,
    parse_company,
    parse_price_history,
    parse_quote,
    parse_stock_news_jsonp,
    secid_for_code,
)


class MarketIntelligenceTest(unittest.TestCase):
    def test_code_normalization_and_exchange(self) -> None:
        self.assertEqual(normalize_code("SH600519"), "600519")
        self.assertEqual(exchange_for_code("600519"), "SH")
        self.assertEqual(exchange_for_code("000001"), "SZ")
        self.assertEqual(secid_for_code("600519"), "1.600519")

    def test_parse_quote(self) -> None:
        quote = parse_quote(
            {
                "data": {
                    "f43": 125600,
                    "f57": "600519",
                    "f58": "贵州茅台",
                    "f127": "白酒",
                    "f129": "酿酒概念,超级品牌",
                    "f162": 1441,
                }
            }
        )

        self.assertIsNotNone(quote)
        self.assertEqual(quote["price"], 1256)
        self.assertEqual(quote["pe"], 14.41)
        self.assertEqual(quote["concepts"], ["酿酒概念", "超级品牌"])

    def test_parse_company(self) -> None:
        company = parse_company(
            {
                "jbzl": {
                    "gsmc": "示例股份有限公司",
                    "ssjys": "上海证券交易所",
                    "sshy": "示例行业",
                },
                "jyfw": [{"jyfw": "主营业务"}],
            }
        )

        self.assertIsNotNone(company)
        self.assertEqual(company["company_name"], "示例股份有限公司")
        self.assertEqual(company["business"], "主营业务")

    def test_parse_price_history(self) -> None:
        history = parse_price_history(
            [{"day": "2026-06-12", "open": "10", "high": "11", "low": "9", "close": "10.5", "volume": "1000"}]
        )

        self.assertEqual(history[0]["date"], "2026-06-12")
        self.assertEqual(history[0]["close"], 10.5)

    def test_parse_stock_news_jsonp(self) -> None:
        news = parse_stock_news_jsonp(
            'jQuery_stock_news({"result":{"cmsArticleWebOld":[{"title":"<b>工商银行</b>动态","content":"<p>新闻摘要</p>","date":"2026-06-12","mediaName":"示例媒体","url":"https://example.com/news"}]}})'
        )

        self.assertEqual(news[0]["title"], "工商银行 动态")
        self.assertEqual(news[0]["summary"], "新闻摘要")
        self.assertEqual(news[0]["source_name"], "示例媒体")


if __name__ == "__main__":
    unittest.main()
