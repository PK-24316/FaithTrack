const STATIC_CACHE = 'faithtrack-static-v2';
const PAGE_CACHE = 'faithtrack-pages-v2';
const STATIC_ASSETS = [
  '/static/style.css',
  '/static/app.js',
  '/static/firebase-init.js',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
  '/static/icons/apple-touch-icon.png',
];
const NO_CACHE_PATHS = ['/login', '/register', '/logout', '/verify-email', '/forgot-password', '/settings/export'];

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

self.addEventListener('message', (event) => {
  if (event.data === 'CLEAR_PAGE_CACHE') {
    event.waitUntil(caches.delete(PAGE_CACHE));
  }
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Any mutation clears cached HTML pages so the next screen is 100% fresh
  if (req.method !== 'GET') {
    if (url.origin === self.location.origin) {
      event.waitUntil(caches.delete(PAGE_CACHE));
    }
    return;
  }

  // 1. Cache-first with background refresh for static assets & Google Fonts
  const isStatic =
    (url.origin === self.location.origin && (url.pathname.startsWith('/static/') || url.pathname.startsWith('/avatar/'))) ||
    url.hostname === 'fonts.googleapis.com' ||
    url.hostname === 'fonts.gstatic.com';

  if (isStatic) {
    event.respondWith(
      caches.open(STATIC_CACHE).then(async (cache) => {
        const cached = await cache.match(req);
        const networkPromise = fetch(req)
          .then((res) => {
            if (res && res.ok) cache.put(req, res.clone());
            return res;
          })
          .catch(() => null);
        return cached || (await networkPromise) || new Response('', { status: 504 });
      })
    );
    return;
  }

  if (url.origin !== self.location.origin) return;

  // Never cache auth/logout/export routes
  if (NO_CACHE_PATHS.some((p) => url.pathname.startsWith(p))) {
    if (url.pathname.startsWith('/logout')) {
      event.waitUntil(caches.delete(PAGE_CACHE));
    }
    return;
  }

  // 2. Stale-while-revalidate for signed-in app pages (instant tab switches + fresh background sync)
  if (req.mode === 'navigate' || (req.headers.get('accept') || '').includes('text/html')) {
    event.respondWith(
      caches.open(PAGE_CACHE).then(async (cache) => {
        const cached = await cache.match(req);
        const networkPromise = fetch(req)
          .then((res) => {
            // Only cache 200 HTML responses that weren't redirected to /login
            if (res && res.ok && !res.redirected && (res.headers.get('content-type') || '').includes('text/html')) {
              cache.put(req, res.clone());
            }
            return res;
          })
          .catch(() => null);

        if (cached) {
          event.waitUntil(networkPromise);
          return cached;
        }
        return (await networkPromise) || new Response('Offline', { status: 503 });
      })
    );
  }
});
