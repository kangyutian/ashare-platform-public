import unittest
from datetime import datetime, timezone
from decimal import Decimal

from app.services.global_market_collector import observed_time, scaled


class GlobalMarketCollectorTest(unittest.TestCase):
    def test_scaled(self) -> None:
        self.assertEqual(scaled(5087211, 100), Decimal("50872.11"))
        self.assertEqual(scaled(67765, 10000), Decimal("6.7765"))

    def test_observed_time_uses_source_timestamp(self) -> None:
        fallback = datetime(2026, 6, 10, tzinfo=timezone.utc)
        observed = observed_time(1_700_000_000, fallback)
        self.assertEqual(observed.tzinfo, timezone.utc)
        self.assertNotEqual(observed, fallback)

    def test_observed_time_falls_back(self) -> None:
        fallback = datetime(2026, 6, 10, tzinfo=timezone.utc)
        self.assertEqual(observed_time(None, fallback), fallback)


if __name__ == "__main__":
    unittest.main()
