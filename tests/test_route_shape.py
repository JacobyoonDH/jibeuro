"""심야버스 경로선: 서울시 노선 모양(getRoutePath)을 정류소 구간으로 잘라 그린다. 귀가비서 시각·먼 곳 처리."""
import os
import tempfile
import unittest

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
from jibeuro import nightbus, service  # noqa: E402
from jibeuro.engines.llm_parser import _norm_time  # noqa: E402


class RouteShapeTest(unittest.TestCase):
    def test_every_night_route_has_a_shape_matching_its_stops(self):
        rs = nightbus.routes()
        self.assertGreaterEqual(len(rs), 15)
        for name in rs:
            sh = nightbus._shape(name)
            self.assertIsNotNone(sh, name)
            self.assertFalse([k for k, i in enumerate(sh[1]) if i is None], name)   # 모든 정류소가 노선 모양 80m 안

    def test_segment_follows_shape_between_stops(self):
        rt = nightbus.routes()["N16"]
        for a, b in ((0, 12), (30, 55), (60, 61), (100, 131)):
            p = nightbus.road("N16", a, b)
            self.assertIsNotNone(p, (a, b))
            self.assertEqual(p[0], rt["stops"][a]["coord"])
            self.assertEqual(p[-1], rt["stops"][b]["coord"])
            length = sum(nightbus._d(x, y) for x, y in zip(p, p[1:]))
            self.assertLess(length, (rt["cum"][b] - rt["cum"][a]) * 1.8 + 400)
            self.assertLess(max(nightbus._d(x, y) for x, y in zip(p, p[1:])), 800)   # 중간이 끊겨 멀리 건너뛰지 않음

    def test_diagnosis_bus_leg_uses_shape(self):
        d = service.diagnose({"workplace_id": "doota", "destination_id": "wangsimni", "ready_time": "01:30",
                              "place": {"name": "영등포역", "coord": [37.5156, 126.9075]}})
        legs = [l for o in d["options"] for l in (o.get("legs") or []) if l["kind"] == "bus" and l.get("path")]
        self.assertTrue(legs)
        self.assertTrue(all(l.get("_road") and len(l["path"]) > 50 for l in legs))

    def test_afternoon_time_is_not_read_as_dawn(self):
        self.assertEqual(_norm_time("13:30", "1시 반에 끝나요"), "01:30")
        self.assertEqual(_norm_time("15:00", "오후 3시에 끝나요"), "15:00")
        self.assertEqual(_norm_time("03:00", "3시에 끝나요"), "03:00")

    def test_chat_place_limit_is_wider_than_shuttle_range(self):
        self.assertGreater(service.PLACE_MAX_M, service._ref()["policy"]["share_max_km"] * 1000)


if __name__ == "__main__":
    unittest.main()


class SmoothTest(unittest.TestCase):
    """노선 모양의 작은 되돌이(모퉁이에서 몇 m 나갔다 돌아오는 점)만 걷어 내는지."""

    def test_small_hook_is_removed(self):
        from jibeuro import nightbus
        line = [[37.56681, 126.98259], [37.56608, 126.98256], [37.56602, 126.98256], [37.56608, 126.98265],
                [37.56608, 126.98256], [37.56607, 126.98195]]
        out = nightbus._smooth(line)
        self.assertNotIn([37.56602, 126.98256], out)
        self.assertNotIn([37.56608, 126.98265], out)
        self.assertEqual(out[0], line[0])
        self.assertEqual(out[-1], line[-1])

    def test_real_turnaround_is_kept(self):
        from jibeuro import nightbus
        loop = [[37.5000, 127.0000], [37.5010, 127.0000], [37.5010, 127.0010], [37.5000, 127.0010], [37.5000, 127.00002]]
        self.assertEqual(nightbus._smooth(loop), loop)
