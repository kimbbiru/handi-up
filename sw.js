const cacheName = "handiup-" + new URL(self.registration.scope).pathname + "-v3";
const shell = ["index.html","style.css","app.js","system-tags.js","collection-updates.js","runtime.js","lessons.js","briefing.js","broadcasts.js","briefing-data.js","social-data.js","app.webmanifest","icon-192.png","icon-512.png","thumbs/hero-carom.webp","thumbs/source-youtube.png","thumbs/source-soop.png"];
const lessonFiles = ["history.js","archive.js","soop-lessons.js"];
// The first visit may load these scripts before the worker controls the page.
self.addEventListener("message",event=>{
  if(event.data!=="cache-loaded-lessons")return;
  event.waitUntil(caches.open(cacheName).then(cache=>Promise.all(lessonFiles.map(async file=>{
    if(!await cache.match(file))await cache.add(file);
  }))));
});
self.addEventListener("install",event => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    await cache.addAll(shell.map(file => new Request(file, {cache:"reload"})));
    try {
      await cache.add("channel-stats.js");
    } catch { /* Subscriber counts are optional when viewing lessons offline. */ }
    await self.skipWaiting();
  })());
});
self.addEventListener("activate",event => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch",event => {
  const url = new URL(event.request.url);
  const local = new URL(self.registration.scope);
  if (event.request.method!=="GET" || url.origin!==local.origin || !url.pathname.startsWith(local.pathname)) return;
  const key = url.pathname.slice(local.pathname.length) || "index.html";
  if (!shell.includes(key) && !lessonFiles.includes(key) && key !== "channel-stats.js") return;
  event.respondWith((async()=>{
    let response;
    try {
      response = await fetch(event.request,{cache:"no-store"});
    } catch { /* An ordinary offline visit can use the last stored response. */ }
    if (response?.ok) {
      try {
        const cache = await caches.open(cacheName);
        await cache.put(key,response.clone());
      } catch { /* Storage can be unavailable or full while the network is healthy. */ }
      return response;
    }
    if (!url.searchParams.has("refresh")) {
      try {
        const cache = await caches.open(cacheName);
        const cached = await cache.match(key);
        if (cached) return cached;
      } catch { /* Fall back to the network response when cache reads fail. */ }
    }
    return response || Response.error();
  })());
});
