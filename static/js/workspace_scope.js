// Bind a page to the store it was rendered for, even if another tab switches stores.
(function () {
  "use strict";
  const id = document.currentScript.dataset.workspace;
  if (!id) return;
  function local(url) {
    try { return new URL(url, document.baseURI).origin === location.origin; }
    catch (_) { return false; }
  }
  document.addEventListener("formdata", function (event) {
    const form = event.target;
    if (form.method === "post" && local(form.action)) event.formData.set("_workspace_id", id);
  }, true);
  const send = window.fetch;
  if (send) window.fetch = function (input, options) {
    const req = input instanceof Request ? input : null;
    const method = ((options && options.method) || (req && req.method) || "GET").toUpperCase();
    if (!["HEAD", "OPTIONS"].includes(method) && local(req ? req.url : input)) {
      const headers = new Headers((options && options.headers) || (req && req.headers) || undefined);
      headers.set("X-Emajinet-Workspace", id);
      options = Object.assign({}, options, {headers});
    }
    return send.call(this, input, options);
  };
  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    const result = open.apply(this, arguments);
    if (!/^(HEAD|OPTIONS)$/i.test(method) && local(url)) this.setRequestHeader("X-Emajinet-Workspace", id);
    return result;
  };
  // Discard a frozen dashboard when navigating back to a different store.
  const key = "emajinet.activeWorkspace";
  try { localStorage.setItem(key, id); } catch (_) {}
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) return;
    try { if (localStorage.getItem(key) !== id) location.reload(); } catch (_) {}
  });
}());
