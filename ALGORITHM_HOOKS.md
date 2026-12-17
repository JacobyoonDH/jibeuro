# 알고리즘 연결 지점

화면과 알고리즘은 `jibeuro/contracts.py` 하나로만 연결됩니다. 알고리즘 쪽은 아래 다섯 인터페이스 중 필요한 것만
구현해서 등록하면 되고, 화면·API·저장소는 고칠 필요가 없습니다.

지금 기본으로 연결된 엔진: 귀가비서 `engines.llm_parser:LlmIntentParser`, 경로 진단 `engines.stub_diagnoser:TimetableDiagnoser`(이름은 stub이지만 수집한 시각표를 씀. 걷기·올빼미버스·합승 비교는 `service.diagnose()`가 `lastmile.py`·`nightbus.py`로 덧붙임), 수요 `engines.forecast_demand:ForecastFileDemand`, 편성 `engines.milp_optimizer:MilpOptimizer`, 코파일럿 `engines.llm_copilot:LlmCopilot`. LLM 키나 PuLP·HiGHS가 없으면 각각 규칙 기반·그리디로 스스로 대체합니다(`jibeuro/registry.py`의 `DEFAULTS`).

```
 근로자 화면 ──┐                      ┌─ IntentParser.parse()       ← AI 귀가비서 (LLM)
              ├─ server.py ─ service.py ─┼─ RouteDiagnoser.diagnose()  ← 버스도착정보 + 길찾기
 운영자 화면 ──┘                      ├─ DemandSource.applications() ← 수요예측 (ML)
                                       ├─ DispatchOptimizer.optimize()← 배차 최적화 (MILP/SAA)
                                       └─ Copilot.brief()             ← 편성 요약 (LLM)
```

## 1. 등록 방법

`"모듈경로:클래스이름"` 문자열로 등록합니다. 우선순위는 **환경변수 > engines.json > 기본값(`registry.DEFAULTS`)**.

```json
// engines.json  (engines.example.json 을 복사)
{ "optimizer": "my_algo.milp:MilpOptimizer", "demand": "my_algo.forecast:NegBinomDemand" }
```
```bash
set JIBEURO_OPTIMIZER=my_algo.milp:MilpOptimizer       # Windows
export JIBEURO_OPTIMIZER=my_algo.milp:MilpOptimizer    # mac/Linux
```
- 클래스는 인자 없이 생성할 수 있어야 합니다(모델 파일 경로 등은 클래스 안에서 읽기).
- 서버 시작 시 등록된 엔진이 인터페이스를 만족하는지 확인하고, 콘솔 설정의 "연결된 엔진"에 엔진마다 **기본 규칙 / 연결됨**이 표시됩니다.
- 등록 뒤 `python -m unittest tests.test_contracts -v` 가 통과하면 화면이 그대로 동작합니다.
- 시작 템플릿: `examples/my_optimizer_template.py`

## 2. 공통 규칙

- 시각은 `"HH:MM"`, 대상 퇴근 시각은 `service.service_hours`(운영자 설정 가능). 운행일 경계(`service.service_day_start`, 기본 06:00)보다 이른 시각은 다음 날 새벽으로 봅니다. 계산은 `timeutil.to_min / from_min / add / diff` 사용.
- 셔틀 출발 시각은 `schedule.shuttle_runs(ref)`(지금은 미리 공지한 `candidate_runs` 01:40·02:20·02:50·03:40. 이 값이 없으면 `service.service_hours` 01:00~03:30 + 여유 40분 안에서 10분 간격), 버스 시각은 `schedule.next_bus_any(ref, dest, after)`(`bus_timetables`의 첫차·막차·배차간격)를 쓰세요.
- 금액은 원(int), 시간 길이는 분(int), 좌표는 `[위도, 경도]`.
- id 는 `data/reference.json`의 id(근무지 `pyeonghwa`, 목적지 `wangsimni` 등)를 그대로 씁니다.
- 필드 추가는 자유, 기존 필드의 이름·단위·의미 변경은 금지. 알고리즘 고유 지표는 `PlanOption.metrics`에 넣으면 됩니다.

## 3. 인터페이스별 입출력

### ① DispatchOptimizer — 편성 (가장 중요)
`optimize(data: DispatchInput) -> list[PlanOption]`

| 입력 `DispatchInput` | 내용 |
|---|---|
| `applications` | `Application` 목록 = 앱 실신청(`source="worker"`) + DemandSource 결과(`"synthetic"`/`"forecast"`). 필드: `id, workplace_id, ready_time, destination_id, max_wait_min` |
| `vehicles` | `[{id, name, capacity, count, loop_run_cost, cost_ratio}]` (지금 배차는 9인승 승합 `van9`) |
| `policy` | `daily_budget, min_riders_per_run, subsidy_ratio, share_max_km, max_detour_min, max_runs_per_night, transfer_shuttle, multi_drop_direct` 등 (`data/reference.json`의 `policy`) |
| `reference` | 근무지→승차 후보지, 승차 후보지 순환 시각(`loop_offset_min`), DDP 환승, 목적지별 심야노선·소요, `service.shuttle`(운행 가능 시간·회차 간격), `bus_timetables`(노선별 첫차·막차·배차간격 또는 시각 목록, 심야·주간), 목적지 `routes` |
| `demand_level` | `low / normal / high` (운영자 화면의 수요 수준 전환값) |

