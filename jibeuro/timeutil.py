"""시각 계산 도우미.

운행일(service day)은 `service.service_day_start`(기본 06:00)부터 다음 날 같은 시각 전까지입니다.
그보다 이른 시각(예: 00:40, 04:10)은 '운행일 다음 날 새벽'으로 보고 +24h 해서 비교합니다.
 경계는 reference.json 에서 바꿉니다.
"""
DAY_START_MIN = 6 * 60


def set_day_start(hhmm: str):
    global DAY_START_MIN
    h, m = (int(x) for x in hhmm.split(":"))
    DAY_START_MIN = h * 60 + m


def raw_min(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    if not (0 <= h <= 47 and 0 <= m <= 59):
        raise ValueError(f"시각 형식 오류: {hhmm}")
    return h * 60 + m


def to_min(hhmm: str) -> int:
    v = raw_min(hhmm)
    if v < DAY_START_MIN:
        v += 24 * 60
    return v


def from_min(minutes: int) -> str:
    minutes = int(round(minutes))
    return f"{(minutes // 60) % 24:02d}:{minutes % 60:02d}"


def add(hhmm: str, minutes: int) -> str:
    return from_min(to_min(hhmm) + minutes)


def diff(later: str, earlier: str) -> int:
    return to_min(later) - to_min(earlier)


def slot_of(hhmm: str, slot_minutes: int = 30) -> str:
    m = to_min(hhmm)
    return from_min(m - m % slot_minutes)


def in_window(hhmm: str, window) -> bool:
    """window = ["21:00", "05:00"] (운행일 기준, 자정 넘김 가능). None 이면 하루 종일."""
    if not window:
        return True
    return to_min(window[0]) <= to_min(hhmm) <= to_min(window[1])


def grid(window, step: int):
    """운행일 안에서 step 분 간격 시각 목록. window 가 None 이면 하루 전체."""
    start = to_min(window[0]) if window else DAY_START_MIN
    end = to_min(window[1]) if window else DAY_START_MIN + 24 * 60 - step
    start += (-start) % step
    return [from_min(m) for m in range(start, end + 1, step)]
