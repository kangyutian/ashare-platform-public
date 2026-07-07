import unittest

from app.services.simulation_pipeline import position_return


class SimulationPipelineTest(unittest.TestCase):
    def test_position_return(self) -> None:
        self.assertAlmostEqual(position_return(10, 11), 10)
        self.assertAlmostEqual(position_return(10, 9), -10)
        self.assertEqual(position_return(0, 9), 0)
