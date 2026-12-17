/* 집으로 웹 푸시 수신 (화면을 닫아 둬도 탑승 확정·출발 임박 알림을 띄움). 화면 파일은 저장해 두지 않습니다. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(d.title || "집으로", {
    body: d.body || "", tag: d.tag || "jibeuro", renotify: true, lang: "ko",
    icon: "/worker/media/icon-192.png", badge: "/worker/media/badge-96.png",
    data: { url: d.url || "/worker/#ride" },
  }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || "/worker/#ride", self.location.origin).href;
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    const open = list.find((c) => new URL(c.url).pathname.startsWith("/worker/"));
    if (open) { open.navigate(url).catch(() => {}); return open.focus(); }
    return self.clients.openWindow(url);
  }));
});
