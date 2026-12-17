"""당일 버스 도착 정보(OA-1091)로 첫 버스 대기를 고치는 부분과 반딧불이버스 비교."""
import datetime as dt
import os
import time
import unittest
from unittest import mock

from jibeuro import arrival, nightbus, schedule, service

DDP = [37.5665, 127.0090]
XML = """<?xml version="1.0" encoding="UTF-8"?><ServiceResult><msgHeader><headerCd>0</headerCd><headerMsg>ok</headerMsg></msgHeader>
<msgBody><itemList><arsId>2171</arsId><arrmsg1>4분10초후[2번째 전]</arrmsg1><vehId1>122014149</vehId1><traTime1>250</traTime1><arrmsg2>25분후</arrmsg2><vehId2>122014127</vehId2><traTime2>1510</traTime2></itemList>
<itemList><arsId>02172</arsId><arrmsg1>운행종료</arrmsg1><vehId1>0</vehId1><traTime1>0</traTime1><traTime2>0</traTime2></itemList>
<itemList><arsId>02173</arsId><arrmsg1>운행종료</arrmsg1><vehId1>0</vehId1><traTime1>1</traTime1><arrmsg2>출발대기</arrmsg2><vehId2>5</vehId2><traTime2>60</traTime2></itemList></msgBody></ServiceResult>""".encode("utf-8")


class ArrivalTest(unittest.TestCase):
    def setUp(self):
        arrival._cache.clear()
        self.env = mock.patch.dict(os.environ, {"DATA_GO_KR_KEY": "test-key"})
        self.env.start()
        self.clock = mock.patch.object(arrival, "real_clock", lambda: True)
        self.clock.start()

    def tearDown(self):
        self.clock.stop()
        self.env.stop()
        arrival._cache.clear()

    def test_parse(self):
        d = arrival.parse(XML)
        self.assertEqual(d["02171"], [250, 1510])
        self.assertEqual(d["02172"], [])
        self.assertEqual(d["02173"], [])   # 운행종료·출발대기에 남은 값은 버림
        with self.assertRaises(ValueError):
            arrival.parse(b"<ServiceResult><msgHeader><headerCd>7</headerCd><headerMsg>key</headerMsg></msgHeader></ServiceResult>")

    def test_next_after_uses_first_bus_not_before_arrival_at_stop(self):
        arrival._cache["N62"] = (time.time(), {"02171": [250, 1510]})
        now = dt.datetime(2026, 12, 18, 1, 0, 0, tzinfo=arrival.KST)
        self.assertEqual(arrival.next_after("N62", "02171", "01:02", now), "01:04")
        self.assertEqual(arrival.next_after("N62", "02171", "01:10", now), "01:25")   # 4분 뒤 버스는 못 타니 다음 버스
        self.assertIsNone(arrival.next_after("N62", "02171", "01:40", now))            # 받은 정보 밖 → 시각표
        self.assertIsNone(arrival.next_after("N62", "02171", "03:30", now))            # 너무 먼 뒤 → 시각표
        self.assertIsNone(arrival.next_after("N62", "09999", "01:02", now))

    def test_off_without_key_or_with_ops_clock(self):
        arrival._cache["N62"] = (time.time(), {"02171": [240]})
        now = dt.datetime(2026, 12, 18, 1, 0, 0, tzinfo=arrival.KST)
        with mock.patch.object(arrival, "real_clock", lambda: False):   # 콘솔에서 운영 시각을 맞춘 동안
            self.assertIsNone(arrival.next_after("N62", "02171", "01:02", now))
        with mock.patch.dict(os.environ, {"DATA_GO_KR_KEY": ""}):
            self.assertIsNone(arrival.next_after("N62", "02171", "01:02", now))

    def test_fetch_failure_falls_back(self):
        with mock.patch.object(arrival, "urlopen", side_effect=OSError("down")):
            got, data = arrival.route_arrivals("N62")
        self.assertIsNone(data)
        self.assertIsNone(arrival.next_after("N62", "02171", "01:02", dt.datetime(2026, 12, 18, 1, 0, tzinfo=arrival.KST)))

    def test_plan_live_replaces_first_wait_only(self):
        base = nightbus.plan(DDP, "01:40", [37.5612, 127.0371])
        with mock.patch.object(arrival, "prefetch", lambda rs, after=None: None), \
                mock.patch.object(arrival, "next_after", lambda r, ars, after, now=None: nightbus.T.add(after, 3)):
            p = nightbus.plan(DDP, "01:40", [37.5612, 127.0371], live=True)
        s = p["segments"][0]
        self.assertTrue(s["live"])
        self.assertFalse(s["est"])
        self.assertEqual(s["wait_min"], 3)
        self.assertFalse(base["segments"][0]["live"])

    def test_dispatch_never_calls_arrival(self):
        with mock.patch.object(arrival, "next_after", side_effect=AssertionError("편성은 시각표만")), \
                mock.patch.object(arrival, "prefetch", side_effect=AssertionError("편성은 시각표만")):
            nightbus.plan(DDP, "01:40", [37.6133, 127.0301])
            service.dashboard()


