"""당일 버스 도착 정보(OA-1091) 연결 확인. 앱이 쓰는 jibeuro/arrival.py 를 실제 키로 불러 보고 요약만 남깁니다(키는 남기지 않음).

  DATA_GO_KR_KEY=... python tools/collect/check_arrival.py   →  data/raw/arrival_check.json
낮에는 올빼미버스가 다니지 않아 도착 예정이 0곳으로 나오므로, 낮에도 다니는 노선 하나(기본 420번)를 같이 불러 값이 들어오는지 봅니다.
"""
import datetime as dt
import json
import os
import sys
import time
from urllib.parse import unquote, urlencode
from urllib.request import urlopen
from xml.etree import ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from jibeuro import arrival  # noqa: E402

LIST_API = "http://ws.bus.go.kr/api/rest/busRouteInfo/getBusRouteList"


def day_route_id(name):
    with urlopen(f"{LIST_API}?{urlencode({'serviceKey': unquote(arrival.key()), 'strSrch': name})}", timeout=10) as r:
        root = ElementTree.fromstring(r.read())
    for it in root.findall(".//itemList"):
        if (it.findtext("busRouteNm") or "").strip() == name:
            return it.findtext("busRouteId")
    return None


def sample(route, n=6):
    """응답 항목 몇 개를 그대로(도착 관련 칸만) 남김: 운행하지 않을 때 값이 어떻게 오는지 보려고."""
    rid = arrival.route_ids().get(route)
    with urlopen(f"{arrival.API}?{urlencode({'serviceKey': unquote(arrival.key()), 'busRouteId': rid})}", timeout=10) as r:
        root = ElementTree.fromstring(r.read())
    keep = ("arsId", "stNm", "arrmsg1", "arrmsg2", "traTime1", "traTime2", "exps1", "kals1", "neus1", "vehId1", "vehId2",
            "isArrive1", "isLast1", "sectOrd1", "staOrd", "mkTm", "firstTm", "lastTm", "term")
    items = root.findall(".//itemList")
    step = max(1, len(items) // n)
    return [{k: (it.findtext(k) or "") for k in keep} for it in items[::step][:n]]


def one(route):
    t0 = time.time()
    with arrival._lock:
        arrival._cache.pop(route, None)
    _, data = arrival.route_arrivals(route)
    if data is None:
        return {"route": route, "ok": False, "error": arrival._stat["last_error"]}
    secs = sorted(s[0] for s in data.values() if s)
    try:
        smp = sample(route)
    except Exception as e:  # noqa
        smp = [{"error": type(e).__name__}]
    return {"route": route, "ok": True, "stops": len(data), "stops_with_bus": len(secs), "sample": smp,
            "nearest_sec": secs[:3], "seconds": round(time.time() - t0, 2)}


def main():
    now = dt.datetime.now(arrival.KST)
    out = {"checked_at": now.strftime("%Y-%m-%d %H:%M KST"), "key_present": bool(arrival.key()), "routes": []}
    if arrival.key():
        for r in ("N62", "N13", "반딧불이01"):
            out["routes"].append(one(r))
        day = sys.argv[1] if len(sys.argv) > 1 else "420"
        try:
            rid = day_route_id(day)
            if rid:
                arrival.route_ids()[day] = rid
                out["routes"].append(dict(one(day), daytime=True))
            else:
                out["routes"].append({"route": day, "ok": False, "error": "노선 번호를 찾지 못함"})
        except Exception as e:  # noqa
            out["routes"].append({"route": day, "ok": False, "error": type(e).__name__})
    path = os.path.join(ROOT, "data", "raw", "arrival_check.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
