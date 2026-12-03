// Service worker for LeadPulse Web Push (Phase 5). Registered by the
// owner-facing dashboard when they enable notifications for a business.
//
// Urgency -> notification behavior follows ntfy's priority model (see
// docs.ntfy.sh/publish/#message-priority): higher priority means longer/
// more insistent vibration and a notification that stays put instead of
// auto-dismissing, not just different-looking text. The emoji prefix in
// the title itself is set server-side (receptionist/tasks.py), mirroring
// ntfy's tag-to-emoji conversion.
var URGENCY_VIBRATE = {
  CRITICAL: [400, 150, 400, 150, 400],
  HIGH: [300, 100, 300],
  MEDIUM: [150],
  LOW: [],
};

self.addEventListener('push', function (event) {
  var data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { /* ignore */ }

  var urgency = data.urgency || 'MEDIUM';
  var title = data.title || 'LeadGenius';
  var url = data.url || '/';
  var options = {
    body: data.body || 'You have a new high-priority conversation.',
    vibrate: URGENCY_VIBRATE[urgency] || URGENCY_VIBRATE.MEDIUM,
    // Critical/high stay on screen until dismissed instead of vanishing
    // after a few seconds, matching ntfy's "pop-over" treatment for its
    // top two priority levels.
    requireInteraction: urgency === 'CRITICAL' || urgency === 'HIGH',
    // Same conversation pushing twice (e.g. a follow-up message before the
    // first notification was seen) replaces the old one instead of piling
    // up duplicate notifications for the same thread.
    tag: url,
    renotify: true,
    data: { url: url },
    actions: [{ action: 'view', title: 'View conversation' }],
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  var url = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil(clients.openWindow(url));
});
