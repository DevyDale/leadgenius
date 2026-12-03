// Run with: node --test receptionist/frontend_tests/widget.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../../frontend/static/js/leadgenius-widget.js'), 'utf8');

function environment(config) {
  const elements = [];
  const requests = [];
  const timers = [];
  function element() {
    const children = [];
    return {
      style: {setProperty() {}}, children, classList: {contains: () => false, toggle: () => true},
      appendChild(node) { children.push(node); }, attachShadow() { return element(); },
      setAttribute() {}, addEventListener() {}, querySelector() {return element();},
      focus() {}, remove() {},
    };
  }
  const attrs = {'data-api-base': 'https://app.example', 'data-business-id': '42', 'data-connection-id': 'installation'};
  const context = {
    console,
    document: {
      currentScript: {getAttribute: key => attrs[key]},
      getElementById: id => elements.find(e => e.id === id),
      createElement() {const e = element(); elements.push(e); return e;},
      documentElement: element(),
    },
    window: {localStorage: {getItem: () => null, setItem() {}}, setInterval(callback, delay) {timers.push({callback, delay});}},
    async fetch(url, options) {requests.push({url, options}); return {ok:true, json:async () => config.current};},
  };
  return {context, elements, requests, timers};
}

test('revoked or paused installation does not create a widget', async () => {
  const env = environment({current:{enabled:false, business_id:42}});
  await vm.runInNewContext(source, env.context);
  assert.equal(env.elements.length, 0);
  assert.equal(env.requests.length, 1);
});

test('the very first config check is itself a phone-home POST, even when not yet enabled', async () => {
  // Verification has to be reachable before a business goes live (activation
  // itself requires it already set), so this can't wait for enabled:true.
  const env = environment({current:{enabled:false, business_id:42}});
  await vm.runInNewContext(source, env.context);
  assert.equal(env.requests.length, 1);
  assert.equal(env.requests[0].options.method, 'POST');
});

test('connection cannot render another business widget', async () => {
  const env = environment({current:{enabled:true, business_id:7}});
  await vm.runInNewContext(source, env.context);
  assert.equal(env.elements.length, 0);
});

test('successful load acknowledges rendering and disconnect hides existing widget', async () => {
  const config = {current:{enabled:true, business_id:42, brand_color:'#123456'}};
  const env = environment(config);
  await vm.runInNewContext(source, env.context);
  await new Promise(resolve => setImmediate(resolve));
  const host = env.elements.find(e => e.id === 'leadgenius-widget-host');
  assert.ok(host);
  assert.ok(env.requests.some(r => r.options?.method === 'POST'));
  assert.ok(env.requests.every(r => !r.options?.headers?.['X-LeadGenius-Key']));
  config.current = {enabled:false};
  env.timers.find(t => t.delay === 30000).callback();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(host.hidden, true);
});

test('configuration network failure leaves the host page untouched', async () => {
  const env = environment({});
  env.context.fetch = async () => {throw new Error('offline');};
  await vm.runInNewContext(source, env.context);
  assert.equal(env.elements.length, 0);
});
