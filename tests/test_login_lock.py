"""로그인 입력칸 고정 규칙이 지워지지 않았는지 (카카오톡 앱 안 브라우저 입력 글자 문제 재발 방지).
브라우저로 직접 보는 검사는 tests/ui/login_inapp.js (node, playwright)."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class LoginLockTest(unittest.TestCase):
    def test_lock_rules_present(self):
        css = open(os.path.join(ROOT, "web", "worker", "worker.css"), encoding="utf-8").read()
        lock = css[css.index("로그인 입력칸 고정 규칙"):]
        for rule in ("html.inapp body.landing-on .landing { position: relative",
                     "#land-form input:not([type=checkbox]), #chat-text", "-webkit-text-fill-color: #1D1C2B !important",
                     "transition: none !important", "backdrop-filter: none"):
            self.assertIn(rule, lock)

    def test_landing_has_no_effects(self):
        css = open(os.path.join(ROOT, "web", "worker", "worker.css"), encoding="utf-8").read()
        for line in css.splitlines():
            if line.startswith((".landing", ".land-card")) and "{" in line:
                body = line.split("{", 1)[1]
                for bad in ("backdrop-filter: blur", "mix-blend-mode: overlay", "filter: blur"):
                    self.assertNotIn(bad, body, line)


class KakaoExternalTest(unittest.TestCase):
    def test_kakao_opens_external_browser(self):
        js = open(os.path.join(ROOT, "web", "shared", "device.js"), encoding="utf-8").read()
        self.assertIn("kakaotalk://web/openExternal?url=", js)
        self.assertIn("jb_ext", js)   # 같은 탭에서 한 번만 (되풀이 방지)


class BootHidesAppTest(unittest.TestCase):
    def test_lock_does_not_force_visibility(self):
        css = open(os.path.join(ROOT, "web", "worker", "worker.css"), encoding="utf-8").read()
        self.assertNotIn("visibility: visible !important", css)   # 준비 중 숨김을 뚫고 입력칸이 보이던 문제
        self.assertIn("body.booting .phone, body.booting .phone * { visibility: hidden !important; }", css)
