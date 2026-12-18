# data/raw 출처 기록

| 파일 | 데이터셋 | 원본 파일·기준일 | 거른 조건 | 수집자 |
|---|---|---|---|---|
| city_night_boarding_monthly.csv | OA-12913 버스노선별 정류장별 시간대별 승하차 (Open API `CardBusTimeNew`) | 2023.01~2026.11 (47개월), Actions `collect` city_monthly | 서울 전체 정류소, 00~04시 승차 월 합계 (모든 노선·N노선 구분), 승차 0인 정류소·월 제외 | Actions (2026-12-18) |
| ddm_night_boarding_monthly.csv | OA-12913 버스노선별 정류장별 시간대별 승하차 | 월별 CSV 2024.05~2026.10 (30개월), 2026.11 은 Actions `collect` hourly24 결과에서 추가 | 동대문 핵심 정류소 20개, 22~03시 승차 | 팀 (2026-11, 2026-12-17) |
| ddm_boarding_hourly_api_check.csv | OA-12913 (Open API `CardBusTimeNew`) | 2026-10 | 동대문 20개 정류소 22~03시 승차. GitHub Actions `collect` 로 수집, 월별 파일 202610 행과 완전 일치(경로 검증) | Actions (2026-12-02) |
| ../forecast/demand_forecast.csv | OA-12913 | ddm_night_boarding_monthly.csv (2025-11~2026-10 사용) | 20개 정류소 버스 승차(OA-12913)만으로 산출한 10분 단위 신청 시나리오 (제안서 5장 기준, 2026-12-02 지하철 보정 제거) | 팀 |
| night_stop_onoff.csv | OA-12913 버스노선별 정류장별 시간대별 승하차 | 2025.11~2026.10 월별 CSV 12개 | N+숫자 노선, 유효한 5자리 ARS, 00~04시 월평균, 2,102조합 | 팀 |
| ../derived/ddm_destination_share.csv | OA-12913 · OA-1095 | night_stop_onoff.csv (2025.11~2026.10) · route_stops.csv (2026.11.02) | 동대문 20개 정류소 승차를 같은 노선 하류 정류소의 하차 비중으로 배분한 구별 추정 | 팀 |
| night_route_gu_onoff_2303_12m_avg.csv | OA-12913 (동대문 경유 심야노선 11개) | 최근 12개월 월평균 | 노선 전체 23~03시 구별 승·하차 (동대문 출발 OD 아님) | 팀 (2026-11) |
| stops.csv | OA-15067 버스정류소 위치정보 | 서울시버스정류소위치정보(20261102).xlsx · 2026-11-02 | 전체 11,223행. UTF-8 CSV로 변환, ARS_ID 5자리 보존 | 팀 |
| route_stops.csv | OA-1095 노선별 정류소 정보 | 서울시버스노선별정류소정보(20261102).xlsx · 2026-11-02 | 전체 41,831행. UTF-8 CSV로 변환, ARS_ID 5자리 보존 | 팀 |
| subway_firstlast.csv | OA-15492 지하철 호선별 첫차와 막차 (화면 참고용, 계산에 안 씀) | 서울교통공사_지하철 호선별 첫차와 막차 정보(전철역코드,외부코드).csv · 데이터셋 표기 갱신일 2026-12-01 | Sheet 전체 2,677행, CP949 → UTF-8. 동대문·동대문역사문화공원과 1·2·4·5호선 포함 | 팀 |
| subway_hourly_ddm.csv | OA-12252 지하철 호선별 역별 시간대별 승하차 (보관만, 계산에 안 씀) | 서울시 지하철 호선별 역별 시간대별 승하차 인원 정보.csv · 2024-11~2026-10 | 동대문, 동대문역사문화공원(DDP), 신당, 종로5가, 동묘앞. 23시·00시·01시·04시·05시 승하차. 원본 완전 중복 20행 제거 후 240행 | 팀 |
| route_section_time_ddm.csv | OA-21217 노선별 정류장 구간별 평균 운행시간 | tpss_route_section_speedh_2026.10.26-11.01.zip, tpss_route_section_speedh_2026.11.02-11.08.zip, tpss_route_section_speedh_2026.11.09-11.15.zip, tpss_route_section_speedh_2026.11.16-11.22.zip · 2026-10-26~2026-11-22 | OA-1095의 N으로 시작하는 노선 ID 18개에 일치하는 모든 구간. 식별자·순서와 00~05시 운행시간 열만 유지, 61,373행 | 팀 |
| ../derived/bus_ride_time.csv | OA-21217 · OA-1095 | route_section_time_ddm.csv (2026-10-26~11-22) · route_stops.csv (2026-11-02) | 목적지별 정차 구간이 모두 관측된 날짜의 합산 시간 평균·P90 (00~04시) | 팀 |
| route_master.csv | OA-21230 서울시 노선마스터 정보 | 공개 Sheet CSV, 2026-12-02 내려받음 | N+숫자 노선 ID·명칭만 보존, 23행 | 팀 |
| stop_master.csv | OA-21231 서울시 정류장마스터 정보 | 공개 Sheet CSV, 2026-12-02 내려받음 | OA-1095 야간 노선 노드에 있는 정류장 ID·번호만 보존, 1,536행 | 팀 |
| ../derived/ddm_od_by_gu.csv | OA-22657 수도권 생활이동 (출도착 행정동별 수단) | seoul_trans_admdong3_final_20261001~20261031 일별 ZIP 31개 및 ADMI_202610.csv | 동대문 6개 행정동 00~04시 출발을 도착 시·군·구와 수단별로 합산. 출처: 서울특별시·KT, 서울시 통신데이터 | 팀 |
| ../derived/ddm_od_mode_sample_days.csv | OA-22657 수도권 생활이동 (출도착 행정동별 수단) | 2025-12-10(수)·12-13(토)·2026-03-11(수) 일별 ZIP | 같은 동대문 6개 행정동 00~04시 출발을 수단별로 합산(계절 차이 점검용 표본일). 출처: 서울특별시·KT | 팀 |
| night_runs_hub_monthly.csv | OA-21220 서울시 노선별 정류장별 총 버스 운행횟수 | 월별 ZIP 2024-03~2026-10 + 주간 ZIP 2026-11 | 동대문 20개 정류소·서울 19개 거점(역 1km) 정류소의 01~03시 운행횟수 하루 평균. 정류소 ID는 stops.csv·stop_master.csv로 ARS와 연결 | 팀 |
| ../derived/ddm_night_population.csv | OA-23016 행정동별 서울 생활인구(250m) | 250_LOCAL_RESD_ADMDONG_202610.zip | 동대문 5개 행정동, 00~05시 내국인 생활인구 시간대별 월평균. 출처: 서울특별시·KT | 팀 |

원본 페이지: [OA-15067](https://data.seoul.go.kr/dataList/OA-15067/S/1/datasetView.do) · [OA-1095](https://data.seoul.go.kr/dataList/OA-1095/S/1/datasetView.do) · [OA-15492](https://data.seoul.go.kr/dataList/OA-15492/S/1/datasetView.do) · [OA-12252](https://data.seoul.go.kr/dataList/OA-12252/S/1/datasetView.do) · [OA-21217](https://data.seoul.go.kr/dataList/OA-21217/S/1/datasetView.do)
