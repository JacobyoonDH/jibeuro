/* 집으로 근로자 모바일 웹 — 화면 1-1, 1-2, 2, 5 */
const S = {
  meta: null,
  form: { workplace_id: null, ready_time: null, destination_id: null, max_wait_min: 20 },   // 처음엔 비워 두고 사용자가 고름
  diag: null, opt: null, chatCtx: {}, chatLog: [], lastDiag: null, poll: null, maps: {},
  here: null, hereAcc: null,      // 브라우저가 알려 준 내 위치·오차(m)
  origin: null,                   // 출발지 {name, coord, src: "pilot"|"search"|"map"|"gps"}
  destPlace: null,                // 검색한 목적지 {name, coord}
};
const $ = (s) => document.querySelector(s);
const LS_KEY = "jibeuro_my_app";
const myApp = { get() { try { return localStorage.getItem(LS_KEY); } catch { return null; } },
  set(v) { try { v ? localStorage.setItem(LS_KEY, v) : localStorage.removeItem(LS_KEY); } catch {} } };

function show(name) {
  S.screen = name;
  document.querySelectorAll(".screen").forEach((s) => s.classList.add("hidden"));
  $("#s-" + name).classList.remove("hidden");
  if (name === "home") fitHeader();
  clearInterval(S.poll);
  if (name === "home") renderBanner();
  if (name === "ride") { loadRide(); S.poll = setInterval(loadRide, 5000); }
  if (name === "mine") loadMine();
  Object.values(S.maps).forEach((m) => m.invalidate && m.invalidate());
}
/* 화면 이동 + 휴대폰 뒤로 가기: 처음 화면(home)이 바닥(d 0), 다른 화면은 그 위 한 칸(d 1). 그 아래에 받침 칸(d -1)을 두어
   처음 화면에서 뒤로 가기를 눌러도 바로 앱 밖으로 나가지 않고 한 번 더 물어봄. */
const navSt = (name) => ({ s: name, d: name === "home" ? 0 : 1 });
function go(name) {
  try {
    const st = history.state, known = st && typeof st.d === "number";
    if (!known) { history.replaceState(navSt("home"), "", "#home"); if (name !== "home") history.pushState(navSt(name), "", "#" + name); }
    else if (st.s === name) { /* 같은 화면 */ }
    else if (name === "home") { if (st.d > 0) { if (!S.navHome) { S.navHome = true; history.go(-st.d); } } else history.replaceState(navSt("home"), "", "#home"); }
    else if (st.d <= 0) history.pushState(navSt(name), "", "#" + name);
    else history.replaceState(navSt(name), "", "#" + name);   // 하위 화면끼리는 쌓지 않음: 뒤로 가기 한 번이면 처음 화면
  } catch {}
  show(name);
}
function navRestore() { try { history.pushState(navSt(S.screen || "home"), "", "#" + (S.screen || "home")); } catch {} }
window.addEventListener("popstate", () => {
  const st = history.state || {};
  if (S.navHome) { S.navHome = false; if (S.screen && S.screen !== "home") navRestore(); return; }
  if (S.leaving) return;
  const top = [...document.querySelectorAll(".modal-bg")].pop();
  if (top) {   // 열려 있는 알림창은 뒤로 가기로 닫고 화면은 그대로
    top.remove(); if (top.onbackdrop) top.onbackdrop();
    if (st.s !== S.screen || st.d === -1) navRestore();
    return;
  }
  if (st.d === -1) {   // 처음 화면에서 뒤로 가기
    const leave = !$("#landing").hidden || Date.now() - (S.exitAt || 0) < 2500;
    if (leave) { S.leaving = true; history.back(); setTimeout(() => { S.leaving = false; }, 1500); return; }
    S.exitAt = Date.now(); toast("뒤로 가기를 한 번 더 누르면 앱에서 나가요");
    if (S.screen !== "home") show("home");
    try { history.pushState(navSt("home"), "", "#home"); } catch {}
    return;
  }
  let name = st.s || (location.hash || "#home").slice(1);
  if (!document.getElementById("s-" + name) || (name === "diag" && !S.diag)) {   // 새로고침 뒤 앞으로 가기 등: 보여 줄 진단이 없으면 처음 화면
    name = "home"; try { history.replaceState(navSt("home"), "", "#home"); } catch {}
  }
  show(name);
});
/* 받침 칸은 손길이 닿았을 때 만든다(손길 없이 쌓은 기록은 브라우저가 뒤로 가기에서 건너뜀).
   첫 손길 때 아직 화면이 준비되지 않았거나 하위 화면으로 바로 들어온 경우가 있어, 만들어질 때까지 손길마다 살핌 */
addEventListener("pointerdown", () => {
  try {
    const st = history.state; if (!st || typeof st.d !== "number") return;
    if (st.d === -1) { history.pushState(navSt("home"), "", "#home"); S.guard = true; return; }   // 나갔다가 앞으로 가기로 돌아온 경우
    if (S.guard || st.d !== 0) return;
    history.replaceState({ s: "home", d: -1 }, "", "#home"); history.pushState(navSt("home"), "", "#home"); S.guard = true;
  } catch {}
}, { capture: true });

/* 계산 중 안내: 귀가편 찾기를 누른 뒤 경로·버스 시각·셔틀 회차를 계산하는 동안 무엇을 하는지 보여 줌 */
function calcWait() {
  const el = document.createElement("div"); el.className = "calc-bg"; el.setAttribute("role", "status"); el.setAttribute("aria-live", "polite");
  el.innerHTML = `<div class="calc"><div class="calc-road"><span class="calc-van">🚐</span></div><h3>귀가편을 계산하고 있어요</h3>
    <ol><li>걷는 길과 도로 경로 확인</li><li>심야버스 시각표·도착 정보 맞추기</li><li>합승 셔틀 회차와 요금 계산</li></ol>
    <p>몇 초 걸려요. 화면을 닫지 말고 잠시만 기다려 주세요.</p></div>`;
  const lis = [...el.querySelectorAll("li")], timers = [];
  const step = (n) => lis.forEach((li, k) => { li.className = k < n ? "done" : k === n ? "on" : ""; });
  timers.push(setTimeout(() => { document.body.appendChild(el); step(0); }, 300));   // 금방 끝나면 깜빡이지 않게
  timers.push(setTimeout(() => step(1), 1800), setTimeout(() => step(2), 4200));
  return () => { timers.forEach(clearTimeout); el.remove(); };
}
document.addEventListener("click", (e) => { const b = e.target.closest("[data-go]"); if (b) go(b.dataset.go); });

/* 서버로 보낼 조건: 시범 거점이 아닌 실제 출발지·도착지가 있으면 함께 보냄 */
function tripBody(q) {
  const b = { ...(q || S.form) };
  if (S.origin && S.origin.src !== "pilot") b.origin = { name: S.origin.name, coord: S.origin.coord };
  if (S.destPlace) b.place = { name: S.destPlace.name, coord: S.destPlace.coord };
  return b;
}
const wpById = (id) => S.meta.workplaces.find((w) => w.id === id);
const destById = (id) => S.meta.destinations.find((d) => d.id === id);

/* ---------------- 화면 1-1 ---------------- */
function renderHome() {
  const m = S.meta, f = S.form;
  const pilotOn = !S.origin || S.origin.src === "pilot";
  $("#wp-list").innerHTML = `<span class="lbl">동대문 주요 상가 바로 고르기</span>` + m.workplaces.map((w) =>
    `<button class="${pilotOn && w.id === f.workplace_id ? "on" : ""}" data-wp="${w.id}">${esc(w.name)}</button>`).join("");
  renderOrigin();
  const hrs = m.service.service_hours;
  if (hrs) $("#hours-hint").textContent = `합승 셔틀 신청 ${hrs[0]}~${hrs[1]} 퇴근`;
  const presets = m.service.time_presets;
  $("#time-list").innerHTML = presets.map((t) => `<button class="${t === f.ready_time ? "on" : ""}" data-t="${t}">${t}</button>`).join("");
  $("#time-custom").value = !f.ready_time || presets.includes(f.ready_time) ? "" : f.ready_time;
  renderDestBus();
  drawHomeMap();
}
/* 목적지만 고르면 이어 탈 심야버스는 앱이 정해서 보여 줌 (사용자가 버스 방향을 고르지 않음) */
const busScore = (d, c) => Math.min(...[d.coord, ...(d.bus_path || [])].map((p) => distM(p, c)));
function renderDestBus() {
  const h = $("#dest-hint"), d = S.form.destination_id ? destById(S.form.destination_id) : null;
  if (!d) { h.hidden = true; return; }
  const to = S.destPlace ? S.destPlace.name : (d.stop_name || d.name);
  const place = S.destPlace || { name: to, coord: d.coord };
  const key = JSON.stringify([place.coord, S.form.ready_time, S.form.workplace_id, S.origin && S.origin.coord]);
  if (S.hintKey === key) return;
  S.hintKey = key; S.hint = null;
  h.hidden = false; h.innerHTML = `<div class="muted">${esc(to)}까지 심야버스 경로를 찾는 중…</div>`;
  API.post("/api/transit_hint", { place, origin: S.origin && S.origin.src !== "pilot" ? S.origin : null, workplace_id: S.form.workplace_id, ready_time: S.form.ready_time })
    .then((r) => {
      if (S.hintKey !== key) return;
      S.hint = r.found ? r : null; drawHomeMap();
      if (!r.found) { h.innerHTML = `<div><b>${esc(to)}</b>까지 ${esc(r.time)}에 바로 이어지는 심야버스가 없어요<br><span class="muted">귀가편 찾기를 누르면 셔틀·택시를 포함해 안내해요</span></div>`; return; }
      const via = r.routes.join(" → ");
      const ff = r.routes.some((x) => x.startsWith("반딧불"));
      const last = r.final_m < 150 ? "정류장에서 바로" : r.taxi_km ? `버스만 타면 약 ${(r.final_m / 1000).toFixed(1)}km가 남아요. 귀가편 찾기에서 합승 셔틀과 비교해 드려요` : `내려서 걸어서 약 ${(r.final_m / 1000).toFixed(1)}km`;
      h.innerHTML = `<span class="pill pill-blue">${esc(r.routes[0].startsWith("반딧불") ? "반딧불이" : r.routes[0])}</span><div><b>${esc(to)}</b>까지 ${ff ? "" : "심야버스 "}<b>${esc(ff ? r.label : via)}</b> 타고 가요${S.form.ready_time ? "" : ` <span class="muted">(${esc(r.time)} 기준)</span>`}<br><span class="muted">${esc(r.board)} 승차${r.transfer ? ` · ${esc(r.transfer)} 환승` : ""} · ${esc(r.alight)} 하차 · ${last}${r.live ? ` · 지금 도착 정보로 ${esc(r.depart)} 승차` : ""}</span></div>`;
    }).catch(() => { if (S.hintKey === key) h.hidden = true; });
}
/* 첫 화면 지도: 내 위치, 출발지(검색·지도 선택·시범 거점), 승차 거점까지 도보, 고른 방향의 심야버스와 목적지 */
const SERVICE_M = 1000;   // 동대문 셔틀이 태우러 가는 반경(기획안 1km)
const ROUGH_M = 3000;     // 이보다 오차가 크면 '대략 위치'(IP 기반 등)로 보고 자동 선택하지 않음
function nearestWp(coord) {
  return S.meta.workplaces.map((w) => ({ w, d: distM(coord, w.coord) })).sort((a, b) => a.d - b.d)[0];
}
function setOrigin(o) {
  S.origin = o;
  const near = nearestWp(o.coord);
  S.form.workplace_id = near.w.id;   // 셔틀 편성은 가장 가까운 시범 거점(승차 지점) 기준
  renderHome();
}
function renderOrigin() {
  const el = $("#origin-card"); if (!el) return;
  const o = S.origin; if (!o || o.src === "pilot") { el.innerHTML = ""; return; }
  const near = nearestWp(o.coord), wp = near.w, walk = Math.max(1, Math.round(near.d * 1.3 / 70));
  el.innerHTML = near.d <= SERVICE_M
    ? `<div class="box"><b>${esc(o.name)}</b> 출발 · 셔틀은 <b>${esc(wp.name)}</b> 근처에서 태워요 (도보 약 ${walk}분)</div>`
    : `<div class="box out"><b>${esc(o.name)}</b>은(는) 동대문 운행 구역(반경 1km) 밖이에요(약 ${(near.d / 1000).toFixed(1)}km). 셔틀은 아직 동대문에서만 운행해서, 여기서는 심야버스와 택시 요금을 비교해 드려요.</div>`;
}
function drawHomeMap() {
  const el = $("#home-map"); if (!el) return;
  if (!S.maps.home) {
    S.maps.home = JMap.create(el, { zoomControl: false });
    S.maps.home.onClick((c) => setOrigin({ name: "지도에서 고른 위치", coord: c, src: "map" }));
  }
  const m = S.maps.home.clear(), f = S.form, meta = S.meta;
  const wp = f.workplace_id ? wpById(f.workplace_id) : null, dest = f.destination_id ? destById(f.destination_id) : null, fitPts = [];
  meta.workplaces.forEach((w) => { if (!wp || w.id !== wp.id) m.dot(w.coord, "gray"); });
  if (!wp) {   // 아직 출발지를 안 골랐으면 시범 구역(반경 1km)과 거점만 보여 줌
    const c = meta.hub ? meta.hub.coord : [37.567, 127.009];
    m.circle(c, SERVICE_M); fitPts.push(...meta.workplaces.map((w) => w.coord));
    meta.workplaces.forEach((w) => m.label(w.coord, w.name.replace(/ \S+층$| B1$/, ""), "o-b"));
  }
  if (dest) {
    const hp = S.hint && S.hint.paths;   // 오른쪽 안내·귀가편 찾기와 같은 노선(서버가 고른 경로)을 그림
    if (hp?.length) {
      hp.forEach((p) => { if (p?.length) { m.line(p, { color: "#2F5BEA", weight: 4, opacity: .85 }); fitPts.push(...p); } });
      if (S.hint.board_coord) { m.dot(S.hint.board_coord, "blue"); m.label(S.hint.board_coord, `🚏 ${esc(S.hint.board)} · ${esc(S.hint.routes[0])} 승차`, "o-ne"); }
    }
    if (!S.destPlace) { m.dot(dest.coord, "blue"); m.label(dest.coord, `${dest.name.replace(" 방면", "").split(" · ")[0]}`, "o-b"); }
  }
  if (S.destPlace) {
    if (dest) m.line([dest.coord, S.destPlace.coord], { color: "#8B95A1", weight: 3, dashed: true });
    m.dot(S.destPlace.coord, "blue"); m.label(S.destPlace.coord, esc(S.destPlace.name), "dark o-se"); fitPts.push(S.destPlace.coord);
  }
  if (meta.hub) m.dot(meta.hub.coord, "blue");
  const custom = wp && S.origin && S.origin.src !== "pilot";
  if (wp) { m.label(wp.coord, wp.name.replace(/ \S+층$| B1$/, "") + (custom ? " · 승차" : ""), "green"); fitPts.push(wp.coord); }
  if (custom) {
    const near = distM(S.origin.coord, wp.coord) <= SERVICE_M * 3;
    if (near) m.line([S.origin.coord, wp.coord], { color: "#8B95A1", weight: 3, dashed: true });
    m.dot(S.origin.coord, "me"); m.label(S.origin.coord, esc(S.origin.name), "dark o-nw"); fitPts.push(S.origin.coord);
  }
  if (S.here) {
    const rough = S.hereAcc > ROUGH_M;
    if (S.hereAcc && S.hereAcc > 30 && S.hereAcc <= 20000) m.circle(S.here, S.hereAcc);
    if (!custom || distM(S.here, S.origin.coord) > 30) { m.dot(S.here, "me"); m.label(S.here, rough ? "내 위치(대략)" : "내 위치", "o-ne"); }
    if (distM(S.here, (wp || meta.workplaces[0]).coord) <= 40000) fitPts.push(S.here);   // 대략 위치여도 화면에 같이 보여 줌(서울 밖이면 제외)
  }
  m.fit([fitPts], [40, 30]);
  const from = custom ? S.origin.name : wp ? wp.name : null, to = S.destPlace ? S.destPlace.name : dest ? dest.name.replace(" 방면", "") : null;
  $("#home-map-cap").textContent = !from && !to ? "동대문 운행 구역(반경 1km) · 지도를 누르거나 아래에서 출발지를 골라 주세요"
    : `${from || "출발지 선택 전"} → ${to || "목적지 선택 전"}` + (S.hint ? ` · ${S.hint.label || "심야버스 " + S.hint.routes.join(" → ")}` : "") + (from ? "" : " · 지도를 누르면 출발지로 정해요");
}
$("#wp-list").addEventListener("click", (e) => { const b = e.target.closest("[data-wp]"); if (!b) return; const w = wpById(b.dataset.wp); S.origin = { name: w.name, coord: w.coord, src: "pilot" }; S.form.workplace_id = w.id; $("#wp-q").value = ""; renderHome(); });
$("#time-list").addEventListener("click", (e) => { const b = e.target.closest("[data-t]"); if (b) { S.form.ready_time = b.dataset.t; renderHome(); } });
/* 다른 시각: 직접 치면 1분 단위, 눌러서 고르면 시(00~23)·분(5분 단위). 목록은 끝에서 멈춤(돌지 않음) */
function parseTime(v) {
  const d = String(v || "").replace(/[^0-9]/g, "");
  const m = d.length === 3 ? [d[0], d.slice(1)] : d.length === 4 ? [d.slice(0, 2), d.slice(2)] : null;
  if (!m) return null;
  const h = +m[0], mi = +m[1];
  return h <= 23 && mi <= 59 ? `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}` : null;
}
function setCustomTime(t) { S.form.ready_time = t; renderHome(); }
$("#time-custom").addEventListener("input", (e) => {   // 숫자만 쳐도 가운데 ':'를 넣어 줌
  const d = e.target.value.replace(/[^0-9]/g, "").slice(0, 4);
  e.target.value = d.length > 2 ? `${d.slice(0, 2)}:${d.slice(2)}` : d;
});
$("#time-custom").addEventListener("change", (e) => {
  if (!e.target.value) return;
  const t = parseTime(e.target.value);
  if (t) setCustomTime(t); else { toast("시각은 01:45처럼 넣어 주세요"); e.target.value = ""; }
});
$("#time-custom").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } });
function closeTimePop() { $("#time-pop").hidden = true; }
$("#time-pick").addEventListener("click", (e) => {
  e.stopPropagation();
  const pop = $("#time-pop"); if (!pop.hidden) { closeTimePop(); return; }
  const cur = parseTime($("#time-custom").value) || S.form.ready_time || "01:00";
  let h = cur.slice(0, 2), mi = String(Math.floor(+cur.slice(3) / 5) * 5).padStart(2, "0");
  const col = (n, step, sel, k) => Array.from({ length: n }, (_, i) => String(i * step).padStart(2, "0")).map((x) => `<button type="button" data-${k}="${x}" class="${x === sel ? "on" : ""}">${x}</button>`).join("");
  pop.innerHTML = `<div class="tp-col" data-c="h"><small>시</small>${col(24, 1, h, "h")}</div><div class="tp-col" data-c="m"><small>분</small>${col(12, 5, mi, "m")}</div>`;
  pop.hidden = false;
  pop.querySelectorAll(".tp-col").forEach((c) => { const on = c.querySelector(".on"); if (on) c.scrollTop = on.offsetTop - c.clientHeight / 2 + on.clientHeight / 2; });
  pop.onclick = (ev) => {
    ev.stopPropagation();
    const b = ev.target.closest("button"); if (!b) return;
    if (b.dataset.h != null) { h = b.dataset.h; pop.querySelectorAll("[data-h]").forEach((x) => x.classList.toggle("on", x === b)); $("#time-custom").value = `${h}:${mi}`; return; }
    mi = b.dataset.m; closeTimePop(); setCustomTime(`${h}:${mi}`);   // 분을 누르면 확정
  };
});
document.addEventListener("click", (e) => { if (!$("#time-pop").hidden && !e.target.closest(".tp")) { const t = parseTime($("#time-custom").value); closeTimePop(); if (t && t !== S.form.ready_time) setCustomTime(t); } });
$("#find").addEventListener("click", async () => {
  const miss = [!S.form.workplace_id && "출발지", !S.form.ready_time && "퇴근 시각", !S.form.destination_id && "목적지"].filter(Boolean);
  if (miss.length) {
    const typed = !S.form.destination_id && $("#dest-q").value.trim();
    toast(typed ? "가실 곳을 검색 목록에서 골라 주세요" : miss.join(", ") + "을(를) 먼저 골라 주세요"); return;
  }
  const fb = $("#find"), label = fb.textContent; fb.disabled = true; fb.textContent = "길을 찾는 중…";   // 처음엔 실제 도로 경로 계산에 몇 초 걸림
  const done = calcWait();
  try { showDiag(await API.post("/api/diagnose", tripBody())); } catch (err) { toast("진단하지 못했어요: " + err.message); }
  finally { done(); fb.disabled = false; fb.textContent = label; }
});

