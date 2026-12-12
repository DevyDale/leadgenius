/*!
 * LeadGenius AI Receptionist — embeddable widget (Phase 4).
 * Copy-paste fallback install: a single <script> tag, works on any site
 * (plain HTML, WordPress footer, Shopify theme, etc.) since it's just HTML.
 *
 * Usage:
 *   <script src="https://your-leadgenius-host/static/js/leadgenius-widget.js"
 *           data-business-id="123" data-api-base="https://your-leadgenius-host" async></script>
 *
 * data-mode="page" fills the page and opens straight away: the business's
 * own chat link (/chat/<id>-<name>/) uses it.
 *
 * No dependencies. Styles are isolated in a Shadow DOM so the widget never
 * leaks CSS into (or is broken by CSS from) the host page.
 */
(async function () {
  'use strict';

  var scriptTag = document.currentScript;
  if (!scriptTag) return;

  var businessId = scriptTag.getAttribute('data-business-id');
  var apiBase = (scriptTag.getAttribute('data-api-base') || '').replace(/\/$/, '');
  if (!businessId || !apiBase) {
    console.error('[LeadGenius widget] data-business-id and data-api-base are required.');
    return;
  }

  var pageMode = scriptTag.getAttribute('data-mode') === 'page';
  var pageBrand = scriptTag.getAttribute('data-brand-color');
  // The public installation id is not the private WordPress connection key.
  var connectionId = scriptTag.getAttribute('data-connection-id');
  var installationUrl = connectionId ? apiBase + '/api/receptionist/installations/' + encodeURIComponent(connectionId) + '/widget/' : null;
  var brandColor = /^#[0-9a-f]{6}$/i.test(pageBrand || '') ? pageBrand : '#06b6d4';
  if (installationUrl) {
    try {
      // POST, not GET: this is also the "phone home" proof-of-installation
      // signal - a real browser executed this script on the origin-matched
      // domain, which the backend accepts as verification even before the
      // business goes live (see widget_connection's handling of this).
      var configResponse = await fetch(installationUrl, {method: 'POST', credentials: 'omit', cache: 'no-store'});
      if (!configResponse.ok) return;
      var config = await configResponse.json();
      if (!config.enabled || String(config.business_id) !== String(businessId)) return;
      if (/^#[0-9a-f]{6}$/i.test(config.brand_color)) brandColor = config.brand_color;
    } catch (e) { return; }
  }
  // Avoid duplicate launchers when a theme includes its footer more than once.
  if (document.getElementById('leadgenius-widget-host')) return;

  var STORAGE_KEY = 'leadgenius_visitor_' + businessId;
  var visitorId = null;
  var conversationId = null;
  var lastStaffId = 0;
  var sending = false;
  var polling = false;
  var escalationShown = false;
  try { conversationId = window.localStorage.getItem(STORAGE_KEY + '_conversation'); } catch (e) {}
  try { visitorId = window.localStorage.getItem(STORAGE_KEY); } catch (e) { /* storage disabled */ }

  var apiUrl = function (path) {
    return apiBase + '/api/receptionist/businesses/' + businessId + path;
  };

  // ---- Shadow-DOM host, isolated from the page's own CSS -----------------
  var host = document.createElement('div');
  host.id = 'leadgenius-widget-host';
  host.style.setProperty('--lg-brand', brandColor);
  document.documentElement.appendChild(host);
  var root = host.attachShadow ? host.attachShadow({ mode: 'open' }) : host;

  var style = document.createElement('style');
  style.textContent = [
    ':host, .lg-root { all: initial; }',
    '.lg-root * { box-sizing: border-box; font-family: "Inter", -apple-system, BlinkMacSystemFont, sans-serif; }',
    '.lg-fab {',
    '  position: fixed; right: 24px; bottom: 24px; width: 60px; height: 60px; border-radius: 50%;',
    '  background: var(--lg-brand, #06b6d4); border: none; cursor: pointer;',
    '  box-shadow: 0 8px 24px rgba(6,182,212,0.35); z-index: 2147483000; display: flex;',
    '  align-items: center; justify-content: center; transition: transform 0.15s ease;',
    '}',
    '.lg-fab:hover { transform: scale(1.06); }',
    '.lg-fab svg { width: 28px; height: 28px; }',
    '.lg-panel {',
    '  position: fixed; right: 24px; bottom: 96px; width: 360px; max-width: calc(100vw - 32px);',
    '  height: 480px; max-height: calc(100vh - 140px); border-radius: 16px; overflow: hidden;',
    '  background: linear-gradient(180deg, rgba(15,23,42,0.98), rgba(10,14,26,0.99));',
    '  border: 1px solid rgba(139,92,246,0.25); box-shadow: 0 20px 60px rgba(0,0,0,0.45);',
    '  display: flex; flex-direction: column; z-index: 2147483000;',
    '  opacity: 0; transform: translateY(12px) scale(0.98); pointer-events: none;',
    '  transition: opacity 0.15s ease, transform 0.15s ease;',
    '}',
    '.lg-panel.lg-open { opacity: 1; transform: translateY(0) scale(1); pointer-events: auto; }',
    '.lg-header {',
    '  padding: 14px 16px; background: linear-gradient(90deg, rgba(6,182,212,0.15), rgba(139,92,246,0.15));',
    '  border-bottom: 1px solid rgba(148,163,184,0.15); display: flex; align-items: center; justify-content: space-between;',
    '}',
    '.lg-header-title { color: #e2e8f0; font-weight: 600; font-size: 15px; }',
    '.lg-header-sub { color: #94a3b8; font-size: 12px; margin-top: 2px; }',
    '.lg-close { background: none; border: none; color: #94a3b8; font-size: 20px; cursor: pointer; line-height: 1; padding: 4px; }',
    '.lg-close:hover { color: #e2e8f0; }',
    '.lg-messages { flex: 1; overflow-y: auto; padding: 14px; display: flex; flex-direction: column; gap: 10px; }',
    '.lg-bubble { max-width: 82%; padding: 9px 12px; border-radius: 14px; font-size: 13.5px; line-height: 1.45; white-space: pre-wrap; }',
    '.lg-bubble.lg-assistant { align-self: flex-start; background: #1e293b; color: #e2e8f0; border-bottom-left-radius: 4px; }',
    '.lg-bubble.lg-visitor { align-self: flex-end; background: var(--lg-brand, #06b6d4); color: #fff; border-bottom-right-radius: 4px; }',
    '.lg-bubble.lg-escalated { align-self: center; background: rgba(236,72,153,0.15); color: #f9a8d4; font-size: 11.5px; border-radius: 10px; }',
    '.lg-typing { align-self: flex-start; display: flex; gap: 4px; padding: 10px 12px; }',
    '.lg-typing span { width: 6px; height: 6px; border-radius: 50%; background: #64748b; animation: lg-bounce 1.2s infinite ease-in-out; }',
    '.lg-typing span:nth-child(2) { animation-delay: 0.15s; } .lg-typing span:nth-child(3) { animation-delay: 0.3s; }',
    '@keyframes lg-bounce { 0%, 60%, 100% { transform: translateY(0); opacity: 0.5; } 30% { transform: translateY(-4px); opacity: 1; } }',
    '.lg-input-row { display: flex; gap: 8px; padding: 12px; border-top: 1px solid rgba(148,163,184,0.15); }',
    '.lg-input {',
    '  flex: 1; background: #0f172a; border: 1px solid rgba(148,163,184,0.25); border-radius: 10px;',
    '  color: #e2e8f0; padding: 9px 12px; font-size: 13.5px; outline: none;',
    '}',
    '.lg-input:focus { border-color: #06b6d4; }',
    '.lg-send {',
    '  background: var(--lg-brand, #06b6d4); border: none; border-radius: 10px; color: #fff;',
    '  padding: 0 16px; font-size: 13px; font-weight: 600; cursor: pointer;',
    '}',
    '.lg-send:disabled { opacity: 0.5; cursor: default; }',
    '.lg-suggestions { display:flex;flex-wrap:wrap;gap:6px;padding:8px 14px; }',
    '.lg-suggestions[hidden] { display:none; }',
    '.lg-suggestions button { border:1px solid rgba(139,92,246,.3);background:rgba(139,92,246,.12);color:#e2e8f0;border-radius:12px;padding:7px 10px;font-size:12px;cursor:pointer; }',
    '@media(max-width:480px){.lg-panel{right:12px;bottom:86px;width:calc(100vw - 24px);max-width:none;height:560px;max-height:calc(100dvh - 110px)}.lg-fab{right:16px;bottom:16px}.lg-input{font-size:16px}}',
    '@media(prefers-reduced-motion:reduce){.lg-panel,.lg-fab,.lg-typing span{transition:none;animation:none}}',
    '.lg-bot-picker { display: flex; flex-direction: column; gap: 6px; align-self: stretch; margin-top: 2px; }',
    '.lg-bot-option {',
    '  background: rgba(139,92,246,0.12); border: 1px solid rgba(139,92,246,0.3); border-radius: 10px;',
    '  color: #e2e8f0; padding: 9px 12px; font-size: 13px; font-weight: 600; cursor: pointer; text-align: left;',
    '  transition: all 0.15s ease;',
    '}',
    '.lg-root.lg-page .lg-fab, .lg-root.lg-page .lg-close { display: none; }',
    '.lg-root.lg-page .lg-panel { left: 50%; right: auto; top: 88px; bottom: 28px; transform: translateX(-50%); width: min(720px, calc(100vw - 32px)); max-width: none; height: auto; max-height: none; transition: none; }',
    '.lg-root.lg-page .lg-panel.lg-open { transform: translateX(-50%); }',
    '.lg-root.lg-page .lg-messages { padding: 20px; } .lg-root.lg-page .lg-bubble { font-size: 15px; }',
    '@media(max-width:480px){.lg-root.lg-page .lg-panel{top:72px;bottom:0;width:100vw;border-radius:16px 16px 0 0}}',
    '.lg-bot-option:hover { background: rgba(139,92,246,0.22); border-color: rgba(139,92,246,0.5); }',
  ].join('\n');
  root.appendChild(style);

  var wrapper = document.createElement('div');
  wrapper.className = pageMode ? 'lg-root lg-page' : 'lg-root';
  root.appendChild(wrapper);

  var CHAT_ICON_SVG =
    '<svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">' +
    '<path d="M4 4h16v12H7l-3 3V4z" stroke="#fff" stroke-width="2" stroke-linejoin="round"/></svg>';
  var CLOSE_ICON = '×';

  var fab = document.createElement('button');
  fab.className = 'lg-fab';
  fab.setAttribute('aria-label', 'Open chat');
  fab.innerHTML = CHAT_ICON_SVG;
  wrapper.appendChild(fab);

  var panel = document.createElement('div');
  panel.className = 'lg-panel';
  panel.setAttribute('role', 'region');
  panel.setAttribute('aria-label', 'Business chat');
  panel.inert = true;
  fab.setAttribute('aria-expanded', 'false');
  panel.innerHTML =
    '<div class="lg-header">' +
    '  <div><div class="lg-header-title" data-lg="title">Chat with us</div>' +
    '  <div class="lg-header-sub" data-lg="sub">AI receptionist · Ask us a question</div></div>' +
    '  <button class="lg-close" aria-label="Close chat">' + CLOSE_ICON + '</button>' +
    '</div>' +
    '<div class="lg-messages" data-lg="messages" role="log" aria-live="polite" aria-label="Conversation"></div>' +
    '<div class="lg-suggestions" data-lg="suggestions"></div>' +
    '<div class="lg-input-row">' +
    '  <input class="lg-input" type="text" placeholder="Type a message..." aria-label="Your message" maxlength="4000" data-lg="input" />' +
    '  <button class="lg-send" data-lg="send">Send</button>' +
    '</div>';
  wrapper.appendChild(panel);

  var titleEl = panel.querySelector('[data-lg="title"]');
  var subEl = panel.querySelector('[data-lg="sub"]');
  var messagesEl = panel.querySelector('[data-lg="messages"]');
  var inputEl = panel.querySelector('[data-lg="input"]');
  var sendBtn = panel.querySelector('[data-lg="send"]');
  var closeBtn = panel.querySelector('.lg-close');
  var suggestionsEl = panel.querySelector('[data-lg="suggestions"]');
  ['What services do you offer?', 'What are your opening hours?'].forEach(function (question) {
    var button = document.createElement('button');
    button.textContent = question;
    button.addEventListener('click', function () {
      if (!selectedBot || sending || sendBtn.disabled) return;
      inputEl.value = question;
      handleSend();
    });
    suggestionsEl.appendChild(button);
  });

  var hasOpenedBefore = false;

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function addBubble(role, text) {
    var bubble = document.createElement('div');
    bubble.className = 'lg-bubble ' + (role === 'visitor' ? 'lg-visitor' : 'lg-assistant');
    bubble.textContent = text;
    messagesEl.appendChild(bubble);
    scrollToBottom();
    return bubble;
  }

  function addEscalatedNote() {
    var note = document.createElement('div');
    note.className = 'lg-bubble lg-escalated';
    if (escalationShown) return;
    escalationShown = true;
    note.textContent = "Your conversation is waiting for our team. Leave your contact details so we can follow up.";
    messagesEl.appendChild(note);
    scrollToBottom();
  }

  function showTyping() {
    var typing = document.createElement('div');
    typing.className = 'lg-typing';
    typing.setAttribute('data-lg', 'typing');
    typing.innerHTML = '<span></span><span></span><span></span>';
    messagesEl.appendChild(typing);
    scrollToBottom();
    return typing;
  }

  var BOT_STORAGE_KEY = 'leadgenius_bot_' + businessId;
  var selectedBot = null;

  function selectBot(bot) {
    selectedBot = bot;
    try { if (bot.id) window.localStorage.setItem(BOT_STORAGE_KEY, String(bot.id)); } catch (e) { /* storage disabled */ }
    var picker = messagesEl.querySelector('.lg-bot-picker');
    if (picker) picker.remove();
    titleEl.textContent = bot.name || 'Chat with us';
    addBubble('assistant', bot.greeting || "Hi! What can I help you with today?");
    inputEl.disabled = false;
    sendBtn.disabled = false;
    inputEl.focus();
  }

  function renderBotPicker(bots) {
    var wrap = document.createElement('div');
    wrap.className = 'lg-bot-picker';
    bots.forEach(function (bot) {
      var btn = document.createElement('button');
      btn.className = 'lg-bot-option';
      btn.textContent = bot.name;
      btn.addEventListener('click', function () { selectBot(bot); });
      wrap.appendChild(btn);
    });
    messagesEl.appendChild(wrap);
    scrollToBottom();
  }

  function loadBots() {
    inputEl.disabled = true;
    sendBtn.disabled = true;
    fetch(apiUrl('/bots/'))
      .then(function (r) { return r.json(); })
      .then(function (bots) {
        if (!bots || !bots.length) {
          selectBot({ id: null, name: 'Ava', greeting: "Hi! What can I help you with today?" });
          return;
        }
        if (bots.length === 1) {
          selectBot(bots[0]);
          return;
        }
        var savedId = null;
        try { savedId = window.localStorage.getItem(BOT_STORAGE_KEY); } catch (e) { /* storage disabled */ }
        var saved = savedId && bots.filter(function (b) { return String(b.id) === savedId; })[0];
        if (saved) {
          selectBot(saved);
        } else {
          addBubble('assistant', 'Hi! Who would you like to chat with?');
          renderBotPicker(bots);
        }
      })
      .catch(function () {
        selectBot({ id: null, name: 'Ava', greeting: "Hi! What can I help you with today?" });
      });
  }

  function sendMessage(text) {
    sending = true;
    suggestionsEl.hidden = true;
    addBubble('visitor', text);
    var typing = showTyping();
    sendBtn.disabled = true;

    fetch(apiUrl('/chat/'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, visitor_id: visitorId, bot_id: selectedBot && selectedBot.id }),
    })
      .then(function (r) {
        if (r.ok) return r.json();
        // Say why a message was refused instead of a generic failure. The
        // server's reasons are written for visitors ("not live yet", "paused",
        // "not enabled for this website"); a plan limit is the business's
        // billing, so the visitor gets a neutral line instead.
        return r.json().catch(function () { return {}; }).then(function (body) {
          var reason = (body && (body.error || body.detail)) || '';
          var err = new Error('refused');
          if (r.status === 429) err.visitorText = 'You are sending messages quickly. Please wait a moment and try again.';
          else if (/plan|limit/i.test(reason)) err.visitorText = "Our chat can't take new conversations right now. Please contact us another way.";
          else if (r.status === 403 || r.status === 400) err.visitorText = reason || "Our chat isn't available right now.";
          throw err;
        });
      })
      .then(function (data) {
        typing.remove();
        sendBtn.disabled = false;
        sending = false;
        if (String(conversationId) !== String(data.conversation_id)) { lastStaffId = 0; escalationShown = false; }
        conversationId = data.conversation_id;
        try { window.localStorage.setItem(STORAGE_KEY + '_conversation', String(conversationId)); } catch (e) {}
        if (data.visitor_id) {
          visitorId = data.visitor_id;
          try { window.localStorage.setItem(STORAGE_KEY, visitorId); } catch (e) { /* ignore */ }
        }
        if (data.reply) addBubble('assistant', data.reply);
        if (data.escalated) { addEscalatedNote(); subEl.textContent = 'Waiting for our team'; }
        pollConversation();
      })
      .catch(function (err) {
        typing.remove();
        sendBtn.disabled = false;
        sending = false;
        inputEl.value = text;
        addBubble('assistant', (err && err.visitorText) || "Sorry, something went wrong sending that. Please try again.");
      });
  }

  function handleSend() {
    var text = inputEl.value.trim();
    if (!text || sending || sendBtn.disabled) return;
    inputEl.value = '';
    sendMessage(text);
  }

  sendBtn.addEventListener('click', handleSend);
  inputEl.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') handleSend();
  });

  function pollConversation() {
    if (!conversationId || !visitorId || polling || sending || !panel.classList.contains('lg-open')) return;
    polling = true;
    fetch(apiUrl('/conversations/' + conversationId + '/'), {headers: {'X-Visitor-ID': visitorId}})
      .then(function (r) { if (!r.ok) throw new Error('Conversation unavailable'); return r.json(); })
      .then(function (data) {
        data.messages.forEach(function (message) {
          if (message.role === 'STAFF' && message.id > lastStaffId) {
            addBubble('assistant', 'Team: ' + message.text);
            lastStaffId = message.id;
          }
        });
        subEl.textContent = data.status === 'CLOSED' ? 'Resolved — send a message to start again' : data.status === 'ESCALATED' ? (data.handled_by ? 'Our team is handling your conversation' : 'Waiting for our team') : 'AI receptionist';
      })
      .catch(function () { subEl.textContent = 'Reconnecting to your conversation…'; })
      .finally(function () { polling = false; });
  }
  window.setInterval(pollConversation, 3000);

  function togglePanel() {
    var open = panel.classList.toggle('lg-open');
    panel.inert = !open;
    fab.setAttribute('aria-expanded', String(open));
    if (!open) fab.focus();
    if (open && !hasOpenedBefore) {
      hasOpenedBefore = true;
      loadBots();
    }
    if (open) { inputEl.focus(); pollConversation(); }
  }

  // Render acknowledgements are separate from server-side installation checks.
  // Recheck authorization so disconnect/pause also affects already-open pages.
  function reportInstallation() {
    if (!installationUrl) return;
    fetch(installationUrl, {method: 'POST', credentials: 'omit', cache: 'no-store'})
      .then(function (r) { if (!r.ok) throw new Error('Connection unavailable'); return r.json(); })
      .then(function (data) {
        host.hidden = !data.enabled;
        if (/^#[0-9a-f]{6}$/i.test(data.brand_color)) host.style.setProperty('--lg-brand', data.brand_color);
      })
      .catch(function () { host.hidden = true; });
  }
  // The initial config fetch above already IS the first phone-home ping -
  // no need to immediately repeat it here too. Only the recurring check
  // (catching disconnect/pause on already-open pages) still runs on a timer.
  if (installationUrl) window.setInterval(reportInstallation, 30000);

  // A pasted-code install has no connection to report to: tell LeadGenius
  // the chat is on this site (at most once a day per visitor), so the owner
  // hears about it without checking. The server only counts the business's
  // own website.
  function reportSeen() {
    if (connectionId || pageMode) return;
    var key = 'leadgenius_seen_' + businessId, now = Date.now();
    try {
      var last = Number(window.localStorage.getItem(key) || 0);
      if (now - last < 86400000) return;
      window.localStorage.setItem(key, String(now));
    } catch (e) { /* storage disabled: report anyway */ }
    fetch(apiUrl('/widget-seen/'), {method: 'POST', credentials: 'omit', cache: 'no-store', keepalive: true})
      .catch(function () {});
  }
  reportSeen();

  fab.addEventListener('click', togglePanel);
  closeBtn.addEventListener('click', togglePanel);
  panel.addEventListener('keydown', function (event) { if (event.key === 'Escape' && !pageMode && panel.classList.contains('lg-open')) togglePanel(); });
  if (pageMode) togglePanel();
})();
