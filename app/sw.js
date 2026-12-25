// Hält die letzte Ausgabe samt Bildern bereit, falls gerade kein Netz da ist.
const START = self.registration.scope, LOKAL = new URL(START).pathname === '/';
const heute = () => 'ausgabe-' + new Date().toLocaleDateString('sv');
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  const r = e.request, seite = r.mode === 'navigate', daten = r.url.endsWith('/ausgabe.bin');
  if (r.method !== 'GET' || !(seite || daten || r.destination === 'image')) return;
  e.respondWith((async () => {
    if (!seite && !daten) { const da = await caches.match(r); if (da) return da; }
    try {
      const antwort = await fetch(r);
      if (antwort.ok || antwort.type === 'opaque') {
        const kopie = antwort.clone(), name = heute();
        e.waitUntil((async () => {
          await (await caches.open(name)).put(seite ? START : r, kopie);
          // Altes erst wegräumen, wenn die neue Ausgabe wirklich da ist
          if (daten || seite && LOKAL) for (const alt of await caches.keys()) if (alt.startsWith('ausgabe-') && alt !== name) await caches.delete(alt);
        })());
        return antwort;
      }
      throw Error('HTTP ' + antwort.status);
    } catch (fehler) {
      const alt = await caches.match(seite ? START : r);
      if (alt) return alt;
      throw fehler;
    }
  })());
});
