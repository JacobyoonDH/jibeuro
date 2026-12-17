import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import estimate_destinations as ed  # noqa: E402


class DownstreamTest(unittest.TestCase):
    def test_downstream_split(self):
        d = tempfile.mkdtemp()
        open(os.path.join(d, "ddm_night_boarding_monthly.csv"), "w").write("ym,ars,on00\n202610,02173,1\n")
        open(os.path.join(d, "route_stops.csv"), "w").write(
            "노선명,순번,ARS_ID\nN30,1,01001\nN30,2,02173\nN30,3,04001\nN30,4,05001\n")
        open(os.path.join(d, "night_stop_onoff.csv"), "w").write(
            "route,ars,on00,off00\nN30,01001,50,0\nN30,02173,100,0\nN30,04001,0,30\nN30,05001,0,10\n")
        out = os.path.join(d, "share.csv")
        by = ed.main(raw=d, out=out)
        self.assertAlmostEqual(by["성동"], 75.0)   # 04 → 성동, 100 × 30/40
        self.assertAlmostEqual(by["광진"], 25.0)
        self.assertNotIn("종로", by)              # 동대문보다 앞(상류) 정류소는 제외
