import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jibeuro import lastbus, nightbus, schedule  # noqa: E402
from jibeuro.reference import load_reference  # noqa: E402


class LastBusTest(unittest.TestCase):
    def test_observed_last_extends_timetable(self):
        # DDP 실시간 확인(12-05·12-09): N30 03:59, N26 03:34, N62 03:17 까지 옴
        tt = nightbus._timetables()
        self.assertEqual(tt[("N30", "02173")][1], "03:59")
        self.assertEqual(tt[("N26", "01023")][1], "03:34")
        self.assertEqual(lastbus.extend_min("N16"), 0)

    def test_bus_after_three(self):
        ref = load_reference()
        self.assertIsNotNone(schedule.next_bus(ref, "N30", "03:30"))
        self.assertEqual(ref["bus_timetables"]["N62"]["last"], "03:17")


if __name__ == "__main__":
    unittest.main()
