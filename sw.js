const CACHE_NAME = "panda-shell-20261231-41";
self.addEventListener("install", event => { self.skipWaiting(); });
self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key => key.startsWith("panda-shell-") && key !== CACHE_NAME).map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});
self.addEventListener("message", event => {
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});
self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET" || request.mode !== "navigate") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  event.respondWith((async () => {
    try {
      const response = await fetch(request, { cache: "no-store" });
      if (response && response.ok) {
        const cache = await caches.open(CACHE_NAME);
        await cache.put("/", response.clone());
      }
      return response;
    } catch (error) {
      const cached = await caches.match("/");
      if (cached) return cached;
      return new Response("网络暂时不可用，请联网后点击刷新。", { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
    }
  })());
});

self.addEventListener("notificationclick", event => { event.notification.close(); event.waitUntil((async () => { const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true }); for (const client of wins) { if ("focus" in client) return client.focus(); } if (self.clients.openWindow) return self.clients.openWindow("/"); })()); });
