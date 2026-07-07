import unittest

from app.services.deepseek_client import normalize_analysis_payload


class DeepSeekClientTest(unittest.TestCase):
    def test_normalize_analysis_payload_clamps_scores_and_targets(self) -> None:
        payload = {
            "importance_score": 120,
            "china_relevance_score": -5,
            "targets": [
                {"ai_impact_score": -30, "confidence_score": 101}
                for _ in range(10)
            ],
        }

        normalized = normalize_analysis_payload(payload)

        self.assertEqual(normalized["importance_score"], 100)
        self.assertEqual(normalized["china_relevance_score"], 0)
        self.assertEqual(len(normalized["targets"]), 8)
        self.assertEqual(normalized["targets"][0]["ai_impact_score"], 0)
        self.assertEqual(normalized["targets"][0]["confidence_score"], 100)


if __name__ == "__main__":
    unittest.main()
