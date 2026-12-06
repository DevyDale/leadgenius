/*
 * Phase 6 restaurant workspace (docs/RESTAURANT_OPERATIONS.md §23).
 * A Vue mixin used by receptionist.html. It only displays what the backend
 * returns and sends what staff choose: availability, allocation, prices,
 * totals, statuses, payments and permissions are all decided by the API.
 */
window.LGRestaurant = {
  data() {
    return {
      rsTab: 'today', rsMe: null, rsMsg: '', rsErr: false, rsBusy: false,
      rsDay: '', rsRes: null, rsOpenRes: null, rsSessions: [], rsWait: [], rsFloor: null,
      rsNew: {date: '', time: '', party_size: 2, name: '', phone: '', email: '', special_requests: '', occasion: '', staff_notes: ''},
      rsSlots: null, rsShowNew: false, rsShowWalk: false, rsWalk: {party_size: 2, name: '', tables: []},
      rsShowWait: false, rsWaitForm: {name: '', phone: '', party_size: 2, time: '', notify_by: ''},
      rsSeatTables: [], rsMoveTables: [],
      rsSettings: null, rsSetForm: {}, rsPeriod: {name: '', days: ['mon','tue','wed','thu','fri','sat','sun'], start_time: '12:00', end_time: '15:00', reservable: true, max_covers: null},
      rsClosure: {date: '', closed: true, open_time: '', close_time: '', note: ''},
      rsArea: {name: ''}, rsTable: {area: '', number: '', min_seats: 1, max_seats: 4, reservable: true},
      rsCombo: {name: '', tables: [], min_seats: 1, max_seats: 6},
      rsMenu: null, rsItem: null, rsItemForm: {}, rsNewMenu: {name: ''}, rsNewCat: {menu: '', name: ''},
      rsNewItem: {category: '', name: '', price: '', description: ''},
      rsMod: {name: '', min_select: 0, max_select: 1, options: [{name: '', price_delta: '0'}]},
      rsReport: null, rsRepFrom: '', rsRepTo: '',
      // orders and kitchen
      orTab: 'orders', orList: null, orFilter: '', orOpen: null, orNew: null, orQuote: null, orPay: {method: 'CASH', amount: '', reference: '', note: ''},
      orKitchen: null, orStation: '', orTimer: null, orVersion: '',
    };
  },
  computed: {
    rsCan() { const d = (this.rsMe && this.rsMe.duties) || []; return k => d.includes(k); },
    rsAllTables() { return this.rsFloor ? this.rsFloor.areas.flatMap(a => a.tables.map(t => ({...t, areaName: a.name}))) : []; },
    rsMenuItems() { return this.rsMenu ? this.rsMenu.menus.flatMap(m => m.categories.flatMap(c => c.items.map(i => ({...i, categoryName: c.name, menuName: m.name})))) : []; },
    rsCategories() { return this.rsMenu ? this.rsMenu.menus.flatMap(m => m.categories.map(c => ({id: c.id, label: `${m.name} · ${c.name}`}))) : []; },
  },
  beforeUnmount() { this.orStopKitchen(); },
  methods: {
    rsFail(err, fallback) {
      const d = err && err.response && err.response.data;
      let msg = (d && (d.error || d.detail)) || fallback;
      if (d && d.fields) msg += ' ' + Object.entries(d.fields).map(([k, v]) => `${k}: ${v}`).join(' ');
      if (d && d.alternatives && d.alternatives.length) msg += ' Free: ' + d.alternatives.map(a => a.time).join(', ');
      this.rsMsg = msg; this.rsErr = true;
    },
    rsOk(msg) { this.rsMsg = msg; this.rsErr = false; },
    rsUrl(p) { return this.wsUrl('restaurant/' + p); },
    async rsCall(method, path, body, okMsg) {
      if (this.rsBusy) return null;
      this.rsBusy = true;
      try {
        const res = await axios({method, url: this.rsUrl(path), data: body});
        if (okMsg) this.rsOk(okMsg);
        return res.data || {};
      } catch (err) { this.rsFail(err, 'That did not work.'); return null; }
      finally { this.rsBusy = false; }
    },
    rsLocal(iso) { return iso ? new Date(iso).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}) : ''; },
    rsBadge(status) {
      return ({CONFIRMED: 'lg-badge-success', SEATED: 'lg-badge-accent', PENDING: 'lg-badge-warning', REQUESTED: 'lg-badge-warning',
        CHECKED_IN: 'lg-badge-accent', CANCELLED: '', DECLINED: '', NO_SHOW: 'lg-badge-danger', COMPLETED: '',
        AVAILABLE: 'lg-badge-success', OCCUPIED: 'lg-badge-accent', RESERVED: 'lg-badge-warning', CLEANING: 'lg-badge-warning',
        OUT_OF_SERVICE: 'lg-badge-danger', SUBMITTED: 'lg-badge-warning', ACCEPTED: 'lg-badge-accent', IN_PREPARATION: 'lg-badge-accent',
        READY: 'lg-badge-success', SERVED: '', UNPAID: 'lg-badge-warning', PAID: 'lg-badge-success', PARTIALLY_PAID: 'lg-badge-warning',
        PREPARING: 'lg-badge-accent'})[status] || 'lg-badge-neutral';
    },
    // ── load ──
    async rsEnter(tab) {
      this.rsMsg = '';
      if (!this.rsMe) { try { this.rsMe = (await axios.get(this.rsUrl('me/'))).data; } catch (err) { this.rsFail(err, 'Could not load the restaurant.'); return; } }
      if (!this.rsDay) this.rsDay = this.rsMe.today;
      if (tab) this.rsTab = tab;
      this.rsLoadTab();
    },
    rsLoadTab() {
      const t = this.rsTab;
      if (t === 'today') { this.rsLoadDay(); this.rsLoadFloor(); }
      if (t === 'floor') this.rsLoadFloor();
      if (t === 'menu') this.rsLoadMenu();
      if (t === 'settings') this.rsLoadSettings();
      if (t === 'reports') this.rsLoadReport();
    },
    async rsLoadDay() {
      try {
        this.rsRes = (await axios.get(this.rsUrl('reservations/'), {params: {date: this.rsDay}})).data;
        if (this.rsCan('service')) this.rsSessions = (await axios.get(this.rsUrl('sessions/'))).data.results;
        if (this.rsMe.waitlist_enabled) this.rsWait = (await axios.get(this.rsUrl('waitlist/'), {params: {date: this.rsDay}})).data.results;
      } catch (err) { this.rsFail(err, 'Could not load reservations.'); }
    },
    async rsLoadFloor() {
      try { this.rsFloor = (await axios.get(this.rsUrl('floor/'), {params: {date: this.rsDay}})).data; }
      catch (err) { this.rsFail(err, 'Could not load the floor.'); }
    },
    // ── reservations ──
    rsStartNew() { this.rsShowNew = true; this.rsSlots = null; this.rsNew = {...this.rsNew, date: this.rsDay, time: ''}; },
    async rsCheck() {
      try { this.rsSlots = (await axios.get(this.rsUrl('availability/'), {params: {date: this.rsNew.date, party_size: this.rsNew.party_size}})).data.slots; }
      catch (err) { this.rsFail(err, 'Could not check availability.'); }
    },
    async rsCreate(tables) {
      const body = {...this.rsNew, party_size: Number(this.rsNew.party_size)};
      if (tables) body.tables = tables;
      const r = await this.rsCall('post', 'reservations/', body, 'Reservation saved.');
      if (r) { this.rsShowNew = false; this.rsOpenRes = r; this.rsLoadDay(); this.rsLoadFloor(); }
    },
    async rsOpen(r) {
      try { this.rsOpenRes = (await axios.get(this.rsUrl(`reservations/${r.id}/`))).data; this.rsSeatTables = []; }
      catch (err) { this.rsFail(err, 'Could not open the reservation.'); }
    },
    async rsAction(action, extra) {
      if (!this.rsOpenRes) return;
      if (['cancel', 'decline', 'no_show'].includes(action) && !confirm(`${action.replace('_', '-')} reservation ${this.rsOpenRes.reference}?`)) return;
      const r = await this.rsCall('post', `reservations/${this.rsOpenRes.id}/action/`, {action, ...(extra || {})}, 'Updated.');
      if (r) { this.rsOpenRes = r; this.rsLoadDay(); this.rsLoadFloor(); }
    },
    async rsReschedule(form) {
      const r = await this.rsCall('patch', `reservations/${this.rsOpenRes.id}/`, form, 'Reservation changed.');
      if (r) { this.rsOpenRes = r; this.rsLoadDay(); }
    },
    // ── walk-ins, sessions, waitlist ──
    async rsWalkIn() {
      const body = {party_size: Number(this.rsWalk.party_size), name: this.rsWalk.name};
      if (this.rsWalk.tables.length) body.tables = this.rsWalk.tables.map(Number);
      const r = await this.rsCall('post', 'walk-ins/', body, 'Party seated.');
      if (r) { this.rsShowWalk = false; this.rsWalk = {party_size: 2, name: '', tables: []}; this.rsLoadDay(); this.rsLoadFloor(); }
    },
    async rsSession(s, action, extra) {
      if (action === 'end' && !confirm(`End ${s.name}'s visit? The tables go to cleaning.`)) return;
      const r = await this.rsCall('post', `sessions/${s.id}/action/`, {action, ...(extra || {})}, 'Updated.');
      if (r) { this.rsLoadDay(); this.rsLoadFloor(); }
    },
    async rsAddWait() {
      const body = {...this.rsWaitForm, party_size: Number(this.rsWaitForm.party_size), date: this.rsDay};
      if (!body.time) delete body.time;
      const r = await this.rsCall('post', 'waitlist/', body, 'Added to the waitlist.');
      if (r) { this.rsShowWait = false; this.rsWaitForm = {name: '', phone: '', party_size: 2, time: '', notify_by: ''}; this.rsLoadDay(); }
    },
    async rsWaitStatus(w, status) {
      const r = await this.rsCall('post', `waitlist/${w.id}/`, {status}, 'Waitlist updated.');
      if (r) this.rsLoadDay();
    },
    async rsSeatWaiting(w, tables) {
      const r = await this.rsCall('post', 'walk-ins/', {party_size: w.party_size, name: w.name, waitlist_entry: w.id, tables}, 'Seated from the waitlist.');
      if (r) { this.rsLoadDay(); this.rsLoadFloor(); }
    },
    // ── floor and tables ──
    async rsTableStatus(t, status) {
      let r = await this.rsCall('post', `tables/${t.id}/status/`, {status});
      if (r === null && this.rsMsg && status === 'OUT_OF_SERVICE' && confirm(this.rsMsg + '\n\nTake it out of service anyway?')) {
        r = await this.rsCall('post', `tables/${t.id}/status/`, {status, force: true});
      }
      if (r) { this.rsOk(`Table ${t.number}: ${r.status_label}.`); this.rsLoadFloor(); }
    },
    async rsAddArea() { if (await this.rsCall('post', 'areas/', this.rsArea, 'Area added.')) { this.rsArea = {name: ''}; this.rsLoadFloor(); } },
    async rsAddTable() {
      const b = {...this.rsTable, area: Number(this.rsTable.area), min_seats: Number(this.rsTable.min_seats), max_seats: Number(this.rsTable.max_seats)};
      if (await this.rsCall('post', 'tables/', b, 'Table added.')) { this.rsTable = {...this.rsTable, number: ''}; this.rsLoadFloor(); }
    },
    async rsDeleteTable(t) { if (confirm(`Remove table ${t.number}?`) && (await this.rsCall('delete', `tables/${t.id}/`, null, 'Table removed.')) !== null) this.rsLoadFloor(); },
    async rsAddCombo() {
      const b = {...this.rsCombo, tables: this.rsCombo.tables.map(Number), min_seats: Number(this.rsCombo.min_seats), max_seats: Number(this.rsCombo.max_seats)};
      if (await this.rsCall('post', 'combinations/', b, 'Combination added.')) { this.rsCombo = {name: '', tables: [], min_seats: 1, max_seats: 6}; this.rsLoadFloor(); }
    },
    async rsDeleteCombo(c) { if (confirm(`Remove ${c.name}?`) && (await this.rsCall('delete', `combinations/${c.id}/`, null, 'Removed.')) !== null) this.rsLoadFloor(); },
    // ── settings ──
    async rsLoadSettings() {
      try { this.rsSettings = (await axios.get(this.rsUrl('settings/'))).data; this.rsSetForm = {...this.rsSettings.settings}; }
      catch (err) { this.rsFail(err, 'Could not load settings.'); }
    },
    async rsSaveSettings() {
      const changed = {};
      for (const [k, v] of Object.entries(this.rsSetForm)) if (k !== 'updated_at' && JSON.stringify(v) !== JSON.stringify(this.rsSettings.settings[k])) changed[k] = v;
      for (const k of ['default_duration_minutes', 'buffer_minutes', 'slot_interval_minutes', 'min_advance_minutes', 'max_advance_days', 'max_party_size', 'cancellation_cutoff_minutes', 'late_arrival_grace_minutes', 'kitchen_delay_minutes']) if (k in changed) changed[k] = Number(changed[k]);
      if (!Object.keys(changed).length) { this.rsOk('Nothing changed.'); return; }
      const r = await this.rsCall('patch', 'settings/', changed, 'Settings saved.');
      if (r) { this.rsSettings = r; this.rsSetForm = {...r.settings}; this.rsMe = null; this.rsEnter(); }
    },
    async rsAddPeriod() {
      const b = {...this.rsPeriod, max_covers: this.rsPeriod.max_covers ? Number(this.rsPeriod.max_covers) : null};
      if (await this.rsCall('post', 'periods/', b, 'Service period added.')) this.rsLoadSettings();
    },
    async rsTogglePeriod(p) { if (await this.rsCall('patch', `periods/${p.id}/`, {active: !p.active}, 'Updated.')) this.rsLoadSettings(); },
    async rsDeletePeriod(p) { if (confirm(`Delete ${p.name}?`) && (await this.rsCall('delete', `periods/${p.id}/`, null, 'Deleted.')) !== null) this.rsLoadSettings(); },
    async rsAddClosure() {
      const b = {...this.rsClosure};
      if (b.closed) { delete b.open_time; delete b.close_time; }
      if (await this.rsCall('post', 'closures/', b, 'Saved.')) { this.rsClosure = {date: '', closed: true, open_time: '', close_time: '', note: ''}; this.rsLoadSettings(); }
    },
    async rsDeleteClosure(c) { if ((await this.rsCall('delete', `closures/${c.id}/`, null, 'Removed.')) !== null) this.rsLoadSettings(); },
    // ── menu ──
    async rsLoadMenu() {
      try { this.rsMenu = (await axios.get(this.rsUrl('menus/'))).data; }
      catch (err) { this.rsFail(err, 'Could not load the menu.'); }
    },
    async rsAddMenu() { if (await this.rsCall('post', 'menus/', this.rsNewMenu, 'Menu added.')) { this.rsNewMenu = {name: ''}; this.rsLoadMenu(); } },
    async rsMenuToggle(m, field) { if (await this.rsCall('patch', `menus/${m.id}/`, {[field]: !m[field]}, 'Updated.')) this.rsLoadMenu(); },
    async rsImport(m) {
      const r = await this.rsCall('post', `menus/${m.id}/import-catalogue/`, {});
      if (r) { this.rsOk(`Imported ${r.created} item(s); ${r.skipped} skipped. Check allergens on each imported dish - they are marked "not stated".`); this.rsLoadMenu(); }
    },
    async rsAddCat() { if (await this.rsCall('post', 'categories/', {...this.rsNewCat, menu: Number(this.rsNewCat.menu)}, 'Section added.')) { this.rsNewCat = {menu: this.rsNewCat.menu, name: ''}; this.rsLoadMenu(); } },
    async rsAddItem() {
      const r = await this.rsCall('post', 'items/', {...this.rsNewItem, category: Number(this.rsNewItem.category)}, 'Dish added.');
      if (r) { this.rsNewItem = {category: this.rsNewItem.category, name: '', price: '', description: ''}; this.rsLoadMenu(); this.rsEditItem(r); }
    },
    rsEditItem(i) {
      this.rsItem = i;
      this.rsItemForm = {name: i.name, description: i.description, price: i.price, dietary: [...(i.dietary || [])],
        allergens: [...(i.allergen_list || [])], allergens_known: i.allergens_known, allergen_note: i.allergen_note || '',
        status: i.status, visible: i.visible, preparation_note: i.preparation_note || '', station: i.station || ''};
    },
    async rsSaveItem() {
      const f = {...this.rsItemForm, station: this.rsItemForm.station ? Number(this.rsItemForm.station) : null};
      if (!f.allergens_known) { delete f.allergens; }
      const body = this.rsCan('menu') ? f : {status: f.status};
      const r = await this.rsCall('patch', `items/${this.rsItem.id}/`, body, 'Dish saved.');
      if (r) { this.rsEditItem(r); this.rsLoadMenu(); }
    },
    async rsQuickAvail(i, status, minutes) {
      const body = minutes ? {paused_until: new Date(Date.now() + minutes * 60000).toISOString()} : {status, paused_until: null};
      if (await this.rsCall('patch', `items/${i.id}/`, body, 'Availability updated.')) this.rsLoadMenu();
    },
    async rsDeleteItem(i) { if (confirm(`Delete ${i.name}?`) && (await this.rsCall('delete', `items/${i.id}/`, null, 'Deleted.')) !== null) { this.rsItem = null; this.rsLoadMenu(); } },
    async rsAddMod() {
      const r = await this.rsCall('post', `items/${this.rsItem.id}/modifiers/`, {...this.rsMod, min_select: Number(this.rsMod.min_select), max_select: Number(this.rsMod.max_select)}, 'Options added.');
      if (r) { this.rsEditItem(r); this.rsMod = {name: '', min_select: 0, max_select: 1, options: [{name: '', price_delta: '0'}]}; this.rsLoadMenu(); }
    },
    async rsDeleteMod(g) { const r = await this.rsCall('delete', `modifiers/${g.id}/`, null, 'Removed.'); if (r) { this.rsEditItem(r); this.rsLoadMenu(); } },
    async rsUploadImage(ev) {
      const file = ev.target.files[0]; if (!file) return;
      const fd = new FormData(); fd.append('image', file);
      try { await axios.post(this.rsUrl(`items/${this.rsItem.id}/images/`), fd); this.rsOk('Image added.'); await this.rsLoadMenu(); const i = this.rsMenuItems.find(x => x.id === this.rsItem.id); if (i) this.rsEditItem(i); }
      catch (err) { this.rsFail(err, 'Could not add the image.'); }
      ev.target.value = '';
    },
    // ── reports ──
    async rsLoadReport() {
      const params = {};
      if (this.rsRepFrom) params.from = this.rsRepFrom;
      if (this.rsRepTo) params.to = this.rsRepTo;
      try { this.rsReport = (await axios.get(this.rsUrl('reports/'), {params})).data; }
      catch (err) { this.rsFail(err, 'Could not load the reports.'); }
    },
    // ── orders ──
    async orEnter(tab) {
      this.rsMsg = '';
      if (!this.rsMe) { try { this.rsMe = (await axios.get(this.rsUrl('me/'))).data; } catch (err) { this.rsFail(err, 'Could not load orders.'); return; } }
      if (tab) this.orTab = tab;
      if (this.orTab === 'kitchen') this.orStartKitchen(); else { this.orStopKitchen(); this.orLoad(); }
    },
    async orLoad() {
      try { this.orList = (await axios.get(this.rsUrl('orders/'), {params: this.orFilter ? {status: this.orFilter} : {}})).data; }
      catch (err) { this.rsFail(err, 'Could not load orders.'); }
      if (!this.rsMenu) this.rsLoadMenu();
      if (this.rsCan('service') && !this.rsSessions.length) { try { this.rsSessions = (await axios.get(this.rsUrl('sessions/'))).data.results; } catch (e) { /* optional */ } }
    },
    async orOpenOrder(o) {
      try { this.orOpen = (await axios.get(this.rsUrl(`orders/${o.id}/`))).data; this.orPay = {method: 'CASH', amount: '', reference: '', note: ''}; }
      catch (err) { this.rsFail(err, 'Could not open the order.'); }
    },
    orStartNew() { this.orNew = {order_type: (this.rsMe.order_types || ['DINE_IN'])[0], session: '', name: '', phone: '', notes: '', lines: []}; this.orQuote = null; this.orOpen = null; },
    orAddLine(item) {
      const choices = {};
      (item.modifier_groups || []).forEach(g => { choices[g.id] = g.min_select === 1 && g.max_select === 1 && g.options[0] ? [g.options[0].id] : []; });
      this.orNew.lines.push({item: item.id, name: item.name, quantity: 1, groups: item.modifier_groups || [], choices, note: ''});
      this.orRequote();
    },
    orLinePayload() {
      return this.orNew.lines.map(l => ({item: l.item, quantity: Number(l.quantity), note: l.note, options: Object.values(l.choices).flat().map(Number)}));
    },
    orToggleOption(line, group, optionId) {
      const cur = line.choices[group.id] || [];
      if (group.max_select === 1) line.choices[group.id] = cur.includes(optionId) && group.min_select === 0 ? [] : [optionId];
      else line.choices[group.id] = cur.includes(optionId) ? cur.filter(x => x !== optionId) : [...cur, optionId];
      this.orRequote();
    },
    async orRequote() {
      if (!this.orNew || !this.orNew.lines.length) { this.orQuote = null; return; }
      try { this.orQuote = (await axios.post(this.rsUrl('orders/quote/'), {order_type: this.orNew.order_type, lines: this.orLinePayload()})).data; this.rsMsg = ''; }
      catch (err) { this.orQuote = null; this.rsFail(err, 'Could not price the order.'); }
    },
    async orSubmit() {
      const b = {order_type: this.orNew.order_type, name: this.orNew.name, phone: this.orNew.phone, notes: this.orNew.notes,
        lines: this.orLinePayload(), idempotency_key: 'w-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8)};
      if (this.orNew.session) b.session = Number(this.orNew.session);
      const r = await this.rsCall('post', 'orders/', b, 'Order sent.');
      if (r) { this.orNew = null; this.orQuote = null; this.orOpen = r; this.orLoad(); }
    },
    async orStatus(status) {
      if (status === 'CANCELLED' && !confirm(`Cancel order ${this.orOpen.number}?`)) return;
      const r = await this.rsCall('post', `orders/${this.orOpen.id}/status/`, {status}, 'Order updated.');
      if (r) { this.orOpen = r; this.orLoad(); }
    },
    async orRecord(kind) {
      const body = {...this.orPay, kind};
      if (kind === 'REFUND' && !confirm('Record money given back to the customer? This only records it; no money moves through LeadGenius.')) return;
      const r = await this.rsCall('post', `orders/${this.orOpen.id}/payments/`, body, kind === 'REFUND' ? 'Refund recorded.' : 'Payment recorded.');
      if (r) { this.orOpen = r; this.orPay = {method: 'CASH', amount: '', reference: '', note: ''}; this.orLoad(); }
    },
    // ── kitchen (polling; the server says when nothing changed) ──
    orStartKitchen() { this.orStopKitchen(); this.orVersion = ''; this.orPoll(); this.orTimer = setInterval(() => this.orPoll(), 5000); },
    orStopKitchen() { if (this.orTimer) { clearInterval(this.orTimer); this.orTimer = null; } },
    async orPoll() {
      if (this.page !== 'orders' || this.orTab !== 'kitchen' || document.hidden) return;
      const params = {};
      if (this.orStation) params.station = this.orStation;
      if (this.orVersion) params.version = this.orVersion;
      try {
        const d = (await axios.get(this.rsUrl('kitchen/'), {params})).data;
        if (!d.unchanged) { this.orKitchen = d; this.orVersion = d.version; }
      } catch (err) { this.rsFail(err, 'Could not load the kitchen board.'); this.orStopKitchen(); }
    },
    async orLine(line, status) {
      const r = await this.rsCall('post', `kitchen/lines/${line.id}/`, {status});
      if (r) { this.orVersion = ''; this.orPoll(); }
    },
  },
};
