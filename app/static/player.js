(function (root) {
  "use strict";

  var MAX_BACKOFF_S = 30;
  var TRUST_MS = 10000;
  var HOLD_DELAY_MS = 400;
  var HOLD_REPEAT_MS = 80;
  var SPOTIFY_DOWN_TEXT = "Could not reach Spotify";
  var MODE_HOLD_MS = 5000;
  var SEEK_STEPS = 1000;
  var RELEASE_MS = 300;
  var REPEAT_NEXT = { off: "all", all: "one", one: "off" };
  var REPEAT_TEXT = { off: "Repeat", all: "Repeat all", one: "Repeat one" };
  var QUEUE_LOADING_TEXT = "Loading...";
  var QUEUE_EMPTY_TEXT = "Nothing in the queue. Pick a playlist.";
  var QUEUE_SIGNIN_TEXT = "Sign in to Spotify again on your phone: Settings.";
  var trustedAt = 0;

  function getJSON(url) {
    return fetch(url, { cache: "no-store" }).then(function (r) {
      if (!r.ok) {
        var err = new Error("HTTP " + r.status);
        err.status = r.status;
        throw err;
      }
      return r.json();
    });
  }

  function send(method, url, body) {
    return fetch(url, {
      method: method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body === undefined ? {} : body),
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (out) {
        if (!r.ok) {
          var err = new Error(typeof out.detail === "string" ? out.detail : "Could not save");
          err.status = r.status;
          throw err;
        }
        return out;
      });
    });
  }

  function errorText(r, fallback) {
    return r.json().catch(function () { return {}; }).then(function (out) {
      return (r.status === 409 || r.status === 429) && typeof out.detail === "string" ? out.detail : fallback;
    });
  }

  function commands(note, after) {
    var queue = Promise.resolve();
    return function (method, url, body) {
      var opts = { method: method };
      if (body) {
        opts.headers = { "Content-Type": "application/json" };
        opts.body = JSON.stringify(body);
      }
      queue = queue.then(function () {
        return fetch(url, opts).then(function (r) {
          if (!r.ok) return errorText(r, SPOTIFY_DOWN_TEXT).then(note).then(function () { return false; });
          return true;
        }, function () {
          note(SPOTIFY_DOWN_TEXT);
          return false;
        });
      }).then(function (ok) {
        after();
        return ok;
      });
      return queue;
    };
  }

  function freshVolume(note) {
    return getJSON("/api/spotify/now?fresh=1").then(function (n) {
      return n.volume;
    }, function () {
      if (note) note(SPOTIFY_DOWN_TEXT);
      return null;
    });
  }

  function volumeStep(volume, delta) {
    if (typeof volume !== "number") return null;
    return Math.max(0, Math.min(100, volume + delta));
  }

  function volumeSeen(n) {
    if (n === undefined || (n && typeof n.volume === "number" && !n.stale)) trustedAt = Date.now();
  }

  function volumeTrusted() {
    return Date.now() - trustedAt < TRUST_MS;
  }

  function volumeChain(o) {
    var target = null;
    var moves = null;
    var guess = null;
    var done = null;

    function finish(value) {
      var d = done;
      target = null;
      done = null;
      d.resolve(value);
    }

    function push() {
      var value = target;
      o.put(value).then(function (ok) {
        if (ok === false) {
          trustedAt = 0;
          finish(null);
          return;
        }
        volumeSeen();
        if (target !== value) push();
        else finish(value);
      });
    }

    function begin(base) {
      var list = moves;
      moves = null;
      target = list.reduce(function (v, fn) { return fn(v); }, base);
      if (typeof target !== "number") {
        target = null;
        o.skip();
        finish(null);
        return;
      }
      o.set(target);
      push();
    }

    function move(fn, needsBase) {
      if (!done) {
        done = {};
        done.promise = new Promise(function (resolve) { done.resolve = resolve; });
      }
      var p = done.promise;
      if (moves) {
        moves.push(fn);
        guess = fn(guess);
        if (typeof guess === "number") o.set(guess);
        return p;
      }
      if (target !== null) {
        target = fn(target);
        o.set(target);
        return p;
      }
      var shown = o.shown ? o.shown() : null;
      moves = [fn];
      if (!needsBase || (typeof shown === "number" && volumeTrusted())) {
        begin(shown);
        return p;
      }
      guess = fn(shown);
      if (typeof guess === "number") o.set(guess);
      o.fresh().then(function (v) {
        if (typeof v === "number") volumeSeen();
        begin(v);
      });
      return p;
    }

    function tap(delta) {
      return move(function (v) { return volumeStep(v, delta); }, true);
    }

    tap.to = function (percent) {
      return move(function () { return volumeStep(percent, 0); }, false);
    };

    tap.pending = function () {
      return target !== null || !!moves;
    };

    tap.hold = function (n) {
      if (target === null) {
        volumeSeen(n);
        return n;
      }
      return n && typeof n.volume === "number" ? Object.assign({}, n, { volume: target }) : n;
    };

    return tap;
  }

  function modesOn(n) {
    return !!(n && n.linked !== false && n.track && !n.stale);
  }

  function repeatNext(mode) {
    return REPEAT_NEXT[mode] || "all";
  }

  function repeatText(mode) {
    return REPEAT_TEXT[mode] || REPEAT_TEXT.off;
  }

  function seekMs(n, value) {
    if (!n || !n.duration_ms) return 0;
    var part = Math.max(0, Math.min(SEEK_STEPS, Number(value) || 0)) / SEEK_STEPS;
    return Math.round(part * n.duration_ms);
  }

  function seekValue(n, ms) {
    if (!n || !n.duration_ms) return "0";
    return String(Math.round(Math.max(0, Math.min(1, ms / n.duration_ms)) * SEEK_STEPS));
  }

  function modes(o) {
    var held = {};
    var dragging = false;
    var from = null;
    var drags = 0;
    var pressed = false;

    function flip(key, value, url, body) {
      var n = o.now();
      if (!modesOn(n)) return Promise.resolve(false);
      var before = n[key];
      var mine = { value: value, until: Infinity };
      n[key] = value;
      held[key] = mine;
      o.render();
      return o.send("PUT", url, body).then(function (ok) {
        if (ok) {
          if (held[key] === mine) mine.until = Date.now() + MODE_HOLD_MS;
          return true;
        }
        if (held[key] === mine) delete held[key];
        var m = o.now();
        if (m && m[key] === value) {
          m[key] = before;
          o.render();
        }
        return false;
      });
    }

    function shuffle() {
      var n = o.now();
      return flip("shuffle", !(n && n.shuffle), "/api/spotify/shuffle", { on: !(n && n.shuffle) });
    }

    function repeat() {
      var mode = repeatNext(o.now() && o.now().repeat);
      return flip("repeat", mode, "/api/spotify/repeat", { mode: mode });
    }

    function song(n) {
      return n ? JSON.stringify([n.track, n.artist, n.album, n.duration_ms]) : null;
    }

    function drag(value) {
      if (!dragging) {
        dragging = true;
        from = song(o.now());
        drags++;
      }
      return seekMs(o.now(), value);
    }

    function cancel() {
      if (!dragging) return;
      dragging = false;
      from = null;
      setTimeout(o.render, 0);
    }

    function release() {
      if (!dragging) return;
      var mine = drags;
      setTimeout(function () {
        if (dragging && drags === mine) cancel();
      }, RELEASE_MS);
    }

    function seek(value) {
      if (!dragging) return Promise.resolve(false);
      if (pressed) {
        cancel();
        return Promise.resolve(false);
      }
      var start = from;
      dragging = false;
      from = null;
      var n = o.now();
      if (!modesOn(n) || !n.duration_ms || song(n) !== start) {
        setTimeout(o.render, 0);
        return Promise.resolve(false);
      }
      var ms = seekMs(n, value);
      o.moved(ms);
      o.render();
      return o.send("PUT", "/api/spotify/seek", { ms: ms });
    }

    function hold(n) {
      if (!n) return n;
      var out = n;
      Object.keys(held).forEach(function (key) {
        var h = held[key];
        if (Date.now() > h.until || !n.track || n[key] === h.value) {
          delete held[key];
          return;
        }
        if (out === n) out = Object.assign({}, n);
        out[key] = h.value;
      });
      return out;
    }

    if (typeof document !== "undefined" && document.addEventListener) {
      document.addEventListener("pointerdown", function () { pressed = true; }, true);
      ["pointerup", "pointercancel", "touchend", "touchcancel", "mouseup"].forEach(function (type) {
        document.addEventListener(type, function () {
          pressed = false;
          release();
        }, true);
      });
    }

    return {
      shuffle: shuffle,
      repeat: repeat,
      drag: drag,
      seek: seek,
      cancel: cancel,
      release: release,
      hold: hold,
      dragging: function () { return dragging; },
    };
  }

  function formatMs(ms) {
    var s = Math.max(0, Math.floor((ms || 0) / 1000));
    return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  }

  function progressAt(n, sinceMs) {
    if (!n || typeof n.progress_ms !== "number") return 0;
    var ms = n.progress_ms + (n.playing && !n.stale ? Math.max(0, sinceMs || 0) : 0);
    return n.duration_ms ? Math.min(ms, n.duration_ms) : ms;
  }

  function nextPollMs(n, pollMs, endMs) {
    if (!n || !n.playing || typeof n.progress_ms !== "number" || !n.duration_ms) return pollMs;
    var left = n.duration_ms - n.progress_ms + endMs;
    return Math.max(endMs, Math.min(pollMs, left));
  }

  function backoffMs(n, fails, pollMs, maxMs, endMs) {
    if (!fails) return nextPollMs(n, pollMs, endMs);
    return Math.min(maxMs, pollMs * Math.pow(2, fails - 1));
  }

  function staleText(n) {
    if (!n || !n.stale) return null;
    var why = n.reason === "rate limited" ? "Could not reach Spotify (too many requests)." : "Could not reach Spotify.";
    return n.track ? why + " Showing the last known song." : why;
  }

  function deviceText(n) {
    if (!n || !n.device) return null;
    return n.on_board ? "Playing on Home Board" : "Playing on " + n.device;
  }

  function queueText(song) {
    var title = (song && song.title) || "Unknown song";
    return song && song.artist ? title + " - " + song.artist : title;
  }

  function queueNote(reply) {
    if (!reply) return QUEUE_LOADING_TEXT;
    if (reply.needs_signin) return QUEUE_SIGNIN_TEXT;
    return reply.songs && reply.songs.length ? null : QUEUE_EMPTY_TEXT;
  }

  function queueRows(reply, thumb) {
    var ul = document.createElement("ul");
    ul.className = "sp-queue";
    var note = queueNote(reply);
    if (note) {
      var none = document.createElement("li");
      none.className = "none";
      none.textContent = note;
      ul.appendChild(none);
      return ul;
    }
    reply.songs.forEach(function (song) {
      var li = document.createElement("li");
      li.className = "sp-qrow";
      if (thumb) li.appendChild(thumb(song.cover));
      var name = document.createElement("span");
      name.className = "sp-name";
      name.textContent = queueText(song);
      li.appendChild(name);
      ul.appendChild(li);
    });
    return ul;
  }

  function nextBackoff(seconds) {
    return Math.min(seconds * 2, MAX_BACKOFF_S);
  }

  function events(on) {
    var backoff = 1;

    function retry() {
      setTimeout(connect, backoff * 1000);
      backoff = nextBackoff(backoff);
    }

    function connect() {
      if (typeof EventSource === "undefined") return;
      var es;
      try {
        es = new EventSource("/api/events");
      } catch (e) {
        retry();
        return;
      }
      es.onopen = function () { backoff = 1; };
      Object.keys(on).forEach(function (name) {
        [].concat(on[name]).forEach(function (fn) { es.addEventListener(name, fn); });
      });
      es.onerror = function () {
        es.close();
        retry();
      };
    }

    connect();
  }

  function holdStep(btn, step) {
    var delay = null;
    var repeat = null;
    function stop() {
      clearTimeout(delay);
      clearInterval(repeat);
      delay = repeat = null;
    }
    btn.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      stop();
      step();
      delay = setTimeout(function () {
        repeat = setInterval(step, HOLD_REPEAT_MS);
      }, HOLD_DELAY_MS);
    });
    btn.addEventListener("pointerup", stop);
    btn.addEventListener("pointerleave", stop);
    btn.addEventListener("pointercancel", stop);
    btn.addEventListener("click", function (e) {
      if (e.detail === 0) step();
    });
  }

  var Player = {
    SPOTIFY_DOWN_TEXT: SPOTIFY_DOWN_TEXT,
    getJSON: getJSON,
    send: send,
    errorText: errorText,
    commands: commands,
    freshVolume: freshVolume,
    volumeStep: volumeStep,
    volumeChain: volumeChain,
    volumeSeen: volumeSeen,
    modes: modes,
    modesOn: modesOn,
    repeatNext: repeatNext,
    repeatText: repeatText,
    seekMs: seekMs,
    seekValue: seekValue,
    SEEK_STEPS: SEEK_STEPS,
    formatMs: formatMs,
    progressAt: progressAt,
    nextPollMs: nextPollMs,
    backoffMs: backoffMs,
    staleText: staleText,
    deviceText: deviceText,
    queueText: queueText,
    queueNote: queueNote,
    queueRows: queueRows,
    nextBackoff: nextBackoff,
    events: events,
    holdStep: holdStep,
  };

  root.Player = Player;
  if (typeof module !== "undefined" && module.exports) module.exports = Player;
})(typeof window !== "undefined" ? window : globalThis);
