"""영문 자판 상태로 친 한글을 되돌려 읽는지."""
import unittest

from jibeuro import hangul_keys, service


class ConvertTest(unittest.TestCase):
    def test_typed_korean_is_converted(self):
        for typed, want in [("wlqrkffo", "집갈래"), ("ansfodur 3qjscnfrn", "문래역 3번출구"),
                            ("dhkdtlqfl", "왕십리"), ("xortl dyrma", "택시 요금"),
                            ("anfdmf ajrdjTek", "물을 먹었다"), ("rkqt djfakdi", "값 얼마야"),
                            ("en타몰 2tl xhlrms dksdkadur", "두타몰 2시 퇴근 안암역")]:
            self.assertEqual(hangul_keys.fix(typed), (want, True), typed)

    def test_real_english_is_kept(self):
        for t in ["taxi to DDP", "go home", "hello", "hi", "go to the station", "thank you", "how much",
                  "what time", "bus stop", "doota", "apM", "CU", "N16 버스", "ok go", "sinchon", "", "두타몰 2시"]:
            self.assertEqual(hangul_keys.fix(t), (t, False), t)

    def test_compound_vowel_and_final(self):
        self.assertEqual(hangul_keys.convert("dhkd"), "왕")
        self.assertEqual(hangul_keys.convert("rkqt"), "값")
        self.assertEqual(hangul_keys.convert("rkqtdl"), "값이")
        self.assertEqual(hangul_keys.convert("dmlwk"), "의자")


class AssistantTest(unittest.TestCase):
    def test_assistant_reads_typed_korean(self):
        a = service.assistant({"text": "dhkdtlqfl", "context": {}})
        b = service.assistant({"text": "왕십리", "context": {}})
        self.assertEqual(a.get("heard"), "왕십리")
        self.assertEqual(a["context"], b["context"])
        self.assertEqual(a["parse"]["fields"], b["parse"]["fields"])
        self.assertNotIn("heard", b)

    def test_english_message_has_no_heard(self):
        self.assertNotIn("heard", service.assistant({"text": "hello", "context": {}}))


if __name__ == "__main__":
    unittest.main()
