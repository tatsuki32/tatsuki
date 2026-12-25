/* AI Secretary: the push has no payload, so nothing about the call goes through Apple's or Google's servers.
   Android shows Answer / Later buttons on the notification; iPhone ignores them. A tap opens the app, which asks the Worker. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("push", e => {
  e.waitUntil(self.registration.showNotification("📞 Secretary is calling", { body: "Tap to answer", tag: "ring", renotify: true,
    requireInteraction: true, vibrate: [400, 200, 400, 200, 400], actions: [{ action: "answer", title: "Answer" }, { action: "later", title: "Later" }] }));
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const url = e.action === "answer" || e.action === "later" ? "/?act=" + e.action : "/";
  e.waitUntil(self.clients.matchAll({ type: "window" }).then(list => {
    const w = list[0];
    if (w && e.action) return w.navigate(url).then(x => (x || w).focus());
    return w ? w.focus() : self.clients.openWindow(url);
  }));
});
