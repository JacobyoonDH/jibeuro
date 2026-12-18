"""두타 앞 출발 셔틀 선이 옆 골목을 지그재그로 빠져나가던 문제(카카오 길찾기 출발점 붙임) 회귀 시험."""
from jibeuro import lastmile
from jibeuro.reference import load_reference

# 실서버 진단(두타몰 → 신촌 독수리다방)에서 받은 셔틀 선의 앞부분
KAKAO_HEAD = [[37.567915, 127.009045], [37.567839, 127.008537], [37.567585, 127.008337], [37.567549, 127.008382],
              [37.567441, 127.008293], [37.567395, 127.00826], [37.567241, 127.008137], [37.567347, 127.007921],
              [37.567166, 127.00781], [37.566918, 127.008323], [37.566547, 127.008067], [37.566217, 127.007449],
              [37.566108, 127.007281], [37.566202, 127.00677], [37.566349, 127.005953], [37.566461, 127.005363]]


def test_doota_head_follows_main_road():
    pk = next(p for p in load_reference()["pickup_points"] if p["id"] == "doota_front")
    out = lastmile.apply_lead_in(KAKAO_HEAD)
    lead = pk["depart_path"]
    assert out[:len(lead)] == lead
    assert out[len(lead):] == KAKAO_HEAD[KAKAO_HEAD.index([37.566108, 127.007281]):]
    # 골목 점(서쪽으로 60m 들어간 곳)은 남지 않음
    assert [37.567347, 127.007921] not in out


def test_other_directions_untouched():
    north = [[37.567915, 127.009045], [37.5685, 127.0097], [37.5695, 127.0098], [37.5705, 127.0099]]
    assert lastmile.apply_lead_in(north) == north
    elsewhere = [[37.5712, 127.0057], [37.5700, 127.0050], [37.5690, 127.0040]]
    assert lastmile.apply_lead_in(elsewhere) == elsewhere
