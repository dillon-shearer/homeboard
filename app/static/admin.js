(function (root) {
  "use strict";

  function moveId(ids, from, to) {
    var out = ids.slice();
    if (from < 0 || from >= out.length || to < 0 || to >= out.length) return out;
    var item = out.splice(from, 1)[0];
    out.splice(to, 0, item);
    return out;
  }

  var TYPES = ["image/jpeg", "image/jpg", "image/pjpeg", "image/png", "image/heic", "image/heif", "image/webp"];
  var EXTS = ["jpg", "jpeg", "png", "heic", "heif", "webp"];

  function isSupported(file) {
    var type = (file.type || "").toLowerCase();
    var ext = ((file.name || "").split(".").pop() || "").toLowerCase();
    if (TYPES.indexOf(type) !== -1 || EXTS.indexOf(ext) !== -1) return true;
    return type === "" || type === "application/octet-stream" || type.indexOf("image/") === 0;
  }

  function photoPatch(photo, captionText, enabled) {
    var text = (captionText || "").trim();
    var caption = text === "" ? null : text;
    var patch = {};
    if (caption !== (photo.caption || null)) patch.caption = caption;
    if (enabled !== !!photo.enabled) patch.enabled = enabled;
    return patch;
  }

  function sameIds(a, b) {
    if (a.length !== b.length) return false;
    var x = a.slice().sort();
    var y = b.slice().sort();
    for (var i = 0; i < x.length; i++) if (x[i] !== y[i]) return false;
    return true;
  }

  function mergeOrder(all, tabIds) {
    var known = tabIds.filter(function (id) { return all.indexOf(id) !== -1; });
    var next = 0;
    return all.map(function (id) {
      return known.indexOf(id) !== -1 ? known[next++] : id;
    });
  }

  function nameError(status, detail, fallback) {
    if (status === 422 && /already/.test(detail || "")) return "That name is already used.";
    return fallback;
  }

  function focusAxis(start, delta, overflow) {
    if (!(overflow > 0.5)) return 50;
    var v = start - (delta * 100) / overflow;
    return Math.round(Math.min(100, Math.max(0, v)));
  }

  function focusFromDrag(start, dx, dy, photo, frame) {
    var pw = photo.width || 1;
    var ph = photo.height || 1;
    var scale = Math.max(frame.width / pw, frame.height / ph);
    return {
      x: focusAxis(start.x, dx, pw * scale - frame.width),
      y: focusAxis(start.y, dy, ph * scale - frame.height),
    };
  }

  function svgIcon(d) {
    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 12 12");
    svg.setAttribute("aria-hidden", "true");
    var path = document.createElementNS(ns, "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
    return svg;
  }

  var ICON_EYE_OFF = "M1 6C3 3 9 3 11 6C9 9 3 9 1 6ZM5 6a1 1 0 1 0 2 0a1 1 0 1 0-2 0M1.5 10.5L10.5 1.5";
  var ICON_TICK = "M2 6.5L5 9.5L10.5 2.5";

  function makeBadge(cls) {
    var badge = document.createElement("span");
    badge.className = "badge " + cls;
    badge.setAttribute("aria-hidden", "true");
    return badge;
  }

  function setBadge(tile, cls, on, fill) {
    var badge = tile.querySelector("." + cls);
    if (!on) {
      if (badge) tile.removeChild(badge);
      return;
    }
    if (badge) return;
    badge = makeBadge(cls);
    fill(badge);
    tile.insertBefore(badge, tile.querySelector(".tile-handle"));
  }

  function tileLabel(p) {
    return "Photo" + (p.caption ? ": " + p.caption : "") + (p.enabled ? "" : ", hidden from the board");
  }

  function setTileState(tile, p) {
    tile.classList.toggle("disabled", !p.enabled);
    tile.setAttribute("data-caption", p.caption || "");
    var open = tile.querySelector(".tile-open");
    open.setAttribute("aria-label", tileLabel(p));
    open.querySelector("img").alt = p.caption || "";
    setBadge(tile, "badge-hidden", !p.enabled, function (b) {
      b.appendChild(svgIcon(ICON_EYE_OFF));
    });
    setBadge(tile, "badge-cc", !!p.caption, function (b) {
      b.textContent = "CC";
    });
    setBadge(tile, "badge-none", Array.isArray(p.collection_ids) && !p.collection_ids.length, function (b) {
      b.textContent = "No collection";
    });
  }

  function buildTile(p) {
    var tile = document.createElement("div");
    tile.className = "tile";
    tile.setAttribute("data-id", p.id);
    var open = document.createElement("button");
    open.type = "button";
    open.className = "tile-open";
    open.setAttribute("aria-haspopup", "dialog");
    var img = document.createElement("img");
    img.src = p.thumb_url;
    img.loading = "lazy";
    img.decoding = "async";
    img.draggable = false;
    open.appendChild(img);
    tile.appendChild(open);

    var handle = document.createElement("span");
    handle.className = "tile-handle";
    handle.draggable = true;
    handle.title = "Drag to reorder";
    handle.setAttribute("aria-hidden", "true");
    var grip = makeBadge("badge-handle");
    grip.textContent = String.fromCharCode(0x2261);
    handle.appendChild(grip);
    tile.appendChild(handle);
    setTileState(tile, p);
    return tile;
  }

  function runLimited(items, limit, worker) {
    return new Promise(function (resolve) {
      var next = 0;
      var active = 0;
      function finish() {
        active--;
        pump();
      }
      function pump() {
        if (next >= items.length && active === 0) {
          resolve();
          return;
        }
        while (active < limit && next < items.length) {
          var item = items[next++];
          active++;
          var job;
          try {
            job = Promise.resolve(worker(item));
          } catch (err) {
            job = Promise.resolve();
          }
          job.then(finish, finish);
        }
      }
      pump();
    });
  }

  var LOW_DISK_BYTES = 1e9;
  var MAX_BACKOFF_S = 30;

  function diskWarning(freeBytes) {
    if (typeof freeBytes !== "number" || freeBytes >= LOW_DISK_BYTES) return "";
    return "Card almost full: " + (Math.max(0, freeBytes) / 1e9).toFixed(1) + " GB left";
  }

  var Admin = { moveId: moveId, runLimited: runLimited, isSupported: isSupported, photoPatch: photoPatch, buildTile: buildTile, setTileState: setTileState, diskWarning: diskWarning, focusFromDrag: focusFromDrag, sameIds: sameIds, mergeOrder: mergeOrder, nameError: nameError };
  root.Admin = Admin;
  if (typeof module !== "undefined" && module.exports) module.exports = Admin;
  if (typeof document === "undefined") return;

  var TYPE_ERROR = "Only JPEG, PNG, HEIC and WebP photos";
  var UPLOAD_LIMIT = 2;
  var SERVER_ERRORS = {
    "too large": "This photo is too large",
    "cannot open": "This file could not be opened as a photo",
    "unsupported format": TYPE_ERROR,
    "processing failed": "The photo could not be processed",
    "save failed": "The photo could not be saved",
    "already on the board": "This photo is already on the board"
  };
  var STATUS_MS = 10000;
  var FIRST_PAGE = 12;
  var PAGE = 24;
  var TOAST_MS = 4000;
  var TOAST_FADE_MS = 400;

  function $(id) {
    return document.getElementById(id);
  }

  function getJSON(url) {
    return fetch(url, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  function plainError(text) {
    if (!text) return "Upload failed";
    return SERVER_ERRORS[text] || text.charAt(0).toUpperCase() + text.slice(1);
  }

  function errorFromResponse(xhr) {
    var body = null;
    try {
      body = JSON.parse(xhr.responseText);
    } catch (e) {
      body = null;
    }
    if (body && body.errors && body.errors.length) return plainError(body.errors[0].error);
    if (body && typeof body.detail === "string") return plainError(body.detail);
    if (xhr.status === 413) return SERVER_ERRORS["too large"];
    return "Upload failed (error " + xhr.status + ")";
  }

  function setCount(n) {
    $("photo-count").textContent = n + (n === 1 ? " photo" : " photos");
  }

  var nowShowingId = null;

  function loadStatus() {
    return getJSON("/api/status").then(function (s) {
      setDisplayState(s.display_connected ? "Display online" : "Display offline");
      nowShowingId = s.current_photo_id == null ? null : s.current_photo_id;
      renderNowShowing();
      var warn = diskWarning(s.disk_free_bytes);
      $("disk-warning").textContent = warn;
      $("disk-warning").hidden = !warn;
    }).catch(function () {
      setDisplayState("Server not reachable");
    });
  }

  function renderNowShowing() {
    var img = $("now-thumb");
    var p = nowShowingId == null ? null : findPhoto(nowShowingId);
    if (!p) {
      img.hidden = true;
      return;
    }
    if (img.getAttribute("src") !== p.thumb_url) img.src = p.thumb_url;
    img.alt = "On the TV now" + (p.caption ? ": " + p.caption : "");
    img.title = "On the TV now";
    img.hidden = false;
  }

  function setDisplayState(text) {
    $("display-state").textContent = text;
  }

  var photos = [];
  var shown = FIRST_PAGE;

  function findPhoto(id) {
    for (var i = 0; i < photos.length; i++) if (photos[i].id === id) return photos[i];
    return null;
  }

  var collections = [];
  var tab = null;
  var collEdit = null;
  var naming = false;

  function gridUrl() {
    return tab == null ? "/api/photos?all=1" : "/api/photos?all=1&collection=" + tab;
  }

  function currentCollection() {
    for (var i = 0; i < collections.length; i++) if (collections[i].id === tab) return collections[i];
    return null;
  }

  function findCollection(id) {
    for (var i = 0; i < collections.length; i++) if (collections[i].id === id) return collections[i];
    return null;
  }

  function loadCollections() {
    return getJSON("/api/collections").then(function (list) {
      collections = Array.isArray(list) ? list : [];
      if (tab != null && !currentCollection()) {
        tab = null;
        shown = FIRST_PAGE;
      }
      renderTabs();
    }).catch(function () {});
  }

  function tabButton(id, on) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "tab" + (on ? " on" : "");
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", on ? "true" : "false");
    b.setAttribute("data-id", id);
    return b;
  }

  function tabText(b, cls, text) {
    var span = document.createElement("span");
    span.className = cls;
    span.textContent = text;
    b.appendChild(span);
  }

  function renderTabs() {
    var tabs = $("tabs");
    var act = document.activeElement;
    var keep = act && act.parentNode === tabs ? act.getAttribute("data-id") : null;
    tabs.textContent = "";
    var all = tabButton("all", tab == null);
    tabText(all, "tab-name", "All photos");
    tabs.appendChild(all);
    collections.forEach(function (c) {
      var b = tabButton(String(c.id), c.id === tab);
      if (c.active) b.appendChild(svgIcon(ICON_TICK));
      tabText(b, "tab-name", c.name);
      tabText(b, "tab-count", "(" + c.count + ")");
      b.setAttribute("aria-label", c.name + ", " + c.count + (c.count === 1 ? " photo" : " photos") + (c.active ? ", showing on the board" : ""));
      tabs.appendChild(b);
    });
    var add = document.createElement("button");
    add.type = "button";
    add.className = "tab add";
    add.setAttribute("data-id", "add");
    add.title = "New collection";
    add.setAttribute("aria-label", "New collection");
    add.textContent = "+";
    tabs.appendChild(add);
    renderBar();
    if (keep === null) return;
    for (var i = 0; i < tabs.children.length; i++) {
      if (tabs.children[i].getAttribute("data-id") === keep) tabs.children[i].focus();
    }
  }

  function renderBar() {
    var c = currentCollection();
    $("coll-bar").hidden = !c;
    if (c) $("coll-active").checked = !!c.active;
    $("grid-empty").textContent = c
      ? "Nothing in this collection yet. Tap Add Photos, or open a photo and tick " + c.name + "."
      : "No photos yet. Tap Add Photos to start.";
  }

  function selectTab(id) {
    if (id === tab || drag) return;
    tab = id;
    shown = FIRST_PAGE;
    photos = [];
    $("grid").textContent = "";
    $("grid-empty").hidden = true;
    $("show-more").hidden = true;
    renderTabs();
    return refreshGrid();
  }

  function onTabsClick(e) {
    var b = e.target.closest && e.target.closest(".tab");
    if (!b) return;
    var id = b.getAttribute("data-id");
    if (id === "add") openName();
    else selectTab(id === "all" ? null : Number(id));
  }

  function onActiveChange() {
    var c = currentCollection();
    if (!c) return;
    var on = $("coll-active").checked;
    c.active = on;
    renderTabs();
    return send("PATCH", "/api/collections/" + c.id, { active: on }).catch(function () {
      c.active = !on;
      renderTabs();
      showError("Could not save the collection. Try again.");
    });
  }

  function errorText(err, fallback) {
    if (!err || !err.response) return Promise.resolve(fallback);
    return err.response.json().then(function (body) {
      return nameError(err.status, body && body.detail, fallback);
    }, function () {
      return fallback;
    });
  }

  function openName() {
    if (dialogTile || collEdit != null || naming) return;
    naming = true;
    $("name-input").value = "";
    $("name-dialog").hidden = false;
    $("name-input").focus();
  }

  function closeName() {
    $("name-dialog").hidden = true;
    naming = false;
    var tabs = $("tabs");
    var add = tabs.children[tabs.children.length - 1];
    if (add) add.focus();
    if (gridStale) refreshGrid();
  }

  function saveName() {
    var name = $("name-input").value.trim();
    var btn = $("name-save");
    if (!name) {
      $("name-input").focus();
      return;
    }
    if (btn.disabled) return;
    btn.disabled = true;
    return send("POST", "/api/collections", { name: name }).then(function (r) {
      return r.json();
    }).then(function (c) {
      closeName();
      return selectTab(c.id);
    }, function (err) {
      return errorText(err, "Could not make the collection. Try again.").then(showError);
    }).then(function () {
      btn.disabled = false;
    });
  }

  function showCollPart(name) {
    $("coll-edit").hidden = name !== "edit";
    $("coll-confirm").hidden = name !== "confirm";
  }

  function openColl() {
    var c = currentCollection();
    if (!c || dialogTile || collEdit != null || naming) return;
    collEdit = c.id;
    $("coll-title").textContent = c.name;
    $("coll-name").value = c.name;
    showCollPart("edit");
    $("coll-dialog").hidden = false;
    $("coll-name").focus();
  }

  function closeColl() {
    $("coll-dialog").hidden = true;
    collEdit = null;
    $("coll-options").focus();
    if (gridStale) refreshGrid();
  }

  function saveColl() {
    var c = findCollection(collEdit);
    if (!c) {
      closeColl();
      return;
    }
    var name = $("coll-name").value.trim();
    if (!name) {
      $("coll-name").focus();
      return;
    }
    if (name === c.name) {
      closeColl();
      return;
    }
    var btn = $("coll-save");
    if (btn.disabled) return;
    btn.disabled = true;
    return send("PATCH", "/api/collections/" + c.id, { name: name }).then(function () {
      c.name = name;
      if (collEdit === c.id) closeColl();
      renderTabs();
    }, function (err) {
      return errorText(err, "Could not save the collection. Try again.").then(showError);
    }).then(function () {
      btn.disabled = false;
    });
  }

  function askDeleteColl() {
    if (collections.length <= 1) {
      showError("Keep at least one collection.");
      return;
    }
    showCollPart("confirm");
    $("coll-confirm-delete").focus();
  }

  function cancelDeleteColl() {
    showCollPart("edit");
    $("coll-delete").focus();
  }

  function deleteColl() {
    var id = collEdit;
    closeColl();
    if (id == null) return;
    return send("DELETE", "/api/collections/" + id).then(function () {
      if (tab === id) selectTab(null);
      else refreshGrid();
    }, function (err) {
      showError(err && err.status === 409 ? "Keep at least one collection." : "Could not delete the collection. Try again.");
    });
  }

  function onEnter(fn) {
    return function (e) {
      if (e.key !== "Enter") return;
      e.preventDefault();
      fn();
    };
  }

  function renderPhotoColls(p) {
    var ul = $("photo-colls");
    ul.textContent = "";
    var mine = p.collection_ids || [];
    collections.forEach(function (c) {
      var li = document.createElement("li");
      var label = document.createElement("label");
      label.className = "w95-check";
      var box = document.createElement("input");
      box.type = "checkbox";
      box.setAttribute("data-id", c.id);
      box.checked = mine.indexOf(c.id) !== -1;
      var name = document.createElement("span");
      name.textContent = c.name;
      label.appendChild(box);
      label.appendChild(name);
      li.appendChild(label);
      ul.appendChild(li);
    });
    ul.hidden = !collections.length;
    if (root.ShowAll && ul.parentNode) {
      root.ShowAll.apply(ul, { ticked: function (li) { return li.querySelector("input").checked; } });
    }
  }

  function pickedColls() {
    var items = $("photo-colls").children;
    if (!items.length) return null;
    var ids = [];
    for (var i = 0; i < items.length; i++) {
      var box = items[i].querySelector("input");
      if (box.checked) ids.push(Number(box.getAttribute("data-id")));
    }
    return ids;
  }

  function loadGrid() {
    var want = tab;
    return getJSON(gridUrl()).then(function (list) {
      if (want !== tab) return;
      photos = list;
      $("grid-error").hidden = true;
      renderGrid();
      renderNowShowing();
    });
  }

  var gridStale = false;

  function refreshGrid() {
    gridStale = false;
    var retry = $("grid-retry");
    retry.disabled = true;
    return loadCollections().then(loadGrid).catch(function () {
      $("grid-empty").hidden = true;
      $("grid-error").hidden = false;
    }).then(function () {
      retry.disabled = false;
    });
  }

  function renderGrid() {
    var grid = $("grid");
    var active = document.activeElement;
    var had = active && active.closest ? active.closest("#grid .tile") : null;
    var keep = had ? tileId(had) : null;
    grid.textContent = "";
    photos.slice(0, shown).forEach(function (p) {
      grid.appendChild(buildTile(p));
    });
    updateGridMeta();
    if (keep === null) return;
    var tiles = grid.querySelectorAll(".tile");
    for (var i = 0; i < tiles.length; i++) {
      if (tileId(tiles[i]) === keep) tiles[i].querySelector(".tile-open").focus();
    }
  }

  function updateGridMeta() {
    var rendered = $("grid").querySelectorAll(".tile").length;
    var left = photos.length - rendered;
    var more = $("show-more");
    more.hidden = left <= 0;
    more.textContent = "Show More (" + left + ")";
    $("grid-empty").hidden = photos.length > 0;
    setCount(photos.length);
  }

  function showMore() {
    var grid = $("grid");
    var from = grid.querySelectorAll(".tile").length;
    shown = from + PAGE;
    photos.slice(from, shown).forEach(function (p) {
      grid.appendChild(buildTile(p));
    });
    updateGridMeta();
  }

  var toastTimer = null;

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

  function send(method, url, body) {
    var opts = { method: method };
    if (body !== undefined) {
      opts.headers = { "Content-Type": "application/json" };
      opts.body = JSON.stringify(body);
    }
    return fetch(url, opts).then(function (r) {
      if (!r.ok) {
        var err = new Error("HTTP " + r.status);
        err.status = r.status;
        err.response = r;
        throw err;
      }
      return r;
    });
  }

  function tileId(tile) {
    return Number(tile.getAttribute("data-id"));
  }

  function findTile(id) {
    return $("grid").querySelector('.tile[data-id="' + id + '"]');
  }

  function gridIds() {
    var tiles = $("grid").querySelectorAll(".tile");
    var ids = [];
    for (var i = 0; i < tiles.length; i++) ids.push(tileId(tiles[i]));
    return ids;
  }

  function applyOrder(ids) {
    var grid = $("grid");
    ids.forEach(function (id) {
      var tile = findTile(id);
      if (tile) grid.appendChild(tile);
    });
    var head = ids.map(findPhoto).filter(Boolean);
    photos = head.concat(photos.filter(function (p) { return ids.indexOf(p.id) === -1; }));
  }

  function fullOrder(ids) {
    return ids.concat(photos.map(function (p) { return p.id; }).filter(function (id) {
      return ids.indexOf(id) === -1;
    }));
  }

  var drag = null;

  function startDrag(tile) {
    drag = { tile: tile, start: gridIds() };
    tile.classList.add("dragging");
  }

  function dragOver(target) {
    if (!drag || !target || target === drag.tile) return;
    var ids = gridIds();
    var from = ids.indexOf(tileId(drag.tile));
    var to = ids.indexOf(tileId(target));
    if (from === -1 || to === -1) return;
    applyOrder(moveId(ids, from, to));
  }

  function endDrag() {
    if (!drag) return;
    var d = drag;
    drag = null;
    d.tile.classList.remove("dragging");
    var ids = fullOrder(gridIds());
    if (ids.join(",") === fullOrder(d.start).join(",")) {
      if (gridStale) refreshGrid();
      return;
    }
    var full = tab == null ? Promise.resolve(ids) : getJSON("/api/photos?all=1").then(function (all) {
      return mergeOrder(all.map(function (p) { return p.id; }), ids);
    });
    full.then(function (ids) {
      return send("PUT", "/api/photos/order", { ids: ids });
    }).catch(function () {
      applyOrder(d.start);
      showError("Could not save the new order. Try again.");
    }).then(function () {
      if (gridStale) refreshGrid();
    });
  }

  function onPointerDown(e) {
    var handle = e.target.closest(".tile-handle");
    if (!handle || e.pointerType === "mouse" || drag) return;
    e.preventDefault();
    startDrag(handle.closest(".tile"));
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerUp);
  }

  function onPointerMove(e) {
    if (!drag) return;
    e.preventDefault();
    var el = document.elementFromPoint(e.clientX, e.clientY);
    dragOver(el && el.closest("#grid .tile"));
  }

  function onPointerUp() {
    window.removeEventListener("pointermove", onPointerMove);
    window.removeEventListener("pointerup", onPointerUp);
    window.removeEventListener("pointercancel", onPointerUp);
    endDrag();
  }

  function onDragStart(e) {
    var handle = e.target.closest && e.target.closest(".tile-handle");
    if (!handle) return;
    if (drag) {
      e.preventDefault();
      return;
    }
    var tile = handle.closest(".tile");
    startDrag(tile);
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", String(tileId(tile)));
    if (e.dataTransfer.setDragImage) {
      e.dataTransfer.setDragImage(tile, tile.offsetWidth / 2, tile.offsetHeight / 2);
    }
  }

  function onDragOver(e) {
    if (!drag) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    dragOver(e.target.closest(".tile"));
  }

  function onDrop(e) {
    if (!drag) return;
    e.preventDefault();
    endDrag();
  }

  var dialogTile = null;
  var focus = { x: 50, y: 50 };
  var focusDrag = null;

  function showFocus() {
    $("photo-thumb").style.objectPosition = focus.x + "% " + focus.y + "%";
  }

  function onFocusDown(e) {
    var p = dialogTile && findPhoto(tileId(dialogTile));
    if (!p) return;
    e.preventDefault();
    var frame = $("focus-frame");
    if (frame.setPointerCapture) {
      try { frame.setPointerCapture(e.pointerId); } catch (err) {}
    }
    focusDrag = { id: e.pointerId, x: e.clientX, y: e.clientY, start: { x: focus.x, y: focus.y }, photo: p };
  }

  function onFocusMove(e) {
    if (!focusDrag || e.pointerId !== focusDrag.id) return;
    var frame = $("focus-frame");
    focus = focusFromDrag(focusDrag.start, e.clientX - focusDrag.x, e.clientY - focusDrag.y,
      focusDrag.photo, { width: frame.clientWidth, height: frame.clientHeight });
    showFocus();
  }

  function onFocusUp(e) {
    if (focusDrag && e.pointerId === focusDrag.id) focusDrag = null;
  }

  function centreFocus() {
    focus = { x: 50, y: 50 };
    showFocus();
  }

  function showDialogPart(name) {
    $("photo-edit").hidden = name !== "edit";
    $("photo-confirm").hidden = name !== "confirm";
  }

  function openDialog(tile) {
    var p = findPhoto(tileId(tile));
    if (!p) return;
    dialogTile = tile;
    $("photo-thumb").src = tile.querySelector("img").src;
    focus = { x: typeof p.focus_x === "number" ? p.focus_x : 50, y: typeof p.focus_y === "number" ? p.focus_y : 50 };
    focusDrag = null;
    showFocus();
    $("caption-input").value = p.caption || "";
    $("photo-enabled").checked = !!p.enabled;
    renderPhotoColls(p);
    showDialogPart("edit");
    $("photo-dialog").hidden = false;
    $("caption-input").focus();
  }

  function openConfirm() {
    if (!dialogTile) return;
    showDialogPart("confirm");
    $("confirm-delete").focus();
  }

  function backToEdit() {
    showDialogPart("edit");
    $("photo-delete").focus();
  }

  function closeDialog() {
    $("photo-dialog").hidden = true;
    var tile = dialogTile;
    dialogTile = null;
    if (tile && document.body.contains(tile)) tile.querySelector(".tile-open").focus();
    if (gridStale) refreshGrid();
  }

  function savePhoto() {
    var tile = dialogTile;
    if (!tile) return;
    var p = findPhoto(tileId(tile));
    if (!p) return;
    var patch = photoPatch(p, $("caption-input").value, $("photo-enabled").checked);
    if (focus.x !== (typeof p.focus_x === "number" ? p.focus_x : 50)) patch.focus_x = focus.x;
    if (focus.y !== (typeof p.focus_y === "number" ? p.focus_y : 50)) patch.focus_y = focus.y;
    var picked = pickedColls();
    if (picked && !sameIds(picked, p.collection_ids || [])) patch.collection_ids = picked;
    if (!Object.keys(patch).length) {
      closeDialog();
      return;
    }
    var btn = $("photo-save");
    btn.disabled = true;
    return send("PATCH", "/api/photos/" + tileId(tile), patch).then(function () {
      for (var k in patch) p[k] = patch[k];
      setTileState(tile, p);
      if (patch.collection_ids) gridStale = true;
      if (dialogTile === tile) closeDialog();
    }).catch(function () {
      showError("Could not save the photo. Try again.");
    }).then(function () {
      btn.disabled = false;
    });
  }

  function deletePhoto() {
    var tile = dialogTile;
    if (!tile) return;
    closeDialog();
    var id = tileId(tile);
    return send("DELETE", "/api/photos/" + id).then(function () {
      if (tile.parentNode) tile.parentNode.removeChild(tile);
      photos = photos.filter(function (p) { return p.id !== id; });
      var grid = $("grid");
      var next = photos[grid.querySelectorAll(".tile").length];
      if (next && grid.querySelectorAll(".tile").length < shown) grid.appendChild(buildTile(next));
      updateGridMeta();
    }).catch(function () {
      showError("Could not delete the photo. Try again.");
    });
  }

  function onGridClick(e) {
    var btn = e.target.closest(".tile-open");
    if (!btn) return;
    openDialog(btn.closest(".tile"));
  }

  function initTiles() {
    var grid = $("grid");
    grid.addEventListener("click", onGridClick);
    grid.addEventListener("pointerdown", onPointerDown);
    grid.addEventListener("dragstart", onDragStart);
    grid.addEventListener("dragover", onDragOver);
    grid.addEventListener("drop", onDrop);
    grid.addEventListener("dragend", endDrag);

    $("photo-backdrop").addEventListener("click", closeDialog);
    $("photo-close").addEventListener("click", closeDialog);
    $("photo-cancel").addEventListener("click", closeDialog);
    $("photo-save").addEventListener("click", savePhoto);
    $("photo-delete").addEventListener("click", openConfirm);
    $("focus-frame").addEventListener("pointerdown", onFocusDown);
    $("focus-frame").addEventListener("pointermove", onFocusMove);
    $("focus-frame").addEventListener("pointerup", onFocusUp);
    $("focus-frame").addEventListener("pointercancel", onFocusUp);
    $("focus-centre").addEventListener("click", centreFocus);
    $("confirm-delete").addEventListener("click", deletePhoto);
    $("confirm-cancel").addEventListener("click", backToEdit);
    $("show-more").addEventListener("click", showMore);
    $("caption-input").addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        savePhoto();
      }
    });
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      if (!$("photo-dialog").hidden) closeDialog();
      else if (naming) closeName();
      else if (collEdit != null) closeColl();
      else if (!$("upload-dialog").hidden && !$("upload-close").disabled) closeUpload();
    });
  }

  function addRow(file) {
    var li = document.createElement("li");
    li.uploadState = "waiting";
    var name = document.createElement("div");
    name.className = "name";
    name.textContent = file.name;
    var frame = document.createElement("div");
    frame.className = "w95-progress";
    var bar = document.createElement("div");
    bar.className = "w95-progress-bar";
    frame.appendChild(bar);
    var state = document.createElement("div");
    state.className = "state";
    state.textContent = "Waiting...";
    li.appendChild(name);
    li.appendChild(frame);
    li.appendChild(state);
    $("upload-list").appendChild(li);
    return {
      li: li,
      progress: function (pct) {
        bar.style.width = pct + "%";
        state.textContent = pct + "%";
      },
      done: function () {
        bar.style.width = "100%";
        state.textContent = "Done";
        state.className = "state done";
        li.uploadState = "done";
      },
      fail: function (msg) {
        frame.hidden = true;
        state.textContent = msg;
        state.className = "state fail";
        li.uploadState = "fail";
      }
    };
  }

  function uploadOne(file, row, url) {
    return new Promise(function (resolve) {
      var form = new FormData();
      form.append("files", file, file.name);
      var xhr = new XMLHttpRequest();
      xhr.open("POST", url);
      xhr.upload.onprogress = function (e) {
        if (e.lengthComputable) row.progress(Math.round((e.loaded / e.total) * 100));
      };
      xhr.onload = function () {
        if (xhr.status >= 200 && xhr.status < 300) row.done();
        else row.fail(errorFromResponse(xhr));
        resolve();
      };
      xhr.onerror = function () {
        row.fail("Network error, the upload did not finish");
        resolve();
      };
      xhr.send(form);
    });
  }

  function closeUpload() {
    if ($("upload-close").disabled) return;
    $("upload-dialog").hidden = true;
    $("file-input").focus();
  }

  var activeBatches = 0;

  function clearFinishedRows() {
    var list = $("upload-list");
    Array.prototype.slice.call(list.children).forEach(function (li) {
      if (li.uploadState === "done" || (li.uploadState === "fail" && !li.batch.running)) list.removeChild(li);
    });
  }

  function onFiles(e) {
    var files = Array.prototype.slice.call(e.target.files || []);
    e.target.value = "";
    if (!files.length) return;
    clearFinishedRows();
    activeBatches++;
    var batch = { running: true };
    var url = tab == null ? "/api/photos" : "/api/photos?collection=" + tab;
    $("upload-close").disabled = true;
    $("upload-x").hidden = true;
    $("upload-dialog").hidden = false;
    var jobs = [];
    files.forEach(function (file) {
      var row = addRow(file);
      row.li.batch = batch;
      if (!isSupported(file)) row.fail(TYPE_ERROR);
      else jobs.push({ file: file, row: row });
    });
    runLimited(jobs, UPLOAD_LIMIT, function (job) {
      return uploadOne(job.file, job.row, url);
    }).then(function () {
      batch.running = false;
      activeBatches--;
      if (activeBatches === 0) {
        $("upload-close").disabled = false;
        $("upload-x").hidden = false;
        $("upload-close").focus();
      }
      refreshGrid();
      loadStatus();
    });
  }

  function onPhotosChanged() {
    if (drag || dialogTile || naming || collEdit != null) {
      gridStale = true;
      return;
    }
    refreshGrid();
  }

  var backoff = 1;
  var everConnected = false;

  function retryEvents() {
    setTimeout(connectEvents, backoff * 1000);
    backoff = Math.min(backoff * 2, MAX_BACKOFF_S);
  }

  function connectEvents() {
    if (typeof EventSource === "undefined") return;
    var es;
    try {
      es = new EventSource("/api/events");
    } catch (e) {
      retryEvents();
      return;
    }
    es.onopen = function () { backoff = 1; };
    es.addEventListener("hello", function () {
      if (everConnected) onPhotosChanged();
      everConnected = true;
    });
    es.addEventListener("photos_changed", onPhotosChanged);
    es.onerror = function () {
      es.close();
      retryEvents();
    };
  }

  function init() {
    $("file-input").addEventListener("change", onFiles);
    $("upload-close").addEventListener("click", closeUpload);
    $("upload-x").addEventListener("click", closeUpload);
    $("upload-backdrop").addEventListener("click", closeUpload);
    initTiles();
    $("grid-retry").addEventListener("click", refreshGrid);
    $("tabs").addEventListener("click", onTabsClick);
    $("coll-active").addEventListener("change", onActiveChange);
    $("coll-options").addEventListener("click", openColl);
    $("name-save").addEventListener("click", saveName);
    $("name-input").addEventListener("keydown", onEnter(saveName));
    $("name-cancel").addEventListener("click", closeName);
    $("name-close").addEventListener("click", closeName);
    $("name-backdrop").addEventListener("click", closeName);
    $("coll-save").addEventListener("click", saveColl);
    $("coll-name").addEventListener("keydown", onEnter(saveColl));
    $("coll-cancel").addEventListener("click", closeColl);
    $("coll-close").addEventListener("click", closeColl);
    $("coll-backdrop").addEventListener("click", closeColl);
    $("coll-delete").addEventListener("click", askDeleteColl);
    $("coll-confirm-delete").addEventListener("click", deleteColl);
    $("coll-confirm-cancel").addEventListener("click", cancelDeleteColl);

    refreshGrid();
    loadStatus();
    setInterval(loadStatus, STATUS_MS);
    connectEvents();
  }

  init();
})(typeof window !== "undefined" ? window : globalThis);
