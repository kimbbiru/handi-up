const cacheName = "handiup-" + new URL(self.registration.scope).pathname + "-v3";
const shell = ["index.html","style.css","app.js","collection-updates.js","runtime.js","lessons.js","briefing.js","broadcasts.js","briefing-data.js","social-data.js","app.webmanifest","icon-192.png","icon-512.png","thumbs/hero-carom.webp"];
const lessonFiles = ["history.js","archive.js"];
// The first visit may load these scripts before the worker controls the page.
self.addEventListener("message",event=>{
  if(event.data!=="cache-loaded-lessons")return;
  event.waitUntil(caches.open(cacheName).then(cache=>Promise.all(lessonFiles.map(async file=>{
    if(!await cache.match(file))await cache.add(file);
  }))));
});
self.addEventListener("install",event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(shell)).then(()=>self.skipWaiting()));
});
self.addEventListener("activate",event => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch",event => {
  const url = new URL(event.request.url);
  const local = new URL(self.registration.scope);
  if (event.request.method!=="GET" || url.origin!==local.origin || !url.pathname.startsWith(local.pathname)) return;
  const key = url.pathname.slice(local.pathname.length) || "index.html";
  if (!shell.includes(key) && !lessonFiles.includes(key)) return;
  event.respondWith((async()=>{
    const cache = await caches.open(cacheName);
    try {
      const response = await fetch(event.request,{cache:"no-store"});
      if (!response.ok) throw new Error("offline");
      await cache.put(key,response.clone()); return response;
    } catch {
      if(url.searchParams.has("refresh"))return Response.error();
      return (await cache.match(key)) || Response.error();
    }
  })());
});
