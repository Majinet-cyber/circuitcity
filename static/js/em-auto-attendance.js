/* Automatic attendance: on any screen, while Emajinet is open and location is allowed, report the
   phone's position so the server can check the person in at the shop, and record leaving / coming
   back. The server decides; this file only reports. No reading = no change (never "absent"). */
(function () {
  if (window.__emAuto) return; window.__emAuto = true;
  var URL = '/inventory/time/auto/', CFG_KEY = 'emAutoCfg', TTL = 10 * 60 * 1000;
  var cfg = null, watchId = null, lastSent = 0, nextS = 60, lastFixAt = 0, chip = null, pending = null;

  function csrf() { var m = document.cookie.match(/(?:^|;\s*)(?:cc_csrftoken|csrftoken)=([^;]+)/); return m ? decodeURIComponent(m[1]) : ''; }
  function uid() { return (crypto.randomUUID ? crypto.randomUUID() : Date.now() + '-' + Math.random().toString(16).slice(2)); }
  function emit(name, detail) { try { window.dispatchEvent(new CustomEvent(name, {detail: detail})); } catch (e) {} }

  function showChip(text) {
    if (!text) { if (chip) chip.remove(); chip = null; return; }
    if (!chip) {
      chip = document.createElement('a'); chip.href = '/inventory/time/logs/';
      chip.style.cssText = 'position:fixed;left:12px;bottom:84px;z-index:1050;background:#fffbeb;color:#92400e;border:1px solid #fde68a;border-radius:999px;padding:6px 12px;font:600 12px system-ui;text-decoration:none;box-shadow:0 4px 12px rgba(0,0,0,.08)';
      document.body.appendChild(chip);
    }
    chip.textContent = text;
  }

  async function send(pos) {
    var c = pos.coords; lastFixAt = Date.now(); showChip('');
    if (Date.now() - lastSent < nextS * 1000 - 500) return;
    lastSent = Date.now();
    var body = {latitude: c.latitude, longitude: c.longitude, accuracy_m: Math.round(c.accuracy),
                captured_at: pos.timestamp || Date.now(), sample_id: uid()};
    try {
      var r = await fetch(URL, {method: 'POST', credentials: 'same-origin',
        headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf()}, body: JSON.stringify(body)});
      var d = await r.json();
      nextS = Math.max(5, Math.min(600, +d.next_s || 60));
      if (d.reason === 'not_set_up') { stop(); return; }
      emit('em:attendance', d);
      if (d.changed) {
        if (cfg) cfg.is_checked_in = true;
        sessionStorage.removeItem(CFG_KEY);
        var msg = {ARRIVAL: 'Checked in at ' + d.store + ' · ' + d.at, AWAY: 'You left ' + d.store + ' · ' + d.at,
                   RETURN: 'Welcome back · ' + d.at}[d.changed];
        if (msg && window.emToast) window.emToast(msg); else if (msg) { showChip(msg); setTimeout(function () { showChip(''); }, 6000); }
      }
      if (nextS < 60) { clearTimeout(pending); pending = setTimeout(poke, nextS * 1000); }
    } catch (e) { nextS = 30; }
  }
  function poke() { // ask for a fresh reading for the confirming second one
    navigator.geolocation.getCurrentPosition(send, function () {}, {enableHighAccuracy: true, maximumAge: 0, timeout: 15000});
  }
  function start() {
    if (watchId != null || !navigator.geolocation) return;
    watchId = navigator.geolocation.watchPosition(send, function (err) {
      if (err && err.code === 1) { stop(); emit('em:attendance', {reason: 'denied'}); }
    }, {enableHighAccuracy: true, maximumAge: 10000, timeout: 30000});
  }
  function stop() { if (watchId != null) navigator.geolocation.clearWatch(watchId); watchId = null; }

  // While clocked in: no reading for 90 s says "Location unavailable" (it does not count against anyone).
  setInterval(function () {
    if (!cfg || !cfg.is_checked_in || document.hidden || watchId == null) return;
    if (lastFixAt && Date.now() - lastFixAt > 90000) showChip('Location unavailable');
    if (Date.now() - lastSent > 60000) poke();   // standing still: some phones stop sending readings
  }, 15000);

  async function config() {
    try { var c = JSON.parse(sessionStorage.getItem(CFG_KEY) || 'null'); if (c && Date.now() - c.t < TTL) return c; } catch (e) {}
    var r = await fetch(URL, {credentials: 'same-origin', headers: {'Accept': 'application/json'}});
    var d = await r.json(); d.t = Date.now(); sessionStorage.setItem(CFG_KEY, JSON.stringify(d)); return d;
  }
  async function boot(askIfNeeded) {
    try { cfg = await config(); } catch (e) { return; }
    if (!cfg.watch) return;
    var state = 'prompt';
    try { state = (await navigator.permissions.query({name: 'geolocation'})).state; } catch (e) {}
    emit('em:attendance', {reason: 'permission_' + state});
    if (state === 'granted' || askIfNeeded) start();   // never pop a location prompt on a random screen
  }
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) stop(); else { lastSent = 0; nextS = 0; boot(false); }
  });
  window.emAutoAttendance = {enable: function () { sessionStorage.removeItem(CFG_KEY); nextS = 0; boot(true); }};
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { boot(false); });
  else boot(false);
})();
