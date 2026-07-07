import unittest

from app.services.candidate_pipeline import (
    business_relevance,
    calculate_scores,
    clamp,
    quote_change_percent,
)


class CandidatePipelineTest(unittest.TestCase):
    def test_clamp(self) -> None:
        self.assertEqual(clamp(-1), 0)
        self.assertEqual(clamp(120), 100)
        self.assertEqual(clamp(55), 55)

    def test_quote_change_percent(self) -> None:
        self.assertAlmostEqual(quote_change_percent({"price": 11, "previous_close": 10}), 10)

    def test_business_relevance_rewards_matching_company(self) -> None:
        score = business_relevance(
            {"business": "公司是国内核电阀门主要供应商", "company_summary": ""},
            {"industry": "通用设备", "concepts": ["核能核电"]},
            "核电建设加速，核级阀门订单增长",
        )
        self.assertGreater(score, 45)

    def test_calculate_scores_penalizes_st(self) -> None:
        relation = {
            "ai_impact_score": 80,
            "relation_strength": 70,
            "china_relevance_score": 90,
            "importance_score": 75,
            "event_title": "test",
            "event_summary": "核电建设",
            "transmission_channel": "核电设备需求",
        }
        live = {
            "modules": {
                "quote": {
                    "price": 10,
                    "previous_close": 9.8,
                    "turnover_rate": 2,
                    "amount": 500_000_000,
                    "market_cap": 10_000_000_000,
                    "pe": 20,
                    "pb": 2,
                    "roe": 10,
                    "industry": "设备",
                    "concepts": ["核能核电"],
                },
                "company": {"business": "核电设备供应商", "company_summary": ""},
                "financials": [],
            }
        }
        normal = calculate_scores(relation, {"is_st": False}, live)
        st = calculate_scores(relation, {"is_st": True}, live)
        self.assertGreater(normal["final_score"], st["final_score"])
