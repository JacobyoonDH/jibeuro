/* 배경: 한강 달밤 야경 반복 영상.
 * 장면(다리·강·강 건너 도시)을 3D 로 만들어 실제 빛 계산(패스 트레이싱)으로 미리 렌더링한 16초 영상입니다.
 * - 첫 그림(.jpg)이 바로 뜨고, 영상(.mp4)은 화면이 다 뜬 뒤에 받아 이어 붙습니다. 기기 성능과 상관없이 같은 화면.
 * - 세로 화면(휴대폰)은 media/night-river.*, 가로 화면(PC·태블릿)은 media/night-river-wide.*
 * - 소리 없음·자동 재생·화면 안 재생. 지도 화면처럼 배경이 가려지거나 탭이 숨으면 멈춥니다.
 * - 데이터 절약 모드·움직임 줄이기 설정이거나 영상이 재생되지 않으면 첫 그림이 그대로 남습니다.
 */
function idle(fn) { (window.requestIdleCallback || ((f) => setTimeout(f, 300)))(fn, { timeout: 2500 }); }
function bgVisible() {
  const L = document.getElementById("landing"), H = document.getElementById("s-home");
  return (L && !L.hidden) || (H && !H.classList.contains("hidden"));
}

function start() {
  const host = document.getElementById("night-bg"), canvas = document.getElementById("night3d");
  if (!host) return;
  const tall = innerWidth / innerHeight < 0.9;
  const src = tall ? "media/night-river" : "media/night-river-wide";
  const pos = tall ? "50% 0%" : "100% 45%";                 // 세로: 스카이라인이 위에 오게, 가로: 왼쪽 카드에 가리지 않게 오른쪽 기준
  host.style.background = `#070A16 url("${src}.jpg?v=1218i") ${pos} / cover no-repeat`;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || (navigator.connection && navigator.connection.saveData) || document.documentElement.classList.contains("inapp")) return;   // 앱 안 브라우저는 영상이 입력칸을 덮는 경우가 있어 정지 그림만
  const play = () => idle(() => {
    const v = document.createElement("video");
    v.muted = v.defaultMuted = v.loop = v.playsInline = v.autoplay = true; v.preload = "auto"; v.disablePictureInPicture = true;
    for (const a of ["muted", "playsinline", "webkit-playsinline", "disableremoteplayback"]) v.setAttribute(a, "");
    v.setAttribute("aria-hidden", "true"); v.tabIndex = -1;
    v.style.cssText = `position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:${pos};opacity:0;transition:opacity .8s;pointer-events:none`;
    v.addEventListener("playing", () => { v.style.opacity = "1"; }, { once: true });
    v.src = src + ".mp4?v=1218i"; host.insertBefore(v, canvas || null);
    const sync = () => { const on = !document.hidden && bgVisible() && !typing; if (on && v.paused) v.play().catch(() => {}); else if (!on && !v.paused) v.pause(); };
    let typing = false;
    document.addEventListener("focusin", (e) => { if (/INPUT|TEXTAREA/.test(e.target.tagName)) { typing = true; v.pause(); } });
    document.addEventListener("focusout", () => { typing = false; });
    document.addEventListener("visibilitychange", sync); addEventListener("pointerdown", sync, { passive: true }); setInterval(sync, 700); sync();
  });
  if (document.readyState === "complete") play(); else addEventListener("load", play, { once: true });
}
start();
