/* Add product: Pick item -> Set prices -> Done (General Store, shared catalog on).
 * Browsing only reads; the one write is Save. Stale item requests are cancelled when the
 * department, search or filter changes; a failed request offers Retry. */
(function () {
  "use strict";
  var root = document.getElementById("pa");
  if (!root) return;
  var D = root.dataset;
  var $ = function (id) { return document.getElementById(id); };
  var csrf = (root.querySelector("input[name=csrfmiddlewaretoken]") || {}).value || "";
  var CUR = D.currency || "MWK";

  var S = {
    dept: null, collection: "", group: "", q: "", offset: 0, ctrl: null, req: 0,
    item: null, opts: null, attrs: {}, more: {}, unit: "", match: null, token: "", custom: false,
    customLabel: "", jerseyTemplate: null, lastLoad: null, saved: parseInt(D.saved || "0", 10) || 0, product: null,
    matchCtrl: null, saving: false
  };
  // Release updates wait while prices are being entered or a save is in flight.
  if (window.EmajinetWork) EmajinetWork.watch("add-product", function () {
    return S.saving || (!$("paPrice").hidden && !!($("paCost").value || $("paSell").value || $("paOpenQty").value));
  });

  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text != null) e.textContent = text;
    return e;
  }
  function show(id, on) { $(id).hidden = !on; }
  function step(name) {
    ["paDept", "paPick", "paPrice", "paDone"].forEach(function (id) { show(id, false); });
    show({ dept: "paDept", pick: "paPick", price: "paPrice", done: "paDone" }[name], true);
    var order = ["pick", "price", "done"], at = order.indexOf(name === "dept" ? "pick" : name);
    root.querySelectorAll(".pa-prog li").forEach(function (li, i) {
      li.classList.toggle("on", i === at); li.classList.toggle("done", i < at);
    });
    renderSummary(name);
    window.scrollTo({ top: Math.max(0, root.getBoundingClientRect().top + window.scrollY - 70), behavior: "smooth" });
  }
  function money(n) {
    var s = Math.round(Math.abs(n)).toLocaleString("en-US");
    return (n < 0 ? "-" : "") + (CUR === "MWK" ? "K" + s : CUR + " " + s);
  }
  function num(v) {
    v = String(v || "").replace(/[,\sK]/g, "").replace(/^MWK/i, "");
    if (v === "" || !/^\d*\.?\d+$/.test(v)) return null;
    return parseFloat(v);
  }
  function newToken() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 10); }
  function netError(on, retry) { show("paNetErr", on); S.retry = retry || null; }
  $("paRetry").addEventListener("click", function () { netError(false); if (S.retry) S.retry(); });

  // ------------------------------------------------------------------ summary
  function renderSummary(name) {
    var box = $("paSum"); box.innerHTML = "";
    if (!S.dept || name === "dept") return;
    var p = el("span", { class: "pa-pill" });
    p.appendChild(el("span", {}, S.dept.name));
    var b = el("button", { type: "button" }, "Change department");
    b.addEventListener("click", function () { S.dept = null; S.collection = ""; step("dept"); });
    p.appendChild(b); box.appendChild(p);
    if (S.collection === "jerseys" && name !== "pick") {
      var c = el("span", { class: "pa-pill" }); c.appendChild(el("span", {}, "Football jerseys"));
      box.appendChild(c);
    }
  }

  // ------------------------------------------------------------------ departments
  function chooseDept(d) {
    S.dept = d; S.collection = d.jerseyFirst ? "jerseys" : ""; S.group = ""; S.q = ""; $("paQ").value = "";
    openPick();
  }
  function enableDept(id) {
    var fd = new FormData(); fd.append("dept_id", id);
    return fetch(D.enableUrl, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf }, body: fd })
      .then(function (r) { if (!r.ok) throw new Error("enable"); return r.json(); });
  }
  root.querySelectorAll(".pa-dept").forEach(function (b) {
    b.addEventListener("click", function () {
      var d = { id: b.dataset.dept, name: b.dataset.name, enabled: b.dataset.enabled === "1", jerseyFirst: false };
      if (d.enabled) return chooseDept(d);
      b.disabled = true;
      enableDept(d.id).then(function () { d.enabled = true; b.dataset.enabled = "1"; chooseDept(d); })
        .catch(function () { netError(true, function () { b.click(); }); })
        .finally(function () { b.disabled = false; });
    });
  });

  // ------------------------------------------------------------------ pick
  function openPick() {
    step("pick");
    var jer = S.collection === "jerseys", ph = S.collection === "phones", laptop = S.collection === "laptops";
    $("paPickTitle").textContent = jer ? "Pick a jersey" : ph ? "Pick a phone" : laptop ? "Pick a laptop" : S.dept.name;
    $("paQ").placeholder = jer ? "Search teams, e.g. Bullets" : (ph || laptop) ? "Search brand, model or memory" : "Search " + S.dept.name.toLowerCase();
    show("paGroups", jer);
    show("paBrands", false);
    show("paBackAll", !!S.collection);
    root.querySelectorAll("#paGroups .pa-chip").forEach(function (c) { c.setAttribute("aria-pressed", String(c.dataset.group === S.group)); });
    loadItems(true);
  }
  $("paBackAll").addEventListener("click", function () { S.collection = ""; S.group = ""; S.q = ""; $("paQ").value = ""; openPick(); });
  root.querySelectorAll("#paGroups .pa-chip").forEach(function (c) {
    c.addEventListener("click", function () { S.group = c.dataset.group; openPick(); });
  });
  var qTimer = null;
  $("paQ").addEventListener("input", function () {
    clearTimeout(qTimer);
    qTimer = setTimeout(function () { S.q = $("paQ").value.trim(); loadItems(true); }, 200);
  });

  function skeleton() {
    var g = $("paGrid"); g.innerHTML = "";
    for (var i = 0; i < 8; i++) g.appendChild(el("div", { class: "pa-skel", "aria-hidden": "true" }));
  }
  function loadItems(reset) {
    if (!S.dept) return;
    if (reset) { S.offset = 0; skeleton(); }
    if (S.ctrl) S.ctrl.abort();
    var ctrl = window.AbortController ? new AbortController() : null; S.ctrl = ctrl;
    var my = ++S.req, dept = S.dept.id;
    var url = D.itemsUrl + "?dept=" + encodeURIComponent(dept) + "&q=" + encodeURIComponent(S.q) +
      "&collection=" + encodeURIComponent(S.collection) + "&group=" + encodeURIComponent(S.group) +
      "&offset=" + S.offset + "&limit=8";
    S.lastLoad = function () { loadItems(reset); };
    fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" }, signal: ctrl ? ctrl.signal : undefined })
      .then(function (r) { if (!r.ok) throw new Error("items " + r.status); return r.json(); })
      .then(function (data) {
        if (my !== S.req || !S.dept || S.dept.id !== dept) return; // a newer request owns the grid
        if (reset && data.brands && data.brands.length) {
          var brands = $("paBrands");
          brands.replaceChildren();
          [""].concat(data.brands).forEach(function (brand) {
            var chip = el("button", {type: "button", class: "pa-chip", "aria-pressed": String(S.group === brand)}, brand || "All brands");
            chip.addEventListener("click", function () { S.group = brand; loadItems(true); });
            brands.appendChild(chip);
          });
          show("paBrands", true);
        }
        netError(false); renderItems(data.items || [], !reset, data.has_more);
      })
      .catch(function (e) { if (e && e.name === "AbortError") return; if (my === S.req) netError(true, S.lastLoad); });
  }
  function renderItems(items, append, more) {
    var g = $("paGrid");
    if (!append) g.innerHTML = "";
    var own = g.querySelector(".pa-item--own"); if (own) own.remove();
    items.forEach(function (it) {
      if (it.kind === "team" && it.template_id) S.jerseyTemplate = it.template_id;
      var b = el("button", { type: "button", class: "pa-item", "data-key": it.key, "data-testid": "item" });
      if (it.recent) b.appendChild(el("small", {}, "Yours"));
      if (it.picture) b.appendChild(el("img", { src: it.picture, alt: "", loading: "lazy", width: "56", height: "56" }));
      b.appendChild(el("span", {}, it.name));
      if (it.detail) b.appendChild(el("div", {class:"spec"}, it.detail));
      b.addEventListener("click", function () { onItem(it, b); });
      g.appendChild(b);
    });
    if (!g.children.length) g.appendChild(el("p", { class: "pa-note", style: "grid-column:1/-1" },
      S.q ? "Nothing called “" + S.q + "” here yet." : "No suggestions for this department yet."));
    var jer = S.collection === "jerseys";
    var o = el("button", { type: "button", class: "pa-item pa-item--own", "data-testid": jer ? "other-team" : "add-own" });
    o.appendChild(el("b", { "aria-hidden": "true" }, "+")); o.appendChild(el("span", {}, jer ? "Other team" : "Add my own"));
    o.addEventListener("click", function () { onCustom(jer); });
    g.appendChild(o);
    $("paMore").hidden = !more;
  }
  $("paMore").addEventListener("click", function () { S.offset += 8; loadItems(false); });

  function onItem(it, btn) {
    if (it.kind === "collection") { S.collection = it.preset.collection; S.group = ""; S.q = ""; $("paQ").value = ""; return openPick(); }
    root.querySelectorAll(".pa-item.is-picked").forEach(function (x) { x.classList.remove("is-picked"); });
    if (btn) btn.classList.add("is-picked");
    S.custom = false; S.item = it; startPrice();
  }
  function onCustom(team) {
    S.custom = true;
    S.customLabel = team ? "Team name" : "Item name";
    S.item = { key: "custom", name: team ? "Other team jersey" : "Your own item", picture: team ? "/static/img/assets/jerseys/_blank.svg" : "",
      kind: team ? "team" : "custom", template_id: team ? S.jerseyTemplate : null, preset: {} };
    startPrice();
  }

  // ------------------------------------------------------------------ price
  function startPrice() {
    S.attrs = {}; S.more = {}; S.unit = ""; S.match = null; S.opts = null; S.token = newToken();
    ["paCost", "paSell", "paOpenQty", "paBrand", "paSku", "paSupplier", "paReorder", "paNotes", "paCustomName"].forEach(function (id) { $(id).value = ""; });
    if (S.item.preset && S.item.preset.brand) $("paBrand").value = S.item.preset.brand;
    clearErrors(); show("paSaveErr", false); show("paMatch", false); show("paBelow", false); show("paProfit", false);
    $("paOpening").open = false;
    if (S.item.picture) $("paItemImg").src = S.item.picture;
    else $("paItemImg").removeAttribute("src");
    $("paItemImg").hidden = !S.item.picture;
    $("paItemName").textContent = S.item.name;
    $("paItemDept").textContent = S.dept.name;
    show("paCustom", S.custom); $("paCustomLabel").textContent = S.customLabel;
    $("paQuick").innerHTML = ""; $("paUnits").innerHTML = ""; $("paMoreBox").innerHTML = ""; show("paMoreOpts", false);
    $("paSave").textContent = "Save product"; $("paSave").disabled = false;
    step("price");
    refreshMatch(true);
  }
  $("paChange").addEventListener("click", function () { openPick(); });

  function presetNow() {
    var p = Object.assign({}, S.item.preset || {});
    if (S.custom && S.item.kind === "team") { var t = $("paCustomName").value.trim(); if (t) p.team = t; }
    return p;
  }
  // Items without a catalog template (own items, department suggestions) are saved by name.
  function plainName() {
    if (S.item.template_id) return "";
    return S.custom ? $("paCustomName").value.trim() : S.item.name;
  }
  function refreshMatch(first) {
    if (S.matchCtrl) S.matchCtrl.abort();
    var ctrl = window.AbortController ? new AbortController() : null; S.matchCtrl = ctrl;
    var tid = S.item.template_id || "";
    var url = D.matchUrl + "?template=" + tid + "&preset=" + encodeURIComponent(JSON.stringify(presetNow())) +
      "&attrs=" + encodeURIComponent(JSON.stringify(Object.assign({}, S.attrs, S.more))) +
      (plainName() ? "&name=" + encodeURIComponent(plainName()) : "");
    fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" }, signal: ctrl ? ctrl.signal : undefined })
      .then(function (r) { if (!r.ok) throw new Error("match"); return r.json(); })
      .then(function (d) {
        netError(false);
        if (first) { S.opts = d.options; renderOptions(); focusFirst(); }
        if (!(S.custom && !$("paCustomName").value.trim())) $("paItemName").textContent = d.name || S.item.name;
        setMatch(d.match);
      })
      .catch(function (e) { if (e && e.name === "AbortError") return; netError(true, function () { refreshMatch(first); }); });
  }
  function chipGroup(label, key, options, store, testid) {
    var wrap = el("div", { class: "pa-opt" }); wrap.appendChild(el("span", {}, label));
    var row = el("div", { class: "pa-filters", role: "group", "aria-label": label, "data-testid": testid || "" });
    options.forEach(function (o) {
      var c = el("button", { type: "button", class: "pa-chip", "aria-pressed": String(store[key] === o) }, o);
      c.addEventListener("click", function () {
        store[key] = store[key] === o ? "" : o;
        if (!store[key]) delete store[key];
        row.querySelectorAll(".pa-chip").forEach(function (x) { x.setAttribute("aria-pressed", String(store[key] === x.textContent)); });
        refreshMatch(false);
      });
      row.appendChild(c);
    });
    wrap.appendChild(row); return wrap;
  }
  function renderOptions() {
    var o = S.opts || { quick: [], more: [], units: [] };
    o.quick.forEach(function (q) { $("paQuick").appendChild(chipGroup(q.label, q.key, q.options, S.attrs, "opt-" + q.key)); });
    S.unit = o.default_unit || "pcs";
    if (o.units && o.units.length) {
      var wrap = el("div", { class: "pa-opt" }); wrap.appendChild(el("span", {}, "Sold by"));
      var row = el("div", { class: "pa-filters", role: "group", "aria-label": "Sold by" });
      o.units.forEach(function (u) {
        var c = el("button", { type: "button", class: "pa-chip", "aria-pressed": String(S.unit === u.code) }, u.label);
        c.addEventListener("click", function () {
          S.unit = u.code; row.querySelectorAll(".pa-chip").forEach(function (x) { x.setAttribute("aria-pressed", "false"); });
          c.setAttribute("aria-pressed", "true");
        });
        row.appendChild(c);
      });
      wrap.appendChild(row); $("paUnits").appendChild(wrap);
    }
    var mb = $("paMoreBox");
    o.more.forEach(function (m) {
      if (m.options.length) { mb.appendChild(chipGroup(m.label, m.key, m.options, S.more)); }
      else {
        var f = el("div", { class: "pa-fields" }), l = el("label", { class: "wide" }, m.label);
        var i = el("input", { maxlength: "80", autocomplete: "off", "data-more": m.key });
        i.addEventListener("change", function () { if (i.value.trim()) S.more[m.key] = i.value.trim(); else delete S.more[m.key]; refreshMatch(false); });
        l.appendChild(i); f.appendChild(l); mb.appendChild(f);
      }
    });
    show("paMoreOpts", o.more.length > 0);
    var service = !!o.service;
    show("paCostBox", !service);
    $("paSellLabel").textContent = service ? "Service fee" : "Selling price";
    show("paOpening", !service && !o.serial);
    $("paProfitLabel").textContent = "Gross profit per " + (S.item.kind === "team" ? "jersey" : "item");
  }
  function focusFirst() {
    var c = $("paCost"), s = $("paSell");
    if (S.custom && !$("paCustomName").value) return $("paCustomName").focus();
    var target = (!$("paCostBox").hidden && !c.value) ? c : (!s.value ? s : null);
    if (target) target.focus({ preventScroll: true });
  }
  $("paCustomName").addEventListener("input", function () { clearTimeout(qTimer); qTimer = setTimeout(function () { refreshMatch(false); }, 250); });

  function setMatch(m) {
    S.match = m;
    show("paMatch", !!m);
    if (m) {
      $("paMatchName").textContent = m.name;
      $("paMatchStock").href = m.stock_in_url;
      if (!$("paCost").value && Number(m.cost)) $("paCost").value = Math.round(Number(m.cost));
      if (!$("paSell").value && Number(m.sell)) $("paSell").value = Math.round(Number(m.sell));
      $("paSave").textContent = "Update prices";
      updateProfit();
    } else { $("paSave").textContent = "Save product"; }
  }

  function updateProfit() {
    var service = !$("paCostBox").hidden ? false : true;
    var c = num($("paCost").value), s = num($("paSell").value);
    if (service || c === null || s === null || s <= 0 || c <= 0) { show("paProfit", false); show("paBelow", false); return; }
    var p = s - c, m = Math.round((p / s) * 100);
    $("paProfitVal").textContent = money(p) + " · " + m + "%";
    $("paProfit").classList.toggle("is-neg", p < 0);
    show("paProfit", true); show("paBelow", s < c);
  }
  $("paCost").addEventListener("input", updateProfit);
  $("paSell").addEventListener("input", updateProfit);

  function clearErrors() {
    ["paErrCost", "paErrSell", "paErrName", "paErrOpening"].forEach(function (id) { $(id).textContent = ""; });
    $("paCostBox").classList.remove("has-err"); $("paSellBox").classList.remove("has-err");
  }
  function showErrors(errs) {
    clearErrors();
    var map = { cost: ["paErrCost", "paCostBox"], sell: ["paErrSell", "paSellBox"], name: ["paErrName"], opening: ["paErrOpening"] };
    var other = [];
    Object.keys(errs).forEach(function (k) {
      if (map[k]) { $(map[k][0]).textContent = errs[k]; if (map[k][1]) $(map[k][1]).classList.add("has-err"); if (k === "opening") $("paOpening").open = true; }
      else other.push(errs[k]);
    });
    $("paSaveErr").textContent = other.join(" "); show("paSaveErr", other.length > 0);
    var first = errs.name ? $("paCustomName") : errs.cost ? $("paCost") : errs.sell ? $("paSell") : null;
    if (first) first.focus();
  }

  function save() {
    if (S.saving) return;
    clearErrors(); show("paSaveErr", false);
    if (S.custom && !$("paCustomName").value.trim()) return showErrors({ name: S.item.kind === "team" ? "Type the team name." : "Type the item name." });
    S.saving = true; $("paSave").disabled = true;
    var go = function () {
      var fd = new FormData();
      var more = Object.assign({}, S.more);
      if ($("paBrand").value.trim()) more.brand = $("paBrand").value.trim();
      fd.append("dept", S.dept.id); fd.append("template", S.item.template_id || "");
      fd.append("preset", JSON.stringify(presetNow()));
      fd.append("attrs", JSON.stringify(S.attrs)); fd.append("more", JSON.stringify(more));
      fd.append("unit", S.unit || ""); fd.append("cost", $("paCost").value); fd.append("sell", $("paSell").value);
      fd.append("opening", $("paOpenQty").value); fd.append("sku", $("paSku").value); fd.append("supplier", $("paSupplier").value);
      fd.append("reorder", $("paReorder").value); fd.append("notes", $("paNotes").value); fd.append("token", S.token);
      if (plainName()) fd.append("name", plainName());
      if (S.match) fd.append("update", S.match.id);
      return fetch(D.saveUrl, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf, Accept: "application/json" }, body: fd })
        .then(function (r) { return r.json().then(function (d) { return { status: r.status, d: d }; }); });
    };
    var pre = S.dept.enabled ? Promise.resolve() : enableDept(S.dept.id).then(function () { S.dept.enabled = true; });
    pre.then(go).then(function (res) {
      var d = res.d;
      if (d && d.ok === false && d.fields) return showErrors(d.fields);
      if (!d.ok) throw new Error("save");
      if (d.exists) { setMatch(d.product); S.token = newToken(); return; }
      S.token = newToken(); done(d);
    }).catch(function () {
      $("paSaveErr").textContent = "Not saved. Your choices and prices are still here, so press Save again.";
      show("paSaveErr", true);
    }).finally(function () { S.saving = false; $("paSave").disabled = false; });
  }
  $("paSave").addEventListener("click", save);

  // ------------------------------------------------------------------ done
  function done(d) {
    S.product = d.product; S.saved = d.saved_count || S.saved;
    $("paDoneTitle").textContent = d.product.name + (d.created ? " saved" : " prices updated");
    var c = num(d.product.cost), s = num(d.product.sell);
    $("paDoneSub").textContent = (s ? "Selling at " + money(s) : "") + (c && s ? " · profit " + money(s - c) + " each" : "") +
      (d.product.serial ? ". Record IMEIs or serials when you stock in." : "");
    var sl = $("paStockIn"); sl.href = d.product.stock_in_url;
    sl.textContent = D.fromStockIn === "1" ? "Continue stock in" : "Stock in";
    $("paCount").textContent = S.saved + (S.saved === 1 ? " product" : " products") + " added this session";
    show("paCount", S.saved > 0);
    var sizeOpt = (S.opts && S.opts.quick || []).filter(function (q) { return q.key === "size"; })[0];
    var chips = $("paSizeChips"); chips.innerHTML = ""; $("paSizeMsg").hidden = true;
    var chosen = {};
    if (d.created && sizeOpt && S.attrs.size) {
      sizeOpt.options.forEach(function (o) {
        if (o === S.attrs.size) return;
        var c = el("button", { type: "button", class: "pa-chip", "aria-pressed": "false" }, o);
        c.addEventListener("click", function () {
          chosen[o] = !chosen[o]; c.setAttribute("aria-pressed", String(!!chosen[o]));
          $("paSizeSave").disabled = !Object.keys(chosen).some(function (k) { return chosen[k]; });
        });
        chips.appendChild(c);
      });
      $("paSizeSave").disabled = true;
      $("paSizeSave").onclick = function () {
        var sizes = Object.keys(chosen).filter(function (k) { return chosen[k]; });
        var fd = new FormData(); fd.append("product", d.product.id); fd.append("sizes", JSON.stringify(sizes));
        $("paSizeSave").disabled = true;
        fetch(D.sizesUrl, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf }, body: fd })
          .then(function (r) { return r.json(); })
          .then(function (r) {
            var names = (r.created || []).map(function (p) { return p.name; });
            $("paSizeMsg").textContent = names.length ? "Added " + names.join(", ") + "." : "Those sizes were already in your products.";
            $("paSizeMsg").hidden = false; chips.innerHTML = "";
            S.saved = r.saved_count || S.saved;
            $("paCount").textContent = S.saved + " products added this session"; show("paCount", true);
          })
          .catch(function () { $("paSizeMsg").textContent = "Not added. Try again."; $("paSizeMsg").hidden = false; $("paSizeSave").disabled = false; });
      };
      show("paSizes", true);
    } else show("paSizes", false);
    step("done");
  }
  $("paAnother").addEventListener("click", function () { S.item = null; openPick(); });

  // ------------------------------------------------------------------ start
  if (D.startDept) {
    chooseDept({ id: D.startDept, name: D.startDeptName, enabled: D.startEnabled === "1", jerseyFirst: D.jerseyFirst === "1" });
  } else {
    step("dept");
  }
})();
