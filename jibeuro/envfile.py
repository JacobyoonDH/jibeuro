"""프로젝트 폴더의 .env 를 읽어 환경변수로 넣습니다(이미 설정된 값은 그대로 둠). 설치 없이 동작.
.env 는 .gitignore 에 있어 저장소에 올라가지 않습니다. 형식 예: .env.example"""
import os

from .reference import ROOT


def load(path=None):
    path = path or os.path.join(ROOT, ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip().removeprefix("export ").strip(), v.strip().strip('"').strip("'")
            if k and v and not os.environ.get(k):
                os.environ[k] = v
