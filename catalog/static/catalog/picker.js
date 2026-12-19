/* Emajinet shared catalog picker. One component for every product form.
 *
 * <div data-catalog-picker
 *      data-search-url="/catalog/api/search/" data-use-url="/catalog/api/template/0/use/"
 *      data-contribute-url="/catalog/api/contribute/"
 *      data-fill-name="#product-name" data-fill-brand="[name=brand]" data-fill-unit="#unit_select"></div>
 *
 * Fills only the fields named; the merchant still types their own quantity, cost and price.
 * Fires a "catalog:pick" event on the element with the template payload.
 */
(function () {
  "use strict";
  var UNIT_MAP = { piece: ["pcs", "piece", "unit", "each"], kg: ["kg"], litre: ["l", "litre", "ltr"],
    metre: ["m", "metre"], packet: ["pkt", "packet", "pack"], box: ["box"], bag: ["bag"], bottle: ["btl", "bottle"],
    dozen: ["dozen", "doz"], pair: ["pair"], set: ["set"], ream: ["ream"], roll: ["roll"], tin: ["tin"],
    carton: ["ctn", "carton"], crate: ["crate"], tray: ["tray"], can: ["can"] };

  function csrf() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (m) return decodeURIComponent(m[1]);
    var i = document.querySelector("input[name=csrfmiddlewaretoken]");
    return i ? i.value : "";
  }
  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text != null) e.textContent = text;
    return e;
  }
  function q(sel) { return sel ? document.querySelector(sel) : null; }
  function setVal(input, v) {
    if (!input || v == null || v === "") return;
    input.value = v;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }
  function setUnit(select, code) {
    if (!select || !code) return;
    var wanted = [code].concat(UNIT_MAP[code] || []);
    for (var i = 0; i < select.options.length; i++) {
      var o = select.options[i], v = (o.value || "").toLowerCase(), t = (o.textContent || "").toLowerCase();
      if (wanted.indexOf(v) >= 0 || wanted.some(function (w) { return t === w || t.indexOf(w + " ") === 0 || t.indexOf("(" + w + ")") >= 0; })) {
        select.value = o.value; select.dispatchEvent(new Event("change", { bubbles: true })); return;
      }
    }
  }

  function Picker(root) {
    var d = root.dataset, timer = null, offset = 0, lastQ = null, picked = null;
    root.classList.add("ecp");
    var box = el("div", { class: "ecp-box" });
    var input = el("input", { type: "search", class: "form-control ecp-input", placeholder: d.placeholder ||
      "Find it in the Emajinet catalog: A4 paper, 15W-40, Honda Fit brake pads...", "aria-label": "Search the catalog",
      autocomplete: "off" });
    var list = el("div", { class: "ecp-list", role: "listbox", hidden: "" });
    var attrsBox = el("div", { class: "ecp-attrs", hidden: "" });
    box.appendChild(input); box.appendChild(list); root.appendChild(box); root.appendChild(attrsBox);

    function render(rows, append, hasMore) {
      if (!append) list.innerHTML = "";
      rows.forEach(function (t) {
        var b = el("button", { type: "button", class: "ecp-item", role: "option" });
        var img = el("img", { src: t.picture, alt: "", width: "32", height: "32", loading: "lazy" });
        var tx = el("span", { class: "ecp-tx" });
        tx.appendChild(el("b", {}, t.name));
        tx.appendChild(el("small", {}, t.path.join(" › ") + (t.brand ? " · " + t.brand : "") + (t.kind === "service" ? " · service" : "")));
        b.appendChild(img); b.appendChild(tx);
        b.addEventListener("click", function () { choose(t); });
        list.appendChild(b);
      });
      var old = list.querySelector(".ecp-more"); if (old) old.remove();
      if (hasMore) {
        var more = el("button", { type: "button", class: "ecp-more" }, "Show more");
        more.addEventListener("click", function () { offset += 20; fetchRows(lastQ, true); });
        list.appendChild(more);
      }
      if (!list.children.length || (!append && !rows.length)) {
        list.innerHTML = "";
        list.appendChild(el("div", { class: "ecp-empty" }, "Not in the catalog yet. Type your own name below; "));
        if (d.contributeUrl && lastQ) {
          var s = el("button", { type: "button", class: "ecp-suggest" }, "suggest “" + lastQ + "” to Emajinet");
          s.addEventListener("click", function () { suggest(lastQ, s); });
          list.firstChild.appendChild(s);
        }
      }
      list.hidden = false;
    }
    function fetchRows(text, append) {
      var url = (d.searchUrl || "/catalog/api/search/") + "?limit=20&offset=" + offset + "&q=" + encodeURIComponent(text || "") +
        (d.department ? "&department=" + encodeURIComponent(d.department) : "") + (d.kind ? "&kind=" + d.kind : "");
      fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.ok ? r.json() : { results: [] }; })
        .then(function (data) { render(data.results || [], append, data.has_more); })
        .catch(function () {});
    }
    function suggest(name, btn) {
      var fd = new FormData(); fd.append("name", name); fd.append("department", d.department || "");
      fetch(d.contributeUrl, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf() }, body: fd })
        .then(function (r) { btn.textContent = r.ok ? "Thanks, sent to Emajinet." : "Could not send."; btn.disabled = true; });
    }
    function composeName() {
      if (!picked) return;
      var parts = [picked.name];
      attrsBox.querySelectorAll("select").forEach(function (s) { if (s.value) parts.push(s.value); });
      setVal(q(d.fillName), parts.join(" "));
    }
    function choose(t) {
      picked = t; list.hidden = true; input.value = t.name;
      setVal(q(d.fillName), t.name); setVal(q(d.fillBrand), t.brand); setUnit(q(d.fillUnit), t.default_unit);
      attrsBox.innerHTML = "";
      Object.keys(t.attributes || {}).forEach(function (k) {
        var a = t.attributes[k]; if (!a.options || !a.options.length || a.options.length > 40) return;
        var lab = el("label", { class: "ecp-attr" }); lab.appendChild(el("span", {}, a.label));
        var s = el("select", { class: "form-control", "data-key": k }); s.appendChild(el("option", { value: "" }, "—"));
        a.options.forEach(function (o) { s.appendChild(el("option", { value: o }, o)); });
        s.addEventListener("change", composeName); lab.appendChild(s); attrsBox.appendChild(lab);
      });
      attrsBox.hidden = !attrsBox.children.length;
      if (d.useUrl) fetch(d.useUrl.replace("/0/", "/" + t.id + "/"), { method: "POST", credentials: "same-origin",
        headers: { "X-CSRFToken": csrf() } }).catch(function () {});
      root.dispatchEvent(new CustomEvent("catalog:pick", { detail: t, bubbles: true }));
    }
    input.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(function () { offset = 0; lastQ = input.value.trim(); fetchRows(lastQ, false); }, 220);
    });
    input.addEventListener("focus", function () { if (list.hidden) { offset = 0; lastQ = input.value.trim(); fetchRows(lastQ, false); } });
    document.addEventListener("click", function (e) { if (!root.contains(e.target)) list.hidden = true; });
    input.addEventListener("keydown", function (e) { if (e.key === "Escape") list.hidden = true; });
  }

  function init() { document.querySelectorAll("[data-catalog-picker]").forEach(function (r) { if (!r._ecp) { r._ecp = new Picker(r); } }); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
  window.EmajinetCatalogPicker = { init: init };
})();
