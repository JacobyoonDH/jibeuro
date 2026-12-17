import unittest

from jibeuro import nightbus, service

DDP = [37.5670, 127.0095]


class NightBusTest(unittest.TestCase):
    def test_all_routes_loaded(self):
        self.assertEqual(len(nightbus.covered_routes()), 14)   # 서울 올빼미버스 14개(공항 심야버스 제외)
        self.assertFalse(any(r in nightbus.AIRPORT for r in nightbus.covered_routes()))

    def test_mia_sageori_direct(self):
        p = nightbus.plan(DDP, "01:40", [37.6133, 127.0301])
        self.assertIsNotNone(p)
        self.assertEqual(p["routes"], ["N16"])
        self.assertLess(p["final_m"], 500)

    def test_wangsimni_n62(self):
        p = nightbus.plan(DDP, "01:42", [37.5612, 127.0371])
        self.assertIn("N62", p["routes"])

    def test_transfer_reaches_farther(self):
        # 동대문에서 바로 가는 노선이 없는 먼 곳도 환승 포함해 목적지에 더 가까워짐
        tgt = [37.5384, 127.0857]   # 강변·구의 쪽
        p = nightbus.plan(DDP, "01:40", tgt)
        self.assertIsNotNone(p)
        self.assertLess(p["final_m"], 4000)

    def test_hint_endpoint(self):
        r = service.transit_hint({"place": {"name": "미아사거리역", "coord": [37.6133, 127.0301]},
                                  "workplace_id": "doota", "ready_time": "01:40"})
        self.assertTrue(r["found"])
        self.assertEqual(r["routes"][0], "N16")

    def test_diagnose_recommends_bus_when_wait_short(self):
        r = service.diagnose({"workplace_id": "doota", "ready_time": "01:40", "destination_id": "sinseol",
                              "place": {"name": "미아사거리역", "coord": [37.6133, 127.0301]}})
        rec = next(o for o in r["options"] if o["id"] == r["recommended_option_id"])
        self.assertTrue(rec["available"])

    def test_no_transfer_shuttle_when_walk_reaches_same_bus(self):
        # 두타몰 → 문래: 걸어서 DDP 정류소의 같은 N16을 탈 수 있으면 환승 셔틀을 끼우지 않음 (owner 12-07)
        r = service.diagnose({"workplace_id": "doota", "ready_time": "01:30", "destination_id": "sinseol",
                              "place": {"name": "문래자이아파트", "coord": [37.5130, 126.8935]}})
        self.assertNotEqual(r["recommended_option_id"], "shuttle_transfer")


if __name__ == "__main__":
    unittest.main()
