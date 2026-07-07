import unittest

from app.services.event_aggregator import cluster_key, title_similarity, title_tokens


class EventAggregatorTest(unittest.TestCase):
    def test_title_tokens_remove_common_words(self) -> None:
        self.assertEqual(
            title_tokens("The central bank cuts rates for growth"),
            {"central", "bank", "cuts", "rates", "growth"},
        )

    def test_similar_titles_group(self) -> None:
        score = title_similarity(
            "Central bank cuts interest rates to support growth",
            "Central bank cuts rates as growth slows",
        )
        self.assertGreater(score, 0.5)

    def test_cluster_key_ignores_word_order(self) -> None:
        self.assertEqual(
            cluster_key("Energy demand growth accelerates"),
            cluster_key("Growth accelerates energy demand"),
        )

    def test_similar_chinese_titles_group(self) -> None:
        score = title_similarity(
            "人工智能服务器需求持续增长",
            "人工智能服务器需求增长加速",
        )
        self.assertGreater(score, 0.5)


if __name__ == "__main__":
    unittest.main()