class FireflyTest(unittest.TestCase):
    def test_loaded_but_not_counted_as_owl(self):
        self.assertIn("반딧불이01", nightbus.routes())
        self.assertEqual(len(nightbus.covered_routes()), 14)
        self.assertFalse(any("가상" in s["name"] for s in nightbus.routes()["반딧불이01"]["stops"]))

    def test_compared_only_when_asked(self):
        myeongdong = [37.5636, 126.9827]
        a = nightbus.plan(DDP, "01:00", myeongdong)
        b = nightbus.plan(DDP, "01:00", myeongdong, firefly=True)
        self.assertFalse(any(nightbus.is_firefly(r) for r in a["routes"]))
        self.assertEqual(b["routes"], ["반딧불이01"])
        self.assertLessEqual(b["score"], a["score"])
        self.assertEqual(nightbus.fare(b["routes"]), 3000)
        self.assertEqual(nightbus.label_many(b["routes"]), "반딧불이버스")
        self.assertEqual(nightbus.label_many(["N13", "N26"]), "심야버스 N13 → N26")

    def test_not_running_before_it_reaches_ddp(self):
        # 강남 방향은 홍대를 돌아 01:07 에야 동대문을 지남
        ts, est = nightbus.times_at("반딧불이01", 46)
        self.assertEqual(ts[0], "01:07")
        self.assertFalse(est)

    def test_diagnose_shows_firefly_fare(self):
        ref = service._ref()
        with mock.patch.dict(os.environ, {"DATA_GO_KR_KEY": ""}):
            d = service.diagnose({"workplace_id": ref["workplaces"][0]["id"], "destination_id": ref["destinations"][0]["id"],
                                  "ready_time": "01:00", "place": {"name": "명동역", "coord": [37.5609, 126.9863]}})
        bo = next(o for o in d["options"] if o["id"] == "bus_only")
        if bo.get("available") and any(nightbus.is_firefly(r) for r in bo.get("routes", [])):
            self.assertEqual(bo["fare_parts"]["bus"], 3000)
            self.assertIn("반딧불이버스", bo["title"])


class CostSplitTest(unittest.TestCase):
    def test_split_adds_up_and_is_labelled(self):
        service.reset()
        d = service.dashboard("normal")
        plan = d["plans"][0]
        r = service.publish({"plan_id": plan["plan_id"], "level": "normal"})
        self.assertTrue(r["ok"])
        sp = service.published()["published"]["split"]
        self.assertEqual(sp["cost"], plan["total_cost"])
        self.assertEqual(sp["worker"] + sp["merchant"] + sp["district"], sp["cost"])
        self.assertEqual(sp["riders"], plan["served"])
        self.assertGreater(sp["worker"], 0)
        self.assertLess(sp["worker"], sp["cost"])
        service.unpublish()


if __name__ == "__main__":
    unittest.main()
