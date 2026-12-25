/// <reference lib="webworker" />
import { cleanupOutdatedCaches, precacheAndRoute } from "workbox-precaching";
import { pendingItems } from "./lib/db";
import { getStatus, runSync } from "./lib/sync";

declare const self: ServiceWorkerGlobalScope & { __WB_MANIFEST: { url: string; revision: string | null }[] };

// The whole app is kept on the device, so opening it never waits for the network.
// What comes after "?" is read by the page itself. API calls are not touched here: their data lives in the local database.
precacheAndRoute(self.__WB_MANIFEST, { directoryIndex: "index.html", ignoreURLParametersMatching: [/./] });
cleanupOutdatedCaches();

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