async function renderBanner() {
  await loadMe();
  const id = myApp.get(); const el = $("#my-banner");
  if (!id) { el.innerHTML = ""; return; }
  try {
    const st = await API.get("/api/applications/" + id);
    const label = st.noshow ? "탑승하지 않아 노쇼로 기록됐어요" : { waiting: `${st.run || ""} 회차 확정을 기다리는 중`, assigned: `탑승 확정 · ${st.board?.time || ""} 탑승`, unassigned: "이번 편성에서 빠졌어요" }[st.status];
    el.innerHTML = `<button class="my-card" data-go="ride"><div class="t">내 신청 <b>${esc(label)}</b><br><span class="muted">${esc(wpById(st.application.workplace_id).name)} → ${esc(destById(st.application.destination_id).name)} · ${st.application.ready_time} 퇴근</span></div>›</button>`;
  } catch (e) { if (e && e.status === 404) { myApp.set(null); el.innerHTML = ""; } }   // 연결 오류로는 신청 번호를 지우지 않음
}

/* ---------------- 화면 2 ---------------- */
/* 카드 문구는 제목 + 짧은 한 줄: 첫 문장만 쓰고, 제목과 같은 말은 되풀이하지 않음 */
function firstSentence(t, head) {
  const m = String(t || "").trim().match(/^[\s\S]*?[.!?](?=\s|$)/), s = (m ? m[0] : String(t || "")).trim();
  const norm = (x) => String(x || "").replace(/[\s.·]/g, "");
  return norm(s) === norm(head) ? "" : s;
}
function showDiag(diag) {
  S.diag = diag; S.lastDiag = diag;
  const q = diag.query, wp = wpById(q.workplace_id), dest = destById(q.destination_id);
  const fromName = diag.origin ? diag.origin.name : wp.name, toName = diag.place ? diag.place.name : dest.name.replace(" 방면", "");
  $("#diag-title").textContent = `${fromName} → ${toName}`;
  $("#diag-time").textContent = q.ready_time;
  $("#diag-sub").innerHTML = `${esc(fromName)} · ${q.ready_time} 퇴근 기준 ${diag.is_example ? "" : '<span class="ex">(서울시 시각표·실제 도착 기준)</span>'}`;
  const big = diag.recommended_option_id === "shuttle_transfer";
  const none = !diag.options.some((o) => o.available);   // 탈 수 있는 편이 없으면 확인 표시 대신 주의 표시
  $("#diag-warn").className = "warn" + (big || none ? "" : " ok");
  const sw = diag.subway && diag.subway.station ? `<p class="subway-line"><span class="ex">참고</span> 🚇 ${esc(diag.subway.message)}</p>` : "";
  $("#diag-warn").innerHTML = `<div class="ic">${big || none ? "!" : "✓"}</div><div><b>${esc(diag.headline)}</b>${firstSentence(diag.message, diag.headline) ? `<p>${esc(firstSentence(diag.message, diag.headline))}</p>` : ""}${sw}</div>`;
  const out = $("#diag-out"), notes = [];
  if (diag.outside_area) notes.push(`<b>출발지가 동대문 밖이에요</b><p>${esc(firstSentence(diag.outside_area.message.replace(/^대상 지역 외입니다\.\s*/, "")))}</p>`);
  if (diag.far_shuttle && diag.headline === "합승 셔틀 운행 범위 밖이에요") { /* 위 카드가 같은 말을 하므로 따로 적지 않음 */ }
  else if (diag.far_shuttle) notes.push(`<b>합승 셔틀 운행 범위 밖이에요</b><p>${esc(firstSentence(diag.far_shuttle.message))}</p>`);
  else if (diag.far_place) notes.push(`<b>목적지가 노선에서 멀어요</b><p>${esc(firstSentence(diag.far_place.message))}</p>`);
  if (diag.no_shuttle) notes.push(`<b>이 시각엔 합승 셔틀이 없어요</b><p>${esc(firstSentence(diag.no_shuttle.message))}</p>`);
  out.hidden = !notes.length; out.innerHTML = notes.join("");
  const recOpt = diag.options.find((o) => o.id === diag.recommended_option_id && o.available);
  S.opt = recOpt ? recOpt.id : (diag.options.find((o) => o.available) || diag.options[0]).id;   // 추천 안(대중교통 먼저)을 먼저 보여 줌
  go("diag");
  if (!S.maps.diag) S.maps.diag = JMap.create($("#diag-map"), { zoomControl: false });
  renderOpt();
}
/* 본인 부담 내역과 택시 비교 */
function fareParts(o) {
  const p = o.fare_parts; if (!p) return "";
  const xs = [p.shuttle && `셔틀 ${won(p.shuttle)}`, p.bus && `심야버스 ${won(p.bus)}`, p.taxi && `택시 ${won(p.taxi)}`].filter(Boolean);
  return xs.length > 1 ? ` (${xs.join(" + ")})` : "";
}
function taxiLine(o, diag) {
  const t = diag.taxi; if (!t || o.vs_taxi == null) return "";
  return `<p class="taxi-cmp">🚕 같은 길 택시 약 ${won(t.fare)} (${t.km}km · ${t.band}) → <b>${won(o.vs_taxi)} 아껴요</b></p>`;
}
function renderOpt() {
  const diag = S.diag, o = diag.options.find((x) => x.id === S.opt), none = !diag.options.some((x) => x.available);
  $("#opt-tabs").innerHTML = diag.options.map((x) =>
    `<button class="${x.id === S.opt ? "on" : ""}" data-opt="${x.id}" ${x.available ? "" : "disabled style='opacity:.4'"}>${esc(x.title)}${x.id === diag.recommended_option_id && !none ? '<span class="rec-tag">추천</span>' : ""}</button>`).join("");
  $("#diag-legs").innerHTML = o.available ? o.legs.map((l) =>
    `<div class="leg ${l.kind}"><i class="c"></i><div class="t"><b>${esc(l.label)}</b><p>${esc(l.detail)}</p></div><span class="tm">${l.start}</span></div>`).join("")
    + `<div class="leg"><i class="c" style="border-color:#333D4B"></i><div class="t"><b>${o.arrive} 도착</b><p>바깥 대기 ${o.outdoor_wait_min}분 · 본인 부담 ${o.id === "bus_only" ? "약 " : "예상 "}${won(o.total_fare ?? o.fare)}${fareParts(o)}</p>${taxiLine(o, diag)}</div></div>`
    : (firstSentence(o.note, diag.headline) ? `<p class="muted">${esc(o.note)}</p>` : "")
      + (none && diag.taxi ? `<p class="taxi-cmp">🚕 택시로 가면 약 ${won(Math.round(diag.taxi.fare / 100) * 100)}${diag.taxi.km ? ` · 약 ${Math.round(diag.taxi.km)}km` : ""}${diag.taxi.band ? ` (${esc(diag.taxi.band)} 할증 기준 추정)` : ""}</p>` : "");
  const btn = $("#apply");
  if (o.id === "bus_only") { btn.textContent = "카카오맵에서 이어보기 ↗"; $("#diag-note").textContent = "버스는 신청 없이 카카오맵 대중교통 길찾기로 이어서 안내해요"; }
  else if (o.id === "walk_only") { btn.textContent = "카카오맵에서 이어보기 ↗"; $("#diag-note").textContent = "가까운 거리라 셔틀 신청 없이 카카오맵 도보 길찾기로 이어서 안내해요" + (o.note ? ` · ${o.note}` : ""); }
  else {
    btn.textContent = "합승 셔틀 신청";
    const optIn = o.id === "shuttle_direct" && diag.recommended_option_id !== "shuttle_direct";
    $("#diag-note").textContent = `신청 마감 ${diag.apply_deadline || "-"} · 마감 때 탑승 확정을 알려드려요` + (o.note ? ` · ${o.note}` : "")
      + (optIn ? " · 인원이 모이고 자리가 있으면 배정돼요" : "");
  }
  const closed = !!diag.deadline_passed && o.id !== "bus_only" && o.id !== "walk_only";   // 이 회차 신청 마감이 지남
  if (closed) { btn.textContent = "신청이 마감됐어요"; $("#diag-note").textContent = `${diag.run || ""} 회차 신청은 ${diag.apply_deadline || ""}에 마감됐어요. 퇴근 시각을 늦춰 다음 회차를 찾거나 버스 안내를 이용해 주세요`; }
  if (none) $("#diag-note").textContent = "";   // 탈 수 있는 편이 없을 때는 이어보기 안내를 붙이지 않음
  btn.disabled = !o.available || closed;
  const dc = $("#drop-card"), dr = dropOf(o);
  dc.hidden = !(o.available && dr);
  if (!dc.hidden) dc.innerHTML = `<div class="pin">${STOP_SVG}</div><div><small>예상 하차 정류소</small><b>${esc(dr.stop)}</b><p>${dr.walk ? `내려서 ${esc(dr.to)}까지 걸어서 ${dr.walk}분 · ` : ""}${diag.run ? `${diag.run} 출발 회차 · ` : ""}${o.arrive} 도착 예정</p><p class="muted">최종 하차 정류소는 출발 20분 전 확정 때 알려드려요.</p></div>`;
  drawLegs(S.maps.diag, o, diag.query);
}
$("#opt-tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-opt]"); if (b && !b.disabled) { S.opt = b.dataset.opt; renderOpt(); } });
$("#apply").addEventListener("click", async () => {
  if (S.opt === "bus_only") { openKakaoDirections(); return; }
  if (S.opt === "walk_only") { openKakaoDirections("walk"); return; }
  openConfirm(S.diag, S.opt, "form");
});

