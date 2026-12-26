/* AI Secretary: the push has no payload, so nothing about the call or the calendar goes through Apple's or Google's servers.
   On a push the worker asks the Secretary's own server what it is about (GET /api/notice, with the passphrase the Calendar
   page left in this origin's cache when alerts were turned on). A calendar alert shows its own words; anything else is a call.
   Android shows Answer / Later buttons on a call's notification; iPhone ignores them. A tap opens the app. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
const keyOf = async () => { try { const r = await (await caches.open("sec")).match("/__key"); return r ? (await r.text()).trim() : ""; } catch (e) { return ""; } };
const ringing = () => self.registration.showNotification("📞 Secretary is calling", { body: "Tap to answer", tag: "ring", renotify: true,
  requireInteraction: true, vibrate: [400, 200, 400, 200, 400], actions: [{ action: "answer", title: "Answer" }, { action: "later", title: "Later" }] });
self.addEventListener("push", e => {
  e.waitUntil((async () => {
    const key = await keyOf();
    if (!key) return ringing();  // calendar alerts were never turned on here: every push is a call
    let n = null;
    try {
      const r = await fetch("/api/notice", { headers: { "x-sync-key": key }, cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      n = (await r.json()).notice;
    } catch (x) {  // could not ask: say only what is sure
      return self.registration.showNotification("Secretary", { body: "Tap to open", tag: "sec", data: { url: "/" } });
    }
    if (n && n.kind === "cal") return self.registration.showNotification(String(n.title || "Calendar").slice(0, 80), { body: String(n.body || "").slice(0, 200),
      tag: "cal", renotify: true, vibrate: [200, 100, 200], data: { url: "/#calendar" } });
    return ringing();
  })());
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const data = e.notification.data || {};
  const url = e.action === "answer" || e.action === "later" ? "/?act=" + e.action : data.url || "/";
  e.waitUntil(self.clients.matchAll({ type: "window" }).then(list => {
    const w = list[0];
    if (w && (e.action || data.url)) return w.navigate(url).then(x => (x || w).focus());
    return w ? w.focus() : self.clients.openWindow(url);
  }));
});
