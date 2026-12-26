self.addEventListener('push', event => {
    const {message, url} = event.data.json();
    event.waitUntil(self.registration.showNotification('Zara', {body: message, data: {url}}));
});

self.addEventListener('notificationclick', event => {
    event.notification.close();
    event.waitUntil(clients.openWindow(event.notification.data.url));
});

// Firefox replaces subscriptions now and then; without this the server keeps a dead one.
self.addEventListener('pushsubscriptionchange', event => {
    event.waitUntil((async () => {
        const subscription = await self.registration.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey: '{{ push_key }}',
        });
        await fetch('/push/subscribe', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(subscription),
        });
    })());
});