function drawLegs(m, o, q) {
  m.clear(); const paths = [];
  const color = { walk: "#8B95A1", shuttle: "#0F9F6E", drive: "#0F9F6E", bus: "#2F5BEA", taxi: "#FFB800" };
  for (const l of o.legs || []) if (l.path?.length) { m.line(l.path, { color: color[l.kind], dashed: l.kind === "walk" || l.kind === "taxi", weight: l.kind === "walk" ? 3 : l.kind === "taxi" ? 4 : 6 }); paths.push(l.path); }
  const wp = wpById(q.workplace_id), dest = destById(q.destination_id), hub = S.meta.hub;
  const pk = S.meta.pickup_points.find((p) => p.id === wp.pickup_id);
  const dg = S.diag || {};
  if (dg.origin) { m.dot(dg.origin.coord, "me"); m.label(dg.origin.coord, dg.origin.name, "dark o-nw"); } else markMe(m, wp);
  if (o.id !== "bus_only") { m.dot(pk.coord, pk.temporary ? "temp" : ""); m.label(pk.coord, pk.name.split(" (")[0], (pk.temporary ? "temp " : "") + "o-l"); }
  if (o.id === "shuttle_transfer") { m.dot(hub.coord, "blue"); m.label(hub.coord, "DDP 환승", "o-b"); }
  const bl = (o.legs || []).find((l) => l.kind === "bus" && l.board_coord);
  if (bl) { m.dot(bl.board_coord, "blue"); m.label(bl.board_coord, `🚏 ${esc(bl.board)} · ${esc(bl.route)} 승차`, "o-ne"); }
  if (dg.place) { const end = o.id !== "shuttle_direct" && o.legs?.length ? o.legs[o.legs.length - 1].path?.[0] : null; if (end) { m.dot(end, "gray"); m.label(end, "하차", "o-l"); } m.dot(dg.place.coord, "blue"); m.label(dg.place.coord, dg.place.name, "dark"); }
  else { m.dot(dest.coord, "gray"); m.label(dest.coord, dest.stop_name, "dark"); }
  m.fit(paths.length ? paths : [[wp.coord, dest.coord]], JBDevice.isPC ? [80, 80] : [40, 40]);
}

async function doApply(query, via, option) {
  try {
    const r = await API.post("/api/applications", { ...tripBody(query), via, option, home_area: S.form.home_area || "" });
    myApp.set(r.application.id);
    if (via === "form") go("ride");
    return r;
  } catch (err) {
    if (err.status === 401) { JBAuth.set(""); S.me = null; renderMeChip(); return new Promise((res, rej) => openLogin(() => doApply(query, via, option).then(res, rej))); }
    toast("신청하지 못했어요: " + err.message); throw err;
  }
}

/* ---------------- 화면 1-2 AI 귀가비서 ---------------- */
const chat = $("#chat");
function addMsg(html, me = false, cls = "") { const d = document.createElement("div"); d.className = `msg ${me ? "me" : ""} ${cls}`; d.innerHTML = html; chat.appendChild(d); chat.scrollTop = chat.scrollHeight; return d; }
function addEl(el) { chat.appendChild(el); chat.scrollTop = chat.scrollHeight; }
function openChat() {
  go("chat");
  if (!chat.children.length) {
    const now = new Date(); addEl(Object.assign(document.createElement("div"), { className: "stamp", textContent: `오늘 ${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}` }));
    S.chatCtx = S.form.workplace_id ? { workplace_id: S.form.workplace_id } : {};
    addMsg(`퇴근 시각과 가실 곳을 말씀해 주세요.` + (S.form.workplace_id ? `\n<span class="muted small">근무지는 ${esc(wpById(S.form.workplace_id).name)}(으)로 알고 있을게요.</span>` : `\n<span class="muted small">근무지(건물 이름)도 함께 말씀해 주세요.</span>`));
  }
  renderQuick();
  setTimeout(() => $("#chat-text").focus(), 100);
}
$("#open-chat").addEventListener("click", openChat);   // 음성은 채팅 화면의 마이크를 눌렀을 때만 듣기 시작
/* 빠른 버튼: 지금 상황에 맞는 것만. 귀가편 찾기는 예시 문장을 입력칸에 넣어 고쳐 쓰게, 문의·신청은 바로 보냄 */
function renderQuick() {
  const ctx = S.chatCtx || {}, has = (k) => !!ctx[k];
  const fill = (label, text) => ({ label, text, fill: true });
  const ask = (label, text) => ({ label, text: text || label });
  let items;
  if (S.lastDiag) items = [ask("이 경로로 신청해 줘"), ask("다른 방법 보기"), ask("요금은 얼마예요?"), ask("취소하면 수수료 있어요?")];
  else if (has("workplace_id") || has("destination_id") || has("ready_time"))
    items = [!has("ready_time") && fill("퇴근 시각 말하기", "새벽 1시 40분에 끝나요"), !has("destination_id") && fill("가실 곳 말하기", "왕십리역으로 가요"),
             !has("workplace_id") && fill("근무지 말하기", "두타몰에서 일해요"), ask("셔틀은 몇 시에 출발해요?")].filter(Boolean);
  else items = [fill("🚐 귀가편 찾기", "두타몰에서 1시 40분 퇴근, 왕십리 가요"), ask("요금은 얼마예요?"), ask("셔틀은 몇 시에 출발해요?"), ask("취소하면 수수료 있어요?")];
  S.quick = items;
  $("#quick").innerHTML = items.map((t, i) => `<button class="${t.fill ? "fill" : ""}" data-q="${i}">${esc(t.label)}</button>`).join("");
}
$("#quick").addEventListener("click", (e) => {
  const b = e.target.closest("[data-q]"); if (!b) return;
  const q = S.quick[+b.dataset.q];
  if (q.fill) { const box = $("#chat-text"); box.value = q.text; box.focus(); box.setSelectionRange(0, q.text.length); toast("내 조건으로 고쳐서 보내 주세요"); }
  else send(q.text);
});
$("#chat-form").addEventListener("submit", (e) => { e.preventDefault(); const t = $("#chat-text").value.trim(); if (S.sending) { if (t) toast("앞의 답을 기다리는 중이에요. 잠시 뒤에 보내 주세요"); return; } if (t) send(t); $("#chat-text").value = ""; });

function canShuttle(diag) { const o = diag && diag.options.find((x) => x.id === "shuttle_direct"); return !!(o && o.available && diag.run && !diag.deadline_passed); }
function chatApply(diag) {
  if (!canShuttle(diag)) { addMsg(diag && diag.deadline_passed ? "이 회차는 신청이 마감됐어요. 퇴근 시각을 늦춰 다음 회차를 찾아볼까요?" : "이 시각에는 탈 수 있는 합승 셔틀이 없어요. 버스 안내를 이용하시거나 퇴근 시각을 바꿔 말씀해 주세요."); return Promise.resolve(); }
  return new Promise((resolve, reject) => openConfirm(diag, "shuttle_direct", "assistant", (res) => {
    if (!res) { addMsg("알겠어요, 신청하지 않았어요."); return resolve(); }
    addMsg(`${res.apply_deadline || ""} 마감 전에 신청했어요.\n마감(출발 20분 전) 때 탑승 확정을 알려드릴게요.`);
    const b = document.createElement("button"); b.className = "btn btn-line btn-sm"; b.style.alignSelf = "flex-start"; b.textContent = "내 귀가편 보기"; b.dataset.go = "ride"; addEl(b);
    resolve(res);
  }, reject));
}
function josaRo(t) {   // 받침에 맞춰 '로/으로'
  const c = (String(t).match(/[가-힣0-9](?=[^가-힣0-9]*$)/) || [""])[0];
  if (!c) return "(으)로";
  if (/[0-9]/.test(c)) return "136780".includes(c) ? "으로" : "로";
  const j = (c.charCodeAt(0) - 0xAC00) % 28;
  return j === 0 || j === 8 ? "로" : "으로";
}
const HERE_RE = /(현|지금|내|현재)\s*위치|여기서|여기에서|^\s*여기\s*$/;
function hereCoord() {   // 대화에서 '현 위치'라고 했을 때: 최근(2분 안) 받은 위치가 있으면 그걸, 없으면 새로 받음
  if (S.here && S.hereAt && Date.now() - S.hereAt < 120000 && !(S.hereAcc > ROUGH_M)) return Promise.resolve(S.here);
  if (!navigator.geolocation || !window.isSecureContext) { addMsg("이 화면에서는 현재 위치를 받을 수 없어요. 근무지 이름을 말씀해 주세요."); return Promise.resolve(null); }
  return new Promise((ok) => navigator.geolocation.getCurrentPosition((pos) => {
    S.here = [pos.coords.latitude, pos.coords.longitude]; S.hereAcc = pos.coords.accuracy || null; S.hereAt = Date.now();
    if (S.hereAcc > ROUGH_M) { addMsg("위치가 대략적이라(와이파이·GPS 꺼짐) 출발지로 쓰기 어려워요. 근무지 이름을 말씀해 주세요."); ok(null); } else ok(S.here);
  }, (err) => { addMsg(err.code === 1 ? "위치 권한이 꺼져 있어요. 브라우저 설정에서 위치를 허용하거나 근무지 이름을 말씀해 주세요." : "위치를 확인하지 못했어요. 근무지 이름을 말씀해 주세요."); ok(null); },
  { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 }));
}
async function send(text) {
  if (S.sending) return;   // 답을 기다리는 동안 겹쳐 보내지 않음
  S.sending = true;
  try { await send1(text); } finally { S.sending = false; }
}
async function send1(text) {
  const mine = addMsg(esc(text), true);
  await S.ready;
  const typing = addMsg("입력 중…", false, "typing");
  // 답이 늦으면 경로 계산 중임을 알림(말을 읽은 뒤 경로·버스 시각·셔틀 회차를 계산하는 데 몇 초 걸림)
  const slow = [setTimeout(() => { typing.textContent = "말씀하신 내용을 확인하고 있어요…"; }, 2500),
                setTimeout(() => { typing.textContent = "귀가편을 계산하고 있어요. 조금만 기다려 주세요…"; }, 6000)];
  const quiet = () => slow.forEach(clearTimeout);
  try {
    const here = HERE_RE.test(text) ? await hereCoord() : null;   // '현 위치'라고 하면 GPS 좌표를 같이 보냄
    const r = await API.post("/api/assistant", { text, context: S.chatCtx, history: S.chatLog.slice(-8), ...(here ? { here: { name: "현재 위치", coord: here } } : {}) });
    quiet(); typing.remove();
    const p = r.parse;
    if (r.heard) {   // 영문 자판 상태로 친 한글을 바꿔 읽었을 때: 내 말풍선을 한글로 고치고 한 줄로 알림
      text = r.heard; mine.textContent = text;
      addMsg(`‘${esc(text)}’${josaRo(text)} 알아들었어요.`, false, "heard");
    }
    S.chatLog.push({ role: "user", text }); if (p.reply) S.chatLog.push({ role: "assistant", text: p.reply });
    if (p.intent === "apply") {
      if (!S.lastDiag) { addMsg("먼저 퇴근 시각과 가실 곳을 알려 주세요."); return; }
      chatApply(S.lastDiag).catch((err) => { if (err && err.status !== 401) addMsg("신청하지 못했어요. " + esc(err.message || "")); });  // 말로는 바로 신청하지 않고 확인 창에서 한 번 더 확인 (#20 오신청 방지)
      return;
    }
    if (p.intent === "alternatives") { if (S.lastDiag) showDiag(S.lastDiag); else addMsg("먼저 퇴근 시각과 가실 곳을 알려 주세요."); return; }
    S.chatCtx = r.context; renderQuick();
    const { place, origin, ...rest } = r.context || {};
    Object.assign(S.form, rest);
    if (origin && origin.coord) S.origin = { name: origin.name, coord: origin.coord, src: "gps", chat: true };
    else if (S.origin && S.origin.chat) S.origin = null;   // 대화에서 근무지를 새로 말하면 앞의 현재 위치는 버림
    if (place) { S.destPlace = place; $("#dest-q").value = $("#dest-q").dataset.picked = place.name; } else if (rest.destination_id && !place) S.destPlace = null;
    renderHome();
    if (p.reply) addMsg(esc(p.reply));
    if (!r.diagnosis && (p.intent === "trip" || p.place_rejected)) { S.lastDiag = null; setTimeout(renderQuick, 0); }   // 조건이 바뀌어 다시 묻는 중이면 예전 경로로 신청하지 않게
    if (r.diagnosis) { S.lastDiag = r.diagnosis; setTimeout(renderQuick, 0); addEl(recCard(r.diagnosis)); addEl(Object.assign(document.createElement("div"), { className: "src", textContent: "참고: " + r.diagnosis.sources.join(" · ") })); }
  } catch (err) {
    quiet(); typing.remove();
    console.warn("assistant", err);
    // 서버가 준 안내 문장(한국어)만 보여 주고, 프로그램 오류 원문은 숨김
    const msg = err && err.status && /[가-힣]/.test(err.message || "") ? err.message + " " : "";
    addMsg(`${esc(msg)}잠시 연결이 고르지 않았어요. 퇴근 시각, 근무지(건물 이름), 가실 곳을 한 번 더 말씀해 주시겠어요?`);
  }
}
function recCard(diag) {
  const o = diag.options.find((x) => x.id === diag.recommended_option_id && x.available) || diag.options.find((x) => x.available);
  if (!o) {   // 탈 수 있는 편이 없을 때: 이유와 택시 예상 요금, 결과 화면으로 가는 버튼
    const el = document.createElement("div"); el.className = "rec";
    const tx = diag.taxi ? `<p>택시로 가면 약 ${won(Math.round(diag.taxi.fare / 100) * 100)}${diag.taxi.km ? ` · 약 ${Math.round(diag.taxi.km)}km` : ""}${diag.taxi.band ? ` · ${esc(diag.taxi.band)} 할증 기준 추정` : ""}</p>` : "";
    el.innerHTML = `<div class="k">${esc(diag.headline)}</div><p>${esc(diag.options.map((x) => x.note).filter(Boolean).join(" · "))}</p>${tx}
      <div class="row"><button class="btn btn-line btn-sm" data-act="more">결과 화면으로 이동</button></div>`;
    el.querySelector("[data-act=more]").onclick = () => showDiag(diag);
    return el;
  }
  const dest = destById(diag.query.destination_id);
  const total = o.legs.reduce((a, l) => a + l.minutes, 0) || 1;
  const col = { walk: "#8B95A1", wait: "#E5E8EB", shuttle: "#0F9F6E", drive: "#0F9F6E", bus: "#2F5BEA", taxi: "#FFB800" };
  let legs = [...o.legs];
  if (o.id === "shuttle_transfer") { const sh = legs.find((l) => l.kind === "shuttle"), bus = legs.find((l) => l.kind === "bus"); const w = toMin(bus.start) - toMin(sh.end); legs.splice(2, 0, { kind: "wait", minutes: w }); }
  const el = document.createElement("div"); el.className = "rec";
  const shuttle = legs.find((l) => l.kind === "shuttle"), bus = legs.find((l) => l.kind === "bus");
  const line = o.id === "shuttle_transfer" ? `${shuttle.start} ${esc(shuttle.detail.split(" → ")[0])} 승차 → DDP → ${esc(bus.label)}` : o.legs.map((l) => esc(l.label)).join(" → ");
  el.innerHTML = `<div class="k">${o.id === diag.recommended_option_id ? "추천 · " : ""}${esc(o.title)}</div>
    <h4>${o.arrive} ${esc(diag.place ? diag.place.name : dest.stop_name.split(" ")[0])} 도착</h4>
    <div class="bar">${legs.map((l) => `<i style="flex:${Math.max(l.minutes, 2)};background:${col[l.kind]}"></i>`).join("")}</div>
    <p>${line}</p>${o.id === "walk_only" ? `<p>본인 부담 0원 · 기다림 없음${diag.taxi ? ` · 택시보다 ${won(diag.taxi.fare)} 아껴요` : ""}</p>` : `<p>본인 부담 ${o.id === "bus_only" ? "약 " : "예상 "}${won(o.total_fare ?? o.fare)}${diag.taxi && o.vs_taxi != null ? ` · 택시보다 ${won(o.vs_taxi)} 저렴` : ""} · ${o.id === "bus_only" ? "정류장 대기" : "환승 대기 약"} ${o.outdoor_wait_min}분</p>`}
    <div class="row"><button class="btn btn-primary btn-sm" data-act="apply">이 경로로 신청</button><button class="btn btn-line btn-sm" data-act="more">결과 화면으로 이동</button></div>`;
  el.querySelector("[data-act=apply]").onclick = async (e) => { addMsg("이 경로로 신청", true); e.target.disabled = true; try { await chatApply(diag); } catch (err) { if (!err || err.status !== 401) addMsg("신청하지 못했어요. " + esc((err && err.message) || "")); } finally { e.target.disabled = false; } };
  el.querySelector("[data-act=more]").onclick = () => showDiag(diag);
  if (o.id === "bus_only") el.querySelector("[data-act=apply]").textContent = "셔틀도 신청";
  if (o.id === "walk_only" || !canShuttle(diag)) el.querySelector("[data-act=apply]").remove();
  return el;
}
// 음성 입력: 마이크를 눌렀을 때만 듣고, 듣는 동안 '듣고 있어요' 판을 띄움. 다 들으면 알아들은 말을 바로 보냄
(function () {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const btn = $("#mic"), box = $("#chat-text"), panel = $("#voice-panel"), vt = $("#vp-text");
  if (!SR) { btn.onclick = () => toast("이 브라우저는 음성 입력을 지원하지 않아요. 글로 입력해 주세요."); return; }
  const rec = new SR(); rec.lang = "ko-KR"; rec.interimResults = true; rec.continuous = false;
  let on = false, said = "", cancelled = false;
  const show = (v) => { panel.hidden = !v; btn.classList.toggle("rec-on", v); btn.setAttribute("aria-label", v ? "음성 입력 멈추기" : "음성으로 입력"); box.disabled = v; };
  rec.onresult = (e) => { said = Array.from(e.results).map((r) => r[0].transcript).join("").trim(); vt.textContent = said || "…"; vt.classList.toggle("idle", !said); };
  rec.onend = () => {
    on = false; show(false);
    if (!cancelled && said) { box.value = (box.value.trim() ? box.value.trim() + " " : "") + said; { const f = $("#chat-form"); f.requestSubmit ? f.requestSubmit() : f.dispatchEvent(new Event("submit", { cancelable: true })); } }   // 다 들으면 바로 보냄(보내기 버튼 다시 누를 필요 없음)
    else if (!cancelled) toast("말씀을 듣지 못했어요. 다시 눌러 말씀해 주세요");
  };
  rec.onerror = (e) => { if (e.error === "not-allowed" || e.error === "service-not-allowed") toast("마이크 사용을 허용해 주세요"); };
  const start = () => { said = ""; cancelled = false; vt.textContent = "말씀하시면 여기에 글자로 보여요"; vt.classList.add("idle"); on = true; show(true); try { rec.start(); } catch { on = false; show(false); } };
  btn.onclick = () => (on ? rec.stop() : start());
  $("#vp-done").onclick = () => rec.stop();
  $("#vp-cancel").onclick = () => { cancelled = true; try { rec.abort(); } catch { rec.stop(); } };
})();

