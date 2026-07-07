import unittest
from datetime import datetime, timezone

from app.services.retention import retention_cutoff


class RetentionTest(unittest.TestCase):
    def test_retention_cutoff_uses_seven_days(self) -> None:
        now = datetime(2026, 6, 12, 8, 30, tzinfo=timezone.utc)
        self.assertEqual(
            retention_cutoff(7, now),
            datetime(2026, 6, 5, 8, 30, tzinfo=timezone.utc),
        )

    def test_retention_cutoff_never_uses_less_than_one_day(self) -> None:
        now = datetime(2026, 6, 12, 8, 30, tzinfo=timezone.utc)
        self.assertEqual(
            retention_cutoff(0, now),
            datetime(2026, 6, 11, 8, 30, tzinfo=timezone.utc),
        )


if __name__ == "__main__":
    unittest.main()
