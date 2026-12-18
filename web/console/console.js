/* 집으로 운영자 콘솔 — 편성 · 오늘 밤 운행(확정안·진행·미편성·기록) · 신청 현황 · 수요 근거 · 설정 */
const C = { meta: null, dash: null, level: "normal", basis: "mixed", sel: null, view: "A", map: null, pub: null };
const $ = (s) => document.querySelector(s);
const WP = (id) => C.meta.workplaces.find((w) => w.id === id);
const DEST = (id) => C.meta.destinations.find((d) => d.id === id);

/* 탭 */
$("#nav").addEventListener("click", (e) => {
  const b = e.target.closest("[data-tab]"); if (!b) return;
  document.querySelectorAll("#nav button").forEach((x) => x.classList.toggle("on", x === b));
  document.querySelectorAll(".tab").forEach((t) => t.classList.add("hidden"));
  $("#tab-" + b.dataset.tab).classList.remove("hidden");
  if (b.dataset.tab === "dispatch") C.map.invalidate();
  $("#page-title").textContent = b.dataset.title || "";
  if (b.dataset.tab === "apps") renderApps();
  if (b.dataset.tab === "tonight") { renderResult(); renderLog(); loadTonight(); }
  if (b.dataset.tab === "analysis") { loadDemandModel(); renderPot(); }
  C.tab = b.dataset.tab;
});

/* 수요 근거: 서울 전역 심야 승차 모형의 검증 결과 · 오늘 밤 예상 · 거점 순위 */
const LV_KO = { low: "적음", normal: "보통", high: "많음" };
async function loadDemandModel() {
  const box = $("#dm"); if (C.dm) return renderDemandModel();
  box.innerHTML = `<p class="muted">불러오는 중…</p>`;
  try { C.dm = await API.get("/api/admin/demand_model"); } catch (e) { box.innerHTML = `<p class="muted">불러오지 못했어요: ${esc(e.message)}</p>`; return; }
  renderDemandModel();
}
function dmAssume(m, n) {
  const a = m.assumptions, sp = m.supply;
  if (!a) return "";
  const lt = a.latent, dc = a.destination_check, MODE = ["도보", "차량", "일반버스", "지하철", "기타"];
  const pmx = lt ? Math.max(...MODE.map((k) => lt.per_day[k] || 0)) : 1;
  return `<div class="dm-grid">
    <div><h4>승차를 신청으로 바꾸는 근거</h4>
      <table class="dm-t">${a.conversion.map((c) => `<tr><td>${esc(c.label)}</td><td><b>× ${c.value}</b></td><td><small>${esc(c.basis)}</small></td></tr>`).join("")}
      <tr class="sum"><td>합계</td><td><b>${(a.conversion_total * 100).toFixed(2)}%</b></td><td><small>가장 큰 가정은 셔틀 전환 10%예요. 시범 첫 주에 실제 신청으로 바로잡습니다.</small></td></tr></table></div>
    ${lt ? `<div><h4>버스 승차는 수요의 하한</h4>
      ${MODE.map((k) => `<div class="hbar ${k === "일반버스" ? "cov" : ""}"><span>${k === "차량" ? "택시·승용차" : k}</span><i style="width:${Math.round(100 * (lt.per_day[k] || 0) / pmx)}%"></i><em>${n(lt.per_day[k] || 0)}</em></div>`).join("")}
      <p class="cap">동대문 6개 동에서 자정~새벽 4시에 출발하는 이동, 하루 평균(생활이동 OA-22657, ${lt.months.length}개월)</p>
      <p class="note">같은 시간 택시·승용차 이동이 버스의 <b>${lt.vehicle_vs_bus}배</b>예요${lt.sample_days ? ` (표본일 ${lt.sample_days.map((d) => d.vehicle_vs_bus + "배").join(" · ")})` : ""}. 버스 승차는 버스가 있을 때 탄 사람만 세기 때문에 실제 수요보다 작게 잡혀요. 편성에는 버스 승차만 쓰고, 이 몫은 확장 여지로만 봐요.</p></div>` : ""}
    <div><h4>귀가 방향과 공급 검증</h4>
      ${dc ? `<p class="note">노선마다 승차·하차 합이 함께 맞도록 행렬을 맞추는 방법(IPF)으로 귀가 구를 다시 나눴어요. 생활이동 일반버스 도착 구와 비교하면 상관 <b>${dc.proportional.corr} → ${dc.ipf.corr}</b>, 분포 차이 <b>${dc.proportional.tvd} → ${dc.ipf.tvd}</b>로 더 가까워졌어요.</p>` : ""}
      ${sp ? `<p class="note">${esc(sp.summary)}</p>` : ""}</div>
  </div>`;
}

