const STATIC_CACHE = 'faithtrack-static-v10';
const PAGE_CACHE = 'faithtrack-pages-v10';
const STATIC_ASSETS = [
  '/static/style.css?v=20261222c',
  '/static/app.js?v=20261222c',
  '/static/firebase-init.js',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
  '/static/icons/apple-touch-icon.png',
];
const NO_CACHE_PATHS = [
  '/login',
  '/register',
  '/logout',
  '/verify-email',
  '/forgot-password',
  '/settings/export',
  '/api/ping',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then((cache) => cache.addAll(STATIC_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((k) => k !== STATIC_CACHE && k !== PAGE_CACHE)
          .map((k) => caches.delete(k))
      )
    )
  );
  self.clients.claim();
});

async function warmRoutes(urls) {
  if (!Array.isArray(urls) || !urls.length) return;
  const cache = await caches.open(PAGE_CACHE);
  const batchSize = 4;
  for (let i = 0; i < urls.length; i += batchSize) {
    const slice = urls.slice(i, i + batchSize);
    await Promise.all(
      slice.map(async (path) => {
        try {
          const req = new Request(path, {
            credentials: 'same-origin',
            cache: 'no-cache',
            headers: { Accept: 'text/html' },
          });
          const res = await fetch(req);
          if (res && res.ok && !res.redirected && (res.headers.get('content-type') || '').includes('text/html')) {
            await cache.put(new Request(path, { headers: { Accept: 'text/html' } }), res.clone());
          }
        } catch (e) {}
      })
    );
  }
}

self.addEventListener('message', (event) => {
  const data = event.data;
  if (data === 'CLEAR_PAGE_CACHE') {
    event.waitUntil(caches.delete(PAGE_CACHE));
  } else if (data && data.type === 'WARM_ROUTES') {
    event.waitUntil(warmRoutes(data.urls));
  } else if (data && data.type === 'REFRESH_URL' && data.url) {
    event.waitUntil(warmRoutes([data.url]));
  }
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Let POST/PUT/DELETE pass straight to network (offline queueing is handled in app.js)
  if (req.method !== 'GET') {
    return;
  }

  // 1. Pure cache-first for static assets, fonts, and Chart.js CDN (zero network once cached)
  const isStatic =
    (url.origin === self.location.origin && (url.pathname.startsWith('/static/') || url.pathname.startsWith('/avatar/'))) ||
    url.hostname === 'fonts.googleapis.com' ||
    url.hostname === 'fonts.gstatic.com' ||
    url.hostname === 'cdn.jsdelivr.net';

  if (isStatic) {
    event.respondWith(
      caches.open(STATIC_CACHE).then(async (cache) => {
        const cached = await cache.match(req);
        if (cached) return cached;
        try {
          const res = await fetch(req);
          if (res && (res.ok || res.type === 'opaque')) {
            cache.put(req, res.clone());
          }
          return res;
        } catch (e) {
          return new Response('', { status: 504 });
        }
      })
    );
    return;
  }

  if (url.origin !== self.location.origin) return;

  // Never cache auth/logout/export/ping routes
  if (NO_CACHE_PATHS.some((p) => url.pathname.startsWith(p))) {
    if (url.pathname.startsWith('/logout')) {
      event.waitUntil(caches.delete(PAGE_CACHE));
    }
    return;
  }

  // 2. Pure cache-first for signed-in HTML pages:
  //    Serves directly from local cache with ZERO network requests during navigation.
  //    Cache is only refreshed after mutations (add/edit/delete) or manual Sync/Refresh.
  if (req.mode === 'navigate' || (req.headers.get('accept') || '').includes('text/html')) {
    event.respondWith(
      caches.open(PAGE_CACHE).then(async (cache) => {
        // Bypass cache only when explicitly requested via ?_sync=1
        const bypass = url.searchParams.has('_sync');
        if (!bypass) {
          const exactCached = await cache.match(req);
          if (exactCached) return exactCached;
          const fallbackCached = await cache.match(req, { ignoreSearch: true });
          if (fallbackCached) return fallbackCached;
        }

        try {
          const cleanUrl = new URL(req.url);
          cleanUrl.searchParams.delete('_sync');
          const res = await fetch(req);
          if (res && res.ok && !res.redirected && (res.headers.get('content-type') || '').includes('text/html')) {
            cache.put(new Request(cleanUrl.toString(), { headers: { Accept: 'text/html' } }), res.clone());
            if (cleanUrl.search) {
              cache.put(new Request(cleanUrl.pathname, { headers: { Accept: 'text/html' } }), res.clone()).catch(() => {});
            }
          }
          return res;
        } catch (e) {
          const homeCached = await cache.match('/');
          if (homeCached) return homeCached;
          return new Response(
            '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>FaithTrack · Offline</title><body style="font-family:system-ui,sans-serif;padding:40px;max-width:460px;margin:auto;text-align:center"><h2>You are offline</h2><p>This page has not been cached on this device yet. Reconnect once to cache all tabs for instant offline access.</p><p><a href="/">Back to Overview</a></p></body>',
            { status: 200, headers: { 'Content-Type': 'text/html; charset=utf-8' } }
          );
        }
      })
    );
  }
});
