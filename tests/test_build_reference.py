"""tools/build_reference.py 가 열린데이터 형식 파일로 기준 정보를 갱신하는지 (가짜 소형 파일로 확인)."""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("build_reference", os.path.join(ROOT, "tools", "build_reference.py"))
br = importlib.util.module_from_spec(spec)
spec.loader.exec_module(br)


class BuildReferenceTest(unittest.TestCase):
    def test_update(self):
        d = tempfile.mkdtemp()
        raw = os.path.join(d, "raw"); os.makedirs(raw)
        shutil.copy(os.path.join(ROOT, "data", "reference.json"), os.path.join(d, "reference.json"))
        with open(os.path.join(d, "mapping.json"), "w", encoding="utf-8") as f:
            json.dump({"hub": {"ars": "2173"}, "pickup_points": {"doota_front": "02001"},
                       "destinations": {"wangsimni": {"ars": "04001", "routes": ["N30"]}}}, f)
        with open(os.path.join(raw, "stops.csv"), "w", encoding="cp949") as f:
            f.write("노드ID,정류소번호,정류소명,X좌표,Y좌표\n1,02173,동대문역사문화공원,127.0090,37.5660\n"
                    "2,02001,두타앞,127.0100,37.5690\n3,04001,왕십리역,127.0370,37.5610\n")
        with open(os.path.join(raw, "route_stops.csv"), "w", encoding="utf-8") as f:
            f.write("노선명,순번,ARS-ID,정류소명,X좌표,Y좌표\nN30,1,01000,앞,126.99,37.56\nN30,2,02173,DDP,127.009,37.566\n"
                    "N30,3,03000,중간,127.02,37.565\nN30,4,04001,왕십리,127.037,37.561\n")
        with open(os.path.join(raw, "firstlast.csv"), "w", encoding="utf-8") as f:
            f.write("노선명,첫차,막차,배차간격,ARS\nN30,23:10,03:20,35,04001\nN30,23:30,03:50,35,02173\n")  # 환승 거점 행만 써야 함
        br.RAW, br.REF, br.MAP = raw, os.path.join(d, "reference.json"), os.path.join(d, "mapping.json")
        changes, missing = br.main(write=True)
        ref = json.load(open(br.REF, encoding="utf-8"))
        self.assertEqual(ref["hub"]["coord"], [37.566, 127.009])
        wang = next(x for x in ref["destinations"] if x["id"] == "wangsimni")
        self.assertEqual(len(wang["bus_path"]), 3)
        tt = ref["bus_timetables"]["N30"]
        self.assertEqual((tt["first"], tt["last"], tt["headway_min"]), ("23:30", "03:50", 35))
        self.assertNotIn("times", tt)


class BoardArsTest(unittest.TestCase):
    def test_board_ars(self):
        d = tempfile.mkdtemp()
        raw = os.path.join(d, "raw"); os.makedirs(raw)
        shutil.copy(os.path.join(ROOT, "data", "reference.json"), os.path.join(d, "reference.json"))
        with open(os.path.join(d, "mapping.json"), "w", encoding="utf-8") as f:
            json.dump({"hub": {"ars": "02173"}, "pickup_points": {},
                       "destinations": {"sinseol": {"ars": "06001", "board_ars": "01023", "routes": ["N26"]}}}, f)
        with open(os.path.join(raw, "stops.csv"), "w", encoding="utf-8") as f:
            f.write("정류소번호,X좌표,Y좌표\n02173,127.009,37.566\n01023,127.010,37.571\n06001,127.025,37.575\n")
        with open(os.path.join(raw, "route_stops.csv"), "w", encoding="utf-8") as f:
            f.write("노선명,순번,ARS-ID,X좌표,Y좌표\nN26,1,01023,127.010,37.571\nN26,2,05000,127.02,37.573\nN26,3,06001,127.025,37.575\n")
        with open(os.path.join(raw, "firstlast.csv"), "w", encoding="utf-8") as f:
            f.write("노선명,첫차,막차,배차간격,ARS\nN26,23:00,04:00,40,06001\nN26,23:20,04:10,40,01023\n")
        br.RAW, br.REF, br.MAP = raw, os.path.join(d, "reference.json"), os.path.join(d, "mapping.json")
        br.main(write=True)
        ref = json.load(open(br.REF, encoding="utf-8"))
        s = next(x for x in ref["destinations"] if x["id"] == "sinseol")
        self.assertEqual(s["board_coord"], [37.571, 127.01])
        self.assertEqual(len(s["bus_path"]), 3)
        self.assertEqual(ref["bus_timetables"]["N26"]["first"], "23:20")


class BoardWalkDiagnoseTest(unittest.TestCase):
    def test_walk_leg_to_board_stop(self):
        from jibeuro.contracts import TripQuery
        from jibeuro.engines.stub_diagnoser import TimetableDiagnoser
        from jibeuro.reference import load_reference
        ref = load_reference()
        d = next(x for x in ref["destinations"] if x["id"] == "sinseol")
        d["board_coord"], d["board_stop_name"] = [37.5711, 127.0098], "동대문역.흥인지문"
        r = TimetableDiagnoser().diagnose(TripQuery(workplace_id="doota", ready_time="00:40", destination_id="sinseol"), ref)
        bus_only = next(o for o in r.options if o.id == "bus_only")
        self.assertEqual([l.kind for l in bus_only.legs], ["walk", "walk", "wait", "bus"])
        self.assertIn("동대문역.흥인지문", bus_only.legs[3].detail if hasattr(bus_only.legs[3], "detail") else str(bus_only.legs[3]))