function renderDemandModel() {
  const m = C.dm, box = $("#dm");
  if (!m.available) { box.innerHTML = `<p class="muted">수요 모형 결과 파일이 없어요.</p>`; return; }
  const n = (v) => Math.round(v).toLocaleString(), ym = (v) => `${String(v).slice(0, 4)}.${+String(v).slice(4)}`;
  const v = m.validation, t = m.tonight, lv = m.levels, e = m.effects;
  $("#dm-sub").textContent = `서울 ${n(m.data.stops)}개 정류소 · ${ym(m.data.months[0])}~${ym(m.data.months[1])} ${m.data.n_months}개월 (OA-12913)`;
  const wk = Object.entries(e.weekday_index), wmx = Math.max(...wk.map((x) => x[1]));
  const se = Object.entries(e.season_index), smx = Math.max(...se.map((x) => x[1]));
  const nowM = t ? +t.date.slice(5, 7) : 0, hmx = m.hubs[0].forecast_per_day;
  const sign = (p) => (p > 0 ? "+" : "") + p + "%";
  const src = m.sources || [], ser = m.series || [], sl = m.selection || {}, ts = m.test || null, ph = v.posthoc;
  const pd = (a) => { const x = String(a); return x.length === 8 ? `${x.slice(0, 4)}.${+x.slice(4, 6)}.${+x.slice(6)}` : x.length === 6 ? ym(x) : x; };
  const flow = [
    ["공공데이터", `OA-12913 서울 ${n(m.data.stops)}개 정류소 · ${m.data.n_months}개월`, `${src[0] ? n(src[0].rows) : ""}행 + OA-12912 일별 ${m.data.daily_days}일`],
    ["정류소 × 월 패널", `계속 운영된 ${n(m.data.panel_stops)}곳이 함께`, "계절 · 추세 · 금토 밤 · 공휴일"],
    ["동대문 20개 정류소", "규모는 최근 12개월", "월 효과는 서울 전역에서"],
    ["수요 3수준", `${n(lv.model_boardings.low)} · ${n(lv.model_boardings.normal)} · ${n(lv.model_boardings.high)}건/일`, `신청 ${Math.round(lv.model_requests.low)} · ${Math.round(lv.model_requests.normal)} · ${Math.round(lv.model_requests.high)}건`]];
  const box2 = (() => {
    if (!ser.length) return "";
    const W = 460, H = 150, P = 26, c0 = ser[0].city, d0 = ser[0].ddm;
    const ys = ser.map((r) => [r.city / c0, r.ddm / d0]).flat(), ymx = Math.max(...ys) * 1.05, ymn = Math.min(...ys) * 0.95;
    const X = (i) => P + (W - P - 6) * i / (ser.length - 1), Y = (y) => H - 18 - (H - 30) * (y - ymn) / (ymx - ymn);
    const line = (k, b) => ser.map((r, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(r[k] / b).toFixed(1)}`).join("");
    const ki = ser.findIndex((r) => r.ym === e.trend_knot), years = ser.map((r, i) => [r.ym, i]).filter(([y]) => y % 100 === 1);
    return `<svg viewBox="0 0 ${W} ${H}" class="dm-line" role="img" aria-label="월별 새벽 1~3시 승차 추이">
      ${ki > 0 ? `<rect x="${P}" y="6" width="${X(ki) - P}" height="${H - 24}" fill="#F2F4F6"/><text x="${P + 4}" y="18" class="t">회복기 (해마다 +${Math.round(e.trend_pre_pct_per_year)}%)</text><text x="${X(ki) + 4}" y="18" class="t">안정기 (해마다 +${e.trend_pct_per_year}%)</text>` : ""}
      ${years.map(([y, i]) => `<text x="${X(i)}" y="${H - 4}" class="t" text-anchor="middle">${String(y).slice(0, 4)}</text>`).join("")}
      <path d="${line("city", c0)}" fill="none" stroke="#B0B8C1" stroke-width="2"/>
      <path d="${line("ddm", d0)}" fill="none" stroke="var(--green)" stroke-width="2.2"/></svg>
      <p class="cap" style="margin-top:4px"><span class="lg g"></span>동대문 20개 정류소 <span class="lg"></span>서울 전역(계속 운영 정류소) · 새벽 1~3시 하루 승차, ${ym(ser[0].ym)} = 1</p>`;
  })();
  const src_html = `
    <div class="dm-flow">${flow.map((f, i) => `<div><small>${i + 1}</small><b>${f[0]}</b><span>${f[1]}</span><em>${f[2]}</em></div>`).join("")}</div>
    <div class="dm-grid two">
      <div><h4>쓴 공공데이터</h4>
        <table class="dm-t src"><tr><th>번호</th><th>자료</th><th>기간</th><th>어디에</th></tr>
        ${src.map((x) => `<tr><td>${esc(x.id)}</td><td>${esc(x.name)}${x.rows ? `<br><small class="muted">${n(x.rows)}행${x.stops ? ` · 정류소 ${n(x.stops)}` : ""}</small>` : ""}</td><td>${pd(x.period[0])}${x.period[1] !== x.period[0] ? `~${pd(x.period[1])}` : ""}</td><td>${esc(x.use)}</td></tr>`).join("")}</table></div>
      <div><h4>왜 4년이고, 왜 추세를 꺾었나</h4>${box2}
        <p class="note">2023년은 코로나 뒤 심야 이동이 돌아오던 해라 승차가 해마다 20% 넘게 늘었어요. 이 증가세를 그대로 이어 붙이면 앞으로를 크게 잡기 때문에, 2024년 1월에서 추세를 나눠 <b>계절 모양은 4년 치</b>로, <b>앞으로의 증가율은 안정기</b>로만 잡았어요.</p></div>
    </div>`;
  box.innerHTML = src_html + `
    ${t ? `<div class="dm-tonight"><div><small>오늘 밤 예상 · ${+t.date.slice(5, 7)}월 ${+t.date.slice(8)}일(${t.weekday}) 새벽</small>
        <b>동대문 승차 약 ${n(t.boardings)}건</b><p>보통 날보다 ${sign(t.vs_normal_pct)} · 수요 수준 <b>${LV_KO[t.level]}</b>에 가까워요</p></div>
      <div class="dm-week">${m.week.map((d) => `<span class="${d.level}"><em>${d.weekday}</em><i>${LV_KO[d.level]}</i></span>`).join("")}</div>
      ${t.level !== C.level ? `<button class="btn btn-line btn-sm" id="dm-apply">'${LV_KO[t.level]}'으로 편성 보기</button>` : `<span class="muted small">지금 이 수준으로 편성 중</span>`}</div>` : ""}
    <div class="dm-grid">
      <div><h4>검증: 2026년 8~10월 동대문 월 승차</h4>
        <table class="dm-t"><tr><th>월</th><th>실제</th><th>전년 같은 달</th><th>모형</th></tr>
        ${v.rows.map((r) => `<tr><td>${ym(r.ym)}</td><td>${n(r.observed)}</td><td>${n(r.baseline)}</td><td><b>${n(r.model)}</b></td></tr>`).join("")}
        <tr class="sum"><td>평균 오차</td><td></td><td>${v.baseline_mape_pct}%</td><td><b>${v.model_mape_pct}%</b></td></tr></table>
        ${ph ? `<table class="dm-t" style="margin-top:6px"><tr><td>${ym(ph.ym)} 사후 확인</td><td>${n(ph.observed)}</td><td>${n(ph.baseline)} (${ph.baseline_err_pct}%)</td><td>${n(ph.model)} (${ph.model_err_pct}%)</td></tr></table>` : ""}
        ${ts ? `<p class="note">기준 월을 한 달씩 옮기며 1~3개월 뒤를 ${n(ts.chosen.n_ddm + ts.chosen.n_hubs)}번 맞혀 본 시험(${ym(ts.months[0])}~${ym(ts.months[1])})에서 평균 오차는 동대문 <b>${ts.chosen.ddm}%</b>(전년 같은 달 ${ts.baseline.ddm}%), 서울 19개 거점 <b>${ts.chosen.hubs}%</b>(${ts.baseline.hubs}%)예요. 방법은 그 앞 기간 ${n((sl.detail?.panel?.n_ddm || 0) + (sl.detail?.panel?.n_hubs || 0))}번 예측으로만 골랐어요.</p>` : ""}
        <p class="note">7월까지의 자료만으로 뒤 3개월을 맞혀 본 결과예요. 전년 같은 달을 그대로 쓰는 것보다 오차가 <b>${(v.baseline_mape_pct - v.model_mape_pct).toFixed(1)}%p</b> 작아요. 서울 ${v.hubs.n}개 거점에 같은 방식을 쓰면 ${v.hubs.model_better}곳에서 더 정확했어요(평균 ${v.hubs.baseline_mape_pct}% → ${v.hubs.model_mape_pct}%).</p></div>
      <div><h4>달마다 · 요일마다 얼마나 다른가</h4>
        <div class="dm-cols">${se.map(([k, x]) => `<span class="${+k === nowM ? "now" : ""}"><i style="height:${Math.round(100 * x / smx)}%"></i><em>${k}</em></span>`).join("")}</div>
        <p class="cap">월별 (평균 = 1, 12월 ${e.season_index["12"]} · 1월 ${e.season_index["1"]})</p>
        <div class="dm-cols wk">${wk.map(([k, x]) => `<span class="${t && k === t.weekday ? "now" : ""}"><i style="height:${Math.round(100 * x / wmx)}%"></i><em>${k}</em></span>`).join("")}</div>
        <p class="cap">요일별 새벽 (하루 전체 승차로 본 참고값) · 서울 전역 해마다 ${sign(e.trend_pct_per_year)}</p></div>
      <div><h4>거점별 예상 심야 수요 (역 1km, 건/일)</h4>
        ${m.hubs.slice(0, 8).map((h) => `<div class="hbar ${h.hub.startsWith("동대문") ? "cov" : ""}"><span>${h.rank}. ${esc(h.hub.split("·")[0])}</span><i style="width:${Math.round(100 * h.forecast_per_day / hmx)}%"></i><em>${n(h.forecast_per_day)}</em></div>`).join("")}
        <p class="note">동대문은 서울 20개 거점 가운데 <b>${(m.hubs.find((h) => h.hub.startsWith("동대문")) || {}).rank}번째</b>예요. 같은 모형으로 다음 거점을 고를 수 있어요.</p></div>
    </div>
    <table class="dm-t lv"><tr><th>동대문 새벽 1~3시 승차 (건/일)</th><th>적음</th><th>보통</th><th>많음</th></tr>
      <tr><td>기획안 기준 (${m.data.plan_months ? ym(m.data.plan_months[0]) + "~ " + m.data.plan_n_months : 30}개월 월평균)</td><td>${n(lv.old_boardings.low)}</td><td>${n(lv.old_boardings.normal)}</td><td>${n(lv.old_boardings.high)}</td></tr>
      <tr><td>모형이 본 앞으로 12개월 (날짜별)</td><td>${n(lv.model_boardings.low)}</td><td>${n(lv.model_boardings.normal)}</td><td>${n(lv.model_boardings.high)}</td></tr>
      <tr><td>셔틀 신청으로 환산</td><td>${lv.model_requests.low}</td><td>${lv.model_requests.normal}</td><td>${lv.model_requests.high}</td></tr></table>
    ${m.workplace_share ? `<p class="note">승차 지점별 신청 비중은 동대문 20개 정류소 각각의 예측 승차를 가까운 승차 지점에 나눠 정했어요: ${Object.entries(m.workplace_share).map(([k, x]) => `${esc((WP(k) || {}).name || k)} <b>${Math.round(x * 100)}%</b>`).join(" · ")}</p>` : ""}
    ${dmAssume(m, n)}
    <p class="muted small">편성은 모형이 본 보통 날 승차에 전환율 4.25%를 곱한 <b>${m.plan_base}건</b>을 기준으로 둡니다(적음 ${Math.round(lv.model_requests.low)} · 많음 ${Math.round(lv.model_requests.high)}건, 예선 기획안은 53건).</p>`;
  const ap = $("#dm-apply");
  if (ap) ap.onclick = () => { C.level = t.level; document.querySelectorAll("#level button").forEach((x) => x.classList.toggle("on", x.dataset.level === C.level)); load(); renderDemandModel(); toast(`수요 수준을 '${LV_KO[t.level]}'으로 바꿨어요`); };
}

/* 운행 조건 바꿔 보기: 백그라운드 계산을 기다렸다가 표로 */
/* 운행 조건 비교: 최소 탑승 인원 × 하루 예산 (계산이 수십 초 걸려 백그라운드에서 받음) */
async function loadSens() {
  const box = $("#sens"); if (!box) return; clearTimeout(C.sensT);
  let r; try { r = await API.get("/api/admin/sensitivity?level=" + C.level + "&basis=" + C.basis); } catch (e) { box.innerHTML = `<p class="muted small">계산하지 못했어요: ${esc(e.message)}</p>`; return; }
  if (r.status === "running") {
    box.innerHTML = `<p class="muted small">조건 ${r.total}가지를 계산하는 중이에요 (${r.done}/${r.total}) · 1분 안팎 걸려요</p>`;
    C.sensT = setTimeout(loadSens, 3000); return;
  }
  if (r.status === "error") { box.innerHTML = `<p class="muted small">계산하지 못했어요: ${esc(r.error || "")}</p>`; return; }
  const cell = (m, b) => r.rows.find((x) => x.min_riders === m && x.budget === b);
  box.innerHTML = `<table class="sens-t"><tr><th class="r">최소 인원 · 예산</th>${r.budgets.map((b) => `<th>${b / 10000}만 원</th>`).join("")}</tr>` +
    r.min_riders.map((m) => `<tr><th class="r">${m}명</th>${r.budgets.map((b) => {
      const c = cell(m, b); if (!c || !c.served) return `<td class="none">운행 없음</td>`;
      const cur = m === r.current.min_riders && b === r.current.budget;
      const cheaper = c.taxi_total && c.cost <= c.taxi_total;
      return `<td class="${cur ? "cur" : ""}"><b>${c.served}명 · ${c.trips}회</b><br><small>회당 ${c.per_run}명 · 1인 ${c.cost_per_rider.toLocaleString()}원</small><br><small class="${cheaper ? "good" : ""}">택시 합 대비 ${c.taxi_total ? (cheaper ? "더 쌈" : `+${Math.round(100 * (c.cost - c.taxi_total) / c.taxi_total)}%`) : "-"} · 자치구 1인 ${(c.district_per_rider || 0).toLocaleString()}원</small></td>`;
    }).join("")}</tr>`).join("") + `</table><p class="muted small">굵은 테두리가 지금 설정이에요. 최소 인원을 올리면 회당 탑승은 늘지만 태우는 사람은 줄어요. 신청 ${r.total_applications}건 · ${r.finished_at || ""} 계산</p>`;
}
/* 여러 번 돌린 평균(가상 신청 6번씩, 편성 엔진 그대로, 2026-12-18). 근로자 요금·상인회 1인 6,050원은 그대로 둔 계산 */
const STAGES = [
  { name: "실증", apps: 58, min: 2, per_run: 2.5, per_rider: 18142, district: 7627, cover: 67 },
  { name: "확대", apps: 116, min: 4, per_run: 4.6, per_rider: 11553, district: 1173, cover: 47 },
  { name: "지원 없이 운영", apps: 174, min: 5, per_run: 5.8, per_rider: 9226, district: 0, cover: 34 },
];
function renderStages() {
  const box = $("#stages"); if (!box || !C.dash) return;
  const p = C.dash.plans.find((x) => x.plan_id === C.sel) || C.dash.plans[0], sp = p && p.split;
  const now = sp && sp.riders ? sp.per_run : null, goal = STAGES[STAGES.length - 1];
  box.innerHTML = `<table class="stage-t"><tr><th>단계</th><th>하루 신청</th><th>최소 인원</th><th>회당 탑승</th><th>1인 운행비</th><th>자치구 1인</th><th>셔틀 필요 중 탑승</th></tr>${STAGES.map((g, i) =>
    `<tr class="${i === STAGES.length - 1 ? "goal" : ""}"><td><b>${g.name}</b></td><td>${g.apps}건</td><td>${g.min}명</td><td>${g.per_run}명</td><td>${g.per_rider.toLocaleString()}원</td><td><b>${g.district ? g.district.toLocaleString() + "원" : "0원"}</b></td><td>${g.cover}%</td></tr>`).join("")}</table>
    ${now != null ? `<div class="stage-now">지금 고른 운행안(모의 1회)은 회당 <b>${now}명</b>, 자치구 1인 <b>${sp.district_per_rider.toLocaleString()}원</b>이에요. 지원 없이 운영하려면 회당 <b>${goal.per_run}명</b>, 지금보다 <b>${Math.max(0, goal.per_run - now).toFixed(1)}명</b> 더 태워야 해요.</div>` : ""}
    <p class="muted small">단계마다 가상 신청을 6번 새로 뽑아 앱의 편성 엔진으로 돌린 평균이에요(모의 결과, 현장 확인 전). 근로자 요금과 상인회 1인 분담(6,050원)은 그대로 둔 계산이에요. 마지막 단계는 신청이 지금의 약 3배일 때예요.</p>`;
}

function renderPot() {
  const p = C.dash.potential, box = $("#pot"); if (!box) return;
  if (!p || !p.ok) { box.innerHTML = `<p class="muted">생활이동 자료가 없어요</p>`; return; }
  const mx = Math.max(...p.modes.map((m) => m.per_day)), bus = p.modes.find((m) => m.mode === "일반버스"), car = p.modes.find((m) => m.mode === "차량");
  const gmx = Math.max(...p.top_gu.map((g) => g.per_day));
  const pop = (p.population?.dongs || []).slice().sort((a, b) => a.change - b.change);
  const pmx = Math.max(1, ...pop.map((d) => Math.abs(d.change)));
  box.innerHTML = `<div class="pot-grid">
    <div><h4>수단별 하루 통행</h4>${p.modes.map((m) => `<div class="hbar ${m.mode === "일반버스" ? "bus" : m.mode === "차량" ? "car" : ""}"><span>${m.mode}</span><i style="width:${Math.round(100 * m.per_day / mx)}%"></i><em>${m.per_day.toLocaleString()}</em></div>`).join("")}
      <p class="note">차량(택시 포함)으로 떠나는 통행이 하루 약 <b>${car.per_day.toLocaleString()}건</b>으로, 일반버스(${bus.per_day.toLocaleString()}건)의 <b>${(car.per_day / bus.per_day).toFixed(1)}배</b>예요. 셔틀이 택시비를 대신할 수 있는 잠재 수요예요.</p></div>
    <div><h4>도착 구 (걷기 제외, 상위 10곳)</h4>${p.top_gu.map((g) => `<div class="hbar ${g.covered ? "cov" : ""}"><span>${g.gu.replace("인천광역시 ", "인천 ")}</span><i style="width:${Math.round(100 * g.per_day / gmx)}%"></i><em>${Math.round(g.share * 100)}%</em></div>`).join("")}
      <p class="note">초록은 지금 잇는 심야버스(${Object.keys(p.lines).join("·")})가 지나는 구예요. 이 구들로 가는 통행이 전체의 <b>${Math.round(p.covered_share * 100)}%</b>예요. 빠진 큰 방향은 ${p.top_gu.filter((g) => !g.covered).slice(0, 2).map((g) => g.gu).join("·")}이에요.</p></div>
    <div><h4>0시 → 4시 생활인구 변화</h4>${pop.map((d) => `<div class="hbar ${d.change < 0 ? "car" : ""}"><span>${d.dong}</span><i style="width:${Math.round(100 * Math.abs(d.change) / pmx)}%"></i><em>${d.change > 0 ? "+" : ""}${d.change.toLocaleString()}</em></div>`).join("")}
      <p class="note">상가가 많은 동(광희동·종로5·6가동)에서 밤사이 사람이 빠져나가요. 주거지가 많은 창신2·3동은 거의 그대로예요.</p></div>
  </div><p class="muted small">${p.ym.slice(0, 4)}년 ${+p.ym.slice(4)}월 하루 평균 · 출발: 종로5·6가·창신1~3·광희·을지로동</p>`;
}

async function load(keepSel = false) {
  const seq = (C.loadSeq = (C.loadSeq || 0) + 1), level = C.level + "&basis=" + C.basis;
  document.body.classList.add("loading");
  const [dash, pubRes] = await Promise.all([API.get("/api/admin/dashboard?level=" + level), API.get("/api/admin/published")]);
  if (seq !== C.loadSeq) return;   // 그 사이 수요 수준을 다시 눌렀으면 늦게 온 옛 결과는 버림
  document.body.classList.remove("loading");
  C.dash = dash; C.pub = pubRes; renderNewApps();
  loadCopilot(seq, level);
  const plans = C.dash.plans;
  if (!keepSel || !plans.find((p) => p.plan_id === C.sel)) C.sel = (plans.find((p) => p.recommended) || plans[0]).plan_id;
  C.view = C.sel; C.focus = null;
  render();
  if (C.tab === "analysis") renderPot();
  loadSens();
}
async function loadCopilot(seq, level) {
  if (C.dash.engines.copilot?.stub || /AI 요약/.test(JSON.stringify(C.dash.copilot.evidence || []))) return;
  $("#cp-time").innerHTML = `${C.dash.copilot.updated_at} 업데이트<span class="cp-wait">AI 요약 쓰는 중…</span>`;
  try {
    const b = await API.get("/api/admin/copilot?level=" + level);
    if (seq !== C.loadSeq) return;
    C.dash.copilot = b;
    $("#cp-time").textContent = b.updated_at + " 업데이트";
    $("#cp-list").innerHTML = b.bullets.map((x) => `<li>${esc(x)}</li>`).join("");
  } catch { $("#cp-time").textContent = C.dash.copilot.updated_at + " 업데이트"; }
}

/* 회차(차 한 대가 도는 한 번)마다 다른 색 */
const TRIP_COLORS = ["#0F9F6E", "#E8590C", "#7048E8", "#D6336C", "#1C7ED6", "#B08800", "#343A40", "#8B5A2B", "#C92A2A", "#0C8599"];   // 서로 잘 구분되는 색(초록·청록처럼 비슷한 색은 쓰지 않음)
const tripColor = (i) => TRIP_COLORS[i % TRIP_COLORS.length];
const tripLast = (t) => ([...t.stops].reverse().find((x) => !x.board?.length) || {}).name || "";
const tripName = (t, i) => `${i + 1}회차 ${t.depart} · ${t.riders.length}명`;

function render() {
  const d = C.dash, s = d.summary, m = C.meta;
  $("#date-label").textContent = `${d.service_date_label} · ${m.service.area}`;
  const skip = (s.walk_better || 0) + (s.bus_better || 0);
  $("#h-total").textContent = (skip ? `${s.requested}명 · 셔틀 ${s.total}명` : s.total + "명") + ` · 앱 ${s.worker_all ?? s.worker}건`;
  $("#h-total").parentElement.title = skip ? `버스·걷기로 충분한 ${skip}명은 셔틀 편성에서 빼요` : "";
  const hrs = m.service.service_hours || ["01:00", "03:30"];
  $("#hours-a").value = hrs[0]; $("#hours-b").value = hrs[1];
  $("#h-budget").textContent = m.policy.daily_budget.toLocaleString() + "원";
  $("#h-fleet").textContent = m.vehicles.map((v) => `${v.name.split(" ")[0]} ${v.count}`).join(" · ");
  const anyStub = Object.values(d.engines).some((e) => e.stub);
  // (가정값 표시 칩은 화면에서 뺌)
  const ai = d.engines.parser;
  $("#ai-box").innerHTML = `<b>AI 귀가비서</b><span class="${ai.stub ? "s" : "c"}">${ai.stub ? "규칙 기반으로 답하는 중" : esc(ai.label || "AI 연결됨")}</span>
    <button type="button" class="llm-check" id="llm-check">AI 연결 확인</button><div id="llm-out"></div>
    <b style="margin-top:12px">버스 도착 정보</b><span class="muted small">근로자 귀가 안내의 첫 버스 대기를 당일 도착 정보로 맞춰요</span>
    <button type="button" class="llm-check" id="arr-check">도착 정보 확인</button><div id="arr-out"></div>`;

  // 시간대별
  const max = Math.max(1, ...s.by_slot.map((x) => x.count)); const peak = s.by_slot.reduce((a, b) => (b.count > a.count ? b : a), { count: -1 });
  $("#bars").innerHTML = s.by_slot.map((x) => `<div class="bar ${x === peak ? "peak" : ""}"><b>${x.count}명</b><i style="height:${(x.count / max) * 120 + 4}px"></i></div>`).join("")

  let xl = $("#bar-x"); if (!xl) { xl = document.createElement("div"); xl.id = "bar-x"; xl.className = "bar-x"; $("#bars").after(xl); }
  xl.innerHTML = s.by_slot.map((x) => `<span title="${x.label}">${x.label.split(/[~\-–]/)[0].trim()}</span>`).join("");
  let bn = $("#bar-note"); if (!bn) { bn = document.createElement("p"); bn.id = "bar-note"; bn.className = "bar-note"; xl.after(bn); }
  bn.textContent = "퇴근 시각부터 30분 단위";
  const dmax = Math.max(1, ...s.by_destination.map((x) => x.count));
  $("#dests").innerHTML = s.by_destination.map((x) => `<div class="drow"><div class="t"><span>${esc(x.name.replace(" 방면", ""))} <span class="muted small">${x.route}</span></span><b>${x.count}명</b></div><div class="track"><i style="width:${(x.count / dmax) * 100}%"></i></div></div>`).join("");
  const ha = s.by_home_area.slice(0, 8), hmax = Math.max(1, ...ha.map((x) => x.count));
  const hsuffix = (g) => (g === "서울 외" || g.endsWith("구") ? g : g + "구");
  if ($("#home-areas")) $("#home-areas").innerHTML = ha.length ? ha.map((x) => `<div class="drow"><div class="t"><span>${esc(hsuffix(x.area))}</span><b>${x.count}명${x.worker ? ` <span class="src-w small">앱 ${x.worker}</span>` : ""}</b></div><div class="track"><i style="width:${(x.count / hmax) * 100}%;background:#7B61FF"></i></div></div>`).join("")
    : `<p class="muted small">아직 집 지역을 적은 신청이 없어요</p>`;
  const est = d.destination_estimate;
  if ($("#home-note")) $("#home-note").textContent = `예측 신청의 집 지역은 추정값이에요 · 근거: ${est.label}. 앱 신청자는 직접 고른 값.`;
  $("#wp-foot").innerHTML = `참여 사업장 : ${s.by_workplace.map((w) => `${esc(w.name.replace(/ \S+층$| B1$/, ""))} ${w.count}`).join(" · ")}<br>앱 신청 <b class="src-w">${s.worker}건</b> + ${C.meta.engines.demand.stub ? "가상" : "예측"} 신청 ${s.synthetic}건 · 수요 수준 ${s.level_label}`;
  document.querySelectorAll("#level button").forEach((b) => b.classList.toggle("on", b.dataset.level === C.level));

  const sn = $("#sim-note");
  const skipN = (s.worker_all ?? s.worker) - s.worker;   // 버스·걷기로 충분해 셔틀 편성에서 뺀 앱 신청
  if (sn) sn.innerHTML = s.basis === "real"
    ? `<b>실제 신청</b> 오늘 앱으로 들어온 신청 ${s.worker_all ?? s.worker}건 가운데 셔틀이 필요한 ${s.worker}건만으로 만든 편성이에요${skipN > 0 ? ` (버스·걷기로 충분한 ${skipN}건은 뺐어요)` : ""}. 예측 신청은 넣지 않았고, 비용·분담·택시 합도 이 실제 신청자 기준이에요.`
    : `<b>모의 1회</b> 오늘 앱 신청 ${s.worker_all ?? s.worker}건과 예측 신청 ${s.synthetic}건(수요 수준 ${esc(s.level_label)})으로 만든 하룻밤 편성이에요. 예측 신청은 뽑을 때마다 조금씩 달라서, 여러 번 돌린 평균은 아래 '자치구 지원을 줄여 가는 단계'에 있어요.`;
  // 코파일럿
  $("#cp-time").textContent = d.copilot.updated_at + " 업데이트";
  $("#cp-list").innerHTML = d.copilot.bullets.map((b) => `<li>${esc(b)}</li>`).join("");

  // 게시 상태
  const pub = C.pub.published;
  const pubHere = pub && pub.level === C.level && (pub.basis || "mixed") === C.basis ? pub : null;
  const ban = $("#pub-banner");
  if (pub) {
    ban.classList.remove("hidden");
    ban.innerHTML = `✓ ${pub.published_at}에 ${esc(pub.plan.title)}으로 운행을 확정했어요 (수요 수준 ${(C.meta.demand_levels[pub.level] || {}).label || "보통"} · ${BASIS_KO[pub.basis] || "예측 포함"} 기준, 배정 ${pub.plan.served}명 · 미편성 ${pub.plan.unassigned.length}명). 이후 들어온 신청은 다시 확정해야 반영돼요.<button class="btn btn-line btn-sm" id="unpub">확정 취소</button>`;
    $("#unpub").onclick = async () => { await API.post("/api/admin/unpublish"); toast("운행 확정을 취소했어요"); load(true); };
  } else ban.classList.add("hidden");

  renderPlans();
  renderStages();
  drawMap();
  renderDetail(d.plans.find((p) => p.plan_id === C.sel));
  renderCands(d.plans, d.plans.find((p) => p.plan_id === C.sel));
}

const BASIS_KO = { mixed: "예측 포함", real: "실제 신청만", forecast: "예측만" };
/* 회차 인원을 실제 신청·예측으로 나눠 적고, 실제 신청이 최소 인원에 못 미치면 표시 */
function riderMix(t) {
  if (t.real_riders == null) return "";
  const s = C.dash.summary, short = s.basis === "mixed" && s.real_shuttle > 0 && t.real_short;
  return ` (실제 ${t.real_riders} · 예측 ${t.forecast_riders})${short ? ` <em class="real-short">${t.real_riders ? "실제 신청 부족" : "실제 신청 없음"}</em>` : ""}`;
}
function renderBasis() {
  const s = C.dash.summary, min = C.meta.policy.min_riders_per_run || 2;
  document.querySelectorAll("#basis button").forEach((b) => b.classList.toggle("on", b.dataset.basis === C.basis));
  const head = `셔틀이 필요한 실제 신청 ${s.real_shuttle}건 · 예측 ${s.forecast_shuttle}건.`;
  $("#basis-note").textContent = C.basis === "mixed"
    ? `${head} ${s.replaced ? `실제 신청이 예측 승객 ${s.replaced}명을 대신했어요. ` : ""}신청이 들어올 때마다 경로를 다시 계산해요. 예측 승객은 차량과 예산을 미리 잡는 용도예요.`
    : C.basis === "real" ? `${head} 실제 신청자만 편성해요. 실제 인원이 ${min}명에 못 미치는 회차는 운행하지 않고, 그 신청자는 미편성 안내(버스·택시)를 받아요.`
    : `${head} 예측 승객만으로 편성한 결과예요. 실제 신청은 넣지 않았어요.`;
}

function renderPlans() {
  renderBasis();
  const d = C.dash, m = C.meta, pub = C.pub.published, pubHere = pub && pub.level === C.level && (pub.basis || "mixed") === C.basis ? pub : null;
  const selP = d.plans.find((p) => p.plan_id === C.sel) || d.plans[0];
  const bud = selP.budget || m.policy.daily_budget;   // 예산별 비교 안은 그 안의 예산 기준
  $("#h-budget").textContent = `${bud.toLocaleString()}원 · 사용 ${Math.round(100 * selP.total_cost / bud)}%`;
  $("#plans").innerHTML = d.plans.map((p) => `<button class="plan ${p.plan_id === C.sel ? "on" : ""}" data-plan="${p.plan_id}">
      <div class="t">${esc(p.title)} ${p.recommended ? '<span class="rec-badge">추천</span>' : ""} ${pubHere && pubHere.plan.plan_id === p.plan_id ? '<span class="pub-badge">확정됨</span>' : ""}</div>
      <p>${esc(p.description)}</p>
      <div class="m"><span>비용<b>${manwon(p.total_cost)}</b></span><span>지원<b>${p.served}명</b></span><span>${p.kind === "direct" ? "환승 대기" : "평균 환승 대기"}<b>${p.kind === "direct" ? "0분" : "약 " + Math.round(p.avg_transfer_wait_min) + "분"}</b></span></div>
      <div class="m2">편성률 ${Math.round((p.metrics.fill_rate || 0) * 100)}% · 회차 ${p.trips.length}개 · 예산의 ${Math.round(p.budget_ratio * 100)}% · 미편성 ${p.unassigned.length}명${p.metrics.candidates ? ` · 후보 ${p.metrics.candidates}개 비교` : ""}${p.metrics.cost_per_rider ? ` · 1인당 ${p.metrics.cost_per_rider.toLocaleString()}원` : ""}</div>${p.split && p.split.riders ? `<div class="m2">회당 평균 ${p.split.per_run}명 · 같은 사람들 택시 합 ${p.split.taxi_total.toLocaleString()}원 · 자치구 1인 ${p.split.district_per_rider.toLocaleString()}원</div>` : ""}</button>`).join("");
  const sel = selP;
  $("#publish").textContent = `${sel.title.split(" · ")[0]}로 운행 확정 · 신청자 알림 발송`;
  $("#publish").disabled = sel.served === 0;
  document.querySelectorAll("#view-toggle button").forEach((b) => { b.classList.toggle("on", b.dataset.view === C.view.split("@")[0]); b.style.display = d.plans.filter((p) => !String(p.plan_id).includes("@")).length > 1 && d.plans.some((p) => p.plan_id === b.dataset.view) ? "" : "none"; });
}

// 수준별 후보 비교표 (제안서: 출발시각 6 × 승차 지점 2 × 유형 2 = 24개)
function renderCands(plans, sel) {
  const rows = plans.flatMap((p) => (p.metrics.candidate_table || []).map((r) => ({ ...r, plan: p.plan_id })));
  if (!$("#cands")) return;
  if (!rows.length) { $("#cands").innerHTML = ""; return; }
  rows.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0) || a.point.localeCompare(b.point) || a.plan.localeCompare(b.plan));
  $("#cands").innerHTML = `<h3 class="cand-h">후보 ${rows.length}개 비교 <span class="muted small">출발시각 ${new Set(rows.map((r) => r.time)).size} × 승차 지점 ${new Set(rows.map((r) => r.point_id)).size} × 유형 ${new Set(rows.map((r) => r.type)).size} · 수요 수준 ${esc(C.dash.summary.level_label)}</span></h3>
  <table class="cand-table"><tr><th>출발</th><th>승차 지점</th><th>유형</th><th>탈 수 있는 신청</th><th>배정</th><th>비용</th><th>결과</th></tr>${rows.map((r) => `<tr class="${r.plan === sel.plan_id ? "cur" : "other"}${r.trips ? " on" : ""}"><td>${r.time}</td><td>${esc(r.point)}</td><td>${r.type}</td><td>${r.riders}명</td><td>${r.assigned ? r.assigned + "명" : "-"}</td><td>${r.cost ? r.cost.toLocaleString() + "원" : "-"}</td><td>${r.trips ? `<span class="pill pill-green">편성${r.trips > 1 ? ` ${r.trips}대` : ""}</span>` : `<span class="muted">${esc(r.status)}</span>`}</td></tr>`).join("")}</table>`;
}

/* 회차 선: 하나를 누르면 그 회차를 앞으로 올리고(둘레 투명 버퍼), 나머지는 흐리게 */
function drawTrips(m, plan) {
  const f = C.focus;
  const order = plan.trips.map((t, i) => i).sort((a, b) => (a === f) - (b === f));   // 강조 회차를 마지막(맨 위)에
  order.forEach((i) => {
    const t = plan.trips[i], on = f === i, dim = f != null && !on;
    m.line(t.path, { color: tripColor(i), weight: on ? 7 : 5, dashed: t.kind === "direct" && plan.kind !== "direct", opacity: dim ? .25 : 1,
                     halo: on, z: on ? 10 : 1, onClick: () => focusTrip(on ? null : i) });
  });
}
/* 회차 출발 지점: 같은 곳에서 떠나는 회차는 한 표시로 묶어 번호를 붙임 */
const dist = (a, b) => { const dy = (a[0] - b[0]) * 111000, dx = (a[1] - b[1]) * 111000 * Math.cos(a[0] * Math.PI / 180); return Math.hypot(dx, dy); };
function drawStarts(m, plan) {
  const by = new Map();
  plan.trips.forEach((t, i) => { if (C.focus != null && C.focus !== i) return; const c = t.path?.[0] || t.stops?.[0]?.coord; if (!c) return;
    const k = c.map((x) => x.toFixed(4)).join(","); if (!by.has(k)) by.set(k, { c, ids: [] }); by.get(k).ids.push(i); });
  // 상가 이름표가 모인 출발 지점 바로 위는 가려지므로, 회차 번호는 출발 뒤 약 1km 지점 선 위에 붙임
  plan.trips.forEach((t, i) => {
    if (C.focus != null && C.focus !== i) return;
    const p = t.path || []; if (p.length < 2) return;
    let acc = 0, at = p[p.length - 1];
    for (let k = 1; k < p.length; k++) { acc += dist(p[k - 1], p[k]); if (acc >= 1000) { at = p[k]; break; } }
    m.label(at, `<span class="start-tag"><i style="background:${tripColor(i)}">${i + 1}</i></span>`, "num");
  });
  void by;
}
function focusTrip(i) {
  C.focus = i; drawMap(true);
  document.querySelectorAll("#trips .trip").forEach((el, k) => el.classList.toggle("focus", k === i));
}
$("#trips").addEventListener("click", (e) => { const d = e.target.closest("[data-ti]"); if (d) focusTrip(+d.dataset.ti === C.focus ? null : +d.dataset.ti); });
$("#map-legend").addEventListener("click", (e) => { const d = e.target.closest("[data-trip]"); if (!d) return; const v = d.dataset.trip; focusTrip(v === "all" || +v === C.focus ? null : +v); });

function drawMap(keepView = false) {
  const m = C.map, d = C.dash, plan = d.plans.find((p) => p.plan_id === C.view) || d.plans[0];
  const meta = C.meta, s = d.summary;
  m.clear(); const paths = [meta.shuttle_loop_path];
  if (plan.kind !== "direct") {
    plan.bus_paths.forEach((b) => { m.line(b.path, { color: "#2F5BEA", weight: 5 }); paths.push(b.path); });
    if (plan.trips.length) drawTrips(m, plan);
    else m.line(meta.shuttle_loop_path, { color: "#0F9F6E", weight: 4, opacity: .4 });
    m.dot(meta.hub.coord, "blue"); m.label(meta.hub.coord, `DDP 환승 · ${[...new Set(plan.bus_paths.map((b) => b.route))].join("/") || "심야버스"}`, "o-se");
  } else {
    drawTrips(m, plan); plan.trips.forEach((t) => paths.push(t.path));
    if (!plan.trips.length) m.line(meta.shuttle_loop_path, { color: "#0F9F6E", weight: 4, opacity: .4 });
  }
  plan.trips.forEach((t) => t.stops.forEach((x) => { if (String(x.point_id).startsWith("drop-") && x.coord) { m.dot(x.coord, "gray"); paths.push([x.coord]); } }));
  meta.pickup_points.forEach((p) => m.dot(p.coord, p.temporary ? "temp" : ""));
  const dir = { jonghap: "o-nw", pyeonghwa: "o-ne", migliore: "o-l", doota: "o-r" };
  const top = s.by_workplace.reduce((a, b) => (b.count > a.count ? b : a));
  s.by_workplace.forEach((w) => { const wp = WP(w.id); if (w.count) m.label(wp.coord, `${wp.name.replace(/ \S+층$| B1$/, "")} ${w.count}명`, (w === top ? "green " : "dark ") + (dir[w.id] || "")); });
  s.by_destination.forEach((x) => { const dd = DEST(x.id); m.dot(dd.coord, "gray"); m.label(dd.coord, `${dd.name.replace(" 방면", "").split(" · ")[0]} 방면 ${x.count}명`, { euljiro: "o-sw", wangsimni: "o-b", sinseol: "o-r" }[x.id] || ""); });
  drawStarts(m, plan);
  if (!keepView) m.fit(paths.concat(s.by_destination.map((x) => [DEST(x.id).coord])), [70, 90]);
  const lg = $("#map-legend");
  lg.hidden = !plan.trips.length;
  lg.innerHTML = (C.focus != null ? `<div class="lg-all" data-trip="all">전체 회차 보기</div>` : "") + plan.trips.map((t, i) => `<div data-trip="${i}" title="마지막 하차: ${esc(tripLast(t))}" class="${C.focus === i ? "on" : C.focus != null ? "dim" : ""}"><i class="${t.kind === "direct" && plan.kind !== "direct" ? "dash" : ""}" style="background:${tripColor(i)};color:${tripColor(i)}"></i>${esc(tripName(t, i))}</div>`).join("")
    + (plan.kind !== "direct" && plan.bus_paths.length ? `<div><i style="background:#2F5BEA"></i>심야버스(환승)</div>` : "");
}

function renderDetail(plan, tripsEl = $("#trips"), unEl = $("#unassigned")) {
  const apps = Object.fromEntries(C.dash.applications.map((a) => [a.id, a]));
  if (tripsEl.id === "trips") $("#detail-title").textContent = `${plan.title} 상세`;
  tripsEl.innerHTML = plan.trips.length ? plan.trips.map((t, i) => `<div class="trip${C.focus === i ? " focus" : ""}" data-ti="${i}"><div class="h"><i class="sw" style="background:${tripColor(i)}"></i><b>${t.depart} 출발 · ${esc(t.vehicle_name)}</b><span>${t.riders.length}명${riderMix(t)} · ${t.cost.toLocaleString()}원 · 1인 평균 요금 ${(t.fare_avg ?? t.fare_per_rider).toLocaleString()}원</span></div>
      <ol>${t.stops.map((s) => `<li><em>${s.time}</em><span>${esc(s.name)}</span><span class="muted">${s.board.length ? "승차 " + s.board.length + "명" : (t.kind === "direct" ? "하차" : "환승 하차")}</span></li>`).join("")}</ol>
      ${t.transfers.length ? `<div style="margin-top:6px">${Object.entries(t.transfers.reduce((a, x) => { const k = `${routeLabel(x.route)} ${x.bus_time}`; (a[k] = a[k] || { n: 0, w: x.wait_min }).n++; return a; }, {})).map(([k, v]) => `<span class="tr-chip">${k} · ${v.n}명 · 대기 ${v.w}분</span>`).join("")}</div>` : ""}</div>`).join("")
    : `<div class="empty">편성된 회차가 없어요</div>`;
  const byReason = {}; plan.unassigned.forEach((u) => (byReason[u.reason_code] = byReason[u.reason_code] || []).push(u));
  unEl.innerHTML = `<h3>미편성 ${plan.unassigned.length}명</h3>` + (plan.unassigned.length ?
    `<div class="reason-sum">${Object.entries(byReason).map(([k, v]) => `<span class="pill pill-gray">${esc(v[0].reason.split("(")[0].replace(/(에|이|가)? ?못 미쳐.*| 정원.*/, ""))} ${v.length}</span>`).join("")}</div>` +
    plan.unassigned.map((u) => { const a = apps[u.application_id]; return `<div class="un-row"><b class="${a?.source === "worker" ? "src-w" : "src-s"}">${u.application_id}</b><span>${a ? `${esc(WP(a.workplace_id).name)} ${a.ready_time} → ${esc(a.place?.name || DEST(a.destination_id).name.replace(" 방면", ""))}<br>` : ""}<span class="muted">${esc(u.reason)}</span></span></div>`; }).join("")
    : `<div class="empty">모든 신청이 배정됐어요</div>`);
}

$("#plans").addEventListener("click", (e) => { const b = e.target.closest("[data-plan]"); if (b) { C.sel = C.view = b.dataset.plan; C.focus = null; renderPlans(); renderStages(); drawMap(); renderDetail(C.dash.plans.find((p) => p.plan_id === C.sel)); } });
$("#view-toggle").addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) { C.view = b.dataset.view; C.focus = null; document.querySelectorAll("#view-toggle button").forEach((x) => x.classList.toggle("on", x === b)); drawMap(); } });
$("#basis").addEventListener("click", (e) => { const b = e.target.closest("[data-basis]"); if (b && b.dataset.basis !== C.basis) { C.basis = b.dataset.basis; load(); } });
$("#level").addEventListener("click", (e) => { const b = e.target.closest("[data-level]"); if (b) { C.level = b.dataset.level; document.querySelectorAll("#level button").forEach((x) => x.classList.toggle("on", x === b)); load(); } });
$("#recalc").addEventListener("click", async () => { await load(true); toast("최신 신청으로 다시 계산했어요"); });
$("#evidence").addEventListener("click", () => {
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal"><h3>코파일럿 근거</h3><table>${C.dash.copilot.evidence.map((e) => `<tr><th style="width:110px">${esc(e.label)}</th><td>${esc(e.value)}</td></tr>`).join("")}</table>
    <p class="muted small">심야버스 시각은 서울시 첫·막차(OA-15334), 정류소 좌표는 OA-15067 기준이에요. 차량 단가는 9인승 승합 기사 포함 시세 기준이에요.</p><button class="btn btn-line btn-sm">닫기</button></div>`;
  bg.onclick = (e) => { if (e.target === bg || e.target.tagName === "BUTTON") bg.remove(); };
  document.body.appendChild(bg);
});
$("#publish").addEventListener("click", async () => {
  const p = C.dash.plans.find((x) => x.plan_id === C.sel);
  const btn = $("#publish"); if (btn.dataset.busy) return; btn.dataset.busy = "1"; btn.disabled = true;   // 두 번 눌러 두 번 게시되지 않게
  try {
    const r = await API.post("/api/admin/publish", { level: C.level, plan_id: C.sel, basis: C.basis });
    toast(r.sandbox ? `${p.title} 운행 확정 · 배정 ${r.plan.served}명, 미편성 ${r.plan.unassigned.length}명 (체험용 콘솔이라 알림은 보내지 않아요)`
      : `${p.title} 운행 확정 · 배정 ${r.plan.served}명, 미편성 ${r.plan.unassigned.length}명에게 알림을 보냈어요`);
    await load(true);
  } catch (e) { if (!e.quiet) toast("운행을 확정하지 못했어요. " + (e.message || "")); }
  finally { delete btn.dataset.busy; btn.disabled = false; }
});
async function doReset() {
  const sb = isSandbox();
  if (!confirm(sb ? "이 콘솔을 처음 상태로 되돌릴까요? 여기서 한 운행 확정·탑승 기록만 지워지고, 실제 신청과 다른 사람의 화면은 그대로예요." : "앱 신청·운행 확정·탑승 기록을 모두 지울까요?")) return;
  try { await API.post("/api/admin/reset"); toast(sb ? "이 콘솔을 처음 상태로 되돌렸어요" : "오늘 기록을 초기화했어요"); load(true); } catch (e) { if (!e.quiet) toast(e.message || "초기화하지 못했어요"); }
}
$("#reset").addEventListener("click", doReset);
/* 체험용 콘솔 안내: 비밀번호 없이 열면 접속자마다 따로 움직임. 신청 내역은 실제 그대로, 여기서 누른 결과는 나만 봄 */
function isSandbox() { return !!(C.pub && C.pub.mode && C.pub.mode.sandbox); }
function renderMode() {
  const m = C.pub && C.pub.mode, el = $("#mode-bar"); if (!m || !el) return;
  const key = m.sandbox ? "sb" : (m.password && adminToken() ? "op" : "");
  if (el.dataset.k === key) return; el.dataset.k = key;
  el.classList.toggle("hidden", !key); el.classList.toggle("op", key === "op");
  if (key === "sb") el.innerHTML = `<span><b>체험용 콘솔</b>신청 내역은 실제 신청 그대로예요. 여기서 운행을 확정하거나 되돌려도 실제 신청자와 다른 사람의 화면에는 영향이 없어요.</span><button class="btn btn-line btn-sm" id="mode-reset">처음으로 되돌리기</button><button class="link" id="mode-login">운영자 로그인</button>`;
  else if (key === "op") el.innerHTML = `<span><b>운영자</b>실제 신청 기록을 다루고 있어요. 운행을 확정하면 신청자에게 알림이 나가요.</span><button class="link" id="mode-logout">체험용 콘솔로</button>`;
  const on = (id, fn) => { const b = $(id); if (b) b.onclick = fn; };
  on("#mode-reset", doReset);
  on("#mode-login", async () => { if (await adminLogin()) location.reload(); else toast("운영자로 들어가지 못했어요"); });
  on("#mode-logout", () => { adminLogout(); location.reload(); });
  $("#reset-h").textContent = m.sandbox ? "처음으로 되돌리기" : "오늘 기록 초기화";
  $("#reset").textContent = m.sandbox ? "처음으로 되돌리기" : "오늘 기록 초기화";
  $("#reset-p").textContent = m.sandbox ? "이 콘솔에서 한 운행 확정·탑승 기록만 지워요. 실제 신청과 다른 사람의 화면은 바뀌지 않아요."
    : "앱 신청·운행 확정·탑승 기록을 모두 지워요. 사용자 계정은 남아요. 되돌릴 수 없으니 먼저 왼쪽 '백업 파일 내려받기'를 해 두세요.";
}

$("#tn-trips").addEventListener("click", (e) => { if (e.target.closest("a")) return; const tr = e.target.closest("[data-tn]"); if (!tr) return; const i = +tr.dataset.tn; C.tnOpen = C.tnOpen === i ? -1 : i; loadTonight(); });
/* 오늘 밤 운행: 게시된 회차별 탑승 확인·셔틀 위치, 미편성 택시 합승 묶음 */
async function loadTonight() {
  let r; try { r = await API.get("/api/admin/tonight"); } catch (e) { $("#tn-trips").innerHTML = `<p class="muted">불러오지 못했어요: ${esc(e.message)}</p>`; return; }
  C.tn = r;
  $("#tab-tonight").classList.toggle("tn-none", !r.published);   // 확정 전에는 빈 진행판·지도를 숨기고 안내 한 번만
  if (!r.published) {
    $("#tn-sub").textContent = `운영 시각 ${r.now}`;
    $("#tn-trips").innerHTML = `<div class="empty">아직 확정한 운행안이 없어요. 편성 화면에서 운행을 확정하면 여기서 회차별로 따라가요.</div>`;
    $("#tn-groups").innerHTML = repeatHtml(r.repeat); return;
  }
  $("#tn-sub").textContent = `운영 시각 ${r.now}`;
  const kp = $("#tn-kpi");
  if (kp) {
    const ride = r.trips.reduce((a, t) => a + t.riders, 0), ok = r.trips.reduce((a, t) => a + t.boarded, 0), ck = r.checks || {};
    const rate = ride ? Math.round(100 * ok / ride) : 0;
    kp.innerHTML = `<div class="kpi"><span>제약 위반</span><b class="${ck.total ? "bad" : "good"}">${ck.total || 0}건</b><em>정원 ${ck.capacity || 0} · 최소 인원 ${ck.min_riders || 0} · 예산 ${ck.budget || 0} · 목표 0건</em></div>
      <div class="kpi"><span>QR 탑승 확인</span><b class="${rate >= 85 ? "good" : ""}">${ok}/${ride}명 · ${rate}%</b><em>목표 85% 이상</em></div>
      <div class="kpi"><span>운행 끝난 회차</span><b>${r.trips.filter((t) => t.position?.phase === "done").length}/${r.trips.length}회</b><em>기사 화면 '운행 끝' 또는 시각표</em></div>`;
  }
  const ph = (p) => !p ? "-" : p.phase === "done" ? "운행 끝" : p.phase === "moving" ? `이동 중 · 다음 ${esc(p.next || "")}` : p.phase === "before" ? "출발 전" : esc(p.phase || "");
  if (C.tnOpen == null && r.trips.length) C.tnOpen = (r.trips.find((t) => t.app_riders) || r.trips[0]).i;   // 실제 신청이 있는 회차를 먼저 펼침
  const stopRow = (s, k) => `<li><i>${k + 1}</i><em>${s.time}</em><span>${esc(s.name)}</span><span class="muted">${[s.board ? `승차 ${s.board}명 중 ${s.boarded}명 확인${s.noshow ? ` · 노쇼 ${s.noshow}` : ""}` : "", s.alight ? `하차 ${s.alight}명` : ""].filter(Boolean).join(" · ")}</span></li>`;
  $("#tn-trips").innerHTML = `<table><tr><th>회차</th><th>출발</th><th>마지막 하차</th><th>탑승 확인</th><th>하차 확인</th><th>노쇼</th><th>셔틀 위치</th></tr>${r.trips.map((t) => { const stops = (t.stops || []).filter((s) => s.board || s.alight); return `<tr class="tn-row${C.tnOpen === t.i ? " open" : ""}" data-tn="${t.i}"><td><i class="sw" style="background:${tripColor(t.i)}"></i>${t.i + 1}회차</td><td>${t.depart}</td><td>${esc(t.last)}</td><td><b>${t.boarded}</b>/${t.riders}명${t.app_riders ? ` <span class="muted small">(앱 ${t.app_riders})</span>` : ""}</td><td>${t.alight_done}/${t.alight_total}명</td><td>${t.noshow || "-"}</td><td>${ph(t.position)} <span class="muted small">${t.position?.source === "gps" ? "기사 GPS" : t.position?.source === "driver" ? `기사 ${esc(t.run?.ended || "")} 운행 끝` : t.run?.started ? `기사 ${esc(t.run.started)} 출발` : "시각표 추정"}</span></td></tr>`
    + (C.tnOpen === t.i ? `<tr class="tn-detail"><td colspan="7"><div class="tn-d-h"><b>${t.i + 1}회차 경유 순서 · ${stops.length}곳</b><a class="btn btn-line btn-sm" style="white-space:nowrap" href="/driver/?trip=${encodeURIComponent(t.trip_id)}" target="_blank" rel="noopener">이 회차 기사 화면 열기</a></div><ol class="tn-stops">${stops.map(stopRow).join("")}</ol></td></tr>` : ""); }).join("")}</table><p class="muted small" style="margin:8px 0 0">회차를 누르면 경유 순서와 정류 지점별 탑승 확인이 보여요.</p>`;
  if (!C.tnMap) C.tnMap = JMap.create($("#tn-map"), { scroll: true });
  const m = C.tnMap, plan = C.pub.published?.plan; m.clear(); const pts = [];
  (plan?.trips || []).forEach((t, i) => { const on = C.tnOpen === i; m.line(t.path, { color: tripColor(i), weight: on ? 6 : 4, opacity: on ? .9 : (C.tnOpen >= 0 ? .3 : .5) }); pts.push(t.path);
    if (on) t.stops.filter((s) => s.board.length || (s.alight || []).length || !("alight" in s)).forEach((s, k) => m.label(s.coord, `<span class="start-tag"><i style="background:${tripColor(i)}">${k + 1}</i></span>`, "num")); });
  r.trips.forEach((t) => { if (t.position?.coord && t.position.phase !== "done") { m.label(t.position.coord, `<span class="start-tag"><i style="background:${tripColor(t.i)}">${t.i + 1}</i>🚐</span>`, "start"); pts.push([t.position.coord]); } });
  if (pts.length) m.fit(pts, [40, 40]); m.invalidate && m.invalidate();
  const g = r.groups.filter((x) => x.people > 1), solo = r.groups.filter((x) => x.people === 1);
  $("#tn-groups").innerHTML = (g.length ? `<table><tr><th>만날 시각·곳</th><th>방향</th><th>인원</th><th>1인 요금</th><th>신청</th></tr>${g.map((x) => `<tr><td>${x.time} · ${esc(x.meet)} 앞</td><td>${esc(x.to)}</td><td>${x.people}명</td><td><b>${x.each.toLocaleString()}원</b> <span class="muted small">(혼자 ${x.solo.toLocaleString()}원)</span></td><td>${x.ids.map((id) => `<b class="${x.worker.includes(id) ? "src-w" : "src-s"}">${id}</b>`).join(" ")}</td></tr>`).join("")}</table>` : `<div class="empty">같은 방향으로 묶을 수 있는 미편성자가 없어요</div>`)
    + (solo.length ? `<p class="muted small">혼자 택시를 타야 하는 미편성 ${solo.length}명은 심야버스 경로를 우선 안내해요.</p>` : "") + repeatHtml(r.repeat);
  clearTimeout(C.tnT); if (C.tab === "tonight") C.tnT = setTimeout(loadTonight, 15000);
}
function repeatHtml(rep) {
  return `<h3 style="margin-top:18px">연속 미편성자 <span class="muted small">최근 14일 안에 빠진 적이 있어 이번 편성에서 먼저 태워요</span></h3>` +
    (rep && rep.length ? `<div>${rep.map((x) => `<span class="tr-chip"><b class="src-w">${x.id}</b> · ${x.ready_time} 퇴근 · 최근 미편성 ${x.misses}번</span>`).join(" ")}</div>` : `<div class="empty">없어요</div>`);
}

/* 신청 현황 */
function statusOf(id) {
  const o = (C.dash.other_applications || []).find((a) => a.id === id);   // 버스·걷기로 충분해 셔틀 편성에서 빠진 앱 신청
  if (o) return [o.route === "walk" ? "걷기 안내" : "버스 안내", "pill-gray"];
  const pub = C.pub.published; if (!pub || !pub.application_ids.includes(id)) return ["대기", "pill-orange"];
  if (C.pub.boardings[id]) return ["탑승", "pill-blue"];
  return pub.plan.trips.some((t) => t.riders.includes(id)) ? ["배정", "pill-green"] : ["미편성", "pill-gray"];
}
function renderApps() {
  const apps = [...C.dash.applications, ...(C.dash.other_applications || [])].sort((a, b) => (a.source === b.source ? toMin(a.ready_time) - toMin(b.ready_time) : a.source === "worker" ? -1 : 1));
  $("#apps-sub").textContent = `총 ${apps.length}건 · 앱 신청 ${C.dash.summary.worker_all ?? C.dash.summary.worker}건 · 수요 수준 ${C.dash.summary.level_label} 기준`;
  $("#apps-table").innerHTML = `<table><tr><th>번호</th><th>구분</th><th>근무지</th><th>퇴근</th><th>하차 지점</th><th>최대 대기</th><th>방법</th><th>상태</th></tr>${apps.map((a) => { const [t, c] = statusOf(a.id); return `<tr><td><b class="${a.source === "worker" ? "src-w" : "src-s"}">${a.id}</b></td><td>${a.source === "worker" ? "앱 신청" : (a.source === "forecast" ? "예측" : "가상")}</td><td>${esc(WP(a.workplace_id).name)}</td><td>${a.ready_time}</td><td>${esc(a.place?.name || DEST(a.destination_id).name)}</td><td>${a.max_wait_min}분</td><td>${a.via === "assistant" ? "AI 귀가비서" : "직접 입력"}</td><td><span class="pill ${c}">${t}</span></td></tr>`; }).join("")}</table>`;
}
/* 분담 요약: 확정한 밤의 운행비를 누가 얼마 내는지 한 줄 */
function splitLine(sp) {
  if (!sp || !sp.cost) return "";
  const w = (n) => `${n.toLocaleString()}원`, pct = (n) => Math.round(100 * n / sp.cost);
  const part = (k, name, n) => `<span class="sp-part"><i class="sp-dot ${k}"></i>${name} <b>${w(n)}</b></span>`;
  return `<div class="split"><div class="sp-row"><span class="sp-total">운행비 <b>${w(sp.cost)}</b></span><span class="sp-eq">=</span>${part("w", "근로자 요금", sp.worker)}<span class="sp-eq">+</span>${part("m", "상인회", sp.merchant)}<span class="sp-eq">+</span>${part("d", "자치구", sp.district)}</div>
    <div class="sp-bar"><i class="w" style="width:${pct(sp.worker)}%"></i><i class="m" style="width:${pct(sp.merchant)}%"></i><i class="d" style="width:${pct(sp.district)}%"></i></div>
    <div class="muted small">탑승 ${sp.riders}명 · 1인 운행비 ${w(sp.per_rider_cost)} 가운데 근로자가 내는 돈은 평균 ${w(sp.per_rider_fare)}</div>${taxiLine(sp)}</div>`;
}
/* 같은 사람들이 각자 택시를 탔을 때와 비교, 회당 탑승 인원 */
function taxiLine(sp) {
  if (!sp || !sp.taxi_total || !sp.cost) return "";
  const d = Math.round(100 * (sp.cost - sp.taxi_total) / sp.taxi_total);
  return `<div class="sp-taxi">회당 평균 <b>${sp.per_run}명</b> 탑승 · 같은 ${sp.riders}명이 각자 심야 택시를 타면 <b>${sp.taxi_total.toLocaleString()}원</b>이라 셔틀 운행비가 ${d > 0 ? `<b>${d}% 비싸요</b>` : `<b>${-d}% 싸요</b>`} · 자치구 몫 1인 ${sp.district_per_rider.toLocaleString()}원</div>`;
}
/* 운행안을 확정(게시)한 뒤에 들어온 새 신청: 다시 확정해야 이 신청이 반영된다는 걸 어느 탭에서든 보이게 */
function renderNewApps() { renderMode();
  const el = $("#new-apps"), all = (C.pub && C.pub.new_since_publish) || [];
  if (!el) return;
  const xs = all.filter((x) => x.shuttle !== false), bus = all.length - xs.length;   // 버스·걷기로 충분한 신청은 다시 확정할 필요가 없음
  el.classList.toggle("hidden", !all.length);
  if (!all.length) { el.innerHTML = ""; return; }
  const times = [...new Set(xs.map((x) => x.ready_time).filter(Boolean))].sort().slice(0, 4).join(", ");
  const busNote = bus ? `버스·걷기 안내로 충분한 신청 ${bus}건${xs.length ? "은 따로 있어요." : "이 들어왔어요. 셔틀 편성은 그대로 두셔도 돼요."}` : "";
  el.innerHTML = xs.length
    ? `<b>운행 확정 뒤 셔틀 새 신청 ${xs.length}건</b><span>${times ? `${esc(times)} 퇴근 · ` : ""}아직 확정된 운행안에 들어 있지 않아요. 편성 화면에서 다시 확정하면 반영돼요. ${busNote}</span><button class="btn btn-line" data-goto="dispatch">편성 화면 보기</button>`
    : `<b>운행 확정 뒤 새 신청 ${bus}건</b><span>${busNote}</span>`;
  const g = el.querySelector("[data-goto]"); if (g) g.onclick = () => $("#nav [data-tab=dispatch]").click();
}
/* 게시 결과 */
function renderResult() {
  const pub = C.pub.published;
  if (!pub) { $("#result-box").innerHTML = `<h3>확정된 운행안</h3><div class="empty">아직 확정한 운행안이 없어요. 편성 화면에서 운행안을 확정하면 여기서 회차별로 따라가요.</div>`; return; }
  const p = pub.plan;
  $("#result-box").innerHTML = `<div class="detail-h"><h3>확정된 운행안 · ${esc(p.title)}</h3><span class="muted small">${pub.published_at} 확정 · 수요 수준 ${(C.meta.demand_levels[pub.level] || {}).label || "보통"} · 배정 ${p.served}명 · 미편성 ${p.unassigned.length}명 · 비용 ${p.total_cost.toLocaleString()}원</span></div>${splitLine(pub.split)}<div class="kpis" id="tn-kpi"></div>`;
}
function renderLog() {
  if (!C.pub) return;
  const n = (C.pub.notifications || []).filter((x) => !x.kind), cx = C.pub.cancellations || [], ns = C.pub.noshow_ids || [];
  const fees = cx.reduce((a, x) => a + (x.fee || 0), 0);
  $("#log-box").innerHTML = `<h3>취소 · 노쇼</h3>` + (cx.length || ns.length ? `<p class="muted small">취소 ${cx.length}건 (수수료 합계 ${fees.toLocaleString()}원) · 노쇼 ${ns.length}건${ns.length ? ` (${ns.join(", ")})` : ""}</p>` +
    (cx.length ? `<table><tr><th>운영 시각</th><th>신청</th><th>회차</th><th>수수료율</th><th>수수료</th></tr>${cx.slice().reverse().map((x) => `<tr><td>${x.at}</td><td>${esc(x.application_id)}</td><td>${x.run || "-"}</td><td>${x.pct}%</td><td>${(x.fee || 0).toLocaleString()}원</td></tr>`).join("")}</table>` : "")
    : `<div class="empty">아직 취소·노쇼가 없어요</div>`) + `<h3 style="margin-top:22px">알림 발송 기록</h3>` + (n.length ? `<table><tr><th>시각</th><th>운행안</th><th>배정 알림</th><th>미편성 알림</th><th>앱 신청자</th><th>휴대폰 알림</th></tr>${n.slice().reverse().map((x) => `<tr><td>${x.at}</td><td>안 ${x.plan_id}</td><td>${x.assigned}명</td><td>${x.unassigned}명</td><td>${x.worker_notified}명</td><td>${x.pushed == null ? "-" : x.pushed + "대"}</td></tr>`).join("")}</table><p class="muted small">앱에서 '알림 받기'를 켠 신청자에게는 탑승 확정·미편성과 출발 10분 전에 휴대폰 알림이 가요. 켜지 않은 사람은 앱 화면에서 결과를 봅니다.</p>` : `<div class="empty">아직 발송 기록이 없어요</div>`);
}

/* 시각 고르기: 브라우저 시계 선택기는 01~12가 끝없이 돌아서 불편 → 시(00~23)·분(5분 단위) 목록을 한 번씩만 */
function timeSelect(id) {
  const inp = document.getElementById(id); if (!inp) return;
  const w = document.createElement("span"); w.className = "tsel";
  const opt = (n, step) => Array.from({ length: n / step }, (_, k) => String(k * step).padStart(2, "0")).map((v) => `<option>${v}</option>`).join("");
  w.innerHTML = `<select aria-label="시">${opt(24, 1)}</select>:<select aria-label="분">${opt(60, 5)}</select>`;
  const hid = document.createElement("input"); hid.type = "hidden"; hid.id = id;
  inp.replaceWith(w); w.after(hid);
  const [h, mm] = w.querySelectorAll("select");
  const sync = () => { hid.value = `${h.value}:${mm.value}`; };
  h.onchange = mm.onchange = sync;
  Object.defineProperty(hid, "value", { get() { return `${h.value}:${mm.value}`; }, set(v) { if (!v) return; const [a, b] = v.split(":"); h.value = a.padStart(2, "0"); mm.value = String(Math.round(+b / 5) * 5 % 60).padStart(2, "0"); } });
}
["hours-a", "hours-b", "clock-in"].forEach(timeSelect);

(async function init() {
  C.meta = await API.get("/api/meta");
  applyMeta(C.meta);
  await JMap.ready(C.meta.kakao_js_key);
  C.map = JMap.create($("#map"), { scroll: true });
  await load();
  renderClock(C.meta.clock);
  const markOf = (p, n) => `${n}/${(p.cancellations || []).length}`;
  let seen = markOf(C.pub, C.dash.summary.worker_all ?? 0);   // 지금 화면이 알고 있는 신청·취소 수
  setInterval(async () => {
    let p; try { p = await API.get("/api/admin/published"); } catch { return; }
    C.pub = p; if (p.clock) renderClock(p.clock); renderNewApps();
    const mark = markOf(p, p.app_count);   // 새 신청·취소가 생기면 신청 현황을 다시 불러옴
    if (mark !== seen && !C.loading) {
      seen = mark; C.loading = true;
      try {
        await load(true);
        // 열어 둔 탭도 새 신청·취소가 보이게 다시 그림
        if (C.tab === "apps") renderApps(); else if (C.tab === "tonight") { renderResult(); renderLog(); loadTonight(); }
      } catch {} finally { C.loading = false; }
    }
  }, 8000);
})();

/* 운영 시각: 새벽 시각으로 맞추면 신청 마감·취소 수수료·노쇼가 그 시각 기준으로 움직임 */
function renderClock(c) { if (c) C.clock = { ...c, at: Date.now() }; if (!C.clock) return;
  const m = (toMin(C.clock.now) + Math.floor((Date.now() - C.clock.at) / 60000)) % 1440;
  $("#h-clock").textContent = `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}${C.clock.custom ? " (맞춤)" : ""}`; }
async function setClock(v) {
  try { const r = await API.post("/api/admin/clock", { clock: v }); renderClock(r); toast(v ? `운영 시각을 ${v}로 맞췄어요` : "실제 시각으로 돌아왔어요"); }
  catch (err) { toast(err.message); }
}
$("#clock-save").addEventListener("click", (e) => { e.stopPropagation(); if ($("#clock-in").value) setClock($("#clock-in").value); });
$("#clock-real").addEventListener("click", (e) => { e.stopPropagation(); setClock(null); });
setInterval(() => renderClock(), 20000);

/* 신청 가능 퇴근 시각 (운영자 설정) */
$("#hours-save").addEventListener("click", async (e) => {
  e.stopPropagation();
  try {
    const r = await API.post("/api/admin/settings", { service_hours: [$("#hours-a").value, $("#hours-b").value] });
    toast(`신청 가능 퇴근 시각을 ${r.service_hours[0]}~${r.service_hours[1]}로 바꿨어요`);
    C.meta = await API.get("/api/meta"); applyMeta(C.meta); load();
  } catch (err) { toast(err.message); }
});

document.addEventListener("click", async (e) => {
  if (!e.target.closest("#llm-check")) return;
  const out = document.getElementById("llm-out"); out.textContent = "확인 중…";
  try {
    const r = await API.get("/api/admin/llm-check");
    out.innerHTML = r.ok ? `<span class="c">${esc(r.label)} 응답 ${(r.ms / 1000).toFixed(1)}초</span>`
      : `<span class="s">${esc(r.label ? r.label + " · " : "")}${esc(r.error || "응답 없음")}</span>`;
  } catch (err) { out.textContent = err.message; }
});

document.addEventListener("click", async (e) => {
  if (!e.target.closest("#arr-check")) return;
  const out = document.getElementById("arr-out"); out.textContent = "확인 중…";
  try {
    const r = await API.get("/api/admin/arrival-check");
    out.innerHTML = `<span class="${r.ok ? "c" : "s"}">${esc(r.detail || "")}${r.ok && !r.real_clock ? " 운영 시각을 따로 맞춘 동안은 시각표로 계산해요." : ""}</span>`;
  } catch (err) { out.textContent = err.message; }
});

/* ---------------- 기록 보관 (무료 서버: 다시 시작되면 저장 파일이 지워짐) ----------------
   콘솔을 열어 두면 1분마다 서버 기록을 이 PC(브라우저)에 보관하고, 서버가 비어 있으면 되돌릴지 물어요. */
const BK_KEY = "jb_console_backup";
function bkLocal() { try { return JSON.parse(localStorage.getItem(BK_KEY) || "null"); } catch { return null; } }
function bkSave(b) { try { localStorage.setItem(BK_KEY, JSON.stringify(b)); } catch { /* 저장 공간 부족 등 */ } }
const bkEmpty = (c) => !c || (c.users === 0 && c.applications === 0);
let bkAsked = false;
/* 비밀번호 없이 열어 둔 콘솔(바로 체험)에서는 자동 보관을 하지 않음: 보관 파일에는 사용자 기록이 들어 있어 비밀번호가 필요 */
function bkAllowed() { let t = ""; try { t = sessionStorage.getItem("jb_admin") || ""; } catch {} return !(C.meta && C.meta.open_demo) || !!t; }
async function bkSync() {
  if (!C.meta || !bkAllowed()) return;
  let b; try { b = await API.getQuiet("/api/admin/backup"); } catch { return; }
  const local = bkLocal();
  if (bkEmpty(b.counts) && local && !bkEmpty(local.counts)) {
    if (!bkAsked) { bkAsked = true; askRestore(local); }
    return;   // 비어 있는 서버 기록으로 보관본을 덮어쓰지 않음
  }
  bkSave(b);
  $("#backup-t").textContent = `이 PC에 ${b.saved_at} 보관 · 사용자 ${b.counts.users}명 · 신청 ${b.counts.applications}건`;
}
function askRestore(local) {
  const bar = document.createElement("div"); bar.className = "restore-bar";
  bar.innerHTML = `<span>서버가 다시 시작돼 기록이 비어 있어요. ${esc(local.saved_at)} 보관본(사용자 ${local.counts.users}명 · 신청 ${local.counts.applications}건)으로 되돌릴까요?</span>
    <button class="ok">되돌리기</button><button class="no">그대로 두기</button>`;
  document.body.appendChild(bar);
  bar.querySelector(".ok").onclick = async () => { bar.remove(); await doRestore(local); };
  bar.querySelector(".no").onclick = () => { bar.remove(); };
}
async function doRestore(b) {
  try { const r = await API.post("/api/admin/restore", b); toast(`되돌렸어요 · 사용자 ${r.counts.users}명 · 신청 ${r.counts.applications}건`); load(); bkSync(); }
  catch (e) { toast("되돌리지 못했어요: " + e.message); }
}
$("#bk-down").addEventListener("click", async () => {
  const b = await API.get("/api/admin/backup"); bkSave(b);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(b)], { type: "application/json" }));
  a.download = `jibeuro-backup-${b.saved_at.replace(/[- :]/g, "").slice(0, 12)}.json`; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
});
$("#bk-file").addEventListener("change", async (e) => {
  const f = e.target.files[0]; e.target.value = ""; if (!f) return;
  let b; try { b = JSON.parse(await f.text()); } catch { toast("백업 파일을 읽지 못했어요"); return; }
  if (!confirm(`지금 서버 기록을 이 백업(${b.saved_at || "-"})으로 바꿀까요?`)) return;
  doRestore(b);
});
setTimeout(bkSync, 1500); setInterval(bkSync, 60000);
