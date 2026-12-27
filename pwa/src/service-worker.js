import { immutable as build, assets as files } from "$app/manifest";
import { version } from "$app/env";

const assets = ["/", ...[...build, ...files].map((f) => "/" + f.path)];
const prefix = "mtl-test-";
const marker = "/.mtl-selected";
const metadata = () => caches.open("mtl-release-v1");
async function selected() {
  const entry = await (await metadata()).match(marker);
  return entry?.text();
}

// A browser may activate a new worker as soon as the last window closes.
// Only the pinned cache determines which application the next window opens.
async function stage() {
  const cache = await caches.open(prefix + version);
  await cache.addAll(
    assets.map(
      (path) => new Request(path, { cache: "no-store", redirect: "error" }),
    ),
  );
  const root = await cache.match("/", { ignoreVary: true });
  if (!root || !(await root.text()).includes('data-build="' + version + '"'))
    throw Error("Release mismatch");
  for (const item of build) {
    const response = await cache.match("/" + item.path, { ignoreVary: true });
    const type = response?.headers.get("content-type") ?? "";
    if (
      !response ||
      (item.path.endsWith(".js") && !type.includes("javascript")) ||
      (item.path.endsWith(".css") && !type.includes("text/css"))
    )
      throw Error("Invalid asset");
  }
}
async function commit() {
  await (await metadata()).put(marker, new Response(version));
}
self.addEventListener("install", (event) =>
  event.waitUntil(
    (async () => {
      if (!(await selected())) {
        await stage();
        await commit();
      }
    })(),
  ),
);
self.addEventListener("activate", (event) =>
  event.waitUntil(self.clients.claim()),
);

async function alone(id) {
  const windows = await self.clients.matchAll({
    includeUncontrolled: true,
    type: "window",
  });
  return windows.length === 1 && windows[0].id === id;
}
async function apply(source, data) {
  if (data.to !== version || data.from !== (await selected())) return "changed";
  if (!(await alone(source.id))) return "tabs";
  await stage();
  if (!(await alone(source.id))) return "tabs";
  if (data.from !== (await selected()) || Date.now() > data.deadline)
    return "changed";
  await commit();
  return "ok";
}
self.addEventListener("message", (event) => {
  if (
    event.data?.action !== "apply-release" ||
    !event.source ||
    !event.ports[0]
  )
    return;
  event.waitUntil(
    (async () => {
      const outcome = await apply(event.source, event.data).catch(
        () => "failed",
      );
      event.ports[0].postMessage(outcome);
      if (outcome === "ok") {
        for (const key of await caches.keys()) {
          if (
            key.startsWith(prefix) &&
            key !== prefix + version &&
            key !== prefix + event.data.from
          )
            await caches.delete(key);
        }
      }
    })(),
  );
});
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== location.origin || event.request.method !== "GET") return;
  if (
    url.pathname !== "/" &&
    url.pathname !== "/index.html" &&
    !url.pathname.startsWith("/_app/immutable/") &&
    !assets.includes(url.pathname)
  )
    return;
  event.respondWith(
    (async () => {
      const name = await selected();
      const cache = await caches.open(prefix + name);
      const path = url.pathname === "/index.html" ? "/" : url.pathname;
      return (
        (await cache.match(path, { ignoreVary: true })) || Response.error()
      );
    })(),
  );
});
