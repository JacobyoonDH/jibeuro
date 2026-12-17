"""실제 귀가 지역(구) 분포 — 동대문에서 타더라도 어디로 퇴근하는지.

세 가지 근거를 단계적으로 씁니다 (있는 것 중 가장 좋은 것):
  1) data/derived/ddm_destination_share.csv   ← tools/estimate_destinations.py (동대문 승차 → 하류 정류소 하차 비례 배분, OA-12913 정류소별 하차 + OA-1095 정차 순서)
  2) data/raw/night_route_gu_onoff_2303_12m_avg.csv  ← 동대문 경유 심야노선 11개의 23~03시 '노선 전체' 구별 하차 (근사, 동대문 출발만은 아님)
  3) 신청서의 '집이 있는 지역(구)' (home_area) — 실제 이용자가 늘수록 이 값이 가장 정확
화면: 운영자 콘솔 '귀가 지역 분포', 예측 신청에는 1)·2) 비율로 home_area 를 붙입니다(추정 표시).
"""
import csv
import os
from functools import lru_cache

from .reference import ROOT

DERIVED = os.path.join(ROOT, "data", "derived", "ddm_destination_share.csv")
ROUTE_GU = os.path.join(ROOT, "data", "raw", "night_route_gu_onoff_2303_12m_avg.csv")

SEOUL_GU = ["종로", "중구", "용산", "성동", "광진", "동대문", "중랑", "성북", "강북", "도봉", "노원", "은평", "서대문", "마포",
            "양천", "강서", "구로", "금천", "영등포", "동작", "관악", "서초", "강남", "송파", "강동"]
# 자치구 대략 중심(구청 부근). 예측 신청에 '집 근처' 좌표를 줄 때만 씀
GU_CENTER = {"종로": (37.5735, 126.9790), "중구": (37.5641, 126.9979), "용산": (37.5326, 126.9905), "성동": (37.5634, 127.0370),
             "광진": (37.5385, 127.0823), "동대문": (37.5744, 127.0396), "중랑": (37.6066, 127.0927), "성북": (37.5894, 127.0167),
             "강북": (37.6397, 127.0256), "도봉": (37.6688, 127.0471), "노원": (37.6542, 127.0568), "은평": (37.6027, 126.9291),
             "서대문": (37.5791, 126.9368), "마포": (37.5663, 126.9019), "양천": (37.5170, 126.8664), "강서": (37.5509, 126.8495),
             "구로": (37.4954, 126.8874), "금천": (37.4569, 126.8955), "영등포": (37.5264, 126.8962), "동작": (37.5124, 126.9393),
             "관악": (37.4784, 126.9516), "서초": (37.4837, 127.0324), "강남": (37.5172, 127.0473), "송파": (37.5145, 127.1059),
             "강동": (37.5301, 127.1238)}


def synthetic_place(gu, key):
    """예측 신청의 가상 목적지: 그 구 중심에서 1.2km 안쪽 임의 지점(신청 id 로 고정). 구를 모르면 None."""
    import hashlib
    import math
    c = GU_CENTER.get((gu or "").replace("구", "") if gu != "중구" else "중구") or GU_CENTER.get(gu or "")
    if not c:
        return None
    h = hashlib.sha1(str(key).encode()).digest()
    ang, r = h[0] / 255 * 2 * math.pi, (h[1] / 255) ** 0.5 * 1200
    lat = c[0] + r * math.sin(ang) / 111_000
    lng = c[1] + r * math.cos(ang) / (111_000 * math.cos(math.radians(c[0])))
    return {"name": f"{gu if gu.endswith('구') else gu + '구'} 집 근처", "coord": [round(lat, 6), round(lng, 6)]}


# ARS 앞 두 자리 = 자치구 (서울 버스 정류소 번호 체계)
ARS_GU = {f"{i + 1:02d}": g for i, g in enumerate(SEOUL_GU)}


@lru_cache(maxsize=1)
def estimate() -> dict:
    """{"label": 근거 설명, "method": "downstream"|"route_total"|"none", "shares": [{"gu", "share"}...]} (share 합 1)"""
    if os.path.exists(DERIVED):
        with open(DERIVED, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        tot = sum(float(r["share"]) for r in rows) or 1
        return {"method": "downstream", "label": "동대문 승차 → 하류 정류소 하차 비례 추정 (OA-12913·OA-1095)",
                "shares": sorted(({"gu": r["gu"], "share": float(r["share"]) / tot} for r in rows), key=lambda x: -x["share"])}
    if os.path.exists(ROUTE_GU):
        with open(ROUTE_GU, encoding="utf-8-sig") as f:
            rows = [r for r in csv.DictReader(f) if r["gu"] != "기타"]
        tot = sum(float(r["off2303"]) for r in rows) or 1
        return {"method": "route_total", "label": "동대문 경유 심야버스 11개 노선 전체의 23~03시 구별 하차 (근사, 동대문 출발 OD 아님)",
                "shares": sorted(({"gu": r["gu"], "share": float(r["off2303"]) / tot} for r in rows), key=lambda x: -x["share"])}
    return {"method": "none", "label": "근거 자료 없음", "shares": []}


def weights() -> dict:
    return {x["gu"]: x["share"] for x in estimate()["shares"]}
