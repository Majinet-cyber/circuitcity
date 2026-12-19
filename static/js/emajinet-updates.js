/* Emajinet release updates: one checker, one notice, one work guard per page.
 *
 * Reads the release this page was rendered with from <script id="em-release">,
 * asks /api/version/ what the server runs now, and offers "Refresh to update"
 * only when a different build is confirmed AND no work is open on this page.
 *
 * Never reloads by itself, never replays a POST (the update is one GET
 * navigation to the same address), never clears storage, caches or the session.
 * Public pages don't load this file.
 */
(function () {
  'use strict';
  if (window.EmajinetUpdates && window.EmajinetUpdates._ready) return; // one instance per page

  var cfgEl = document.getElementById('em-release');
  if (!cfgEl) return;
  var CFG;
  try { CFG = JSON.parse(cfgEl.textContent || '{}'); } catch (e) { return; }
  if (!CFG.version || !CFG.build) return;

  var ENDPOINT = CFG.endpoint || '/api/version/';
  var INTERVAL = 5 * 60 * 1000;      // routine check while visible
  var CONFIRM_AFTER = 20 * 1000;     // a new build must be seen twice, this far apart
  var MIN_GAP = 30 * 1000;           // debounce focus/online bursts
  var MAX_BACKOFF = 30 * 60 * 1000;
  var KEY_DISMISS = 'em-upd-dismissed';
  var KEY_ATTEMPT = 'em-upd-attempt';

  function ss(k, v) {
    try {
      if (v === undefined) return sessionStorage.getItem(k);
      if (v === null) sessionStorage.removeItem(k); else sessionStorage.setItem(k, v);
    } catch (e) { return null; }
  }
  function now() { return Date.now(); }
  function newer(a, b) {                                   // is version a higher than b?
    var x = String(a || '').split('.').map(Number), y = String(b || '').split('.').map(Number);
    for (var i = 0; i < 3; i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); }
    return false;
  }

  /* ── Work guard ─────────────────────────────────────────────────────────
     Busy while: a page-registered watcher says so (sale baskets), a hold is
     open, a non-GET request is in flight (saves, payments, uploads), a camera
     scanner is live, a visible form field differs from what was loaded, a file
     is chosen, or a dialog / modal is open. */
  var W = window.EmajinetWork = window.EmajinetWork || {};
  W._watch = W._watch || {};
  W._holds = W._holds || {};
  W.watch = function (key, fn) { if (typeof fn === 'function') W._watch[key] = fn; };
  W.hold = function (key) { W._holds[key || 'work'] = true; };
  W.release = function (key) { delete W._holds[key || 'work']; resumeIfSafe(); };

  var inflight = 0;
  var liveTracks = [];
  var touched = [];

  (function trackRequests() {
    if (window.fetch && !window.fetch._emGuard) {
      var orig = window.fetch;
      var wrapped = function (input, init) {
        var method = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
        if (method === 'GET' || method === 'HEAD') return orig.apply(this, arguments);
        inflight++;
        var done = function () { inflight = Math.max(0, inflight - 1); setTimeout(resumeIfSafe, 0); };
        return orig.apply(this, arguments).then(function (r) { done(); return r; }, function (e) { done(); throw e; });
      };
      wrapped._emGuard = true;
      window.fetch = wrapped;
    }
    var XO = window.XMLHttpRequest && XMLHttpRequest.prototype;
    if (XO && !XO._emGuard) {
      var open = XO.open, send = XO.send;
      XO.open = function (method) { this._emMethod = String(method || 'GET').toUpperCase(); return open.apply(this, arguments); };
      XO.send = function () {
        if (this._emMethod && this._emMethod !== 'GET' && this._emMethod !== 'HEAD') {
          inflight++;
          this.addEventListener('loadend', function () { inflight = Math.max(0, inflight - 1); setTimeout(resumeIfSafe, 0); });
        }
        return send.apply(this, arguments);
      };
      XO._emGuard = true;
    }
    var md = navigator.mediaDevices;
    if (md && md.getUserMedia && !md.getUserMedia._emGuard) {
      var gum = md.getUserMedia.bind(md);
      var g = function () {
        return gum.apply(null, arguments).then(function (stream) {
          stream.getTracks().forEach(function (t) { liveTracks.push(t); });
          return stream;
        });
      };
      g._emGuard = true;
      md.getUserMedia = g;
    }
  }());

  function isField(el) {
    if (!el || !el.tagName) return false;
    var tag = el.tagName;
    if (tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT') return false;
    var type = (el.type || '').toLowerCase();
    if (['search', 'hidden', 'submit', 'button', 'reset', 'image'].indexOf(type) >= 0) return false;
    if (el.closest('[data-em-guard="off"], #emUpdate')) return false;
    var form = el.form;
    if (form && (form.getAttribute('method') || 'get').toLowerCase() === 'get') return false; // filters, search
    // Outside a form, only named fields count: unnamed boxes are searches and pickers (pages with
    // script-managed work register a watcher instead, e.g. sale baskets and Add product).
    if (!form && (!el.name || el.name === 'q' || el.getAttribute('role') === 'searchbox')) return false;
    return true;
  }
  function onEdit(e) { var el = e.target; if (isField(el) && touched.indexOf(el) < 0) touched.push(el); }
  document.addEventListener('input', onEdit, true);
  document.addEventListener('change', onEdit, true);

  function changed(el) {
    if (!el.isConnected || el.disabled || el.offsetParent === null) return false; // hidden panels don't count
    var type = (el.type || '').toLowerCase();
    if (type === 'checkbox' || type === 'radio') return el.checked !== el.defaultChecked;
    if (type === 'file') return !!(el.files && el.files.length);
    if (el.tagName === 'SELECT') {
      for (var i = 0; i < el.options.length; i++) if (el.options[i].selected !== el.options[i].defaultSelected) return true;
      return false;
    }
    return el.value !== el.defaultValue;
  }

  W.reasons = function () {
    var out = [];
    Object.keys(W._watch).forEach(function (k) {
      try { if (W._watch[k]()) out.push(k); } catch (e) { /* a broken watcher must not block updates forever */ }
    });
    Object.keys(W._holds).forEach(function (k) { out.push(k); });
    if (inflight > 0) out.push('saving');
    liveTracks = liveTracks.filter(function (t) { return t.readyState === 'live'; });
    if (liveTracks.length) out.push('scanning');
    touched = touched.filter(function (el) { return el.isConnected; });
    if (touched.some(changed)) out.push('unsaved-changes');
    var files = document.querySelectorAll('input[type="file"]');
    for (var i = 0; i < files.length; i++) if (files[i].files && files[i].files.length && !files[i].closest('form[method="get"]')) { out.push('upload'); break; }
    var dialogs = document.querySelectorAll('dialog[open], .modal.show, [aria-modal="true"]');
    for (var j = 0; j < dialogs.length; j++) {
      var d = dialogs[j];
      if (d.closest('#emUpdate')) continue;
      if (d.offsetParent !== null || d.tagName === 'DIALOG' || d.classList.contains('show')) { out.push('dialog'); break; }
    }
    return out;
  };
  W.isBusy = function () { return W.reasons().length > 0; };

  /* ── Notice ──────────────────────────────────────────────────────────── */
  var el, msg, sub, btnUpdate, btnLater, btnNews, news, target = null, candidate = null, pendingOffer = null;
  var lastCheck = 0, failures = 0, timer = null, confirmTimer = null, safeTimer = null;

  function build() {
    if (el) return el;
    el = document.createElement('section');
    el.id = 'emUpdate';
    el.className = 'em-upd';
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.setAttribute('aria-label', 'Emajinet update');
    el.hidden = true;
    el.innerHTML =
      '<div class="em-upd-text"><strong class="em-upd-title"></strong><span class="em-upd-sub"></span></div>' +
      '<div class="em-upd-news" hidden></div>' +
      '<div class="em-upd-actions">' +
      '<button type="button" class="em-upd-primary" data-em="update">Refresh to update</button>' +
      '<button type="button" class="em-upd-quiet" data-em="later">Later</button>' +
      '<button type="button" class="em-upd-quiet" data-em="news" aria-expanded="false">What’s new</button>' +
      '</div>';
    document.body.appendChild(el);
    msg = el.querySelector('.em-upd-title');
    sub = el.querySelector('.em-upd-sub');
    news = el.querySelector('.em-upd-news');
    btnUpdate = el.querySelector('[data-em="update"]');
    btnLater = el.querySelector('[data-em="later"]');
    btnNews = el.querySelector('[data-em="news"]');
    btnUpdate.addEventListener('click', update);
    btnLater.addEventListener('click', later);
    btnNews.addEventListener('click', toggleNews);
    el.addEventListener('keydown', function (e) { if (e.key === 'Escape') later(); });
    return el;
  }

  function fmtDate(iso) {
    if (!iso) return '';
    var d = new Date(iso + 'T00:00:00');
    if (isNaN(d)) return iso;
    try { return d.toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' }); } catch (e) { return iso; }
  }

  function renderNews(t) {
    var notes = (CFG.staff && t && t.notes) || [];
    btnNews.hidden = !notes.length;
    news.hidden = true;
    btnNews.setAttribute('aria-expanded', 'false');
    news.innerHTML = '';
    if (!notes.length) return;
    if (t.release_date) {
      var p = document.createElement('p');
      p.className = 'em-upd-date';
      p.textContent = 'Released ' + fmtDate(t.release_date);
      news.appendChild(p);
    }
    var ul = document.createElement('ul');
    notes.slice(0, 3).forEach(function (n) { var li = document.createElement('li'); li.textContent = n; ul.appendChild(li); });
    news.appendChild(ul);
  }

  function toggleNews() {
    var open = news.hidden;
    news.hidden = !open;
    btnNews.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  function show(t, opts) {
    opts = opts || {};
    build();
    el.classList.remove('em-upd--toast');
    // Merchants see one plain sentence; version numbers and notes are for staff (owner brief 2026-12-18).
    var numbered = CFG.staff && newer(t.version, CFG.version);   // same or lower (rollback): no number
    msg.textContent = numbered ? 'Emajinet v' + t.version + ' is ready' : 'A new version of Emajinet is available.';
    sub.textContent = opts.sub || 'Refresh to update.';
    btnUpdate.textContent = opts.retry ? 'Try again' : 'Refresh to update';
    btnUpdate.hidden = false; btnLater.hidden = false;
    renderNews(t);
    el.hidden = false;
    place();
  }

  function toast(text) {
    build();
    msg.textContent = text;
    sub.textContent = '';
    news.hidden = true;
    btnUpdate.hidden = true; btnLater.hidden = true; btnNews.hidden = true;
    el.classList.add('em-upd--toast');
    el.hidden = false;
    place();
    setTimeout(function () { if (el.classList.contains('em-upd--toast')) { el.hidden = true; el.classList.remove('em-upd--toast'); } }, 5000);
  }

  function hide() { if (el) el.hidden = true; }

  function place() {
    // Sit above the mobile dock and install banner; never over the keyboard.
    if (!el) return;
    var extra = 0;
    var install = document.querySelector('#pwaInstallBanner, .pwa-install-banner, #pwa-install-banner');
    if (install && install.offsetParent !== null) extra = install.getBoundingClientRect().height + 8;
    el.style.setProperty('--em-upd-extra', extra + 'px');
  }

  function setAccountItem(on) {
    var items = document.querySelectorAll('[data-em-update-item]');
    for (var i = 0; i < items.length; i++) items[i].hidden = !on;
  }

  function offer(t) {
    target = t;
    setAccountItem(true);
    if (ss(KEY_DISMISS) === t.build) return;          // "Later" for this build, this session
    if (W.isBusy()) { pendingOffer = t; armSafeTimer(); return; }
    pendingOffer = null;
    show(t);
  }

  function armSafeTimer() {
    if (safeTimer) return;
    safeTimer = setInterval(resumeIfSafe, 15000);
  }
  function resumeIfSafe() {
    if (!pendingOffer || W.isBusy()) return;
    clearInterval(safeTimer); safeTimer = null;
    var t = pendingOffer; pendingOffer = null;
    if (ss(KEY_DISMISS) !== t.build) show(t);
  }

  function later() {
    if (target) ss(KEY_DISMISS, target.build);
    hide();
  }

  function update() {
    if (!target) return;
    if (W.isBusy()) {                                     // re-check at the moment of the click
      show(target, { sub: 'Finish or save your work to update.' });
      pendingOffer = target; armSafeTimer();
      return;
    }
    var prev = {};
    try { prev = JSON.parse(ss(KEY_ATTEMPT) || '{}'); } catch (e) { prev = {}; }
    var n = prev.build === target.build && now() - (prev.at || 0) < 5 * 60 * 1000 ? (prev.n || 0) + 1 : 1;
    if (n > 3) { show(target, { sub: 'The update didn’t load. Check your connection and try again later.', retry: true }); return; }
    ss(KEY_ATTEMPT, JSON.stringify({ build: target.build, version: target.version, from: CFG.build, fromVersion: CFG.version, at: now(), n: n }));
    btnUpdate.disabled = true;
    btnUpdate.textContent = 'Updating…';
    // One fresh GET to the same address: a navigation, never a reload, so a form POST is never replayed.
    var url = CFG.safe_url || (location.pathname + location.search + location.hash);
    location.assign(url);
  }

  function afterLoad() {
    var a;
    try { a = JSON.parse(ss(KEY_ATTEMPT) || 'null'); } catch (e) { a = null; }
    if (!a) return;
    if (a.build === CFG.build) {
      ss(KEY_ATTEMPT, null);
      ss(KEY_DISMISS, null);
      toast(a.fromVersion && newer(CFG.version, a.fromVersion) ? 'Updated to Emajinet v' + CFG.version : 'Emajinet updated');
      return;
    }
    if (now() - (a.at || 0) > 10 * 60 * 1000) { ss(KEY_ATTEMPT, null); return; }
    target = { version: a.version, build: a.build, notes: [] };
    show(target, { sub: 'The update didn’t finish loading.', retry: true });
  }

  /* ── Checking ────────────────────────────────────────────────────────── */
  function fetchVersion() {
    var ctrl = window.AbortController ? new AbortController() : null;
    var t = setTimeout(function () { if (ctrl) ctrl.abort(); }, 8000);
    return fetch(ENDPOINT, { cache: 'no-store', credentials: 'same-origin', headers: { 'Accept': 'application/json' }, signal: ctrl ? ctrl.signal : undefined })
      .then(function (r) { clearTimeout(t); if (!r.ok) throw new Error('http ' + r.status); return r.json(); })
      .then(function (d) {
        if (!d || !d.build || !d.version) throw new Error('bad payload');
        return { version: String(d.version), build: String(d.build), notes: d.notes || [], release_date: d.release_date || '' };
      });
  }

  function evaluate(d, manual) {
    if (d.build === CFG.build) {                          // same code: quiet (restarts, failed deploys, rollback to us)
      candidate = null;
      if (target && !pendingOffer) { target = null; setAccountItem(false); if (el && !el.classList.contains('em-upd--toast')) hide(); }
      pendingOffer = null;
      return 'current';
    }
    if (target && target.build === d.build) { return 'available'; }
    if (candidate && candidate.build === d.build && (manual || now() - candidate.at >= CONFIRM_AFTER)) {
      candidate = null;
      offer(d);
      return 'available';
    }
    candidate = { build: d.build, at: now() };           // rolling deploy: wait for a consistent answer
    clearTimeout(confirmTimer);
    confirmTimer = setTimeout(function () { check(true); }, manual ? 2500 : CONFIRM_AFTER + 1000);
    return 'checking';
  }

  function check(force, manual) {
    if (!force && now() - lastCheck < MIN_GAP) return Promise.resolve('skipped');
    if (document.hidden && !manual) return Promise.resolve('skipped');
    if (navigator.onLine === false) return Promise.resolve('offline');
    lastCheck = now();
    return fetchVersion().then(function (d) {
      failures = 0;
      return evaluate(d, manual);
    }, function () {
      failures++;
      return navigator.onLine === false ? 'offline' : 'error';
    }).then(function (res) { schedule(); return res; });
  }

  function schedule() {
    clearTimeout(timer);
    var wait = failures ? Math.min(INTERVAL * Math.pow(2, failures - 1), MAX_BACKOFF) : INTERVAL;
    timer = setTimeout(function () { check(true); }, wait);
  }

  // Manual check from About Emajinet: resolves to current | available | busy | offline | error.
  function checkNow() {
    if (navigator.onLine === false) return Promise.resolve({ state: 'offline' });
    return check(true, true).then(function (res) {
      if (res === 'checking') {
        return new Promise(function (resolve) { setTimeout(resolve, 2600); }).then(function () { return check(true, true); });
      }
      return res;
    }).then(function (res) {
      if (res === 'available' && target) {
        if (W.isBusy()) return { state: 'busy', target: target };
        ss(KEY_DISMISS, null);
        show(target);
        return { state: 'available', target: target };
      }
      return { state: res === 'checking' ? 'error' : res, target: target };
    });
  }

  window.EmajinetUpdates = {
    _ready: true,
    loaded: { version: CFG.version, build: CFG.build },
    checkNow: checkNow,
    isNewer: function (v) { return !!v && newer(v, CFG.version); },
    show: function () { if (target) { ss(KEY_DISMISS, null); offer(target); } },
    state: function () { return { target: target, pending: !!pendingOffer, busy: W.reasons() }; }
  };

  document.addEventListener('click', function (e) {
    var item = e.target.closest && e.target.closest('[data-em-update-item]');
    if (item && target) { e.preventDefault(); window.EmajinetUpdates.show(); }
  });
  document.addEventListener('visibilitychange', function () { if (!document.hidden) check(false); });
  window.addEventListener('online', function () { check(true); });
  window.addEventListener('focus', function () { check(false); resumeIfSafe(); });
  window.addEventListener('resize', place);

  function start() {
    afterLoad();
    setTimeout(function () { check(true); }, 4000);       // on launch
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
}());