| 출력 `PlanOption` (안 1개) | 화면에서 쓰는 곳 |
|---|---|
| `plan_id, kind("transfer"/"direct"), title, description` | 운행안 카드 제목·설명. 지금은 환승형을 만들지 않아(`policy.transfer_shuttle=false`) 안 B '방향별 합승형'만 나옴 |
| `total_cost, served, avg_transfer_wait_min, budget_ratio` | 카드의 비용·지원·환승 대기, 코파일럿 문장 |
| `recommended` (최대 1개) | "추천" 배지, 기본 선택 |
| `trips[]` → `Trip{trip_id, vehicle_name, kind, depart, stops[Stop{name,time,board[],coord}], riders[], cost, fare_per_rider, transfers[Transfer], destination_id, path}` | 회차 상세, 지도 경로, 근로자 화면 5의 승차·환승·도착·본인 부담 |
| `unassigned[]` → `Unassigned{application_id, reason_code, reason}` | 미편성 목록과 근로자 화면의 사유 |
| `bus_paths[]` | 지도 위 심야버스 선 |

**반드시 지킬 것** (계약 테스트가 검사): 모든 신청 id가 `trips[].riders` 또는 `unassigned` 중 정확히 한 곳 · 회차 정원 이하 · 최소 인원 이상 · 총비용 ≤ 예산 · `stops[].board`의 합 = `riders` · 환승형이면 모든 탑승자에 `Transfer`.

`reason_code`: `below_min_riders` 최소 인원 미달 · `over_capacity` 정원 초과 · `over_budget` 예산 초과 · `no_vehicle` 차량 없음 · `wait_too_long` 최대 대기 초과 · `no_route` 환승 버스 없음 · `far_shuttle` 셔틀 거리 제한(18km) 초과. (걷기·버스가 더 나은 신청은 편성 전에 `walk_better`·`bus_better`로 빠짐)

결정변수(회차 출발시각 ∈ `shuttle_runs(ref)`, 차량, 같은 차에 태울 사람과 하차 순서) → `trips`, 목적함수 값 등 → `metrics`.

### ② DemandSource — 수요
`applications(service_date, level, reference) -> list[Application]`
지금은 `data/forecast/demand_forecast.csv`(OA-12913 기반, 10분 단위 예측 신청 수, 하룻밤 적음 46·보통 53·많음 57건)를 읽어
`Application(source="forecast")`로 돌려줍니다. 파일이 없으면 `boarding_demand.py`가 30개월 일평균 분위수로 만듭니다. 서울 전역 자료로 맞춘 수요 모형은 `docs/analysis/demand_model.md`. 앱 실신청은 서비스가 따로 합쳐 주므로 넣지 마세요.

### ③ RouteDiagnoser — 귀가 경로 진단 (화면 2)
`diagnose(query: TripQuery, reference) -> Diagnosis`
`Diagnosis{gap_min, headline, message, options[RouteOption{id, title, legs[Leg], depart, arrive, outdoor_wait_min, fare, available}], recommended_option_id, apply_deadline, sources[]}`.
`options`의 id는 `bus_only`, `shuttle_transfer`, `shuttle_direct`를 쓰면 화면 탭이 그대로 붙습니다(걷기 `walk_only`는 서비스가 덧붙임, 환승 셔틀은 지금 화면에서 뺌). `Leg.path`를 채우면 지도에 그려집니다.
지금: 수집한 첫차·막차·구간 운행시간, 당일은 버스 도착 정보(OA-1091, `arrival.py`)로 첫 버스 대기, 카카오 도보·자동차 길찾기(`routing.py`).

### ④ IntentParser — AI 귀가비서 (화면 1-2)
`parse(text, context, reference) -> ParseResult{fields, missing, reply, intent}`
`intent`: `trip`(조건) · `apply`("신청해 줘") · `alternatives`("다른 방법") · `unknown`.
`fields`는 `workplace_id / ready_time / destination_id` 중 알아낸 것만. 조건이 다 모이면 서비스가 진단을 붙여 추천 카드를 띄웁니다.
지금: `llm_parser.py`가 LLM(배포는 Claude Haiku) 구조화 출력으로 `fields`를 받고, 목록 밖 값은 버립니다. 실패하면 규칙 기반(`stub_parser.py`)으로 되돌려 시연이 끊기지 않습니다.

### ⑤ Copilot — 편성 코파일럿 (화면 3 오른쪽 위)
`brief(summary, plans, reference) -> CopilotBrief{bullets[], evidence[{label, value}]}`
`summary`는 `by_slot / by_destination / by_workplace / total`, `plans`는 `PlanOption`의 dict. 설명만 하고 확정은 운영자가 합니다.

## 4. 기준 정보 교체

`data/reference.json`의 정류소 좌표·심야버스 시각은 공공데이터에서 가져왔고(`tools/build_reference.py`), 차량 단가·예산은 가정값입니다. 다른 기준으로 바꿀 때는
같은 모양의 dict를 만드는 로더로 `reference.load_reference()`를 바꾸거나 `JIBEURO_REFERENCE=경로`로 다른 파일을 지정합니다.
데이터별 연결 위치는 `DATA_연계계획.md`에 정리했습니다.
