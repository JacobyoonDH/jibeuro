"""실서버 자체 QA: 바로 체험 → 임의 신청 → 콘솔에 보이는지 → 취소, AI 귀가비서 여러 턴 대화.
GitHub Actions(collect.yml dataset=live_qa)에서 실행. 만든 신청은 끝에 취소함."""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "https://jibeuro-api.onrender.com").rstrip("/")
SID = "qa-" + str(int(time.time()))
fails = []


def call(path, body=None, token=None, admin=False, timeout=120):
    h = {"Content-Type": "application/json"}
    if token:
        h["X-User-Token"] = token
    if admin:
        h["X-Console-Session"] = SID
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(), headers=h,
                                 method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def timing():
    """첫 화면에 필요한 요청이 얼마나 걸리는지(초). 판정 없이 기록만."""
    import threading
    def one(path, admin=False):
        t = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(BASE + path, headers={"X-Console-Session": SID} if admin else {}), timeout=120) as r:
                n = len(r.read())
            return round(time.time() - t, 2), n
        except Exception as e:  # noqa
            return round(time.time() - t, 2), type(e).__name__
    print("== 응답 시간(초, 바이트)")
    for path in ("/api/meta", "/", "/worker/worker.js", "/worker/worker.css", "/vendor/leaflet/leaflet.js", "/worker/media/night-river.jpg", "/api/meta", "/api/meta"):
        print("TIME", path, *one(path))
    # 콘솔 편성 계산이 도는 동안 근로자 앱 첫 요청이 얼마나 밀리는지
    th = threading.Thread(target=lambda: print("TIME dashboard", *one("/api/admin/dashboard?level=normal", True)))
    th.start(); time.sleep(1.5)
    for i in range(4):
        print("TIME meta(편성 계산 중)", *one("/api/meta")); time.sleep(1)
    th.join()
    print("TIME meta(계산 뒤)", *one("/api/meta"))


