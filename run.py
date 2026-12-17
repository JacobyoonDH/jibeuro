"""집으로(路) 프로토타입 실행: python run.py [--port 8765]

- 포트가 이미 쓰이고 있으면 다음 번호로 자동으로 바꿔서 띄웁니다.
- 띄운 뒤 그 주소에 실제로 이 앱이 응답하는지 스스로 확인합니다.
- 클라우드(Render 등)에서는 환경변수 PORT 를 그대로 씁니다.
"""
import argparse
import json
import os
import socket
import ssl
import sys
import threading
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jibeuro import envfile  # noqa: E402

envfile.load()  # .env 의 키(ANTHROPIC_API_KEY, KAKAO_JS_KEY 등)를 먼저 읽음
from jibeuro import registry  # noqa: E402
from jibeuro.server import APP_ID, serve  # noqa: E402


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def self_check(port, scheme="http") -> bool:
    try:
        ctx = ssl._create_unverified_context() if scheme == "https" else None  # 자기 자신 확인용
        with urllib.request.urlopen(f"{scheme}://127.0.0.1:{port}/api/health", timeout=3, context=ctx) as r:
            return json.load(r).get("app") == APP_ID
    except Exception:
        return False


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8765)))
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--https", action="store_true", help="휴대폰에서 현재 위치(GPS)·음성 입력을 쓰려면 https 로 띄움 (시연용 자체 서명 인증서)")
    a = p.parse_args()
    httpd, port = serve(a.host, a.port, tries=1 if os.environ.get("PORT") else 20)
    scheme = "http"
    if a.https:
        from jibeuro import devcert
        pair = devcert.ensure(lan_ip())
        if pair:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(*pair)
            httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
            scheme = "https"
        else:
            print("[알림] 인증서를 만들지 못해 http 로 띄웁니다. pip install cryptography 후 다시 실행해 주세요.")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    if port != a.port:
        print(f"[알림] {a.port} 포트는 다른 프로그램이 쓰고 있어 {port} 포트로 띄웠습니다.")
    ok = self_check(port, scheme)
    print("집으로(路) 프로토타입 실행 중" + ("" if ok else "  ※ 자기 확인 실패: 아래 주소에 다른 프로그램이 응답할 수 있어요. --port 9123 처럼 다른 번호로 실행해 보세요."))
    print(f"  시작 페이지      : {scheme}://localhost:{port}/")
    print(f"  근로자 모바일 웹 : {scheme}://localhost:{port}/worker/")
    print(f"  운영자 콘솔      : {scheme}://localhost:{port}/console/")
    os.environ.setdefault("JIBEURO_LAN_URL", f"{scheme}://{lan_ip()}:{port}")  # 시작 페이지 QR 용
    print(f"  같은 와이파이 휴대폰: {scheme}://{lan_ip()}:{port}/worker/")
    if scheme == "https":
        print("  ※ 처음 열 때 '안전하지 않음' 경고가 나오면 [고급] → [계속]을 누르세요 (시연용 인증서)")
    else:
        print("  ※ 휴대폰에서 현재 위치(GPS)를 쓰려면 python run.py --https 로 실행하세요")
    print("  연결된 엔진:")
    for k, v in registry.describe().items():
        print(f"    {k:10s} {'[스텁] ' if v['stub'] else '[연결됨] '}{v['impl']}")
    print("종료: Ctrl+C")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        httpd.shutdown()
