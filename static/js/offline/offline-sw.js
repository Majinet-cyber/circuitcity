// Emajinet offline service worker (build __BUILD__).
//
// Registered only when offline mode is on for the business (EMAJINET_OFFLINE /
// EMAJINET_OFFLINE_BUSINESS_IDS). When the flag is off, base.html's cleanup script
// unregisters it and deletes its caches: that is the rollback.
//
// Policy (learned from the April 2026 stale-cache incident):
//   * Network first for everything. A cached copy is used ONLY when the network fails,
//     so an online user always gets the current build.
//   * Only a short allow-list of work pages is kept for offline use. Other pages fall
//     back to a small "not available offline" page that holds no business data.
//   * Never caches API responses, POSTs, admin/HQ pages or sign-in pages.
//   * Business records made offline live in IndexedDB (em-offline.js), never in these caches.
const BUILD = "__BUILD__";
const PAGES = "em-offline-pages-v1";
const ASSETS = "em-offline-assets-v1";
const KEEP = [PAGES, ASSETS];
const OFFLINE_PAGES = ["/mixed-retail/sell/", "/mixed-retail/expenses/", "/mixed-retail/dashboard/", "/offline/status/"];
const FALLBACK = "/offline/unavailable/";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(PAGES).then((c) => c.add(new Request(FALLBACK, { credentials: "same-origin" }))).catch(() => {}));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => k.startsWith("em-offline-") && !KEEP.includes(k)).map((k) => caches.delete(k)));
    await self.clients.claim();
  })());
});

self.addEventListener("message", (event) => {
  const d = event.data || {};
  if (d.type === "EM_OFFLINE_CLEAR_PAGES") {
    // Sign-out / account switch: drop saved pages (they show the previous account's screens).
    event.waitUntil(caches.delete(PAGES));
  }
});

function isOfflinePage(url) {
  return OFFLINE_PAGES.some((p) => url.pathname === p);
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/hq/") || url.pathname.startsWith("/admin/") ||
      url.pathname.startsWith("/accounts/")) return;

  if (req.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const res = await fetch(req);
        if (res.ok && !res.redirected && isOfflinePage(url)) {
          const copy = res.clone();
          caches.open(PAGES).then((c) => c.put(url.pathname, copy)).catch(() => {});
        }
        return res;
      } catch (e) {
        const cache = await caches.open(PAGES);
        return (isOfflinePage(url) && await cache.match(url.pathname)) || await cache.match(FALLBACK) ||
          new Response("You are offline.", { status: 503, headers: { "Content-Type": "text/plain" } });
      }
    })());
    return;
  }

  if (url.pathname.startsWith("/static/")) {
    event.respondWith((async () => {
      try {
        const res = await fetch(req);
        if (res.ok) { const copy = res.clone(); caches.open(ASSETS).then((c) => c.put(req, copy)).catch(() => {}); }
        return res;
      } catch (e) {
        const hit = await caches.match(req, { cacheName: ASSETS }) || await caches.match(req, { ignoreSearch: true, cacheName: ASSETS });
        if (hit) return hit;
        throw e;
      }
    })());
  }
});
