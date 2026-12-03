(function (root) {
  "use strict";

  var MAX_BACKOFF_S = 30;
  var TRUST_MS = 10000;
  var HOLD_DELAY_MS = 400;
  var HOLD_REPEAT_MS = 80;
  var SPOTIFY_DOWN_TEXT = "Could not reach Spotify";
  var MODE_HOLD_MS = 5000;
  var STARTING_TEXT = "Starting...";
  var SEEK_STEPS = 1000;
  var RELEASE_MS = 300;
  var REPEAT_NEXT = { off: "all", all: "one", one: "off" };
  var REPEAT_TEXT = { off: "Repeat", all: "Repeat all", one: "Repeat one" };
  var QUEUE_LOADING_TEXT = "Loading...";
  var QUEUE_EMPTY_TEXT = "Nothing in the queue. Pick a playlist.";
  var QUEUE_SIGNIN_TEXT = "Sign in to Spotify again on your phone: Settings.";
  var QUEUE_CHANGED_TEXT = "The queue changed. Try again.";
  var MOVE_FAIL_TEXT = "Could not move the song. Try again.";
  var REMOVE_FAIL_TEXT = "Could not remove the song. Try again.";
  var UNDO_FAIL_TEXT = "Could not bring back the song. Try again.";
  var JUMP_FAIL_TEXT = "Could not play the song. Try again.";
  var UNDO_MS = 5000;
  var EDGE_PX = 40;
  var EDGE_STEP_PX = 8;
  var EDGE_EVERY_MS = 16;
  var GRIP_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16v2H4zM4 11h16v2H4zM4 16h16v2H4z"/></svg>';
  var STEADY_MS = 10000;
  var X_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 4l6 6 6-6 2 2-6 6 6 6-2 2-6-6-6 6-2-2 6-6-6-6z"/></svg>';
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

  function song(n) {
    return n ? JSON.stringify([n.track, n.artist, n.album, n.duration_ms]) : null;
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

  function transport(o) {
    var taps = [];
    var pending = null;
    var lost = null;

    function since() {
      return o.since ? o.since() : 0;
    }

    function track(n) {
      return n ? JSON.stringify([n.track, n.artist, n.duration_ms]) : null;
    }

    function snapshot() {
      var n = o.now();
      if (!n || n.linked === false || !n.track) return null;
      return Object.assign({}, n, { progress_ms: progressAt(n, since()) });
    }

    function live() {
      var top = taps[taps.length - 1];
      if (top && Date.now() > top.until) taps = [];
      return taps.length ? taps[taps.length - 1] : null;
    }

    function relist() {
      if (!lost || lost.afters.indexOf(o.list()) < 0) return;
      var list = lost.list;
      lost = null;
      o.setList(list);
    }

    function failed(mine) {
      var i = taps.indexOf(mine);
      if (i >= 0) {
        var gone = taps.splice(i).filter(function (t) { return t.after; });
        if (gone.length) lost = { afters: gone.map(function (t) { return t.after; }), list: gone[0].list };
        o.set(Object.assign({}, mine.before, { progress_ms: progressAt(mine.before, Date.now() - mine.at) }));
      }
      relist();
      return false;
    }

    function show(song, request, list, after) {
      var before = snapshot();
      if (!before || !song) return request();
      var shown = Object.assign({}, before, {
        track: song.title || "Unknown song",
        artist: song.artist || null,
        album: null,
        cover: song.cover || null,
        duration_ms: song.duration_ms || null,
        progress_ms: 0,
        playing: true,
      });
      var mine = { now: shown, uri: song.uri, at: Date.now(), until: Infinity, before: before, track: track(before),
        list: list, after: after };
      live();
      taps.push(mine);
      pending = null;
      if (after) o.setList(after);
      o.set(shown);
      return request().then(function (ok) {
        if (!ok) return failed(mine);
        mine.until = Date.now() + MODE_HOLD_MS;
        return true;
      });
    }

    function start(key, request) {
      var mine = pending = { key: key, answered: false };
      var old = taps.slice();
      o.render();
      return request().then(function (ok) {
        if (ok) taps = taps.filter(function (t) { return old.indexOf(t) < 0; });
        if (pending !== mine) return ok;
        if (!ok) {
          pending = null;
          o.render();
          return false;
        }
        mine.answered = true;
        setTimeout(function () {
          if (pending !== mine) return;
          pending = null;
          o.render();
        }, MODE_HOLD_MS);
        return true;
      });
    }

    function next(request) {
      var list = o.list();
      var songs = songsOf(list);
      if (!songs || !songs[0] || !snapshot()) return start("next", request);
      return show(songs[0], request, list, Object.assign({}, list, { songs: songs.slice(1) }));
    }

    function hold(n) {
      if (pending && pending.answered) pending = null;
      var top = live();
      if (!n || !top) return n;
      var seen = track(n);
      if (!n.track || !taps.some(function (t) { return t.track === seen; })) {
        taps = [];
        return n;
      }
      var h = top.now;
      var cur = o.now();
      var same = cur && track(cur) === track(h);
      return Object.assign({}, n, {
        track: h.track,
        artist: h.artist,
        album: h.album,
        cover: h.cover,
        duration_ms: h.duration_ms,
        playing: same ? cur.playing : h.playing,
        progress_ms: same ? progressAt(cur, since()) : progressAt(h, Date.now() - top.at),
      });
    }

    function holdQueue(reply) {
      var songs = songsOf(reply);
      if (!songs || !live()) return reply;
      var i = 0;
      taps.forEach(function (t) {
        if (t.uri && songs[i] && songs[i].uri === t.uri) i++;
      });
      return i ? Object.assign({}, reply, { songs: songs.slice(i) }) : reply;
    }

    return {
      next: next,
      jump: function (song, request) { return show(song, request); },
      start: start,
      hold: hold,
      holdQueue: holdQueue,
      pressed: function () { return pending ? pending.key : null; },
      starting: function () { return pending ? STARTING_TEXT : null; },
    };
  }

  function formatClock(d) {
    var h = d.getHours() % 12 || 12;
    var m = String(d.getMinutes()).padStart(2, "0");
    return h + ":" + m + " " + (d.getHours() < 12 ? "am" : "pm");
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
    reply.songs.forEach(function (song, i) {
      var li = document.createElement("li");
      li.className = "sp-qrow";
      li.setAttribute("data-index", String(i));
      var grip = document.createElement("span");
      grip.className = "sp-grip";
      grip.setAttribute("role", "img");
      grip.setAttribute("aria-label", "Drag to move");
      grip.innerHTML = GRIP_SVG;
      li.appendChild(grip);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.className = "sp-qsong";
      jump.setAttribute("data-sp", "jump");
      if (thumb) jump.appendChild(thumb(song.cover));
      var name = document.createElement("span");
      name.className = "sp-name";
      name.textContent = queueText(song);
      jump.appendChild(name);
      li.appendChild(jump);
      var x = document.createElement("button");
      x.type = "button";
      x.className = "sp-btn sp-qx";
      x.setAttribute("data-sp", "remove");
      x.setAttribute("aria-label", "Remove");
      x.innerHTML = X_SVG;
      li.appendChild(x);
      ul.appendChild(li);
    });
    return ul;
  }

  function songsOf(reply) {
    return reply && Array.isArray(reply.songs) ? reply.songs : null;
  }

  function queueEdit(o) {
    var drag = null;
    var busy = 0;
    var version = 0;
    var removed = null;
    var lost = null;
    var chain = Promise.resolve();

    function clearRemoved() {
      if (!removed) return;
      clearTimeout(removed.timer);
      removed = null;
    }

    function change(next, url, body, failText, before) {
      var mine = ++version;
      busy++;
      o.set(next);
      chain = chain.then(function () {
        return send("POST", url, body).then(function (out) {
          busy--;
          if (version === mine) lost = null;
          if (version === mine && songsOf(out)) o.set(out);
          return true;
        }, function (err) {
          busy--;
          var stale = err && err.status === 409;
          var last = version === mine;
          var first = lost;
          if (!last && !first) lost = before;
          if (last) {
            lost = null;
            version++;
            o.set(first || before);
          }
          o.note(stale ? QUEUE_CHANGED_TEXT : failText);
          if (stale || !last || first) o.refetch();
          return false;
        });
      });
      return chain;
    }

    function withSongs(reply, songs) {
      return Object.assign({}, reply, { songs: songs });
    }

    function move(from, to, reply) {
      var songs = songsOf(reply || o.list());
      if (!songs || from === to || !songs[from] || to < 0 || to >= songs.length) return Promise.resolve(false);
      var before = reply || o.list();
      var next = songs.slice();
      var song = next.splice(from, 1)[0];
      next.splice(to, 0, song);
      clearRemoved();
      return change(withSongs(before, next), "/api/spotify/queue/move", { uri: song.uri, from: from, to: to },
        MOVE_FAIL_TEXT, before);
    }

    function remove(index) {
      var before = o.list();
      var songs = songsOf(before);
      if (!songs || !songs[index]) return Promise.resolve(false);
      var song = songs[index];
      var next = songs.slice();
      next.splice(index, 1);
      clearRemoved();
      var mine = removed = { text: "Removed " + ((song && song.title) || "Unknown song") + ".", song: song,
        index: index };
      mine.timer = setTimeout(function () {
        if (removed !== mine) return;
        removed = null;
        o.render();
      }, UNDO_MS);
      return change(withSongs(before, next), "/api/spotify/queue/remove", { uri: song.uri, index: index },
        REMOVE_FAIL_TEXT, before).then(function (ok) {
        if (!ok && removed === mine) {
          clearRemoved();
          o.render();
        }
        return ok;
      });
    }

    function undo() {
      if (!removed) return Promise.resolve(false);
      var gone = removed;
      clearRemoved();
      var before = o.list();
      var next = (songsOf(before) || []).slice();
      next.splice(Math.min(gone.index, next.length), 0, gone.song);
      return change(withSongs(before, next), "/api/spotify/queue/undo", undefined, UNDO_FAIL_TEXT, before);
    }

    function jump(index) {
      var before = o.list();
      var songs = songsOf(before);
      if (!songs || !songs[index]) return Promise.resolve(false);
      var song = songs[index];
      clearRemoved();
      var next = Object.assign({}, before, { songs: songs.slice(index + 1) });
      return change(next, "/api/spotify/queue/jump", { uri: song.uri, index: index }, JUMP_FAIL_TEXT, before);
    }

    function hold(reply, since) {
      return busy || since !== version ? o.list() : reply;
    }

    function shift(row, px) {
      row.style.transform = px ? "translateY(" + px + "px)" : "";
    }

    function place() {
      var d = drag;
      var n = d.mids.length;
      var dy = d.y - d.y0 + d.ul.scrollTop - d.scroll0;
      dy = Math.max(d.mids[0] - d.mids[d.from], Math.min(d.mids[n - 1] - d.mids[d.from], dy));
      var center = d.mids[d.from] + dy;
      var to = 0;
      d.mids.forEach(function (m, i) {
        if (i !== d.from && m < center) to++;
      });
      d.to = to;
      shift(d.li, dy);
      d.rows.forEach(function (row, i) {
        if (i === d.from) return;
        if (d.from < to && i > d.from && i <= to) shift(row, -d.h);
        else if (to < d.from && i >= to && i < d.from) shift(row, d.h);
        else shift(row, 0);
      });
    }

    function edge() {
      var d = drag;
      var box = d.ul.getBoundingClientRect();
      d.dir = d.y < box.top + EDGE_PX ? -1 : d.y > box.bottom - EDGE_PX ? 1 : 0;
      if (d.dir && !d.timer) {
        d.timer = setInterval(function () {
          if (drag !== d || !d.dir) return;
          var top = d.ul.scrollTop;
          d.ul.scrollTop = top + d.dir * EDGE_STEP_PX;
          if (d.ul.scrollTop !== top) place();
        }, EDGE_EVERY_MS);
      } else if (!d.dir && d.timer) {
        clearInterval(d.timer);
        d.timer = null;
      }
    }

    function end(e, keep) {
      var d = drag;
      if (!d || (e && e.pointerId !== d.id)) return;
      drag = null;
      clearInterval(d.timer);
      d.li.classList.remove("held");
      d.rows.forEach(function (row) { shift(row, 0); });
      if (keep && d.to !== d.from) move(d.from, d.to, d.reply);
      else o.render();
    }

    function down(e) {
      var grip = e.target && e.target.closest ? e.target.closest(".sp-grip") : null;
      if (!grip || drag || (e.button !== undefined && e.button !== 0)) return;
      var li = grip.closest("li");
      var ul = li && li.parentNode;
      if (!ul || !songsOf(o.list())) return;
      var rows = Array.prototype.slice.call(ul.querySelectorAll("li.sp-qrow"));
      var from = rows.indexOf(li);
      if (from < 0 || from >= songsOf(o.list()).length) return;
      var top = ul.getBoundingClientRect().top;
      drag = {
        li: li,
        ul: ul,
        rows: rows,
        from: from,
        to: from,
        y0: e.clientY,
        y: e.clientY,
        scroll0: ul.scrollTop,
        mids: rows.map(function (row) {
          var b = row.getBoundingClientRect();
          return b.top - top + ul.scrollTop + b.height / 2;
        }),
        h: li.getBoundingClientRect().height,
        reply: o.list(),
        id: e.pointerId,
        timer: null,
        dir: 0,
      };
      li.classList.add("held");
    }

    function moveTo(e) {
      if (!drag || e.pointerId !== drag.id) return;
      drag.y = e.clientY;
      place();
      edge();
    }

    if (typeof document !== "undefined" && document.addEventListener) {
      document.addEventListener("pointerdown", down);
      document.addEventListener("pointermove", moveTo);
      document.addEventListener("pointerup", function (e) { end(e, true); });
      document.addEventListener("pointercancel", function (e) { end(e, false); });
    }

    return {
      move: move,
      remove: remove,
      undo: undo,
      jump: jump,
      hold: hold,
      version: function () { return version; },
      dragging: function () { return !!drag; },
      removed: function () { return removed ? removed.text : null; },
    };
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
      var steady = null;
      es.onopen = function () {
        clearTimeout(steady);
        steady = setTimeout(function () { backoff = 1; }, STEADY_MS);
      };
      Object.keys(on).forEach(function (name) {
        [].concat(on[name]).forEach(function (fn) { es.addEventListener(name, fn); });
      });
      es.onerror = function () {
        clearTimeout(steady);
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
    formatClock: formatClock,
    formatMs: formatMs,
    progressAt: progressAt,
    nextPollMs: nextPollMs,
    backoffMs: backoffMs,
    staleText: staleText,
    deviceText: deviceText,
    queueText: queueText,
    queueNote: queueNote,
    queueRows: queueRows,
    queueEdit: queueEdit,
    transport: transport,
    nextBackoff: nextBackoff,
    events: events,
    holdStep: holdStep,
  };

  root.Player = Player;
  if (typeof module !== "undefined" && module.exports) module.exports = Player;
})(typeof window !== "undefined" ? window : globalThis);
