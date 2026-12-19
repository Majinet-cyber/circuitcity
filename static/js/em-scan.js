/*
 * EmScan: one camera scanner for Emajinet (barcodes, QR codes, IMEIs).
 *
 *   EmScan.open({
 *     mode: 'imei' | 'barcode',      // what to look for
 *     continuous: true,              // keep scanning after each result (batch stock-in, basket)
 *     title, hint,                   // short instructions shown above the camera
 *     onResult: function (r) {...}   // r = {value, format, imeis, pairWithPrevious}
 *                                    // return {duplicate:true, message} or {message} or false (not accepted)
 *   });
 *
 * Detection: the browser's BarcodeDetector where available (Chrome on Android),
 * otherwise ZXing (pinned version, loaded only when needed). Also works from an
 * uploaded photo, and always offers typing the number by hand.
 * Nothing is saved here: results go to the page, where the merchant reviews them.
 */
(function () {
  'use strict';
  if (window.EmScan) return;

  var ZXING_URL = 'https://cdn.jsdelivr.net/npm/@zxing/library@0.21.3/umd/index.min.js';
  var FORMATS = ['code_128', 'code_39', 'ean_13', 'ean_8', 'upc_a', 'upc_e', 'itf', 'qr_code', 'data_matrix'];
  var zxingPromise = null;

  function loadZXing() {
    if (window.ZXing) return Promise.resolve(window.ZXing);
    if (zxingPromise) return zxingPromise;
    zxingPromise = new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = ZXING_URL; s.async = true; s.crossOrigin = 'anonymous';
      s.onload = function () { window.ZXing ? resolve(window.ZXing) : reject(new Error('zxing')); };
      s.onerror = function () { zxingPromise = null; reject(new Error('zxing')); };
      document.head.appendChild(s);
    });
    return zxingPromise;
  }

  // ---------------------------------------------------------------- IMEI
  function luhn(d) {
    if (!/^\d{15}$/.test(d)) return false;
    var s = 0; for (var i = 0; i < 15; i++) { var n = +d[i]; if (i % 2) { n *= 2; if (n > 9) n -= 9; } s += n; }
    return s % 10 === 0;
  }
  function imeis(text) {
    var out = [];
    (String(text).match(/\d+/g) || []).forEach(function (r) {
      if (r.length === 15) out.push(r);
      else if (r.length > 15 && r.length % 15 === 0) {
        var ch = r.match(/\d{15}/g); if (ch.every(luhn)) out = out.concat(ch);
      }
    });
    return out.filter(function (v, i) { return out.indexOf(v) === i; });
  }

  // -------------------------------------------------------------- feedback
  var audio = null;
  function beep(ok) {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      var o = audio.createOscillator(), g = audio.createGain();
      o.frequency.value = ok ? 1250 : 330; g.gain.value = 0.06;
      o.connect(g); g.connect(audio.destination); o.start(); o.stop(audio.currentTime + (ok ? 0.08 : 0.18));
    } catch (e) { /* sound is optional */ }
    try { if (navigator.vibrate) navigator.vibrate(ok ? 40 : [30, 40, 30]); } catch (e) { /* optional */ }
  }

  // ------------------------------------------------------------------- UI
  var CSS = '' +
    '.emscan{position:fixed;inset:0;z-index:2147483000;background:#0b0b0b;color:#fff;display:flex;flex-direction:column;font:15px/1.4 Inter,system-ui,-apple-system,Segoe UI,Roboto,sans-serif}' +
    '.emscan *{box-sizing:border-box}' +
    '.emscan-top{display:flex;align-items:center;gap:12px;padding:12px 16px;padding-top:max(12px,env(safe-area-inset-top))}' +
    '.emscan-top h2{font-size:16px;font-weight:600;margin:0;flex:1;color:#fff !important}.emscan p,.emscan span,.emscan label{color:inherit}' +
    '.emscan-x{background:none;border:0;color:#fff;font-size:15px;font-weight:600;padding:10px 4px;min-height:44px;cursor:pointer}' +
    '.emscan-stage{position:relative;flex:1;overflow:hidden;background:#000}' +
    '.emscan-stage video{width:100%;height:100%;object-fit:cover}' +
    '.emscan-frame{position:absolute;left:8%;right:8%;top:32%;height:28%;border:2px solid rgba(255,255,255,.9);border-radius:12px;box-shadow:0 0 0 9999px rgba(0,0,0,.45);pointer-events:none;transition:border-color .15s}' +
    '.emscan-frame.ok{border-color:#22c55e}.emscan-frame.bad{border-color:#f97316}' +
    '.emscan-hint{position:absolute;left:16px;right:16px;top:12px;text-align:center;font-size:14px;color:#e5e5e5;text-shadow:0 1px 2px #000}' +
    '.emscan-msg{position:absolute;left:16px;right:16px;bottom:16px;text-align:center}' +
    '.emscan-msg span{display:inline-block;background:rgba(23,23,23,.92);border-radius:999px;padding:8px 14px;font-size:14px;font-weight:600}' +
    '.emscan-msg span.ok{background:#15803d}.emscan-msg span.bad{background:#b45309}' +
    '.emscan-err{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;padding:24px;text-align:center;color:#e5e5e5;background:#111}' +
    '.emscan-err p{max-width:360px;margin:0}' +
    '.emscan-bar{display:flex;flex-wrap:wrap;gap:8px;padding:12px 16px;padding-bottom:max(12px,env(safe-area-inset-bottom));background:#111}' +
    '.emscan-bar button,.emscan-bar label{flex:1 1 auto;min-height:44px;border-radius:10px;border:1px solid #3f3f46;background:#18181b;color:#fff;font:600 14px/1 inherit;padding:0 12px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px}' +
    '.emscan-bar .primary{background:#e85d10;border-color:#e85d10}' +
    '.emscan-bar [hidden]{display:none}' +
    '.emscan-manual{display:flex;gap:8px;padding:0 16px 12px;background:#111}' +
    '.emscan-manual input{flex:1;min-height:44px;border-radius:10px;border:1px solid #3f3f46;background:#0b0b0b;color:#fff;font-size:16px;padding:0 12px}' +
    '.emscan-manual button{min-height:44px;border-radius:10px;border:0;background:#e85d10;color:#fff;font-weight:600;padding:0 16px}' +
    '.emscan-pick{position:absolute;left:12px;right:12px;bottom:12px;background:#18181b;border-radius:12px;padding:12px}' +
    '.emscan-pick p{margin:0 0 8px;font-size:14px;color:#d4d4d8}' +
    '.emscan-pick button{display:block;width:100%;text-align:left;min-height:44px;margin-top:6px;border-radius:8px;border:1px solid #3f3f46;background:#0b0b0b;color:#fff;font:15px ui-monospace,Menlo,Consolas,monospace;padding:0 12px}';

  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text != null) e.textContent = text;
    return e;
  }

  function Scanner(opts) {
    this.o = Object.assign({mode: 'barcode', continuous: false, title: 'Scan', hint: ''}, opts || {});
    this.stream = null; this.track = null; this.timer = null; this.busy = false;
    this.devices = []; this.deviceIdx = 0; this.torchOn = false;
    this.lastValue = ''; this.lastAt = 0; this.lastAcceptedAt = 0; this.accepted = 0;
    this.closed = false;
  }

  Scanner.prototype.build = function () {
    if (!document.getElementById('emscan-css')) { var st = el('style', {id: 'emscan-css'}); st.textContent = CSS; document.head.appendChild(st); }
    var root = el('div', {'class': 'emscan', role: 'dialog', 'aria-modal': 'true', 'aria-label': this.o.title});
    var top = el('div', {'class': 'emscan-top'});
    top.appendChild(el('h2', {}, this.o.title));
    this.countEl = el('span', {'aria-live': 'polite', style: 'font-size:13px;color:#a1a1aa'});
    top.appendChild(this.countEl);
    var done = el('button', {type: 'button', 'class': 'emscan-x'}, this.o.continuous ? 'Done' : 'Close');
    top.appendChild(done);
    var stage = el('div', {'class': 'emscan-stage'});
    this.video = el('video', {playsinline: '', muted: '', autoplay: ''}); this.video.muted = true;
    stage.appendChild(this.video);
    this.frame = el('div', {'class': 'emscan-frame'}); stage.appendChild(this.frame);
    if (this.o.hint) stage.appendChild(el('div', {'class': 'emscan-hint'}, this.o.hint));
    this.msg = el('div', {'class': 'emscan-msg', 'aria-live': 'assertive'}); stage.appendChild(this.msg);
    this.stage = stage;

    var bar = el('div', {'class': 'emscan-bar'});
    this.torchBtn = el('button', {type: 'button', hidden: ''}, 'Light');
    this.switchBtn = el('button', {type: 'button', hidden: ''}, 'Switch camera');
    var upLabel = el('label', {}, 'Photo');
    this.file = el('input', {type: 'file', accept: 'image/*', hidden: ''});
    upLabel.appendChild(this.file);
    var typeBtn = el('button', {type: 'button'}, 'Type it');
    [this.torchBtn, this.switchBtn, upLabel, typeBtn].forEach(function (b) { bar.appendChild(b); });

    var manual = el('form', {'class': 'emscan-manual', hidden: ''});
    this.manualInput = el('input', {inputmode: this.o.mode === 'imei' ? 'numeric' : 'text', autocomplete: 'off',
      placeholder: this.o.mode === 'imei' ? '15-digit IMEI' : 'Barcode number', 'aria-label': 'Type the number'});
    manual.appendChild(this.manualInput); manual.appendChild(el('button', {type: 'submit'}, 'Add'));

    root.appendChild(top); root.appendChild(stage); root.appendChild(manual); root.appendChild(bar);
    document.body.appendChild(root);
    this.root = root;
    this.prevOverflow = document.body.style.overflow; document.body.style.overflow = 'hidden';

    var self = this;
    done.addEventListener('click', function () { self.close(); });
    root.addEventListener('keydown', function (e) { if (e.key === 'Escape') self.close(); });
    this.torchBtn.addEventListener('click', function () { self.toggleTorch(); });
    this.switchBtn.addEventListener('click', function () { self.switchCamera(); });
    this.file.addEventListener('change', function () { if (self.file.files[0]) self.fromFile(self.file.files[0]); self.file.value = ''; });
    typeBtn.addEventListener('click', function () { manual.hidden = !manual.hidden; if (!manual.hidden) self.manualInput.focus(); });
    manual.addEventListener('submit', function (e) {
      e.preventDefault();
      var v = self.manualInput.value.trim(); if (!v) return;
      if (self.o.mode === 'imei') {
        var found = imeis(v);
        if (!found.length) { self.say((v.replace(/\D/g, '').length) + ' digits. An IMEI has 15.', 'bad'); beep(false); return; }
        if (!found.every(luhn)) { self.say('This number fails the IMEI check digit. Check the typing.', 'bad'); }
      }
      self.manualInput.value = '';
      self.handle([v], 'manual', true);
    });
    done.focus();
  };

  Scanner.prototype.say = function (text, kind) {
    var s = el('span', kind ? {'class': kind} : {}, text);
    this.msg.innerHTML = ''; this.msg.appendChild(s);
    clearTimeout(this.sayT); var m = this.msg; this.sayT = setTimeout(function () { m.innerHTML = ''; }, 2600);
  };

  Scanner.prototype.fail = function (text) {
    var box = el('div', {'class': 'emscan-err'}); box.appendChild(el('p', {}, text));
    this.stage.appendChild(box);
    var manual = this.root.querySelector('.emscan-manual'); manual.hidden = false;
  };

  Scanner.prototype.start = async function () {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      this.fail('This browser cannot use the camera here. Take a photo with “Photo”, or type the number.');
      return;
    }
    // Back camera ONLY: the front (selfie) camera is never opened.
    var NO_BACK = 'No back camera found on this device. Use “Photo” or “Type it”.';
    function isFront(t) { var st = (t && t.getSettings) ? t.getSettings() : {}; return st.facingMode === 'user' || /front|user|selfie|facetime/i.test((t && t.label) || ''); }
    function isBack(t) { var st = (t && t.getSettings) ? t.getSettings() : {}; return st.facingMode === 'environment' || /back|rear|environment/i.test((t && t.label) || ''); }
    var exactBack = false;
    try {
      var cons = {audio: false, video: {width: {ideal: 1920}, height: {ideal: 1080}}};
      var dev = this.devices[this.deviceIdx];
      if (dev) cons.video.deviceId = {exact: dev.deviceId}; else { cons.video.facingMode = {exact: 'environment'}; exactBack = true; }
      this.stream = await navigator.mediaDevices.getUserMedia(cons);
    } catch (e) {
      var denied = e && (e.name === 'NotAllowedError' || e.name === 'SecurityError');
      var noBack = e && (e.name === 'OverconstrainedError' || e.name === 'ConstraintNotSatisfiedError' || e.name === 'NotFoundError');
      this.fail(denied
        ? 'Camera access is blocked. Allow the camera for this site in your browser settings, or use “Photo” or “Type it”.'
        : (noBack ? NO_BACK : 'The camera could not start. Close other apps using it, or use “Photo” or “Type it”.'));
      return;
    }
    var t0 = this.stream.getVideoTracks()[0];
    if (!t0 || isFront(t0) || !(exactBack || isBack(t0))) { this.stopStream(); this.fail(NO_BACK); return; }
    if (this.closed) { this.stopStream(); return; }
    this.video.srcObject = this.stream;
    try { await this.video.play(); } catch (e) { /* autoplay policies: muted video normally plays */ }
    this.track = this.stream.getVideoTracks()[0];
    var caps = (this.track && this.track.getCapabilities) ? this.track.getCapabilities() : {};
    if (caps.torch) this.torchBtn.hidden = false;
    if (caps.focusMode && caps.focusMode.indexOf('continuous') >= 0) {
      try { await this.track.applyConstraints({advanced: [{focusMode: 'continuous'}]}); } catch (e) { /* optional */ }
    }
    try {
      var all = await navigator.mediaDevices.enumerateDevices();
      // Only back cameras can be switched between (phones with several lenses).
      this.devices = all.filter(function (d) { return d.kind === 'videoinput' && /back|rear|environment/i.test(d.label || '') && !/front|selfie/i.test(d.label || ''); });
      if (this.devices.length > 1) this.switchBtn.hidden = false;
    } catch (e) { /* optional */ }
    await this.initEngine();
    this.loop();
  };

  Scanner.prototype.initEngine = async function () {
    if ('BarcodeDetector' in window) {
      try {
        var sup = await window.BarcodeDetector.getSupportedFormats();
        var use = FORMATS.filter(function (f) { return sup.indexOf(f) >= 0; });
        if (use.length) { this.detector = new window.BarcodeDetector({formats: use}); return; }
      } catch (e) { /* fall through to ZXing */ }
    }
    try {
      var Z = await loadZXing();
      var hints = new Map();
      hints.set(Z.DecodeHintType.POSSIBLE_FORMATS, [Z.BarcodeFormat.CODE_128, Z.BarcodeFormat.CODE_39, Z.BarcodeFormat.EAN_13,
        Z.BarcodeFormat.EAN_8, Z.BarcodeFormat.UPC_A, Z.BarcodeFormat.UPC_E, Z.BarcodeFormat.ITF, Z.BarcodeFormat.QR_CODE,
        Z.BarcodeFormat.DATA_MATRIX]);
      hints.set(Z.DecodeHintType.TRY_HARDER, true);
      this.zx = new Z.MultiFormatReader(); this.zx.setHints(hints); this.Z = Z;
    } catch (e) {
      this.say('Scanning is unavailable offline. Use “Type it”.', 'bad');
    }
  };

  Scanner.prototype.canvasFrom = function (src, w, h) {
    this.canvas = this.canvas || document.createElement('canvas');
    var c = this.canvas, max = 1280, k = Math.min(1, max / Math.max(w, h));
    c.width = Math.round(w * k); c.height = Math.round(h * k);
    c.getContext('2d', {willReadFrequently: true}).drawImage(src, 0, 0, c.width, c.height);
    return c;
  };

  Scanner.prototype.detect = async function (src, w, h) {
    if (this.detector) {
      var found = await this.detector.detect(src);
      return found.map(function (b) { return {value: b.rawValue, format: b.format}; });
    }
    if (this.zx) {
      var c = this.canvasFrom(src, w, h);
      try {
        var bmp = new this.Z.BinaryBitmap(new this.Z.HybridBinarizer(new this.Z.HTMLCanvasElementLuminanceSource(c)));
        var r = this.zx.decode(bmp);
        return [{value: r.getText(), format: String(r.getBarcodeFormat())}];
      } catch (e) { return []; } finally { this.zx.reset(); }
    }
    return [];
  };

  Scanner.prototype.loop = function () {
    var self = this;
    if (this.closed) return;
    this.timer = setTimeout(async function () {
      if (self.closed) return;
      var v = self.video;
      if (!self.busy && v.readyState >= 2 && v.videoWidth) {
        self.busy = true;
        try {
          var res = await self.detect(v, v.videoWidth, v.videoHeight);
          if (res.length) self.handle(res.map(function (r) { return r.value; }), res[0].format, false);
        } catch (e) { /* keep scanning */ }
        self.busy = false;
      }
      self.loop();
    }, this.detector ? 120 : 220);
  };

  Scanner.prototype.fromFile = function (file) {
    var self = this, reader = new FileReader();
    reader.onload = function () {
      var img = new Image();
      img.onload = async function () {
        if (!self.detector && !self.zx) await self.initEngine();
        var res = [];
        try { res = await self.detect(self.detector ? img : img, img.naturalWidth, img.naturalHeight); } catch (e) { res = []; }
        if (!res.length) { beep(false); self.say('No barcode found in the photo. Try closer, or type the number.', 'bad'); return; }
        self.handle(res.map(function (r) { return r.value; }), res[0].format, true);
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
  };

  // Turn raw codes into one result; ask the merchant when several candidates exist.
  Scanner.prototype.handle = function (values, format, fromUser) {
    var now = Date.now(), joined = values.join(' ');
    if (!fromUser && joined === this.lastValue && now - this.lastAt < 2500) return; // same code still in view
    this.lastValue = joined; this.lastAt = now;
    if (this.o.mode === 'imei') {
      var nums = imeis(joined);
      if (!nums.length) { if (fromUser) { beep(false); this.say('No IMEI in that code. Look for the barcode labelled IMEI.', 'bad'); } return; }
      if (nums.length > 2) { this.pick(nums, format); return; }
      // A single IMEI scanned within 4 s of the previous one is likely IMEI 2 from the same box.
      var pair = nums.length === 1 && this.accepted > 0 && now - this.lastAcceptedAt < 4000;
      this.emit({value: nums[0], imeis: nums, format: format, pairWithPrevious: pair});
      return;
    }
    var uniq = values.filter(function (v, i) { return v && values.indexOf(v) === i; });
    if (uniq.length > 1) { this.pick(uniq, format); return; }
    this.emit({value: uniq[0], imeis: [], format: format});
  };

  Scanner.prototype.pick = function (list, format) {
    var self = this;
    if (this.pickBox) this.pickBox.remove();
    var box = el('div', {'class': 'emscan-pick', role: 'listbox'});
    box.appendChild(el('p', {}, 'Several codes found. Choose the right one:'));
    list.slice(0, 6).forEach(function (v) {
      var b = el('button', {type: 'button', role: 'option'}, v);
      b.addEventListener('click', function () { box.remove(); self.pickBox = null; self.emit({value: v, imeis: self.o.mode === 'imei' ? [v] : [], format: format}); });
      box.appendChild(b);
    });
    this.stage.appendChild(box); this.pickBox = box;
  };

  Scanner.prototype.emit = function (r) {
    var out;
    try { out = this.o.onResult ? this.o.onResult(r) : true; } catch (e) { out = {message: 'Could not use that code.', error: true}; }
    var frame = this.frame;
    if (out === false || (out && (out.duplicate || out.error))) {
      beep(false); frame.className = 'emscan-frame bad';
      this.say((out && out.message) || 'Not added.', 'bad');
    } else {
      beep(true); frame.className = 'emscan-frame ok';
      this.accepted++; this.lastAcceptedAt = Date.now();
      this.countEl.textContent = this.o.continuous ? this.accepted + ' scanned' : '';
      this.say((out && out.message) || 'Scanned', 'ok');
      if (!this.o.continuous) { var self = this; setTimeout(function () { self.close(); }, 350); }
    }
    setTimeout(function () { frame.className = 'emscan-frame'; }, 500);
  };

  Scanner.prototype.toggleTorch = async function () {
    if (!this.track) return;
    try { this.torchOn = !this.torchOn; await this.track.applyConstraints({advanced: [{torch: this.torchOn}]}); }
    catch (e) { this.torchBtn.hidden = true; }
  };

  Scanner.prototype.switchCamera = async function () {
    if (this.devices.length < 2) return;
    var cur = this.track && this.track.getSettings ? this.track.getSettings().deviceId : null;
    var idx = this.devices.findIndex(function (d) { return d.deviceId === cur; });
    this.deviceIdx = (idx + 1) % this.devices.length;
    clearTimeout(this.timer); this.stopStream(); this.torchBtn.hidden = true;
    await this.start();
  };

  Scanner.prototype.stopStream = function () {
    if (this.stream) this.stream.getTracks().forEach(function (t) { t.stop(); });
    this.stream = null; this.track = null;
  };

  Scanner.prototype.close = function () {
    if (this.closed) return;
    this.closed = true; clearTimeout(this.timer); this.stopStream();
    if (this.root) this.root.remove();
    document.body.style.overflow = this.prevOverflow || '';
    if (this.o.onClose) try { this.o.onClose(this.accepted); } catch (e) { /* ignore */ }
    if (EmScan.current === this) EmScan.current = null;
  };

  var EmScan = {
    current: null,
    open: function (opts) {
      if (EmScan.current) EmScan.current.close();
      var s = new Scanner(opts); EmScan.current = s;
      s.build(); s.start();
      return s;
    },
    imeis: imeis,
    luhn: luhn,
    // USB / Bluetooth barcode scanners type the code very fast and press Enter.
    // listenWedge(cb) calls cb(code) for such bursts typed outside a text box; returns a stop function.
    // The code is passed as typed (leading zeros kept); validation stays with the page.
    listenWedge: function (cb, opts) {
      var min = (opts && opts.minLength) || 4, gap = (opts && opts.maxGapMs) || 40, buf = '', last = 0;
      function onKey(e) {
        var t = e.target, tag = t && t.tagName;
        if (EmScan.current || e.ctrlKey || e.altKey || e.metaKey) return;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable)) return;
        var now = Date.now();
        if (now - last > gap) buf = '';
        last = now;
        if (e.key === 'Enter') {
          if (buf.length >= min) { e.preventDefault(); var code = buf; buf = ''; try { cb(code); } catch (err) { /* page handles */ } }
          buf = ''; return;
        }
        if (e.key && e.key.length === 1) buf += e.key;
      }
      document.addEventListener('keydown', onKey, true);
      return function () { document.removeEventListener('keydown', onKey, true); };
    }
  };
  window.EmScan = EmScan;
})();
