/* PC / 모바일 접속 구분. <html> 에 class "pc" 또는 "mobile" 을 붙입니다.
   판단: 주소 ?view=pc|mobile (기억됨) > 브라우저가 알려주는 모바일 여부(UA-CH) > UA 문자열 > 터치 전용·좁은 화면 */
(function () {
  const KEY = "jb_view";
  const q = new URLSearchParams(location.search).get("view");
  try { if (q === "pc" || q === "mobile") localStorage.setItem(KEY, q); if (q === "auto") localStorage.removeItem(KEY); } catch {}
  let saved = null; try { saved = localStorage.getItem(KEY); } catch {}
  const ua = navigator.userAgent || "";
  const uaMobile = navigator.userAgentData ? navigator.userAgentData.mobile : /Android|iPhone|iPod|Mobile|Windows Phone/i.test(ua);
  const iPadOS = /Macintosh/.test(ua) && navigator.maxTouchPoints > 1;  // iPad 는 PC 로 위장함 → 태블릿은 모바일 화면
  const coarseNarrow = matchMedia("(pointer: coarse)").matches && !matchMedia("(pointer: fine)").matches && Math.min(screen.width, screen.height) < 900;
  const detected = uaMobile || iPadOS || coarseNarrow ? "mobile" : "pc";
  // 좁은 화면(휴대폰)에서는 PC 배치가 깨짐 → 기억된 'pc'나 사파리 '데스크탑 웹사이트 요청'으로 PC로 판단돼도 휴대폰 화면으로 보여 줌.
  // 이번 주소에 ?view=pc 를 직접 붙인 경우만 예외.
  const narrow = Math.min(screen.width || 9999, screen.height || 9999) < 700 || (window.innerWidth || 9999) < 700;
  let view = saved || detected;
  if (view === "pc" && narrow && q !== "pc") view = "mobile";
  document.documentElement.classList.add(view);
  // 카카오톡·네이버·인스타그램 등 앱 안 브라우저(안드로이드 WebView 포함)
  const inApp = /KAKAOTALK|NAVER\(inapp|Instagram|FBAN|FBAV|Line\/|DaumApps|; wv\)/i.test(ua);
  if (inApp) document.documentElement.classList.add("inapp");
  // 카카오톡 앱 안 브라우저는 다크 모드·입력 글자·음성 입력 문제가 되풀이돼서, 귀가 앱은 휴대폰 기본 브라우저(크롬·사파리)로 넘겨 엶.
  // 넘기지 못하면(구버전 등) 그대로 이 화면을 씀. 같은 탭에서 한 번만 시도.
  const kakao = /KAKAOTALK/i.test(ua);
  const target = /^\/(worker|intro)?\/?/.test(location.pathname) && !/^\/(console|driver)/.test(location.pathname);
  let tried = false; try { tried = sessionStorage.getItem("jb_ext") === "1"; sessionStorage.setItem("jb_ext", "1"); } catch {}
  const openExternal = () => { location.href = "kakaotalk://web/openExternal?url=" + encodeURIComponent(location.href); };
  if (kakao && target && !tried && !/[?&]stay=1/.test(location.search)) openExternal();
  window.JBDevice = {
    view, detected, forced: !!saved, inApp, kakao, openExternal,
    isPC: view === "pc", isMobile: view === "mobile",
    // 다른 화면으로 보기: 기억해 두고 새로 고침
    switchTo(v) { const u = new URL(location.href); u.searchParams.set("view", v === detected ? "auto" : v); location.href = u.toString(); },
  };
})();