/* ---------------- 화면 5 배정된 귀가편 ---------------- */
/* 출발지 → 셔틀 승차 정류장 도보 길 (지도) */
function drawWalk(m, w, tag) {
  if (!w) return;
  const path = w.path && w.path.length > 1 ? w.path : [w.from_coord, w.to_coord];
  m.line(path, { color: "#8B95A1", weight: 4, dashed: true });
  m.dot(w.from_coord, "me"); m.label(w.from_coord, esc(w.from), w.to_coord[1] > w.from_coord[1] ? "dark" : "dark o-l");
  m.dot(w.to_coord); m.label(w.to_coord, `🚐 ${esc(w.to)} · ${tag}`, w.to_coord[1] > w.from_coord[1] ? "green o-l" : "green");
  if (w.minutes != null) { const mid = path[Math.floor(path.length / 2)]; m.label(mid, `🚶 ${w.minutes}분 · ${w.m >= 1000 ? (w.m / 1000).toFixed(1) + "km" : w.m + "m"}`, "o-b"); }
  m.fit([path], [40, Math.min(120, Math.round((window.innerHeight * 0.4 || 400) * 0.22))]);   // 화면이 낮은 휴대폰에서도 표시가 보이게
}
function walkCard(w) {
  if (!w) return "";
  const d = w.m >= 1000 ? `${(w.m / 1000).toFixed(1)}km` : `${w.m}m`;
  return `<div class="walk-card"><div class="pin">🚶</div><div><small>승차 정류장까지 걸어서</small><b>${w.minutes}분 · ${d}</b><p>${esc(w.from)} → ${esc(w.to)}${w.approx ? " (직선 거리로 어림)" : ""}</p></div></div>`;
}
function nowMinutes() { return toMin(clockNow()); }
async function loadRide() {
  const id = myApp.get(), sh = $("#ride-sheet");
  if (!S.maps.ride) S.maps.ride = JMap.create($("#ride-map"), { zoomControl: false });
  const m = S.maps.ride;
  if (!id) {
    // 이 브라우저에 신청 번호가 없더라도 로그인돼 있으면 서버에 오늘 신청이 있는지 한 번 더 확인
    if (JBAuth.token() && !S.rideRecheck) { S.rideRecheck = true; try { await loadMe(); } finally { S.rideRecheck = false; } if (myApp.get()) return loadRide(); }
    m.clear(); sh.dataset.key = "";
    sh.innerHTML = `<div class="grab"></div><div class="state-box" style="background:var(--soft)"><h2>신청한 귀가편이 없어요</h2><p>조건을 입력하고 합승 셔틀을 신청해 보세요.</p></div><button class="btn btn-primary btn-block" data-go="home">귀가편 찾기</button>`; return;
  }
  let st;
  try { st = await API.get("/api/applications/" + id); }
  catch (e) {
    // 신청이 정말 없을 때(404)만 지움. 공유 창을 띄우는 동안 앱이 뒤로 가거나 잠깐 연결이 끊긴 경우엔 그대로 두고 다시 시도
    if (e && e.status === 404) { myApp.set(null); return loadRide(); }
    if (!sh.dataset.key) { sh.innerHTML = `<div class="grab"></div><div class="state-box" style="background:var(--soft)"><h2>신청 정보를 불러오지 못했어요</h2><p>연결이 고르지 않아요. 잠시 뒤 다시 불러올게요.</p></div><button class="btn btn-line btn-block" id="ride-retry">다시 불러오기</button>`; $("#ride-retry").onclick = () => loadRide(); }
    return;
  }
  if (st.now) setClock({ now: st.now, custom: S.clockCustom });
  const a = st.application, wp = wpById(a.workplace_id), dest = destById(a.destination_id);
  const key = st.status + (st.published_at || "") + (st.boarded_at || "") + (st.noshow ? "N" : "");
  if (sh.dataset.key === key) { if (st.status === "assigned" || st.status === "waiting") updateLive(id, m); return; }
  sh.dataset.key = key;
  const prev = S.rideSeen && S.rideSeen.id === id ? S.rideSeen.status : null;
  S.rideSeen = { id, status: st.status };
  if (prev === "waiting" && st.status !== "waiting" && !st.noshow) rideBanner(st);   // 화면을 열어 둔 채 운행이 확정된 순간

  if (st.status === "waiting") {
    m.clear();
    const rp = a.ride_path && a.ride_path.length > 1 ? a.ride_path : null;
    if (rp) {   // 승차 뒤 예상 셔틀 운행 동선(확정 때 같은 방향 사람에 따라 조금 달라질 수 있음)
      m.line(rp, { color: "#0F9F6E", weight: 5 });
      const end = rp[rp.length - 1]; m.dot(end, "gray"); m.label(end, `🚐 ${esc(a.drop_est || "예상 하차")}`, "dark");
    }
    drawWalk(m, st.walk, "승차 예정");
    if (rp) m.fit([rp, ...(st.walk && st.walk.path ? [st.walk.path] : [])], [36, 60]);   // 걷는 길 + 셔틀 동선이 함께 보이게
    sh.innerHTML = `<div class="grab"></div><span class="pill pill-orange">운행 확정 대기</span>
      <div class="state-box" style="background:var(--soft)"><h2>신청이 접수됐어요</h2><p>${a.apply_deadline ? `<b>${a.apply_deadline}</b> 신청 마감(출발 20분 전)` : "회차 마감"} 때 신청을 모아 운행을 확정하면, 이 화면에 탑승 확정과 승차 시각·장소·내리는 정류소·요금이 표시돼요. 화면을 열어 두면 자동으로 새로 고쳐요.</p></div>
      ${a.drop_est ? `<div class="drop-card"><div class="pin">${STOP_SVG}</div><div><small>예상 하차 정류소</small><b>${esc(a.drop_est)}</b><p>${a.place ? `${esc(a.place.name)} 근처 · ` : ""}확정 때 최종 하차 정류소를 알려드려요</p></div></div>` : ""}
      <div id="push-box"></div>
      ${walkCard(st.walk)}
      <div class="kv"><span>신청 번호</span><b>${a.id}</b><span>탈 회차</span><b>${a.run ? a.run + " 출발" : "-"}</b><span>출발지</span><b>${esc(a.origin ? a.origin.name : wp.name)}</b><span>퇴근 예정</span><b>${a.ready_time} (최대 대기 ${a.max_wait_min}분)</b>${a.place ? `<span>도착지</span><b>${esc(a.place.name)}</b>` : `<span>도착지</span><b>${esc(dest.name)}</b>`}${a.fare_est ? `<span>예상 요금</span><b>${won(a.fare_est)}</b>` : ""}<span>신청 방법</span><b>${a.via === "assistant" ? "AI 귀가비서" : "직접 입력"}</b></div>
      <button class="btn btn-line btn-block" id="qr-wait">🎫 QR 승차권 확인</button>
      <div id="safe-box"></div>
      <button class="btn btn-line btn-block" id="cancel">신청 취소</button>`;
    $("#cancel").onclick = () => openCancel(id);
    $("#qr-wait").onclick = async () => {   // 확정 전: 아직 QR이 없다고 안내. 그새 확정됐으면 화면을 새로 그려 QR을 보여 줌
      let s2; try { s2 = await API.get("/api/applications/" + id); } catch { s2 = null; }
      if (s2 && s2.status === "assigned" && !s2.noshow) { sh.dataset.key = ""; await loadRide(); toast("탑승이 확정됐어요. QR 승차권을 확인해 주세요"); showQR(id, s2); return; }
      if (s2 && s2.status === "unassigned") { sh.dataset.key = ""; loadRide(); return; }
      toast(`아직 탑승이 확정되지 않았어요. ${a.apply_deadline ? a.apply_deadline + " 마감 때 " : ""}운행이 확정되면 QR 승차권이 배정돼요`);
    };
    renderPush();
    updateLive(id, m);
    return;
  }
  if (st.noshow) {
    sh.innerHTML = `<div class="grab"></div><span class="pill pill-gray">노쇼 기록</span>
      <div class="state-box noshow-box"><h2>탑승하지 않으셨어요</h2><p>${st.board ? `${st.board.time} ${esc(st.board.name.split(" (")[0])}에서` : "확정된 셔틀에"} 승차 확인이 없어 노쇼로 기록됐어요. 요금은 100% 부과돼요.</p>
      <p class="muted small">최근 ${S.meta.policy.noshow.window_days}일 안에 ${S.meta.policy.noshow.limit}번이 되면 ${S.meta.policy.noshow.block_days}일 동안 신청이 제한돼요. 오늘 밤에는 다시 신청할 수 없어요.</p></div>
      <button class="btn btn-primary btn-block" data-go="home">처음으로</button>`;
    return;
  }
  if (st.status === "unassigned") {
    const alt = st.alternative;
    m.clear(); markMe(m, wp); if (alt?.legs) alt.legs.forEach((l) => l.path?.length && m.line(l.path, { color: l.kind === "bus" ? "#2F5BEA" : "#8B95A1", dashed: l.kind === "walk" }));
    m.dot(dest.coord, "gray"); m.label(dest.coord, dest.stop_name, "dark"); m.fit([[wp.coord, dest.coord], ...(alt?.legs || []).map((l) => l.path)], 40);
    sh.innerHTML = `<div class="grab"></div><span class="pill pill-gray">이번 회차 미편성</span>
      <div class="state-box" style="background:var(--red-l)"><h2>이번에는 셔틀이 편성되지 않았어요</h2><p><b>사유</b> · ${esc(st.reason)}</p><p class="muted small">${st.published_at} 운영자 확정 기준</p></div>
      ${alt && alt.available ? `<h3 style="margin:16px 0 4px">대신 이렇게 가실 수 있어요</h3><div class="legs">${alt.legs.map((l) => `<div class="leg ${l.kind}"><i class="c"></i><div class="t"><b>${esc(l.label)}</b><p>${esc(l.detail)}</p></div><span class="tm">${l.start}</span></div>`).join("")}</div><p class="muted small">${alt.arrive} 도착 예정</p>` : ""}
      ${alt && alt.available ? `<button class="btn btn-primary btn-block" id="kko">카카오맵에서 이어보기 ↗</button>` : ""}
      ${st.taxi_share ? `<div class="taxi-share"><h3>🚕 ${st.taxi_share.people > 1 ? `같은 방향 ${st.taxi_share.people}명 택시 합승` : "택시로 가시면"}</h3><p>${esc(st.taxi_share.message)}</p>${st.taxi_share.people > 1 ? `<p class="big">1인 약 <b>${won(st.taxi_share.each)}</b></p>` : ""}</div>` : ""}
      ${st.priority_next ? `<p class="muted small" style="margin:8px 0 0">다음 신청 때는 먼저 태워 드려요.</p>` : ""}
      <button class="btn btn-line btn-block" id="re" style="margin-top:8px">조건 바꿔 다시 신청</button>`;
    $("#re").onclick = () => { myApp.set(null); go("home"); };
    const kb = $("#kko"); if (kb) kb.onclick = () => { S.diag = { query: { workplace_id: a.workplace_id, destination_id: a.destination_id }, origin: a.origin, place: a.place, options: [alt] }; openKakaoDirections(alt.id === "walk_only" ? "walk" : "traffic"); };
    return;
  }
  // assigned
  // 셔틀 운행선은 그리지 않고, 출발지에서 승차 정류장까지 걷는 길만 보여 줌
  m.clear(); drawWalk(m, st.walk || { from: wp.name, from_coord: wp.coord, to: st.board.name.split(" (")[0], to_coord: st.board.coord, path: [wp.coord, st.board.coord] }, `${st.board.time} 승차`);
  const left = toMin(st.board.time) - toMin(st.now || clockNow());
  const leftTxt = left >= 0 && left < 180 ? `${left}분 남음` : "";
  const colors = { board: "#0F9F6E", transfer: "#2F5BEA", alight: "#8B95A1", arrive: "#4E5968" };
  sh.innerHTML = `<div class="grab"></div>
    <span class="pill ${st.boarded_at ? "pill-blue" : "pill-green"}">${st.boarded_at ? "탑승 완료" : "운행 확정"} <span class="ex">· ${esc(st.plan_title)}</span></span>
    <div class="ride-top"><h1>${st.board.time} 탑승</h1><span class="left-t">${leftTxt}</span></div>
    <p class="muted" style="margin:0">${esc(st.trip.vehicle_name)} · ${esc(st.trip.plate)}</p>
    <div id="live-box" class="live-box"></div>
    ${st.boarded_at ? "" : `<div id="push-box"></div>`}
    <div class="tl">${st.timeline.map((t) => `<div><i style="background:${colors[t.kind]}"></i><span>${t.label}</span><b>${esc(t.name)}</b><em>${t.time}</em></div>`).join("")}</div>
    ${walkCard(st.walk)}
    <div class="tiles"><div class="tile"><span>본인 부담</span><b>${won(st.fare)}</b><small>나머지 운행비는 상인회·자치구 지원</small></div>
      ${st.transfer ? `<div class="tile"><span>환승 대기</span><b>약 ${st.transfer.wait_min}분</b><small>${routeLabel(st.transfer.route)} 도착 예정 기준</small></div>` : `<div class="tile"><span>하차 정류소</span><b style="font-size:18px">${esc((st.drop || {}).name || dest.stop_name)}</b><small>같은 방향 합승 · 가는 길 순서대로 하차</small></div>`}</div>
    <div class="actions"><button class="btn btn-line btn-block" id="qr">QR 승차권</button><button class="btn btn-primary btn-block" id="boardBtn" ${st.boarded_at ? "disabled" : ""}>${st.boarded_at ? "탑승 확인됨" : "탑승 확인"}</button></div>
    <div id="safe-box"></div>
    ${st.boarded_at ? "" : `<p class="center small" style="margin-top:14px"><button type="button" class="link" id="cancel2">예약 취소</button></p>`}`;
  updateLive(id, m); renderPush();
  if (!st.boarded_at) $("#cancel2").onclick = () => openCancel(id);
  $("#qr").onclick = () => showQR(a.id, st);
  $("#boardBtn").onclick = async () => { await API.post(`/api/applications/${id}/board`); toast("탑승을 확인했어요. 안전한 귀가 되세요!"); sh.dataset.key = ""; loadRide(); };
}
function rideBanner(st) {
  // 앱을 열어 둔 상태에서 운행 확정 결과가 나오면 휴대폰 알림처럼 위에서 내려오는 안내
  const ok = st.status === "assigned";
  const title = ok ? `탑승 확정 · ${st.board.time} 승차` : "셔틀이 편성되지 않아 신청이 취소됐어요";
  const body = ok ? `${st.board.name.split(" (")[0]} 정류장에서 ${st.board.time}에 타세요. 탈 때 QR 승차권을 보여 주세요.`
    : `${st.reason || "이번 회차에 편성되지 않았어요"} · 대신 갈 길을 안내해 드려요. 수수료는 없어요.`;
  document.querySelectorAll(".ride-banner").forEach((x) => x.remove());
  const el = document.createElement("button"); el.type = "button"; el.className = "ride-banner" + (ok ? "" : " no");
  el.innerHTML = `<span class="ic">路</span><span class="tx"><small>집으로 · 지금</small><b>${esc(title)}</b><span>${esc(body)}</span></span>`;
  el.onclick = () => { el.remove(); if (ok && st.qr) showQR(st.application.id, st); };
  document.body.appendChild(el);
  requestAnimationFrame(() => el.classList.add("in"));
  try { navigator.vibrate && navigator.vibrate([120, 60, 120]); } catch {}
  setTimeout(() => { el.classList.remove("in"); setTimeout(() => el.remove(), 400); }, 7000);
}
function qrSvg(text) {
  // 실제로 읽히는 QR (vendor/qrcode). 라이브러리가 없으면 빈 칸
  if (!window.qrcode || !text) return "";
  const q = qrcode(0, "M"); q.addData(text); q.make();
  const n = q.getModuleCount(), cells = [];
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (q.isDark(y, x)) cells.push(`M${x} ${y}h1v1h-1z`);
  return `<svg viewBox="-3 -3 ${n + 6} ${n + 6}" width="240" height="240" shape-rendering="crispEdges" role="img" aria-label="QR 승차권"><rect x="-3" y="-3" width="${n + 6}" height="${n + 6}" fill="#fff"/><path d="${cells.join("")}" fill="#191F28"/></svg>`;
}
function showQR(id, st) {
  // 운행 확정 때 서버가 서명한 승차권(JB1.신청번호.서명)을 QR로 보여 줌 → 기사 화면에서 스캔하면 탑승 확인
  document.querySelectorAll(".modal-bg.qr-bg").forEach((x) => x.remove());
  const bg = document.createElement("div"); bg.className = "modal-bg qr-bg";
  const stop = esc(st.board.name.split(" (")[0]);
  bg.innerHTML = `<div class="modal qr"><h3>QR 승차권</h3>
    <div class="qr-box">${st.boarded_at ? `<div class="qr-done">✓</div>` : qrSvg(st.qr)}</div>
    <b class="qr-t">${st.boarded_at ? "탑승 확인됐어요" : `${st.board.time} ${stop} 승차`}</b>
    <span class="muted small">${st.boarded_at ? "안전한 귀가 되세요" : `${esc(st.trip.plate)} · 기사님께 보여 주세요`}</span>
    <span class="muted small">${id}</span><button class="btn btn-line btn-sm">닫기</button></div>`;
  const close = () => { clearInterval(poll); bg.remove(); };
  bg.onclick = (e) => { if (e.target === bg || e.target.tagName === "BUTTON") close(); };
  document.body.appendChild(bg);
  // 기사가 QR을 찍으면 이 화면이 바로 '탑승 확인됨'으로 바뀜
  const poll = st.boarded_at ? null : setInterval(async () => {
    if (!document.body.contains(bg)) return clearInterval(poll);
    let s2; try { s2 = await API.get("/api/applications/" + id); } catch { return; }
    if (s2.boarded_at) {
      clearInterval(poll);
      bg.querySelector(".qr-box").innerHTML = `<div class="qr-done">✓</div>`;
      bg.querySelector(".qr-t").textContent = "탑승 확인됐어요";
      bg.querySelectorAll(".muted.small")[0].textContent = "안전한 귀가 되세요";
      try { navigator.vibrate && navigator.vibrate(150); } catch {}
      const sh = $("#ride-sheet"); if (sh) { sh.dataset.key = ""; loadRide(); }
    }
  }, 2000);
}


