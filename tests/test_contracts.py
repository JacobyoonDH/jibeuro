"""엔진 계약 테스트 — 알고리즘을 바꿔 끼운 뒤 이 테스트가 통과하면 화면이 그대로 동작합니다.

  python -m unittest discover -s tests -v
  JIBEURO_OPTIMIZER=my_algo.milp:MilpOptimizer python -m unittest tests.test_contracts -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jibeuro import registry, timeutil as T  # noqa: E402
from jibeuro.contracts import (Application, CopilotBrief, Diagnosis, DispatchInput, ParseResult,  # noqa: E402
                               PlanOption, TripQuery, to_dict)
from jibeuro.reference import load_reference  # noqa: E402

REF = load_reference()
REASON_CODES = {"below_min_riders", "over_capacity", "over_budget", "no_vehicle", "wait_too_long", "no_route"}


def hhmm(s):
    return isinstance(s, str) and len(s) == 5 and s[2] == ":"


class TestOptimizer(unittest.TestCase):
    def run_level(self, level):
        apps = registry.get("demand").applications("2026-11-26", level, REF)
        apps = list(apps) + [Application(id="W9999", workplace_id="pyeonghwa", ready_time="00:40", destination_id="wangsimni")]
        data = DispatchInput("2026-11-26", level, apps, REF["vehicles"], REF["policy"], REF)
        return apps, registry.get("optimizer").optimize(data)

    def test_every_application_exactly_once(self):
        for level in REF["demand_levels"]:
            apps, plans = self.run_level(level)
            self.assertTrue(plans)
            ids = {a.id for a in apps}
            for p in plans:
                self.assertIsInstance(p, PlanOption)
                riders = [r for t in p.trips for r in t.riders]
                un = [u.application_id for u in p.unassigned]
                self.assertEqual(len(riders), len(set(riders)), f"{level}/{p.plan_id}: 중복 배정")
                self.assertEqual(set(riders) | set(un), ids, f"{level}/{p.plan_id}: 누락된 신청")
                self.assertFalse(set(riders) & set(un), f"{level}/{p.plan_id}: 배정과 미편성에 동시에 있음")
                self.assertEqual(p.served, len(riders))

    def test_constraints_and_formats(self):
        for level in REF["demand_levels"]:
            _, plans = self.run_level(level)
            self.assertLessEqual(sum(p.recommended for p in plans), 1)
            for p in plans:
                self.assertLessEqual(p.total_cost, REF["policy"]["daily_budget"], "예산 초과")
                self.assertEqual(p.total_cost, sum(t.cost for t in p.trips))
                for t in p.trips:
                    self.assertTrue(hhmm(t.depart))
                    self.assertLessEqual(len(t.riders), max(v["capacity"] for v in REF["vehicles"]), "정원 초과")
                    self.assertGreaterEqual(len(t.riders), REF["policy"]["min_riders_per_run"], "최소 인원 미달 회차")
                    self.assertTrue(all(hhmm(s.time) for s in t.stops))
                    boarded = [r for s in t.stops for r in s.board]
                    self.assertEqual(sorted(boarded), sorted(t.riders), "정류장별 승차자와 riders 불일치")
                    if t.kind == "loop_to_hub":
                        self.assertEqual({x.application_id for x in t.transfers}, set(t.riders))
                for u in p.unassigned:
                    self.assertIn(u.reason_code, REASON_CODES)
                    self.assertTrue(u.reason)
                to_dict(p)  # JSON 직렬화 가능해야 함


class TestDiagnoser(unittest.TestCase):
    def test_shape(self):
        for wp in REF["workplaces"]:
            for d in REF["destinations"]:
                for t in REF["service"]["time_presets"]:
                    dg = registry.get("diagnoser").diagnose(TripQuery(wp["id"], t, d["id"]), REF)
                    self.assertIsInstance(dg, Diagnosis)
                    ids = [o.id for o in dg.options]
                    self.assertIn(dg.recommended_option_id, ids)
                    for o in dg.options:
                        if o.available:
                            self.assertTrue(hhmm(o.arrive))
                            self.assertTrue(o.legs)


class TestParser(unittest.TestCase):
    def test_examples(self):
        p = registry.get("parser")
        r = p.parse("00:40 퇴근, 왕십리 가요", {"workplace_id": "pyeonghwa"}, REF)
        self.assertIsInstance(r, ParseResult)
        self.assertEqual(r.fields.get("ready_time"), "00:40")
        self.assertEqual(r.fields.get("destination_id"), "wangsimni")
        self.assertEqual(r.missing, [])
        self.assertEqual(p.parse("신청해 줘", {}, REF).intent, "apply")
        r = p.parse("두타에서 12시 반, 을지로", {}, REF)
        self.assertEqual((r.fields.get("workplace_id"), r.fields.get("ready_time"), r.fields.get("destination_id")),
                         ("doota", "00:30", "euljiro"))


class TestCopilot(unittest.TestCase):
    def test_brief(self):
        b = registry.get("copilot").brief({"total": 0, "by_slot": [], "by_destination": []}, [], REF)
        self.assertIsInstance(b, CopilotBrief)


class TestTime(unittest.TestCase):
    def test_midnight(self):
        self.assertEqual(T.diff("00:10", "23:50"), 20)
        self.assertEqual(T.add("23:55", 10), "00:05")


if __name__ == "__main__":
    unittest.main()


class ServiceHoursTest(unittest.TestCase):
    """신청 가능 퇴근 시각(service_hours, 기본 00:00~04:30) 안에서는 셔틀까지, 밖에서는 버스 안내만."""

    def test_diagnose_inside_and_outside(self):
        from jibeuro.contracts import TripQuery
        from jibeuro.schedule import in_service_hours
        diag = registry.get("diagnoser")
        for h in range(24):
            for m in (0, 30):
                t = f"{h:02d}:{m:02d}"
                d = diag.diagnose(TripQuery(workplace_id="pyeonghwa", ready_time=t, destination_id="wangsimni",
                                              max_wait_min=REF["service"]["default_max_wait_min"]), REF)
                sh = next(o for o in d.options if o.id == "shuttle_transfer")
                if in_service_hours(REF, t):
                    self.assertTrue(any(o.available and o.id != "bus_only" for o in d.options), t)
                else:
                    self.assertFalse(sh.available, t)

    def test_edge_dispatch(self):
        from jibeuro.contracts import Application, DispatchInput
        end = REF["service"]["service_hours"][1]
        apps = [Application(id=f"D{i}", workplace_id=w, ready_time=end, destination_id="euljiro")
                for i, w in enumerate(["doota", "doota", "pyeonghwa", "migliore", "jonghap"])]
        data = DispatchInput(service_date="2026-11-30", demand_level="normal", applications=apps,
                             vehicles=REF["vehicles"], policy=REF["policy"], reference=REF)
        plans = registry.get("optimizer").optimize(data)
        self.assertTrue(any(p.served == 5 for p in plans))
