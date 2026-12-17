"""근로자 신청 → 운영자 게시 → 배정/미편성 → 탑승 확인까지 서비스 흐름 테스트 (서버 없이 service 직접 호출)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["JIBEURO_DB"] = os.path.join(tempfile.mkdtemp(), "test.sqlite3")

from jibeuro import service  # noqa: E402


class TestFlow(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "12:00"})   # 실제 시각과 무관하게(새벽에 돌려도 마감에 걸리지 않게)

    def tearDown(self):
        service.set_clock({"clock": None})

    def test_apply_publish_board(self):
        a = service.apply({"workplace_id": "pyeonghwa", "ready_time": "01:40", "destination_id": "wangsimni", "option": "shuttle_direct"})["application"]   # 버스가 나아도 본인이 합승 선택
        self.assertEqual(service.application_status(a["id"])["status"], "waiting")
        d = service.dashboard("normal")
        self.assertEqual(d["summary"]["worker"], 1)
        plan = next(p for p in d["plans"] if p["recommended"])
        service.publish({"level": "normal", "plan_id": plan["plan_id"]})
        st = service.application_status(a["id"])
        self.assertIn(st["status"], ("assigned", "unassigned"))
        if st["status"] == "assigned":
            self.assertTrue(st["timeline"])
            service.board(a["id"])
            self.assertTrue(service.application_status(a["id"])["boarded_at"])

    def test_unassigned_has_reason(self):
        # 04:30 퇴근은 혼자라 최소 인원 미달로 미편성되어야 함 (기본 이용 시간 밖이라 이 테스트 동안만 넓힘)
        hours = list(service.meta()["service"]["service_hours"])
        service.update_settings({"service_hours": ["00:00", "04:30"]})
        try:
            a = service.apply({"workplace_id": "doota", "ready_time": "04:30", "destination_id": "sinseol"})["application"]
            service.publish({"level": "low", "plan_id": service.dashboard("low")["plans"][0]["plan_id"]})
            st = service.application_status(a["id"])
        finally:
            service.update_settings({"service_hours": hours})
        self.assertEqual(st["status"], "unassigned")
        self.assertTrue(st["reason"])

    def test_walk_better_is_not_dispatched(self):
        # 두타몰 → 을지로4가(걸어서 약 17분): 걷기 기준(15분)은 넘지만 심야버스가 셔틀보다 빨라 버스 추천, 편성에서 제외
        d = service.diagnose({"workplace_id": "doota", "ready_time": "01:30", "destination_id": "euljiro"})
        self.assertIn(d["recommended_option_id"], ("walk_only", "bus_only"))
        a = service.apply({"workplace_id": "doota", "ready_time": "01:30", "destination_id": "euljiro"})["application"]
        service.publish({"level": "low", "plan_id": service.dashboard("low")["plans"][0]["plan_id"]})
        st = service.application_status(a["id"])
        self.assertIn(st["reason_code"], ("walk_better", "bus_better"))
        # 먼 방향은 셔틀 추천 그대로
        far = service.diagnose({"workplace_id": "doota", "ready_time": "02:40", "destination_id": "sinseol"})
        self.assertNotEqual(far["recommended_option_id"], "walk_only")

    def test_assistant(self):
        r = service.assistant({"text": "00:40 퇴근, 왕십리 가요", "context": {"workplace_id": "pyeonghwa"}})
        self.assertIsNotNone(r["diagnosis"])
        self.assertEqual(r["context"]["destination_id"], "wangsimni")


if __name__ == "__main__":
    unittest.main()


class ServiceHoursFlowTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "12:00"})   # 실제 시각과 무관하게(새벽에 돌려도 마감에 걸리지 않게)

    def tearDown(self):
        service.set_clock({"clock": None})

    def test_outside_hours_rejected_and_settings(self):
        with self.assertRaises(ValueError):
            service.apply({"workplace_id": "pyeonghwa", "ready_time": "15:00", "destination_id": "wangsimni"})
        hours = list(service.meta()["service"]["service_hours"])
        service.update_settings({"service_hours": ["14:00", "04:30"]})
        try:
            a = service.apply({"workplace_id": "pyeonghwa", "ready_time": "15:00", "destination_id": "wangsimni"})
            self.assertEqual(a["status"], "submitted")
            self.assertEqual(service.meta()["service"]["service_hours"], ["14:00", "04:30"])
            with self.assertRaises(ValueError):
                service.update_settings({"service_hours": ["04:30", "00:00"]})
        finally:
            service.update_settings({"service_hours": hours})
