/* AI Secretary: the push has no payload, so nothing about the call goes through Apple's servers. Tap opens the app, which asks the Worker. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("push", e => {
  e.waitUntil(self.registration.showNotification("📞 Secretary is calling", { body: "Tap to answer", tag: "ring", renotify: true, requireInteraction: true }));
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: "window" }).then(list => list.length ? list[0].focus() : self.clients.openWindow("/")));
});
