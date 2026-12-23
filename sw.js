const CACHE_NAME = 'the-margin-v4';
const APP_SHELL = [
  './',
  './index.html',
  './styles.css?v=4',
  './theme.js?v=4',
  './app.js?v=4',
  './manifest.webmanifest',
  './icons/icon.svg?v=4',
  './icons/apple-touch-icon.png?v=4',
  './icons/icon-192.png',
  './icons/icon-512.png'
];
const DATA_FILES = ['./data/edition.json', './data/archive/index.json'];
const TIMEOUT_MS = 4000;

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await cache.addAll(APP_SHELL.map((u) => new Request(u, { cache: 'reload' })));
    // So the first install already works offline
    await Promise.allSettled(DATA_FILES.map((u) => cache.add(new Request(u, { cache: 'reload' }))));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)));
    await self.clients.claim();
  })());
});

// Network first, falling back to cache when offline or on a very slow connection
async function networkFirst(event) {
  const req = event.request;
  const cache = await caches.open(CACHE_NAME);
  const network = fetch(req).then(async (res) => {
    if (res.ok) {
      await cache.put(req, res.clone());
      if (req.url.endsWith('/data/archive/index.json')) await pruneArchives(cache, res.clone());
    }
    return res;
  });
  event.waitUntil(network.catch(() => {}));
  const timeout = new Promise((resolve) => setTimeout(resolve, TIMEOUT_MS));
  try {
    const first = await Promise.race([network, timeout]);
    if (first) return first;
  } catch (_) {}
  const cached = await cache.match(req, { ignoreSearch: req.mode === 'navigate' });
  return cached || network;
}

async function pruneArchives(cache, indexResponse) {
  const live = new Set(((await indexResponse.json()).dates || []).map((d) => d.date));
  for (const key of await cache.keys()) {
    const m = key.url.match(/data\/archive\/(\d{4}-\d{2}-\d{2})\.json$/);
    if (m && !live.has(m[1])) await cache.delete(key);
  }
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET' || new URL(req.url).origin !== self.location.origin) return;
  if (req.mode === 'navigate' || req.url.includes('/data/')) {
    event.respondWith(networkFirst(event));
    return;
  }
  // Versioned static files: cache first
  event.respondWith(caches.match(req).then((cached) => cached || fetch(req)));
});
