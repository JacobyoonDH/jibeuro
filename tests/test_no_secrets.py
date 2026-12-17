"""저장소에 인증키가 들어가지 않았는지 검사 (git 이 추적하는 파일만)."""
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),                                  # Anthropic
    re.compile(r"(?:SEOUL_API_KEY|DATA_GO_KR_KEY|KAKAO_JS_KEY|ANTHROPIC_API_KEY|JIBEURO_ADMIN_PASSWORD)[ \t]*=[ \t]*['\"]?[A-Za-z0-9%+/=_-]{8,}"),
    re.compile(r"openapi\.seoul\.go\.kr:8088/(?!\{|\*|sample|SAMPLE|KEY|key)[0-9a-fA-F]{20,}"),  # 서울 API 키가 URL 경로에
    re.compile(r"serviceKey=(?!\{|\*|YOUR|your)[A-Za-z0-9%+/=]{30,}"),          # 공공데이터포털 키
]
SKIP_EXT = (".png", ".jpg", ".ico", ".xlsx", ".pdf", ".woff", ".woff2")


class NoSecretsTest(unittest.TestCase):
    def test_no_keys_in_tracked_files(self):
        try:
            files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        except Exception:
            self.skipTest("git 저장소가 아님")
        hits = []
        for rel in files:
            if rel.endswith(SKIP_EXT) or rel.startswith("data/raw/"):
                continue
            try:
                text = open(os.path.join(ROOT, rel), encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            for p in PATTERNS:
                m = p.search(text)
                if m:
                    hits.append(f"{rel}: {m.group(0)[:24]}…")
        self.assertEqual(hits, [], "인증키로 보이는 문자열이 있어요. 지우고 키를 재발급하세요:\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
