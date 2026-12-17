import os
import tempfile
import unittest
from unittest import mock

from jibeuro import lastmile, routing

CAR = {"routes": [{"result_code": 0, "summary": {"duration": 600, "distance": 3000},
                   "sections": [{"roads": [{"vertexes": [127.0, 37.5, 127.01, 37.51, 127.02, 37.52]}]}]}]}
WALK = {"status": "OK", "route": {"properties": {"totalTime": 420, "totalDistance": 500},
                                  "legs": [{"steps": [{"path": {"points": [[127.0, 37.5], [127.003, 37.502]]}}]}]}}


class RoutingTest(unittest.TestCase):
    def setUp(self):
        routing._cache = {}
        routing._fail.update(car=0, walk=0)
        self.env = mock.patch.dict(os.environ, {"KAKAO_REST_KEY": "test", "JIBEURO_ROUTE_CACHE": ""})
        self.env.start()
        routing.CACHE_PATH = os.path.join(tempfile.mkdtemp(), "r.json")

    def tearDown(self):
        self.env.stop()

    def test_car_and_walk_parse(self):
        with mock.patch.object(routing, "_get", side_effect=[CAR, WALK]) as g:
            c = routing.route("car", [[37.5, 127.0], [37.52, 127.02]])
            w = routing.route("walk", [[37.5, 127.0], [37.502, 127.003]])
            self.assertEqual(c["sec"], 600)
            self.assertEqual(c["path"][0], [37.5, 127.0])
            self.assertEqual(w["path"][-1], [37.502, 127.003])
            routing.route("car", [[37.5, 127.0], [37.52, 127.02]])   # 캐시
            self.assertEqual(g.call_count, 2)

    def test_fallback_without_key(self):
        with mock.patch.dict(os.environ, {"KAKAO_REST_KEY": ""}):
            m, path, _, approx = lastmile.walk([37.5, 127.0], [37.505, 127.0])
            self.assertTrue(approx)
            self.assertEqual(len(path), 2)


class TaxiFareTest(unittest.TestCase):
    def test_seoul_taxi_bands(self):
        from jibeuro.fares import taxi_fare
        self.assertEqual(taxi_fare(1600, 3, "14:00"), 4800)
        self.assertEqual(taxi_fare(1600, 3, "01:00"), 6700)
        self.assertEqual(taxi_fare(1600, 3, "02:30"), 5800)
        self.assertGreater(taxi_fare(5000, 12, "01:00"), taxi_fare(5000, 12, "03:00"))


class FareCapTest(unittest.TestCase):
    def test_short_trip_stays_within_half_of_taxi(self):
        import os, tempfile
        os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
        from jibeuro import service
        d = service.diagnose({"workplace_id": "doota", "ready_time": "02:10", "destination_id": "euljiro"})
        for o in d["options"]:
            if o.get("available") and o["id"] != "bus_only" and not o.get("over_taxi_ratio"):
                self.assertLessEqual(o["total_fare"], d["taxi"]["fare"] * 0.5, o["id"])
