const cacheName = "handiup-" + new URL(self.registration.scope).pathname + "-v3";
const shell = ["index.html","style.css","app.js","archive.js","history.js","collection-updates.js","runtime.js","lessons.js","briefing.js","broadcasts.js","briefing-data.js","social-data.js","app.webmanifest","icon-192.png","icon-512.png","thumbs/hero-carom.webp"];
self.addEventListener("install",event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(shell)).then(()=>self.skipWaiting()));
});
self.addEventListener("activate",event => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch",event => {
  const url = new URL(event.request.url);
  const local = new URL(self.registration.scope);
  if (event.request.method!=="GET" || url.origin!==local.origin || !url.pathname.startsWith(local.pathname)) return;
  const key = url.pathname.slice(local.pathname.length) || "index.html";
  if (!shell.includes(key)) return;
  event.respondWith((async()=>{
    const cache = await caches.open(cacheName);
    try {
      const response = await fetch(event.request,{cache:"no-store"});
      if (!response.ok) throw new Error("offline");
      await cache.put(key,response.clone()); return response;
    } catch {
      return (await cache.match(key)) || Response.error();
    }
  })());
});
