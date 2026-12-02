(function (root) {
  "use strict";

  var LIMIT = 5;

  function rows(ul) {
    var out = [];
    for (var i = 0; i < ul.children.length; i++) out.push(ul.children[i]);
    return out;
  }

  function sortTicked(ul) {
    var ticked = ul.showAll.ticked;
    if (!ticked) return 0;
    var items = rows(ul);
    var first = items.filter(function (li) { return ticked(li); });
    var rest = items.filter(function (li) { return !ticked(li); });
    first.concat(rest).forEach(function (li) { ul.appendChild(li); });
    return first.length;
  }

  function paint(ul, tickedCount) {
    var s = ul.showAll;
    var items = rows(ul);
    var keep = Math.max(s.limit, tickedCount);
    for (var i = 0; i < items.length; i++) items[i].hidden = !s.open && i >= keep;
    s.button.hidden = items.length <= keep;
    s.button.textContent = s.open ? "Show fewer" : "Show all (" + items.length + ")";
    s.button.setAttribute("aria-expanded", s.open ? "true" : "false");
  }

  function apply(ul, opts) {
    opts = opts || {};
    if (!ul.showAll) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "w95-btn show-all";
      ul.parentNode.insertBefore(b, ul.nextSibling);
      ul.showAll = { open: false, button: b, limit: LIMIT, ticked: null };
      b.addEventListener("click", function () {
        ul.showAll.open = !ul.showAll.open;
        paint(ul, sortTicked(ul));
      });
    }
    ul.showAll.limit = opts.limit || LIMIT;
    ul.showAll.ticked = opts.ticked || null;
    paint(ul, sortTicked(ul));
  }

  var ShowAll = { LIMIT: LIMIT, apply: apply };
  root.ShowAll = ShowAll;
  if (typeof module !== "undefined" && module.exports) module.exports = ShowAll;
})(typeof window !== "undefined" ? window : globalThis);
