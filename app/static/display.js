(function (root) {
  "use strict";

  const P = root.Player || require("./player.js");
  const volumeStep = P.volumeStep;
  const nextBackoff = P.nextBackoff;
  const DEFAULTS = {
    interval_s: 20,
    transition: true,
    fit: "contain",
    shuffle: false,
    captions: false,
    channel: "photos",
    screen_id: null,
    channel_timeout_min: 5,
    clock_size: 5,
    caption_size: 5,
    clock_pos: "bottom-right",
    caption_pos: "bottom-left",
    clock_on_top: true,
    date_size: 3,
    date_pos: "bottom-right",
    date_on_top: false,
    date_show: true,
    cover_size: 3,
    cover_pos: "top-right",
    cover_on_top: true,
    cover_show: true,
    brightness: 100,
  };
  const MAX_POLL_MS = 120000;
  const SWIPE_PX = 80;
  const FLING_PX = 30;
  const FLING_V = 0.5;
  const SHADE = 0.6;
  const TAP_PX = 10;
  const BRIGHTNESS_MIN = 10;
  const BRIGHTNESS_MAX = 100;
  const CHANNELS = ["photos", "screen"];
  const INTERVAL_PRESETS = [5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600];
  const TIMEOUT_PRESETS = [0, 2, 5, 10, 30];
  const IDLE_PRESETS = [1, 2, 5, 10, 15, 30, 60, 120];
  const SIZE_PRESETS = [3, 4, 5, 6, 7, 8, 9, 10, 11, 12];
  const SIZE_FIELDS = ["clock_size", "date_size", "caption_size"];
  const KIOSK_RETRY_MS = 2000;
  const POSITIONS = [
    "top-left", "top-center", "top-right",
    "middle-left", "middle-center", "middle-right",
    "bottom-left", "bottom-center", "bottom-right",
  ];

  function validSize(v) {
    return Number.isInteger(v) && v >= 2 && v <= 12;
  }

  function applySettings(prev, incoming) {
    const base = Object.assign({}, DEFAULTS, prev || {});
    const s = incoming || {};
    const out = Object.assign({}, base);
    if (typeof s.interval_s === "number" && s.interval_s > 0) out.interval_s = s.interval_s;
    if ("transition" in s) out.transition = !!s.transition;
    if ("fit" in s) out.fit = s.fit === "cover" ? "cover" : "contain";
    if ("shuffle" in s) out.shuffle = !!s.shuffle;
    if ("captions" in s) out.captions = !!s.captions;
    if (CHANNELS.indexOf(s.channel) !== -1) out.channel = s.channel;
    if (s.screen_id === null || Number.isInteger(s.screen_id)) out.screen_id = s.screen_id;
    if (typeof s.channel_timeout_min === "number" && s.channel_timeout_min >= 0) {
      out.channel_timeout_min = s.channel_timeout_min;
    }
    if (validSize(s.clock_size)) out.clock_size = s.clock_size;
    if (validSize(s.caption_size)) out.caption_size = s.caption_size;
    if (POSITIONS.indexOf(s.clock_pos) !== -1) out.clock_pos = s.clock_pos;
    if (POSITIONS.indexOf(s.caption_pos) !== -1) out.caption_pos = s.caption_pos;
    if ("clock_on_top" in s) out.clock_on_top = !!s.clock_on_top;
    if (validSize(s.date_size)) out.date_size = s.date_size;
    if (POSITIONS.indexOf(s.date_pos) !== -1) out.date_pos = s.date_pos;
    if ("date_on_top" in s) out.date_on_top = !!s.date_on_top;
    if ("date_show" in s) out.date_show = !!s.date_show;
    if (validSize(s.cover_size)) out.cover_size = s.cover_size;
    if (POSITIONS.indexOf(s.cover_pos) !== -1) out.cover_pos = s.cover_pos;
    if ("cover_on_top" in s) out.cover_on_top = !!s.cover_on_top;
    if ("cover_show" in s) out.cover_show = !!s.cover_show;
    if (typeof s.brightness === "number" && isFinite(s.brightness)) out.brightness = clampBrightness(s.brightness);
    return out;
  }

  function textSize(v) {
    return Math.max(SIZE_PRESETS[0], v);
  }

  function clampBrightness(v) {
    return Math.max(BRIGHTNESS_MIN, Math.min(BRIGHTNESS_MAX, Math.round(v)));
  }

  function dimOpacity(v) {
    return (100 - clampBrightness(v)) / 100;
  }

  function overlayLayout(settings) {
    const s = applySettings(null, settings);
    const order = s.clock_on_top ? ["clock", "caption"] : ["caption", "clock"];
    const anchor = s.date_pos !== s.clock_pos && s.date_pos === s.caption_pos ? "caption" : "clock";
    order.splice(order.indexOf(anchor) + (s.date_on_top ? 0 : 1), 0, "date");
    if (s.cover_on_top) order.unshift("cover");
    else order.push("cover");
    return {
      clockCell: s.clock_pos,
      captionCell: s.caption_pos,
      dateCell: s.date_pos,
      coverCell: s.cover_pos,
      order: order,
    };
  }

  function spotifyScreenId(screens) {
    const list = Array.isArray(screens) ? screens : [];
    for (let i = 0; i < list.length; i++) {
      const screen = list[i];
      if (!screen || !Number.isInteger(screen.id) || !Array.isArray(screen.widgets)) continue;
      if (screen.widgets.some(function (w) { return w && w.kind === "spotify"; })) return screen.id;
    }
    return null;
  }

  function coverVisible(now, screens) {
    if (!now || now.linked !== true || now.playing !== true || now.on_board !== true || now.stale) return false;
    if (typeof now.cover !== "string" || !now.cover) return false;
    return spotifyScreenId(screens) !== null;
  }

  function formatDate(d) {
    return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  }

  function buildStops(screens) {
    const stops = [{ channel: "photos" }];
    (Array.isArray(screens) ? screens : []).forEach(function (screen) {
      if (screen && Number.isInteger(screen.id)) stops.push({ channel: "screen", screen_id: screen.id });
    });
    return stops;
  }

  function stopIndex(stops, settings) {
    const s = settings || {};
    let firstScreen = -1;
    for (let i = 0; i < stops.length; i++) {
      if (stops[i].channel !== s.channel) continue;
      if (s.channel !== "screen" || stops[i].screen_id === s.screen_id) return i;
      if (firstScreen === -1) firstScreen = i;
    }
    if (firstScreen !== -1) return firstScreen;
    return s.channel === "screen" ? -1 : 0;
  }

  function nextStop(stops, settings, step) {
    const n = stops.length;
    const d = step === undefined ? 1 : step;
    let i = stopIndex(stops, settings);
    if (i === -1) i = d > 0 ? n - 1 : n;
    return stops[(((i + d) % n) + n) % n];
  }

  function dragStop(stops, settings, dx) {
    return nextStop(stops, settings, dx < 0 ? 1 : -1);
  }

  function restOffset(channel, width) {
    return channel === "photos" ? width : 0;
  }

  function dragOffset(stops, settings, dx, width) {
    const s = settings || {};
    if (!dx) return restOffset(s.channel, width);
    const d = Math.max(-width, Math.min(width, dx));
    const target = dragStop(stops, s, dx);
    if (s.channel === "photos") {
      if (target.channel === "photos") return null;
      return d < 0 ? width + d : d - width;
    }
    return target.channel === "photos" ? d : null;
  }

  function swipeCommits(dx, dy, v) {
    if (Math.abs(dx) <= Math.abs(dy || 0)) return false;
    if (Math.abs(dx) > SWIPE_PX) return true;
    const speed = v || 0;
    return Math.abs(dx) > FLING_PX && Math.abs(speed) >= FLING_V && speed * dx > 0;
  }

  function panelCommits(dx, dy, v) {
    return dy > 0 && swipeCommits(dy, dx, v);
  }

  function holdsTouch(el) {
    return !!el && ((el.tagName === "INPUT" && el.type === "range") || !!(el.closest && el.closest(".sp-grip")));
  }

  function inScroller(el, styleOf) {
    for (; el && el.nodeType === 1; el = el.parentElement) {
      const oy = styleOf(el).overflowY;
      if ((oy === "auto" || oy === "scroll") && el.scrollHeight > el.clientHeight && el.scrollTop > 0) return true;
    }
    return false;
  }

  function panelOffset(dy, height, open) {
    const d = Math.max(-height, Math.min(height, dy || 0));
    return open ? Math.min(0, d) : Math.max(-height, -height + d);
  }

  function shadeOpacity(px, height) {
    if (!(height > 0)) return 0;
    return Math.round(SHADE * Math.max(0, Math.min(1, 1 + px / height)) * 1000) / 1000;
  }

  function nowRow(now) {
    if (!now || now.linked === false || !now.track) return { shown: false };
    const known = typeof now.volume === "number";
    return {
      shown: true,
      line: now.artist ? now.track + " - " + now.artist : String(now.track),
      toggle: now.playing ? "Pause" : "Play",
      known: known,
      volume: known ? now.volume + "%" : "--%",
    };
  }

  function nowInfo(now) {
    if (!now || now.linked === false) return null;
    return P.staleText(now) || P.deviceText(now);
  }

  function nearestPreset(presets, value) {
    if (typeof value !== "number" || !isFinite(value)) return presets[0];
    return presets.reduce(function (best, p) {
      return Math.abs(p - value) < Math.abs(best - value) ? p : best;
    });
  }

  function stepPreset(presets, value, step) {
    if (typeof value !== "number" || !isFinite(value)) return nearestPreset(presets, value);
    const first = presets[0];
    const last = presets[presets.length - 1];
    if (step > 0) {
      const up = presets.find(function (p) { return p > value; });
      return up === undefined ? Math.min(value, last) : up;
    }
    const down = presets.filter(function (p) { return p < value; }).pop();
    return down === undefined ? Math.max(value, first) : down;
  }

  function shouldReturn(now, last, timeoutMin, channel) {
    return channel !== "photos" && timeoutMin > 0 && now - last > timeoutMin * 60000;
  }

  function shuffleIds(ids, avoidFirst, rand) {
    rand = rand || Math.random;
    const out = ids.slice();
    for (let i = out.length - 1; i > 0; i--) {
      const j = Math.floor(rand() * (i + 1));
      const t = out[i];
      out[i] = out[j];
      out[j] = t;
    }
    if (out.length >= 2 && out[0] === avoidFirst) {
      const j = 1 + Math.floor(rand() * (out.length - 1));
      out[0] = out[j];
      out[j] = avoidFirst;
    }
    return out;
  }

  function buildOrder(ids, shuffle, lastId, rand) {
    return shuffle ? shuffleIds(ids, lastId, rand) : ids.slice();
  }

  function nextIndex(order, pos, ids, shuffle, rand) {
    if (order.length && pos + 1 < order.length) return { order: order, pos: pos + 1 };
    const lastId = order.length ? order[order.length - 1] : null;
    return { order: buildOrder(ids, shuffle, lastId, rand), pos: 0 };
  }

  function mergeList(oldOrder, newIds, currentId) {
    if (currentId === null || currentId === undefined) {
      return { id: newIds.length ? newIds[0] : null, removed: false };
    }
    if (newIds.indexOf(currentId) !== -1) return { id: currentId, removed: false };
    const start = oldOrder.indexOf(currentId);
    if (start !== -1) {
      for (let k = 1; k < oldOrder.length; k++) {
        const id = oldOrder[(start + k) % oldOrder.length];
        if (newIds.indexOf(id) !== -1) return { id: id, removed: true };
      }
    }
    return { id: newIds.length ? newIds[0] : null, removed: true };
  }

  function orderAround(ids, currentId, shuffle, rand) {
    if (currentId === null || ids.indexOf(currentId) === -1) {
      return { order: buildOrder(ids, shuffle, null, rand), pos: -1 };
    }
    if (shuffle) {
      const rest = ids.filter(function (id) { return id !== currentId; });
      return { order: [currentId].concat(shuffleIds(rest, null, rand)), pos: 0 };
    }
    return { order: ids.slice(), pos: ids.indexOf(currentId) };
  }

  function resumeOrder(ids, resumeId, shuffle, rand) {
    const o = orderAround(ids, resumeId === undefined ? null : resumeId, shuffle, rand);
    if (resumeId !== null && resumeId !== undefined && ids.indexOf(resumeId) !== -1) o.pos -= 1;
    return o;
  }

  function pollDelay(base, fails) {
    return P.backoffMs(null, fails, base, MAX_POLL_MS, 0);
  }

  const formatClock = P.formatClock;

  function focusPosition(photo) {
    const x = photo && typeof photo.focus_x === "number" ? photo.focus_x : 50;
    const y = photo && typeof photo.focus_y === "number" ? photo.focus_y : 50;
    return x + "% " + y + "%";
  }

  const Slideshow = {
    DEFAULTS: DEFAULTS,
    applySettings: applySettings,
    overlayLayout: overlayLayout,
    spotifyScreenId: spotifyScreenId,
    nowInfo: nowInfo,
    coverVisible: coverVisible,
    POSITIONS: POSITIONS,
    shuffleIds: shuffleIds,
    buildOrder: buildOrder,
    nextIndex: nextIndex,
    mergeList: mergeList,
    orderAround: orderAround,
    resumeOrder: resumeOrder,
    nextBackoff: nextBackoff,
    pollDelay: pollDelay,
    formatClock: formatClock,
    formatDate: formatDate,
    CHANNELS: CHANNELS,
    buildStops: buildStops,
    nextStop: nextStop,
    SWIPE_PX: SWIPE_PX,
    dragStop: dragStop,
    restOffset: restOffset,
    dragOffset: dragOffset,
    swipeCommits: swipeCommits,
    panelCommits: panelCommits,
    inScroller: inScroller,
    panelOffset: panelOffset,
    nowRow: nowRow,
    volumeStep: volumeStep,
    INTERVAL_PRESETS: INTERVAL_PRESETS,
    TIMEOUT_PRESETS: TIMEOUT_PRESETS,
    IDLE_PRESETS: IDLE_PRESETS,
    nearestPreset: nearestPreset,
    stepPreset: stepPreset,
    shouldReturn: shouldReturn,
    focusPosition: focusPosition,
    clampBrightness: clampBrightness,
    dimOpacity: dimOpacity,
  };

  root.Slideshow = Slideshow;
  if (typeof module !== "undefined" && module.exports) module.exports = Slideshow;
  if (typeof document === "undefined") return;

  const RETRY_MS = 5000;
  const LOAD_TIMEOUT_MS = 15000;
  const CAPTION_FADE_MS = 500;
  const IDLE_CHECK_MS = 15000;
  const SLIDE_MS = 250;
  const VELOCITY_MS = 100;
  const SPLASH_FADE_MS = 500;
  const COVER_POLL_MS = 15000;
  const COVER_END_MS = 1000;
  const NOW_POLL_MS = 15000;
  const NOW_AFTER_TAP_MS = 1000;
  const NOW_NOTE_MS = 3000;
  const VOLUME_STEP = 2;
  const PAUSE_MS = 60 * 60000;
  const PHOTOS_ICON = '<svg class="w95-icon-img" viewBox="0 0 32 32" aria-hidden="true"><rect x="2" y="5" width="28" height="22" fill="#000"/><rect x="3" y="6" width="26" height="20" fill="#c0c0c0"/><rect x="5" y="8" width="22" height="16" fill="#00ffff"/><polygon points="5,24 13,14 19,21 22,18 27,24" fill="#008000"/><rect x="21" y="10" width="4" height="4" fill="#ffff00"/></svg>';
  const SCREEN_ICON = '<svg class="w95-icon-img" viewBox="0 0 32 32" aria-hidden="true"><rect x="2" y="4" width="28" height="20" fill="#000"/><rect x="3" y="5" width="26" height="18" fill="#c0c0c0"/><rect x="5" y="7" width="22" height="14" fill="#000080"/><rect x="7" y="9" width="8" height="2" fill="#00ffff"/><rect x="7" y="13" width="12" height="2" fill="#00ffff"/><rect x="24" y="22" width="2" height="1" fill="#00ff00"/><rect x="13" y="24" width="6" height="3" fill="#808080"/><rect x="8" y="27" width="16" height="2" fill="#000"/><rect x="9" y="27" width="14" height="1" fill="#c0c0c0"/></svg>';

  const layerA = document.getElementById("layer-a");
  const layerB = document.getElementById("layer-b");
  const captionEl = document.getElementById("caption");
  const clockEl = document.getElementById("clock");
  const dateEl = document.getElementById("date");
  const coverEl = document.getElementById("cover");
  const channelEl = document.getElementById("channel");
  const overlayEl = document.getElementById("overlay");
  const splashEl = document.getElementById("splash");
  const dimEl = document.getElementById("dim");
  const panelEl = document.getElementById("control-panel");
  const shadeEl = document.getElementById("cp-shade");
  const screensEl = document.getElementById("cp-screens");
  const iconStops = new WeakMap();
  const speakerEl = document.getElementById("cp-speaker");
  const speakerStateEl = document.getElementById("cp-speaker-state");
  const sliderEl = document.getElementById("cp-brightness");
  const sliderValueEl = document.getElementById("cp-brightness-value");
  const brightErrorEl = document.getElementById("cp-brightness-error");
  const confirmEl = document.getElementById("cp-confirm");
  const confirmErrorEl = document.getElementById("cp-confirm-error");
  const rebootEl = document.getElementById("cp-restart-yes");
  const nowEl = document.getElementById("cp-now");
  const nowLineEl = document.getElementById("cp-now-line");
  const nowInfoEl = document.getElementById("cp-now-info");
  const nowHereEl = document.getElementById("cp-now-here");
  const nowPlayEls = ["cp-now-prev", "cp-now-toggle", "cp-now-next", "cp-now-shuffle", "cp-now-vol-row", "cp-now-down",
    "cp-now-up", "cp-now-volume"]
    .map(function (id) { return document.getElementById(id); });
  const nowToggleEl = document.getElementById("cp-now-toggle");
  const nowShuffleEl = document.getElementById("cp-now-shuffle");
  const nowDownEl = document.getElementById("cp-now-down");
  const nowUpEl = document.getElementById("cp-now-up");
  const nowVolumeEl = document.getElementById("cp-now-volume");
  const nowSliderEl = document.getElementById("cp-now-slider");
  const photoCtlEl = document.getElementById("cp-photos");
  const photoPauseEl = document.getElementById("cp-photo-pause");
  const photoNoteEl = document.getElementById("cp-photo-note");
  const photoButtonEls = ["cp-photo-prev", "cp-photo-pause", "cp-photo-next", "cp-photo-hide"]
    .map(function (id) { return document.getElementById(id); });
  const kioskEl = document.getElementById("cp-kiosk");
  const kioskErrorEl = document.getElementById("cp-kiosk-error");
  const KIOSK_PRESETS = {
    interval_s: INTERVAL_PRESETS,
    channel_timeout_min: TIMEOUT_PRESETS,
    speaker_idle_minutes: IDLE_PRESETS,
    clock_size: SIZE_PRESETS,
    date_size: SIZE_PRESETS,
    caption_size: SIZE_PRESETS,
  };
  const collsEl = document.getElementById("cp-kiosk-colls");
  const nightNoteEl = document.getElementById("cp-kiosk-night-note");

  const state = {
    photos: [],
    byId: {},
    order: [],
    pos: -1,
    settings: applySettings(null, null),
    stops: buildStops([]),
    screens: [],
    now: null,
    currentId: null,
    resumeId: null,
    reportedId: null,
    shownAt: 0,
    timer: null,
    upcoming: null,
    loading: false,
    showToken: 0,
    needPhotos: true,
    needSettings: true,
    needEmpty: false,
    front: layerA,
    back: layerB,
  };
  let captionTimer = null;
  let captionText = "";
  let lastActivity = Date.now();
  let touchStart = null;
  let lastMove = null;
  let dragging = false;
  let sliding = false;
  let tvDrag = false;
  let shownId = null;
  let coverTouch = null;
  let coverEndTimer = null;
  let panelOpen = false;
  let panelDrag = false;
  let panelSliding = false;
  let sliderDrag = false;
  let speakerOn = false;
  let speakerBusy = false;
  let rebootBusy = false;
  let restarting = false;
  let nowData = null;
  let nowTimer = null;
  let nowSeq = 0;
  let nowLast = null;
  let nowNote = null;
  let nowNoteTimer = null;
  let speakerSeq = 0;
  let coverSeq = 0;
  let coverFails = 0;
  let coverSkip = 0;
  let nowFails = 0;
  let kioskData = null;
  let kioskSeq = 0;
  let kioskPending = 0;
  let kioskRetry = null;
  let collSeq = 0;
  let collPending = 0;
  let pausedUntil = 0;
  let hideBusy = false;

  function ids() {
    return state.photos.map(function (p) { return p.id; });
  }

  const fetchJson = P.getJSON;
  const nowSend = P.commands(showNowNote, function () {
    nowLater(NOW_AFTER_TAP_MS);
  });
  const volumeChain = P.volumeChain({
    shown: function () {
      return nowData ? nowData.volume : null;
    },
    fresh: function () {
      nowSeq++;
      clearTimeout(nowTimer);
      return P.freshVolume();
    },
    skip: function () {
      nowLater(NOW_AFTER_TAP_MS);
    },
    set: function (next) {
      if (!nowData) return;
      nowData.volume = next;
      renderNow(nowData);
    },
    put: function (next) {
      return nowSend("PUT", "/api/spotify/volume", { percent: next });
    },
  });
  const nowModes = P.modes({
    now: function () {
      return nowData;
    },
    render: function () {
      renderNow(nowLast);
    },
    send: function (method, url, body) {
      nowSeq++;
      return nowSend(method, url, body);
    },
    moved: function () {},
  });
  const nowTransport = P.transport({
    now: function () {
      return nowData;
    },
    set: renderNow,
    render: function () {
      renderNow(nowLast);
    },
    list: function () {
      return null;
    },
    setList: function () {},
  });
  const nowPressEls = { previous: "cp-now-prev", next: "cp-now-next", "play-here": "cp-now-here" };

  function transitionMs() {
    return state.settings.transition ? 1000 : 0;
  }

  function behindScreen() {
    return state.settings.channel !== "photos" && state.currentId !== null;
  }

  function schedule(delay) {
    clearTimeout(state.timer);
    state.timer = null;
    if (panelOpen || behindScreen()) return;
    if (pausedUntil && delay === undefined) return;
    if (delay === undefined) {
      const interval = state.settings.interval_s * 1000;
      if (!state.order.length) delay = Math.min(RETRY_MS, interval);
      else delay = Math.max(0, state.shownAt + interval - Date.now());
    }
    state.timer = setTimeout(tick, delay);
  }

  function applyDom() {
    [layerA, layerB].forEach(function (l) {
      l.classList.toggle("cover", state.settings.fit === "cover");
      l.classList.toggle("instant", !state.settings.transition);
    });
    if (!state.settings.captions) hideCaption();
    placeOverlay(state.settings);
    applyChannel();
    if (!sliderDrag) applyBrightness(state.settings.brightness);
    if (sliderEl && !sliderDrag) showSlider(state.settings.brightness);
  }

  function applyBrightness(v) {
    dimEl.style.opacity = String(dimOpacity(v));
  }

  function viewHeight() {
    return root.innerHeight || 0;
  }

  function saveBrightness(v) {
    applyBrightness(v);
    if (v === state.settings.brightness) return;
    state.settings = applySettings(state.settings, { brightness: v });
    fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ brightness: v }),
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      if (brightErrorEl) brightErrorEl.hidden = true;
    }).catch(function () {
      if (brightErrorEl) {
        showPhotoNote("");
        brightErrorEl.textContent = "Could not save the brightness. Try again.";
        brightErrorEl.hidden = false;
      }
      loadSettings();
    });
  }

  function placeOverlay(settings) {
    const rootStyle = document.documentElement.style;
    rootStyle.setProperty("--clock-size", textSize(settings.clock_size) + "vh");
    rootStyle.setProperty("--caption-size", textSize(settings.caption_size) + "vh");
    rootStyle.setProperty("--date-size", textSize(settings.date_size) + "vh");
    rootStyle.setProperty("--cover-size", String(settings.cover_size));
    dateEl.hidden = !settings.date_show;
    showCover();
    const layout = overlayLayout(settings);
    const nodes = { clock: clockEl, caption: captionEl, date: dateEl, cover: coverEl };
    const cells = {
      clock: document.getElementById("cell-" + layout.clockCell),
      caption: document.getElementById("cell-" + layout.captionCell),
      date: document.getElementById("cell-" + layout.dateCell),
      cover: document.getElementById("cell-" + layout.coverCell),
    };
    const placed = layout.order.every(function (name, i) {
      if (nodes[name].parentNode !== cells[name]) return false;
      const later = layout.order.slice(i + 1).filter(function (n) { return cells[n] === cells[name]; });
      return !later.length || nodes[name].nextElementSibling === nodes[later[0]];
    });
    if (!placed) {
      layout.order.forEach(function (name) {
        cells[name].appendChild(nodes[name]);
      });
    }
    fitCaption();
  }

  function captionRoom(vw, gap) {
    const cell = captionEl.parentNode;
    const area = overlayEl.getBoundingClientRect();
    const row = cell.id.split("-")[1];
    const col = cell.id.split("-")[2];
    const mid = area.left + area.width / 2;
    let room = Math.min(0.9 * vw, area.width);
    [clockEl, dateEl, coverEl].forEach(function (el) {
      if (el.hidden || !el.parentNode || el.parentNode === cell || el.parentNode.id.split("-")[1] !== row) return;
      const b = el.getBoundingClientRect();
      if (!b.width) return;
      if (col === "left") room = Math.min(room, b.left - gap - area.left);
      else if (col === "right") room = Math.min(room, area.right - b.right - gap);
      else {
        const half = b.left >= mid ? b.left - mid : b.right <= mid ? mid - b.right : 0;
        room = Math.min(room, 2 * (half - gap));
      }
    });
    return Math.max(0, room);
  }

  function captionClear(vw, vh) {
    const b = captionEl.getBoundingClientRect();
    if (b.left < -0.5 || b.top < -0.5 || b.right > vw + 0.5 || b.bottom > vh + 0.5) return false;
    if (captionEl.scrollHeight > captionEl.clientHeight + 1) return false;
    return [clockEl, dateEl, coverEl].every(function (el) {
      if (el.hidden) return true;
      const o = el.getBoundingClientRect();
      return !o.width || o.right <= b.left || o.left >= b.right || o.bottom <= b.top || o.top >= b.bottom;
    });
  }

  function fitCaption() {
    const vw = viewWidth();
    const vh = viewHeight();
    captionEl.textContent = captionText;
    captionEl.style.fontSize = "";
    captionEl.style.maxWidth = "";
    if (!captionText || !vw || !vh || !captionEl.parentNode) return;
    const set = textSize(state.settings.caption_size) * vh / 100;
    const floor = Math.min(set, Math.max(set * 0.6, vh * 0.03));
    captionEl.style.maxWidth = captionRoom(vw, vw * 0.03) + "px";
    for (let size = set; ; size = Math.max(floor, size - set * 0.1)) {
      captionEl.style.fontSize = size + "px";
      if (captionClear(vw, vh)) return;
      if (size <= floor) break;
    }
    let lo = 0;
    let hi = captionText.length;
    while (lo < hi) {
      const n = Math.ceil((lo + hi) / 2);
      captionEl.textContent = captionText.slice(0, n).trimEnd() + "...";
      if (captionClear(vw, vh)) lo = n;
      else hi = n - 1;
    }
    captionEl.textContent = captionText.slice(0, lo).trimEnd() + "...";
  }

  function setCaption(text) {
    captionText = text;
    fitCaption();
  }

  function showCover() {
    const on = state.settings.cover_show && coverVisible(state.now, state.screens);
    if (on && coverEl.getAttribute("src") !== state.now.cover) coverEl.src = state.now.cover;
    const was = coverEl.hidden;
    coverEl.hidden = !on;
    if (was !== coverEl.hidden) fitCaption();
  }

  function pollCover() {
    const mine = ++coverSeq;
    if (state.settings.channel !== "photos") return;
    if (!state.settings.cover_show || spotifyScreenId(state.screens) === null) {
      state.now = null;
      showCover();
      return;
    }
    return fetchJson("/api/spotify/now").then(function (now) {
      if (mine !== coverSeq) return;
      coverFailed(now && now.stale);
      state.now = now;
      coverAtEnd(now);
      showCover();
    }, function () {
      if (mine !== coverSeq) return;
      coverFailed(true);
      state.now = null;
      showCover();
    });
  }

  function coverFailed(failed) {
    coverFails = failed ? coverFails + 1 : 0;
    coverSkip = pollDelay(COVER_POLL_MS, coverFails) / COVER_POLL_MS - 1;
  }

  function coverTick() {
    if (coverSkip > 0) {
      coverSkip--;
      return;
    }
    pollCover();
  }

  function coverAtEnd(now) {
    clearTimeout(coverEndTimer);
    coverEndTimer = null;
    if (!now || !now.playing || typeof now.progress_ms !== "number" || !now.duration_ms) return;
    const left = now.duration_ms - now.progress_ms + COVER_END_MS;
    if (left < COVER_POLL_MS) coverEndTimer = setTimeout(pollCover, Math.max(left, COVER_END_MS));
  }

  function openSpotify() {
    const id = spotifyScreenId(state.screens);
    if (id === null || sliding || dragging || state.settings.channel !== "photos") return;
    markActivity();
    const stop = { channel: "screen", screen_id: id };
    showStop(tvScreen(), stop);
    slideChannel(0, function () { setChannel(stop); });
  }

  function onCoverStart(e) {
    const t = e.changedTouches[0];
    coverTouch = t && e.touches.length === 1 ? { x: t.clientX, y: t.clientY } : null;
  }

  function onCoverMove(e) {
    const t = e.changedTouches[0];
    if (!coverTouch || !t) return;
    if (Math.abs(t.clientX - coverTouch.x) > TAP_PX || Math.abs(t.clientY - coverTouch.y) > TAP_PX) coverTouch = null;
  }

  function onCoverEnd(e) {
    const t = e.changedTouches[0];
    const start = coverTouch;
    coverTouch = null;
    if (!start || !t) return;
    if (Math.abs(t.clientX - start.x) > TAP_PX || Math.abs(t.clientY - start.y) > TAP_PX) return;
    openSpotify();
  }

  function applyChannel() {
    const url = "/tv";
    if (channelEl.getAttribute("src") !== url) channelEl.src = url;
    renderPhotoCtl();
    if (dragging || sliding) return;
    channelEl.style.transform = state.settings.channel === "photos" ? "translateX(100vw)" : "translateX(0px)";
  }

  function viewWidth() {
    return root.innerWidth || 0;
  }

  function moveChannel(px) {
    channelEl.style.transform = "translateX(" + px + "px)";
  }

  function slideChannel(px, done) {
    sliding = true;
    channelEl.classList.remove("drag");
    channelEl.classList.add("slide");
    moveChannel(px);
    setTimeout(function () {
      channelEl.classList.remove("slide");
      sliding = false;
      if (done) done();
      applyChannel();
    }, SLIDE_MS);
  }

  function tvScreen() {
    try {
      const w = channelEl.contentWindow;
      const tv = w && w.TvScreen;
      return tv && typeof tv.dragTo === "function" ? tv : null;
    } catch (e) {
      return null;
    }
  }

  function screenTarget(dx) {
    if (!dx || state.settings.channel !== "screen") return null;
    const stop = dragStop(state.stops, state.settings, dx);
    return stop.channel === "screen" ? stop.screen_id : null;
  }

  function slideTv(pending, done) {
    sliding = true;
    Promise.resolve(pending).catch(function () {}).then(function () {
      sliding = false;
      if (done) done();
      applyChannel();
    });
  }

  function setChannel(stop) {
    const body = { channel: stop.channel };
    if (stop.channel === "screen") body.screen_id = stop.screen_id;
    const s = state.settings;
    if (body.channel === s.channel && (body.channel !== "screen" || body.screen_id === s.screen_id)) {
      return;
    }
    state.settings = applySettings(state.settings, body);
    applyChannel();
    if (body.channel === "photos") {
      pollCover();
      if (!state.loading) schedule();
    }
    fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
    }).catch(function () {
      loadSettings();
    });
  }

  function markActivity() {
    lastActivity = Date.now();
  }

  function frameLeft(e) {
    const node = e.target;
    const doc = node && (node.ownerDocument || node);
    if (!doc || doc === document || !channelEl.getBoundingClientRect) return 0;
    return channelEl.getBoundingClientRect().left;
  }

  function touchPoint(e) {
    const t = e.changedTouches[0];
    return t ? { x: t.clientX + frameLeft(e), y: t.clientY, t: Date.now() } : null;
  }

  function releaseVelocity(start, p, axis) {
    const k = axis || "x";
    for (let i = 0; i < start.samples.length; i++) {
      const dt = p.t - start.samples[i].t;
      if (dt <= VELOCITY_MS) return dt > 0 ? (p[k] - start.samples[i][k]) / dt : 0;
    }
    return 0;
  }

  function onTouchStart(e) {
    markActivity();
    const p = sliding || panelSliding || holdsTouch(e.target) ? null : touchPoint(e);
    touchStart = p ? { x: p.x, y: p.y, samples: [p], grab: panelGrab(e) } : null;
    lastMove = null;
    shownId = null;
    if (e.target && e.target.addEventListener) {
      e.target.addEventListener("touchmove", onTouchMove, { passive: true });
      e.target.addEventListener("touchend", onTouchEnd, { passive: true, once: true });
      e.target.addEventListener("touchcancel", onTouchCancel, { passive: true, once: true });
    }
  }

  function onTouchMove(e) {
    if (!touchStart || sliding || e === lastMove) return;
    lastMove = e;
    const p = touchPoint(e);
    if (!p) return;
    touchStart.samples.push(p);
    if (touchStart.samples.length > 20) touchStart.samples.shift();
    const dx = p.x - touchStart.x;
    const dy = p.y - touchStart.y;
    if (panelMove(dx, dy)) return;
    const lx = Math.abs(dx) > Math.abs(dy) ? dx : 0;
    const target = screenTarget(lx);
    const tv = tvScreen();
    if (target !== null && tv) {
      dragging = true;
      tvDrag = true;
      tv.dragTo(lx, target);
      return;
    }
    if (tvDrag && tv) tv.dragTo(0, null);
    tvDrag = false;
    const px = dragOffset(state.stops, state.settings, lx, viewWidth());
    if (px === null) return;
    if (lx && state.settings.channel === "photos") showStop(tv, dragStop(state.stops, state.settings, lx));
    dragging = true;
    channelEl.classList.add("drag");
    moveChannel(px);
  }

  function showStop(tv, stop) {
    if (!tv || typeof tv.show !== "function" || stop.channel !== "screen" || stop.screen_id === shownId) return;
    shownId = stop.screen_id;
    tv.show(stop.screen_id);
  }

  function onTouchEnd(e) {
    endTouch(e, touchPoint(e));
  }

  function onTouchCancel(e) {
    endTouch(e, touchStart ? { x: touchStart.x, y: touchStart.y, t: Date.now() } : null);
  }

  function endTouch(e, p) {
    markActivity();
    if (e.target && e.target.removeEventListener) {
      e.target.removeEventListener("touchmove", onTouchMove);
      e.target.removeEventListener("touchend", onTouchEnd);
      e.target.removeEventListener("touchcancel", onTouchCancel);
    }
    const start = touchStart;
    if (!start || !p) return;
    touchStart = null;
    const dx = p.x - start.x;
    const dy = p.y - start.y;
    if (panelEnd(start, p, dx, dy)) return;
    const wasDragging = dragging;
    const wasTv = tvDrag;
    dragging = false;
    tvDrag = false;
    const width = viewWidth();
    const tv = tvScreen();
    if (!swipeCommits(dx, dy, releaseVelocity(start, p))) {
      if (wasTv && tv) slideTv(tv.cancel());
      else if (wasDragging) slideChannel(restOffset(state.settings.channel, width));
      return;
    }
    const stop = dragStop(state.stops, state.settings, dx);
    if (screenTarget(dx) !== null && tv) {
      tv.dragTo(dx, stop.screen_id);
      slideTv(tv.commit(), function () { setChannel(stop); });
      return;
    }
    if (wasTv && tv) tv.dragTo(0, null);
    const px = dragOffset(state.stops, state.settings, dx < 0 ? -width : width, width);
    if (px === null) {
      channelEl.classList.remove("drag");
      setChannel(stop);
      return;
    }
    if (state.settings.channel === "photos") showStop(tv, stop);
    slideChannel(px, function () { setChannel(stop); });
  }

  function inPanelScroller(el) {
    const pane = el && el.closest ? el.closest(".cp-kiosk-pane, .cp-strip") : null;
    return !!pane && (pane.scrollHeight > pane.clientHeight || pane.scrollWidth > pane.clientWidth);
  }

  function panelGrab(e) {
    if (!panelEl || !confirmEl.hidden) return false;
    if (inPanelScroller(e.target)) return false;
    return panelOpen || !inScroller(e.target, function (el) {
      return el.ownerDocument.defaultView.getComputedStyle(el);
    });
  }

  function panelMove(dx, dy) {
    if (!panelEl) return false;
    const steep = Math.abs(dy) > Math.abs(dx);
    if (panelOpen) {
      if (panelDrag || (touchStart.grab && dy < 0 && steep)) {
        panelDrag = true;
        movePanel(panelOffset(dy, viewHeight(), true));
      }
      return true;
    }
    if (!panelDrag) {
      if (!touchStart.grab || dy <= 0 || !steep) return false;
      if (dragging) {
        dragging = false;
        channelEl.classList.remove("drag");
        moveChannel(restOffset(state.settings.channel, viewWidth()));
      }
      if (tvDrag) {
        tvDrag = false;
        const tv = tvScreen();
        if (tv) tv.dragTo(0, null);
      }
      panelDrag = true;
      preparePanel();
    }
    movePanel(panelOffset(dy, viewHeight(), false));
    return true;
  }

  function panelEnd(start, p, dx, dy) {
    const wasPanel = panelDrag;
    panelDrag = false;
    if (!wasPanel) return panelOpen;
    const v = releaseVelocity(start, p, "y");
    if (panelOpen) {
      if (dy < 0 && swipeCommits(dy, dx, v)) closePanel();
      else slidePanel(0);
    } else if (panelCommits(dx, dy, v)) {
      openPanel();
    } else {
      closePanel();
    }
    return true;
  }

  function movePanel(px) {
    panelEl.style.transform = "translateY(" + px + "px)";
    if (shadeEl) shadeEl.style.opacity = String(shadeOpacity(px, viewHeight()));
  }

  function slidePanel(px, done) {
    panelSliding = true;
    panelEl.classList.add("slide");
    if (shadeEl) shadeEl.classList.add("slide");
    movePanel(px);
    setTimeout(function () {
      panelEl.classList.remove("slide");
      if (shadeEl) shadeEl.classList.remove("slide");
      panelSliding = false;
      if (done) done();
    }, SLIDE_MS);
  }

  function preparePanel() {
    if (!panelEl.hidden) return;
    confirmEl.hidden = true;
    kioskEl.hidden = true;
    renderScreens();
    showSlider(state.settings.brightness);
    renderNow(nowData);
    showPhotoNote("");
    brightErrorEl.hidden = true;
    renderPhotoCtl();
    movePanel(-viewHeight());
    panelEl.hidden = false;
    if (shadeEl) shadeEl.hidden = false;
    showCurrentIcon();
    loadNow();
  }

  function openPanel() {
    preparePanel();
    panelOpen = true;
    schedule();
    slidePanel(0);
  }

  function closePanel() {
    if (!panelEl || (!panelOpen && panelEl.hidden)) return;
    panelOpen = false;
    panelDrag = false;
    confirmEl.hidden = true;
    kioskEl.hidden = true;
    if (!state.loading) schedule();
    slidePanel(-viewHeight(), function () {
      if (panelOpen) return;
      panelEl.hidden = true;
      if (shadeEl) shadeEl.hidden = true;
      clearTimeout(nowTimer);
      nowTimer = null;
    });
  }

  function renderScreens() {
    screensEl.textContent = "";
    addIcon(PHOTOS_ICON, "Photos", { channel: "photos" });
    state.screens.forEach(function (screen) {
      if (screen && Number.isInteger(screen.id)) {
        addIcon(SCREEN_ICON, String(screen.name || ""), { channel: "screen", screen_id: screen.id });
      }
    });
  }

  function isCurrent(stop) {
    const s = state.settings;
    if (stop.channel === "photos") return s.channel === "photos";
    return s.channel === "screen" && s.screen_id === stop.screen_id;
  }

  function markCurrentIcon() {
    screensEl.querySelectorAll(".cp-icon").forEach(function (b) {
      const on = isCurrent(iconStops.get(b));
      b.classList.toggle("on", on);
      if (on) b.setAttribute("aria-current", "true");
      else b.removeAttribute("aria-current");
    });
  }

  function showCurrentIcon() {
    const b = screensEl.querySelector(".cp-icon.on");
    const li = b ? b.parentElement : null;
    screensEl.scrollLeft = li ? Math.max(0, li.offsetLeft + li.offsetWidth - screensEl.clientWidth) : 0;
  }

  function addIcon(svg, name, stop) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    b.className = "w95-icon cp-icon";
    if (isCurrent(stop)) {
      b.classList.add("on");
      b.setAttribute("aria-current", "true");
    }
    b.innerHTML = svg;
    const label = document.createElement("span");
    label.className = "w95-icon-label";
    label.textContent = name;
    b.appendChild(label);
    iconStops.set(b, stop);
    b.addEventListener("click", function () { pickStop(stop); });
    li.appendChild(b);
    screensEl.appendChild(li);
  }

  function pickStop(stop) {
    markActivity();
    closePanel();
    if (stop.channel === "photos") {
      if (state.settings.channel !== "photos") setChannel(stop);
      return;
    }
    shownId = null;
    showStop(tvScreen(), stop);
    slideChannel(0, function () { setChannel(stop); });
  }

  function showSlider(v) {
    sliderEl.value = String(v);
    sliderValueEl.textContent = v + "%";
  }

  function onSliderInput() {
    markActivity();
    sliderDrag = true;
    const v = clampBrightness(Number(sliderEl.value));
    sliderValueEl.textContent = v + "%";
    applyBrightness(v);
  }

  function onSliderChange() {
    markActivity();
    sliderDrag = false;
    saveBrightness(clampBrightness(Number(sliderEl.value)));
  }

  function renderSpeaker(text, on) {
    speakerOn = on;
    speakerEl.setAttribute("aria-checked", on ? "true" : "false");
    speakerStateEl.textContent = text;
  }

  function speakerError(err) {
    renderSpeaker(err && err.status === 503 ? "Helper not running" : "Speaker status unknown", false);
  }

  function loadSpeaker() {
    const mine = ++speakerSeq;
    return fetchJson("/api/sound/status").then(function (s) {
      if (mine !== speakerSeq) return;
      const on = !!(s && s.speaker && s.speaker.connected);
      renderSpeaker(on ? "Connected" : "Off", on);
    }, function (err) {
      if (mine === speakerSeq) speakerError(err);
    });
  }

  function postJson(url) {
    return fetch(url, { method: "POST" }).then(function (r) {
      if (!r.ok) {
        const err = new Error("HTTP " + r.status);
        err.status = r.status;
        throw err;
      }
    });
  }

  function toggleSpeaker() {
    markActivity();
    if (speakerBusy) return;
    speakerBusy = true;
    speakerEl.disabled = true;
    const on = speakerOn;
    speakerSeq++;
    renderSpeaker(on ? "Disconnecting..." : "Connecting...", !on);
    postJson(on ? "/api/sound/disconnect" : "/api/sound/connect").then(loadSpeaker, function (err) {
      if (err.status === 503) speakerError(err);
      else return loadSpeaker().then(function () {
        speakerStateEl.textContent = on ? "Could not disconnect the speaker. Try again." : "Could not connect the speaker. Try again.";
      });
    }).then(function () {
      speakerBusy = false;
      speakerEl.disabled = false;
    });
  }

  function renderNow(now) {
    const row = nowRow(now);
    const info = nowNote || nowTransport.starting() || nowInfo(now);
    nowLast = now;
    nowData = row.shown ? now : null;
    nowEl.hidden = !row.shown && !info;
    nowInfoEl.textContent = info || "";
    nowInfoEl.hidden = !info;
    nowHereEl.hidden = !(now && now.linked !== false && now.device && !now.on_board);
    nowPlayEls.forEach(function (el) { el.hidden = !row.shown; });
    const down = nowTransport.pressed();
    Object.keys(nowPressEls).forEach(function (key) {
      document.getElementById(nowPressEls[key]).classList.toggle("down", down === key);
    });
    nowLineEl.hidden = !row.shown;
    if (!row.shown) return;
    nowLineEl.textContent = row.line;
    nowLineEl.title = row.line;
    nowToggleEl.textContent = row.toggle;
    const free = P.modesOn(now);
    nowShuffleEl.disabled = !free;
    nowShuffleEl.classList.toggle("on", free && !!now.shuffle);
    nowShuffleEl.setAttribute("aria-pressed", free && now.shuffle ? "true" : "false");
    nowDownEl.disabled = !row.known;
    nowUpEl.disabled = !row.known;
    nowSliderEl.disabled = !row.known;
    if (row.known) nowSliderEl.value = String(now.volume);
    nowVolumeEl.textContent = row.volume;
  }

  function nowLater(ms) {
    clearTimeout(nowTimer);
    nowTimer = panelEl.hidden ? null : setTimeout(loadNow, ms);
  }

  function loadNow() {
    if (!panelEl || panelEl.hidden) return;
    clearTimeout(nowTimer);
    nowTimer = null;
    const mine = ++nowSeq;
    if (!speakerBusy) loadSpeaker();
    return fetchJson("/api/spotify/now").then(function (now) {
      if (mine !== nowSeq) return;
      nowFails = now && now.stale ? nowFails + 1 : 0;
      renderNow(nowTransport.hold(nowModes.hold(volumeChain.hold(now))));
    }, function () {
      if (mine !== nowSeq) return;
      nowFails++;
      renderNow(nowLast && nowLast.linked !== false ? Object.assign({}, nowLast, { stale: true, reason: "unreachable" })
        : { linked: true, stale: true, reason: "unreachable" });
    }).then(function () {
      if (mine === nowSeq) nowLater(pollDelay(NOW_POLL_MS, nowFails));
    });
  }

  function showNowNote(text) {
    nowNote = text;
    clearTimeout(nowNoteTimer);
    nowNoteTimer = setTimeout(function () {
      nowNote = null;
      if (!panelEl.hidden) renderNow(nowLast);
    }, NOW_NOTE_MS);
    renderNow(nowLast);
  }

  function nowTap(action) {
    markActivity();
    if (!nowData && action !== "play-here") return;
    if (action === "toggle") {
      action = nowData.playing ? "pause" : "play";
      nowData.playing = !nowData.playing;
      renderNow(nowData);
      nowSeq++;
      nowSend("POST", "/api/spotify/" + action);
      return;
    }
    const request = function () {
      nowSeq++;
      return nowSend("POST", "/api/spotify/" + action);
    };
    if (action === "next") nowTransport.next(request);
    else nowTransport.start(action, request);
  }

  function nowVolumeTap(delta) {
    markActivity();
    if (!nowData || typeof nowData.volume !== "number") return;
    volumeChain(delta);
  }

  function nowVolumeSlide() {
    markActivity();
    if (!nowData || typeof nowData.volume !== "number") return;
    volumeChain.to(Number(nowSliderEl.value));
  }

  function renderPhotoCtl() {
    if (!photoCtlEl) return;
    markCurrentIcon();
    photoCtlEl.hidden = state.settings.channel !== "photos";
    photoPauseEl.textContent = pausedUntil ? "Resume" : "Pause";
    photoButtonEls.forEach(function (el) { el.disabled = !state.order.length; });
  }

  function showPhotoNote(text) {
    photoNoteEl.textContent = text;
    photoNoteEl.hidden = !text;
    if (text) brightErrorEl.hidden = true;
  }

  function photoAt(pos) {
    const id = state.order[pos];
    state.upcoming = null;
    state.pos = pos;
    if (id === state.currentId && !state.loading) return;
    show(id);
  }

  function photoNext() {
    markActivity();
    if (state.order.length) advance();
  }

  function photoPrevious() {
    markActivity();
    const n = state.order.length;
    if (n) photoAt(((state.pos - 1) % n + n) % n);
  }

  function photoPause() {
    markActivity();
    pausedUntil = pausedUntil ? 0 : Date.now() + PAUSE_MS;
    renderPhotoCtl();
  }

  function endPause() {
    if (!pausedUntil || Date.now() < pausedUntil) return;
    pausedUntil = 0;
    renderPhotoCtl();
    if (!state.loading) schedule();
  }

  function hidePhoto() {
    markActivity();
    const id = state.currentId;
    if (id === null || hideBusy || !state.order.length) return;
    hideBusy = true;
    showPhotoNote("Hidden. Turn it back on from the phone Photos page.");
    advance();
    fetch("/api/photos/" + id, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: false }),
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
    }).catch(function () {
      showPhotoNote("Could not hide the photo. Try again.");
      const pos = state.order.indexOf(id);
      if (pos !== -1) photoAt(pos);
    }).then(function () {
      hideBusy = false;
    });
  }

  function askRestart() {
    markActivity();
    confirmErrorEl.hidden = true;
    confirmEl.hidden = false;
  }

  function cancelRestart() {
    markActivity();
    confirmEl.hidden = true;
  }

  function restartBoard() {
    markActivity();
    if (rebootBusy) return;
    rebootBusy = true;
    rebootEl.disabled = true;
    postJson("/api/sound/reboot").then(showRestarting, function (err) {
      confirmErrorEl.textContent = err.status === 503
        ? "Helper not running. The board was not restarted."
        : "Could not restart the board. Try again.";
      confirmErrorEl.hidden = false;
    }).then(function () {
      rebootBusy = false;
      rebootEl.disabled = false;
    });
  }

  function showRestarting() {
    restarting = true;
    confirmEl.hidden = true;
    const label = splashEl.querySelector("#label");
    if (label) label.textContent = "Home Board is restarting...";
    splashEl.classList.remove("fade");
    splashEl.hidden = false;
  }

  function kioskLabel(field, v) {
    if (SIZE_FIELDS.indexOf(field) !== -1) return String(textSize(v));
    if (field === "interval_s") return v + " s";
    if (field === "channel_timeout_min" && v === 0) return "Never";
    return v + " min";
  }

  function renderKiosk(data) {
    kioskData = data;
    Object.keys(KIOSK_PRESETS).forEach(function (field) {
      document.getElementById("cp-kiosk-" + field).textContent =
        typeof data[field] === "number" ? kioskLabel(field, data[field]) : "";
    });
    kioskEl.querySelectorAll("input[data-field]").forEach(function (input) {
      const v = data[input.dataset.field];
      input.checked = input.type === "radio" ? v === input.value : !!v;
    });
    nightNoteEl.textContent = nightNote(data);
  }

  function clockText(hhmm) {
    const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm || "");
    if (!m) return "";
    const h = Number(m[1]);
    return (h % 12 || 12) + ":" + m[2] + " " + (h < 12 ? "AM" : "PM");
  }

  function nightNote(data) {
    const start = clockText(data.night_start);
    const end = clockText(data.night_end);
    if (!start || !end) return "";
    return data.night_brightness + "% from " + start + ", " + data.day_brightness + "% from " + end +
      ". Times and levels are changed on the phone.";
  }

  function collRow(c) {
    const li = document.createElement("li");
    const label = document.createElement("label");
    label.className = "w95-check";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = !!c.active;
    input.dataset.coll = String(c.id);
    input.addEventListener("change", function () { collChange(c.id, input.checked); });
    const name = document.createElement("span");
    name.className = "cp-coll-name";
    name.textContent = c.name;
    const count = document.createElement("span");
    count.className = "cp-coll-count";
    count.textContent = "(" + c.count + ")";
    label.append(input, name, count);
    li.appendChild(label);
    return li;
  }

  function renderColls(list) {
    collsEl.replaceChildren.apply(collsEl, (Array.isArray(list) ? list : []).map(collRow));
    root.ShowAll.apply(collsEl, {
      ticked: function (li) { return li.querySelector("input").checked; },
    });
  }

  function loadColls() {
    const seq = collSeq;
    return fetchJson("/api/collections").then(function (list) {
      if (!collPending && seq === collSeq) renderColls(list);
    });
  }

  function collChange(id, active) {
    markActivity();
    const seq = ++collSeq;
    collPending += 1;
    fetch("/api/collections/" + id, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ active: active }),
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function () {
      collPending -= 1;
      if (seq === collSeq) kioskErrorEl.hidden = true;
    }, function () {
      collPending -= 1;
      kioskErrorEl.textContent = "Could not save that setting. Try again.";
      kioskErrorEl.hidden = false;
      loadColls().catch(function () {});
    });
  }

  function showTab(name) {
    kioskEl.querySelectorAll(".cp-tab").forEach(function (tab) {
      const on = tab.dataset.tab === name;
      tab.classList.toggle("on", on);
      tab.setAttribute("aria-selected", on ? "true" : "false");
      document.getElementById(tab.getAttribute("aria-controls")).hidden = !on;
    });
  }

  function loadKiosk(retry) {
    clearTimeout(kioskRetry);
    const seq = kioskPending ? -1 : kioskSeq;
    return Promise.all([
      fetchJson("/api/settings").then(function (data) {
        if (!kioskPending && seq === kioskSeq) renderKiosk(data);
      }),
      loadColls(),
    ]).then(function () {
      if (retry) kioskErrorEl.hidden = true;
    }, function () {
      if (kioskEl.hidden) return;
      kioskErrorEl.textContent = "Could not load the settings. Trying again.";
      kioskErrorEl.hidden = false;
      kioskRetry = setTimeout(function () { loadKiosk(true); }, KIOSK_RETRY_MS);
    });
  }

  function openKiosk() {
    markActivity();
    kioskErrorEl.hidden = true;
    if (kioskData) renderKiosk(kioskData);
    showTab("photos");
    kioskEl.hidden = false;
    loadKiosk();
  }

  function closeKiosk() {
    markActivity();
    clearTimeout(kioskRetry);
    kioskEl.hidden = true;
  }

  function putKiosk(field, value) {
    markActivity();
    const body = {};
    body[field] = value;
    renderKiosk(Object.assign({}, kioskData, body));
    if (SIZE_FIELDS.indexOf(field) !== -1) setSettings(body);
    const seq = ++kioskSeq;
    kioskPending += 1;
    fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (data) {
      kioskPending -= 1;
      if (seq !== kioskSeq) return;
      kioskErrorEl.hidden = true;
      renderKiosk(data);
    }, function () {
      kioskPending -= 1;
      kioskErrorEl.textContent = "Could not save that setting. Try again.";
      kioskErrorEl.hidden = false;
      loadKiosk();
      if (SIZE_FIELDS.indexOf(field) !== -1) loadSettings();
    });
  }

  function kioskStep(button) {
    if (!kioskData) return;
    const field = button.dataset.field;
    const next = stepPreset(KIOSK_PRESETS[field], kioskData[field], Number(button.dataset.step));
    if (next === kioskData[field]) return markActivity();
    putKiosk(field, next);
  }

  function kioskChange(input) {
    if (!kioskData) return;
    putKiosk(input.dataset.field, input.type === "radio" ? input.value : input.checked);
  }

  function hookKiosk() {
    document.getElementById("cp-settings").addEventListener("click", openKiosk);
    document.getElementById("cp-kiosk-close").addEventListener("click", closeKiosk);
    document.getElementById("cp-kiosk-done").addEventListener("click", closeKiosk);
    kioskEl.querySelectorAll(".cp-rocker").forEach(function (b) {
      b.addEventListener("click", function () { kioskStep(b); });
    });
    kioskEl.querySelectorAll("input[data-field]").forEach(function (input) {
      input.addEventListener("change", function () { kioskChange(input); });
    });
    kioskEl.querySelectorAll(".cp-tab").forEach(function (tab) {
      tab.addEventListener("click", function () {
        markActivity();
        showTab(tab.dataset.tab);
      });
    });
  }

  function hookPanel() {
    document.getElementById("cp-close").addEventListener("click", function () {
      markActivity();
      closePanel();
    });
    if (shadeEl) shadeEl.addEventListener("click", function () {
      markActivity();
      if (panelOpen) closePanel();
    });
    speakerEl.addEventListener("click", toggleSpeaker);
    sliderEl.addEventListener("input", onSliderInput);
    sliderEl.addEventListener("change", onSliderChange);
    document.getElementById("cp-restart").addEventListener("click", askRestart);
    document.getElementById("cp-restart-no").addEventListener("click", cancelRestart);
    rebootEl.addEventListener("click", restartBoard);
    document.getElementById("cp-now-prev").addEventListener("click", function () { nowTap("previous"); });
    nowToggleEl.addEventListener("click", function () { nowTap("toggle"); });
    nowHereEl.addEventListener("click", function () { nowTap("play-here"); });
    document.getElementById("cp-now-next").addEventListener("click", function () { nowTap("next"); });
    nowShuffleEl.addEventListener("click", function () {
      markActivity();
      nowModes.shuffle();
    });
    nowDownEl.addEventListener("click", function () { nowVolumeTap(-VOLUME_STEP); });
    nowUpEl.addEventListener("click", function () { nowVolumeTap(VOLUME_STEP); });
    nowSliderEl.addEventListener("input", nowVolumeSlide);
    document.getElementById("cp-photo-prev").addEventListener("click", photoPrevious);
    photoPauseEl.addEventListener("click", photoPause);
    document.getElementById("cp-photo-next").addEventListener("click", photoNext);
    document.getElementById("cp-photo-hide").addEventListener("click", hidePhoto);
    hookKiosk();
  }

  function hookFrame() {
    let doc = null;
    try {
      doc = channelEl.contentDocument;
    } catch (e) {
      doc = null;
    }
    if (!doc) return;
    doc.addEventListener("touchstart", onTouchStart, { passive: true });
    doc.addEventListener("touchmove", onTouchMove, { passive: true });
    doc.addEventListener("touchend", onTouchEnd, { passive: true });
    doc.addEventListener("touchcancel", onTouchCancel, { passive: true });
  }

  function checkIdle() {
    endPause();
    const s = state.settings;
    if (panelOpen && !panelDrag && !restarting && shouldReturn(Date.now(), lastActivity, s.channel_timeout_min, "panel")) {
      closePanel();
    }
    if (dragging || sliding || !shouldReturn(Date.now(), lastActivity, s.channel_timeout_min, s.channel)) return;
    slideChannel(viewWidth(), function () { setChannel({ channel: "photos" }); });
  }

  function setSettings(data) {
    const prev = state.settings;
    state.settings = applySettings(prev, data);
    applyDom();
    if (prev.channel !== "photos" && state.settings.channel === "photos") {
      pollCover();
      if (!state.loading) schedule();
    }
    if (prev.shuffle !== state.settings.shuffle && state.order.length) {
      const o = state.currentId === null
        ? resumeOrder(ids(), state.resumeId, state.settings.shuffle)
        : orderAround(ids(), state.currentId, state.settings.shuffle);
      state.order = o.order;
      state.pos = o.pos;
      state.upcoming = null;
    }
    if (prev.interval_s !== state.settings.interval_s && state.currentId !== null && !state.loading) {
      schedule();
    }
  }

  function loadSettings() {
    const seq = kioskPending ? -1 : kioskSeq;
    return fetchJson("/api/settings").then(function (data) {
      state.needSettings = false;
      setSettings(data);
      if (kioskEl && !kioskPending && seq === kioskSeq) renderKiosk(data);
    }, function () {
      state.needSettings = true;
    });
  }

  function screensKey(list) {
    return JSON.stringify(list.map(function (s) { return s && [s.id, s.name]; }));
  }

  function loadScreens() {
    return fetchJson("/api/screens").then(function (list) {
      const next = Array.isArray(list) ? list : [];
      const changed = screensKey(next) !== screensKey(state.screens);
      state.stops = buildStops(list);
      state.screens = next;
      showCover();
      if (panelOpen && changed) {
        const x = screensEl.scrollLeft;
        renderScreens();
        screensEl.scrollLeft = x;
      }
    }, function () {});
  }

  function setPhotos(list) {
    const hadCurrent = state.currentId !== null;
    const newIds = list.map(function (p) { return p.id; });
    const m = mergeList(state.order, newIds, state.currentId);
    state.photos = list;
    state.byId = {};
    list.forEach(function (p) { state.byId[p.id] = p; });
    [layerA, layerB].forEach(function (l) {
      const p = state.byId[l.dataset.id];
      if (p) l.style.objectPosition = focusPosition(p);
    });
    state.upcoming = null;
    if (!newIds.length) {
      state.order = [];
      state.pos = -1;
      state.currentId = null;
      showEmpty();
      return { restart: false };
    }
    hideEmpty();
    const o = hadCurrent
      ? orderAround(newIds, m.id, state.settings.shuffle)
      : resumeOrder(newIds, state.resumeId, state.settings.shuffle);
    state.order = o.order;
    state.pos = o.pos;
    if (m.removed) state.pos -= 1;
    return { restart: m.removed || !hadCurrent };
  }

  function loadPhotos() {
    return fetchJson("/api/photos").then(function (list) {
      state.needPhotos = false;
      const r = setPhotos(list);
      renderPhotoCtl();
      return r;
    }, function () {
      state.needPhotos = true;
      return null;
    });
  }

  function loadResume() {
    return fetchJson("/api/display/current").then(function (data) {
      if (data && typeof data.id === "number") {
        state.resumeId = data.id;
        state.reportedId = data.id;
      }
    }, function () {});
  }

  function reportCurrent(id) {
    if (id === state.reportedId) return;
    state.reportedId = id;
    fetch("/api/display/current", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: id }),
    }).catch(function () {});
  }

  function hideSplash(delay) {
    if (restarting || !splashEl || splashEl.hidden || splashEl.classList.contains("fade")) return;
    setTimeout(function () {
      splashEl.classList.add("fade");
      setTimeout(function () { splashEl.hidden = true; }, SPLASH_FADE_MS);
    }, delay);
  }

  function emptyEl() {
    return document.getElementById("empty");
  }

  function showEmpty() {
    state.showToken++;
    state.loading = false;
    [layerA, layerB].forEach(function (l) {
      l.hidden = true;
      l.classList.remove("front");
    });
    hideCaption();
    const el = emptyEl();
    if (el) {
      el.hidden = false;
      hideSplash(0);
      return;
    }
    state.needEmpty = true;
    fetch("/", { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.text();
    }).then(function (html) {
      const found = new DOMParser().parseFromString(html, "text/html").getElementById("empty");
      if (!found || emptyEl()) return;
      state.needEmpty = false;
      const node = document.importNode(found, true);
      node.hidden = state.photos.length > 0;
      document.body.insertBefore(node, overlayEl);
      if (!node.hidden) hideSplash(0);
    }).catch(function () {});
  }

  function hideEmpty() {
    state.needEmpty = false;
    const el = emptyEl();
    if (el) el.hidden = true;
    layerA.hidden = false;
    layerB.hidden = false;
  }

  function hideCaption() {
    clearTimeout(captionTimer);
    captionTimer = null;
    captionEl.classList.remove("show");
  }

  function showCaption(photo) {
    const text = state.settings.captions && photo.caption ? photo.caption : "";
    const shown = captionEl.classList.contains("show");
    if (shown && !captionTimer && captionText === text) return;
    hideCaption();
    if (!text) return;
    if (!shown) {
      setCaption(text);
      captionEl.classList.add("show");
      return;
    }
    captionTimer = setTimeout(function () {
      captionTimer = null;
      setCaption(text);
      captionEl.classList.add("show");
    }, CAPTION_FADE_MS);
  }

  function preload(token) {
    if (token !== state.showToken || !state.order.length) return;
    state.upcoming = nextIndex(state.order, state.pos, ids(), state.settings.shuffle);
    const id = state.upcoming.order[state.upcoming.pos];
    const photo = state.byId[id];
    if (!photo || id === state.currentId) return;
    const layer = state.back;
    layer.onload = layer.onerror = null;
    layer.dataset.id = String(id);
    layer.style.objectPosition = focusPosition(photo);
    layer.src = photo.url;
  }

  function swap(layer, photo, token) {
    state.back = state.front;
    state.front = layer;
    layer.style.objectPosition = focusPosition(photo);
    layer.classList.add("front");
    state.back.classList.remove("front");
    state.currentId = photo.id;
    state.shownAt = Date.now();
    state.resumeId = null;
    reportCurrent(photo.id);
    showCaption(photo);
    hideSplash(transitionMs());
    schedule();
    setTimeout(function () { preload(token); }, transitionMs() + 50);
  }

  function show(id) {
    const photo = state.byId[id];
    if (!photo) {
      schedule(RETRY_MS);
      return;
    }
    const token = ++state.showToken;
    const layer = state.back;
    let done = false;
    let watchdog = null;
    state.loading = true;

    function finish(ok) {
      if (done || token !== state.showToken) return;
      done = true;
      clearTimeout(watchdog);
      layer.onload = layer.onerror = null;
      state.loading = false;
      if (ok) {
        swap(layer, photo, token);
      } else {
        delete layer.dataset.id;
        state.needPhotos = true;
        schedule(RETRY_MS);
      }
    }

    const same = layer.dataset.id === String(id) && layer.getAttribute("src") === photo.url;
    if (same && layer.complete && layer.naturalWidth) {
      finish(true);
      return;
    }
    layer.onload = function () { finish(true); };
    layer.onerror = function () { finish(false); };
    watchdog = setTimeout(function () { finish(false); }, LOAD_TIMEOUT_MS);
    if (same && !layer.complete) return;
    layer.dataset.id = String(id);
    if (layer.getAttribute("src") === photo.url) layer.removeAttribute("src");
    layer.src = photo.url;
  }

  function advance() {
    if (!state.order.length) {
      schedule();
      return;
    }
    const next = state.upcoming || nextIndex(state.order, state.pos, ids(), state.settings.shuffle);
    state.upcoming = null;
    state.order = next.order;
    state.pos = next.pos;
    const id = state.order[state.pos];
    if (id === state.currentId && state.front.dataset.id === String(id)) {
      state.shownAt = Date.now();
      showCaption(state.byId[id]);
      schedule();
      return;
    }
    show(id);
  }

  function tick() {
    clearTimeout(state.timer);
    state.timer = null;
    if (behindScreen()) return;
    if (state.needSettings) loadSettings();
    if (state.needEmpty && !state.photos.length) showEmpty();
    const wait = state.needPhotos ? loadPhotos() : Promise.resolve();
    wait.then(advance);
  }

  function onPhotosChanged() {
    loadPhotos().then(function (r) {
      if (!r || !r.restart) return;
      state.shownAt = -Infinity;
      schedule(0);
    });
  }

  function onSettingsChanged() {
    loadSettings();
  }

  function connect() {
    P.events({
      "hello": function () {
        loadScreens();
        onSettingsChanged();
        onPhotosChanged();
        pollCover();
        loadNow();
      },
      "photos_changed": function () {
        markActivity();
        onPhotosChanged();
        if (kioskEl && !kioskEl.hidden) loadColls().catch(function () {});
      },
      "settings_changed": function () {
        markActivity();
        onSettingsChanged();
      },
      "lists_changed": function () {
        markActivity();
        loadScreens();
      },
      "events_changed": markActivity,
      "spotify_changed": [pollCover, loadNow],
    });
  }

  function updateClock() {
    const now = new Date();
    clockEl.textContent = formatClock(now);
    dateEl.textContent = formatDate(now);
    fitCaption();
    setTimeout(updateClock, 60000 - now.getSeconds() * 1000 - now.getMilliseconds() + 20);
  }

  function start() {
    applyDom();
    updateClock();
    if (root.addEventListener) root.addEventListener("resize", fitCaption);
    document.addEventListener("touchstart", onTouchStart, { passive: true });
    document.addEventListener("touchmove", onTouchMove, { passive: true });
    document.addEventListener("touchend", onTouchEnd, { passive: true });
    document.addEventListener("touchcancel", onTouchCancel, { passive: true });
    channelEl.onload = hookFrame;
    if (panelEl) hookPanel();
    coverEl.addEventListener("touchstart", onCoverStart, { passive: true });
    coverEl.addEventListener("touchmove", onCoverMove, { passive: true });
    coverEl.addEventListener("touchend", onCoverEnd, { passive: true });
    coverEl.addEventListener("touchcancel", function () { coverTouch = null; }, { passive: true });
    setInterval(coverTick, COVER_POLL_MS);
    setInterval(checkIdle, IDLE_CHECK_MS);
    Promise.all([loadResume(), loadSettings(), loadScreens()]).then(function () {
      pollCover();
      return loadPhotos();
    }).then(function () {
      if (state.currentId === null && !state.loading) schedule(0);
      connect();
    });
  }

  start();
})(typeof window !== "undefined" ? window : globalThis);
