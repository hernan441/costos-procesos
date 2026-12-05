// Service worker: caché del "cascarón" de la app y recepción de "Compartir" (Android).
const CACHE = "costos-shell-v1";          // subir junto con APP_NUM en app.js
const SHELL = ["/", "/app.js", "/panel.js", "/style.css", "/manifest.webmanifest",
  "/icons/icon-192.png", "/icons/icon-512.png", "/icons/apple-touch-icon.png", "/icons/favicon-32.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE && k !== "compartido").map((k) => caches.delete(k)))));
  self.clients.claim();
});

// Android: "Compartir" una foto o PDF hacia la app hace un POST a /compartir (sin token).
// Se guarda en la cache "compartido" y se abre la app, que lo levanta como adjunto.
async function recibirCompartido(request) {
  const datos = await request.formData();
  await caches.delete("compartido");
  const cache = await caches.open("compartido");
  const archivos = datos.getAll("archivos").filter((f) => f && typeof f !== "string" && f.size);
  const meta = { title: datos.get("title") || "", text: datos.get("text") || "", url: datos.get("url") || "", archivos: [] };
  for (const [i, f] of archivos.entries()) {
    const key = `/__compartido/${i}`;
    await cache.put(key, new Response(f, { headers: { "Content-Type": f.type || "application/octet-stream" } }));
    meta.archivos.push({ key, name: f.name, type: f.type });
  }
  await cache.put("/__compartido/meta", new Response(JSON.stringify(meta), { headers: { "Content-Type": "application/json" } }));
  return Response.redirect(new URL("/?compartido=1", request.url).href, 303);
}

// Red primero (versión fresca si hay conexión); la caché solo sirve sin señal. La API y las descargas no se cachean.
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method === "POST" && url.pathname === "/compartir") { e.respondWith(recibirCompartido(e.request)); return; }
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/") || url.pathname.startsWith("/salida/")) return;
  e.respondWith(fetch(e.request).then((res) => {
    if (res.ok) { const copia = res.clone(); caches.open(CACHE).then((c) => c.put(e.request, copia)); }
    return res;
  }).catch(() => caches.match(e.request).then((r) => r || caches.match("/"))));
});
