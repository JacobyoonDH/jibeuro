"""목적지만 말하면 이어 탈 심야버스 방향을 앱이 정한다 (카카오 검색은 가짜로 대체)."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
from jibeuro import routing, service  # noqa: E402

PLACES = {"미아사거리": [37.6133, 127.0301], "부산역": [35.1152, 129.0422], "행당역": [37.5577, 127.0295]}


def fake_search(q, near=None):
    c = PLACES.get(q)
    return {"name": q, "coord": c, "addr": ""} if c else None


class PlaceResolveTest(unittest.TestCase):
    def ask(self, text, ctx=None):
        with mock.patch.object(routing, "search_place", fake_search):
            return service.assistant({"text": text, "context": ctx or {}})

    def test_free_place_picks_direction(self):
        r = self.ask("두타몰 02:00 퇴근, 행당역 가요")
        self.assertEqual(r["context"]["destination_id"], "wangsimni")
        self.assertEqual(r["context"]["place"]["name"], "행당역")
        self.assertIsNotNone(r["diagnosis"])
        self.assertEqual(r["diagnosis"]["place"]["name"], "행당역")

    def test_negation_is_never_a_place(self):
        searched = []
        def spy(q, near=None):
            searched.append(q)
            return {"name": q, "coord": PLACES["행당역"], "addr": ""}
        with mock.patch.object(routing, "search_place", spy):
            r = service.assistant({"text": "아직 신청하지 마세요", "context": {"workplace_id": "doota", "ready_time": "01:40",
                                                                     "destination_id": "sinseol"}})
        self.assertEqual(searched, [])
        self.assertNotEqual(r["parse"]["intent"], "apply")
        self.assertIn("신청하지 않았", r["parse"]["reply"])

    def test_far_place_is_refused(self):
        r = self.ask("평화시장 02:10 퇴근, 부산역 갈래요")
        self.assertNotIn("destination_id", r["context"])
        self.assertIn("어려운", r["parse"]["reply"])

    def test_changing_direction_drops_old_place(self):
        r = self.ask("왕십리 말고 을지로로 갈게요", {"workplace_id": "doota", "ready_time": "02:00",
                                              "destination_id": "wangsimni", "place": {"name": "행당역", "coord": PLACES["행당역"]}})
        self.assertNotIn("place", r["context"])



class OutsideAreaTest(unittest.TestCase):
    def test_outside_origin_warns_but_still_answers(self):
        seongsu = {"name": "성수역", "coord": [37.5446, 127.0557]}
        d = service.diagnose({"workplace_id": "doota", "ready_time": "01:40", "destination_id": "wangsimni", "origin": seongsu})
        self.assertIn("대상 지역 외", d["outside_area"]["message"])
        self.assertTrue(any(o.get("available") for o in d["options"]))
        inside = service.diagnose({"workplace_id": "doota", "ready_time": "01:40", "destination_id": "wangsimni",
                                   "origin": {"name": "두타몰", "coord": [37.5689, 127.0089]}})
        self.assertNotIn("outside_area", inside)

ANAM = [37.5863, 127.0292]


def kakao_like(q, near=None):
    """카카오 검색 흉내: 출구 번호가 붙으면 엉뚱한 가게가 먼저 나오고, 역 이름만 넣으면 '안암역 6호선'이 나옴."""
    q = q.strip()
    if q in ("안암역", "안암역 6호선"):
        return {"name": "안암역 6호선", "coord": ANAM, "addr": ""}
    if "안암역" in q and "출구" in q:
        return {"name": "이디야커피 안암역점", "coord": [37.5861, 127.0300], "addr": ""}
    if q == "고대병원":
        return {"name": "고려대학교안암병원", "coord": [37.5871, 127.0266], "addr": ""}
    return fake_search(q, near)


class ConversationTest(unittest.TestCase):
    """귀가비서가 같은 질문을 되풀이하지 않고 여러 차례 주고받으며 경로까지 가는지."""

    def talk(self, turns, parse=None):
        ctx, log, out = {}, [], []
        for text in turns:
            with mock.patch.object(routing, "search_place", kakao_like):
                if parse:
                    with mock.patch.object(service.registry.get("parser"), "parse", parse):
                        r = service.assistant({"text": text, "context": ctx, "history": log[-8:]})
                else:
                    r = service.assistant({"text": text, "context": ctx, "history": log[-8:]})
            ctx = r["context"]
            log += [{"role": "user", "text": text}, {"role": "assistant", "text": r["parse"]["reply"]}]
            out.append(r)
        return out

    def test_station_exit_resolves_and_flow_continues(self):
        a, b = self.talk(["안암역6번출구까지 가려하는데 어떻게 갈수있어?", "두타몰에서 02:00 퇴근이에요"])
        self.assertEqual(a["context"]["place"]["coord"], ANAM)
        self.assertIn("안암역", a["context"]["place"]["name"])
        self.assertNotIn("맞을까요", a["parse"]["reply"])
        self.assertIn("퇴근 시각", a["parse"]["reply"])
        self.assertIsNotNone(b["diagnosis"])                      # 조건이 다 모이면 경로 안내까지
        self.assertEqual(b["context"]["place"]["coord"], ANAM)    # 앞에서 말한 목적지를 잊지 않음

    def test_llm_spaced_place_name(self):
        from jibeuro.contracts import ParseResult
        def parse(text, ctx, ref, history=None):   # 모델이 '안암역 6번 출구'처럼 띄어 써서 돌려주는 경우
            if "안암역" in text:
                return ParseResult(fields={}, missing=["workplace_id", "ready_time", "destination_id"], reply="", intent="trip", place="안암역 6번 출구")
            return ParseResult(fields={"workplace_id": "doota", "ready_time": "02:00"}, missing=[], reply="")
        a, b, c = self.talk(["안암역6번출구까지 가려하는데 어떻게 갈수있어?", "응 안암역 6번출구가 가고싶은곳이 맞아", "두타몰 2시 퇴근"], parse)
        self.assertEqual(a["context"]["place"]["coord"], ANAM)
        self.assertNotEqual(a["parse"]["reply"], "")
        self.assertEqual(b["context"]["place"]["coord"], ANAM)    # 다시 확인해 줘도 같은 질문을 되풀이하지 않음
        self.assertNotIn("맞을까요", b["parse"]["reply"])
        self.assertIsNotNone(c["diagnosis"])

    def test_unsure_place_asks_once_then_yes_accepts(self):
        from jibeuro.contracts import ParseResult
        def parse(text, ctx, ref, history=None):
            return ParseResult(fields={}, missing=["workplace_id", "ready_time", "destination_id"], reply="", intent="trip", place="고대병원")
        a, b = self.talk(["고대병원 가려고요", "네 맞아요"], parse)
        self.assertIn("고려대학교안암병원", a["parse"]["reply"])   # 찾은 곳 이름을 보여 주고 물음
        self.assertNotIn("place", a["context"])
        self.assertEqual(b["context"]["place"]["name"], "고려대학교안암병원")
        self.assertNotIn("place_ask", b["context"])
        self.assertIn("퇴근 시각", b["parse"]["reply"])

    def test_all_conditions_in_one_message_goes_straight_to_route(self):
        from jibeuro.contracts import ParseResult
        def parse(text, ctx, ref, history=None):   # 실제 서버에서 본 경우: 조건은 다 읽고, 목적지는 place 로만 줌 + 모델이 "목록에 없어서…"라고 말함
            return ParseResult(fields={"workplace_id": "doota", "ready_time": "02:00"}, missing=["destination_id"],
                               reply="안암역 방면은 저희 목적지 목록에 없어서 다른 방면으로 바꾸실 수 있을까요?", place="안암역 6번출구")
        (a,) = self.talk(["두타몰에서 2시에 끝나고 안암역 6번출구로 가요"], parse)
        self.assertIsNotNone(a["diagnosis"])                      # 모델 말 대신 우리 경로 탐색 결과로 답함
        self.assertEqual(a["context"]["place"]["coord"], ANAM)
        self.assertNotIn("목록에 없어서", a["parse"]["reply"])

    def test_unsure_place_with_other_conditions_asks_then_routes(self):
        from jibeuro.contracts import ParseResult
        def parse(text, ctx, ref, history=None):
            return ParseResult(fields={"workplace_id": "doota", "ready_time": "02:00"}, missing=["destination_id"],
                               reply="목록에 없는 곳이에요.", place="고대병원")
        a, b = self.talk(["두타몰 2시 퇴근 고대병원 가요", "네"], parse)
        self.assertIn("고려대학교안암병원", a["parse"]["reply"])
        self.assertIsNone(a["diagnosis"])
        self.assertIsNotNone(b["diagnosis"])                      # '네' 한마디로 경로 안내까지
        self.assertEqual(b["context"]["place"]["name"], "고려대학교안암병원")

    def test_multi_word_place_matches(self):
        self.assertTrue(service._confident_place("고려대학교 정문", "고려대학교 서울캠퍼스 정문"))
        self.assertTrue(service._confident_place("안암역 6번 출구", "안암역 6호선"))
        self.assertFalse(service._confident_place("하이", "하이동대문호스텔"))

    def test_own_words_kept_only_without_route_talk(self):
        from jibeuro.contracts import ParseResult
        good = "안암역 6번 출구로 가시는군요. 근무하시는 건물과 퇴근 시각을 알려 주시면 바로 찾아 드릴게요."
        bad = "안암역은 N26 노선으로 갈 수 있어요. 퇴근 시각과 근무지를 알려 주세요."
        for said, kept in ((good, True), (bad, False)):
            def parse(text, ctx, ref, history=None, said=said):
                return ParseResult(fields={}, missing=["workplace_id", "ready_time", "destination_id"], reply=said, intent="trip", place="안암역 6번 출구")
            (a,) = self.talk(["안암역6번출구까지 가려하는데 어떻게 갈수있어?"], parse)
            self.assertEqual(a["context"]["place"]["coord"], ANAM)
            self.assertEqual(a["parse"]["reply"] == said, kept)   # 경로·노선을 스스로 말하면 쓰지 않음

    def test_app_applications_outside_shuttle_still_listed(self):
        service.reset()
        service.set_clock({"clock": "00:50"})
        try:
            tok = service.login_phone({"phone": "01077776666", "pin": "1234", "name": "신청자"})["token"]
            a = service.apply({"workplace_id": "pyeonghwa", "destination_id": "euljiro", "ready_time": "01:30", "option": "bus_only"},
                              tok, require_login=True)["application"]
            d = service.dashboard("normal")
            listed = d["applications"] + d["other_applications"]
            self.assertIn(a["id"], [x["id"] for x in listed])        # 버스로 충분한 신청도 신청 현황에 보임
            self.assertEqual(d["summary"]["worker_all"], 1)
        finally:
            service.set_clock({"clock": None})
            service.reset()

    def test_no_does_not_accept(self):
        from jibeuro.contracts import ParseResult
        def parse(text, ctx, ref, history=None):
            if "고대병원" in text:
                return ParseResult(fields={}, missing=["workplace_id", "ready_time", "destination_id"], reply="", intent="trip", place="고대병원")
            return ParseResult(fields={}, missing=["workplace_id", "ready_time", "destination_id"], reply="가실 곳을 다시 말씀해 주세요.", intent="unknown")
        a, b = self.talk(["고대병원 가려고요", "아니요 거기 말고요"], parse)
        self.assertNotIn("place", b["context"])
        self.assertNotIn("place_ask", b["context"])


if __name__ == "__main__":
    unittest.main()
