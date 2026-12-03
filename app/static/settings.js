(function () {
  "use strict";

  var P = typeof Player !== "undefined" ? Player : require("./player.js");
  var U = typeof Ui !== "undefined" ? Ui : require("./ui.js");
  var send = P.send;
  var getJSON = P.getJSON;
  var holdStep = P.holdStep;
  var STEP_DEBOUNCE_MS = 400;
  var BRIGHTNESS_MIN = 10;
  var BRIGHTNESS_MAX = 100;
  var RADIO_KEYS = ["fit", "clock_pos", "caption_pos", "clock_on_top", "date_pos", "date_on_top", "cover_pos", "cover_on_top"];

  var LEVEL_STEP = 5;
  var NIGHT_TIMES = { "night-start": "night_start", "night-end": "night_end" };
  var NIGHT_LEVELS = { "night-brightness": "night_brightness", "day-brightness": "day_brightness" };

  var current = {};
  var sliding = false;
  var nightSliding = {};
  var rebootBusy = false;
  var STEPPERS = { interval: "interval_s", "clock-size": "clock_size", "caption-size": "caption_size", "date-size": "date_size", "cover-size": "cover_size" };

  function $(id) {
    return document.getElementById(id);
  }

  function showSettingsError(msg) {
    var el = $("settings-error");
    el.textContent = msg || "";
    el.hidden = !msg;
  }

  function renderWeather(s) {
    var input = $("weather-location");
    if (document.activeElement !== input) input.value = s.weather_location || "";
    var note = $("weather-name");
    if (!s.weather_location) note.textContent = "";
    else note.textContent = s.weather_name ? "Showing weather for " + s.weather_name : "Looking up...";
  }

  function clampBrightness(v) {
    v = Math.round(Number(v));
    if (!isFinite(v)) v = BRIGHTNESS_MAX;
    return Math.max(BRIGHTNESS_MIN, Math.min(BRIGHTNESS_MAX, v));
  }

  function showBrightness(v) {
    $("brightness").value = String(v);
    $("brightness-value").textContent = v + "%";
  }

  function renderSettings(s) {
    current = s;
    Object.keys(STEPPERS).forEach(function (id) {
      if (document.activeElement !== $(id)) $(id).value = s[STEPPERS[id]];
    });
    $("channel-timeout").value = String(s.channel_timeout_min);
    renderWeather(s);
    RADIO_KEYS.forEach(function (key) {
      var radios = document.querySelectorAll('input[name="' + key + '"]');
      for (var i = 0; i < radios.length; i++) radios[i].checked = radios[i].value === String(s[key]);
    });
    $("stack-row").hidden = s.clock_pos !== s.caption_pos;
    $("date-stack-row").hidden = s.date_pos !== s.clock_pos && s.date_pos !== s.caption_pos;
    $("cover-stack-row").hidden = [s.clock_pos, s.caption_pos, s.date_pos].indexOf(s.cover_pos) === -1;
    var checks = document.querySelectorAll(".checks input[data-key]");
    for (var n = 0; n < checks.length; n++) checks[n].checked = !!s[checks[n].getAttribute("data-key")];
    if (!sliding && typeof s.brightness === "number") showBrightness(clampBrightness(s.brightness));
    renderNight(s);
    document.dispatchEvent(new CustomEvent("homeboard:settings", { detail: s }));
  }

  function loadSettings() {
    return getJSON("/api/settings").then(renderSettings);
  }

  function putSettings(patch) {
    return send("PUT", "/api/settings", patch).then(function (s) {
      showSettingsError("");
      renderSettings(s);
      return s;
    }).catch(function (err) {
      showSettingsError("Could not save the setting. Try again.");
      loadSettings().catch(function () {});
      return null;
    });
  }

  function saveWeather() {
    var input = $("weather-location");
    var text = input.value.trim();
    if (!text || text === current.weather_location) {
      input.value = current.weather_location || "";
      return;
    }
    putSettings({ weather_location: text }).then(function (s) {
      if (!s) return;
      return getJSON("/api/weather").catch(function () {}).then(loadSettings);
    }).catch(function () {});
  }

  function makeStepper(id, key, min, max) {
    var input = $(id);
    var timer = null;

    function clamp(v) {
      v = Math.round(Number(v));
      if (!isFinite(v)) v = current[key] || min;
      return Math.min(max, Math.max(min, v));
    }

    function put(v) {
      var patch = {};
      patch[key] = v;
      putSettings(patch);
    }

    function step(delta) {
      var v = clamp(Number(input.value) + delta);
      input.value = v;
      clearTimeout(timer);
      timer = setTimeout(function () { put(v); }, STEP_DEBOUNCE_MS);
    }

    holdStep($(id + "-minus"), function () { step(-1); });
    holdStep($(id + "-plus"), function () { step(1); });
    input.addEventListener("input", function () {
      var raw = input.value;
      clearTimeout(timer);
      if (raw === "" || clamp(raw) !== Number(raw)) return;
      timer = setTimeout(function () { put(Number(raw)); }, STEP_DEBOUNCE_MS);
    });
    input.addEventListener("change", function () {
      if (input.value === "") {
        input.value = current[key];
        return;
      }
      var v = clamp(input.value);
      input.value = v;
      if (v === current[key]) return;
      clearTimeout(timer);
      put(v);
    });
  }

  function setSetting(key, value) {
    var patch = {};
    patch[key] = value;
    var next = {};
    for (var k in current) next[k] = current[k];
    next[key] = value;
    renderSettings(next);
    putSettings(patch);
  }

  function onCheckChange(e) {
    setSetting(e.currentTarget.getAttribute("data-key"), e.currentTarget.checked);
  }

  function onRadioChange(e) {
    var el = e.currentTarget;
    if (!el.checked) return;
    var name = el.getAttribute("name");
    var flag = name === "clock_on_top" || name === "date_on_top" || name === "cover_on_top";
    setSetting(name, flag ? el.value === "true" : el.value);
  }

  function onBrightnessInput() {
    sliding = true;
    $("brightness-value").textContent = clampBrightness($("brightness").value) + "%";
  }

  function onBrightnessChange() {
    clearTimeout(brightnessTimer);
    sliding = false;
    var v = clampBrightness($("brightness").value);
    showBrightness(v);
    if (v === current.brightness) return;
    putSettings({ brightness: v });
  }

  var brightnessTimer = null;

  function stepBrightness(delta) {
    sliding = true;
    showBrightness(clampBrightness(Number($("brightness").value) + delta));
    clearTimeout(brightnessTimer);
    brightnessTimer = setTimeout(onBrightnessChange, STEP_DEBOUNCE_MS);
  }

  function showLevel(input, v) {
    input.value = String(v);
    $(input.id + "-value").textContent = v + "%";
  }

  function renderNight(s) {
    var off = !s.night_dim;
    Object.keys(NIGHT_TIMES).forEach(function (id) {
      var input = $(id);
      var key = NIGHT_TIMES[id];
      if (document.activeElement !== input && typeof s[key] === "string") input.value = s[key];
      input.disabled = off;
    });
    Object.keys(NIGHT_LEVELS).forEach(function (id) {
      var key = NIGHT_LEVELS[id];
      if (!nightSliding[key] && typeof s[key] === "number") showLevel($(id), clampBrightness(s[key]));
      $(id).disabled = off;
      $(id + "-minus").disabled = off;
      $(id + "-plus").disabled = off;
    });
    var rows = document.querySelectorAll(".night-row");
    for (var n = 0; n < rows.length; n++) rows[n].classList.toggle("off", off);
  }

  function onNightTimeChange(e) {
    var input = e.currentTarget;
    var key = NIGHT_TIMES[input.id];
    var other = key === "night_start" ? current.night_end : current.night_start;
    var v = input.value;
    if (!/^\d\d:\d\d$/.test(v)) {
      input.value = current[key] || "";
      return;
    }
    if (v === other) {
      input.value = current[key] || "";
      $("night-error").hidden = false;
      return;
    }
    $("night-error").hidden = true;
    if (v === current[key]) return;
    setSetting(key, v);
  }

  function makeLevel(id) {
    var input = $(id);
    var key = NIGHT_LEVELS[id];
    var timer = null;

    function put() {
      nightSliding[key] = false;
      var v = clampBrightness(input.value);
      showLevel(input, v);
      if (v === current[key]) return;
      setSetting(key, v);
    }

    function step(delta) {
      if (input.disabled) return;
      nightSliding[key] = true;
      showLevel(input, clampBrightness(Number(input.value) + delta));
      clearTimeout(timer);
      timer = setTimeout(put, STEP_DEBOUNCE_MS);
    }

    input.addEventListener("input", function () {
      nightSliding[key] = true;
      $(id + "-value").textContent = clampBrightness(input.value) + "%";
    });
    input.addEventListener("change", put);
    holdStep($(id + "-minus"), function () { step(-LEVEL_STEP); });
    holdStep($(id + "-plus"), function () { step(LEVEL_STEP); });
  }

  function openRestart() {
    $("restart-error").hidden = true;
    $("restart-dialog").hidden = false;
    $("restart-yes").focus();
  }

  function closeRestart() {
    $("restart-dialog").hidden = true;
    $("restart").focus();
  }

  function restartBoard() {
    if (rebootBusy) return;
    rebootBusy = true;
    $("restart-yes").disabled = true;
    fetch("/api/sound/reboot", { method: "POST" }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      closeRestart();
      $("display-state").textContent = "Home Board is restarting...";
    }).catch(function (err) {
      $("restart-error").textContent = err.message === "503"
        ? "Sound service not running. The board was not restarted."
        : "Could not restart the board. Try again.";
      $("restart-error").hidden = false;
    }).then(function () {
      rebootBusy = false;
      $("restart-yes").disabled = false;
    });
  }

  function onSettingsChanged() {
    loadSettings().catch(function () {});
  }

  var everConnected = false;

  function init() {
    makeStepper("interval", "interval_s", 5, 600);
    $("channel-timeout").addEventListener("change", function (e) {
      putSettings({ channel_timeout_min: parseInt(e.target.value, 10) });
    });
    $("weather-location").addEventListener("change", saveWeather);
    $("weather-location").addEventListener("keydown", function (e) {
      if (e.key === "Enter") e.target.blur();
    });
    makeStepper("clock-size", "clock_size", 2, 12);
    makeStepper("caption-size", "caption_size", 2, 12);
    makeStepper("date-size", "date_size", 2, 12);
    makeStepper("cover-size", "cover_size", 2, 12);
    RADIO_KEYS.forEach(function (key) {
      var radios = document.querySelectorAll('input[name="' + key + '"]');
      for (var j = 0; j < radios.length; j++) radios[j].addEventListener("change", onRadioChange);
    });
    var checks = document.querySelectorAll(".checks input[data-key]");
    for (var n = 0; n < checks.length; n++) checks[n].addEventListener("change", onCheckChange);
    $("brightness").addEventListener("input", onBrightnessInput);
    $("brightness").addEventListener("change", onBrightnessChange);
    holdStep($("brightness-minus"), function () { stepBrightness(-LEVEL_STEP); });
    holdStep($("brightness-plus"), function () { stepBrightness(LEVEL_STEP); });
    Object.keys(NIGHT_TIMES).forEach(function (id) {
      $(id).addEventListener("change", onNightTimeChange);
    });
    Object.keys(NIGHT_LEVELS).forEach(makeLevel);
    $("restart").addEventListener("click", openRestart);
    $("restart-yes").addEventListener("click", restartBoard);
    $("restart-no").addEventListener("click", closeRestart);
    $("restart-close").addEventListener("click", closeRestart);
    $("restart-backdrop").addEventListener("click", closeRestart);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !$("restart-dialog").hidden) closeRestart();
    });
    loadSettings().catch(function () {
      showSettingsError("Could not load the settings. Try again.");
    });
    U.status();
    P.events({
      "hello": function () {
        if (everConnected) onSettingsChanged();
        everConnected = true;
      },
      "settings_changed": onSettingsChanged,
    });
  }

  init();
})();
