// Run with: node --test receptionist/frontend_tests/push_sw.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../../frontend/static/js/leadgenius-push-sw.js'), 'utf8');

function environment() {
  const listeners = {};
  const shown = [];
  const opened = [];
  const context = {
    self: {
      addEventListener(type, handler) { listeners[type] = handler; },
      registration: { showNotification(title, options) { shown.push({ title, options }); } },
    },
    clients: { openWindow(url) { opened.push(url); } },
  };
  return { context, listeners, shown, opened };
}

function fakePushEvent(payload) {
  // PushMessageData.json() is synchronous per the real Push API spec (unlike
  // Fetch's Response.json()) - the service worker code relies on that, so
  // the mock has to match it or every assertion here tests the mock, not
  // the real code.
  const waited = [];
  return { event: { data: { json: () => payload }, waitUntil(p) { waited.push(p); } }, waited };
}

test('CRITICAL urgency gets the longest vibration and stays on screen', async () => {
  const env = environment();
  vm.runInNewContext(source, env.context);
  const { event, waited } = fakePushEvent({ title: '🚨 Critical priority lead', body: 'Pipe burst!', urgency: 'CRITICAL', url: '/receptionist.html?business=1&conversation=2' });
  env.listeners.push(event);
  await Promise.all(waited);
  assert.equal(env.shown.length, 1);
  const { title, options } = env.shown[0];
  assert.equal(title, '🚨 Critical priority lead');
  // Array.from re-homes the vm-sandbox array into this (outer) realm first -
  // deepEqual under assert/strict also checks prototype identity, and an
  // array built inside vm.runInNewContext has a different Array.prototype
  // than this file's, even with identical contents.
  assert.deepEqual(Array.from(options.vibrate), [400, 150, 400, 150, 400]);
  assert.equal(options.requireInteraction, true);
  assert.equal(options.data.url, '/receptionist.html?business=1&conversation=2');
});

test('LOW urgency does not vibrate or force the notification to stay', async () => {
  const env = environment();
  vm.runInNewContext(source, env.context);
  const { event, waited } = fakePushEvent({ title: 'ℹ️ Low priority lead', urgency: 'LOW', url: '/x' });
  env.listeners.push(event);
  await Promise.all(waited);
  const { options } = env.shown[0];
  assert.deepEqual(Array.from(options.vibrate), []);
  assert.equal(options.requireInteraction, false);
});

test('missing/unparseable payload still shows a sensible fallback notification', async () => {
  const env = environment();
  vm.runInNewContext(source, env.context);
  const event = { data: null, waitUntil(p) { this._p = p; } };
  const waited = [];
  event.waitUntil = (p) => waited.push(p);
  env.listeners.push(event);
  await Promise.all(waited);
  assert.equal(env.shown.length, 1);
  assert.equal(env.shown[0].title, 'LeadGenius');
});

test('clicking the notification opens the conversation URL and closes it', async () => {
  const env = environment();
  vm.runInNewContext(source, env.context);
  let closed = false;
  const waited = [];
  const clickEvent = {
    notification: { data: { url: '/receptionist.html?business=1&conversation=2' }, close() { closed = true; } },
    waitUntil(p) { waited.push(p); },
  };
  env.listeners.notificationclick(clickEvent);
  await Promise.all(waited);
  assert.equal(closed, true);
  assert.deepEqual(env.opened, ['/receptionist.html?business=1&conversation=2']);
});
