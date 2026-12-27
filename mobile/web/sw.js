/* 인터넷이 되면 새것을, 안 되면 마지막으로 받은 것을 보여 준다. 저장하는 자료도 암호화된 그대로다 */
const CACHE = "dg-mobile-v2";
const SHELL = ["./", "app.css", "topics.js", "app.js", "manifest.webmanifest", "icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  // 같은 github.io 주소를 쓰는 다른 페이지의 저장소는 건드리지 않는다
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k.startsWith("dg-mobile-") && k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

function timeout(ms) { return new Promise((_, no) => setTimeout(() => no(new Error("timeout")), ms)); }

async function fresh(req, key, ms) {
  const cache = await caches.open(CACHE);
  try {
    const res = await Promise.race([fetch(req), timeout(ms)]);
    if (res.status >= 500) throw new Error("server " + res.status);
    if (res.ok) await cache.put(key, res.clone());
    return res;
  } catch (err) {
    const old = await cache.match(key);
    if (!old) throw err;
    const h = new Headers(old.headers);
    h.set("X-Saved-Copy", "1");
    return new Response(await old.blob(), { status: 200, headers: h });
  }
}

self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin || u.pathname.endsWith("/brief.html")) return;
  if (e.request.mode === "navigate") { e.respondWith(fresh(e.request, "./", 5000)); return; }
  e.respondWith(fresh(e.request, u.pathname, 12000));
});
