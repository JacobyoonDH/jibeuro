"""수요 근거(서울 전역 심야 승차 모형) 결과 파일과 운영 콘솔용 응답."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "dm.sqlite3"))

from jibeuro import service  # noqa: E402
from jibeuro.reference import ROOT  # noqa: E402


class DemandModelTest(unittest.TestCase):
    def test_model_beats_baseline_and_sets_plan_base(self):
        d = service.demand_model()
        self.assertTrue(d["available"])
        v = d["validation"]
        self.assertTrue(d["accepted"])
        self.assertLess(v["model_mape_pct"], v["baseline_mape_pct"])
        self.assertAlmostEqual(v["baseline_mape_pct"], 5.11, places=2)   # 기준선
        lv0 = d["levels"]                                                 # 편성 기준 = 모형 보통 승차 × 전환율
        self.assertEqual(d["plan_base"], round(lv0["model_boardings"]["normal"] * lv0["conversion"]))
        self.assertNotIn("daily", d)                                     # 날짜별 표는 응답에 싣지 않음
        lv = d["levels"]["model_boardings"]
        self.assertLess(lv["low"], lv["normal"])
        self.assertLess(lv["normal"], lv["high"])
        self.assertEqual(d["hubs"][0]["rank"], 1)
        self.assertTrue(any(h["hub"].startswith("동대문") for h in d["hubs"]))

    def test_daily_table_covers_the_finals(self):
        with open(os.path.join(ROOT, "data", "forecast", "demand_model.json"), encoding="utf-8") as f:
            m = json.load(f)
        for day in ("2026-12-18", "2026-12-19", "2026-12-20"):
            self.assertIn(day, m["daily"])


if __name__ == "__main__":
    unittest.main()