/* ---------------- 현재 위치 (GPS) ---------------- */
// 브라우저 위치 정보는 https 주소나 localhost 에서만 동작합니다 (http://192.168.x.x 처럼 열면 브라우저가 막음).
const distM = (a, b) => Math.hypot((a[0] - b[0]) * 111000, (a[1] - b[1]) * 88000);
const NEAR_M = 1500;  // 이 안이면 가장 가까운 근무지를 자동 선택
function gpsMsg(text, err) { const el = $("#gps-msg"); el.hidden = !text; el.textContent = text || ""; el.classList.toggle("err", !!err); }
function markMe(m, wp) {
  // 현재 위치를 알고 근무지 근처면 실제 위치에, 아니면 근무지에 '나' 표시
  if (S.here && distM(S.here, wp.coord) < NEAR_M) { m.dot(wp.coord, "gray"); m.dot(S.here, "me"); }
  else m.dot(wp.coord, "me");
}
function locate(quiet) {
  quiet = quiet === true;
  if (!window.isSecureContext) {
    if (!quiet) gpsMsg("현재 위치는 https 주소(또는 이 컴퓨터의 localhost)에서만 쓸 수 있어요.", true);
    return;
  }
  if (!navigator.geolocation) { if (!quiet) gpsMsg("이 브라우저는 위치 정보를 지원하지 않아요.", true); return; }
  const btns = [$("#gps")]; btns.forEach((b) => b && b.classList.add("busy")); if (!quiet) gpsMsg("현재 위치를 확인하는 중이에요…");
  navigator.geolocation.getCurrentPosition((pos) => {
    btns.forEach((b) => b && b.classList.remove("busy"));
    S.here = [pos.coords.latitude, pos.coords.longitude]; S.hereAcc = pos.coords.accuracy || null; S.hereAt = Date.now();
    const near = nearestWp(S.here), rough = S.hereAcc > ROUGH_M;
    const accTxt = S.hereAcc > 200 ? ` (오차 약 ${S.hereAcc >= 1000 ? (S.hereAcc / 1000).toFixed(S.hereAcc >= 10000 ? 0 : 1) + "km" : Math.round(S.hereAcc) + "m"})` : "";
    if (quiet) {   // 처음 들어왔을 때: 내 위치만 지도에 보여 주고 출발지는 정하지 않음
      drawHomeMap();
      if (!rough && near.d <= SERVICE_M * 1.5) gpsMsg(`지금 ${near.w.name} 근처(약 ${Math.round(near.d / 10) * 10}m)에 계세요. 여기서 출발하면 ‘현재 위치’를 눌러 주세요.`);
    } else if (rough) {
      gpsMsg(`위치가 대략적이에요${accTxt}. 와이파이·GPS가 꺼져 있으면 인터넷 주소로 추정해서 그래요. 근무지를 검색하거나 지도에서 눌러 주세요.`, true);
      drawHomeMap();
    } else if (near.d <= SERVICE_M * 1.5) {
      S.origin = { name: "현재 위치", coord: S.here, src: "gps" }; S.form.workplace_id = near.w.id; renderHome();
      gpsMsg(accTxt ? `위치 오차가 있어요${accTxt}. 다르면 상가를 직접 골라 주세요.` : "");   // 아래 출발지 카드가 같은 내용을 보여 줌
    } else {
      S.origin = { name: "현재 위치", coord: S.here, src: "gps" }; S.form.workplace_id = near.w.id; renderHome();
      gpsMsg(accTxt ? `위치 오차가 있어요${accTxt}. 다르면 상가를 직접 골라 주세요.` : "");   // '운행 구역 밖' 안내는 출발지 카드 한 곳에만
    }
  }, (err) => {
    btns.forEach((b) => b && b.classList.remove("busy"));
    if (quiet) return;
    gpsMsg(err.code === 1 ? "위치 권한이 꺼져 있어요. 브라우저 설정에서 이 사이트의 위치 권한을 허용해 주세요." : "위치를 확인하지 못했어요. 근무지를 검색하거나 지도에서 눌러 주세요.", true);
  }, { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 });
}

