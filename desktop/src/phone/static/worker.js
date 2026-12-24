// Online only. Never cache game images, history, or requests to run bots.
self.addEventListener('push', (event) => {
  event.waitUntil(
    self.registration.showNotification('Wizard Companion', {
      body: event.data?.text() || 'Check your activity.',
      icon: '/icon.png',
    }),
  )
})
self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  event.waitUntil(
    self.clients
      .matchAll({ type: 'window', includeUncontrolled: true })
      .then((windows) => (windows.length ? windows[0].focus() : self.clients.openWindow('/'))),
  )
})
