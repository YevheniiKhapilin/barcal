const cacheName = "barcal-offline-v1";
const fallback = "/static/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(cacheName).then((cache) =>
    cache.add(new Request(fallback, { cache: "reload", credentials: "omit" }))
  ));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith("barcal-offline-") && key !== cacheName) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

// Only handle navigation to the diary. Never store a user's response.
self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET" || request.mode !== "navigate") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || url.pathname !== "/") return;
  event.respondWith((async () => {
    let response;
    try {
      response = await fetch(request);
      if (![502, 503, 504].includes(response.status)) return response;
    } catch {
      response = Response.error();
    }
    return await caches.match(fallback, { cacheName }) || response;
  })());
});