def load_test(n=40):
    """여러 명이 한꺼번에 열 때: n명이 동시에 첫 화면 파일·설정을 받고, 그중 일부는 체험 계정으로 귀가편을 찾음.
    그동안 콘솔 편성 계산도 한 번 돌림. 판정 없이 시간만 기록."""
    import threading
    rows, lock = [], threading.Lock()

    def req(kind, path, body=None, token=None, admin=False):
        t = time.time()
        try:
            s, r = call(path, body, token=token, admin=admin) if (body is not None or path.startswith("/api/")) else page(path)
        except Exception as e:  # noqa: 시간 초과·연결 끊김도 실패로 기록
            s, r = type(e).__name__, None
        with lock:
            rows.append((kind, round(time.time() - t, 2), s))
        return r

    def visitor(i):
        t = time.time()
        req("첫 화면", "/worker/"); req("설정", "/api/meta"); req("화면 스크립트", "/worker/worker.js")
        with lock:
            rows.append(("첫 화면이 뜨기까지(세 요청 합)", round(time.time() - t, 2), 200))
        if i % 4 == 0:
            g = req("체험 계정", "/api/auth/guest", {}) or {}
            req("귀가편 찾기", "/api/diagnose", {"workplace_id": "doota", "destination_id": "wangsimni", "ready_time": "01:30",
                                              "place": {"name": "면목역", "coord": [37.5886, 127.0876]}}, token=g.get("token"))

    print("== 동시 접속 %d명" % n)
    ths = [threading.Thread(target=visitor, args=(i,)) for i in range(n)]
    ths.append(threading.Thread(target=lambda: req("콘솔 편성 계산", "/api/admin/dashboard?level=normal", admin=True)))
    t0 = time.time()
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    print("LOAD 전체 %.1f초" % (time.time() - t0))
    for kind in dict.fromkeys(k for k, _, _ in rows):
        v = sorted(x for k, x, _ in rows if k == kind)
        bad = sum(1 for k, _, s in rows if k == kind and not (isinstance(s, int) and s < 400))
        if bad:
            from collections import Counter
            print("LOAD   실패 종류", dict(Counter(str(s) for k, _, s in rows if k == kind and not (isinstance(s, int) and s < 400))))
        print("LOAD %s: %d건, 중간 %.2f초, 느린 쪽(90%%) %.2f초, 가장 느림 %.2f초, 실패 %d건" % (kind, len(v), v[len(v) // 2], v[int(len(v) * .9) - 1 if len(v) > 1 else 0], v[-1], bad))


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(info)[:300] if info else ""), flush=True)
    if not ok:
        fails.append(name)


def page(path):
    try:   # 브라우저처럼 압축을 받는다고 알림(서버가 압축해 둔 화면 파일을 그대로 주는 길)
        with urllib.request.urlopen(urllib.request.Request(BASE + path, headers={"Accept-Encoding": "gzip"}), timeout=90) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                import gzip
                raw = gzip.decompress(raw)
            return r.status, raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


try:
    timing()
except Exception as e:  # noqa
    print("TIME 측정 실패", e)
if os.environ.get("GITHUB_REF_NAME", "main") != "main":   # 브랜치에서 돌릴 때만(평소 점검에는 넣지 않음)
    try:
        load_test(40)
        time.sleep(5)
        load_test(100)
    except Exception as e:  # noqa
        print("LOAD 측정 실패", e)
    sys.exit(0)

print("== 화면 파일")
for p in ("/", "/worker/", "/console/", "/driver/", "/intro/", "/intro/data.html", "/worker/share.html", "/worker/sw.js", "/worker/manifest.json"):
    s, t = page(p)
    check("page " + p, s == 200 and len(t) > 100, s)

print("== 바로 체험 → 신청 → 콘솔")
s, m = call("/api/meta")
check("meta", s == 200 and m.get("open_demo") is True, {k: m.get(k) for k in ("open_demo", "clock")})
cases = [
    ("셔틀 필요(두타→왕십리 02:00)", {"workplace_id": "doota", "destination_id": "wangsimni", "ready_time": "02:00", "option": "shuttle_direct"}),
    ("버스로 충분할 수 있음(평화시장→을지로 01:30)", {"workplace_id": "pyeonghwa", "destination_id": "euljiro", "ready_time": "01:30", "option": "bus"}),
    ("장소 지정(밀리오레→면목역 01:30)", {"workplace_id": "migliore", "destination_id": "sinseol", "ready_time": "01:30", "option": "shuttle_direct",
                                  "place": {"name": "면목역", "coord": [37.588579, 127.087503]}}),
]
made = []
for name, body in cases:
    s, g = call("/api/auth/guest", {})
    check("guest " + name, s == 200 and g.get("token"), s)
    tok = g.get("token")
    s, d = call("/api/diagnose", body)
    check("diagnose " + name, s == 200 and d.get("options"), (s, d.get("message"), [o.get("id") for o in d.get("options", [])]))
    opts = [o.get("id") for o in d.get("options", [])]
    if body["option"] not in opts and opts:
        body["option"] = opts[0]
    s, a = call("/api/applications", body, token=tok)
    aid = (a.get("application") or {}).get("id")
    check("apply " + name, s == 200 and aid, (s, a.get("detail") or aid, a.get("run")))
    if aid:
        made.append((name, aid, tok))
        s, st = call("/api/applications/" + aid, token=tok)
        check("status " + name, s == 200, (s, st.get("status"), st.get("state")))
        s, mine = call("/api/me/applications", token=tok)
        ids = json.dumps(mine, ensure_ascii=False)
        check("내 신청 내역 " + name, s == 200 and aid in ids, s)
        s, dup = call("/api/applications", body, token=tok)
        check("하룻밤 1건 제한 " + name, s >= 400, (s, dup.get("detail")))

s, dash = call("/api/admin/dashboard?level=normal", admin=True, timeout=180)
if s == 423:
    print("콘솔을 다른 사람이 쓰는 중 → 200초 기다렸다가 다시 시도", dash)
    time.sleep(200)
    s, dash = call("/api/admin/dashboard?level=normal", admin=True, timeout=180)
check("dashboard", s == 200, s)
if s == 200:
    listed = {a["id"]: a for a in dash.get("applications", [])}
    other = {a["id"]: a for a in dash.get("other_applications", [])}
    print("summary:", json.dumps(dash.get("summary"), ensure_ascii=False)[:400])
    for name, aid, _ in made:
        where = "편성 대상" if aid in listed else "버스·걷기 안내" if aid in other else None
        check("콘솔 신청 현황에 표시 " + name, where is not None, (aid, where))
    s2, ton = call("/api/admin/tonight", admin=True)
    check("tonight", s2 == 200, s2)
    s2, pub = call("/api/admin/published", admin=True)
    check("published", s2 == 200, (s2, bool(pub.get("published"))))
    s2, dm = call("/api/admin/demand_model", admin=True)
    check("demand_model", s2 == 200, s2)
    s2, x = call("/api/admin/clock", {"clock": "01:00"}, admin=True)
    check("운영 시각 변경은 비밀번호 필요", s2 == 401, s2)
    s2, x = call("/api/admin/reset", {}, admin=True)
    check("초기화는 내 콘솔만 되돌림", s2 == 200 and x.get("sandbox") is True, (s2, x))
    s2, x = call("/api/admin/backup", admin=True)
    check("백업은 비밀번호 필요", s2 == 401, s2)

print("== 12-17 추가 기능")
s, t = page("/worker/")
check("근로자 앱 자산", "worker.js?v=" in t, s)
s, js = page("/worker/worker.js")
check("계산 중 안내·뒤로 가기 코드 배포됨", "calcWait" in js and "popstate" in js, s)
check("QR 승차권·확정 알림 배너 코드 배포됨", "qrSvg" in js and "rideBanner" in js, s)
s, t = page("/driver/")
check("기사 화면 QR 스캔 버튼", 'id="scan-b"' in t, s)
s, t = page("/vendor/jsqr/jsQR.js")
check("QR 판독 라이브러리", s == 200 and "jsQR" in t, s)
rules = (m.get("policy") or {}).get("cancel_rules") or []
check("취소 규칙 0·30·50·100%", [r.get("fee_pct") for r in rules] == [0, 30, 50, 100] and [r.get("min_before") for r in rules] == [60, 20, 10, None],
      [(r.get("min_before"), r.get("fee_pct")) for r in rules])
s, d = call("/api/diagnose", {"workplace_id": "doota", "destination_id": "sinseol", "ready_time": "01:00"})
check("두타몰 01:00 셔틀 없는 이유 안내", s == 200 and "01:03" in ((d.get("no_shuttle") or {}).get("message") or ""), (s, d.get("no_shuttle")))
far = {"workplace_id": "doota", "destination_id": "wangsimni", "ready_time": "01:30", "place": {"name": "수원역", "coord": [37.2656, 127.0001]}}
s, d = call("/api/diagnose", far)
check("수원역은 셔틀 운행 범위 밖", s == 200 and "18km" in ((d.get("far_shuttle") or {}).get("message") or "")
      and not any(str(o.get("id")).startswith("shuttle") and o.get("available") for o in d.get("options", [])), (s, d.get("headline"), d.get("far_shuttle")))
s, g = call("/api/auth/guest", {})
s, a = call("/api/applications", {**far, "option": "shuttle_direct"}, token=g.get("token"))
check("수원역 셔틀 신청 거절", s >= 400 and not a.get("application"), (s, a.get("detail")))
near = {"workplace_id": "doota", "destination_id": "sinseol", "ready_time": "01:30", "place": {"name": "도봉산역", "coord": [37.6896, 127.0461]}}
s, d = call("/api/diagnose", near)
check("도봉산역(14km)은 셔틀 가능", s == 200 and not d.get("far_shuttle") and any(o.get("id") == "shuttle_direct" and o.get("available") for o in d.get("options", [])), s)
s, pub = call("/api/admin/published", admin=True)
check("확정 뒤 새 신청 항목", s == 200 and isinstance(pub.get("new_since_publish"), list), (s, pub.get("new_since_publish")))
if dash and dash.get("plans"):
    trips = dash["plans"][0].get("trips") or []
    check("회차별 1인 평균 요금", bool(trips) and all(t.get("fare_avg", 0) > 0 for t in trips), [t.get("fare_avg") for t in trips])
    check("회차별 실제·예측 인원", bool(trips) and all("real_riders" in t and "forecast_riders" in t for t in trips), trips[:1])
s, df = call("/api/admin/dashboard?level=normal&basis=forecast", admin=True)
check("예측만 기준", s == 200 and df.get("summary", {}).get("basis") == "forecast" and df["summary"].get("worker") == 0, (s, (df.get("summary") or {}).get("basis")))
s, dr = call("/api/admin/dashboard?level=normal&basis=real", admin=True)
check("실제 신청만 기준", s == 200 and dr.get("summary", {}).get("basis") == "real" and dr["summary"].get("synthetic") == 0
      and all(t.get("forecast_riders") == 0 for p in dr.get("plans", []) for t in p.get("trips", [])), (s, (dr.get("summary") or {}).get("total")))
s, t = page("/console/")
check("콘솔 편성 기준 버튼", 'id="basis"' in t and "console.js?v=" in t, s)

print("== 심야버스 경로선을 실제 노선 모양으로 그리는지")
for nm, c in (("서울역", [37.5547, 126.9707]), ("신촌역", [37.5552, 126.9369]), ("사당역", [37.4766, 126.9816]), ("강남역", [37.4979, 127.0276]),
              ("면목역", [37.5886, 127.0876]), ("수유역", [37.6380, 127.0257]), ("영등포역", [37.5156, 126.9075]), ("잠실역", [37.5133, 127.1001])):
    s, d = call("/api/diagnose", {"workplace_id": "doota", "destination_id": "wangsimni", "ready_time": "01:30", "place": {"name": nm, "coord": c}})
    legs = [l for o in d.get("options", []) for l in (o.get("legs") or []) if l.get("kind") == "bus" and l.get("path")]
    check("노선 모양 경로선 " + nm, s == 200 and bool(legs) and all(l.get("_road") and len(l["path"]) >= 20 for l in legs),
          [(l.get("route"), len(l["path"]), l.get("_road")) for l in legs])

print("== 취소(정리)")
for name, aid, tok in made:
    s, q = call("/api/applications/" + aid + "/cancel_quote", token=tok)
    if q.get("status") == "waiting":
        check("확정 전 취소는 무료 " + name, q.get("pct") == 0 and q.get("tier_idx") == "pre", (q.get("status"), q.get("pct"), q.get("tier_idx")))
    s2, c = call("/api/applications/" + aid + "/cancel", {}, token=tok)
    check("cancel " + name, s2 == 200, (s2, q.get("fee"), c.get("detail") or c.get("status")))

print("== 첫 화면에서 고르기 · 접속자마다 따로 쓰는 콘솔")
s, t = page("/")
check("첫 화면에 귀가 신청 앱·운영 콘솔 고르기", s == 200 and 'href="/worker/"' in t and 'href="/console/"' in t, s)
if m.get("open_demo"):
    def other(path, body=None, sid="qa-other-" + SID[-6:]):
        req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Console-Session": sid, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, {}
    s, p0 = call("/api/admin/published", admin=True)
    check("콘솔은 접속자마다 따로", s == 200 and (p0.get("mode") or {}).get("sandbox") is True, (s, p0.get("mode")))
    s, o0 = other("/api/admin/published")
    check("두 번째 접속자도 기다림 없이 입장", s == 200, s)
    if dash and dash.get("plans") and not p0.get("published"):
        s, r = call("/api/admin/publish", {"level": "normal", "plan_id": dash["plans"][0]["plan_id"]}, admin=True)
        check("내 콘솔에서 운행 확정(알림 없음)", s == 200 and r.get("sandbox") is True and not r.get("pushed"), (s, r.get("sandbox"), r.get("pushed")))
        s, p1 = call("/api/admin/published", admin=True)
        s2, o1 = other("/api/admin/published")
        check("내 확정은 내 콘솔에만", bool(p1.get("published")) and (o1.get("published") or {}).get("published_at") == (o0.get("published") or {}).get("published_at"),
              (bool(p1.get("published")), bool(o1.get("published"))))
        s, x = call("/api/admin/reset", {}, admin=True)
        s, p2 = call("/api/admin/published", admin=True)
        check("처음으로 되돌리기", x.get("sandbox") is True and not p2.get("published"), (x, bool(p2.get("published"))))

print("== AI 귀가비서 여러 턴")


def talk(title, turns):
    ctx, hist, last = {}, [], None
    print("--", title)
    for t in turns:
        s, r = call("/api/assistant", {"text": t, "context": ctx, "history": hist[-8:]})
        if s != 200:
            check(title + " 응답", False, (s, r))
            return None
        p = r["parse"]
        ctx = r["context"]
        hist += [{"role": "user", "text": t}, {"role": "assistant", "text": p.get("reply") or ""}]
        print("   나:", t)
        print("   비서:", (p.get("reply") or "")[:260].replace("\n", " "), "| intent=", p.get("intent"), "| missing=", p.get("missing"),
              "| place=", (ctx.get("place") or {}).get("name"), "| ask=", (ctx.get("place_ask") or {}).get("name"), "| diag=", bool(r.get("diagnosis")), flush=True)
        last = r
    return last


r = talk("역 출구를 턴 나눠 말하기", ["안암역 6번출구로 가려고요", "두타몰이요", "2시에 끝나요"])
check("턴 나눠 말해도 경로까지", bool(r and r.get("diagnosis")) and (r["context"].get("place") or {}).get("name", "").startswith("안암"))
r = talk("한 번에 말하기", ["밀리오레에서 1시 반에 끝나고 면목역으로 가요"])
check("한 번에 말하면 바로 경로", bool(r and r.get("diagnosis")))
r = talk("확인 되묻기에 네", ["평화시장에서 1시 40분 퇴근, 건대 쪽으로 가요", "네 맞아요"])
check("되묻기 뒤 진행", bool(r and (r.get("diagnosis") or r["context"].get("place") or r["context"].get("destination_id"))))
r = talk("요금·시간 문의", ["요금은 얼마예요?", "몇 시까지 신청할 수 있어요?", "취소하면 수수료 있어요?"])
check("문의 답변", bool(r and r["parse"].get("reply")) and r["parse"].get("intent") == "question")
r = talk("버스로 충분한 곳", ["두타몰에서 1시 반 퇴근이고 성수역 가요"])
check("성수역 경로", bool(r and r.get("diagnosis")))
r = talk("이용 시간 밖", ["밀리오레에서 밤 10시에 끝나고 왕십리역 가요"])
check("이용 시간 밖 답변", bool(r and r["parse"].get("reply")))
r = talk("범위 밖 요청", ["오늘 저녁 메뉴 추천해줘"])
check("범위 밖은 거절", bool(r) and not r.get("diagnosis"))
r = talk("목적지 바꾸기", ["두타몰에서 2시 퇴근 왕십리역 가요", "아 아니다 청량리역으로 갈게요"])
check("목적지 바꾸면 새 경로", bool(r and r.get("diagnosis")) and "왕십리" not in ((r["context"].get("place") or {}).get("name") or ""))
r = talk("말로 신청", ["동대문종합시장에서 1시 50분에 끝나고 회기역 가요", "그걸로 신청해줘"])
check("말로 신청은 apply 의도", bool(r) and r["parse"].get("intent") == "apply", r and r["parse"].get("intent"))

print("\n결과: 실패 %d건" % len(fails), fails)
