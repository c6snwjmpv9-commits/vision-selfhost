// Private account responses never enter a browser cache.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) =>
  event.waitUntil(self.clients.claim()),
);
self.addEventListener("push", (event) => {
  event.waitUntil(self.registration.showNotification("Vision", {
    body: "Öffne Vision für deine Termine und Aufgaben.",
    tag: "vision-reminder",
  }));
});
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil((async () => {
    const clients = await self.clients.matchAll({type:"window"});
    for (const client of clients) {
      if (new URL(client.url).origin === self.location.origin) return client.focus();
    }
    const cache = await caches.open("vision-launch");
    const entry = await cache.match("/notification-launch");
    const path = entry ? await entry.text() : "/";
    return self.clients.openWindow(/^\/v\/[A-Za-z0-9_-]{43,128}$/.test(path) ? path : "/");
  })());
});
