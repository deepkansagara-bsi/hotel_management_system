// The guest app's service worker (/app-sw.js; CACHE is written above it by the server). Every page comes from the
// network: the phone keeps only the offline page, which holds nothing private, so there is never an old file or an old page.
const OFFLINE = "/app/offline";
const BACK_OFFICE = /^\/(web|odoo)(\/|$)/; // Odoo's own app, with its own worker

self.addEventListener("install", (event) => {
    event.waitUntil(
        caches.open(CACHE).then((cache) => cache.add(new Request(OFFLINE, { cache: "reload" }))).then(() => self.skipWaiting())
    );
});

self.addEventListener("activate", (event) => {
    event.waitUntil(
        caches.keys()
            .then((names) => Promise.all(names.filter((name) => name.startsWith("hotel-app-") && name !== CACHE).map((name) => caches.delete(name))))
            .then(() => self.clients.claim())
    );
});

self.addEventListener("fetch", (event) => {
    const { request } = event;
    if (request.mode !== "navigate" || request.method !== "GET" || BACK_OFFICE.test(new URL(request.url).pathname)) {
        return;
    }
    event.respondWith(fetch(request).catch(() => caches.match(OFFLINE)));
});

self.addEventListener("push", (event) => {
    const { title, options = {} } = event.data.json();
    event.waitUntil(
        self.registration.showNotification(title, {
            icon: "/hotel_base/static/img/app-icon-192.png",
            body: options.body,
            data: options.data,
        })
    );
});

self.addEventListener("notificationclick", (event) => {
    event.notification.close();
    const url = new URL(event.notification.data?.url || "/app", self.location.origin);
    if (url.origin === self.location.origin) {
        event.waitUntil(self.clients.openWindow(url.href));
    }
});

// The push service replaced the address of this phone: tell the hotel the new one.
self.addEventListener("pushsubscriptionchange", (event) => {
    if (!event.oldSubscription) {
        return;
    }
    event.waitUntil(
        self.registration.pushManager.subscribe(event.oldSubscription.options).then((subscription) => {
            const key = new Uint8Array(subscription.options.applicationServerKey);
            const vapid_public_key = btoa(String.fromCharCode(...key)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=/g, "");
            return fetch("/app/push/subscribe", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ jsonrpc: "2.0", method: "call", params: { endpoint: subscription.endpoint, keys: subscription.toJSON().keys, vapid_public_key } }),
            });
        })
    );
});
