import unittest

from app.services.stock_outlook import build_trend_metrics, normalize_outlook


class StockOutlookTest(unittest.TestCase):
    def test_build_trend_metrics(self) -> None:
        history = [
            {
                "date": f"2026-05-{index + 1:02d}",
                "open": 10 + index,
                "high": 11 + index,
                "low": 9 + index,
                "close": 10 + index,
                "volume": 1000,
            }
            for index in range(25)
        ]

        metrics = build_trend_metrics(history)

        self.assertEqual(metrics["observations"], 25)
        self.assertGreater(metrics["return_5d"], 0)
        self.assertIsNotNone(metrics["ma20"])

    def test_normalize_outlook_limits_scores_and_items(self) -> None:
        normalized = normalize_outlook(
            {
                "confidence_score": 130,
                "stock_basis": ["x" * 200 for _ in range(6)],
            }
        )

        self.assertEqual(normalized["confidence_score"], 100)
        self.assertEqual(len(normalized["stock_basis"]), 4)
        self.assertEqual(len(normalized["stock_basis"][0]), 160)


if __name__ == "__main__":
    unittest.main()
