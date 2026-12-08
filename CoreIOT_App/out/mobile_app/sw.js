const CACHE = 'greenhouse-v1';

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
    event.respondWith(fetch(event.request).catch(() =>
    {
        return caches.match(event.request);
    }));
});
