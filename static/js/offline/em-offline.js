/* Emajinet offline engine (shared by every vertical).
 *
 * - IndexedDB "emajinet-offline": versioned stores; upgrades never delete queued records.
 * - A record is "saved" only after its IndexedDB transaction completes.
 * - Operations are removed from the queue only after the server acknowledges them
 *   (applied, duplicate, or kept server-side as a conflict/rejection for review).
 * - Reachability is checked against the server (/api/offline/ping/), never navigator.onLine alone.
 * - Sync runs on load, when the tab becomes visible, when the connection returns, on a timer
 *   while work is pending, on demand, and via Background Sync where the browser supports it.
 * - Records are scoped to business + user. Another account's records stay on the device
 *   untouched and sync when that account is active again.
 * Config comes from window.EM_OFFLINE (rendered by {% offline_config %}).
 */
(function () {
  "use strict";
  var CFG = window.EM_OFFLINE;
  if (!CFG || !CFG.enabled || !window.indexedDB) return;

  var DB_NAME = "emajinet-offline", DB_VERSION = 1;
  var SCOPE = "b" + CFG.business_id + ":u" + CFG.user_id;
  var HELD_KEY = "em-offline-held:" + SCOPE;
  var state = { reachable: null, syncing: false, pending: 0, failed: 0, other: 0, attention: CFG.conflicts || 0,
                lastSync: null, signin: false, error: "" };
  var listeners = [];

  // ------------------------------------------------------------------ storage
  var dbp = null;
  function db() {
    if (dbp) return dbp;
    dbp = new Promise(function (resolve, reject) {
      var req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = function (e) {
        var d = req.result, old = e.oldVersion || 0;
        // Additive migrations only. Add `if (old < 2) {...}` blocks for new versions.
        if (old < 1) {
          var q = d.createObjectStore("queue", { keyPath: "id" });
          q.createIndex("scope", "scope", { unique: false });
          d.createObjectStore("meta", { keyPath: "key" });
        }
      };
      req.onsuccess = function () {
        var d = req.result;
        d.onversionchange = function () { d.close(); dbp = null; }; // let a newer tab upgrade safely
        resolve(d);
      };
      req.onerror = function () { reject(req.error); };
      req.onblocked = function () { reject(new Error("Close other Emajinet tabs to finish updating.")); };
    });
    return dbp;
  }
  function tx(store, mode, fn) {
    return db().then(function (d) {
      return new Promise(function (resolve, reject) {
        var t = d.transaction(store, mode), out;
        t.oncomplete = function () { resolve(out); };
        t.onabort = t.onerror = function () { reject(t.error || new Error("Storage error")); };
        out = fn(t.objectStore(store));
      });
    });
  }
  function all(store) {
    return db().then(function (d) {
      return new Promise(function (resolve, reject) {
        var r = d.transaction(store, "readonly").objectStore(store).getAll();
        r.onsuccess = function () { resolve(r.result || []); };
        r.onerror = function () { reject(r.error); };
      });
    });
  }
  function getMeta(key) {
    return db().then(function (d) {
      return new Promise(function (resolve) {
        var r = d.transaction("meta", "readonly").objectStore("meta").get(key);
        r.onsuccess = function () { resolve(r.result ? r.result.value : null); };
        r.onerror = function () { resolve(null); };
      });
    });
  }
  function setMeta(key, value) { return tx("meta", "readwrite", function (s) { s.put({ key: key, value: value }); }); }

  if (navigator.storage && navigator.storage.persist) {
    navigator.storage.persisted().then(function (p) { if (!p) navigator.storage.persist(); }).catch(function () {});
  }

  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID().replace(/-/g, "");
    var a = new Uint8Array(16); crypto.getRandomValues(a);
    return Array.prototype.map.call(a, function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
  }
  var deviceId = localStorage.getItem("em-offline-device");
  if (!deviceId) { deviceId = uuid(); try { localStorage.setItem("em-offline-device", deviceId); } catch (e) {} }

  function friendlyStorageError(err) {
    var n = err && (err.name || "");
    if (n === "QuotaExceededError") return "This phone is out of storage space for Emajinet. Free some space, then try again.";
    return "Could not save on this device (" + (err && err.message || "storage error") + ").";
  }

  // held stock: what pending sales on this device have taken off the shelf (display only)
  function refreshHeld(rows) {
    var held = {};
    rows.forEach(function (r) {
      if (r.scope !== SCOPE || r.type !== "retail.sale") return;
      (r.payload.lines || []).forEach(function (l) {
        var h = held[l.product_id] || (held[l.product_id] = { qty: 0, serials: [] });
        if (l.serials && l.serials.length) h.serials = h.serials.concat(l.serials);
        else h.qty += parseFloat(l.quantity) || 0;
      });
    });
    try { localStorage.setItem(HELD_KEY, JSON.stringify(held)); } catch (e) {}
  }

  // ------------------------------------------------------------------ queue
  function enqueue(type, payload, opts) {
    opts = opts || {};
    var rec = { id: opts.id || uuid(), scope: SCOPE, type: type, payload: payload, created_at: new Date().toISOString(),
                attempts: 0, next_at: 0, after: opts.after || "", app_version: CFG.version || "",
                offline: state.reachable === false };
    return tx("queue", "readwrite", function (s) { s.add(rec); })
      .then(function () { return refreshCounts(); })
      .then(function () { return rec; }, function (err) {
        if (err && err.name === "ConstraintError") return rec; // same id already queued: still exactly once
        throw new Error(friendlyStorageError(err));
      });
  }
  function refreshCounts() {
    return all("queue").then(function (rows) {
      state.pending = rows.filter(function (r) { return r.scope === SCOPE; }).length;
      state.failed = rows.filter(function (r) { return r.scope === SCOPE && r.attempts > 0; }).length;
      state.other = rows.length - state.pending;
      refreshHeld(rows);
      emit();
      return rows;
    });
  }

  // ------------------------------------------------------------------ reachability + session
  function withTimeout(p, ms) {
    return new Promise(function (resolve, reject) {
      var t = setTimeout(function () { reject(new Error("timeout")); }, ms);
      p.then(function (v) { clearTimeout(t); resolve(v); }, function (e) { clearTimeout(t); reject(e); });
    });
  }
  function ping() {
    return withTimeout(fetch(CFG.ping_url, { credentials: "same-origin", cache: "no-store" }), 6000)
      .then(function (r) { return r.json(); })
      .then(function (d) {
        state.reachable = true;
        state.signin = !d.authenticated;
        if (d.authenticated && d.enabled && String(d.business_id) === String(CFG.business_id) &&
            String(d.user_id) === String(CFG.user_id)) {
          return setMeta("auth:" + SCOPE, Date.now()).then(function () { return d; });
        }
        return d;
      }, function () { state.reachable = false; return null; })
      .then(function (d) { emit(); return d; });
  }
  function offlineAllowed() {
    return getMeta("auth:" + SCOPE).then(function (t) {
      var hours = CFG.session_hours || 72;
      return !!t && (Date.now() - t) < hours * 3600 * 1000;
    });
  }

  // ------------------------------------------------------------------ sync
  function csrf() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (m) return decodeURIComponent(m[1]);
    var i = document.querySelector("input[name=csrfmiddlewaretoken]");
    return i ? i.value : "";
  }
  var running = null;
  function sync(reason) {
    if (running) return running;
    running = (function () {
      state.syncing = true; emit();
      return ping().then(function (p) {
        if (!p || !p.authenticated) return null;
        return all("queue").then(function (rows) {
          var now = Date.now();
          var mine = rows.filter(function (r) { return r.scope === SCOPE && (r.next_at || 0) <= now; })
            .sort(function (a, b) { return a.created_at < b.created_at ? -1 : 1; }).slice(0, 25);
          if (!mine.length) { state.lastSync = new Date(); return setMeta("lastSync:" + SCOPE, state.lastSync.toISOString()); }
          var body = JSON.stringify({ device_id: deviceId, app_version: CFG.version || "", business_id: CFG.business_id,
            user_id: CFG.user_id, pending: rows.length, failed: state.failed,
            ops: mine.map(function (r) { return { id: r.id, type: r.type, payload: r.payload, created_at: r.created_at, after: r.after, offline: !!r.offline }; }) });
          return withTimeout(fetch(CFG.sync_url, { method: "POST", credentials: "same-origin", cache: "no-store",
            headers: { "Content-Type": "application/json", "X-CSRFToken": csrf(), Accept: "application/json" }, body: body }), 30000)
            .then(function (res) {
              if (res.redirected || res.status === 401 || res.status === 403) { state.signin = true; throw new Error("signin"); }
              return res.json().then(function (data) { return { res: res, data: data }; });
            })
            .then(function (x) {
              if (!x.res.ok || !x.data.ok) { state.error = x.data.message || "Sync paused."; throw new Error(x.data.code || "sync"); }
              state.error = ""; state.attention = x.data.conflicts || 0;
              var acked = {};
              (x.data.acks || []).forEach(function (a) { if (a.status && a.status !== "waiting") acked[a.id] = a; });
              return tx("queue", "readwrite", function (s) {
                mine.forEach(function (r) {
                  if (acked[r.id]) s.delete(r.id); // server holds it now (applied, duplicate, or kept for review)
                  else { r.attempts += 1; r.next_at = Date.now() + backoff(r.attempts); s.put(r); }
                });
              }).then(function () {
                state.lastSync = new Date();
                document.dispatchEvent(new CustomEvent("em-offline:acks", { detail: acked }));
                return setMeta("lastSync:" + SCOPE, state.lastSync.toISOString());
              });
            })
            .catch(function (err) {
              // Network lost mid-sync or acknowledgement lost: keep everything, retry later.
              // Retrying is safe: the server answers a repeated id with the original result.
              return tx("queue", "readwrite", function (s) {
                mine.forEach(function (r) { r.attempts += 1; r.next_at = Date.now() + backoff(r.attempts); s.put(r); });
              }).then(function () { if (err.message === "timeout") state.reachable = false; });
            });
        });
      }).then(refreshCounts).then(function () {
        state.syncing = false; emit(); running = null;
      }, function () { state.syncing = false; emit(); running = null; });
    })();
    return running;
  }
  function backoff(n) { return Math.min(10 * 60 * 1000, 5000 * Math.pow(2, Math.max(0, n - 1))); }

  // ------------------------------------------------------------------ indicator
  function label() {
    if (state.signin) return ["attention", "Sign in to sync"];
    if (state.syncing && state.pending) return ["sync", "Syncing " + state.pending];
    if (state.reachable === false) return ["offline", state.pending ? "Offline · " + state.pending + " waiting" : "Working offline"];
    if (state.attention) return ["attention", state.attention + " need attention"];
    if (state.pending) return ["pending", state.pending + " waiting to sync"];
    return ["ok", "All changes synced"];
  }
  var pill, panel;
  function emit() {
    listeners.forEach(function (fn) { try { fn(state); } catch (e) {} });
    if (!pill) return;
    var l = label();
    pill.className = "emo-pill emo-" + l[0];
    pill.querySelector(".emo-txt").textContent = l[1];
    pill.setAttribute("aria-label", "Sync status: " + l[1]);
    if (panel && !panel.hidden) fillPanel();
  }
  function fmtTime(d) { return d ? new Date(d).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "Not yet"; }
  function fillPanel() {
    var rows = [
      ["Connection", state.reachable === false ? "Offline (server not reachable)" : state.reachable ? "Online" : "Checking…"],
      ["Last successful sync", fmtTime(state.lastSync)],
      ["Waiting on this device", String(state.pending)],
      ["Retrying after a problem", String(state.failed)],
      ["Need your attention", String(state.attention)]
    ];
    if (state.other) rows.push(["Saved by another account here", String(state.other) + " (sync when that account signs in)"]);
    var dl = panel.querySelector("dl"); dl.innerHTML = "";
    rows.forEach(function (r) {
      var dt = document.createElement("dt"); dt.textContent = r[0];
      var dd = document.createElement("dd"); dd.textContent = r[1];
      dl.appendChild(dt); dl.appendChild(dd);
    });
    panel.querySelector(".emo-err").textContent = state.error || (state.signin ? "Your records are safe on this phone. Sign in again to send them." : "");
  }
  function mountIndicator() {
    var css = document.createElement("style");
    css.textContent =
      "button.emo-pill{position:fixed!important;left:auto!important;top:auto!important;right:12px!important;bottom:calc(76px + env(safe-area-inset-bottom,0px))!important;z-index:1040;margin:0!important;display:inline-flex;align-items:center;gap:8px;min-height:36px;padding:6px 12px;border-radius:999px;border:1px solid rgba(15,23,42,.1);background:#fff;color:#0f172a;font:600 12.5px/1.2 system-ui,-apple-system,'Segoe UI',sans-serif;box-shadow:0 6px 20px rgba(15,23,42,.08);cursor:pointer}" +
      "@media(min-width:992px){button.emo-pill{bottom:20px!important}}" +
      ".emo-dot{width:8px;height:8px;border-radius:50%;background:#16a34a;flex:none}" +
      ".emo-offline .emo-dot{background:#64748b}.emo-pending .emo-dot,.emo-sync .emo-dot{background:#d97706}" +
      ".emo-sync .emo-dot{animation:emoPulse 1s infinite}.emo-attention .emo-dot{background:#dc2626}" +
      ".emo-ok{opacity:.85}@keyframes emoPulse{50%{opacity:.3}}" +
      "div.emo-panel{position:fixed!important;right:12px;bottom:calc(120px + env(safe-area-inset-bottom,0px));z-index:1041;width:min(340px,calc(100vw - 24px));padding:16px;border-radius:14px;background:#fff;border:1px solid rgba(15,23,42,.1);box-shadow:0 16px 40px rgba(15,23,42,.14);font:14px/1.4 system-ui,-apple-system,'Segoe UI',sans-serif;color:#0f172a}" +
      "@media(min-width:992px){.emo-panel{bottom:64px}}" +
      ".emo-panel h2{font-size:15px;margin:0 0 10px;font-weight:700}.emo-panel dl{display:grid;grid-template-columns:1fr auto;gap:6px 12px;margin:0 0 12px}" +
      ".emo-panel dt{color:#64748b}.emo-panel dd{margin:0;font-weight:600;text-align:right}.emo-err{color:#b45309;font-size:13px;margin:0 0 10px}" +
      ".emo-panel .emo-actions{display:flex;gap:8px}.emo-panel button,.emo-panel a{flex:1;min-height:40px;border-radius:10px;border:1px solid rgba(15,23,42,.14);background:#fff;font:600 13px system-ui,sans-serif;color:#0f172a;text-align:center;text-decoration:none;display:inline-flex;align-items:center;justify-content:center;cursor:pointer}" +
      ".emo-panel button.primary{background:#0f172a;color:#fff;border-color:#0f172a}";
    document.head.appendChild(css);
    pill = document.createElement("button");
    pill.type = "button"; pill.className = "emo-pill"; pill.setAttribute("data-testid", "offline-indicator");
    pill.innerHTML = '<span class="emo-dot" aria-hidden="true"></span><span class="emo-txt"></span>';
    panel = document.createElement("div");
    panel.className = "emo-panel"; panel.hidden = true; panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", "Sync details");
    panel.innerHTML = '<h2>Sync</h2><dl></dl><p class="emo-err"></p><div class="emo-actions"><button type="button" class="primary" data-act="sync">Sync now</button><a href="' + CFG.status_url + '">Details</a></div>';
    pill.addEventListener("click", function () { panel.hidden = !panel.hidden; if (!panel.hidden) fillPanel(); });
    panel.querySelector('[data-act="sync"]').addEventListener("click", function () { sync("manual"); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") panel.hidden = true; });
    document.body.appendChild(pill); document.body.appendChild(panel);
    emit();
  }

  // ------------------------------------------------------------------ form adapters
  function toast(msg, ok) {
    var t = document.createElement("div");
    t.setAttribute("role", "status");
    t.style.cssText = "position:fixed;left:50%;top:16px;transform:translateX(-50%);z-index:1050;max-width:min(520px,calc(100vw - 24px));padding:12px 16px;border-radius:12px;font:600 14px/1.4 system-ui,sans-serif;box-shadow:0 10px 30px rgba(15,23,42,.18);" +
      (ok ? "background:#0f172a;color:#fff" : "background:#fef2f2;color:#991b1b;border:1px solid #fecaca");
    t.textContent = msg; document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, 4200);
  }
  function salePayload(form) {
    var fd = new FormData(form), split = fd.get("split") === "1", pm = fd.get("payment_method") || "cash", payments = null;
    if (split) payments = { cash: fd.get("pay_cash") || "", bank: fd.get("pay_bank") || "", airtel_money: fd.get("pay_airtel") || "",
                            mpamba: fd.get("pay_mpamba") || "", credit: fd.get("pay_credit") || "" };
    var paid = String(fd.get("amount_paid") || "").replace(/,/g, "").trim();
    if (pm === "credit" && paid && !payments) payments = { cash: paid, credit: "rest" };
    var lines = []; try { lines = JSON.parse(fd.get("lines") || "[]"); } catch (e) {}
    return { lines: lines, payment_method: split ? "split" : pm, payments: payments,
             customer_name: fd.get("customer_name") || "", customer_phone: fd.get("customer_phone") || "",
             notes: fd.get("notes") || "", credit_due_date: fd.get("credit_due_date") || "" };
  }
  function usesOnlineOnlyMoney(p) {
    if (!p.payments) return ["cash", "credit"].indexOf(p.payment_method) < 0;
    return ["bank", "airtel_money", "mpamba"].some(function (k) { return parseFloat(String(p.payments[k] || "").replace(/,/g, "")) > 0; });
  }
  function bindForms() {
    document.querySelectorAll("form[data-em-offline]").forEach(function (form) {
      var type = form.getAttribute("data-em-offline");
      // A page saved for offline use carries an old receipt number: every sale needs its own.
      var rf = form.querySelector("[name=receipt_ref]");
      if (rf) rf.value = "L" + uuid().slice(0, 11).toUpperCase();
      form.addEventListener("submit", function (e) {
        if (e.defaultPrevented) return; // the page's own validation stopped it
        e.preventDefault();
        var btn = form.querySelector("[type=submit]");
        var payload = type === "retail.sale" ? salePayload(form) : Object.fromEntries(new FormData(form).entries());
        delete payload.csrfmiddlewaretoken;
        var idField = form.querySelector("[name=receipt_ref]");
        var id = idField && idField.value ? idField.value : "L" + uuid().slice(0, 11).toUpperCase();
        var go = function () {
          return enqueue(type, payload, { id: id }).then(function () {
            if (idField) idField.value = "L" + uuid().slice(0, 11).toUpperCase(); // next sale gets a fresh id
            var waitAck = new Promise(function (resolve) {
              var on = function (ev) { if (ev.detail[id]) { document.removeEventListener("em-offline:acks", on); resolve(ev.detail[id]); } };
              document.addEventListener("em-offline:acks", on);
              setTimeout(function () { resolve(null); }, 8000);
            });
            sync("submit");
            return waitAck;
          }).then(function (ack) {
            var ref = (id || "").slice(0, 12);
            if (ack && ack.status === "applied") toast((type === "retail.sale" ? "Sale recorded. Receipt " : "Saved. Ref ") + ref, true);
            else if (ack) toast(ack.message || "Saved on this device; a manager needs to review it.", false);
            else toast("Saved on this phone. It will sync when you are back online. Receipt " + ref, true);
            try { sessionStorage.setItem("em-offline-last-receipt", JSON.stringify({ id: ref, payload: payload, at: new Date().toISOString(), synced: !!(ack && ack.status === "applied") })); } catch (x) {}
            setTimeout(function () { window.EmajinetWork && EmajinetWork.release && EmajinetWork.release(); location.reload(); }, 1400);
          });
        };
        var fail = function (err) { if (btn) btn.disabled = false; toast(err && err.message ? err.message : "Could not save.", false); };
        if (type === "retail.sale" && usesOnlineOnlyMoney(payload) && state.reachable === false) {
          return fail(new Error("You are offline. Mobile money and bank payments need the internet to confirm. Record this as Cash or On credit, or reconnect."));
        }
        (state.reachable === false ? offlineAllowed() : Promise.resolve(true)).then(function (ok) {
          if (!ok) throw new Error("Your offline access has expired. Connect to the internet and open Emajinet to continue.");
          return go();
        }).catch(fail);
      }, false);
    });
  }

  // ------------------------------------------------------------------ sign out / account switch
  function guardSignOut() {
    document.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest('a[href*="logout"], form[action*="logout"] [type=submit]');
      if (!a) return;
      var clear = function () {
        if (navigator.serviceWorker && navigator.serviceWorker.controller) navigator.serviceWorker.controller.postMessage({ type: "EM_OFFLINE_CLEAR_PAGES" });
        if (window.caches) caches.delete("em-offline-pages-v1");
      };
      if (state.pending > 0 && !window.confirm(state.pending + " record(s) have not synced yet. They stay saved on this phone and will sync when you sign in again with this account. Sign out anyway?")) {
        e.preventDefault(); e.stopPropagation(); return;
      }
      clear();
    }, true);
  }

  // ------------------------------------------------------------------ service worker + triggers
  function registerSW() {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.register(CFG.sw_url, { scope: "/" }).then(function (reg) {
      if (reg.sync && reg.sync.register) reg.sync.register("em-offline-sync").catch(function () {});
    }).catch(function () {});
  }

  window.EmOffline = { state: state, enqueue: enqueue, sync: sync, ping: ping, onChange: function (fn) { listeners.push(fn); },
                       scope: SCOPE, deviceId: deviceId };

  function start() {
    mountIndicator(); bindForms(); guardSignOut(); registerSW();
    getMeta("lastSync:" + SCOPE).then(function (t) { if (t) state.lastSync = new Date(t); emit(); });
    refreshCounts().then(function () { sync("load"); }).catch(function (e) { state.error = friendlyStorageError(e); emit(); });
    window.addEventListener("online", function () { sync("online"); });
    window.addEventListener("offline", function () { state.reachable = false; emit(); });
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "visible") sync("visible"); });
    setInterval(function () { if (state.pending || state.reachable === false) sync("timer"); }, 30000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
