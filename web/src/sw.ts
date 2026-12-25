/// <reference lib="webworker" />
import { cacheNames } from "workbox-core";
import { cleanupOutdatedCaches, getCacheKeyForURL, precacheAndRoute } from "workbox-precaching";
import { pendingItems } from "./lib/db";
import { getStatus, runSync } from "./lib/sync";

declare const self: ServiceWorkerGlobalScope & { __WB_MANIFEST: { url: string; revision: string | null }[] };

// The whole app is kept on the device, so opening it never waits for the network.
// What comes after "?" is read by the page itself. API calls are not touched here: their data lives in the local database.
const files = self.__WB_MANIFEST;
precacheAndRoute(files, { directoryIndex: "index.html", ignoreURLParametersMatching: [/./] });
cleanupOutdatedCaches();

// Workbox fetches the files one by one from the first, and passes over those already kept. Far from the server that takes
// a minute, so others are fetched beside it from the last. A failure here changes nothing: Workbox decides if all arrived.
async function ahead() {
  const cache = await caches.open(cacheNames.precache);
  const left = [...files];
  const next = async () => {
    for (let file = left.pop(); file; file = left.pop()) {
      const key = getCacheKeyForURL(file.url);
      if (!key || (await cache.match(key))) continue;
      const answer = await fetch(file.url, { cache: file.revision ? "reload" : "default", credentials: "same-origin" });
      // A page cannot be opened from an answer that was redirected, so it is kept as a new one.
      if (answer.ok) await cache.put(key, answer.redirected ? new Response(await answer.blob(), { headers: answer.headers }) : answer);
    }
  };
  await Promise.allSettled(Array.from({ length: 8 }, next));
}
self.addEventListener("install", (event) => event.waitUntil(ahead()));

// From the first visit on: a page opened before the worker was ready would lose its files when the network goes.
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("message", (event) => {
  if (event.data === "use-new-version") void self.skipWaiting();
  // A page that was loading at the moment of activation is missed by the claim above, and asks for itself.
  if (event.data === "keep-this-page") event.waitUntil(self.clients.claim());
});

// Android: send what is waiting when the network returns, even with the app closed.
self.addEventListener("sync", (event) => {
  const sync = event as ExtendableEvent & { tag: string };
  if (sync.tag === "outbox")
    sync.waitUntil(runSync().then(async () => {
      // Failing asks the browser to try again later.
      if (getStatus().connection === "offline" && (await pendingItems()).length) throw new Error("still offline");
    }));
});
