"""간편 로그인과 이용 기록(노쇼).

두 가지 로그인
  1) 휴대폰 번호 + 숫자 4자리 PIN: 따로 설정 없이 바로 씀(시범·시연). 번호·PIN은 해시만 저장.
     실서비스에서는 문자 인증을 붙이면 됨.
  2) 카카오 로그인: Render 환경변수 KAKAO_REST_KEY 가 있고 JIBEURO_KAKAO_LOGIN=1 일 때만 버튼이 보임.
     카카오 개발자 콘솔에서 카카오 로그인 활성화 + Redirect URI(<주소>/api/auth/kakao/callback) 등록 필요.
     보안 Client Secret 을 켰다면 KAKAO_CLIENT_SECRET 도 넣음. 키는 코드·저장소에 넣지 않음.

상태(st)에 쓰는 키
  users    {user_id: {id, name, kind, phone_mask, pin_salt, pin_hash, created_at, noshows: [{date, app_id}]}}
  sessions {token: {user_id, at}}
"""
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import urllib.parse
import urllib.request

_SALT = os.environ.get("JIBEURO_ID_SALT", "jibeuro-pilot")
_kakao_states = {}   # state → next (한 프로세스 안에서만 쓰는 짧은 값)


def _now_iso():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")


def _phone_digits(phone: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    if not re.fullmatch(r"01\d{8,9}", d):
        raise ValueError("휴대폰 번호를 010으로 시작하는 숫자로 입력해 주세요")
    return d


def _pin_hash(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 60000).hex()


def public(user: dict) -> dict:
    return {k: user.get(k) for k in ("id", "name", "kind", "phone_mask")}


def _new_session(st: dict, user_id: str) -> str:
    tok = secrets.token_urlsafe(24)
    st.setdefault("sessions", {})[tok] = {"user_id": user_id, "at": _now_iso()}
    return tok


def phone_login(st: dict, body: dict):
    """처음이면 가입, 있으면 PIN 확인. 성공하면 (user, token)."""
    d = _phone_digits(body.get("phone"))
    pin = str(body.get("pin") or "")
    if not re.fullmatch(r"\d{4}", pin):
        raise ValueError("PIN은 숫자 4자리예요")
    uid = "p_" + hashlib.sha256((_SALT + d).encode()).hexdigest()[:16]
    users = st.setdefault("users", {})
    u = users.get(uid)
    if u is None:
        name = (body.get("name") or "").strip()[:20]
        if not name:
            raise ValueError("처음이시면 이름(별명)도 입력해 주세요")
        salt = secrets.token_hex(8)
        u = users[uid] = {"id": uid, "name": name, "kind": "phone", "phone_mask": f"{d[:3]}-****-{d[-4:]}",
                          "pin_salt": salt, "pin_hash": _pin_hash(pin, salt), "created_at": _now_iso(), "noshows": []}
    elif not hmac.compare_digest(u["pin_hash"], _pin_hash(pin, u["pin_salt"])):
        raise ValueError("PIN이 맞지 않아요")
    return u, _new_session(st, uid)


def guest_login(st: dict):
    """로그인 없이 바로 써 보기: 번호 없이 임시 계정을 하나 만들어 들어감. 성공하면 (user, token)."""
    users = st.setdefault("users", {})
    n = sum(1 for u in users.values() if u.get("kind") == "guest") + 1
    uid = "g_" + secrets.token_hex(8)
    u = users[uid] = {"id": uid, "name": f"체험 {n}", "kind": "guest", "phone_mask": "", "created_at": _now_iso(), "noshows": []}
    return u, _new_session(st, uid)


def user_of(st: dict, token: str):
    if not token:
        return None
    s = (st.get("sessions") or {}).get(token)
    return (st.get("users") or {}).get(s["user_id"]) if s else None


def logout(st: dict, token: str):
    (st.get("sessions") or {}).pop(token or "", None)


# ---------------------------------------------------------------------------
# 노쇼 제한
# ---------------------------------------------------------------------------
def block_info(user: dict, today: str, rule: dict):
    """최근 window_days 안 노쇼가 limit번 이상이면 마지막 노쇼 뒤 block_days일까지 신청 제한."""
    t = dt.date.fromisoformat(today)
    recent = sorted(dt.date.fromisoformat(x["date"]) for x in user.get("noshows", [])
                    if (t - dt.date.fromisoformat(x["date"])).days < rule["window_days"])
    out = {"noshow_recent": len(recent), "limit": rule["limit"], "blocked_until": None}
    if len(recent) >= rule["limit"]:
        until = recent[-1] + dt.timedelta(days=rule["block_days"])
        if t <= until:
            out["blocked_until"] = until.isoformat()
    return out


# ---------------------------------------------------------------------------
# 카카오 로그인 (REST API, 서버에서 코드 교환)
# ---------------------------------------------------------------------------
def kakao_enabled() -> bool:
    return bool(os.environ.get("KAKAO_REST_KEY")) and os.environ.get("JIBEURO_KAKAO_LOGIN") == "1"


def kakao_authorize_url(redirect_uri: str, nxt: str = "/worker/") -> str:
    state = secrets.token_urlsafe(16)
    _kakao_states[state] = nxt if re.match(r"^/[^/\\]", nxt or "") else "/worker/"
    q = urllib.parse.urlencode({"client_id": os.environ["KAKAO_REST_KEY"], "redirect_uri": redirect_uri,
                                "response_type": "code", "state": state})
    return "https://kauth.kakao.com/oauth/authorize?" + q


def _post_form(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded;charset=utf-8"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read())


def kakao_callback(st: dict, code: str, state: str, redirect_uri: str):
    """코드 → 토큰 → 사용자 정보. 성공하면 (user, token, next)."""
    nxt = _kakao_states.pop(state or "", None)
    if nxt is None:
        raise ValueError("로그인 요청이 만료됐어요. 다시 시도해 주세요")
    data = {"grant_type": "authorization_code", "client_id": os.environ["KAKAO_REST_KEY"],
            "redirect_uri": redirect_uri, "code": code}
    if os.environ.get("KAKAO_CLIENT_SECRET"):
        data["client_secret"] = os.environ["KAKAO_CLIENT_SECRET"]
    tok = _post_form("https://kauth.kakao.com/oauth/token", data)
    req = urllib.request.Request("https://kapi.kakao.com/v2/user/me",
                                 headers={"Authorization": "Bearer " + tok["access_token"]})
    with urllib.request.urlopen(req, timeout=8) as r:
        me = json.loads(r.read())
    uid = "k_" + hashlib.sha256((_SALT + str(me["id"])).encode()).hexdigest()[:16]
    nick = ((me.get("kakao_account") or {}).get("profile") or {}).get("nickname") \
        or (me.get("properties") or {}).get("nickname") or "카카오 사용자"
    users = st.setdefault("users", {})
    u = users.setdefault(uid, {"id": uid, "kind": "kakao", "created_at": _now_iso(), "noshows": []})
    u["name"] = nick[:20]
    return u, _new_session(st, uid), nxt
