// Garde la page en mémoire pour qu'elle s'ouvre même sans réseau ;
// score.json est toujours redemandé en ligne (les données doivent être fraîches).
const CACHE = 'signal-or-v3';
const FICHIERS = ['./', './index.html', './etude.html', './manifest.webmanifest', './icon-192.png', './icon-512.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(FICHIERS))); self.skipWaiting(); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (url.origin !== location.origin) return;                  // graphique TradingView : pas de cache
  if (url.pathname.endsWith('score.json')) return;            // toujours en ligne
  e.respondWith(fetch(e.request).then(r => {                     // réseau d'abord, copie en cache
    const copie = r.clone(); caches.open(CACHE).then(c => c.put(e.request, copie)); return r;
  }).catch(() => caches.match(e.request)));
});
