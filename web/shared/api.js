/* API 호출 도우미. 서버 엔드포인트 목록은 README 참고. */
/* API 주소: 같은 서버(기본) 또는 web/config.js 의 JIBEURO_API_BASE (화면과 API 주소가 다를 때만) */
const API_BASE = (window.JIBEURO_API_BASE || "").replace(/\/$/, "");
async function readJson(r) {
  const t = await r.text();
  try { return JSON.parse(t); }
  catch { throw Object.assign(new Error("잠시 연결이 고르지 않아요. 조금 뒤에 다시 시도해 주세요."), { status: r.status }); }
}
window.addEventListener("unhandledrejection", (e) => {
  if (e.reason && e.reason.quiet) { e.preventDefault(); return; }
  const msg = e.reason && e.reason.message ? e.reason.message : String(e.reason);
  let el = document.getElementById("api-error");
  if (!el) { el = document.createElement("div"); el.id = "api-error"; el.style.cssText = "position:fixed;left:12px;right:12px;top:12px;z-index:9999;background:#FFF0F0;color:#C92A2A;border:1px solid #FFC9C9;border-radius:12px;padding:12px 14px;font-size:14px;line-height:1.5"; document.body.appendChild(el); }
  el.textContent = msg;
});
/* 운영자 비밀번호: 서버에 JIBEURO_ADMIN_PASSWORD 가 설정된 경우에만 /api/admin/* 가 잠깁니다. */
function adminToken() { try { return sessionStorage.getItem("jb_admin") || ""; } catch { return ""; } }
let _asking = null;
/* 비밀번호 창: 확인 또는 취소(Esc). 취소하면 null 을 돌려주고, 부른 쪽은 조용히 그만둡니다. */
function askAdmin(wrong) {
  if (_asking) return _asking;
  return (_asking = new Promise((resolve) => {
    const box = document.createElement("div");
    box.style.cssText = "position:fixed;inset:0;z-index:10000;background:rgba(25,31,40,.45);display:flex;align-items:center;justify-content:center";
    box.innerHTML = `<form style="background:#fff;border-radius:16px;padding:24px;width:320px;max-width:calc(100% - 32px);font-family:inherit">
      <b style="font-size:18px">운영자 비밀번호</b><p style="color:#6B7684;font-size:14px;line-height:1.5;margin:6px 0 14px">${wrong ? "비밀번호가 맞지 않아요. 다시 입력해 주세요." : "기록을 지우거나 설정을 바꾸는 기능은 운영자만 쓸 수 있어요."}</p>
      <input type="password" autocomplete="current-password" style="width:100%;padding:10px 12px;border:1px solid #D1D6DB;border-radius:10px;font:inherit" autofocus>
      <div style="display:flex;gap:8px;margin-top:12px"><button type="button" data-x="no" style="flex:1;padding:11px;border:1px solid #D1D6DB;border-radius:10px;background:#fff;color:#4E5968;font:inherit;font-weight:600">취소</button>
      <button style="flex:1;padding:11px;border:0;border-radius:10px;background:#0F9F6E;color:#fff;font:inherit;font-weight:600">확인</button></div></form>`;
    document.body.appendChild(box);
    const close = (v) => { document.removeEventListener("keydown", onKey, true); box.remove(); _asking = null; resolve(v); };
    const onKey = (e) => { if (e.key === "Escape") close(null); };
    document.addEventListener("keydown", onKey, true);
    box.querySelector("[data-x=no]").onclick = () => close(null);
    box.addEventListener("click", (e) => { if (e.target === box) close(null); });
    box.querySelector("form").onsubmit = (e) => { e.preventDefault(); const v = box.querySelector("input").value; if (!v) return close(null); try { sessionStorage.setItem("jb_admin", v); } catch {} close(v); };
  }));
}
/* 콘솔 자리: 비밀번호 없이 연 콘솔은 한 번에 한 명만 씁니다. 다른 분이 쓰는 동안은 기다림 화면을 띄우고 자동으로 다시 시도합니다. */
function consoleSid() {
  try { let v = localStorage.getItem("jb_seat"); if (!v) { v = Math.random().toString(36).slice(2) + Date.now().toString(36); localStorage.setItem("jb_seat", v); } return v; }
  catch { return (window._jbSeat = window._jbSeat || Math.random().toString(36).slice(2)); }
}
let _touched = Date.now();
["pointerdown", "keydown", "wheel", "touchstart"].forEach((ev) => window.addEventListener(ev, () => { _touched = Date.now(); }, { passive: true, capture: true }));
let _seatUsed = false, _waiting = null;
function waitSeat(sec) {
  if (_waiting) return _waiting;
  let box = document.getElementById("seat-wait");
  if (!box) {
    box = document.createElement("div"); box.id = "seat-wait";
    box.style.cssText = "position:fixed;inset:0;z-index:10001;background:rgba(25,31,40,.55);display:flex;align-items:center;justify-content:center;padding:20px";
    box.innerHTML = `<div style="background:#fff;border-radius:16px;padding:26px 24px;width:340px;max-width:100%;font-family:inherit;text-align:center">
      <b style="font-size:18px">지금 다른 분이 보고 있어요</b>
      <p style="color:#6B7684;font-size:14px;line-height:1.6;margin:8px 0 0">운영 콘솔은 한 번에 한 분씩 쓸 수 있어요.<br><span id="seat-left"></span><br>자리가 나면 이 화면이 저절로 열립니다.</p>
      <a href="/worker/" style="display:inline-block;margin-top:16px;color:#0F9F6E;font-size:14px;font-weight:600;text-decoration:none">그동안 귀가 신청 앱 보기</a></div>`;
    document.body.appendChild(box);
  }
  const m = Math.max(1, Math.ceil((sec || 60) / 60));
  box.querySelector("#seat-left").textContent = `길어도 ${m}분쯤 뒤에 차례가 와요.`;
  return (_waiting = new Promise((res) => setTimeout(() => { _waiting = null; res(); }, 5000)));
}
/* 기다리는 동안에는 한 요청만 자리를 다시 물어보고, 나머지 요청은 조용히 접습니다. 자리가 나면 화면을 새로 엽니다. */
let _probing = false;
async function seatProbe(path, headers, sec) {
  _probing = true;
  _touched = Date.now();
  for (;;) {
    await waitSeat(sec);
    if (document.hidden) continue;   // 안 보는 탭은 자리를 묻지 않음(아무도 없는 탭이 자리를 잡지 않게)
    if (Date.now() - _touched > 600000) {   // 오래 손대지 않았으면 자동 입장을 멈추고 버튼으로 다시 시도
      const box = document.getElementById("seat-wait");
      if (box) box.firstElementChild.innerHTML = `<b style="font-size:18px">아직 기다리고 계신가요?</b><p style="color:#6B7684;font-size:14px;line-height:1.6;margin:8px 0 14px">한동안 움직임이 없어 자동 입장을 멈췄어요.</p><button onclick="location.reload()" style="padding:11px 22px;border:0;border-radius:10px;background:#0F9F6E;color:#fff;font:inherit;font-weight:600">다시 시도</button>`;
      return new Promise(() => {});
    }
    try {
      const r = await fetch(API_BASE + "/api/admin/published", { cache: "no-store", headers: { ...headers, "X-Console-Active": "1" } });
      if (r.status !== 423) break;
      sec = (await r.json()).retry_in;
    } catch { /* 잠깐 끊겨도 계속 기다림 */ }
  }
  location.reload();
  return new Promise(() => {});
}
window.addEventListener("pagehide", () => {
  if (!_seatUsed || !navigator.sendBeacon) return;
  navigator.sendBeacon(API_BASE + "/api/admin/seat/release", JSON.stringify({ sid: consoleSid() }));
});
async function call(path, opt, retry = 0) {
  const headers = { ...(opt.headers || {}) };
  if (path.startsWith("/api/admin/")) {
    headers["X-Admin-Token"] = adminToken();
    headers["X-Console-Session"] = consoleSid();
    headers["X-Console-Active"] = Date.now() - _touched < 150000 ? "1" : "0";
    _seatUsed = true;
  }
  else if (window.JBAuth && JBAuth.token()) headers["X-User-Token"] = JBAuth.token();
  const { noPrompt, ...fopt } = opt;
  const ac = new AbortController(), timer = setTimeout(() => ac.abort(), 60000);   // 답이 없으면 1분 뒤 그만 기다림
  let r;
  try { r = await fetch(API_BASE + path, { ...fopt, headers, signal: ac.signal }); }
  catch (e) { throw Object.assign(new Error("연결이 고르지 않아요. 조금 뒤에 다시 시도해 주세요."), { network: true }); }
  finally { clearTimeout(timer); }
  const j = await readJson(r);
  if (r.status === 401 && j.error === "admin_required") {
    try { sessionStorage.removeItem("jb_admin"); } catch {}   // 틀린 비밀번호는 남겨 두지 않음
    const v = noPrompt || retry >= 3 ? null : await askAdmin(retry > 0);
    if (v == null) throw Object.assign(new Error("운영자 비밀번호가 필요한 기능이에요"), { quiet: true, status: 401 });
    return call(path, opt, retry + 1);
  }
  if (r.status === 423 && j.error === "console_busy") {
    if (_probing) throw Object.assign(new Error("console_busy"), { quiet: true });
    return seatProbe(path, headers, j.retry_in);
  }
  if (!r.ok) throw Object.assign(new Error(j.detail || j.error || r.status), { body: j, status: r.status });
  return j;
}
/* 근로자 간편 로그인 토큰 (이 브라우저에만 저장) */
window.JBAuth = {
  token() { try { const v = localStorage.getItem("jb_user_token") || ""; if (v && !/^[\w.~-]+$/.test(v)) { localStorage.removeItem("jb_user_token"); return ""; } return v; } catch { return ""; } },
  set(t) { try { t ? localStorage.setItem("jb_user_token", t) : localStorage.removeItem("jb_user_token"); } catch {} },
};
window.API = {
  get: (path) => call(path, { cache: "no-store" }),
  getQuiet: (path) => call(path, { cache: "no-store", noPrompt: true }),   // 비밀번호 창을 띄우지 않는 조회(자동 보관)
  post: (path, body = {}) => call(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
};
window.toast = function (msg) {
  let el = document.querySelector(".toast");
  if (!el) { el = document.createElement("div"); el.className = "toast"; document.body.appendChild(el); }
  el.textContent = msg; el.classList.add("show");
  clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove("show"), 2400);
};
window.won = (n) => (n || 0).toLocaleString("ko-KR") + "원";
window.manwon = (n) => { const v = (n || 0) / 10000; return (Number.isInteger(v) ? v : v.toFixed(1)) + "만원"; };
window.esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// 운행일 경계(meta.service.service_day_start, 기본 06:00)보다 이른 시각은 다음 날 새벽으로 보고 +24h
window.JB_DAY_START = 360;
window.toMin = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); let v = h * 60 + m; if (v < window.JB_DAY_START) v += 1440; return v; };
window.applyMeta = (meta) => {
  const [h, m] = (meta.service.service_day_start || "06:00").split(":").map(Number); window.JB_DAY_START = h * 60 + m;
  window.JB_ROUTE_LABELS = meta.route_labels || {};
};
window.routeLabel = (id) => (window.JB_ROUTE_LABELS || {})[id] || (/^N\d/.test(id || "") ? "심야버스 " + id : id);
