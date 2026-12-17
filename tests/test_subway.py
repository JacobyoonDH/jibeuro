import os
import tempfile
import unittest

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
from jibeuro import schedule  # noqa: E402
from jibeuro.reference import load_reference  # noqa: E402

REF = load_reference()


class SubwayTest(unittest.TestCase):
    def test_before_and_after_last_train(self):
        c = REF["workplaces"][0]["coord"]
        early = schedule.subway_status(REF, c, "00:00")
        late = schedule.subway_status(REF, c, "02:00")
        self.assertFalse(early["all_gone"])
        self.assertTrue(late["all_gone"])
        self.assertIn("첫차", late["message"])


class RideTimeTest(unittest.TestCase):
    def test_ride_time_csv(self):
        import copy, tempfile, os
        from jibeuro import reference, schedule
        ref = copy.deepcopy(reference.load_reference())
        p = os.path.join(tempfile.mkdtemp(), "r.csv")
        with open(p, "w", encoding="utf-8") as f:
            f.write("destination_id,route,hour,mean_min,p90_min,n_days\nwangsimni,N30,0,21.4,25,28\nwangsimni,N30,2,14.6,17,28\n")
        reference._attach_ride_times(ref, p)
        d = next(x for x in ref["destinations"] if x["id"] == "wangsimni")
        self.assertEqual(schedule.ride_min(d, "N30", "00:50"), 21)
        self.assertEqual(schedule.ride_min(d, "N30", "02:10"), 15)
        self.assertEqual(schedule.ride_min(d, "N30", "03:10"), 15)  # 값 없는 03시 → 가장 가까운 02시
        self.assertEqual(schedule.ride_min(d, "D-wangsimni", "05:00"), d["bus_ride_min"])
