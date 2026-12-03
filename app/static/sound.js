(function () {
  "use strict";

  var P = typeof Player !== "undefined" ? Player : require("./player.js");
  var Rows = typeof ShowAll !== "undefined" ? ShowAll : require("./showall.js");
  var getJSON = P.getJSON;
  var formatMs = P.formatMs;
  var progressAt = P.progressAt;
  var staleText = P.staleText;
  var deviceText = P.deviceText;
  var POLL_MS = 5000;
  var END_MS = 1000;
  var AFTER_TAP_MS = 1000;
  var TICK_MS = 1000;
  var EXTRA_EVERY = 3;
  var NOTE_MS = 3000;
  var SEND_MS = 250;
  var HOLD_MS = 2500;
  var STEP = 2;
  var MAX_POLL_MS = 60000;
  var IDLE_TEXT = "Nothing playing";
  var SPEAKER_DOWN_TEXT = "Could not reach the speaker. Try again.";

  var now = null;
  var at = 0;
  var linked = null;
  var seq = 0;
  var polls = 0;
  var timer = null;
  var noteTimer = null;
  var queueTimer = null;
  var queue = null;
  var queueSig = null;
  var sendTimer = null;
  var touchedAt = 0;
  var sound = null;
  var busy = false;
  var ui = null;
  var fails = 0;
  var send = P.commands(note, function () {
    schedule(AFTER_TAP_MS);
  });
  var volumeTap = P.volumeChain({
    shown: function () {
      return now ? now.volume : null;
    },
    fresh: function () {
      seq++;
      clearTimeout(timer);
      return P.freshVolume(note);
    },
    skip: function () {
      schedule(AFTER_TAP_MS);
    },
    set: function (next) {
      touchedAt = Date.now();
      if (now) now.volume = next;
      if (ui) showVolume(next);
    },
    put: function (next) {
      return call("PUT", "/api/spotify/volume", { percent: next });
    },
  });
  var modes = P.modes({
    now: function () {
      return now;
    },
    render: render,
    send: call,
    moved: function (ms) {
      now.progress_ms = ms;
      at = Date.now();
    },
  });

  var queueEdit = P.queueEdit({
    list: function () {
      return queue;
    },
    set: function (reply) {
      queue = reply;
      renderQueue();
    },
    render: renderQueue,
    note: queueNote,
    refetch: loadQueue,
  });

  var transport = P.transport({
    now: function () {
      return now;
    },
    since: function () {
      return Date.now() - at;
    },
    set: function (n) {
      now = n;
      at = Date.now();
      render();
    },
    render: render,
    list: function () {
      return queue;
    },
    setList: function (reply) {
      queue = reply;
      renderQueue();
    },
  });

  function $(id) {
    return document.getElementById(id);
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function backoffMs(n) {
    return P.backoffMs(n, fails, POLL_MS, MAX_POLL_MS, END_MS);
  }

  function live() {
    return !!(now && now.track);
  }

  function note(text) {
    var p = $("player-note");
    p.textContent = text || "";
    p.hidden = !text;
    clearTimeout(noteTimer);
    if (text) noteTimer = setTimeout(function () { note(""); }, NOTE_MS);
  }

  function queueNote(text) {
    var p = $("queue-note");
    p.textContent = text || "";
    p.hidden = !text;
    clearTimeout(queueTimer);
    if (text) queueTimer = setTimeout(function () { queueNote(""); }, NOTE_MS);
  }

  function queueThumb(url) {
    var box = el("span", "queue-thumb" + (url ? "" : " none"));
    if (url) {
      var img = box.appendChild(el("img"));
      img.alt = "";
      img.src = url;
    }
    return box;
  }

  function renderQueue() {
    if (!linked || queueEdit.dragging()) return;
    var removed = queueEdit.removed();
    var sig = JSON.stringify([queue, removed]);
    if (sig === queueSig) return;
    queueSig = sig;
    var signin = !!(queue && queue.needs_signin);
    var box = $("queue");
    box.textContent = "";
    $("queue-signin").hidden = !signin;
    if (!signin) {
      var ul = box.appendChild(P.queueRows(queue, queueThumb));
      Array.prototype.forEach.call(ul.querySelectorAll(".sp-qx"), function (x) {
        x.classList.add("w95-btn");
      });
    }
    $("queue-undo-text").textContent = removed || "";
    $("queue-undo").hidden = !removed;
  }

  function loadQueue() {
    if (!linked) return Promise.resolve();
    var since = queueEdit.version();
    return getJSON("/api/spotify/queue").then(function (reply) {
      if (!linked) return;
      queue = transport.holdQueue(queueEdit.hold(reply, since));
      renderQueue();
    }, function () {});
  }

  function queueTap(btn) {
    var action = btn.getAttribute("data-sp");
    if (action !== "jump" && action !== "remove") return false;
    var row = btn.closest("[data-index]");
    var index = row ? Number(row.getAttribute("data-index")) : -1;
    var songs = queue && Array.isArray(queue.songs) ? queue.songs : [];
    if (action === "jump") transport.jump(songs[index], function () { return queueEdit.jump(index); });
    else queueEdit.remove(index);
    return true;
  }

  function spButton(action, label) {
    var b = el("button", "w95-btn player-btn", label);
    b.type = "button";
    b.setAttribute("data-sp", action);
    return b;
  }

  function buildPlayer() {
    var box = $("player");
    box.textContent = "";
    ui = {};
    ui.cover = box.appendChild(el("div", "player-cover none"));
    ui.img = el("img");
    ui.img.alt = "";
    ui.track = box.appendChild(el("div", "player-track", IDLE_TEXT));
    ui.artist = box.appendChild(el("div", "player-artist"));
    ui.device = box.appendChild(el("div", "player-device"));
    ui.status = box.appendChild(el("div", "player-status"));
    ui.progress = box.appendChild(el("div", "player-progress"));
    ui.elapsed = ui.progress.appendChild(el("span", "player-time", "0:00"));
    ui.seek = ui.progress.appendChild(el("input", "player-seek"));
    ui.seek.type = "range";
    ui.seek.min = "0";
    ui.seek.max = String(P.SEEK_STEPS);
    ui.seek.step = "1";
    ui.seek.value = "0";
    ui.seek.setAttribute("aria-label", "Seek");
    ui.total = ui.progress.appendChild(el("span", "player-time", "0:00"));
    ui.transport = box.appendChild(el("div", "player-transport"));
    ui.transport.appendChild(spButton("previous", "Previous"));
    ui.toggle = ui.transport.appendChild(spButton("toggle", "Play"));
    ui.transport.appendChild(spButton("next", "Next"));
    ui.modes = box.appendChild(el("div", "player-transport"));
    ui.shuffle = ui.modes.appendChild(spButton("shuffle", "Shuffle"));
    ui.repeat = ui.modes.appendChild(spButton("repeat", "Repeat"));
    ui.here = box.appendChild(el("div", "player-transport")).appendChild(spButton("here", "Play here"));
    var row = box.appendChild(el("div", "volume-row player-volume"));
    ui.down = row.appendChild(spButton("vol-down", "-"));
    ui.down.className = "w95-btn volume-step";
    ui.down.setAttribute("aria-label", "Volume down");
    ui.slider = row.appendChild(el("input", "volume-slider"));
    ui.slider.type = "range";
    ui.slider.min = "0";
    ui.slider.max = "100";
    ui.slider.step = "1";
    ui.slider.setAttribute("aria-label", "Volume");
    ui.up = row.appendChild(spButton("vol-up", "+"));
    ui.up.className = "w95-btn volume-step";
    ui.up.setAttribute("aria-label", "Volume up");
    ui.value = row.appendChild(el("span", "volume-value", "--%"));
    ui.slider.addEventListener("input", function () {
      touchedAt = Date.now();
      ui.value.textContent = ui.slider.value + "%";
      clearTimeout(sendTimer);
      sendTimer = setTimeout(sendSlider, SEND_MS);
    });
    ui.slider.addEventListener("change", sendSlider);
    ui.seek.addEventListener("input", function () {
      ui.elapsed.textContent = formatMs(modes.drag(ui.seek.value));
    });
    ui.seek.addEventListener("change", function () {
      modes.seek(ui.seek.value);
    });
  }

  function showVolume(v) {
    ui.slider.value = String(v);
    ui.value.textContent = v + "%";
  }

  function render() {
    if (!ui) return;
    var on = live();
    var url = on && typeof now.cover === "string" && now.cover ? now.cover : null;
    if (url) {
      if (ui.img.getAttribute("src") !== url) ui.img.src = url;
      if (!ui.img.parentNode) ui.cover.appendChild(ui.img);
      ui.cover.classList.remove("none");
    } else {
      if (ui.img.parentNode) ui.cover.removeChild(ui.img);
      ui.cover.classList.add("none");
    }
    ui.track.textContent = on ? now.track : IDLE_TEXT;
    ui.artist.textContent = on && now.artist ? now.artist : "";
    ui.artist.hidden = !(on && now.artist);
    ui.device.textContent = deviceText(now);
    ui.device.hidden = !ui.device.textContent;
    ui.status.textContent = transport.starting() || staleText(now);
    ui.status.hidden = !ui.status.textContent;
    ui.progress.hidden = !on;
    ui.transport.hidden = !on;
    ui.modes.hidden = !on;
    var free = P.modesOn(now);
    var mode = free ? now.repeat : "off";
    ui.shuffle.disabled = ui.repeat.disabled = !free;
    ui.seek.disabled = !free || !now.duration_ms;
    ui.shuffle.classList.toggle("on", free && !!now.shuffle);
    ui.shuffle.setAttribute("aria-pressed", free && now.shuffle ? "true" : "false");
    ui.repeat.classList.toggle("on", mode === "all" || mode === "one");
    ui.repeat.setAttribute("aria-pressed", mode === "all" || mode === "one" ? "true" : "false");
    if (ui.repeat.textContent !== P.repeatText(mode)) ui.repeat.textContent = P.repeatText(mode);
    var label = on && now.playing ? "Pause" : "Play";
    if (ui.toggle.textContent !== label) ui.toggle.textContent = label;
    ui.here.parentNode.hidden = !!(now && now.on_board);
    var known = !!now && typeof now.volume === "number";
    ui.slider.disabled = ui.down.disabled = ui.up.disabled = !known;
    showPressed(transport.pressed());
    if (!known) ui.value.textContent = "--%";
    else if (Date.now() - touchedAt > HOLD_MS) showVolume(now.volume);
    tick();
  }

  function showPressed(key) {
    Array.prototype.forEach.call(document.querySelectorAll("[data-sp], [data-playlist]"), function (b) {
      var mine = b.hasAttribute("data-playlist") ? "playlist:" + b.getAttribute("data-playlist") :
        b.getAttribute("data-sp");
      b.classList.toggle("down", !!key && mine === key);
    });
  }

  function tick() {
    if (!ui || !live()) return;
    ui.total.textContent = formatMs(now.duration_ms);
    if (modes.dragging()) return;
    var ms = progressAt(now, Date.now() - at);
    ui.elapsed.textContent = formatMs(ms);
    ui.seek.value = P.seekValue(now, ms);
  }

  function setLinked(on) {
    if (on === linked) return;
    linked = on;
    $("not-linked").hidden = on;
    $("speaker-group").hidden = !on;
    $("playlists-group").hidden = !on;
    $("queue-group").hidden = !on;
    $("spotify-state").hidden = true;
    queue = null;
    queueSig = null;
    if (on) {
      buildPlayer();
      renderQueue();
      loadExtras();
    } else {
      ui = null;
      $("player").textContent = "";
      $("board-playlists").textContent = "";
      $("queue").textContent = "";
      $("queue-signin").hidden = true;
      $("queue-undo").hidden = true;
      note("");
      queueNote("");
    }
  }

  function apply(n) {
    now = transport.hold(modes.hold(volumeTap.hold(n)));
    at = Date.now();
    setLinked(n.linked !== false);
    render();
  }

  function schedule(ms) {
    clearTimeout(timer);
    timer = null;
    if (document.visibilityState !== "hidden") timer = setTimeout(poll, ms);
  }

  function poll() {
    var mine = ++seq;
    clearTimeout(timer);
    timer = null;
    if (document.visibilityState === "hidden") return;
    if (linked && ++polls % EXTRA_EVERY === 0) loadExtras();
    getJSON("/api/spotify/now").then(function (n) {
      if (mine !== seq) return;
      fails = n.stale ? fails + 1 : 0;
      apply(n);
    }, function () {
      if (mine !== seq) return;
      fails++;
      if (linked === null) {
        $("spotify-state").textContent = "Spotify not reachable";
        return;
      }
      if (!now || now.linked === false) return;
      apply(Object.assign({}, now, { progress_ms: progressAt(now, Date.now() - at), stale: true, reason: "unreachable" }));
    }).then(function () {
      if (mine === seq) schedule(backoffMs(now));
    });
  }

  function call(method, url, body) {
    seq++;
    clearTimeout(timer);
    return send(method, url, body);
  }

  function sendSlider() {
    clearTimeout(sendTimer);
    sendTimer = null;
    if (!ui || ui.slider.disabled) return;
    touchedAt = Date.now();
    volumeTap.to(Number(ui.slider.value)).then(function () {
      touchedAt = Date.now();
    });
  }

  function stepVolume(delta) {
    touchedAt = Date.now();
    volumeTap(delta);
  }

  function tap(btn) {
    var action = btn.getAttribute("data-sp");
    if (!now || btn.disabled) return;
    if (action === "toggle") {
      var playing = !!now.playing;
      now.progress_ms = progressAt(now, Date.now() - at);
      now.playing = !playing;
      at = Date.now();
      render();
      call("POST", playing ? "/api/spotify/pause" : "/api/spotify/play");
    } else if (action === "here" || action === "previous") {
      transport.start(action, function () {
        return call("POST", action === "here" ? "/api/spotify/play-here" : "/api/spotify/previous");
      });
    } else if (action === "next") {
      transport.next(function () {
        return call("POST", "/api/spotify/next");
      });
    } else if (action === "vol-down" || action === "vol-up") {
      if (typeof now.volume !== "number") return;
      stepVolume(action === "vol-up" ? STEP : -STEP);
    } else if (action === "shuffle") {
      modes.shuffle();
    } else if (action === "repeat") {
      modes.repeat();
    }
  }

  function renderPlaylists(rows) {
    var ul = $("board-playlists");
    ul.textContent = "";
    (rows || []).forEach(function (p) {
      var li = el("li");
      var b = el("button", "w95-btn player-tile");
      b.type = "button";
      b.setAttribute("data-playlist", p.id);
      var thumb = b.appendChild(el("span", "player-thumb" + (p.cover ? "" : " none")));
      if (p.cover) {
        var img = thumb.appendChild(el("img"));
        img.alt = "";
        img.src = p.cover;
      }
      b.appendChild(el("span", "player-name", p.name || "Playlist"));
      li.appendChild(b);
      ul.appendChild(li);
    });
    Rows.apply(ul);
    $("playlists-none").hidden = !!(rows && rows.length);
  }

  function renderSpeaker(s) {
    sound = s;
    var sp = (s && s.speaker) || {};
    $("speaker-state").textContent = sp.connected ? "Connected to " + (sp.name || "the speaker") : "Not connected";
    $("speaker-toggle").textContent = sp.connected ? "Disconnect" : "Connect";
    $("speaker-toggle").disabled = busy;
  }

  function speakerError(err) {
    $("speaker-state").textContent = err.status === 503 ? "Sound service not running" : "Speaker status unknown";
    $("speaker-toggle").disabled = busy;
  }

  function loadSpeaker() {
    return getJSON("/api/sound/status").then(function (s) {
      if (!busy) renderSpeaker(s);
    }, function (err) {
      if (!busy) speakerError(err);
    });
  }

  function loadShown() {
    return getJSON("/api/spotify/shown").then(function (rows) {
      if (linked) renderPlaylists(rows);
    }).catch(function () {});
  }

  function loadExtras() {
    loadSpeaker();
    loadShown();
    loadQueue();
  }

  function toggleSpeaker() {
    if (busy) return;
    var on = !!(sound && sound.speaker && sound.speaker.connected);
    busy = true;
    $("speaker-toggle").disabled = true;
    $("speaker-state").textContent = on ? "Disconnecting..." : "Connecting...";
    fetch(on ? "/api/sound/disconnect" : "/api/sound/connect", { method: "POST" }).then(function (r) {
      if (!r.ok && r.status !== 503) note(SPEAKER_DOWN_TEXT);
    }, function () {
      note(SPEAKER_DOWN_TEXT);
    }).then(function () {
      busy = false;
      return loadSpeaker();
    });
  }

  document.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest("[data-sp], [data-playlist]") : null;
    if (!b) return;
    if (b.hasAttribute("data-playlist")) {
      var id = b.getAttribute("data-playlist");
      transport.start("playlist:" + id, function () {
        return call("POST", "/api/spotify/play-playlist", { id: id });
      });
    } else if (!queueTap(b)) {
      tap(b);
    }
  });
  $("speaker-toggle").addEventListener("click", toggleSpeaker);
  $("queue-undo-btn").addEventListener("click", function () {
    queueEdit.undo();
  });
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "visible") return;
    poll();
    if (linked) loadExtras();
  });
  setInterval(tick, TICK_MS);

  P.events({ "hello": poll, "spotify_changed": [poll, loadQueue] });
  loadSpeaker();
  poll();
})();
