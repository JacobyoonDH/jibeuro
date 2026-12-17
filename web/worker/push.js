/* 웹 푸시 알림 켜기·끄기. 화면은 worker.js 가 JBPush.state() 를 보고 그립니다.
   state: "unsupported"(앱 안 브라우저 등) | "ios-install"(아이폰은 홈 화면에 추가한 뒤에만 가능) | "denied" | "on" | "off" */
window.JBPush = (function () {
  const ua = navigator.userAgent || "";
  const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
  const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  const supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window && !(window.JBDevice && JBDevice.inApp);
  let reg = null, sub = null, enabled = true;
  const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const bytes = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

  async function ready() {
    if (!supported) return null;
    if (!reg) reg = await navigator.serviceWorker.register("/worker/sw.js", { scope: "/worker/" });
    sub = await reg.pushManager.getSubscription();
    return reg;
  }
  function state() {
    if (!enabled) return "unsupported";
    if (!supported) return ios && !standalone && !(window.JBDevice && JBDevice.inApp) ? "ios-install" : "unsupported";
    if (Notification.permission === "denied") return "denied";
    return Notification.permission === "granted" && sub ? "on" : "off";
  }
  /* 서버 키로 구독하고 서버에 알림. 서버가 다시 시작돼 키가 바뀌었으면 새로 구독. */
  async function subscribe(hello) {
    const k = await API.get("/api/push/key");
    if (!k.enabled) { enabled = false; return false; }
    await ready();
    if (sub && sub.options && sub.options.applicationServerKey && b64(sub.options.applicationServerKey) !== k.key) { await sub.unsubscribe(); sub = null; }
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(k.key) });
    await API.post("/api/push/subscribe", { subscription: sub.toJSON(), hello: !!hello });
    return true;
  }
  return {
    state,
    /* 앱을 열 때: 이미 허용한 사람은 구독을 서버와 맞춤(서버가 비워졌을 수 있음) */
    async sync() {
      try {
        if (!supported || !JBAuth.token()) return;
        await ready();
        if (Notification.permission === "granted" && sub) await subscribe(false);
      } catch (e) { /* 알림 준비 실패는 화면에 영향 없게 */ }
    },
    /* 버튼을 눌렀을 때만 권한을 물음 */
    async enable() {
      if (!supported) return state();
      const p = await Notification.requestPermission();
      if (p !== "granted") return state();
      await subscribe(true);
      return state();
    },
    async disable() {
      try {
        await ready();
        if (sub) { const ep = sub.endpoint; await sub.unsubscribe(); sub = null; await API.post("/api/push/unsubscribe", { endpoint: ep }); }
      } catch (e) { /* 이미 끊긴 구독 */ }
      return state();
    },
  };
})();