/* 검색: 시범 거점·목적지 목록을 먼저, 카카오 장소 검색 결과를 이어서 */
const DDM = [37.5670, 127.0090];
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
function showResults(box, items, onPick) {
  if (!items.length) { box.innerHTML = `<div class="empty">찾는 곳이 없어요. 다른 이름으로 찾거나 지도에서 눌러 주세요.</div>`; box.hidden = false; return; }
  box.innerHTML = items.map((it, i) => `<button type="button" data-i="${i}">${it.tag ? `<em class="tag">${esc(it.tag)}</em>` : ""}<b>${esc(it.name)}</b><span>${esc(it.addr || "")}</span></button>`).join("");
  box.hidden = false;
  box.onclick = (e) => { const b = e.target.closest("[data-i]"); if (!b) return; box.hidden = true; onPick(items[+b.dataset.i]); };
}
const searchWp = debounce(async (q) => {
  const box = $("#wp-results"); if (!q.trim()) { box.hidden = true; return; }
  const pilot = S.meta.workplaces.filter((w) => (w.name + w.sub).includes(q.trim())).map((w) => ({ name: w.name, addr: w.sub, coord: w.coord, tag: "주요 상가", id: w.id }));
  const places = await JMap.search(q, S.here && S.hereAcc <= ROUGH_M ? S.here : DDM);
  showResults(box, pilot.concat(places), (it) => {
    $("#wp-q").value = it.name; gpsMsg("");
    if (it.id) { S.origin = { name: it.name, coord: it.coord, src: "pilot" }; S.form.workplace_id = it.id; renderHome(); }
    else setOrigin({ name: it.name, coord: it.coord, src: "search" });
  });
}, 250);
const searchDest = debounce(async (q) => {
  const box = $("#dest-results"); if (!q.trim()) { box.hidden = true; return; }
  const places = await JMap.search(q, DDM);
  const own = S.meta.destinations.filter((d) => (d.name + d.sub + d.stop_name).includes(q.trim())).map((d) => ({ name: d.stop_name || d.name, addr: d.name, coord: d.coord, tag: d.route, did: d.id }));
  showResults(box, own.concat(places), (it) => {
    $("#dest-q").value = $("#dest-q").dataset.picked = it.name;
    // 검색한 곳에서 가장 가까운 심야버스 하차 방향(노선 경로까지 거리)으로 맞춤
    const score = (d) => Math.min(...[d.coord, ...(d.bus_path || [])].map((c) => distM(c, it.coord)));
    const best = it.did ? destById(it.did) : S.meta.destinations.slice().sort((a, b) => score(a) - score(b))[0];
    S.form.destination_id = best.id; S.destPlace = it.did ? null : { name: it.name, coord: it.coord };
    const gu = /(\S+구)(\s|$)/.exec(it.addr || ""); S.form.home_area = gu ? gu[1].replace(/구$/, "") : "";
    renderHome();
  });
}, 250);
$("#gps").addEventListener("click", () => locate());
$("#wp-q").addEventListener("input", (e) => searchWp(e.target.value));
$("#dest-q").addEventListener("input", (e) => {
  // 고른 목적지 이름을 고치기 시작하면 예전 목적지·경로를 지도에서 바로 지움(새 곳을 목록에서 고르면 그 경로를 그림)
  const v = e.target.value.trim();
  if (S.form.destination_id && v !== (e.target.dataset.picked || "")) {
    S.form.destination_id = null; S.destPlace = null; S.form.home_area = ""; S.hint = null; S.hintKey = null;
    renderDestBus(); drawHomeMap();
  }
  searchDest(e.target.value);
});
/* 엔터: 검색 목록의 첫 곳을 고름 */
$("#dest-q").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.isComposing) return;
  e.preventDefault();
  const first = $("#dest-results:not([hidden]) [data-i]"); if (first) first.click();
});

/* ---------------- PC / 모바일 ---------------- */
function renderDeviceBits() {
  const fp = $("#find-pc"); if (fp) fp.onclick = () => $("#find").click();
  const sw = $("#view-switch");
  sw.textContent = JBDevice.isPC ? "모바일 화면으로 보기" : "PC 화면으로 보기";
  sw.onclick = () => JBDevice.switchTo(JBDevice.isPC ? "mobile" : "pc");
}

/* ---------------- 시작 ---------------- */
let bootDone; S.ready = new Promise((r) => { bootDone = r; });
async function loadMeta() {
  // 무료 서버가 잠에서 깨는 동안은 실패할 수 있어 몇 번 다시 시도
  for (let i = 0; ; i++) {
    try { return await API.get("/api/meta"); }
    catch (e) { if (i >= 5) throw e; await new Promise((r) => setTimeout(r, 1500 * (i + 1))); }
  }
}
(async function init() {
  S.meta = await loadMeta();
  applyMeta(S.meta);
  renderGuest();
  setClock(S.meta.clock);
  takeLoginFromHash();
  renderMeChip();
  if (!(await loadMe())) showLanding();
  await JMap.ready(S.meta.kakao_js_key);
  S.form.max_wait_min = S.meta.service.default_max_wait_min;
  if (!S.meta.engines.parser.stub) $("#engine-parser").textContent = "AI 응답";
  renderHome();
  renderDeviceBits();
  document.body.classList.remove("booting");
  bootDone();
  try { const p = await navigator.permissions?.query({ name: "geolocation" }); if (p && p.state === "granted") locate(true); } catch (e) { /* 권한 조회 미지원 */ }
  const h = (location.hash || "#home").slice(1);
  if (h === "chat") openChat(); else if (h === "ride") go("ride"); else if (h === "mine") go("mine"); else go("home");
  setInterval(renderClock, 15000);
  if (window.JBPush) JBPush.sync().then(renderPush);
})();


/* 하차 정류소 카드 아이콘: 정류소 표지판(흰 선) */
const STOP_SVG = '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="3" width="14" height="10" rx="2.5"/><path d="M9 7h6M9 10h3M12 13v8M8.5 21h7"/></svg>';
/* ---------------- 운영 시각 · 오늘 밤 회차 ---------------- */
function setClock(c) { S.clockBase = toMin(c.now); S.clockAt = Date.now(); S.clockCustom = c.custom; renderClock(); }
function addMin(hhmm, d) { const m = (toMin(hhmm) + d + 1440) % 1440; return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; }
function clockNow() {
  if (S.clockBase == null) { const d = new Date(); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; }
  const m = (S.clockBase + Math.floor((Date.now() - S.clockAt) / 60000)) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}
function renderClock() {
  if (!S.meta) return;
  const now = clockNow(), runs = S.meta.runs || [];
  const d = new Date(), day = `${d.getFullYear()}.${d.getMonth() + 1}.${d.getDate()}(${"일월화수목금토"[d.getDay()]})`;
  const cn = $("#clock-now"), html = `<span class="cn-date"><span class="cn-yr">${d.getFullYear()}.</span>${d.getMonth() + 1}.${d.getDate()}(${"일월화수목금토"[d.getDay()]})</span> <span class="cn-time">${now}</span>`;
  if (cn.dataset.v !== `${day} ${now}`) { cn.dataset.v = `${day} ${now}`; cn.innerHTML = html; fitHeader(); }
  const lc = $("#land-clock"); if (lc && !landTyping() && lc.textContent !== `${day} ${now}`) lc.textContent = `${day} ${now}`;
  const hr = Math.floor(toMin(now) / 60), emo = hr < 6 ? "🌙" : hr < 16 ? "☀️" : hr < 19 ? "🌆" : "🌃";   // 시간대별 그림
  document.querySelectorAll("#clock-chip .ce, .land-chips .ce").forEach((x) => { if (x.textContent !== emo) x.textContent = emo; });
  $("#clock-chip").title = S.clockCustom ? "운영자가 맞춘 운영 시각" : "지금 시각";
  const nm = toMin(now), dl = S.meta.service.apply_deadline_before_run_min;
  const next = runs.find((r) => toMin(r) - dl > nm);
  $("#runs").innerHTML = `<span class="lbl">오늘 밤 합승 셔틀 출발 (출발 ${dl}분 전 신청 마감)</span>` +
    runs.map((r) => { const past = toMin(r) - dl <= nm;   // 누른 회차만 주황(자동 강조 없음), 지난 회차는 흐리게
      return `<button type="button" class="r${past ? " past" : ""}${r === S.runPick && !past ? " next" : ""}" data-run="${r}" aria-pressed="${r === S.runPick}">${r}</button>`; }).join("");
  const lr = $("#land-runs"); if (lr) lr.innerHTML = next ? `🚐 다음 출발 <b>${next}</b> · 마감 ${addMin(next, -dl)}` : `🚐 오늘 밤 ${runs.join(" · ")}`;
}

/* ---------------- 간편 로그인 ---------------- */
/* ---------------- 알림 받기 (웹 푸시) ---------------- */
const PUSH_TXT = {
  off: ["확정되면 알려 드릴까요?", "화면을 닫아 둬도 탑승 확정과 출발 10분 전에 알려 드려요"],
  on: ["알림을 켜 두셨어요", "탑승 확정과 출발 10분 전에 이 휴대폰으로 알려 드려요"],
  denied: ["알림이 막혀 있어요", "브라우저 주소창의 자물쇠 → 알림을 '허용'으로 바꾸면 받을 수 있어요"],
  "ios-install": ["아이폰에서 알림 받기", "공유 버튼 → '홈 화면에 추가'로 연 뒤에 알림을 켤 수 있어요"],
};
function renderPush() {
  const box = $("#push-box"); if (!box || !window.JBPush) return;
  const st = JBPush.state(), t = PUSH_TXT[st];
  if (!t || (S.meta.push && !S.meta.push.enabled)) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="push-card ${st}"><div class="bell"><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M6 10a6 6 0 1 1 12 0c0 4.5 2 6 2 6H4s2-1.5 2-6Z M10 20a2 2 0 0 0 4 0" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
    <div class="t"><b>${t[0]}</b><p>${t[1]}</p></div>${st === "off" ? `<button type="button" class="btn btn-primary btn-sm" id="push-on">알림 받기</button>` : ""}</div>`;
  const b = $("#push-on");
  if (b) b.onclick = async () => {
    b.disabled = true;
    try { const r = await JBPush.enable(); if (r === "on") toast("알림을 켰어요"); else if (r === "denied") toast("알림이 허용되지 않았어요"); }
    catch (e) { toast("알림을 켜지 못했어요. 잠시 뒤 다시 눌러 주세요"); }
    renderPush();
  };
}
function takeLoginFromHash() {
  const m = /login=([\w-]+)/.exec(location.hash);
  if (m) { JBAuth.set(m[1]); history.replaceState(null, "", "#home"); toast("카카오로 로그인했어요"); }
  if (/login_error/.test(location.hash)) { history.replaceState(null, "", "#home"); toast("카카오 로그인을 마치지 못했어요. 휴대폰 번호로 로그인해 주세요."); }
}
async function loadMe() {
  if (!JBAuth.token()) { S.me = null; renderMeChip(); return null; }
  try {
    S.me = await API.get("/api/me");
    if (S.me.active_application_id) myApp.set(S.me.active_application_id);
  } catch (e) { if (e.status === 401) JBAuth.set(""); S.me = null; }
  renderMeChip();
  return S.me;
}
/* 머리줄이 한 줄에 안 들어가면(좁은 휴대폰·굵은 글꼴) 들어갈 때까지 크기만 줄임. 형식은 그대로 */
function fitHeader() {
  const top = document.querySelector("#s-home .top"); if (!top || !top.clientWidth) return;
  const nm = top.querySelector("#me-chip b"), over = () => (nm && nm.scrollWidth > nm.clientWidth + 0.5) || top.scrollWidth > top.clientWidth + 0.5;
  let k = 1; top.style.setProperty("--hs", k); top.classList.remove("tight", "wrap");
  const shrink = (min) => { while (over() && k > min) { k = Math.round((k - 0.03) * 100) / 100; top.style.setProperty("--hs", k); } };
  if (over()) top.classList.add("tight");   // 먼저 칸 사이 여백부터 줄이고, 그래도 넘치면 글자를 조금만 줄임
  shrink(0.92);
  if (over()) { k = 1; top.style.setProperty("--hs", k); top.classList.remove("tight"); top.classList.add("wrap"); shrink(0.6); }   // 좁은 화면: 날짜·이름 칩을 아랫줄로 내려 제 크기로
}
window.addEventListener("resize", () => fitHeader());
if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => fitHeader());

function renderMeChip() {
  const c = $("#me-chip"); if (!c) return;
  c.innerHTML = `<span class="ce">🙂</span><b>${S.me ? esc(S.me.user.name) : "로그인"}</b>`;
  const h = $("#hello-h"); if (h) h.textContent = S.me ? `${S.me.user.name}님, 오늘도 수고했어요` : "오늘도 수고했어요";
  c.onclick = () => (S.me ? openMe() : openLogin());
  fitHeader();
  const ml = $("#mine-link"); if (ml) ml.hidden = !S.me;
}
function modal(html, cls = "") {
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal ${cls}">${html}</div>`;
  const opened = Date.now();   // 버튼을 두 번 누를 때 바로 닫히지 않게 잠깐은 바깥 누름을 무시
  bg.addEventListener("click", (e) => { if (e.target === bg && Date.now() - opened > 500) { bg.remove(); if (bg.onbackdrop) bg.onbackdrop(); } });
  document.body.appendChild(bg);
  return bg;
}
function openLogin(after) { showLanding(after); }
/* 첫 화면: 3D 밤거리 위에 서비스 소개 + 로그인. 로그인하면 신청 화면으로 */
const landTyping = () => !!(document.activeElement && document.activeElement.closest && document.activeElement.closest("#landing"));
function showLanding(after) {
  const L = $("#landing"), already = !L.hidden; S.afterLogin = after || null;
  if (!already) { L.hidden = false; document.body.classList.add("landing-on"); dispatchEvent(new Event("jb-landing")); }
  document.body.classList.remove("booting");
  // 로그인 칸에 입력하는 동안에는 로그인 화면 안을 다시 그리지 않음 (앱 안 브라우저에서 입력 글자가 안 그려지던 원인 중 하나)
  const kakao = S.meta && S.meta.auth && S.meta.auth.kakao;
  const html = kakao ? `<a class="btn btn-kakao btn-block" style="text-decoration:none" href="/api/auth/kakao/start?next=${encodeURIComponent("/worker/")}">카카오로 시작하기</a><p class="or">또는 휴대폰 번호로</p>` : "";
  if ($("#land-kakao").innerHTML !== html && !landTyping()) $("#land-kakao").innerHTML = html;
  renderClock();
}
function hideLanding() { $("#landing").hidden = true; document.body.classList.remove("landing-on"); Object.values(S.maps).forEach((m) => m.invalidate && m.invalidate()); }
$("#land-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, fd = Object.fromEntries(new FormData(f)), btn = e.submitter || f.querySelector("button.btn-primary") || f.querySelector("button");
  btn.disabled = true;
  try {
    const r = await API.post("/api/auth/phone", fd);
    JBAuth.set(r.token); await S.ready; await loadMe(); hideLanding(); $("#land-err").textContent = ""; f.reset();
    toast(`${r.user.name}님, 반가워요`); renderHome(); renderBanner();
    const after = S.afterLogin; S.afterLogin = null; if (after) after();
    if (window.JBPush) JBPush.sync().then(renderPush);
  } catch (err) { $("#land-err").textContent = err.message; }
  finally { btn.disabled = false; }
});
/* 로그인 없이 바로 체험: 서버가 열어 둔 경우(meta.open_demo)에만 버튼을 보여 줌 */
function renderGuest() {
  const box = $("#land-guest"); if (!box) return;
  const on = !!(S.meta && S.meta.open_demo); box.hidden = !on;
  try { localStorage.setItem("jb_open_demo", on ? "1" : "0"); } catch (e) { /* 저장 못 해도 동작에는 지장 없음 */ }
  const sub = document.querySelector("#land-form .land-login > button.btn-primary"); if (sub) sub.classList.toggle("btn-quiet", on);
  landFilled();
}
/* 번호와 PIN을 다 넣으면 '집으로 시작하기'를 강조색으로 */
function landFilled() {
  const f = $("#land-form"), sub = f && f.querySelector(".land-login > button.btn-primary"); if (!sub) return;
  const ok = f.phone.value.replace(/\D/g, "").length >= 10 && /^\d{4}$/.test(f.pin.value);
  const guest = !$("#land-guest").hidden;
  sub.classList.toggle("btn-quiet", guest && !ok);
  const g = $("#guest-btn"); if (g) g.classList.toggle("btn-quiet", guest && ok);
}
/* 휴대폰 번호: 숫자만 최대 11자리, 010-0000-0000 꼴로 하이픈을 자동으로 넣음 */
function phoneFmt(v) {
  const d = String(v || "").replace(/\D/g, "").slice(0, 11);
  if (d.length < 4) return d;
  if (d.length < 8) return `${d.slice(0, 3)}-${d.slice(3)}`;
  if (d.length === 10) return `${d.slice(0, 3)}-${d.slice(3, 6)}-${d.slice(6)}`;   // 옛 10자리 번호(011-123-4567)
  return `${d.slice(0, 3)}-${d.slice(3, 7)}-${d.slice(7)}`;
}
$("#land-form").addEventListener("input", (e) => {
  if (e.target.name === "phone") { const v = phoneFmt(e.target.value); if (v !== e.target.value) e.target.value = v; }
  landFilled();
});
$("#guest-btn").addEventListener("click", async (e) => {
  const btn = e.currentTarget; btn.disabled = true;
  if (btn.dataset.label) btn.textContent = btn.dataset.label;
  try {
    const r = await API.post("/api/auth/guest", {});
    JBAuth.set(r.token); await S.ready; await loadMe(); hideLanding(); $("#land-err").textContent = "";
    toast("바로 써 보실 수 있어요"); renderHome(); renderBanner();
    const after = S.afterLogin; S.afterLogin = null; if (after) after();
  } catch (err) { $("#land-err").textContent = err.message; }
  finally { btn.disabled = false; }
});
window.__jbGuestReady = true;
if (window.__jbGuestWanted) { window.__jbGuestWanted = false; $("#guest-btn").click(); }   // 스크립트가 오기 전에 누른 경우
/* ---------------- 실시간 셔틀 위치 · 안심 귀가 ---------------- */
async function updateLive(id, m) {
  let lv; try { lv = await API.get(`/api/applications/${id}/live`); } catch { return; }
  S.live = lv;
  const box = $("#live-box");
  if (lv.shuttle && m) {
    const sh = lv.shuttle;
    m.mover("shuttle", sh.coord, `<div class="bus-mark ${sh.source}">🚐</div>`);
    if (box) {
      const where = sh.source === "gps" ? "실시간 위치" : "운행 시각표 기준 위치";
      const txt = lv.boarded_at ? (lv.home_at ? "집에 도착했어요" : `${esc(lv.drop?.name || "하차 정류소")} 쪽으로 가고 있어요`)
        : sh.phase === "before" ? `셔틀 출발 전 · ${esc(lv.board.name.split(" (")[0])}에서 ${lv.board.time}에 태워요`
        : sh.phase === "done" ? "운행을 마쳤어요" : sh.next ? `${esc(sh.next)} 쪽으로 가는 중` : "셔틀이 오고 있어요";
      const left = !lv.boarded_at && lv.board_left_min >= 0 && lv.board_left_min < 180 ? ` · 승차까지 <b>${lv.board_left_min}분</b>` : "";
      box.innerHTML = `<span class="dot-live ${sh.source}"></span><span class="lt">${txt}${left}</span><small>${where}${sh.source === "gps" && sh.age_sec != null ? ` · ${sh.age_sec}초 전` : ""}</small>`;
    }
  } else if (m) m.mover("shuttle", null);
  renderSafe(id, lv);
}
function renderSafe(id, lv) {
  const el = $("#safe-box"); if (!el) return;
  const homeBtn = lv.status === "assigned" && lv.boarded_at && !lv.home_at
    ? `<button class="btn btn-primary btn-block" id="home-btn">🏠 집에 도착했어요</button>` : "";
  const done = lv.home_at ? `<div class="home-done">🏠 ${lv.home_at} 집 도착을 알렸어요. 오늘도 수고했어요!</div>` : "";
  el.innerHTML = `${done}${homeBtn}<button class="btn btn-line btn-block share-btn" id="share-btn">👪 가족에게 귀가 상황 보내기</button>`;
  const hb = $("#home-btn");
  if (hb) hb.onclick = async () => { await API.post(`/api/applications/${id}/home`); toast("집 도착을 알렸어요. 푹 쉬세요!"); updateLive(id, S.maps.ride); };
  $("#share-btn").onclick = () => shareHome(id);
}
async function shareHome(id) {
  let r; try { r = await API.post(`/api/applications/${id}/share`); } catch (e) { toast("링크를 만들지 못했어요: " + e.message); return; }
  const url = location.origin + r.path;
  const text = `${r.name ? r.name + "님의 " : ""}새벽 귀가 상황이에요. 셔틀 위치와 집 도착 여부를 볼 수 있어요.`.trim();
  // 카카오톡 등은 text·url을 따로 주면 글 끝에 빈 줄이 붙어 한 줄 밀려 보임 → 글 바로 다음 줄에 링크를 붙여 한 덩어리로 보냄
  if (navigator.share) { try { await navigator.share({ text: `${text}\n${url}` }); return; } catch (e) { if (e.name === "AbortError") return; } }
  try { await navigator.clipboard.writeText(url); toast("귀가 공유 링크를 복사했어요. 가족에게 보내 주세요"); }
  catch { modal(`<div class="login-card"><p class="k">귀가 공유</p><h2>이 링크를 보내 주세요</h2><input readonly value="${esc(url)}" style="width:100%;padding:12px;border:1.5px solid #E4E1EA;border-radius:12px" onclick="this.select()"><div class="btns" style="grid-template-columns:1fr"><button class="btn btn-primary" onclick="this.closest('.modal-bg').remove()">닫기</button></div></div>`); }
}

