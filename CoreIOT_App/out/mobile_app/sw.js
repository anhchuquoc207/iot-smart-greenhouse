const CACHE = 'greenhouse-v3';

self.addEventListener('install', (event) =>
{
    event.waitUntil(caches.open(CACHE).then((cache) =>
    {
        return cache.addAll(['./', './index.html', './style.css', './app.js', './manifest.json', './icon.svg']);
    }));
});

self.addEventListener('fetch', (event) =>
{
    if (event.request.url.includes('/api/'))
    {
        return;
    }
    event.respondWith(fetch(event.request, { cache: 'no-store' }).catch(() =>
    {
        return caches.match(event.request);
    }));
});
