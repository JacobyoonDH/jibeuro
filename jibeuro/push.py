"""웹 푸시 알림 (화면을 닫아 둬도 휴대폰에 뜨는 알림).

근로자가 앱에서 '알림 받기'를 켜면 브라우저가 준 구독 정보를 사용자별로 저장하고,
운행 확정·미편성·출발 임박 때 서버가 브라우저 회사의 푸시 서버(FCM·Apple·Mozilla)로 보냅니다.

  서버 키(VAPID): 환경변수 JIBEURO_VAPID_PRIVATE 가 있으면 그 값, 없으면 처음 쓸 때 만들어 저장소(kv 'push')에 둠.
                  무료 서버는 다시 시작하면 저장소가 비므로 키도 새로 만들어지고, 앱은 다음에 열릴 때
                  키가 바뀐 걸 알아채고 다시 구독합니다. 운영 콘솔 '기록 보관'으로 되돌리면 키·구독도 함께 돌아옵니다.
  설치: pywebpush (requirements.txt). 없으면 알림 기능만 꺼지고 나머지는 그대로 동작합니다.
"""
import base64
import json
import os
import threading

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from pywebpush import WebPushException, webpush
    AVAILABLE = True
except Exception:  # noqa: 설치가 안 된 환경(설치 없는 로컬 실행)
    AVAILABLE = False

CONTACT = os.environ.get("JIBEURO_PUSH_CONTACT", "https://jibeuro-api.onrender.com")
MAX_PER_USER = 5      # 한 사람이 쓰는 기기 수
TTL_SEC = 20 * 60     # 못 받은 알림은 20분 지나면 버림(지난 회차 알림이 아침에 오지 않게)


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _new_private() -> str:
    k = ec.generate_private_key(ec.SECP256R1())
    return _b64(k.private_numbers().private_value.to_bytes(32, "big"))


def _public_of(private_b64: str) -> str:
    raw = base64.urlsafe_b64decode(private_b64 + "=" * (-len(private_b64) % 4))
    k = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
    return _b64(k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def box(st: dict) -> dict:
    """저장소 안 푸시 상태. {private, subs: {user_id: [구독]}, sent: {알림 중복 방지 키: 1}}"""
    p = st.get("push")
    if not isinstance(p, dict):
        p = st["push"] = {}
    p.setdefault("subs", {})
    p.setdefault("sent", {})
    return p


def private_key(st: dict) -> str:
    env = os.environ.get("JIBEURO_VAPID_PRIVATE", "").strip()
    if env:
        return env
    p = box(st)
    if not p.get("private"):
        p["private"] = _new_private()
    return p["private"]


def public_key(st: dict) -> str:
    return _public_of(private_key(st))


def valid_subscription(sub) -> bool:
    return (isinstance(sub, dict) and str(sub.get("endpoint", "")).startswith("https://")
            and isinstance(sub.get("keys"), dict) and sub["keys"].get("p256dh") and sub["keys"].get("auth"))


def add(st: dict, user_id: str, sub: dict) -> None:
    subs = box(st)["subs"]
    for uid in list(subs):   # 같은 기기를 다른 계정이 쓰다 바뀐 경우: 옛 주인에게서 뺌
        subs[uid] = [s for s in subs[uid] if s["endpoint"] != sub["endpoint"]]
        if not subs[uid]:
            del subs[uid]
    clean = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]}}
    subs[user_id] = (subs.get(user_id, []) + [clean])[-MAX_PER_USER:]


def remove(st: dict, endpoint: str) -> None:
    subs = box(st)["subs"]
    for uid in list(subs):
        subs[uid] = [s for s in subs[uid] if s["endpoint"] != endpoint]
        if not subs[uid]:
            del subs[uid]


def _send_one(sub, payload, private, on_gone):
    try:
        webpush(subscription_info=sub, data=json.dumps(payload, ensure_ascii=False), vapid_private_key=private,
                vapid_claims={"sub": CONTACT}, ttl=TTL_SEC, timeout=10, headers={"Urgency": "high"})
        return True
    except WebPushException as e:
        code = getattr(getattr(e, "response", None), "status_code", None)
        if code in (404, 410):   # 구독이 끝난 기기(앱 삭제·알림 끔)
            on_gone(sub["endpoint"])
        return False
    except Exception:  # noqa: 푸시 서버 연결 실패는 알림만 못 간 것. 본 기능에는 영향 없게
        return False


def send_many(st: dict, messages: list, on_gone=lambda endpoint: None, wait: bool = False) -> int:
    """messages = [(user_id, {title, body, url, tag})]. 보낼 기기 수를 돌려주고 실제 전송은 뒤에서 함."""
    if not AVAILABLE:
        return 0
    private = private_key(st)
    subs = box(st)["subs"]
    jobs = [(s, payload) for uid, payload in messages for s in subs.get(uid, [])]
    if not jobs:
        return 0

    def run():
        return sum(1 for s, payload in jobs if _send_one(s, payload, private, on_gone))
    if wait:
        return run()
    threading.Thread(target=run, daemon=True).start()
    return len(jobs)
