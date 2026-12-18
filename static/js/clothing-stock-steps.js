/*
 * Clothing stock-in steps: what came in -> colours, sizes, how many -> price.
 * One product, many colour/size variants, saved together (rows_json) through the shared
 * stock-receiving engine. Restock: search or scan an existing product; its variants show what is
 * in stock. Scanning uses the shared EmScan engine in barcode mode (no IMEI rule) and USB /
 * Bluetooth scanners via EmScan.listenWedge. Codes are kept as text, so leading zeros survive.
 */
(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var form = $('#csForm');
  if (!form) return;
  var ITEMS = JSON.parse(document.getElementById('cs-items').textContent);
  var EXISTING = JSON.parse(document.getElementById('cs-existing').textContent);
  var LOOKUP = $('#csScript').dataset.lookup;
  var SWATCH = {black: '#111827', white: '#fff', navy: '#1e3a8a', grey: '#9ca3af', gray: '#9ca3af', beige: '#e7d7b8',
    brown: '#7c4a22', blue: '#3b82f6', red: '#dc2626', green: '#16a34a', yellow: '#facc15', pink: '#f472b6',
    purple: '#9333ea', orange: '#f97316', tan: '#d2b48c', maroon: '#7f1d1d', cream: '#fef3c7', khaki: '#c3b091',
    multi: 'conic-gradient(#ef4444,#facc15,#22c55e,#3b82f6,#a855f7,#ef4444)', other: '#e2e8f0'};
  var cat = $('#csCategory'), style = $('#csStyle'), pidEl = $('#csProduct');
  var custom = $('#csCustom'), next = $('#csNext'), save = $('#csSave'), back = $('#csBack'), total = $('#csTotal');
  var step = 1;
  // colours chosen, the colour whose sizes are on screen, and counts per colour + size
  var S = {colors: [], active: '', qty: {}, codes: {}, prices: {}, existing: null, pendingCode: ''};
  var SEP = '\u0001';
  var K = function (c, z) { return (c || '') + SEP + (z || ''); };
  var lookups = {};

  function sw(name) { return SWATCH[String(name || '').toLowerCase()] || '#e2e8f0'; }
  $$('[data-swatch]').forEach(function (i) { i.style.background = sw(i.dataset.swatch); });
  function esc(t) { var d = document.createElement('div'); d.textContent = t == null ? '' : t; return d.innerHTML; }
  function fmt(n) { return Math.round(n).toLocaleString('en-US'); }
  function num(v) { v = String(v == null ? '' : v).replace(/,/g, '').trim(); if (!v) return null; var n = Number(v); return isFinite(n) ? n : NaN; }
  function note(id, msg, bad) { var el = $(id); if (!el) return; el.textContent = msg || ''; el.classList.toggle('on', !!msg); el.classList.toggle('bad', !!bad); }
  function cleanCode(v) { return String(v == null ? '' : v).replace(/\s+/g, '').slice(0, 64); }

  function sizes() {
    var it = ITEMS[cat.value] || {sizes: []}, out = (it.sizes || []).slice();
    if (S.existing) S.existing.variants.forEach(function (v) { if (out.indexOf(v.size) < 0) out.push(v.size); });
    return out.length ? out : [''];
  }
  function individualLabels() { return cat.value === 'jersey'; }
  function unitCodes(raw) { return String(raw || '').split(/\r?\n/).map(function (code) { return code.replace(/\s+/g, ''); }).filter(Boolean); }
  function hasCode(r) { return !!r.barcode || r.barcodes.length > 0; }
  function rows() {
    var order = sizes(), out = [];
    Object.keys(S.qty).forEach(function (k) {
      var n = S.qty[k] || 0; if (n <= 0) return;
      var p = k.split(SEP);
      out.push({color: p[0], size: p[1], qty: n, price: S.prices[p[0]] || '', barcode: individualLabels() ? '' : (S.codes[k] || ''), barcodes: individualLabels() ? unitCodes(S.codes[k]) : []});
    });
    out.sort(function (a, b) { return S.colors.indexOf(a.color) - S.colors.indexOf(b.color) || order.indexOf(a.size) - order.indexOf(b.size); });
    return out;
  }
  function countFor(c) { return rows().filter(function (r) { return r.color === c; }).reduce(function (a, r) { return a + r.qty; }, 0); }
  function units() { return rows().reduce(function (a, r) { return a + r.qty; }, 0); }
  function setQty(c, z, n) { n = Math.max(0, Math.floor(n) || 0); if (n) S.qty[K(c, z)] = n; else delete S.qty[K(c, z)]; }
  function onHand(c, z) {
    if (!S.existing) return null;
    var v = S.existing.variants.filter(function (v) {
      return v.color.toLowerCase() === (c || '').toLowerCase() && v.size.toLowerCase() === (z || '').toLowerCase();
    })[0];
    return v ? v.in_stock : null;
  }
  function styleName() {
    if (S.existing) return S.existing.name;
    var it = ITEMS[cat.value]; if (!it) return '';
    if (style.value === '__other') return custom.value.trim();
    return style.value || it.name;
  }
  function fullName() {
    if (S.existing) return S.existing.name;
    var b = $('#csBrand').value.trim(), s = styleName();
    return (b && s.toLowerCase().indexOf(b.toLowerCase()) !== 0 ? b + ' ' : '') + s;
  }

  function fill() {
    var it = ITEMS[cat.value] || {name: '', art: ''};
    var line = rows().map(function (r) { return [r.color, r.size].filter(Boolean).join(' ') + ' × ' + r.qty; }).join(' · ');
    var styleArt = $('#csStyles .cs-tile.sel img');
    var vals = {
      itemName: S.existing ? 'Restocking · ' + S.existing.in_stock + ' in stock now' : it.name,
      title: S.existing ? 'How many came in?' : 'Which ' + (it.name || 'items').toLowerCase() + ', and how many?',
      style: styleName() || it.name, fullName: fullName() || it.name, sizeLine: line,
      art: styleArt ? styleArt.getAttribute('src') : it.art
    };
    $$('[data-fill]').forEach(function (el) { el.textContent = vals[el.dataset.fill] || ''; });
    $$('[data-fill-src]').forEach(function (el) { if (vals.art) el.src = vals.art; });
  }

  function addChip(c) {
    var have = $$('#csColors [data-color]').filter(function (x) { return x.dataset.color.toLowerCase() === c.toLowerCase(); })[0];
    if (have) return have.dataset.color;
    var b = document.createElement('button');
    b.type = 'button'; b.className = 'cs-chip'; b.dataset.color = c; b.setAttribute('aria-pressed', 'false');
    b.innerHTML = '<i></i>' + esc(c); b.querySelector('i').style.background = sw(c);
    $('#csColors').appendChild(b);
    return c;
  }
  function useColor(c) { c = addChip(c); if (S.colors.indexOf(c) < 0) S.colors.push(c); return c; }

  function renderColors() {
    $$('#csColors [data-color]').forEach(function (x) {
      var on = S.colors.indexOf(x.dataset.color) >= 0;
      x.classList.toggle('sel', on); x.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    var tabs = $('#csTabs'); tabs.innerHTML = '';
    tabs.hidden = S.colors.length < 2;
    S.colors.forEach(function (c) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'cs-tab' + (c === S.active ? ' on' : ''); b.dataset.tab = c;
      b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', c === S.active ? 'true' : 'false');
      b.innerHTML = '<i></i>' + esc(c) + ' <b>' + countFor(c) + '</b>';
      b.querySelector('i').style.background = sw(c);
      tabs.appendChild(b);
    });
    $('#csCopy').hidden = S.colors.length < 2;
    $('#csSizeText').textContent = (sizes()[0] ? 'Sizes' : 'How many') + (S.active ? ' in ' + S.active : '');
  }

  function renderSizes() {
    var sb = $('#csSizes'); sb.innerHTML = '';
    sizes().forEach(function (sz) {
      var v = S.qty[K(S.active, sz)] || 0, have = onHand(S.active, sz);
      var row = document.createElement('div');
      row.className = 'cs-size' + (v > 0 ? ' has' : '');
      var name = (sz ? ' size ' + esc(sz) : '') + (S.active ? ' ' + esc(S.active) : '');
      row.innerHTML = '<span class="lbl"><b>' + (sz ? esc(sz) : 'Qty') + '</b>' + (have != null ? '<span class="has-now">has ' + have + '</span>' : '') + '</span>' +
        '<button type="button" class="cs-pm" data-d="-1" aria-label="One less' + name + '">−</button>' +
        '<input type="number" min="0" step="1" inputmode="numeric" data-size="' + esc(sz) + '" value="' + (v || '') + '" placeholder="0" aria-label="Quantity' + name + '">' +
        '<button type="button" class="cs-pm" data-d="1" aria-label="One more' + name + '">+</button>';
      sb.appendChild(row);
    });
    renderColors();
  }

  function renderStep3() {
    var cols = S.colors.filter(function (c) { return countFor(c) > 0; });
    var box = $('#csPricesBox'), pr = $('#csPrices');
    box.hidden = cols.length < 2; pr.innerHTML = '';
    cols.forEach(function (c) {
      var d = document.createElement('div'); d.className = 'cs-line';
      d.innerHTML = '<i class="cs-swatch"></i><span>' + esc(c) + ' (' + countFor(c) + ')</span><input class="cs-input" inputmode="decimal" data-price-color="' + esc(c) + '" placeholder="Same as above" value="' + esc(S.prices[c] || '') + '" aria-label="Selling price for ' + esc(c) + '">';
      d.querySelector('i').style.background = sw(c);
      pr.appendChild(d);
    });
    var rs = rows();
    if (S.pendingCode && rs.length && !rs.some(hasCode)) {
      S.codes[K(rs[0].color, rs[0].size)] = S.pendingCode; S.pendingCode = ''; rs = rows();
      $('#csCodesBox').open = true;
    }
    var cb = $('#csCodes'); cb.innerHTML = '';
    if (individualLabels()) $('#csCodesBox').open = true;
    rs.forEach(function (r) {
      var d = document.createElement('div'); d.className = 'cs-line';
      var label = [r.color, r.size ? 'size ' + r.size : ''].filter(Boolean).join(' ') || 'Barcode';
      var key = esc(K(r.color, r.size));
      d.innerHTML = '<span>' + esc(label) + ' × ' + r.qty + '</span>' +
        (individualLabels()
          ? '<textarea class="cs-input" rows="3" data-code-key="' + key + '" placeholder="One distinct barcode per line" aria-label="Individual barcodes for ' + esc(label) + '"></textarea>'
          : '<input class="cs-input" inputmode="text" autocomplete="off" data-code-key="' + key + '" placeholder="Code on the label" aria-label="Barcode for ' + esc(label) + '">') +
        '<button type="button" class="cs-scan sm" data-scan-key="' + key + '" aria-label="Scan barcode for ' + esc(label) + '"><i class="bi bi-upc-scan"></i></button>';
      d.querySelector('[data-code-key]').value = S.codes[K(r.color, r.size)] || '';
      cb.appendChild(d);
    });
  }

  function update() {
    fill();
    var n = units();
    if (step === 1) {
      total.textContent = 'Pick an item';
    } else if (step === 2) {
      var it = ITEMS[cat.value] || {styles: []};
      var styleOk = !!S.existing || !it.styles.length || (style.value && (style.value !== '__other' || custom.value.trim()));
      next.disabled = !(n > 0 && styleOk);
      var colourCount = S.colors.filter(function (c) { return countFor(c); }).length;
      total.textContent = n ? n + (n === 1 ? ' item' : ' items') + (colourCount > 1 ? ' · ' + colourCount + ' colours' : '')
        : (styleOk ? 'Tap + to add' : 'Choose a type');
      renderColors();
    } else {
      var sell = num($('#csSell').value), cost = num($('#csCost').value), extra = num($('#csExtra').value), box = $('#csMoney');
      var revenue = 0, priced = true;
      rows().forEach(function (r) {
        var p = r.price ? num(r.price) : sell;
        if (p === null || isNaN(p) || p <= 0) priced = false; else revenue += p * r.qty;
      });
      var costOk = cost === null || (!isNaN(cost) && cost >= 0), extraOk = extra === null || (!isNaN(extra) && extra >= 0);
      var codeError = '', seen = new Set();
      rows().forEach(function (r) {
        var codes = r.barcodes.length ? r.barcodes : (r.barcode ? [r.barcode] : []);
        if (r.barcodes.length && r.barcodes.length !== r.qty) codeError = 'Scan ' + r.qty + ' distinct barcodes for ' + [r.color,r.size].join(' ') + ' (captured ' + r.barcodes.length + ').';
        if (r.barcodes.length && cost === null) codeError = codeError || 'Enter the purchase cost for individually tagged jerseys.';
        codes.forEach(function (code) {
          if (individualLabels() && seen.has(code.toUpperCase())) codeError = 'Duplicate barcode: ' + code + '. Each individual label must be unique.';
          if (r.barcodes.length && (code.length < 3 || code.length > 64)) codeError = 'Individual barcodes must contain 3–64 characters.';
          seen.add(code.toUpperCase());
        });
      });
      var codeNote = $('#csCodeError');
      codeNote.textContent = codeError; codeNote.hidden = !codeError;
      var ok = priced && costOk && extraOk && n > 0 && !codeError;
      save.disabled = !ok;
      total.textContent = n + (n === 1 ? ' item' : ' items') + (priced ? ' · MWK ' + fmt(revenue) : '');
      var k = function (name, txt, cls) { var el = $('[data-kpi="' + name + '"]'); el.textContent = txt; el.className = cls || ''; };
      k('units', String(n));
      k('revenue', priced ? 'MWK ' + fmt(revenue) : '—');
      if (cost === null || !costOk) { k('cost', 'Unknown'); k('profit', 'Unknown'); }
      else {
        var gp = revenue - cost * n;
        k('cost', 'MWK ' + fmt(cost * n + (extraOk && extra ? extra : 0)));
        k('profit', priced ? 'MWK ' + fmt(gp) : '—', priced ? (gp >= 0 ? 'pos' : 'neg') : '');
      }
      if (!priced && (sell === null)) box.textContent = 'Enter the selling price.';
      else if (!priced) box.innerHTML = '<span class="warn">Enter a selling price above zero.</span>';
      else if (!costOk) box.innerHTML = '<span class="warn">Enter a valid cost, or leave it blank.</span>';
      else if (!extraOk) box.innerHTML = '<span class="warn">Enter valid delivery costs, or leave them blank.</span>';
      else if (cost === null) box.innerHTML = 'No cost entered. It stays <strong>unknown</strong>, so profit on these sales is not counted until you add it.';
      else if (sell !== null && sell < cost) box.innerHTML = '<span class="warn">The selling price is below what you paid (MWK ' + fmt(cost - sell) + ' loss each).</span>';
      else box.innerHTML = 'You paid <strong>MWK ' + fmt(cost * n) + '</strong> for ' + n + (extra ? ', plus <strong>MWK ' + fmt(extra) + '</strong> delivery' : '') + '.';
    }
  }

  function go(n, initial) {
    step = n;
    $$('.cs-step').forEach(function (s) { s.classList.toggle('active', +s.dataset.step === n); });
    $$('.cs-steps span').forEach(function (s, i) { s.classList.toggle('on', i < n); });
    back.hidden = n === 1; next.hidden = n !== 2; save.hidden = n !== 3;
    if (n === 2) renderSizes();
    if (n === 3) renderStep3();
    update();
    if (!initial) {
      window.scrollTo({top: 0, behavior: 'smooth'});
      var h = $('.cs-step.active h1'); if (h) { h.setAttribute('tabindex', '-1'); h.focus({preventScroll: true}); }
      try {
        history.replaceState(null, '', n === 1 ? location.pathname
          : (S.existing ? '?product=' + S.existing.id : '?item=' + encodeURIComponent(cat.value)));
      } catch (e) { /* old browsers */ }
    }
  }

  function reset() { S.qty = {}; S.codes = {}; S.prices = {}; S.colors = []; S.active = ''; }

  function chooseItem(value, keep) {
    var it = ITEMS[value]; if (!it) return;
    if (!keep) { S.existing = null; pidEl.value = ''; reset(); }
    if (cat.value !== value && !keep) { style.value = ''; custom.value = ''; }
    cat.value = value;
    $$('.cs-grid .cs-tile').forEach(function (t) { t.classList.toggle('sel', t.dataset.item === value); });
    var box = $('#csStyles'); box.innerHTML = '';
    var isJersey = value === 'jersey' && !S.existing;
    $('#csStyleLabel').textContent = isJersey ? 'Choose a team or jersey type' : 'Type';
    $('#csTeamTools').hidden = !isJersey; $('#csTeamHint').hidden = !isJersey;
    $('#csTeamEmpty').hidden = true; box.classList.toggle('cs-team-grid', isJersey);
    box.setAttribute('aria-label', isJersey ? 'Teams and jersey types' : 'Type');
    $('#csTeamSearch').value = ''; var groupSelect = $('#csTeamGroup');
    groupSelect.innerHTML = '<option value="">All teams</option>';
    if (isJersey) {
      var groups = [];
      it.styles.forEach(function (s) { if (s.group && groups.indexOf(s.group) < 0) groups.push(s.group); });
      groups.forEach(function (g) { var o = document.createElement('option'); o.value = g; o.textContent = g; groupSelect.appendChild(o); });
    }
    it.styles.concat([{name: '__other', art: it.art, group:'Generic jerseys'}]).forEach(function (s) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'cs-tile'; b.dataset.style = s.name; b.dataset.group = s.group || ''; b.dataset.find = [s.name, s.group || ''].concat(s.aliases || []).join(' ').toLowerCase(); b.setAttribute('role', 'option');
      b.innerHTML = '<img src="' + esc(s.art) + '" alt="" width="56" height="56"><span>' +
        esc(s.name === '__other' ? (it.styles.length ? 'Other type' : 'Give it a name') : s.name) + '</span>';
      if (style.value === s.name) b.classList.add('sel');
      b.setAttribute('aria-selected', String(style.value === s.name));
      box.appendChild(b);
    });
    $('#csStyleBox').hidden = !!S.existing || !it.styles.length;
    $('#csBrandBox').hidden = !!S.existing;
    custom.hidden = !!S.existing || style.value !== '__other';
    renderSizes();
  }

  function loadExisting(p) {
    if (!S.existing || S.existing.id !== p.id) reset();
    S.existing = p; pidEl.value = p.id;
    cat.value = ITEMS[p.category] ? p.category : (ITEMS.other ? 'other' : Object.keys(ITEMS)[0]);
    p.variants.forEach(function (v) { if (v.color) useColor(v.color); });
    if (!S.active || S.colors.indexOf(S.active) < 0) S.active = S.colors[0] || '';
    if (p.selling_price && !$('#csSell').value) $('#csSell').value = String(Math.round(Number(p.selling_price)));
    chooseItem(cat.value, true);
    note('#csNote1', ''); $('#csFound').innerHTML = ''; $('#csHave').value = '';
  }

  function bumpVariant(variantId) {
    var v = (S.existing.variants || []).filter(function (x) { return x.id === variantId; })[0];
    if (!v) return 'Found ' + S.existing.name + '.';
    var c = v.color ? useColor(v.color) : '';
    S.active = c;
    setQty(c, v.size, (S.qty[K(c, v.size)] || 0) + 1);
    if (step === 2) renderSizes();
    update();
    return ([c, v.size].filter(Boolean).join(' ') || S.existing.name) + ': ' + S.qty[K(c, v.size)];
  }

  // ------------------------------------------------------------ scanning (shared EmScan engine)
  function say(msg, bad) {
    if (window.EmScan && EmScan.current) EmScan.current.say(msg, bad ? 'bad' : 'ok');
    else note(step === 1 ? '#csNote1' : '#csNote2', msg, bad);
  }
  function applyLookup(code, d) {
    if (d.found) {
      if (S.existing && S.existing.id !== d.product.id && units() > 0) { say('That is ' + d.product.name + '. Save ' + S.existing.name + ' first.', true); return false; }
      if (!S.existing && units() > 0) { say('That is ' + d.product.name + '. Save what you counted first.', true); return false; }
      if (!S.existing || S.existing.id !== d.product.id) { loadExisting(d.product); if (step !== 2) go(2); }
      return d.product.matched_variant_id ? bumpVariant(d.product.matched_variant_id) : 'Found ' + d.product.name + '. Count the sizes.';
    }
    var rs = rows();
    if (!S.existing && step === 2 && rs.length === 1 && !hasCode(rs[0])) {
      S.codes[K(rs[0].color, rs[0].size)] = code;
      return 'Code ' + code + ' will be saved on ' + (fullName() || 'this item') + '.';
    }
    S.pendingCode = code;
    if (step === 1) {
      if (window.EmScan && EmScan.current) EmScan.current.close();
      note('#csNote1', 'New barcode ' + code + '. Pick what it is below; the code is saved with it.');
      return 'New barcode ' + code;
    }
    return 'New code ' + code + '. It goes on the price step under Barcodes.';
  }
  function handleCode(raw) {
    var code = cleanCode(raw);
    if (code.length < 3) return {message: 'That code is too short.', error: true};
    var hit = lookups[code];
    if (hit) {
      var m = applyLookup(code, hit);
      if (!(window.EmScan && EmScan.current) && m) say(m); // USB / typed scans: show it on the page
      return m === false ? {message: 'Not added.', error: true} : {message: m};
    }
    fetch(LOOKUP + '?code=' + encodeURIComponent(code), {credentials: 'same-origin'})
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { lookups[code] = d; var m = applyLookup(code, d); if (m) say(m, m === false); })
      .catch(function () { say('Could not look that code up. Check the connection and try again.', true); });
    return {message: 'Looking up ' + code + '…'};
  }
  function openScanner(onCode, continuous) {
    if (!window.EmScan) { say('The scanner could not load. Type the code instead.', true); return; }
    EmScan.open({mode: 'barcode', continuous: !onCode || !!continuous, title: onCode ? 'Scan the label' : 'Scan clothing',
      hint: onCode ? 'EAN, UPC, Code 128, Code 39, QR or your own code.' : 'Each scan adds one. Same code again adds another.',
      onResult: function (r) { return onCode ? onCode(r.value) : handleCode(r.value); }});
  }
  if (window.EmScan && EmScan.listenWedge) EmScan.listenWedge(function (code) { if (step !== 3) handleCode(code); });

  // ------------------------------------------------------------ events
  document.addEventListener('click', function (e) {
    var t = e.target;
    if (t.closest('[data-scan]') && form.contains(t)) { e.preventDefault(); openScanner(null); return; }
    var sk = t.closest('[data-scan-key]');
    if (sk) {
      var key = sk.dataset.scanKey;
      openScanner(function (v) {
        var code = cleanCode(v);
        if (individualLabels()) {
          var existing = unitCodes(S.codes[key]);
          if (rows().some(function (r) { return r.barcodes.some(function (c) { return c.toUpperCase() === code.toUpperCase(); }); })) return {error:true,message:'Duplicate barcode: ' + code};
          if (existing.length >= S.qty[key]) return {error:true,message:'All labels captured for this colour and size.'};
          if (code.length < 3 || code.length > 64) return {error:true,message:'Invalid barcode.'};
          existing.push(code); S.codes[key] = existing.join('\n');
        } else S.codes[key] = code;
        renderStep3(); update(); return {message:'Captured ' + code};
      }, individualLabels());
      return;
    }
    var f = t.closest('[data-found]');
    if (f) {
      fetch(LOOKUP + '?product_id=' + encodeURIComponent(f.dataset.found), {credentials: 'same-origin'})
        .then(function (r) { return r.json(); })
        .then(function (d) { if (d.found) { loadExisting(d.product); go(2); } else note('#csNote1', d.error || 'Not found.', true); });
      return;
    }
    var it = t.closest('[data-item]');
    if (it && form.contains(it)) { e.preventDefault(); chooseItem(it.dataset.item); go(2); return; }
    var s = t.closest('#csStyles [data-style]');
    if (s) {
      style.value = s.dataset.style;
      $('#csStyles .cs-tile').forEach(function (x) { x.classList.toggle('sel', x === s); x.setAttribute('aria-selected', String(x === s)); });
      custom.hidden = style.value !== '__other';
      if (!custom.hidden) custom.focus();
      update(); return;
    }
    var pm = t.closest('.cs-pm');
    if (pm) {
      var inp = pm.parentNode.querySelector('input');
      var v = Math.max(0, (parseInt(inp.value, 10) || 0) + (+pm.dataset.d));
      inp.value = v || '';
      pm.parentNode.classList.toggle('has', v > 0);
      setQty(S.active, inp.dataset.size, v);
      update(); return;
    }
    var tab = t.closest('[data-tab]');
    if (tab) { S.active = tab.dataset.tab; renderSizes(); update(); return; }
    var c = t.closest('#csColors [data-color]');
    if (c) {
      var name = c.dataset.color, at = S.colors.indexOf(name);
      if (at >= 0) {
        var had = countFor(name);
        if (had && !window.confirm('Remove ' + name + ' and its ' + had + ' items?')) return;
        S.colors.splice(at, 1);
        Object.keys(S.qty).forEach(function (k) { if (k.split(SEP)[0] === name) delete S.qty[k]; });
        if (S.active === name) S.active = S.colors[0] || '';
      } else {
        if (!S.colors.length) {
          // counts made before any colour was picked belong to the first colour chosen
          Object.keys(S.qty).forEach(function (k) {
            var p = k.split(SEP);
            if (!p[0]) { S.qty[K(name, p[1])] = S.qty[k]; if (S.codes[k]) { S.codes[K(name, p[1])] = S.codes[k]; delete S.codes[k]; } delete S.qty[k]; }
          });
        }
        S.colors.push(name); S.active = name;
      }
      renderSizes(); update(); return;
    }
    if (t.closest('#csCopy')) {
      sizes().forEach(function (z) {
        var n = S.qty[K(S.active, z)] || 0;
        S.colors.forEach(function (c2) { if (c2 !== S.active) setQty(c2, z, n); });
      });
      renderSizes(); update(); return;
    }
    var g = t.closest('[data-go]');
    if (g) go(+g.dataset.go);
  });

  var findT;
  $('#csHave').addEventListener('input', function () {
    var q = this.value.trim(); clearTimeout(findT);
    if (q.length < 2) { $('#csFound').innerHTML = ''; return; }
    findT = setTimeout(function () {
      fetch(LOOKUP + '?q=' + encodeURIComponent(q), {credentials: 'same-origin'})
        .then(function (r) { return r.json(); })
        .then(function (d) {
          var box = $('#csFound'); box.innerHTML = '';
          (d.results || []).forEach(function (p) {
            var b = document.createElement('button'); b.type = 'button'; b.dataset.found = p.id;
            b.innerHTML = '<i class="bi bi-arrow-repeat"></i><span>' + esc(p.name) + '<small>' + esc(p.brand || p.category) + '</small></span>';
            box.appendChild(b);
          });
          if (!(d.results || []).length) box.innerHTML = '<p class="cs-hint">Nothing you sell is called that. Press Enter if it is a barcode, or pick it below to add it.</p>';
        });
    }, 220);
  });
  $('#csHave').addEventListener('keydown', function (e) {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    var v = this.value.trim(), first = $('#csFound [data-found]');
    if (/^\S{3,}$/.test(v) && (/\d/.test(v) || !first)) handleCode(v); // a typed or scanned barcode / SKU
    else if (first) first.click();
  });
  function filterTeams() {
    if (cat.value !== 'jersey' || S.existing) return;
    var q = $('#csTeamSearch').value.trim().toLowerCase(), group = $('#csTeamGroup').value, count = 0;
    $('#csStyles .cs-tile').forEach(function (t) {
      var match = t.dataset.style === '__other' || ((!group || t.dataset.group === group) &&
        q.split(/\s+/).every(function (word) { return t.dataset.find.indexOf(word) >= 0; }));
      t.hidden = !match;
      if (match && t.dataset.style !== '__other') count++;
    });
    $('#csTeamEmpty').hidden = count > 0;
  }
  $('#csTeamSearch').addEventListener('input', filterTeams);
  $('#csTeamGroup').addEventListener('change', filterTeams);
  $('#csTeamSearch').addEventListener('keydown', function(e) {
    if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); var first = $('#csStyles .cs-tile').find(function(t){return !t.hidden && t.dataset.style !== '__other';}); if(first) first.click(); }
  });
  $('#csFind').addEventListener('input', function () {
    var q = this.value.trim().toLowerCase(), any = false;
    $$('.cs-group').forEach(function (grp) {
      var shown = 0;
      $$('.cs-tile', grp).forEach(function (t) { var ok = !q || t.dataset.find.indexOf(q) > -1; t.hidden = !ok; if (ok) shown++; });
      grp.hidden = !shown; if (shown) any = true;
    });
    $('#csNone').style.display = any ? 'none' : 'block';
  });
  $('#csFind').addEventListener('keydown', function (e) {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    var first = $$('.cs-grid .cs-tile').filter(function (t) { return !t.hidden; })[0];
    if (first) first.click();
  });
  form.addEventListener('input', function (e) {
    var t = e.target;
    if (t.matches('#csSizes input')) {
      var v = parseInt(t.value, 10) || 0;
      if (v < 0) { t.value = ''; v = 0; }
      t.parentNode.classList.toggle('has', v > 0);
      setQty(S.active, t.dataset.size, v);
    } else if (t.dataset.priceColor) {
      S.prices[t.dataset.priceColor] = t.value.trim();
    } else if (t.dataset.codeKey) {
      S.codes[t.dataset.codeKey] = individualLabels() ? t.value : cleanCode(t.value);
    }
    update();
  });
  next.addEventListener('click', function () { if (!next.disabled) { go(3); $('#csSell').focus(); } });
  back.addEventListener('click', function () { go(step - 1); });
  form.addEventListener('keydown', function (e) {
    var t = e.target;
    if (e.key !== 'Enter' || t.tagName !== 'INPUT') return;
    if (step === 2 && t.id !== 'csHave') { e.preventDefault(); next.click(); }
    if (step === 3 && t.dataset.codeKey) e.preventDefault(); // scanners press Enter after the code
  });
  form.addEventListener('submit', function (e) {
    update();
    if (step !== 3 || save.disabled || form.dataset.sent) { e.preventDefault(); return; }
    $('#csRows').value = JSON.stringify(rows());
    form.dataset.sent = '1'; save.disabled = true; save.textContent = 'Saving…';
  });

  // ------------------------------------------------------------ start
  var qs = new URLSearchParams(location.search);
  var saved = null;
  try { saved = $('#csRows').value ? JSON.parse($('#csRows').value) : null; } catch (e) { saved = null; }
  if (EXISTING) loadExisting(EXISTING);
  var start = cat.value || qs.get('item');
  if (saved && saved.length && (EXISTING || ITEMS[start])) {
    // a refused save comes back with everything that was counted
    if (!EXISTING) chooseItem(start, true);
    saved.forEach(function (r) {
      var c = r.color ? useColor(r.color) : '';
      setQty(c, r.size || '', +r.qty || 0);
      if (r.barcodes && r.barcodes.length) S.codes[K(c, r.size)] = r.barcodes.join('\n');
      else if (r.barcode) S.codes[K(c, r.size)] = cleanCode(r.barcode);
      if (r.price) S.prices[c] = String(r.price);
    });
    S.active = S.colors[0] || '';
    go(3, true);
  } else if (EXISTING) {
    go(2, true);
  } else if (start && ITEMS[start]) {
    chooseItem(start, true); go(2, true);
  } else {
    go(1, true);
    if (qs.get('restock')) $('#csHave').focus();
    if (qs.get('scan')) setTimeout(function () { openScanner(null); }, 250);
  }
})();
