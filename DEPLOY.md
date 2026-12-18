# 배포 가이드 (Render 한 곳)

## 지금 배포된 주소

화면과 API를 Render 웹 서비스 하나(`jibeuro-api`)에 함께 올렸습니다. 다른 호스팅은 쓰지 않습니다.

| 화면 | 주소 |
|---|---|
| 근로자 귀가 신청 앱 | https://jibeuro-api.onrender.com/ (`/worker/`) |
| 운영 콘솔 | https://jibeuro-api.onrender.com/console/ |
| 기사 화면 | https://jibeuro-api.onrender.com/driver/ |
| 바로가기와 사용 데이터 | https://jibeuro-api.onrender.com/intro/ |

`main` 브랜치에 병합하면 Render가 `Dockerfile`로 다시 빌드해 자동 배포합니다(2분쯤 걸림).

## 처음 올리는 방법

1. render.com → New → **Blueprint** → 이 저장소 선택. 루트의 `render.yaml`과 `Dockerfile`로 웹 서비스 `jibeuro-api`가 만들어집니다.
2. 환경변수(Render → jibeuro-api → Environment). 키는 저장소에 넣지 않습니다.
   - `JIBEURO_ADMIN_PASSWORD`: 운영자 비밀번호 (**필수**). 기록 초기화, 설정, 운영 시각 변경에 필요
   - `KAKAO_JS_KEY`, `KAKAO_REST_KEY`: 카카오 지도와 장소 검색·도보 길찾기 (카카오 개발자 콘솔 Web 도메인에 위 주소 등록)
   - `ANTHROPIC_API_KEY`: AI 귀가비서와 편성 코파일럿 (없으면 기본 규칙으로 동작)
   - `DATA_GO_KR_KEY`: 버스 도착 정보 (없으면 시각표로 계산)
   - `JIBEURO_VAPID_PRIVATE` (선택): 웹 푸시 서버 키. 없으면 처음 쓸 때 만들고, 재배포 때 새로 만들어집니다
   - `JIBEURO_OPEN_DEMO`: 기본은 켜짐. 로그인 없이 바로 체험과 비밀번호 없는 콘솔(접속자마다 따로). `0`이면 둘 다 꺼짐
3. `https://<서비스이름>.onrender.com/api/health`가 `{"app": "jibeuro-mvp", "ok": true}`를 돌려주면 끝입니다.

Dockerfile은 `uvicorn jibeuro.asgi:app`(FastAPI)으로 환경변수 `PORT`에 뜹니다. 로컬 `run.py`(표준 라이브러리 서버)와 API가 같습니다.

## 무료 서버라서 알아 둘 것

- 15분쯤 요청이 없으면 잠들어 첫 응답이 늦습니다. `.github/workflows/warmup.yml`이 정해 둔 시간에 깨워 둡니다.
- 다시 배포되거나 재시작되면 신청 기록이 지워집니다. 콘솔 '기록 보관'의 백업 파일로 되돌릴 수 있습니다.

## 실제 운영 전에 바꿔야 할 것 (지금은 시연용)

| 항목 | 지금 | 운영 시 |
|---|---|---|
| 저장소 | SQLite 파일 `data/runtime/jibeuro.sqlite3` | Render 무료 플랜은 재배포·재시작 때 파일이 지워집니다. 유료 디스크를 붙여 `JIBEURO_DB`를 그 경로로 두거나, `jibeuro/store.py`를 PostgreSQL(Render Postgres, Supabase, Neon 등)로 교체 |
| 운영자 화면 접근 | 시연 기간에는 비밀번호 없이 열되 접속자마다 따로 움직이고 실제 기록은 바꾸지 않음(`JIBEURO_OPEN_DEMO`). 초기화·설정·운영 시각·백업은 `JIBEURO_ADMIN_PASSWORD` 필요 | 운영자 계정별 로그인, `JIBEURO_OPEN_DEMO=0` |
| 근로자 식별 | 휴대폰 번호 + PIN 4자리(해시 저장), 시연용 "로그인 없이 바로 체험하기" 임시 계정 | 문자 인증 또는 카카오 로그인(코드 준비됨, `JIBEURO_KAKAO_LOGIN=1`) |
| 오늘 기록 초기화 버튼 | 콘솔 설정에 있음(비밀번호 필요) | 운영 환경에서는 숨기기 |
| 알림 | 화면 자동 새로 고침 + 웹 푸시(`pywebpush`, 서버 키는 `JIBEURO_VAPID_PRIVATE`가 없으면 자동 생성) | 카카오 알림톡·문자 발송을 `service.publish()`에 연결 |