/* ---------------- 내 신청 내역 ---------------- */
const STATUS_TXT = { waiting: ["운행 확정 대기", "pill-orange"], assigned: ["탑승 확정", "pill-green"], unassigned: ["미편성", "pill-gray"],
  cancelled: ["취소", "pill-gray"], noshow: ["노쇼", "pill-gray"], done: ["탑승 완료", "pill-blue"], past: ["지난 신청", "pill-gray"] };
async function loadMine() {
  const box = $("#mine-list");
  if (!JBAuth.token()) { openLogin(() => go("mine")); return; }
  box.innerHTML = `<p class="muted">불러오는 중…</p>`;
  let r; try { r = await API.get("/api/me/applications"); } catch (e) { if (e.status === 401) { JBAuth.set(""); S.me = null; renderMeChip(); openLogin(() => go("mine")); } else box.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
  const rc = r.recurring; S.mineItems = r.items;
  $("#mine-rec").innerHTML = `<button class="rec-card" id="rec-open"><div><small>정기 신청</small><b>${rc ? `${rc.days.map((d) => "월화수목금토일"[d]).join("·")} ${rc.ready_time} 퇴근` : "요일을 정해 두면 자동으로 신청해요"}</b>${rc ? `<p>${esc(wpById(rc.workplace_id)?.name || "")} → ${esc(rc.place?.name || destById(rc.destination_id)?.stop_name || "")}</p>` : ""}</div><span>${rc ? "바꾸기" : "설정"} ›</span></button>`;
  $("#rec-open").onclick = () => openRecurring(rc);
  if (!r.items.length) { box.innerHTML = `<div class="state-box" style="background:var(--soft)"><h2>아직 신청한 귀가편이 없어요</h2><p>조건을 입력하고 합승 셔틀을 신청해 보세요.</p></div>`; return; }
  const day = (d) => { if (!d) return ""; const x = new Date(d + "T12:00:00"); return `${x.getMonth() + 1}.${x.getDate()}(${"일월화수목금토"[x.getDay()]})`; };
  box.innerHTML = r.items.map((i) => {
    const [t, c] = STATUS_TXT[i.noshow ? "noshow" : i.status] || ["", "pill-gray"];
    const sub = i.status === "cancelled" ? `${i.at || ""} 취소 · ${i.fee ? `수수료 ${won(i.fee)}` : "수수료 없음"}`
      : `${esc(i.from || "")} → ${esc(i.to || "")} · ${i.ready_time} 퇴근`;
    const extra = i.status === "assigned" ? `${i.board_time} ${esc((i.board || "").split(" (")[0])} 승차` : i.home_at ? `🏠 ${i.home_at} 집 도착` : i.boarded_at ? "탑승 확인됨" : "";
    const open = i.today && ["waiting", "assigned", "unassigned"].includes(i.status);
    return `<button class="mine-item" ${open ? `data-open="${i.id}"` : "disabled"}><div class="top"><span class="pill ${c}">${t}</span>${i.auto ? `<span class="pill pill-line">정기</span>` : ""}<em>${day(i.service_date)}${i.run ? ` · ${i.run} 회차` : ""}</em></div>
      <b>${sub}</b>${extra ? `<p>${extra}</p>` : ""}<div class="bot"><span>${i.id}</span>${i.fare && i.status !== "cancelled" ? `<span>${won(i.fare)}</span>` : ""}${open ? `<span class="go">자세히 ›</span>` : ""}</div></button>`;
  }).join("");
  box.querySelectorAll("[data-open]").forEach((b) => b.onclick = () => { myApp.set(b.dataset.open); go("ride"); });
}

/* ---------------- 정기 신청 ---------------- */
function openRecurring(rc) {
  const f = S.form;
  const lastApp = S.mineItems && S.mineItems.find((i) => i.workplace_id);
  const src = rc || (lastApp ? { workplace_id: lastApp.workplace_id, destination_id: lastApp.destination_id, place: lastApp.place, origin: lastApp.origin, ready_time: lastApp.ready_time, days: [] } : null) || (f.workplace_id && f.destination_id ? { workplace_id: f.workplace_id, destination_id: f.destination_id,
    place: S.destPlace ? { name: S.destPlace.name, coord: S.destPlace.coord } : null,
    origin: S.origin && S.origin.src !== "pilot" ? { name: S.origin.name, coord: S.origin.coord } : null, ready_time: f.ready_time, days: [] } : null);
  if (!src) { toast("먼저 신청 화면에서 출발지와 목적지를 골라 주세요"); go("home"); return; }
  const days = new Set(src.days || []);
  const times = S.meta.service.time_presets;
  const bg = modal(`<div class="login-card rec-modal"><p class="k">정기 신청</p><h2>매주 같은 날 자동으로 신청해요</h2>
    <p class="muted small">${esc(wpById(src.workplace_id).name)} → ${esc(src.place?.name || destById(src.destination_id).stop_name || destById(src.destination_id).name)}${rc ? "" : lastApp ? " (최근 신청 조건)" : " (지금 고른 조건)"}</p>
    <label class="lb">요일</label><div class="days sets"><button type="button" data-set="0,1,2,3,4">평일</button><button type="button" data-set="5,6">주말</button><button type="button" data-set="0,1,2,3,4,5,6">매일</button><button type="button" data-set="">지우기</button></div><div class="days">${"월화수목금토일".split("").map((d, i) => `<button type="button" data-d="${i}" class="${days.has(i) ? "on" : ""}">${d}</button>`).join("")}</div>
    <label class="lb">퇴근 시각</label><div class="days times">${times.map((t) => `<button type="button" data-t="${t}" class="${t === src.ready_time ? "on" : ""}">${t}</button>`).join("")}</div>
    <p class="note">고른 요일 밤마다 첫 접속 때 자동으로 신청되고, 신청 내역에 '정기'로 표시돼요. 그날 사정이 생기면 평소처럼 취소하면 되고, 취소·노쇼 규칙은 같아요.</p>
    <div class="btns">${rc ? `<button class="btn btn-line" data-x="off">정기 신청 끄기</button>` : `<button class="btn btn-line" data-x="close">닫기</button>`}<button class="btn btn-primary" data-x="save">저장</button></div></div>`);
  let t = src.ready_time;
  bg.querySelectorAll("[data-d]").forEach((b) => b.onclick = () => { const d = +b.dataset.d; days.has(d) ? days.delete(d) : days.add(d); b.classList.toggle("on"); });
  bg.querySelectorAll("[data-set]").forEach((b) => b.onclick = () => {   // 평일·주말·매일을 한 번에 고름
    days.clear(); b.dataset.set.split(",").filter(Boolean).forEach((d) => days.add(+d));
    bg.querySelectorAll("[data-d]").forEach((x) => x.classList.toggle("on", days.has(+x.dataset.d)));
  });
  bg.querySelectorAll("[data-t]").forEach((b) => b.onclick = () => { t = b.dataset.t; bg.querySelectorAll("[data-t]").forEach((x) => x.classList.toggle("on", x === b)); });
  const close = bg.querySelector("[data-x=close]"); if (close) close.onclick = () => bg.remove();
  const off = bg.querySelector("[data-x=off]");
  if (off) off.onclick = async () => { await API.post("/api/me/recurring", { off: true }); bg.remove(); toast("정기 신청을 껐어요"); loadMine(); };
  bg.querySelector("[data-x=save]").onclick = async () => {
    if (!days.size) { toast("요일을 하나 이상 골라 주세요"); return; }
    if (!t) { toast("퇴근 시각을 골라 주세요"); return; }
    try {
      const r = await API.post("/api/me/recurring", { ...src, days: [...days], ready_time: t });
      bg.remove(); toast(`정기 신청을 저장했어요 · ${r.label}`); go("mine");
    } catch (e) { if (e.status === 401) { bg.remove(); openLogin(() => openRecurring(rc)); } else toast(e.message); }
  };
}

function openMe() {
  const m = S.me, ns = m.noshow, rule = S.meta.policy.noshow;
  const pushSt = window.JBPush && !(S.meta.push && !S.meta.push.enabled) ? JBPush.state() : "unsupported";
  const bg = modal(`<div class="login-card me-card"><p class="k">내 정보</p><h2>${esc(m.user.name)}님</h2>
    <p>${m.user.kind === "kakao" ? "카카오 로그인" : m.user.kind === "guest" ? "로그인 없이 체험 중" : esc(m.user.phone_mask)}</p>
    <p>최근 ${rule.window_days}일 노쇼 <b>${ns.noshow_recent}번</b> / ${rule.limit}번이면 ${rule.block_days}일 신청 제한${ns.blocked_until ? `<br><b style="color:var(--red)">${ns.blocked_until}까지 신청이 제한돼요</b>` : ""}</p>
    ${m.cancellations.length ? `<p class="muted small">최근 취소: ${m.cancellations.map((c) => `${c.run || ""} 회차 ${c.pct ? `수수료 ${won(c.fee)}` : "무료"}`).join(" · ")}</p>` : ""}
    <div class="me-links"><button class="btn btn-line btn-block" data-x="mine">📋 내 신청 내역</button><button class="btn btn-line btn-block" data-x="rec">🔁 정기 신청</button>${pushSt === "on" || pushSt === "off" ? `<button class="btn btn-line btn-block" data-x="push">🔔 ${pushSt === "on" ? "알림 끄기" : "탑승 확정 알림 받기"}</button>` : ""}</div>
    <div class="btns"><button class="btn btn-line" data-x="out">로그아웃</button><button class="btn btn-primary" data-x="close">닫기</button></div></div>`);
  bg.querySelector("[data-x=mine]").onclick = () => { bg.remove(); go("mine"); };
  bg.querySelector("[data-x=rec]").onclick = async () => { bg.remove(); let rc = null; try { rc = (await API.get("/api/me/applications")).recurring; } catch {} openRecurring(rc); };
  bg.querySelector("[data-x=close]").onclick = () => bg.remove();
  const pb = bg.querySelector("[data-x=push]");
  if (pb) pb.onclick = async () => {
    pb.disabled = true;
    try { const r = pushSt === "on" ? await JBPush.disable() : await JBPush.enable(); toast(r === "on" ? "알림을 켰어요" : pushSt === "on" ? "알림을 껐어요" : "알림이 허용되지 않았어요"); }
    catch (e) { toast("알림 설정을 바꾸지 못했어요"); }
    bg.remove(); renderPush();
  };
  bg.querySelector("[data-x=out]").onclick = async () => { if (window.JBPush) await JBPush.disable(); try { await API.post("/api/auth/logout"); } catch {} JBAuth.set(""); myApp.set(null); S.me = null; renderMeChip(); bg.remove(); renderBanner();
    chat.innerHTML = ""; S.chatCtx = {}; S.chatLog = []; S.lastDiag = null; $("#land-form").reset(); $("#land-err").textContent = "";   // 다음 사람에게 앞사람 대화·입력이 남지 않게
    go("home"); showLanding(); };
}

/* ---------------- 신청 전 확인: 예상 하차 정류소 · 취소 규칙 ---------------- */
function dropOf(o) {
  if (!o || !["shuttle_direct", "shuttle_transfer"].includes(o.id)) return null;
  const f = o.final || {};
  const walk = (o.legs || []).slice(-1)[0];
  if (f.drop) return { stop: f.drop, to: f.name, walk: walk && walk.kind === "walk" ? walk.minutes : null };
  const drv = (o.legs || []).find((l) => l.kind === "drive" || l.kind === "shuttle");
  return drv ? { stop: drv.detail.split(" → ").pop().replace(/ \(.*\)$/, ""), to: null, walk: null } : null;
}
function rulesTable(nowIdx) {
  const r = S.meta.policy.cancel_rules, ns = S.meta.policy.noshow;
  return `<table class="rules"><tr class="${nowIdx === "pre" ? "now" : ""}"><td>탑승 확정 알림 전</td><td>무료</td></tr>
    ${r.map((x, i) => `<tr class="${i === nowIdx ? "now" : ""}"><td>확정 뒤 · ${esc(x.label)}</td><td>${x.fee_pct ? `요금의 ${x.fee_pct}%` : "무료"}</td></tr>`).join("")}
    <tr class="${nowIdx === "noshow" ? "now" : ""}"><td>탑승하지 않음 (노쇼)</td><td>요금의 ${ns.fee_pct}%</td></tr></table>
    <p class="note">탑승 확정 알림을 받기 전에는 언제 취소해도 무료예요. 확정된 뒤에는 실제 탑승 시각을 기준으로 위 수수료가 붙어요. 최근 ${ns.window_days}일 안에 노쇼가 ${ns.limit}번이면 ${ns.block_days}일 동안 신청이 제한돼요. 운행이 편성되지 않았거나 운영 사정으로 늦어지면 수수료는 없어요.</p>`;
}
function showRules() {
  const bg = modal(`<div class="confirm"><p class="k">이용 규칙</p><h2>취소·환불 규칙</h2>${rulesTable(-1)}<button class="btn btn-primary btn-block" style="margin-top:12px">확인했어요</button></div>`);
  bg.querySelector("button").onclick = () => bg.remove();
}
async function openConfirm(diag, optId, via, done, fail) {
  if (!S.me && !(await loadMe())) { openLogin(() => openConfirm(diag, optId, via, done, fail)); return; }
  if (S.me.noshow.blocked_until) { toast(`${S.me.noshow.blocked_until}까지 신청이 제한돼요 (노쇼 ${S.me.noshow.noshow_recent}번)`); return; }
  const o = diag.options.find((x) => x.id === optId) || {}, dr = dropOf(o), q = diag.query;
  const fare = o.total_fare ?? o.fare;
  const bg = modal(`<div class="confirm"><p class="k">신청 전에 확인해 주세요</p><h2>${diag.run ? `${diag.run} 출발` : ""} 합승 셔틀</h2>
    ${dr ? `<div class="drop-card"><div class="pin">${STOP_SVG}</div><div><small>예상 하차 정류소</small><b>${esc(dr.stop)}</b><p>${dr.walk ? `${esc(dr.to)}까지 걸어서 ${dr.walk}분 · ` : ""}${o.arrive} 도착 예정</p></div></div>` : ""}
    <div class="sum"><span>퇴근</span><b>${q.ready_time} · ${esc(diag.origin ? diag.origin.name : wpById(q.workplace_id).name)}</b>
      <span>신청 마감</span><b>${diag.apply_deadline || "-"} (출발 ${S.meta.service.apply_deadline_before_run_min}분 전, 이때 탑승 확정 알림)</b>
      <span>예상 요금</span><b>${won(fare)}${diag.taxi ? ` <span class="muted">· 같은 길 택시 약 ${won(diag.taxi.fare)}</span>` : ""}</b></div>
    <div class="chance" id="chance"><span class="muted small">배정 가능성 확인 중…</span></div>
    <p class="k" style="margin-top:6px">취소·환불 규칙</p>${rulesTable("pre")}
    <label class="agree"><input type="checkbox" id="agree"> 하차 정류소와 취소·환불 규칙을 확인했어요</label>
    <div class="btns"><button class="btn btn-line" data-x="no">닫기</button><button class="btn btn-primary" data-x="ok" disabled>신청하기</button></div></div>`);
  const ok = bg.querySelector("[data-x=ok]");
  bg.onbackdrop = () => done && done(null);
  API.post("/api/assign_chance", { ...tripBody(q), option: optId }).then((c) => {   // 신청 전에 배정 가능성 미리 알림
    const el = bg.querySelector("#chance"); if (!el || !c.label) { if (el) el.remove(); return; }
    el.className = "chance " + c.level; el.innerHTML = `<b>${esc(c.label)}</b><p>${esc(c.message)}</p>`;
  }).catch(() => { const el = bg.querySelector("#chance"); if (el) el.remove(); });
  bg.querySelector("#agree").onchange = (e) => { if (e.target.checked) { e.target.disabled = true; e.target.closest(".agree").classList.add("done"); } ok.disabled = !e.target.checked; };
  bg.querySelector("[data-x=no]").onclick = () => { bg.remove(); done && done(null); };
  ok.onclick = async () => {
    ok.disabled = true;
    try { const r = await doApply(q, via, optId); bg.remove(); toast(`신청했어요. ${diag.apply_deadline || ""} 마감 때 탑승 확정을 알려드려요`); done && done(r); }
    catch (err) { bg.remove(); fail && fail(err); }
  };
}

/* ---------------- 취소: 지금 내는 수수료 알림 ---------------- */
async function openCancel(id) {
  const q = await API.get(`/api/applications/${id}/cancel_quote`);
  if (!q.can_cancel) { toast(q.reason); return; }
  const idx = q.tier === "미편성" ? -1 : q.tier_idx ?? -1;
  const bg = modal(`<div class="confirm"><p class="k">예약 취소</p><h2>${q.pct ? "취소 수수료가 있어요" : "지금은 무료로 취소돼요"}</h2>
    <p class="muted small" style="margin:0">${esc(q.reason)} · 지금 ${q.now}</p>
    <div class="fee-big"><span class="muted small">취소 수수료</span><b>${won(q.fee)}</b><span class="muted small">${q.fare ? `요금 ${won(q.fare)}의 ${q.pct}%` : ""}</span></div>
    ${rulesTable(idx)}
    ${q.pct ? `<label class="agree"><input type="checkbox" id="agree"> 수수료 ${won(q.fee)}에 동의하고 취소할게요</label>` : ""}
    <div class="btns"><button class="btn btn-line" data-x="no">유지</button><button class="btn btn-primary" data-x="ok" ${q.pct ? "disabled" : ""}>취소하기</button></div></div>`);
  const ok = bg.querySelector("[data-x=ok]");
  const ag = bg.querySelector("#agree"); if (ag) ag.onchange = (e) => { if (e.target.checked) { e.target.disabled = true; e.target.closest(".agree").classList.add("done"); } ok.disabled = !e.target.checked; };
  bg.querySelector("[data-x=no]").onclick = () => bg.remove();
  ok.onclick = async () => {
    try {
      const r = await API.post(`/api/applications/${id}/cancel`, { agree_fee: !!q.pct, fee_seen: q.fee });
      bg.remove(); myApp.set(null); toast(r.fee ? `취소했어요. 수수료 ${won(r.fee)}이 부과돼요` : "무료로 취소했어요"); go("home");
    } catch (err) {
      toast(err.message);
      if (/바뀌었어요|동의해야/.test(err.message || "")) { bg.remove(); openCancel(id); }   // 창을 띄워 둔 사이 수수료 구간이 바뀜: 새 금액으로 다시 보여 줌
    }
  };
}

/* 출발 시각 칩: 누르면 그 회차의 마감·탈 수 있는 퇴근 시각을 알려 줌 */
$("#runs").addEventListener("click", (e) => {
  const b = e.target.closest("[data-run]"); if (!b) return;
  const r = b.dataset.run, dl = S.meta.service.apply_deadline_before_run_min;
  S.runPick = S.runPick === r ? null : r; renderClock();
  if (!S.runPick) return;
  if (b.classList.contains("past")) { toast(`${r} 출발 셔틀은 신청이 마감됐어요 (마감 ${addMin(r, -dl)})`); return; }
  toast(`${r} 출발 셔틀 · 신청 마감 ${addMin(r, -dl)} · ${addMin(r, -40)}~${addMin(r, -5)} 퇴근이면 이 차를 타요`);
});
/* 버스로 갈게요: 카카오맵 길찾기. 출발지는 화면에서 본 경로와 같은 곳(고른 출발지, 없으면 근무지)으로 넘김 */
function openKakaoDirections(mode = "traffic") {
  const dg = S.diag || {}, q = dg.query || {}, wp = wpById(q.workplace_id), dest = destById(q.destination_id);
  const from = dg.origin || { name: wp.name, coord: wp.coord };
  const to = dg.place || { name: dest.stop_name || dest.name, coord: dest.coord };
  const pt = (p) => `${encodeURIComponent(p.name.replace(/[,/]/g, " "))},${p.coord[0]},${p.coord[1]}`;
  const url = `https://map.kakao.com/link/by/${mode}/${pt(from)}/${pt(to)}`;
  const o = dg.options.find((x) => x.id === "bus_only"), bl = mode === "traffic" ? (o?.legs || []).find((l) => l.kind === "bus") : null;
  toast(bl ? `${bl.board}에서 ${bl.route} 타세요. 카카오맵으로 이어서 안내해요` : "카카오맵으로 이어서 안내해요");
  // 앱 안 브라우저(카카오톡 등)는 새 창을 막는 경우가 있어 같은 창에서 엶
  if (/KAKAOTALK|; wv\)|NAVER|Instagram|FBAN|Line\//i.test(navigator.userAgent)) location.href = url;
  else { const w = window.open(url, "_blank"); if (w) w.opener = null; else location.href = url; }
}

/* 귀가편 화면(휴대폰) 아래 시트: 손잡이를 끌거나, 맨 위에서 아래로 끌면 접고, 접힌 상태에서 위로 끌면 펼침. 손잡이를 누르면 접기·펼치기 */
(function () {
  const scr = $("#s-ride"), sh = $("#ride-sheet"); if (!scr || !sh) return;
  let y0 = null, dy = 0, fromGrab = false;
  const isPc = () => document.documentElement.classList.contains("pc");
  const set = (down) => {
    scr.classList.toggle("sheet-down", down);
    if (!down) sh.scrollTop = 0;
    setTimeout(() => S.maps.ride && S.maps.ride.invalidate(), 300);
  };
  sh.addEventListener("touchstart", (e) => {
    if (isPc() || e.touches.length !== 1) return;
    fromGrab = !!e.target.closest(".grab");
    if (!fromGrab && !scr.classList.contains("sheet-down") && sh.scrollTop > 0) return;   // 안내를 읽으며 스크롤하는 중이면 그대로
    y0 = e.touches[0].clientY; dy = 0;
  }, { passive: true });
  sh.addEventListener("touchmove", (e) => {
    if (y0 == null) return;
    dy = e.touches[0].clientY - y0;
    const down = scr.classList.contains("sheet-down");
    if ((!down && dy > 0) || (down && dy < 0)) {
      if (e.cancelable) e.preventDefault();
      sh.classList.add("dragging"); sh.style.transform = `translateY(${down ? Math.max(dy, -280) : dy}px)`;
    } else if (!fromGrab) { y0 = null; sh.classList.remove("dragging"); sh.style.transform = ""; }
  }, { passive: false });
  sh.addEventListener("touchend", () => {
    if (y0 == null) return;
    const down = scr.classList.contains("sheet-down");
    sh.classList.remove("dragging"); sh.style.transform = ""; y0 = null;
    if (!down && dy > 70) set(true);
    else if (down && dy < -40) set(false);
    else if (fromGrab && Math.abs(dy) < 6) set(!down);   // 손잡이를 톡 누름
  });
  sh.addEventListener("click", (e) => { if (!isPc() && e.target.closest(".grab") && !("ontouchstart" in window)) set(!scr.classList.contains("sheet-down")); });
})();
