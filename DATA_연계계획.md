# 데이터 연계 현황 — 공공데이터가 어디에 쓰이는지

예선 기획안 5장 '서울 열린데이터 활용 계획'의 데이터가 지금 코드의 어디에 들어가 있는지 정리했습니다.
출처·데이터 기간·수집한 때는 `README.md` 8장, 파일별 원본 이름과 거른 조건은 `data/raw/SOURCES.md`에 있습니다.

| 데이터 | 저장소 파일 | 연결 위치 | 지금 상태 | 화면에서 보이는 곳 |
|---|---|---|---|---|
| 버스 노선별·정류장별·시간대별 승하차 (OA-12913) | `data/raw/ddm_night_boarding_monthly.csv`, `city_night_boarding_monthly.csv`, `night_stop_onoff.csv` | 수요 `data/forecast/demand_forecast.csv`(`tools/forecast/draft_forecast.py`) → `engines/forecast_demand.py`, 분위수 대체 `engines/boarding_demand.py`, 수요 모형 `tools/forecast/fit_city_model.py` → `data/forecast/demand_model.json`, 귀가 방향 `jibeuro/destinations.py` | **사용 중** | 콘솔 집계·수요 수준(적음 46·보통 53·많음 57건), 분석 탭 '수요 근거' |
| 버스 일별 승하차 (OA-12912) | `data/raw/ddm_boarding_daily.csv` | 요일·공휴일 차이 (수요 모형) | **사용 중** | 분석 탭 '수요 근거' |
| 버스 정류소 위치 (OA-15067) | `data/raw/stops.csv` | `tools/build_reference.py` → `reference.json` 좌표, `nightbus.py` | **사용 중** | 지도, 걷는 거리 |
| 버스 노선별 정류소 (OA-1095) | `data/raw/route_stops.csv` | `jibeuro/nightbus.py` (올빼미버스 14개 노선, 공항 노선 제외), 버스 선 `tools/build_bus_paths.py` | **사용 중** | 귀가 진단의 심야버스 경로 |
| 노선·정류장 마스터 (OA-21230, OA-21231) | `data/raw/route_master.csv`, `stop_master.csv` | 노선·정류장 번호 맞추기 | **사용 중** (수집 도구) | — |
| 정류장 구간 평균 운행시간 (OA-21217) | `data/raw/route_section_time_ddm.csv` → `data/derived/bus_ride_time.csv` | `jibeuro/reference.py` | **사용 중** | 버스 타는 시간, 도착 시각 |
| 정류소별 첫차·막차 (OA-15334) | `data/raw/firstlast.csv` | `reference.bus_timetables`, `nightbus.py` | **사용 중** | 버스로 갈 수 있는지, 기다리는 시간 |
| 반딧불이버스 노선·시각 (노선정보조회) | `data/raw/firefly_routes.json` | `nightbus.py` (당일 안내) | **사용 중** | 근로자 귀가 안내 |
| 버스 도착 정보 (OA-1091) | 미리 모으지 않음 (`DATA_GO_KR_KEY`) | `jibeuro/arrival.py` | **사용 중** (당일 조회). 편성 판정은 시각표만 씀 | 첫 버스 기다리는 시간, 콘솔 설정 '도착 정보 확인' |
| 수도권 생활이동 (OA-22657) | `data/derived/ddm_od_by_gu.csv` | `jibeuro/potential.py` | **점검용** | 분석 탭 '잠재 수요 점검' |
| 행정동별 생활인구 (OA-23016) | `data/derived/ddm_night_population.csv` | `jibeuro/potential.py` | **점검용** | 분석 탭 '잠재 수요 점검' |
| 지하철 첫차·막차 (OA-15492) | `data/raw/subway_firstlast.csv` | 진단 화면 참고 표시 | 참고만 (계산에 안 씀) | 지하철 막차 안내 |
| 지하철 역별 시간대별 승하차 (OA-12252) | `data/raw/subway_hourly_ddm.csv` | — | 보관만 (계산에 안 씀) | — |
| 카카오맵 지도·장소 검색·도보/자동차 길찾기 | 미리 모으지 않음 (`KAKAO_JS_KEY`, `KAKAO_REST_KEY`) | `web/shared/map.js`, `jibeuro/routing.py`, `lastmile.py` | **사용 중** (키 없으면 임시 지도·직선 거리) | 지도, 목적지 찾기, 걷는 길 |
| 근로자 귀가 신청·탑승 확인 (자체 수집) | `data/runtime/jibeuro.sqlite3` (저장소에 안 올림) | `service.apply()`·`board()` → `jibeuro/store.py` | **사용 중** | 집계·편성, 운영 뒤 수요 모형 재학습에 쓸 자료 |

## 수집 방법

인증키는 저장소에 넣지 않고 GitHub Secrets에 두고, 수집은 GitHub Actions에서 돌립니다.
- `.github/workflows/collect.yml`: 데이터셋별 수동 수집(`tools/collect/`), 결과는 별도 브랜치에 올린 뒤 검토해서 반영
- `.github/workflows/timetable.yml`: 올빼미버스 14개 노선 모든 정류장 첫차·막차를 하루 한도 안에서 나눠 받음. 2026-12-16에 다 받아 자동 실행은 꺼 둠
