import unittest

from app.services.impact_pipeline import blocking_provider_error


class FakeResponse:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


class FakeProviderError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"provider status {status_code}")
        self.response = FakeResponse(status_code)


class ImpactPipelineTest(unittest.TestCase):
    def test_payment_required_stops_analysis_cycle(self) -> None:
        self.assertTrue(blocking_provider_error(FakeProviderError(402)))

    def test_output_error_does_not_stop_other_clusters(self) -> None:
        self.assertFalse(blocking_provider_error(ValueError("invalid output")))


if __name__ == "__main__":
    unittest.main()
