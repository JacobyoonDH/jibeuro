# data/raw — 열린데이터 원본 넣는 곳

| 파일 이름 | 데이터 | 쓰는 곳 |
|---|---|---|
| `ddm_night_boarding_monthly.csv` | OA-12913 동대문 20개 정류소 월별 22~03시 승차 (있음) | 수요 엔진 (수요 3수준·퇴근 시각 분포) |
| `stops.csv` 또는 `.xlsx` | OA-15067 버스정류소 위치정보 | `tools/build_reference.py` → 정류소 좌표 |
| `route_stops.csv` 또는 `.xlsx` | OA-1095 노선별 정류소 정보 | `tools/build_reference.py` → 심야버스 경로 |
| `firstlast.csv` | OA-15334 정류소별 첫차/막차 (API 결과를 CSV로 저장) | `tools/build_reference.py` → 버스 시각표 |

열 이름은 원본 그대로 두면 됩니다(`정류소번호`·`ARS-ID`, `X좌표`·`Y좌표`, `노선명`, `순번`, `firstBusTm` 등 여러 이름을 알아봅니다).
어느 정류소가 승차 지점·DDP·목적지인지는 `data/mapping.json`에 ARS 번호로 적습니다.

```bash
python tools/build_reference.py          # 무엇이 바뀌는지 확인
python tools/build_reference.py --write  # data/reference.json 갱신
```

수요예측 모델 결과는 `data/forecast/demand_forecast.csv`에 넣습니다(형식: `data/forecast/demand_forecast.example.csv`).
