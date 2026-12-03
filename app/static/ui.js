(function (root) {
  "use strict";

  var TOAST_MS = 4000;
  var TOAST_FADE_MS = 400;
  var STATUS_MS = 10000;
  var toastTimer = null;

  function $(id) {
    return document.getElementById(id);
  }

  function showError(msg) {
    var el = $("toast");
    clearTimeout(toastTimer);
    $("toast-text").textContent = msg;
    el.classList.remove("fade");
    el.hidden = false;
    toastTimer = setTimeout(function () {
      el.classList.add("fade");
      toastTimer = setTimeout(function () {
        el.hidden = true;
        el.classList.remove("fade");
      }, TOAST_FADE_MS);
    }, TOAST_MS);
  }

  function visible() {
    return document.visibilityState !== "hidden";
  }

  function every(fn, ms) {
    setInterval(function () {
      if (visible()) return fn();
    }, ms);
    document.addEventListener("visibilitychange", function () {
      if (visible()) fn();
    });
  }

  function status(more) {
    function load() {
      return fetch("/api/status", { cache: "no-store" }).then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      }).then(function (s) {
        $("display-state").textContent = s.display_connected ? "Display online" : "Display offline";
        if (more) more(s);
      }).catch(function () {
        $("display-state").textContent = "Server not reachable";
      });
    }
    load();
    every(load, STATUS_MS);
    return load;
  }

  var Ui = { STATUS_MS: STATUS_MS, showError: showError, every: every, status: status };
  root.Ui = Ui;
  if (typeof module !== "undefined" && module.exports) module.exports = Ui;
})(typeof window !== "undefined" ? window : globalThis);
