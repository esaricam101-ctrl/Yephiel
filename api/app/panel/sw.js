// Basit çevrimdışı önbellek: panel kabuğu açılır, veri her zaman canlı çekilir.
const C = "yephiel-v2";
const SHELL = ["/", "/panel/manifest.json", "/panel/icon.svg"];
self.addEventListener("install", e => e.waitUntil(caches.open(C).then(c => c.addAll(SHELL))));
self.addEventListener("fetch", e => {
  if (e.request.url.includes("/api/")) return;
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
