"""집으로(路) 알고리즘 연결 계약(입력/출력 스키마와 엔진 인터페이스).

이 파일이 화면(웹)과 알고리즘 사이의 유일한 약속입니다.
- 화면과 API 서버는 아래 dataclass 모양의 JSON만 주고받습니다.
- 알고리즘 담당자는 아래 Protocol 중 하나를 구현한 클래스를 만들고
  engines.json 또는 환경변수로 등록하면 됩니다(registry.py 참고).
- 필드를 추가하는 것은 자유지만, 기존 필드의 이름·의미·단위는 바꾸지 마세요.

공통 규칙
- 시각은 "HH:MM" 문자열(24시간제). 대상 퇴근 시각 범위는 service.service_hours(기본 01:00~03:30, 운영자 설정).
  운행일은 service.service_day_start(기본 06:00)부터라 00:40 은 운행일 다음 날 새벽입니다.
  비교·계산은 timeutil.to_min()/from_min() 을 쓰세요(경계보다 이른 시각은 +24h 로 취급).
- 금액은 원(int), 시간 길이는 분(int).
- id 는 reference.json 의 id 를 그대로 씁니다.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional, Protocol, runtime_checkable


def to_dict(obj: Any) -> Any:
    """dataclass(또는 그 리스트)를 JSON 직렬화 가능한 dict 로 바꿉니다."""
    if isinstance(obj, list):
        return [to_dict(o) for o in obj]
    if hasattr(obj, "__dataclass_fields__"):
        return asdict(obj)
    return obj


# ---------------------------------------------------------------------------
# 1. 근로자 신청
# ---------------------------------------------------------------------------
@dataclass
class TripQuery:
    """근로자의 귀가 조건 (화면 1-1, 1-2 에서 만들어짐)."""
    workplace_id: str            # reference.workplaces[].id
    ready_time: str              # 퇴근 예정 시각 "HH:MM"
    destination_id: str          # reference.destinations[].id
    max_wait_min: int = 20       # 승차 지점에서 기다릴 수 있는 최대 시간


@dataclass
class Application:
    """합승 셔틀 신청 1건. 운영자 편성의 입력 단위."""
    id: str
    workplace_id: str
    ready_time: str
    destination_id: str
    max_wait_min: int = 20
    source: str = "worker"       # "worker"(실제 앱 신청) | "synthetic"(가상) | "forecast"(예측 기반)
    via: str = "form"            # "form" | "assistant"
    created_at: str = ""
    preferred_option: str = "shuttle_transfer"
    origin: Optional[dict] = None     # 실제 출발 장소 {name, coord} (검색·지도·현재 위치, 없으면 근무지)
    place: Optional[dict] = None      # 실제 가려는 곳 {name, coord} (없으면 방향 대표 정류장)
    home_area: Optional[str] = None   # 집이 있는 지역(서울 자치구 이름 또는 "서울 외"). 하차 지점과 별개로 실제 귀가 지역 파악용
    user_id: Optional[str] = None     # 로그인한 근로자(노쇼 기록 단위)
    service_date: Optional[str] = None
    run: Optional[str] = None         # 탈 회차의 공지 출발 시각
    apply_deadline: Optional[str] = None
    fare_est: Optional[int] = None    # 신청 때 안내한 예상 본인 부담
    drop_est: Optional[str] = None    # 신청 때 안내한 예상 하차 정류소
    ride_path: Optional[list] = None  # 신청 때 안내한 셔틀 예상 운행 동선 [[위도, 경도], ...]
    noshow: bool = False
    auto: bool = False                # 정기 신청으로 자동 접수
    priority: int = 0                 # 최근 연달아 미편성된 횟수(다음 편성에서 먼저 태움)


# ---------------------------------------------------------------------------
# 2. AI 귀가비서 (자연어 → 조건)
# ---------------------------------------------------------------------------
@dataclass
class ParseResult:
    fields: dict                 # TripQuery 필드 중 알아낸 것만. 예) {"ready_time": "00:40", "destination_id": "wangsimni"}
    missing: list                # 아직 모르는 필수 필드 이름
    reply: str                   # 비서가 사용자에게 할 말
    intent: str = "trip"         # "trip"(조건 입력) | "apply"(신청 확정) | "alternatives"(다른 방법) | "question"(이용 문의) | "unknown"
    place: str = ""              # 목적지 목록에 없는 장소 이름(예: "문래역"). 앱이 지도 검색으로 찾아 방향을 정함


# ---------------------------------------------------------------------------
# 3. 귀가 경로 진단 (화면 2)
# ---------------------------------------------------------------------------
@dataclass
class Leg:
    kind: str                    # "walk" | "shuttle" | "wait" | "bus" | "drive"
    label: str                   # 예) "합승 셔틀 00:50"
    detail: str                  # 예) "청계6가 → DDP 환승 정류장"
    start: str                   # "HH:MM"
    end: str                     # "HH:MM"
    minutes: int
    route: Optional[str] = None  # 심야버스 노선 번호 등
    path: list = field(default_factory=list)   # 지도용 [[lat, lng], ...]


@dataclass
class RouteOption:
    id: str                      # "bus_only" | "shuttle_transfer" | "shuttle_direct" | 자유 확장
    title: str                   # 예) "합승 셔틀 + 심야버스"
    legs: list                   # list[Leg]
    depart: str                  # 근무지 출발 시각
    arrive: str                  # 목적지 도착 시각
    outdoor_wait_min: int        # 밤길에서 기다리는 시간(진단 핵심 지표)
    fare: int                    # 본인 부담(원)
    available: bool = True       # False 면 화면에서 회색 처리
    note: str = ""


@dataclass
class Diagnosis:
    query: TripQuery
    gap_min: int                 # 버스만 이용 시 환승 정류장 대기(= 공백)
    headline: str                # 예) "갈아탈 심야버스까지 16분 공백"
    message: str
    options: list                # list[RouteOption]
    recommended_option_id: str
    apply_deadline: Optional[str] = None
    sources: list = field(default_factory=list)  # 근거 표시용 문구
    is_example: bool = True      # 스텁/예시 데이터 기반이면 True
    subway: dict = field(default_factory=dict)   # 가까운 지하철역 막차 정보 (schedule.subway_status)


# ---------------------------------------------------------------------------
# 4. 운영자 편성 (화면 3, 4)
# ---------------------------------------------------------------------------
@dataclass
class DispatchInput:
    service_date: str            # "YYYY-MM-DD" (운행 시작일 기준)
    demand_level: str            # "low" | "normal" | "high"
    applications: list           # list[Application]
    vehicles: list               # reference.vehicles 그대로
    policy: dict                 # reference.policy 그대로 (예산, 최소 인원 등)
    reference: dict              # reference.json 전체(정류장·환승·심야버스 시각 등)


@dataclass
class Stop:
    point_id: str
    name: str
    time: str
    board: list = field(default_factory=list)   # 이 정류장에서 타는 application id
    coord: list = field(default_factory=list)


@dataclass
class Transfer:
    application_id: str
    route: str                   # 심야버스 노선
    hub_arrive: str              # 셔틀이 환승 정류장에 닿는 시각
    bus_time: str                # 탈 심야버스 시각
    wait_min: int
    arrive: str                  # 최종 도착 예정
    destination_id: str


@dataclass
class Trip:
    trip_id: str
    vehicle_id: str
    vehicle_name: str
    kind: str                    # "loop_to_hub"(환승형) | "direct"(직행형)
    depart: str
    stops: list                  # list[Stop] — 승차 정류장들 + 마지막 하차 지점
    riders: list                 # application id 목록
    cost: int
    fare_per_rider: int          # 본인 부담(원)
    transfers: list = field(default_factory=list)   # list[Transfer] (환승형만)
    destination_id: Optional[str] = None            # 직행형만
    path: list = field(default_factory=list)        # 지도용 [[lat, lng], ...]


@dataclass
class Unassigned:
    application_id: str
    reason_code: str             # "below_min_riders" | "over_capacity" | "over_budget" | "no_vehicle" | "wait_too_long" | "no_route"
    reason: str                  # 사람이 읽는 사유


@dataclass
class PlanOption:
    plan_id: str                 # "A", "B", ...
    kind: str                    # "transfer" | "direct" | 자유 확장
    title: str                   # 예) "안 A · 환승형"
    description: str
    trips: list                  # list[Trip]
    unassigned: list             # list[Unassigned]
    total_cost: int
    served: int
    avg_transfer_wait_min: float
    budget_ratio: float          # total_cost / daily_budget
    recommended: bool = False
    metrics: dict = field(default_factory=dict)     # 알고리즘이 추가로 보여 주고 싶은 지표
    bus_paths: list = field(default_factory=list)   # 지도용 [{"route": "N30", "path": [...]}]


@dataclass
class CopilotBrief:
    bullets: list                # 화면 3 의 AI 편성 코파일럿 요약 문장(3개 내외)
    evidence: list               # "근거 보기"에 보여 줄 [{"label":..., "value":...}]
    updated_at: str = ""


# ---------------------------------------------------------------------------
# 엔진 인터페이스 — 이 다섯 개만 갈아 끼우면 됩니다.
# ---------------------------------------------------------------------------
@runtime_checkable
class IntentParser(Protocol):
    """AI 귀가비서. 자연어 → TripQuery 필드. (실구현 예: LLM tool calling)"""
    def parse(self, text: str, context: dict, reference: dict) -> ParseResult: ...


@runtime_checkable
class RouteDiagnoser(Protocol):
    """귀가 경로 진단. (실구현 예: 서울시 버스도착정보 API + 카카오 길찾기)"""
    def diagnose(self, query: TripQuery, reference: dict) -> Diagnosis: ...


@runtime_checkable
class DemandSource(Protocol):
    """앱 신청 외의 수요(가상 신청 또는 수요예측 결과)를 Application 목록으로 돌려줍니다.
    (실구현 예: OA-12913 기반 포아송/LightGBM 예측 → 시나리오 표본)"""
    def applications(self, service_date: str, level: str, reference: dict) -> list: ...


@runtime_checkable
class DispatchOptimizer(Protocol):
    """편성 최적화. 운행안 후보(PlanOption) 목록을 돌려줍니다. recommended=True 는 최대 1개.
    (실구현 예: OR-Tools/PuLP MILP + SAA, 환승 동기화)"""
    def optimize(self, data: DispatchInput) -> list: ...


@runtime_checkable
class Copilot(Protocol):
    """편성 코파일럿 요약. (실구현 예: LLM 요약 — 최종 확정은 운영자)"""
    def brief(self, summary: dict, plans: list, reference: dict) -> CopilotBrief: ...
