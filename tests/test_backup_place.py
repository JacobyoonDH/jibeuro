import os
import tempfile
import unittest
from unittest import mock


class BackupRestoreTest(unittest.TestCase):
    def test_round_trip(self):
        from jibeuro import service, store
        with tempfile.TemporaryDirectory() as d, mock.patch.object(store, "DB_PATH", os.path.join(d, "a.db")):
            st = store.empty()
            st["users"] = {"u1": {"name": "가"}}
            st["applications"] = [{"id": "W0001", "created_at": "x"}]
            store.save(st)
            b = service.backup()
            self.assertEqual(b["counts"], {"users": 1, "applications": 1})
            store.save(store.empty())
            self.assertEqual(service.backup()["counts"], {"users": 0, "applications": 0})
            r = service.restore(b)
            self.assertEqual(r["counts"], {"users": 1, "applications": 1})
            with self.assertRaises(ValueError):
                service.restore({"kind": "other"})


class BarePlaceTest(unittest.TestCase):
    def test_bare_station_not_found_asks_again(self):
        from jibeuro import service, routing
        with mock.patch.object(routing, "search_place", return_value=None), \
             mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": ""}):
            from jibeuro import registry
            registry._cache.clear()
            out = service.assistant({"text": "없는역", "context": {}})
            registry._cache.clear()
        self.assertIn("위치를 찾지 못했어요", out["parse"]["reply"])

    def test_bare_station_found_sets_direction(self):
        from jibeuro import service, routing
        with mock.patch.object(routing, "search_place", return_value={"name": "문래역 2호선", "coord": [37.5180, 126.8948]}), \
             mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": ""}):
            from jibeuro import registry
            registry._cache.clear()
            out = service.assistant({"text": "문래역", "context": {}})
            registry._cache.clear()
        self.assertIn("쪽으로 가시는군요", out["parse"]["reply"])
        self.assertTrue(out["context"].get("destination_id"))


class GreetingTest(unittest.TestCase):
    def _ask(self, text, found):
        from jibeuro import service, routing, registry
        with mock.patch.object(routing, "search_place", return_value=found) as sp, \
             mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": ""}):
            registry._cache.clear()
            out = service.assistant({"text": text, "context": {}})
            registry._cache.clear()
        return out, sp

    def test_greeting_is_not_a_place(self):
        out, sp = self._ask("하이", {"name": "하이동대문호스텔", "coord": [37.567, 127.01]})
        self.assertFalse(sp.called)
        self.assertIn("안녕하세요", out["parse"]["reply"])
        self.assertFalse(out["context"].get("destination_id"))

    def test_loose_match_rejected(self):
        from jibeuro.service import _confident_place
        self.assertFalse(_confident_place("하이", "하이동대문호스텔"))
        self.assertTrue(_confident_place("문래역", "문래역 2호선"))
