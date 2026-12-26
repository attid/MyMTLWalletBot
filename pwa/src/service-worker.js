import { immutable as build, assets as files } from "$app/manifest";
import { version } from "$app/env";
const assets = ["/", ...[...build, ...files].map((f) => "/" + f.path)],
  name = "mtl-test-" + version;
self.addEventListener("install", (e) =>
  e.waitUntil(
    caches
      .open(name)
      .then((c) => c.addAll(assets))
      .then(() => self.skipWaiting()),
  ),
);
self.addEventListener("activate", (e) =>
  e.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith("mtl-test-") && k !== name)
            .map((k) => caches.delete(k)),
        ),
      ),
  ),
);
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (
    url.origin === location.origin &&
    assets.includes(url.pathname) &&
    !url.search &&
    e.request.method === "GET"
  )
    e.respondWith(
      caches
        .open(name)
        .then(
          async (c) =>
            (await c.match(e.request, { ignoreVary: true })) ||
            fetch(e.request),
        ),
    );
});
