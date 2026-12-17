"""서비스 B안: 버스 먼저, 안 되는 사람만 같은 방향 합승으로 목적지 근처 하차."""
import os
import tempfile
import unittest

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.json"))

from jibeuro import destinations, lastmile, service  # noqa: E402


def diag(t, name, coord):
    return service.diagnose({"workplace_id": "doota", "ready_time": t, "destination_id": "sinseol",
                             "place": {"name": name, "coord": coord}})


class ShareTest(unittest.TestCase):
    def test_bus_good_rules(self):
        self.assertTrue(lastmile.bus_good({"available": True, "outdoor_wait_min": 5, "final": {"kind": "walk", "km": 0.4}}))
        self.assertFalse(lastmile.bus_good({"available": True, "outdoor_wait_min": 12, "final": {"kind": "walk"}}))
        self.assertFalse(lastmile.bus_good({"available": True, "outdoor_wait_min": 3, "final": {"kind": "taxi", "km": 3.5}}))
        self.assertFalse(lastmile.bus_good({"available": False}))

    def test_short_wait_goes_by_bus(self):
        d = diag("01:20", "신설동", [37.5759, 127.0247])
        self.assertIn(d["recommended_option_id"], ("bus_only", "walk_only"))

    def test_no_bus_goes_shared_ride_near_place(self):
        d = diag("03:20", "잠실", [37.5133, 127.1001])
        self.assertEqual(d["recommended_option_id"], "shuttle_direct")
        sd = next(o for o in d["options"] if o["id"] == "shuttle_direct")
        self.assertIn("근처", sd["title"])
        self.assertEqual(sd["legs"][-1]["kind"], "walk")
        self.assertLessEqual(sd["total_fare"], d["taxi"]["fare"] * 0.5)

    def test_synthetic_place_in_gu(self):
        p = destinations.synthetic_place("노원", "PN001")
        self.assertLess(lastmile.dist_m(p["coord"], destinations.GU_CENTER["노원"]), 1300)
        self.assertEqual(p, destinations.synthetic_place("노원", "PN001"))

    def test_dispatch_only_shuttle_riders(self):
        all_apps, apps = service._dispatch_applications("normal")
        self.assertTrue(apps)
        self.assertTrue(all(service.needs_shuttle(a) for a in apps))
        self.assertLess(len(apps), len(all_apps))

    def test_corridor_drops_in_distance_order(self):
        d = service.dashboard("normal")
        b = next(p for p in d["plans"] if p["kind"] == "direct")
        hub = service._ref()["hub"]["coord"]
        for t in b["trips"]:
            drops = [s for s in t["stops"] if str(s["point_id"]).startswith("drop-")]
            self.assertTrue(drops)
            ds = [lastmile.dist_m(hub, s["coord"]) for s in drops]
            # 가까운 순으로 내리되, 목적지가 가까운 사람끼리 묶인 하차 지점은 사이 정류소로 옮겨져 수십 m 앞뒤가 바뀔 수 있음
            for x, y in zip(ds, ds[1:]):
                self.assertLessEqual(x, y + 300, ds)
        self.assertIn("bus_better", d["summary"])

    def test_opt_in_share_is_dispatched(self):
        from jibeuro.contracts import Application
        a = Application(id="WX1", workplace_id="doota", ready_time="01:20", destination_id="sinseol",
                        place={"name": "신설동", "coord": [37.5759, 127.0247]}, preferred_option="shuttle_direct")
        self.assertNotEqual(service.route_choice(a), "shuttle")
        self.assertTrue(service.needs_shuttle(a))
        a.preferred_option = "shuttle_transfer"
        self.assertFalse(service.needs_shuttle(a))


if __name__ == "__main__":
    unittest.main()


class FareAndDropRuleTest(unittest.TestCase):
    def test_share_fare_formula(self):
        from jibeuro import lastmile as L
        a = [37.5670, 127.0095]
        self.assertEqual(L.share_fare(a, a, "01:40"), 2000)                      # 3km까지 기본 2,000원
        far = [37.5670, 127.0095 + 10000 / (111000 * 0.7923)]                     # 직선 10km → 도로 약 14km
        self.assertEqual(L.share_fare(a, far, "01:40"), 2000 + int(400 * (14 - 3)) // 100 * 100)
        self.assertLessEqual(L.share_fare(a, far, "01:40", a, [far[0], far[1] - 0.03]), 7000)  # 택시 절반 상한

    def test_transfer_fare_fixed(self):
        from jibeuro.reference import load_reference
        self.assertEqual(load_reference()["policy"]["transfer_fare"], 1000)
